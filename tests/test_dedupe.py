# -*- coding: utf-8 -*-
"""去重服务单测: 文件名解析/目录扫描/索引清单/新旧命名兼容.

跑法: python tests/test_dedupe.py
"""
import os, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.services import dedupe
from server.services.bili_dl import FILE_PATTERN

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS'))
        print(f'  [PASS] {name}')
    except Exception as e:
        results.append((name, 'FAIL', str(e)))
        print(f'  [FAIL] {name}: {e}')


def touch(d, name, size=1024):
    p = os.path.join(d, name)
    with open(p, 'wb') as f:
        f.write(b'x' * size)
    return p


# ---------- 1. 文件名解析 ----------
def t1():
    assert dedupe.split_name('2026-07-29_20-16-56_示例剧集第1集') == (('2026-07-29', '20-16-56'), '示例剧集第1集')
    # 旧命名(标题在前)也要能拆, 用户升级前的老文件才认得出
    assert dedupe.split_name('示例剧集第1集_2026-07-29_20-16-56') == (('2026-07-29', '20-16-56'), '示例剧集第1集')
    assert dedupe.split_name('示例剧集第1集_2026-07-29') == (('2026-07-29', ''), '示例剧集第1集')
    assert dedupe.split_name('20260729_示例剧集') == (('2026-07-29', ''), '示例剧集')
    # 没日期: 标题原样返回, 日期空
    assert dedupe.split_name('随手拍的一段') == (('', ''), '随手拍的一段')


# ---------- 2. 标题归一化 ----------
def t2():
    assert dedupe.normalize('示 例【剧集】！') == '示例剧集'
    assert dedupe.normalize('AbC-123') == 'abc123'
    assert dedupe.same_title(dedupe.normalize('测试视频 第一期'), dedupe.normalize('测试视频第一期'))
    assert not dedupe.same_title(dedupe.normalize('第1集'), dedupe.normalize('第2集'))
    # 短标题不做前缀匹配(避免"第1集"吞掉"第10集")
    assert not dedupe.same_title('第1集', '第10集')
    # 长标题互为前缀(模拟BBDown截断超长文件名)
    assert dedupe.same_title('我是一个很长的标题用来测试截断行为的一二三四五', '我是一个很长的标题用来测试截断行为')


# ---------- 3. 视频文件筛选 ----------
def t3():
    assert dedupe.is_video_file('a.mp4') and dedupe.is_video_file('a.MKV')
    assert not dedupe.is_video_file('a.mp4.part')
    assert not dedupe.is_video_file('a.tmp')
    assert not dedupe.is_video_file('a.jpg')
    assert not dedupe.is_video_file('.bili_dl_task.json')
    assert not dedupe.is_video_file('a.m4s')


# ---------- 4. 新命名: 日期+标题命中 ----------
def t4():
    d = tempfile.mkdtemp()
    touch(d, '2026-07-29_20-16-56_示例视频第一卷.mp4')
    assert dedupe.find_existing(d, aid='1', title='示例视频第一卷', date='2026-07-29')
    # 日期不同 => 不同视频(同名不同期)
    assert dedupe.find_existing(d, aid='2', title='示例视频第一卷', date='2026-08-01') is None
    # 标题不同 => 不命中
    assert dedupe.find_existing(d, aid='3', title='完全不相干', date='2026-07-29') is None


# ---------- 5. 旧命名(标题在前)兼容 ----------
def t5():
    d = tempfile.mkdtemp()
    touch(d, '示例视频第一卷_2026-07-29_20-16-56.mp4')
    hit = dedupe.find_existing(d, aid='1', title='示例视频第一卷', date='2026-07-29')
    assert hit == '示例视频第一卷_2026-07-29_20-16-56.mp4', hit


# ---------- 6. 半截文件/0字节不算已下载 ----------
def t6():
    d = tempfile.mkdtemp()
    touch(d, '2026-07-29_20-16-56_半截视频.mp4.part')
    touch(d, '2026-07-29_20-16-56_空文件.mp4', 0)
    assert dedupe.find_existing(d, aid='1', title='半截视频', date='2026-07-29') is None
    assert dedupe.find_existing(d, aid='2', title='空文件', date='2026-07-29') is None


# ---------- 7. 索引清单: aid 精确命中 + 下载后学习真实文件名 ----------
def t7():
    d = tempfile.mkdtemp()
    before = set()
    # 模拟BBDown落盘(名字带BBDown自己的清洗规则, 和标题不完全一致)
    touch(d, '2026-07-29_20-16-56_示例视频 第一卷！.mp4')
    fn = dedupe.record_download(d, '999', title='示例视频第一卷', date='2026-07-29', before=before)
    assert fn == '2026-07-29_20-16-56_示例视频 第一卷！.mp4', fn
    # 下次直接用 aid 命中清单(标题被打乱也不影响)
    assert dedupe.find_existing(d, aid='999', title='乱写的标题', date='') == fn
    idx = dedupe.load_index(d)
    assert idx['items']['999']['file'] == fn


# ---------- 8. 文件被删后清单失效 ----------
def t8():
    d = tempfile.mkdtemp()
    p = touch(d, '2026-07-29_20-16-56_会消失的视频.mp4')
    dedupe.record_download(d, '888', title='会消失的视频', date='2026-07-29', before=set())
    os.remove(p)
    assert dedupe.find_existing(d, aid='888', title='会消失的视频', date='2026-07-29') is None


# ---------- 9. 文件名规则: 日期在前 ----------
def t9():
    assert FILE_PATTERN == '<videoDate>_<videoTitle>', FILE_PATTERN


# ---------- 10. 空目录/不存在目录 ----------
def t10():
    d = tempfile.mkdtemp()
    assert dedupe.find_existing(d, aid='1', title='x', date='2026-01-01') is None
    assert dedupe.find_existing(os.path.join(d, '不存在的子目录'), aid='1', title='x', date='') is None


for name, fn in [('1.文件名解析(新/旧命名)', t1), ('2.标题归一化与前缀匹配', t2),
                 ('3.视频文件筛选', t3), ('4.日期+标题命中去重', t4),
                 ('5.旧命名(标题在前)兼容', t5), ('6.半截/0字节文件不算已下载', t6),
                 ('7.索引清单学习真实文件名', t7), ('8.文件删除后清单失效', t8),
                 ('9.文件名日期在前', t9), ('10.空目录/不存在目录', t10)]:
    check(name, fn)

print('\n========== 汇总 ==========')
passed = sum(1 for r in results if r[1] == 'PASS')
print(f'{passed}/{len(results)} PASS')
sys.exit(0 if passed == len(results) else 1)
