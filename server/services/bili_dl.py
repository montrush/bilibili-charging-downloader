# -*- coding: utf-8 -*-
"""B站视频解析+下载服务.

支持的链接类型:
- 视频: https://www.bilibili.com/video/BVxxx / avxxx
- 短链/微信分享: https://b23.tv/xxx (自动302解析)
- 合集:
  - https://space.bilibili.com/{mid}/channel/collectiondetail?sid={sid}
  - https://space.bilibili.com/{mid}/lists/{id}?type=series|season  (新版空间合集/列表页; type=series=视频列表走 /x/series, type=season=合集走 season API)
  - https://www.bilibili.com/video/BVxxx/?...&sid={sid}
- 文章: https://www.bilibili.com/read/cv{id}
- 图片/动态: https://t.bilibili.com/{id}, https://h.bilibili.com/{id}, https://www.bilibili.com/opus/{id}
"""
import os, re, json, subprocess, datetime

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BBDOWN = os.path.join(PROJ, 'BBDown.exe')  # Windows; Linux下用PATH中的BBDown
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
# ⭐文件名"时间在前, 标题在后" — 资源管理器按名称排序即是发布顺序.
# BBDown内置变量: <videoDate> = 视频发布时间(yyyy-MM-dd_HH-mm-ss), <videoTitle> = 视频标题
FILE_PATTERN = '<videoDate>_<videoTitle>'


def resolve_url(url):
    """短链/微信分享 -> 最终URL."""
    if not url:
        return url
    if not url.startswith('http'):
        url = 'https://' + url
    try:
        import requests
        r = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
        return r.url
    except Exception:
        return url


def detect_link_type(url):
    """识别链接类型: video/collection/article/image/unknown."""
    if not url:
        return 'unknown'
    resolved = resolve_url(url)
    lo = resolved.lower()
    if re.search(r'/read/cv\d+', lo):
        return 'article'
    if re.search(r'/(t|h|opus)/\d+', lo) or re.search(r'\b[th]\.bilibili\.com\b', lo):
        return 'image'
    if (re.search(r'/channel/collectiondetail', lo)
            or re.search(r'[?&]sid=\d+', lo)
            or re.search(r'space\.bilibili\.com/\d+/lists/\d+', lo)):
        return 'collection'
    if re.search(r'/video/(av\d+|bv\w+)', lo):
        return 'video'
    return 'unknown'


def extract_bvid(url):
    m = re.search(r'(BV\w+)', url)
    return m.group(1) if m else None


def extract_aid(url):
    m = re.search(r'av(\d+)', url, re.I)
    return m.group(1) if m else None


def extract_sid(url):
    m = re.search(r'[?&]sid=(\d+)', url)
    if m:
        return m.group(1)
    # 新版空间合集/列表页: space.bilibili.com/{mid}/lists/{id}?type=series|season
    # ⚠️ type=series 时 {id} 是 series_id(视频列表), type=season 时是 season_id(合集).
    # 两种 id 都是纯数字且可能撞号, 必须按 type 选 API, 否则会查到别人的合集(假阳性).
    m = re.search(r'space\.bilibili\.com/\d+/lists/(\d+)', url)
    return m.group(1) if m else None


def extract_list_type(url):
    """新版 lists 页 ?type= 参数: series(视频列表) / season(合集). 无则 None."""
    m = re.search(r'[?&]type=(series|season)\b', url, re.I)
    return m.group(1).lower() if m else None


def extract_mid(url):
    m = re.search(r'space\.bilibili\.com/(\d+)', url)
    return m.group(1) if m else None


def extract_cv_id(url):
    m = re.search(r'/read/cv(\d+)', url)
    return m.group(1) if m else None


def extract_dynamic_id(url):
    m = re.search(r'/(t|h|opus)/(\d+)', url)
    return m.group(2) if m else None


def bvid_to_aid(bvid):
    import requests
    r = requests.get('https://api.bilibili.com/x/web-interface/view',
                     params={'bvid': bvid}, headers=HEADERS, timeout=15)
    d = r.json()
    if d.get('code') == 0:
        return str(d['data']['aid'])
    return None


def get_video_info(aid, cookie=None):
    """查视频信息+UGC合集. 返回 dict."""
    import requests
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    r = requests.get('https://api.bilibili.com/x/web-interface/view',
                     params={'aid': aid}, headers=headers, timeout=15)
    d = r.json()
    if d.get('code') != 0:
        return None
    data = d['data']
    owner = data.get('owner', {})
    stat = data.get('stat', {})
    result = {
        'aid': str(aid),
        'bvid': data.get('bvid', ''),
        'title': data.get('title', ''),
        # ⭐是否充电专属(充电视频). B站 field: is_upower_exclusive
        'is_charging': bool(data.get('is_upower_exclusive')),
        'is_charging_preview': bool(data.get('is_upower_preview')),
        'pubdate': data.get('pubdate', 0),
        'date': datetime.datetime.fromtimestamp(data.get('pubdate', 0)).strftime('%Y-%m-%d') if data.get('pubdate') else '',
        'duration': data.get('duration', 0),
        'is_collection': False,
        'collection': None,
        # 状态窗口元数据
        'owner': owner.get('name', ''),
        'owner_mid': owner.get('mid', 0),
        'owner_face': owner.get('face', ''),
        'pic': (data.get('pic') or '').replace('http://', 'https://'),
        'desc': data.get('desc', ''),
        'tname': data.get('tname', '') or data.get('tname_v2', ''),
        'stat': {
            'view': stat.get('view', 0), 'danmaku': stat.get('danmaku', 0),
            'reply': stat.get('reply', 0), 'favorite': stat.get('favorite', 0),
            'coin': stat.get('coin', 0), 'share': stat.get('share', 0),
            'like': stat.get('like', 0),
        },
    }
    ugc = data.get('ugc_season')
    if ugc:
        eps = []
        for section in ugc.get('sections', []):
            for ep in section.get('episodes', []):
                arc = ep.get('arc', {})
                pubdate = arc.get('pubdate', 0)
                eps.append({
                    'aid': str(ep['aid']),
                    'bvid': ep.get('bvid', ''),
                    'title': ep['title'],
                    'date': datetime.datetime.fromtimestamp(pubdate).strftime('%Y-%m-%d') if pubdate else '',
                    'duration': arc.get('duration', 0),
                    # ⭐合集内单集不带充电标记(arc里没有该字段), None=未知, 前端按需批量补查
                    'is_charging': None,
                })
        ustat = ugc.get('stat', {})
        result['is_collection'] = True
        result['collection'] = {
            'season_id': ugc.get('id'),
            'title': ugc.get('title', ''),
            'episodes': eps,
            'cover': (ugc.get('cover') or '').replace('http://', 'https://'),
            'intro': ugc.get('intro', ''),
            'ep_count': ugc.get('ep_count', len(eps)),
            'stat': {
                'view': ustat.get('view', 0), 'danmaku': ustat.get('danmaku', 0),
                'reply': ustat.get('reply', 0), 'favorite': ustat.get('fav', 0),
                'coin': ustat.get('coin', 0), 'share': ustat.get('share', 0),
                'like': ustat.get('like', 0),
            },
        }
    return result


def fetch_collection_by_sid(sid, mid=None, cookie=None):
    """通过空间合集 sid 获取视频列表+合集元数据. 返回 {'archives': [...], 'meta': {...}}."""
    import requests
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie

    meta = {}
    # 查 season 元数据 (封面/简介/UP主mid)
    r = requests.get(
        'https://api.bilibili.com/x/polymer/web-space/seasons_archives_list',
        params={'season_id': sid, 'page_num': 1, 'page_size': 1},
        headers=headers, timeout=15,
    )
    try:
        meta = r.json().get('data', {}).get('meta', {}) or {}
    except Exception:
        pass
    if not mid:
        mid = meta.get('mid')

    if not mid:
        return None

    archives = []
    page_num = 1
    while True:
        r = requests.get(
            'https://api.bilibili.com/x/polymer/web-space/seasons_archives_list',
            params={'mid': mid, 'season_id': sid, 'page_num': page_num, 'page_size': 30},
            headers=headers, timeout=15,
        )
        d = r.json()
        if d.get('code') != 0:
            break
        items = d.get('data', {}).get('archives', [])
        if not items:
            break
        for item in items:
            pubdate = item.get('pubdate', 0)
            archives.append({
                'aid': str(item['aid']),
                'bvid': item.get('bvid', ''),
                'title': item.get('title', ''),
                'date': datetime.datetime.fromtimestamp(pubdate).strftime('%Y-%m-%d') if pubdate else '',
                'duration': item.get('duration', 0),
                'is_charging': None,   # 该接口无充电标记, 前端按需补查
            })
        if len(items) < 30:
            break
        page_num += 1

    return {'archives': archives, 'meta': meta}


def fetch_series_by_id(series_id, mid=None, cookie=None):
    """通过 视频列表(series) series_id 获取视频列表+元数据. 返回 {'archives':[...], 'meta':{}}.

    对应新版空间页 space.bilibili.com/{mid}/lists/{id}?type=series (老"视频列表").
    接口为旧的 /x/series/* (polymer/web-space 的 series 接口已下线返回HTML).
    """
    import requests
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    if mid:
        headers['Referer'] = f'https://space.bilibili.com/{mid}/lists/{series_id}?type=series'

    meta = {}
    try:
        r = requests.get('https://api.bilibili.com/x/series/series',
                         params={'series_id': series_id}, headers=headers, timeout=15)
        meta = r.json().get('data', {}).get('meta', {}) or {}
    except Exception:
        pass
    if not mid:
        mid = meta.get('mid')
    if not mid:
        return None

    archives = []
    pn = 1
    while True:
        r = requests.get('https://api.bilibili.com/x/series/archives',
                         params={'mid': mid, 'series_id': series_id, 'pn': pn, 'ps': 30},
                         headers=headers, timeout=15)
        d = r.json()
        if d.get('code') != 0:
            break
        items = d.get('data', {}).get('archives', [])
        if not items:
            break
        for item in items:
            pubdate = item.get('pubdate', 0)
            archives.append({
                'aid': str(item['aid']),
                'bvid': item.get('bvid', ''),
                'title': item.get('title', ''),
                'date': datetime.datetime.fromtimestamp(pubdate).strftime('%Y-%m-%d') if pubdate else '',
                'duration': item.get('duration', 0),
                'is_charging': None,   # 该接口无充电标记, 前端按需补查
            })
        if len(items) < 30:
            break
        pn += 1

    return {'archives': archives, 'meta': meta}


def fetch_article_info(cv_id):
    """获取专栏文章信息."""
    import requests
    r = requests.get('https://api.bilibili.com/x/article/viewinfo',
                     params={'id': cv_id}, headers=HEADERS, timeout=15)
    d = r.json()
    if d.get('code') != 0:
        return None
    data = d['data']
    stats = data.get('stats', {})
    return {
        'cv_id': cv_id,
        'title': data.get('title', ''),
        'author': data.get('author_name', ''),
        'banner_url': data.get('banner_url', ''),
        'summary': data.get('summary', ''),
        'words': data.get('words', 0),
        'view': stats.get('view', 0),
    }


def fetch_image_info(dynamic_id):
    """获取动态/图片信息."""
    import requests
    r = requests.get('https://api.bilibili.com/x/polymer/web-dynamic/v1/detail',
                     params={'id': dynamic_id}, headers=HEADERS, timeout=15)
    d = r.json()
    if d.get('code') != 0:
        return None
    item = d.get('data', {}).get('item', {})
    modules = item.get('modules', {})
    module_author = modules.get('module_author', {})
    module_dynamic = modules.get('module_dynamic', {})
    desc = module_dynamic.get('desc', {})
    major = module_dynamic.get('major', {})
    pics = []
    if major:
        if 'opus' in major:
            for pic in major.get('opus', {}).get('pics', []):
                pics.append(pic.get('url', ''))
        elif 'draw' in major:
            for pic in major.get('draw', {}).get('items', []):
                pics.append(pic.get('src', ''))
    return {
        'dynamic_id': dynamic_id,
        'author': module_author.get('name', ''),
        'content': desc.get('text', ''),
        'pictures': pics,
    }


def parse_link(url, cookie=None):
    """统一解析入口.

    返回包含 link_type 的 dict, 识别失败返回 None.
    """
    if not url:
        return None

    resolved = resolve_url(url)
    link_type = detect_link_type(resolved)
    result = {
        'link_type': link_type,
        'raw_url': url,
        'resolved_url': resolved,
    }

    if link_type == 'article':
        cv_id = extract_cv_id(resolved)
        info = fetch_article_info(cv_id) if cv_id else None
        result.update({
            'title': info.get('title', '') if info else '专栏文章',
            'article_info': info or {},
            'message': '识别为专栏文章，暂不支持下载',
        })
        return result

    if link_type == 'image':
        dynamic_id = extract_dynamic_id(resolved)
        info = fetch_image_info(dynamic_id) if dynamic_id else None
        content = (info or {}).get('content', '')
        result.update({
            'title': (content[:50] + '...') if len(content) > 50 else (content or '图片动态'),
            'image_info': info or {},
            'message': '识别为图片动态，暂不支持下载',
        })
        return result

    # 视频 / 合集
    sid = extract_sid(resolved)
    mid = extract_mid(resolved)
    bvid = extract_bvid(resolved)
    aid = extract_aid(resolved)

    if not aid and bvid:
        aid = bvid_to_aid(bvid)

    if sid:
        # /lists/{id}?type=series => 视频列表(series_id); 其余 => 合集(season_id)
        # ⚠️ series_id 与 season_id 都是纯数字可能撞号, 必须按 type 选 API.
        is_series = (extract_list_type(resolved) == 'series'
                     and re.search(r'space\.bilibili\.com/\d+/lists/\d+', resolved))
        if is_series:
            coll = fetch_series_by_id(sid, mid=mid, cookie=cookie)
            kind_label = '视频列表'
        else:
            coll = fetch_collection_by_sid(sid, mid=mid, cookie=cookie)
            kind_label = '空间合集'
        if coll and coll.get('archives'):
            episodes = coll['archives']
            meta = coll.get('meta') or {}
            coll_title = meta.get('name') or f'{kind_label} #{sid}'
            result.update({
                'aid': '',
                'bvid': bvid or '',
                'title': coll_title,
                'date': '',
                'duration': 0,
                'is_collection': True,
                'owner_mid': meta.get('mid', 0),
                'collection': {
                    'season_id': sid,
                    'title': coll_title,
                    'episodes': episodes,
                    'cover': (meta.get('cover') or '').replace('http://', 'https://'),
                    'intro': meta.get('description', ''),
                    'ep_count': meta.get('total', len(episodes)),
                    'stat': {},
                },
                'message': f'识别为{kind_label}，共 {len(episodes)} 个视频',
            })
            return result
        # sid 匹配但拿不到合集, 可能是过期/无效 sid, 降级为普通视频
        result['link_type'] = 'video'

    if aid:
        info = get_video_info(aid, cookie)
        if info:
            result.update(info)
            if info.get('is_collection'):
                result['link_type'] = 'collection'
                result['message'] = f"识别为UGC合集，共 {len(info.get('collection', {}).get('episodes', []))} 个视频"
            else:
                result['link_type'] = 'video'
                result['message'] = '识别为视频'
            return result

    # 能识别类型但拿不到详情, 返回基础信息
    result['message'] = '链接类型已识别，但无法获取详情'
    return result


# 兼容旧接口
parse_aid = lambda url: parse_link(url, cookie=None)


def find_bbdown():
    """找BBDown可执行文件."""
    if os.path.exists(BBDOWN):
        return BBDOWN
    import shutil
    for name in ['BBDown', 'BBDown.exe', 'bbdown']:
        p = shutil.which(name)
        if p:
            return p
    return None


def _read_log_tail(path, limit=600):
    """读BBDown输出末尾几行, 作为失败原因(BBDown控制台编码可能是UTF-8, 也可能是GBK)."""
    try:
        with open(path, 'rb') as f:
            data = f.read()[-16384:]
    except OSError:
        return ''
    if not data:
        return ''
    text = None
    for enc in ('utf-8', 'gbk'):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = data.decode('utf-8', 'replace')
    lines = [ln.strip() for ln in text.replace('\r', '\n').split('\n') if ln.strip()]
    return ' | '.join(lines[-4:])[-limit:]


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def download_one(aid, download_dir, cookie=None, on_proc=None, should_abort=None, attempts=2):
    """下载单个视频. 返回 (success, error_msg).

    on_proc: Popen创建后回调(任务管理器持有进程句柄, 暂停时kill).
    should_abort: 返回True时不再重试(用户暂停/任务被删).
    attempts: 失败重试次数. BBDown偶发 exit=1(CDN抖动/分片校验失败),
              自动重试一次能把"假失败"救回来; 真错误仍会失败并带上BBDown日志尾巴.
    """
    bbdown = find_bbdown()
    if not bbdown:
        return False, 'BBDown not found'
    os.makedirs(download_dir, exist_ok=True)
    cmd = [bbdown, f'av{aid}', '--work-dir', download_dir, '-F', FILE_PATTERN, '-p', 'ALL']
    if cookie:
        cmd += ['-c', cookie]

    import tempfile, time as _t
    last_err = 'unknown'
    for attempt in range(1, max(1, int(attempts)) + 1):
        if should_abort and should_abort():
            return False, 'aborted'
        log_path = os.path.join(tempfile.gettempdir(), f'bili_dl_{aid}_{os.getpid()}.log')
        rc = None
        try:
            # ⭐失败诊断: 不再把BBDown输出丢进DEVNULL — 失败时把日志尾巴带回去,
            # 否则前端只能显示"exit=1", 用户没法判断是网络、权限还是文件问题.
            with open(log_path, 'wb') as logf:
                proc = subprocess.Popen(cmd, cwd=PROJ, stdout=logf, stderr=subprocess.STDOUT)
                if on_proc:
                    on_proc(proc)
                try:
                    # 超时放宽到1小时: 充电视频可能很长/断链慢速重试
                    rc = proc.wait(timeout=3600)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    rc = 'timeout'
            if rc == 0:
                _remove_quietly(log_path)
                return True, None
            tail = _read_log_tail(log_path)
            last_err = f'{rc}' + (f': {tail}' if tail else '')
            _remove_quietly(log_path)
        except Exception as e:
            last_err = str(e) or e.__class__.__name__
            _remove_quietly(log_path)
        if attempt < attempts and not (should_abort and should_abort()):
            _t.sleep(3)      # 给CDN/网络一点恢复时间再试
    return False, last_err


# ====================== v1.0.11: 按UP主下载全部投稿 ======================

def _parse_length(s):
    """B站投稿列表 length 字段是 "mm:ss" / "hh:mm:ss" 字符串 → 秒数."""
    try:
        parts = [int(x) for x in str(s).split(':')]
        sec = 0
        for p in parts:
            sec = sec * 60 + p
        return sec
    except Exception:
        return 0


def fetch_space_owner(mid, cookie=None):
    """UP主资料(名字/头像/粉丝), 供状态窗口展示. card接口无需wbi."""
    import requests
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    headers['Referer'] = f'https://space.bilibili.com/{mid}/upload/video'
    try:
        r = requests.get('https://api.bilibili.com/x/web-interface/card',
                         params={'mid': mid}, headers=headers, timeout=15)
        d = r.json()
        if d.get('code') == 0:
            c = d.get('data', {}).get('card', {}) or {}
            return {'name': c.get('name', ''), 'face': (c.get('face') or '').replace('http://', 'https://'),
                    'sign': c.get('sign', ''),
                    'fans': (d.get('data', {}).get('follower') or 0)}
    except Exception:
        pass
    return None


def fetch_space_videos(mid, cookie=None, max_pages=200):
    """UP主全部投稿(x/space/wbi/arc/search 分页抓全, 每页50, 新→旧).

    返回 {'owner':{name,face,sign,fans}, 'total':n, 'videos':[{aid,bvid,title,date,duration,pic,play}]}
    或 None(接口失败). WBI签名失败(-403)自动刷新key重试一次.
    """
    import requests, time as _t
    from . import wbi
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    headers['Referer'] = f'https://space.bilibili.com/{mid}/upload/video'

    def _page(pn, refresh=False):
        if refresh:
            wbi.invalidate_wbi_keys()
        base = {'mid': mid, 'pn': pn, 'ps': 50, 'tid': 0, 'keyword': '',
                'order': 'pubdate', 'platform': 'web', 'web_location': '1550101'}
        params = wbi.sign_wbi(base, headers)
        r = requests.get('https://api.bilibili.com/x/space/wbi/arc/search',
                         params=params, headers=headers, timeout=20)
        d = r.json()
        if d.get('code') != 0:
            return None, d.get('code')
        return d.get('data') or {}, 0

    videos = []
    total = None
    for pn in range(1, max_pages + 1):
        data, code = _page(pn)
        if data is None and code == -403:
            data, code = _page(pn, refresh=True)   # key过期重签一次
        if data is None:
            break
        if total is None:
            total = int((data.get('page') or {}).get('count') or 0)
        lst = data.get('list') or {}
        vlist = lst.get('vlist', []) if isinstance(lst, dict) else (lst or [])
        if not vlist:
            break
        for v in vlist:
            videos.append({
                'aid': str(v.get('aid', '')),
                'bvid': v.get('bvid', ''),
                'title': v.get('title', ''),
                'date': datetime.datetime.fromtimestamp(v.get('created', 0)).strftime('%Y-%m-%d') if v.get('created') else '',
                'duration': _parse_length(v.get('length', 0)),
                'pic': (v.get('pic') or '').replace('http://', 'https://'),
                'play': v.get('play', 0),
                # ⭐空间投稿列表自带充电标记(is_charging_arc + elec_arc_badge="充电专属"),
                # 不需要再逐个请求视频详情, 205个投稿筛选充电视频是0额外请求.
                'is_charging': bool(v.get('is_charging_arc')),
            })
        if total and len(videos) >= total:
            break
        # ⚠arc/search 的 page 字段只有 pn/ps/count 无 pages, 终止条件=取满total或vlist空(上方)
        _t.sleep(0.25)   # 翻页限速礼貌间隔
    if not videos:
        return None
    owner = fetch_space_owner(mid, cookie) or {'name': '', 'face': '', 'sign': '', 'fans': 0}
    return {'owner': owner, 'total': total or len(videos), 'videos': videos}

# ====================== 充电专属视频识别 ======================

import threading as _threading

_CHARGE_CACHE = {}        # aid -> bool (进程内缓存, 同一aid不重复请求)
_CHARGE_LOCK = _threading.Lock()


def clear_charging_cache():
    with _CHARGE_LOCK:
        _CHARGE_CACHE.clear()


def _charging_of(aid, cookie=None, retries=2):
    """单个aid是否充电专属. 返回 True/False; 接口失败返回 None(未知, 不误判)."""
    import requests, time as _t
    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    headers['Referer'] = 'https://www.bilibili.com/'
    for attempt in range(retries):
        try:
            r = requests.get('https://api.bilibili.com/x/web-interface/view',
                             params={'aid': aid}, headers=headers, timeout=15)
            d = r.json()
            if d.get('code') == 0:
                return bool((d.get('data') or {}).get('is_upower_exclusive'))
            if d.get('code') in (-412, -799):
                _t.sleep(1.0 * (attempt + 1))   # 被限流: 退避后重试
                continue
            return None
        except Exception:
            _t.sleep(0.5)
    return None


def fetch_charging_flags(aids, cookie=None, workers=4):
    """批量查充电专属 -> {aid: True/False}; 查不到的aid不出现在结果里(=未知).

    只有 /x/web-interface/view 的 is_upower_exclusive 对单集有效:
    - 空间投稿列表: 自带 is_charging_arc, 不需调本函数
    - UGC合集/空间合集: 接口无该字段, 走本函数按需补查
    """
    from concurrent.futures import ThreadPoolExecutor
    aids = [str(a) for a in (aids or []) if a]
    todo = []
    out = {}
    with _CHARGE_LOCK:
        for a in aids:
            if a in _CHARGE_CACHE:
                out[a] = _CHARGE_CACHE[a]
            else:
                todo.append(a)
    if todo:
        def _work(a):
            return a, _charging_of(a, cookie)
        with ThreadPoolExecutor(max_workers=max(1, min(8, workers))) as ex:
            for a, flag in ex.map(_work, todo):
                if flag is None:
                    continue
                out[a] = flag
                with _CHARGE_LOCK:
                    _CHARGE_CACHE[a] = flag
    return out
