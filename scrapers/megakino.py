# -*- coding: utf-8 -*-
import json
import re
import time
from urllib.parse import quote_plus, urlparse
from resources.lib import multiquest, log

SITE_ID          = 'megakino'
SITE_NAME        = 'Megakino'
SITE_DOMAIN      = 'megakino10.com'
TYPE             = 'both'
GLOBAL_SEARCH    = True
SCRAPER_TIMEOUT  = 25
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36'

_BASE_URL = None

_NAV_GENRE      = '__genre__'
_NAV_COLLECTION = '__collection__'


def _base():
    global _BASE_URL
    if not _BASE_URL:
        try:
            domain = multiquest.get(
                'https://raw.githubusercontent.com/mr-evil1/megakino/main/megakino-url.json',
                timeout=5
            ).json().get('url', SITE_DOMAIN)
            _BASE_URL = 'https://' + domain
        except Exception:
            _BASE_URL = 'https://' + SITE_DOMAIN
    return _BASE_URL


SITE_DOMAIN = _base().split("//")[1]


def _get(url, referer=None):
    headers = {
        'User-Agent':      _UA,
        'Accept':          'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'de-DE,de;q=0.9,en;q=0.8',
        'Referer':         referer or _base() + '/',
    }
    try:
        sess = multiquest.Session()
        r    = sess.get(url, headers=headers, timeout=10)
        r.raise_for_status()
        html = r.text
        if html and ('yg=token' in html or '?y=token' in html):
            tok_h = dict(headers)
            tok_h['X-Requested-With'] = 'XMLHttpRequest'
            tok_h['Referer'] = url
            sess.get(_base() + '/index.php?yg=token', headers=tok_h, timeout=10)
            time.sleep(0.5)
            html = sess.get(url, headers=headers, timeout=10).text
        return html if html and len(html) > 500 else ''
    except Exception:
        log.error()
        return ''


def _cleantitle(s):
    s = (s or '').lower()
    return re.sub(r'[^a-z0-9]', '', s)


def _lang_from_page(html):
    html = html or ''
    m = re.search(r'itemprop=["\']inLanguage["\'][^>]*content=["\']([^"\']*)["\']', html, re.I)
    if not m:
        m = re.search(r'content=["\']([^"\']*)["\'][^>]*itemprop=["\']inLanguage["\']', html, re.I)
    if m:
        val = m.group(1).strip().lower()
        if val.startswith('de') or 'deutsch' in val or 'german' in val:
            return 'de'
        if val.startswith('en') or 'engl' in val:
            return 'en'
        if val:
            return val[:2]
    title_m = re.search(r'<title[^>]*>([^<]+)</title>', html, re.I)
    title = title_m.group(1).upper() if title_m else ''
    if re.search(r'ENGLISH|ENGLISCH|\(EN\)|\bENG\b|\bOV\b|ORIGINALTON', title):
        return 'en'
    return 'de'


def _extract_hosters_from_page(page_url, season=0, episode=0):
    html    = _get(page_url, _base())
    quality = '1080p' if '1080' in html else '720p' if '720' in html else 'HD'
    sLang   = _lang_from_page(html)
    result  = []
    if episode:
        m = re.search(
            r'<select[^>]*\bid=["\']ep%d["\'][^>]*>(.*?)</select>' % episode,
            html, re.S
        )
        sel_inner = m.group(1) if m else ''
        links = re.findall(
            r'value=["\']((https?:)?//[^"\'<>\s]+)["\']',
            sel_inner
        )
        links = [l[0] for l in links if len(l[0]) > 10]
    else:
        links = re.findall(r'<iframe[^>]*(?:data-src|src)=["\']([^"\']+)["\']', html)
    for link in links:
        if 'youtube' in link:
            continue
        if link.startswith('//'):
            link = 'https:' + link
        try:
            host = re.sub(r'^www\.', '', urlparse(link).netloc).split('.')[0].capitalize()
            if host.lower() == 'watch':
                host = 'GXPlayer'
        except Exception:
            host = 'Stream'
        result.append(('%s | %s' % (host, quality), link, quality, sLang))
    return result


_SEASON_RX = re.compile(r'[\s\-\u2013:,]*(?:staffel|season)\s*0*(\d+)\s*$', re.I)


def _find_page_url(title, year, season=0):
    clean    = _cleantitle(title)
    short_clean = _cleantitle(re.split(r'\s*[\-\u2013:]\s*', title or '', 1)[0])
    year_str = str(year or '').strip()
    html     = _get(_base() + '/index.php?do=search&subaction=search&story=%s' % quote_plus(title))
    entries  = re.findall(
        r'<a[^>]*class="poster grid-item[^>]*href="([^"]+)"[^>]*>.*?alt="([^"]+)"', html, re.S
    )
    fallback = ''
    for s_url, s_name in entries:
        abs_url = s_url if s_url.startswith('http') else _base() + s_url
        name    = s_name.strip()
        sm      = _SEASON_RX.search(name)
        base    = _cleantitle(_SEASON_RX.sub('', name))

        title_match = (
            (clean and (clean in base or base in clean)) or
            (short_clean and len(short_clean) >= 4 and (short_clean in base or base in short_clean))
        )
        if not title_match:
            continue

        if season:
            if sm and int(sm.group(1)) == int(season):
                return abs_url
            if not sm and int(season) <= 1 and not fallback:
                fallback = abs_url
            continue

        if year_str and year_str in name:
            return abs_url
        if not fallback:
            fallback = abs_url

    return fallback


def get_hosters(title='', year='', season=0, episode=0, imdb='', tmdb='', url='', params=None):
    if params:
        season  = season  or int(params.get('season',  0))
        episode = episode or int(params.get('episode', 0))
    if url:
        raw = _extract_hosters_from_page(url, season, episode)
    else:
        page_url = _find_page_url(title, year, season)
        if not page_url:
            return []
        raw = _extract_hosters_from_page(page_url, season, episode)
    return [(name, link, False, quality, lang) for name, link, quality, lang in raw]


def get_episodes(url='', params=None):
    html   = _get(url)
    season = int((params or {}).get('season', 0)) or 1
    items  = []
    ep_opts = re.findall(
        r'<option\s+value=["\']ep(\d+)["\'][^>]*>([^<]+)</option>',
        html, re.S
    )
    if ep_opts:
        for ep_num_s, ep_name in ep_opts:
            ep_num = int(ep_num_s)
            items.append({
                'title':       ep_name.strip() or ('S%02dE%02d' % (season, ep_num)),
                'url':         url,
                'next_func':   'get_hosters',
                'is_playable': True,
                'mediatype':   'episode',
                'season':      season,
                'episode':     ep_num,
            })
        return items
    for ep_num_s, _ in re.findall(
        r'<select[^>]*\bid=["\']ep(\d+)["\'][^>]*>(.*?)</select>',
        html, re.S
    ):
        ep_num = int(ep_num_s)
        items.append({
            'title':       'S%02dE%02d' % (season, ep_num),
            'url':         url,
            'next_func':   'get_hosters',
            'is_playable': True,
            'mediatype':   'episode',
            'season':      season,
            'episode':     ep_num,
        })
    return items


def _abs_url(u):
    if not u:
        return ''
    if u.startswith('//'):
        return 'https:' + u
    if u.startswith('/'):
        return _base() + u
    return u


def _parse_entries(html):
    items   = []
    pattern_full = (
        r'<a[^>]*class="poster grid-item[^>]*href="([^"]+)"[^>]*>'
        r'.*?<img[^>]*data-src="([^"]+)"[^>]*alt="([^"]+)"[^>]*>'
        r'.*?<div class="poster__label">([^<]*)</div>'
        r'.*?<div class="poster__text[^>]*>([^<]*)</div>'
    )
    pattern_basic = r'<a[^>]*class="poster grid-item[^>]*href="([^"]+)"[^>]*>.*?<img[^>]*data-src="([^"]+)"[^>]*alt="([^"]+)"'
    results = re.findall(pattern_full, html, re.S)
    use_full = bool(results)
    if not use_full:
        results = re.findall(pattern_basic, html, re.S)
    for entry in results:
        s_url   = _abs_url(entry[0])
        s_thumb = _abs_url(entry[1])
        s_name  = entry[2].strip()
        s_desc  = entry[4].strip() if use_full and entry[4].strip() else s_name
        is_tv   = (
            any(x in s_url for x in ('/serials/', '/multfilm/')) or
            bool(re.search(r'staffel|season', s_name, re.I))
        )
        items.append({
            'title':       s_name,
            'url':         s_url,
            'poster':      s_thumb,
            'plot':        s_desc,
            'mediatype':   'tvshow' if is_tv else 'movie',
            'next_func':   'get_episodes' if is_tv else 'get_hosters',
            'is_playable': not is_tv,
        })
    return items


def _browse_entries(url):
    html  = _get(url)
    items = _parse_entries(html)
    m = re.search(
        r'<div[^>]*class="[^"]*pagination__btn-loader[^"]*"[^>]*>.*?<a href="([^"]+)"',
        html, re.S
    )
    if m:
        next_url = _abs_url(m.group(1))
        items.append({
            'title':       '[B]>>> Naechste Seite[/B]',
            'url':         next_url,
            'next_func':   'load',
            'is_playable': False,
        })
    return items


def _browse_genre(base_url):
    html  = _get(base_url)
    items = []
    m = re.search(
        r'<div[^>]*class="side-block__title"[^>]*>Genres</div>(.*?)</ul>\s*</div>',
        html, re.S
    )
    if m:
        for g_url, g_name in re.findall(r'href="([^"]+)">([^<]+)</a>', m.group(1)):
            items.append({
                'title':       g_name.strip(),
                'url':         _abs_url(g_url),
                'next_func':   'load',
                'is_playable': False,
            })
    return items


def _browse_collection(base_url):
    html  = _get(base_url)
    items = []
    m = re.search(
        r'<div[^>]*class="side-block__title"[^>]*>Sammlung</div>.*?'
        r'<div[^>]*class="[^"]*collection-scroll[^"]*"[^>]*>(.*?)</div>\s*</div>',
        html, re.S
    )
    if m:
        for c_url, c_name in re.findall(
            r'href="([^"]+)"[^>]*>.*?<div[^>]*class="custom-collection-title"[^>]*>([^<]+)</div>',
            m.group(1), re.S
        ):
            items.append({
                'title':       c_name.strip(),
                'url':         _abs_url(c_url),
                'next_func':   'load',
                'is_playable': False,
            })
    return items


def load(url='', params=None):
    if url == _NAV_GENRE:
        return _browse_genre(_base() + '/')
    if url == _NAV_COLLECTION:
        return _browse_collection(_base() + '/')
    if url:
        return _browse_entries(url)
    b = _base()
    return [
        {'title': '[ Suche nach ]',  'url': 'search',              'next_func': 'do_search', 'is_playable': False},
        {'title': 'Neu',             'url': b + '/',             'next_func': 'load',      'is_playable': False},
        {'title': 'Kino',            'url': b + '/kinofilme/',   'next_func': 'load',      'is_playable': False},
        {'title': 'Filme',           'url': b + '/films/',       'next_func': 'load',      'is_playable': False},
        {'title': 'Serien',          'url': b + '/serials/',     'next_func': 'load',      'is_playable': False},
        {'title': 'Anime',           'url': b + '/multfilm/',    'next_func': 'load',      'is_playable': False},
        {'title': 'Dokumentationen', 'url': b + '/documentary/', 'next_func': 'load',      'is_playable': False},
        {'title': 'Genre',           'url': _NAV_GENRE,          'next_func': 'load',      'is_playable': False},
        {'title': 'Sammlung',        'url': _NAV_COLLECTION,     'next_func': 'load',      'is_playable': False},
    ]


def search(query='', params=None, url=''):
    if isinstance(params, str):
        try:
            p_dict = json.loads(params)
        except Exception:
            p_dict = {}
    elif isinstance(params, dict):
        p_dict = params
    else:
        p_dict = {}

    if not query:
        query = p_dict.get('query') or p_dict.get('keyword') or p_dict.get('search') or ''
    if not query and isinstance(url, str) and url.lower() not in ('', 'search', 'suche'):
        query = url

    query = str(query or '').strip()
    if not query:
        return []

    search_url = '%s/index.php?do=search&subaction=search&story=%s' % (_base(), quote_plus(query))
    html = _get(search_url, referer=_base() + '/')
    items = _parse_entries(html)
    log.log('[megakino] search "%s": %d Treffer' % (query, len(items)))
    return items


def do_search(url='', params=None):
    try:
        import xbmcgui
        keyboard = xbmcgui.Dialog().input('Suche nach', type=xbmcgui.INPUT_ALPHANUM)
        if keyboard:
            return search(keyboard, params=params)
    except Exception:
        log.error()
    return []
