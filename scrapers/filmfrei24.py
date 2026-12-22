import base64
import re
import time
from urllib.parse import quote, quote_plus, parse_qs, urlparse

from resources.lib import multiquest, log

SITE_ID       = 'filmfrei24'
SITE_NAME     = 'FilmFrei24'
SITE_DOMAIN   = 'filmfrei24.com'
TYPE          = 'both'
GLOBAL_SEARCH = True
ACTIVE        = True

_URL_MAIN = 'https://' + SITE_DOMAIN
_URL_API  = _URL_MAIN + '/beta/api.php'
_URL_IMG  = _URL_MAIN + '/api/image.php'

_PAGE_SIZE   = 60
_CACHE       = {}
_CAT_TTL     = 1800
_SER_TTL     = 900
_EXTRA_TTL   = 3600
_RE_ITEM_URL = re.compile(r'/ff/(f|s)/([^/?#]+)')


def _headers(referer=None):
    h = {'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'de-DE,de;q=0.9,en;q=0.8'}
    h['Referer'] = referer or _URL_MAIN + '/'
    return h


def _get_json(url):
    try:
        r = multiquest.get(url, headers=_headers(), timeout=25, use_cf=True)
        r.raise_for_status()
        if hasattr(r, 'json'):
            return r.json()
        import json
        return json.loads(r.text)
    except Exception:
        log.error()
        return None


def _catalog():
    now = time.time()
    hit = _CACHE.get('cat')
    if hit and now < hit[0]:
        return hit[1]
    d = _get_json(_URL_API + '?q=catalog&part=core') or {}
    cat = {
        'films':  d.get('films') or [],
        'series': d.get('series') or [],
        'top10':  d.get('top10') or [],
    }
    _CACHE['cat'] = (now + (_CAT_TTL if cat['films'] or cat['series'] else 120), cat)
    return cat


def _extra():
    now = time.time()
    hit = _CACHE.get('extra')
    if hit and now < hit[0]:
        return hit[1]
    d = _get_json(_URL_API + '?q=catalog&part=extra') or {}
    if not isinstance(d, dict):
        d = {}
    _CACHE['extra'] = (now + (_EXTRA_TTL if d else 120), d)
    return d


def _series(sid):
    key = 'ser:' + sid
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now < hit[0]:
        return hit[1]
    d = _get_json(_URL_API + '?q=series&id=' + quote(sid, safe='')) or {}
    if not isinstance(d, dict):
        d = {}
    _CACHE[key] = (now + (_SER_TTL if d.get('ok') else 120), d)
    return d


def _play(kind, ident, season=0, ep=0):
    url = _URL_API + '?q=play&type=%s&id=%s' % (kind, quote(ident, safe=''))
    if kind == 's':
        url += '&season=%d&ep=%d' % (int(season), int(ep))
    return _get_json(url) or {}


def _norm(s):
    s = (s or '').lower()
    for a, b in (('ä', 'a'), ('ö', 'o'), ('ü', 'u'), ('ß', 'ss'), ('é', 'e'), ('è', 'e'), ('ê', 'e'), ('á', 'a'), ('à', 'a'), ('í', 'i'), ('ó', 'o'), ('ú', 'u')):
        s = s.replace(a, b)
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def _cleantitle(s):
    return re.sub(r'[^a-z0-9]', '', _norm(s))


def _poster(raw):
    raw = (raw or '').strip()
    if not raw:
        return ''
    if raw.startswith('http'):
        return raw
    if raw.startswith('~'):
        i = raw.rfind('|')
        path = raw[1:i] if i > 0 else raw[1:]
        w = raw[i + 1:] if i > 0 else '500'
        full = 'https://image.tmdb.org/t/p/' + path
        b = base64.urlsafe_b64encode(full.encode('utf-8')).decode('ascii').rstrip('=')
        return _URL_IMG + '?u=' + b + '&w=' + w
    return ''


def _item_url(kind, ident):
    return _URL_MAIN + '/ff/' + kind + '/' + quote(ident, safe='')


def _parse_item_url(url):
    m = _RE_ITEM_URL.search(url or '')
    if m:
        return m.group(1), m.group(2)
    return '', ''


def _list_url(kind='f', page=1, genre='', sort='added'):
    q = 't=%s&p=%d&s=%s' % (kind, int(page), sort)
    if genre:
        q += '&g=' + quote(genre, safe='')
    return _URL_MAIN + '/ff/list?' + q


def _kind_of(it):
    t = (it.get('t') or '').lower()
    if t in ('f', 's'):
        return t
    return 's' if 'seasons' in it else 'f'


def _entry_item(it, extra):
    kind = _kind_of(it)
    ident = str(it.get('id') or '')
    desc = ''
    if extra:
        val = extra.get(kind + ':' + ident)
        if isinstance(val, (list, tuple)) and val:
            desc = val[0] or ''
        elif isinstance(val, str):
            desc = val
    if not desc:
        desc = it.get('desc') or ''
    item = {
        'title':       (it.get('title') or '').strip(),
        'url':         _item_url(kind, ident),
        'poster':      _poster(it.get('poster') or it.get('card')),
        'plot':        desc,
        'year':        str(it.get('year') or ''),
        'mediatype':   'tvshow' if kind == 's' else 'movie',
        'next_func':   'get_seasons' if kind == 's' else 'get_hosters',
        'is_playable': kind != 's',
    }
    try:
        if it.get('rating'):
            item['rating'] = float(it['rating'])
    except (TypeError, ValueError):
        pass
    if it.get('soon'):
        item['is_future'] = True
    return item


def _entries(kind='f', genre='', sort='added'):
    cat = _catalog()
    if sort == 'top':
        by = {'f:' + str(f.get('id')): f for f in cat['films']}
        by.update({'s:' + str(s.get('id')): s for s in cat['series']})
        entries = [by[k] for k in cat['top10'] if k in by]
    else:
        if kind == 's':
            entries = list(cat['series'])
        elif kind == 'f':
            entries = list(cat['films'])
        else:
            entries = list(cat['films']) + list(cat['series'])
        if sort == 'title':
            entries.sort(key=lambda x: _norm(x.get('title')))
        else:
            entries.sort(key=lambda x: str(x.get('added') or ''), reverse=True)
    if genre:
        g = _norm(genre)
        entries = [it for it in entries if any(_norm(x) == g for x in (it.get('genres') or []))]
    return entries


def load(url='', params=None):
    if url:
        return _show_list(url)
    return [
        {'title': 'Filme',    'url': _list_url('f', 1, '', 'added'),  'next_func': 'load', 'is_playable': False},
        {'title': 'Serien',   'url': _list_url('s', 1, '', 'added'),  'next_func': 'load', 'is_playable': False},
        {'title': 'Top 10',   'url': _list_url('f', 1, '', 'top'),    'next_func': 'load', 'is_playable': False},
        {'title': 'Neu',      'url': _list_url('a', 1, '', 'added'),  'next_func': 'load', 'is_playable': False},
        {'title': 'Genres',   'url': _URL_MAIN + '/ff/genres',        'next_func': 'showGenres', 'is_playable': False},
        {'title': 'Suche',    'url': _URL_MAIN + '/ff/search',        'next_func': 'search', 'is_playable': False},
    ]


def _show_list(url):
    qs = parse_qs(urlparse(url or '').query)
    kind = (qs.get('t') or ['f'])[0]
    genre = (qs.get('g') or [''])[0]
    sort = (qs.get('s') or ['added'])[0]
    try:
        page = max(1, int((qs.get('p') or ['1'])[0]))
    except ValueError:
        page = 1
    entries = _entries(kind, genre, sort)
    if not entries:
        return []
    start = (page - 1) * _PAGE_SIZE
    chunk = entries[start:start + _PAGE_SIZE]
    if not chunk:
        return []
    extra = _extra()
    items = [_entry_item(it, extra) for it in chunk]
    if start + _PAGE_SIZE < len(entries):
        items.append({
            'title':       '[B]Nächste Seite »[/B]',
            'url':         _list_url(kind, page + 1, genre, sort),
            'poster':      '',
            'is_playable': False,
            'next_func':   'load',
        })
    return items


def showGenres(url='', params=None):
    cat = _catalog()
    seen = {}
    for it in list(cat['films']) + list(cat['series']):
        for g in (it.get('genres') or []):
            g = (g or '').strip()
            if g:
                seen[g] = seen.get(g, 0) + 1
    return [
        {'title': '%s (%d)' % (g, n), 'url': _list_url('a', 1, g, 'added'), 'is_playable': False, 'next_func': 'load'}
        for g, n in sorted(seen.items(), key=lambda x: _norm(x[0]))
    ]


def search(query='', url='', params=None):
    if not query:
        try:
            import xbmcgui
            query = xbmcgui.Dialog().input('FilmFrei24 Suche').strip()
        except Exception:
            pass
    if not query:
        return []
    words = [w for w in _norm(query).split() if w]
    if not words:
        return []
    cat = _catalog()
    extra = _extra()
    hits = []
    for it in list(cat['films']) + list(cat['series']):
        ct = _norm(it.get('title'))
        if all(w in ct for w in words):
            hits.append(it)
    hits.sort(key=lambda x: (0 if _cleantitle(x.get('title')) == _cleantitle(query) else 1, _norm(x.get('title'))))
    return [_entry_item(it, extra) for it in hits[:120]]


def get_details(url='', params=None):
    kind, ident = _parse_item_url(url)
    if not ident:
        return {}
    extra = _extra()
    val = extra.get(kind + ':' + ident)
    if isinstance(val, (list, tuple)) and val and val[0]:
        return {'plot': val[0]}
    if isinstance(val, str) and val:
        return {'plot': val}
    return {}


def get_seasons(url='', params=None):
    kind, ident = _parse_item_url(url)
    if not ident:
        return []
    d = _series(ident)
    seasons = d.get('seasons') or []
    items = []
    for s in seasons:
        try:
            n = int(s.get('n') or 0)
        except (TypeError, ValueError):
            continue
        if not n:
            continue
        items.append({
            'title':       'Staffel %d' % n,
            'url':         url,
            'season':      n,
            'next_func':   'get_episodes',
            'is_playable': False,
        })
    return items


def get_episodes(url='', params=None):
    kind, ident = _parse_item_url(url)
    if not ident:
        return []
    try:
        season = int((params or {}).get('season', 0) or 0)
    except (TypeError, ValueError):
        season = 0
    if not season:
        return []
    d = _series(ident)
    eps = []
    for s in (d.get('seasons') or []):
        try:
            if int(s.get('n') or 0) == season:
                eps = s.get('episodes') or []
                break
        except (TypeError, ValueError):
            continue
    items = []
    for ep in eps:
        try:
            n = int(ep.get('n') or 0)
        except (TypeError, ValueError):
            continue
        if not n or ep.get('ok') is False:
            continue
        title = 'S%02dE%02d' % (season, n)
        if ep.get('title'):
            title += ' ' + ep['title']
        items.append({
            'title':       title,
            'url':         url,
            'season':      season,
            'episode':     n,
            'plot':        ep.get('desc') or '',
            'poster':      _poster(ep.get('thumb') or ''),
            'mediatype':   'episode',
            'next_func':   'get_hosters',
            'is_playable': True,
        })
    return items


def _find(want, title, year):
    if not title:
        return ''
    cat = _catalog()
    pool = cat['series'] if want == 's' else cat['films']
    base = re.sub(r'\s*\(?\b(19|20)\d{2}\b\)?\s*$', '', title or '').strip()
    want_ct = _cleantitle(base)
    if not want_ct:
        return ''
    best_id = ''
    best_score = 0
    for it in pool:
        ct = _cleantitle(it.get('title'))
        if not ct:
            continue
        if ct == want_ct:
            score = 3
        elif ct.startswith(want_ct) or want_ct.startswith(ct):
            score = 2
        elif want_ct in ct or ct in want_ct:
            score = 1
        else:
            continue
        iy = str(it.get('year') or '')
        if year and iy:
            try:
                if abs(int(year) - int(iy)) > 1:
                    continue
            except (TypeError, ValueError):
                pass
            if iy == str(year):
                score += 1
        if score > best_score:
            best_score = score
            best_id = str(it.get('id') or '')
            if score >= 4:
                break
    return best_id


def get_hosters(title='', year='', season=0, episode=0, imdb='', tmdb='', url='', params=None, **kwargs):
    if params:
        season = params.get('season', season or 0)
        episode = params.get('episode', episode or 0)
    try:
        season = int(season or 0)
        episode = int(episode or 0)
    except (TypeError, ValueError):
        season = 0
        episode = 0
    kind, ident = _parse_item_url(url)
    if not ident:
        want = 's' if (season and episode) else 'f'
        ident = _find(want, title, year)
        kind = want if ident else ''
    if not ident:
        return []
    if kind == 's':
        if not (season and episode):
            return []
        d = _play('s', ident, season, episode)
    else:
        d = _play('f', ident)
    if not isinstance(d, dict) or not d.get('ok'):
        return []
    src = (d.get('src') or '').strip()
    if not src:
        return []
    return [('FilmFrei24', src, True, 'HD', 'de')]
