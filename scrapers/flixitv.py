import re
from html import unescape
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from resources.lib import multiquest, log

SITE_ID       = 'flixitv'
SITE_NAME     = 'Flixitv'
SITE_DOMAIN   = 'flixitv-stream.eu'
TYPE          = 'both'
GLOBAL_SEARCH = True

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'

CATALOGUE = '/serie/'

_RE_CARD = re.compile(r'<a href="/serie/?\?v=([A-Za-z0-9]+)" class="(card-link|text-decoration-none)">(.*?)</a>', re.S)
_RE_CARD_IMAGE = re.compile(r'<img[^>]*\bsrc="([^"]+)"[^>]*\balt="([^"]*)"')
_RE_YEAR = re.compile(r'\s*\((19|20)\d{2}(?:\s*-\s*\d{2,4})?\)\s*$')
_RE_ROW = re.compile(r'<section class="mb-5">\s*(?:<hr>\s*)?<h2[^>]*>(.*?)</h2>(.*?)</section>', re.S)
_RE_SEASON = re.compile(r'href="\?v=[A-Za-z0-9]+(?:&amp;|&)s=(\d+)" class="card-link"')
_RE_EPISODE = re.compile(r'<a href="/watch/?\?v=([A-Za-z0-9]+)" class="link-light">\s*(\d+)\s*</a>\s*</td>\s*<td>\s*'
                         r'<a href="/watch/?\?v=\1" class="link-light">(.*?)</a>', re.S)
_RE_PLAYER = re.compile(r'<iframe[^>]+src="(https?://[^"/]+/video/embed/[0-9a-f]{32}/[^"]+)"', re.I)
_RE_QUALITY = re.compile(r'[._-](2160|1080|720|480)p[._-]', re.I)
_RE_SOURCE = re.compile(r'<source[^>]+src="(https?://[^"]+)"[^>]*type="video/mp4"', re.I)


def _base():
    return 'https://' + SITE_DOMAIN


def _at(path):
    return _base() + path


def _headers(referer=None):
    h = {'Accept-Language': 'de-DE,de;q=0.9,en;q=0.8', 'User-Agent': UA}
    if referer:
        h['Referer'] = referer
    return h


def _get(url, referer=None):
    for use_cf in (True, False):
        try:
            r = multiquest.get(url, headers=_headers(referer), timeout=15, use_cf=use_cf)
            r.raise_for_status()
            return r.text
        except Exception:
            log.error()
    return ''


def _post(url, data, referer=None):
    try:
        r = multiquest.post(url, data=data, headers=_headers(referer), timeout=15, use_cf=True, cookies=False)
        r.raise_for_status()
        return r.text
    except Exception:
        log.error()
        return ''


def _cleantitle(s):
    return re.sub(r'[^a-z0-9]', '', (s or '').lower())


def _absolute(url):
    url = unescape((url or '').strip())
    if not url:
        return ''
    if url.startswith('//'):
        return 'https:' + url
    if url.startswith('/'):
        return _base() + url
    return url


def _quality(text):
    m = _RE_QUALITY.search(text or '')
    if m:
        return {'2160': '4K', '1080': '1080p', '720': '720p', '480': '480p'}[m.group(1)]
    return 'HD'


def _host(url):
    try:
        name = (urlparse(url).hostname or '').replace('www.', '')
        return (name.split('.')[0] or 'Flixitv').capitalize()
    except Exception:
        return 'Flixitv'


def _with_param(url, key, value):
    url = url or ''
    sep = '&' if '?' in url else '?'
    return '%s%s%s=%s' % (url, sep, key, value)


def _cards(html, card_class=None):
    items = []
    seen = set()
    for token, cls, inner in _RE_CARD.findall(html or ''):
        if card_class and cls != card_class:
            continue
        if token in seen:
            continue
        image = _RE_CARD_IMAGE.search(inner)
        if not image:
            continue
        name = unescape(image.group(2)).strip()
        year = ''
        match = _RE_YEAR.search(name)
        if match:
            year = re.search(r'(19|20)\d{2}', match.group(0)).group(0)
            name = name[:match.start()].strip()
        if not name:
            continue
        texts = [t.strip() for t in re.split(r'<[^>]+>', inner) if t.strip()]
        is_series = bool(texts) and ('Folge' in texts[-1] or 'Serie' in texts[-1])
        seen.add(token)
        items.append({
            'title':       name,
            'year':        year,
            'url':         _at(CATALOGUE + '?v=' + token),
            'poster':      _absolute(image.group(1)),
            'plot':        ' ',
            'mediatype':   'tvshow' if is_series else 'movie',
            'next_func':   'get_seasons' if is_series else 'get_hosters',
            'is_playable': not is_series,
        })
    return items


def _rows(html):
    rows = []
    for label, block in _RE_ROW.findall(html or ''):
        label = unescape(re.sub(r'<[^>]+>', '', label)).strip()
        cards = _cards(block)
        if label and cards:
            rows.append((label, cards))
    return rows


def _episodes(html):
    episodes = []
    seen = set()
    for token, number, title in _RE_EPISODE.findall(html or ''):
        if token in seen:
            continue
        seen.add(token)
        episodes.append((_at('/watch?v=' + token), int(number), unescape(re.sub(r'<[^>]+>', '', title)).strip()))
    return episodes


def load(url='', params=None):
    if url:
        return _cards(_get(url, _base()))
    items = [{
        'title':       'Alle Filme & Serien',
        'url':         _at(CATALOGUE),
        'next_func':   'load',
        'is_playable': False,
    }]
    for label, cards in _rows(_get(_base())):
        items.append({
            'title':       label,
            'url':         'row:' + label,
            'poster':      cards[0].get('poster', ''),
            'next_func':   'load_row',
            'is_playable': False,
        })
    return items


def load_row(url='', params=None):
    label = url[4:] if (url or '').startswith('row:') else url
    rows = dict(_rows(_get(_base())))
    return rows.get(label, [])


def get_seasons(url='', params=None):
    html = _get(url or _base(), _base())
    seasons = sorted(set(int(s) for s in _RE_SEASON.findall(html or '')))
    if not seasons:
        return []
    return [{
        'title':       'Staffel %d' % s,
        'url':         url,
        'season':      s,
        'next_func':   'get_episodes',
        'is_playable': False,
    } for s in seasons]


def get_episodes(url='', params=None):
    season = int((params or {}).get('season', 0) or 0)
    if not season:
        return []
    episodes = _episodes(_get(_with_param(url, 's', season), _base()))
    if not episodes:
        return []
    return [{
        'title':       'S%02dE%02d %s' % (season, number, title),
        'url':         watch_url,
        'season':      season,
        'episode':     number,
        'plot':        ' ',
        'mediatype':   'episode',
        'next_func':   'get_hosters',
        'is_playable': True,
    } for watch_url, number, title in episodes]


def _query(text):
    text = (text or '').strip()
    parts = [p.strip() for p in re.split(r"['\u2018\u2019&:]", text)]
    query = max(parts, key=len) if len(parts) > 1 else text
    query = re.sub(r'\s*\((19|20)\d{2}\)\s*$', '', query).strip()
    return query[:20].strip()


def search(query='', params=None):
    query = _query(query)
    if len(query) < 3:
        return []
    return _cards(_post(_at(CATALOGUE), {'srh': query}, _base()), 'card-link')


def _watch_url(detail_url, season=0, episode=0):
    if '/watch' in (detail_url or ''):
        return detail_url
    page = _with_param(detail_url, 's', season or 1)
    episodes = _episodes(_get(page, detail_url))
    if not episodes:
        return ''
    if episode:
        for watch_url, number, title in episodes:
            if number == int(episode):
                return watch_url
    return episodes[0][0]


def _resolve_embed(embed_url):
    match = _RE_SOURCE.search(_get(embed_url, _base()) or '')
    return match.group(1) if match else ''


def _hosters(watch_url):
    html = _get(watch_url, _base())
    embeds = []
    for embed in _RE_PLAYER.findall(html or ''):
        if embed not in embeds:
            embeds.append(embed)
    if not embeds:
        return []
    resolved = {}
    with ThreadPoolExecutor(max_workers=min(4, len(embeds))) as pool:
        futures = {pool.submit(_resolve_embed, embed): embed for embed in embeds}
        for future in as_completed(futures):
            try:
                resolved[futures[future]] = future.result()
            except Exception:
                log.error()
    hosters = []
    seen = set()
    for embed in embeds:
        stream = resolved.get(embed, '')
        name = _host(embed)
        quality = _quality(embed)
        url = stream or embed
        if url in seen:
            continue
        seen.add(url)
        hosters.append((name, url, bool(stream), quality, 'de'))
    return hosters


def _find_url(title, year, is_series):
    if not title:
        return ''
    clean = _cleantitle(title)
    items = [i for i in search(title) if (i.get('mediatype') == 'tvshow') == bool(is_series)]
    for item in items:
        if clean and _cleantitle(item.get('title', '')) == clean:
            return item.get('url', '')
    fuzzy = [i for i in items if clean and clean in _cleantitle(i.get('title', ''))]
    if fuzzy:
        fuzzy.sort(key=lambda i: abs(len(_cleantitle(i.get('title', ''))) - len(clean)))
        return fuzzy[0].get('url', '')
    if year:
        same_year = [i for i in items if str(i.get('year', '')) == str(year)]
        if len(same_year) == 1:
            return same_year[0].get('url', '')
    return ''


def get_hosters(title='', year='', season=0, episode=0, imdb='', tmdb='', url='', params=None, **kwargs):
    if params:
        season = int(params.get('season', season) or 0)
        episode = int(params.get('episode', episode) or 0)
    season = int(season or 0)
    episode = int(episode or 0)
    if not url:
        url = _find_url(title, year, season > 0)
    if not url:
        return []
    watch_url = _watch_url(url, season, episode)
    if not watch_url:
        return []
    return _hosters(watch_url)
