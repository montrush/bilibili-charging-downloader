# -*- coding: utf-8 -*-
"""下载去重服务: 判断目标目录里是否已有同一个视频.

背景: 下载前先看文件夹, 已有相同视频就跳过, 不再重复下载.

三重判据 (由强到弱):
1. 目录索引清单 .bili_dl_index.json: 记录 aid -> 实际落盘文件名 (下载成功后按目录差异学习,
   文件名是BBDown真实产物, 不靠猜).
2. 文件名解析: 新命名 = <videoDate>_<title>; 旧命名 = <title>_<videoDate>. 两种都能拆出
   (日期, 标题), 日期相同且标题相同 => 同一个视频 (兼容用户升级前已存在的旧文件).
3. 标题前缀匹配: BBDown可能截断超长文件名, 标题归一化后互为前缀(min长度>=8)且日期相同也认.

⚠️ 只认视频容器扩展名且文件大小>0. BBDown中断留下的 .part/.tmp/.m4s 不算已下载.
"""
import json
import os
import re
import threading
import time

INDEX_FILENAME = '.bili_dl_index.json'
VIDEO_EXTS = {'.mp4', '.mkv', '.flv', '.m4v', '.mov', '.webm', '.ts'}
PARTIAL_EXTS = {'.part', '.tmp', '.temp', '.download', '.m4s', '.ytdl'}

_lock = threading.RLock()

# 日期前缀: 2026-07-29_20-16-56 / 2026-07-29 / 20260729
_DATE = r'(\d{4}-\d{2}-\d{2}(?:[_\s]\d{2}-\d{2}-\d{2})?|\d{8})'
_RE_DATE_FIRST = re.compile(r'^' + _DATE + r'[_\s]+(.+)$')
_RE_DATE_LAST = re.compile(r'^(.+?)[_\s]+' + _DATE + r'$')
# 归一化: 保留中日韩/字母/数字, 其余(空格/标点/合法化替换符)一律丢掉
_RE_KEEP = re.compile(r'[^0-9a-z\u4e00-\u9fff\u3040-\u30ff]+')


def is_video_file(name):
    """是否为"下完的视频文件" (排除临时文件/封面图/弹幕xml等)."""
    if not name or name.startswith('.'):
        return False
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    if ext in PARTIAL_EXTS or name.lower().endswith('.mp4.part'):
        return False
    return ext in VIDEO_EXTS


def normalize(text):
    """标题归一化: 小写 + 只保留文字数字. 用于跨命名规则比对."""
    return _RE_KEEP.sub('', (text or '').lower())


def split_name(stem):
    """文件名主体 -> (日期, 时间, 标题). 认不出日期时日期/时间为空串."""
    m = _RE_DATE_FIRST.match(stem)
    if m:
        date, title = m.group(1), m.group(2)
        return _split_dt(date), title
    m = _RE_DATE_LAST.match(stem)
    if m:
        title, date = m.group(1), m.group(2)
        return _split_dt(date), title
    return ('', ''), stem


def _split_dt(date):
    """'2026-07-29_20-16-56' -> ('2026-07-29', '20-16-56')."""
    parts = re.split(r'[_\s]+', date, maxsplit=1)
    d = parts[0]
    if re.fullmatch(r'\d{8}', d):
        d = f'{d[:4]}-{d[4:6]}-{d[6:]}'
    return d, (parts[1] if len(parts) > 1 else '')


def same_title(a, b):
    """归一化标题比对: 相等, 或互为前缀(BBDown截断超长文件名), 最短8字符以上才认."""
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) < 8 or len(b) < 8:
        return False
    return a.startswith(b) or b.startswith(a)


# ---------- 目录索引清单 ----------

def index_path(download_dir):
    return os.path.join(download_dir, INDEX_FILENAME)


def load_index(download_dir):
    """读 .bili_dl_index.json -> {'version':1, 'items': {aid: {...}}}."""
    data = None
    try:
        with open(index_path(download_dir), encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get('items'), dict):
        return {'version': 1, 'items': {}}
    return data


def save_index(download_dir, index):
    try:
        os.makedirs(download_dir, exist_ok=True)
        p = index_path(download_dir)
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(index, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except OSError:
        pass


def _scan_video_files(download_dir):
    """目录里的视频文件 -> [(name, size)] (不递归, 只看本层)."""
    out = []
    try:
        with os.scandir(download_dir) as it:
            for e in it:
                try:
                    if not e.is_file() or not is_video_file(e.name):
                        continue
                    size = e.stat().st_size
                    if size > 0:
                        out.append((e.name, size))
                except OSError:
                    continue
    except OSError:
        pass
    return out


def find_existing(download_dir, aid=None, title='', date='', index=None):
    """目录里是否已有这个视频 -> 命中返回文件名, 否则 None.

    aid: 视频aid (索引清单主键, 最可靠)
    title/date: B站原始标题与发布日期(YYYY-MM-DD), 用于兜底匹配
    index: 可传入已加载的索引避免重复读盘
    """
    if not download_dir or not os.path.isdir(download_dir):
        return None
    with _lock:
        idx = index if index is not None else load_index(download_dir)
        files = dict(_scan_video_files(download_dir))

        # 1) 索引清单: aid -> 文件名
        if aid:
            rec = idx['items'].get(str(aid))
            if isinstance(rec, dict):
                fn = rec.get('file')
                if fn and files.get(fn):
                    return fn

        # 2) 文件名解析: 日期+标题
        t_norm = normalize(title)
        if not t_norm and not aid:
            return None
        f_date = (date or '').strip()
        best = None
        for name in files:
            stem = os.path.splitext(name)[0]
            (d, _t), ft = split_name(stem)
            ft_norm = normalize(ft)
            if not same_title(ft_norm, t_norm):
                continue
            if f_date and d:
                if f_date != d:
                    continue
                return name          # 日期也对上: 确定是同一集
            if f_date and not d:
                return name          # 文件名里没日期(手动改名/旧版), 靠标题认
            if not f_date:
                best = best or name  # 元数据缺日期: 只能靠标题
        return best


def record_download(download_dir, aid, title='', date='', before=()):
    """下载成功后把 aid -> 真实文件名 记进索引清单.

    before: 下载前目录里的文件名集合(diff 出BBDown这次新写/改写的文件).
    """
    if not aid or not download_dir:
        return None
    with _lock:
        after = dict(_scan_video_files(download_dir))
        before_set = set(before or ())
        candidates = [n for n in after if n not in before_set]
        if not candidates:
            # 覆盖同名文件(重下): mtime 最新且标题对得上的那个
            t_norm = normalize(title)
            scored = []
            for n in after:
                (d, _t), ft = split_name(os.path.splitext(n)[0])
                if t_norm and same_title(normalize(ft), t_norm):
                    scored.append((after[n], n))
            candidates = [n for _s, n in sorted(scored, reverse=True)]
        if not candidates:
            return None
        # 文件名带日期且标题最贴合的优先
        t_norm = normalize(title)
        candidates.sort(key=lambda n: (same_title(normalize(split_name(os.path.splitext(n)[0])[1]), t_norm),), reverse=True)
        fn = candidates[0]

        idx = load_index(download_dir)
        idx['items'][str(aid)] = {
            'file': fn,
            'title': title,
            'date': date,
            'size': after.get(fn, 0),
            'ts': int(time.time()),
        }
        save_index(download_dir, idx)
        return fn


def forget(download_dir, aid):
    """把 aid 从索引清单删掉(文件已不在时)."""
    with _lock:
        idx = load_index(download_dir)
        if str(aid) in idx['items']:
            idx['items'].pop(str(aid), None)
            save_index(download_dir, idx)
