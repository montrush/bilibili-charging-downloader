# -*- coding: utf-8 -*-
"""充电专属识别单测: 不联网, 用假 requests 打桩.

跑法: python tests/test_charging.py
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests
from server.services import bili_dl

results = []
CALLS = []

# aid -> (code, data)
FAKE = {
    '1': (0, {'aid': 1, 'bvid': 'BV1', 'title': '充电视频A', 'pubdate': 1796788800,
              'is_upower_exclusive': True, 'is_upower_preview': False,
              'owner': {'mid': 9, 'name': 'UP'}, 'stat': {}, 'pic': ''}),
    '2': (0, {'aid': 2, 'bvid': 'BV2', 'title': '普通视频B', 'pubdate': 1796788800,
              'is_upower_exclusive': False,
              'owner': {'mid': 9, 'name': 'UP'}, 'stat': {}, 'pic': ''}),
}


class FakeResp:
    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


def fake_get(url, params=None, headers=None, timeout=None, allow_redirects=True):
    params = params or {}
    CALLS.append((url, params))
    if 'web-interface/view' in url:
        key = str(params.get('aid') or params.get('bvid') or '')
        if key in FAKE:
            code, data = FAKE[key]
            return FakeResp({'code': code, 'data': data})
        return FakeResp({'code': -404, 'message': '啥都木有'})
    if 'arc/search' in url:
        return FakeResp({'code': 0, 'data': {
            'page': {'pn': 1, 'ps': 50, 'count': 3},
            'list': {'vlist': [
                {'aid': 11, 'bvid': 'BV11', 'title': '充电投稿', 'created': 1796788800,
                 'length': '10:00', 'is_charging_arc': True, 'elec_arc_badge': '充电专属'},
                {'aid': 12, 'bvid': 'BV12', 'title': '普通投稿', 'created': 1796788800,
                 'length': '20:00', 'is_charging_arc': False, 'elec_arc_badge': ''},
            ]},
        }})
    if 'card' in url:
        return FakeResp({'code': 0, 'data': {'card': {'name': 'UP主', 'face': '', 'sign': ''}, 'follower': 1}})
    return FakeResp({'code': -404})


requests.get = fake_get


def check(name, fn):
    try:
        fn()
        results.append((name, 'PASS'))
        print(f'  [PASS] {name}')
    except Exception as e:
        results.append((name, 'FAIL', str(e)))
        print(f'  [FAIL] {name}: {e}')


# ---------- 1. 单视频: is_upower_exclusive -> is_charging ----------
def t1():
    info = bili_dl.get_video_info('1', cookie='SESSDATA=x')
    assert info and info['is_charging'] is True, info
    info2 = bili_dl.get_video_info('2', cookie='SESSDATA=x')
    assert info2 and info2['is_charging'] is False, info2


# ---------- 2. 批量查: 只返回查到的, 查不到=未知(不误判成普通) ----------
def t2():
    bili_dl.clear_charging_cache()
    CALLS.clear()
    flags = bili_dl.fetch_charging_flags(['1', '2', '不存在'])
    assert flags == {'1': True, '2': False}, flags
    assert '不存在' not in flags


# ---------- 3. 进程内缓存: 同一个aid不重复请求 ----------
def t3():
    bili_dl.clear_charging_cache()
    CALLS.clear()
    bili_dl.fetch_charging_flags(['1', '2'])
    n1 = len([c for c in CALLS if 'web-interface/view' in c[0]])
    bili_dl.fetch_charging_flags(['1', '2'])
    n2 = len([c for c in CALLS if 'web-interface/view' in c[0]])
    assert n1 == 2 and n2 == 2, (n1, n2)


# ---------- 4. 空间投稿列表: is_charging_arc 免请求识别 ----------
def t4():
    CALLS.clear()
    data = bili_dl.fetch_space_videos('9', cookie='SESSDATA=x')
    assert data and data['total'] == 3, data
    flags = {v['aid']: v['is_charging'] for v in data['videos']}
    assert flags == {'11': True, '12': False}, flags
    # 不该为了充电标记去逐个请求视频详情
    assert not [c for c in CALLS if 'web-interface/view' in c[0]], CALLS


# ---------- 5. 合集接口没有充电字段 -> None(前端按需补查) ----------
def t5():
    assert bili_dl._charging_of('不存在') is None


for name, fn in [('1.单视频充电标记映射', t1), ('2.批量查只返回已知项', t2),
                 ('3.充电标记进程内缓存', t3), ('4.空间列表自带充电标记', t4),
                 ('5.查不到返回None', t5)]:
    check(name, fn)

print('\n========== 汇总 ==========')
passed = sum(1 for r in results if r[1] == 'PASS')
print(f'{passed}/{len(results)} PASS')
sys.exit(0 if passed == len(results) else 1)
