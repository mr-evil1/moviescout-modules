import re
import datetime
import html as _html
from urllib.parse import quote, urlparse, urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed
from resources.lib import multiquest, log

SITE_ID       = 'aniworld'
SITE_NAME     = 'AniWorld'
SITE_DOMAIN   = 'aniworld.to'
TYPE          = 'both'
GLOBAL_SEARCH = True

_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'

_LANGS = {
    '1': ('DE', 'de'),
    '2': ('EN-SUB', 'sub'),
    '3': ('SUB', 'sub'),
}

_SORTS = (
    ('Name A-Z', 'name_asc'),
    ('Name Z-A', 'name_desc'),
    ('Neueste Aktualisierung', 'latest'),
    ('Veröffentlichungsdatum', 'release'),
    ('Meiste Bewertungen', 'ratings_desc'),
)

_LANG_PAGES = (
    ('Deutsch Dub', '/genre/ger'),
    ('Deutsch Sub', '/genre/gersub'),
    ('Englisch Sub', '/genre/engsub'),
)

_TRENDING = (
    ('Aktuell', 'now'),
    ('Heute', 'today'),
    ('Woche', 'week'),
    ('Monat', 'month'),
)

_BYSE_DOMAINS = ('bysezejataos.com',)

_KATALOG_CACHE = {}


def _base():
    return 'https://' + SITE_DOMAIN


def _abs(href):
    if not href:
        return ''
    if href.startswith('//'):
        return 'https:' + href
    if href.startswith('/'):
        return _base() + href
    return href


def _txt(s):
    s = re.sub(r'<[^>]+>', ' ', s or '')
    return re.sub(r'\s+', ' ', _html.unescape(s)).strip()


def _attr(tag, name):
    m = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', tag)
    return _html.unescape(m.group(1)) if m else ''


def _cleantitle(s):
    return re.sub(r'[^a-z0-9]', '', (s or '').lower())


def _strip_tags_label(s):
    return re.sub(r'\[.*?\]', '', s or '')


def _get(url, referer=None):
    headers = {'User-Agent': _UA, 'Accept-Language': 'de-DE,de;q=0.9'}
    if referer:
        headers['Referer'] = referer
    try:
        r = multiquest.get(url, headers=headers, timeout=10)
        r.raise_for_status()
        return r.text
    except Exception:
        log.error()
        return ''


def _between(html, start, *ends):
    i = html.find(start)
    if i < 0:
        return ''
    j = len(html)
    for e in ends:
        k = html.find(e, i + len(start))
        if k >= 0 and k < j:
            j = k
    return html[i:j]


def _img(block):
    for pat in (r'<img[^>]*?\sdata-src="([^"]+)"', r'<img[^>]*?\ssrc="(?!data:)([^"]+)"'):
        m = re.search(pat, block)
        if m:
            return _abs(_html.unescape(m.group(1)))
    return ''


def _slug_title(href):
    slug = href.rstrip('/').split('/')[2] if href.count('/') >= 2 else href
    return slug.replace('-', ' ').title()


def _entry(title, url, poster='', mediatype='tvshow'):
    item = {
        'title':       title,
        'url':         url,
        'mediatype':   mediatype,
        'next_func':   'load',
        'is_playable': False,
    }
    if poster:
        item['poster'] = poster
    return item


def _menu(title, url):
    return {'title': title, 'url': url, 'next_func': 'load', 'is_playable': False}


def _cards_show(html):
    items = []
    for m in re.finditer(r'<a\s+href="(/anime/[^"?#]+)"\s+class="[^"]*show-card[^"]*"[^>]*>(.*?)</a>', html, re.S):
        href, inner = m.group(1), m.group(2)
        am    = re.search(r'\salt="([^"]*)"', inner)
        title = _txt(am.group(1)) if am else ''
        if not title:
            tm = re.search(r'<h\d[^>]*\stitle="([^"]+)"', html[m.end():m.end() + 500])
            title = _txt(tm.group(1)) if tm else ''
        if not title:
            title = _slug_title(href)
        rank   = re.search(r'rank-badge">\s*(\d+)', inner)
        season = re.search(r'season-badge">\s*([^<]+?)\s*<', inner)
        if rank:
            title = '%s. %s' % (rank.group(1), title)
        if season:
            title += '  [COLOR gray][%s][/COLOR]' % _html.unescape(season.group(1))
        items.append(_entry(title, _base() + href, _img(inner)))
    return items


def _cards_poster(html):
    items = []
    for m in re.finditer(r'<a\s+href="(/anime/[^"?#]+)"\s+class="[^"]*v2-poster[^"]*"[^>]*>(.*?)</a>', html, re.S):
        href, inner = m.group(1), m.group(2)
        tm    = re.search(r'v2-poster__title"\s+title="([^"]*)"', inner)
        title = _html.unescape(tm.group(1)).strip() if tm else ''
        if not title:
            tx = re.search(r'v2-poster__title"[^>]*>(.*?)</span>\s*</span>', inner, re.S)
            title = _txt(tx.group(1)) if tx else ''
        if not title:
            title = _slug_title(href)
        nm = re.search(r'v2-poster__num"[^>]*>\s*(\d+)', inner)
        if nm:
            title = '%s. %s' % (nm.group(1), title)
        sm = re.search(r'v2-poster__sub">([^<]*)<', inner)
        if sm and sm.group(1).strip():
            title += '  [COLOR gray][%s][/COLOR]' % _html.unescape(sm.group(1).strip())
        items.append(_entry(title, _base() + href, _img(inner)))
    return items


def _cards_row(html):
    items = []
    for m in re.finditer(r'<a\s+href="(/anime/[^"?#]+)"\s+class="[^"]*v2-row[^"]*"[^>]*>(.*?)</a>', html, re.S):
        href, inner = m.group(1), m.group(2)
        tm    = re.search(r'v2-row__title">([^<]*)<', inner)
        title = _html.unescape(tm.group(1)).strip() if tm else _slug_title(href)
        mm    = re.search(r'v2-row__meta">([^<]*)<', inner)
        if mm and mm.group(1).strip():
            title += '  [COLOR gray][%s][/COLOR]' % _html.unescape(mm.group(1).strip())
        items.append(_entry(title, _base() + href, _img(inner)))
    return items


def _cards_generic(html):
    items = []
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', html, re.S):
        attrs, inner = m.group(1), m.group(2)
        hm = re.search(r'href="(/anime/[^"/?#]+(?:/staffel-\d+)?)"', attrs)
        if not hm:
            continue
        title = _attr(attrs, 'title') or _txt(inner)
        if not title or len(title) > 200:
            continue
        items.append(_entry(title, _base() + hm.group(1), _img(inner)))
    return items


def _cards(html):
    items = _cards_show(html) + _cards_poster(html) + _cards_row(html)
    if not items:
        items = _cards_generic(html)
    seen, result = set(), []
    for it in items:
        if it['url'] in seen:
            continue
        seen.add(it['url'])
        result.append(it)
    return result


def _next_item(html, current_url):
    m = (re.search(r'<a[^>]*\shref="([^"]+)"[^>]*rel="next"', html) or
         re.search(r'<a[^>]*rel="next"[^>]*\shref="([^"]+)"', html))
    if not m:
        return None
    nxt = _abs(_html.unescape(m.group(1)))
    if nxt == current_url or nxt.endswith('#'):
        return None
    label = '[B]>>> Weiter[/B]'
    pm = re.search(r'Seite\s+(\d+)\s+von\s+(\d+)', _txt(html))
    if pm:
        label = '[B]>>> Weiter (Seite %d/%s)[/B]' % (int(pm.group(1)) + 1, pm.group(2))
    return _menu(label, nxt)


def _list_page(url):
    html  = _get(url)
    items = _cards(html)
    nxt   = _next_item(html, url)
    if nxt:
        items.append(nxt)
    return items


def _browse_collection_items(url):
    html  = _get(url)
    part  = _between(html, 'data-collection-items', 'Follower von', 'Andere Sammlungen', '<footer')
    items = _cards(part or html)
    nxt   = _next_item(html, url)
    if nxt:
        items.append(nxt)
    return items


def _series_path(url):
    m = re.search(r'(/anime/[^/?#]+)', url or '')
    return m.group(1) if m else ''


def _series_poster(html):
    m = re.search(r'series-hero__poster">(.*?)</picture>', html, re.S)
    return _img(m.group(1)) if m else ''


def _browse_series_page(url):
    html   = _get(url)
    path   = _series_path(url)
    poster = _series_poster(html)
    nav    = _between(html, 'id="season-nav"', '</nav>')
    seasons = []
    for href, num in re.findall(r'href="([^"]+)"[^>]*?data-season-pill="(\d+)"', nav, re.S):
        seasons.append((num, _abs(href)))
    if not seasons:
        for num in sorted(set(re.findall(re.escape(path) + r'/staffel-(\d+)', html)), key=int):
            seasons.append((num, _base() + path + '/staffel-' + num))
    if not seasons:
        if 'episode-row' in html:
            return _parse_episode_rows(html, url)
        return _browse_season_page(_base() + path + '/staffel-1')
    if len(seasons) == 1:
        return _browse_season_page(seasons[0][1])
    items = []
    for num, s_url in seasons:
        title = 'Filme' if num == '0' else 'Staffel %s' % num
        item  = _entry(title, s_url, poster, 'season')
        items.append(item)
    return items


def _parse_episode_rows(html, url):
    items  = []
    poster = _series_poster(html)
    for m in re.finditer(r'<tr\s+class="episode-row([^"]*)"\s+onclick="window\.location=\'([^\']+)\'"(.*?)</tr>', html, re.S):
        flags, href, body = m.group(1), m.group(2), m.group(3)
        if 'upcoming' in flags:
            continue
        nm = re.search(r'episode-number-cell">\s*(\d+)\s*<', body)
        if not nm:
            continue
        num = nm.group(1)
        gm  = re.search(r'episode-title-ger"[^>]*title="([^"]*)"', body)
        em  = re.search(r'episode-title-eng"[^>]*title="([^"]*)"', body)
        name = _html.unescape((gm.group(1) if gm and gm.group(1).strip() else (em.group(1) if em else ''))).strip()
        label = '%s - %s' % (num, name) if name and name != 'Episode %s' % num else 'Episode %s' % num
        tags = []
        if 'lang-chip--dub' in body:
            tags.append('DE')
        if 'lang-chip--sub' in body:
            tags.append('SUB')
        if tags:
            label += '  [COLOR gray][%s][/COLOR]' % '/'.join(tags)
        item = {
            'title':       label,
            'url':         _abs(href),
            'next_func':   'get_hosters',
            'mediatype':   'episode',
            'is_playable': True,
        }
        if poster:
            item['poster'] = poster
        items.append(item)
    return items


def _browse_season_page(url):
    html  = _get(url)
    items = _parse_episode_rows(html, url)
    if items:
        return items
    path = re.sub(r'^https?://[^/]+', '', url).rstrip('/')
    for num in sorted(set(re.findall(re.escape(path) + r'/episode-(\d+)', html)), key=int):
        items.append({
            'title':       'Episode %s' % num,
            'url':         _base() + path + '/episode-' + num,
            'next_func':   'get_hosters',
            'mediatype':   'episode',
            'is_playable': True,
        })
    return items


def _browse_new_episodes(url):
    html  = _get(url)
    items = []
    seen  = set()
    for m in re.finditer(r'<a\b[^>]*class="[^"]*le2__row[^"]*"[^>]*>(.*?)</a>', html, re.S):
        tag  = m.group(0)
        href = _attr(tag, 'href')
        if not href or href in seen:
            continue
        seen.add(href)
        nm   = re.search(r'le2__name-text">([^<]*)<', tag)
        cm   = re.search(r'le2__code">([^<]*)<', tag)
        tm   = re.search(r'le2__time">([^<]*)<', tag)
        name = _html.unescape(nm.group(1).strip()) if nm else href
        code = _html.unescape(cm.group(1)).replace('\xa0', ' ').strip() if cm else ''
        tags = []
        if 'lang-chip--dub' in tag:
            tags.append('DE')
        if 'lang-chip--sub' in tag:
            tags.append('SUB')
        label = name
        if code:
            label += ' - ' + code
        if tags:
            label += '  [COLOR gray][%s][/COLOR]' % '/'.join(tags)
        if tm and tm.group(1).strip():
            label = '[COLOR gray]%s[/COLOR]  %s' % (tm.group(1).strip(), label)
        items.append({
            'title':       label,
            'url':         _abs(href),
            'next_func':   'get_hosters',
            'mediatype':   'episode',
            'is_playable': True,
        })
    if not items:
        return _list_page(url)
    nxt = _next_item(html, url)
    if nxt:
        items.append(nxt)
    return items


def _browse_collections(url):
    html  = _get(url)
    items = []
    for m in re.finditer(r'<article class="collection-tile"(.*?)</article>', html, re.S):
        body = m.group(1)
        lm   = re.search(r'href="(/sammlung/[^"]+)"[^>]*collection-tile__link[^>]*>([^<]*)<', body)
        if not lm:
            continue
        stats = re.search(r'collection-tile__stats">\s*([^<]*)', body)
        label = _html.unescape(lm.group(2)).strip()
        if stats and stats.group(1).strip():
            label += '  [COLOR gray][%s][/COLOR]' % _html.unescape(stats.group(1)).strip()
        items.append(_entry(label, _base() + lm.group(1), _img(body), 'tvshow'))
    nxt = _next_item(html, url)
    if nxt:
        items.append(nxt)
    return items


def _home():
    return _get(_base())


def _browse_new_animes():
    return _cards(_between(_home(), 'id="v2-new-title"', '</section>'))


def _browse_trending_menu():
    return [_menu(name, '__trending__:' + key) for name, key in _TRENDING]


def _browse_trending(key):
    sec = _between(_home(), 'id="v2-rank-%s"' % key, 'class="tab-pane', '</section>')
    return _cards(sec)


def _discover_blocks():
    sec    = _between(_home(), 'id="v2-discovery-title"', '</section>')
    blocks = []
    for chunk in re.split(r'<h3 class="v2-listcard__title">', sec)[1:]:
        name = _txt(chunk.split('</h3>')[0])
        blocks.append((name, chunk))
    return blocks


def _browse_discover_menu():
    return [_menu(name, '__discover__:' + name) for name, _ in _discover_blocks()]


def _browse_discover(name):
    for n, chunk in _discover_blocks():
        if n == name:
            return _cards(chunk)
    return []


def _popular_html():
    return _get(_base() + '/beliebte-animes')


def _browse_popular_menu():
    return [
        _menu('Meistgesehen gerade', '__popular__:top'),
        _menu('Neue Staffeln diese Woche', '__popular__:new'),
        _menu('Top-Anime nach Genre', '__popular__:genres'),
    ]


def _popular_genre_blocks(html):
    blocks = []
    for chunk in re.split(r'<h3 class="h5 fw-bold text-white mb-1">', html)[1:]:
        name = _txt(chunk.split('</h3>')[0])
        lm   = re.search(r'href="(/genre/[^"]+)"', chunk)
        blocks.append((name, lm.group(1) if lm else '', chunk))
    return blocks


def _browse_popular(kind):
    html = _popular_html()
    if kind == 'top':
        return _cards(_between(html, 'Meistgesehen gerade', '<h3 class="h5 fw-bold text-white mb-1">'))
    if kind == 'new':
        return _cards(_between(html, 'Neue Staffeln diese Woche', 'Meistgesehen gerade'))
    if kind == 'genres':
        return [_menu(n, '__popgenre__:' + n) for n, _, _ in _popular_genre_blocks(html)]
    return []


def _browse_popular_genre(name):
    for n, href, chunk in _popular_genre_blocks(_popular_html()):
        if n == name:
            return _cards(chunk)
    return []


def _browse_genres():
    items = []
    seen  = set()
    for name, href, _ in _popular_genre_blocks(_popular_html()):
        if href and href not in seen:
            seen.add(href)
            items.append(_menu(name, _base() + href))
    if items:
        return sorted(items, key=lambda x: x['title'].lower())
    for href, name in re.findall(r'<a[^>]*href="(/genre/[^"]+)"[^>]*>(.*?)</a>', _home(), re.S):
        if href in seen:
            continue
        seen.add(href)
        items.append(_menu(_txt(name), _base() + href))
    return items


def _browse_langs():
    return [_menu(name, _base() + path) for name, path in _LANG_PAGES]


def _browse_year_menu():
    current = datetime.datetime.now().year
    return [_menu(str(y), _base() + '/jahr/%d' % y) for y in range(current, 1949, -1)]


def _browse_az():
    items = [_menu(c, _base() + '/katalog/' + c) for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ']
    items.append(_menu('0-9', _base() + '/katalog/0-9'))
    return items


def _browse_all_menu():
    items = []
    for name, key in _SORTS:
        items.append(_menu(name, _base() + '/animes?sort=' + key))
    return items


def _browse_random():
    try:
        r = multiquest.get(
            _base() + '/random',
            headers={'User-Agent': _UA, 'Referer': _base()},
            timeout=10, allow_redirects=True
        )
        final = getattr(r, 'url', '')
    except Exception:
        log.error()
        return []
    if '/anime/' in final:
        return _browse_entries(final)
    return []


def _browse_entries(url):
    path = urlparse(url).path
    if '/episode-' in path:
        return []
    if '/staffel-' in path:
        return _browse_season_page(url)
    if re.fullmatch(r'/anime/[^/]+/?', path):
        return _browse_series_page(url)
    if path.startswith('/sammlungen'):
        return _browse_collections(url)
    if path.startswith('/sammlung/'):
        return _browse_collection_items(url)
    if path.startswith('/neue-episoden'):
        return _browse_new_episodes(url)
    return _list_page(url)


def load(url='', params=None):
    if not url:
        return [
            _menu('Neue Animes',   '__new__'),
            _menu('Neue Folgen',   _base() + '/neue-episoden'),
            _menu('Angesagt',      '__trending__'),
            _menu('Beliebt',       '__popular__'),
            _menu('Entdecken',     '__discover__'),
            _menu('Genres',        '__genres__'),
            _menu('Sprache',       '__langs__'),
            _menu('Jahr',          '__year__'),
            _menu('A-Z',           '__az__'),
            _menu('Alle Animes',   '__all__'),
            _menu('Sammlungen',    _base() + '/sammlungen'),
            _menu('Zufällig',      '__random__'),
        ]

    if url == '__new__' or url == '__new_animes__':
        return _browse_new_animes()
    if url == '__trending__':
        return _browse_trending_menu()
    if url.startswith('__trending__:'):
        return _browse_trending(url.split(':', 1)[1])
    if url == '__popular__':
        return _browse_popular_menu()
    if url.startswith('__popular__:'):
        return _browse_popular(url.split(':', 1)[1])
    if url.startswith('__popgenre__:'):
        return _browse_popular_genre(url.split(':', 1)[1])
    if url == '__discover__':
        return _browse_discover_menu()
    if url.startswith('__discover__:'):
        return _browse_discover(url.split(':', 1)[1])
    if url == '__genres__':
        return _browse_genres()
    if url == '__langs__':
        return _browse_langs()
    if url == '__year__':
        return _browse_year_menu()
    if url == '__az__':
        return _browse_az()
    if url == '__all__':
        return _browse_all_menu()
    if url == '__random__':
        return _browse_random()

    return _browse_entries(url)


def _katalog_letter(ch):
    ch = (ch or '').upper()
    if ch.isdigit():
        return '0-9'
    if 'A' <= ch <= 'Z':
        return ch
    return ''


def _katalog_cards(letter):
    if letter in _KATALOG_CACHE:
        return _KATALOG_CACHE[letter]
    base_url = _base() + '/katalog/' + letter
    first    = _get(base_url)
    items    = _cards(first)
    pm       = re.search(r'Seite\s+\d+\s+von\s+(\d+)', _txt(first))
    pages    = min(int(pm.group(1)), 40) if pm else 1
    if pages > 1:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = [ex.submit(_get, base_url + '?page=%d' % p) for p in range(2, pages + 1)]
            for f in futures:
                try:
                    html = f.result(timeout=30)
                    items.extend(_cards(html))
                except Exception:
                    log.error()
    seen, result = set(), []
    for it in items:
        if it['url'] not in seen:
            seen.add(it['url'])
            result.append(it)
    _KATALOG_CACHE[letter] = result
    return result


def _search_cards(query):
    clean = _cleantitle(query)
    if not clean:
        return []

    def match(c):
        return clean in _cleantitle(_strip_tags_label(c['title']))

    for key in ('q', 'query', 'term', 'search', 'keyword'):
        html  = _get(_base() + '/suche?%s=%s' % (key, quote(query)), referer=_base())
        found = [c for c in _cards(html) if match(c)]
        if found:
            return found

    letters = []
    for word in re.findall(r'[A-Za-z0-9]+', query):
        letter = _katalog_letter(word[0])
        if letter and letter not in letters:
            letters.append(letter)
    result, seen = [], set()
    for letter in letters[:3]:
        for c in _katalog_cards(letter):
            if match(c) and c['url'] not in seen:
                seen.add(c['url'])
                result.append(c)
        if result:
            break
    return result


def search(query='', params=None):
    return _search_cards(query)


def _find_page_url(title, season=0, episode=0):
    clean = _cleantitle(title)
    cands = _search_cards(title)
    exact = [c for c in cands if _cleantitle(_strip_tags_label(c['title'])) == clean]
    for c in (exact + cands):
        series_url = c['url']
        if season and episode:
            return series_url.rstrip('/') + '/staffel-%s/episode-%s' % (season, episode)
        return series_url
    return ''


def _byse_rewrite(url):
    for domain in _BYSE_DOMAINS:
        if domain in url:
            return re.sub(r'(https?://[^/]+)/d/', r'\1/e/', url)
    return url


def _resolve_redirect(url, referer):
    current = url
    headers = {'User-Agent': _UA, 'Referer': referer or _base(), 'Upgrade-Insecure-Requests': '1'}
    for _ in range(6):
        try:
            r = multiquest.get(current, headers=headers, timeout=10, allow_redirects=False)
        except Exception:
            log.error()
            return current
        code = getattr(r, 'status_code', 200)
        hdrs = getattr(r, 'headers', None) or {}
        loc  = hdrs.get('Location') or hdrs.get('location')
        if code in (301, 302, 303, 307, 308) and loc:
            current = urljoin(current, loc)
            host = urlparse(current).netloc
            if host and SITE_DOMAIN not in host:
                return _byse_rewrite(current)
            continue
        final = getattr(r, 'url', '') or current
        return _byse_rewrite(final)
    return current


def _parse_hosters(html):
    raw  = []
    seen = set()
    for m in re.finditer(r'<button\b[^>]*\sdata-play-url="[^"]+"[^>]*>', html):
        tag  = m.group(0)
        play = _attr(tag, 'data-play-url')
        link = _attr(tag, 'data-link-id') or play
        if not play or link in seen:
            continue
        seen.add(link)
        provider = _attr(tag, 'data-provider-name') or 'Hoster'
        lang_id  = _attr(tag, 'data-language-id')
        label, _ = _LANGS.get(lang_id, ('', 'sub'))
        text     = (label + ' | ' + provider) if label else provider
        raw.append((text, _abs(play), lang_id))
    return raw


def _extract_hosters_from_page(episode_url):
    html = _get(episode_url, _base())
    raw  = _parse_hosters(html)

    def _resolve_entry(entry):
        label, redirect_url, lang_id = entry
        return label, _resolve_redirect(redirect_url, episode_url), lang_id

    result = list(raw)
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(_resolve_entry, e): i for i, e in enumerate(raw)}
        for f in as_completed(futures):
            idx = futures[f]
            try:
                result[idx] = f.result(timeout=20)
            except Exception:
                result[idx] = raw[idx]
    return result


def get_hosters(title='', year='', season=0, episode=0, imdb='', tmdb='', url='', params=None):
    scout_mode = bool(title or imdb or tmdb) and not url

    if url and '/episode-' in url:
        raw = _extract_hosters_from_page(url)
    elif url and '/staffel-' in url:
        raw = _extract_hosters_from_page(url.rstrip('/') + '/episode-%s' % episode)
    else:
        series_url = url or _find_page_url(title, season, episode)
        if not series_url:
            return []
        if season and episode and '/episode-' not in series_url:
            series_url = series_url.rstrip('/') + '/staffel-%s/episode-%s' % (season, episode)
        raw = _extract_hosters_from_page(series_url)

    if not scout_mode:
        return [(r[0], r[1], False, 'HD', '') for r in raw]

    result = []
    for label, play_url, lang_id in raw:
        lang = _LANGS.get(lang_id, ('', 'sub'))[1]
        result.append((label, play_url, False, 'HD', lang))
    return result


def get_details(url='', params=None):
    if not url or url.startswith('__'):
        return {}
    if '/episode-' in url:
        return {}
    try:
        html = _get(url)
        if not html:
            return {}

        result = {}

        dm = re.search(r'data-desc-body>(.*?)</span>', html, re.S)
        if dm:
            result['plot'] = _txt(dm.group(1))
        else:
            dm = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]+)"', html)
            if dm:
                result['plot'] = _html.unescape(dm.group(1))

        poster = _series_poster(html)
        if poster:
            result['poster'] = poster

        meta = _between(html, 'series-hero__meta', '</p>')
        ym   = re.search(r'/jahr/(\d{4})', meta)
        if ym:
            result['year'] = ym.group(1)
        fm = re.search(r'FSK\s*(\d+)', meta)
        if fm:
            result['mpaa'] = 'FSK ' + fm.group(1)
        im = re.search(r'imdb\.com/title/(tt\d+)', meta)
        if im:
            result['imdb'] = im.group(1)
        rm = re.search(r'series-hero__likes[^>]*title="(\d+)\s*%\s*von\s*([\d\.]+)', meta)
        if rm:
            result['rating'] = float(rm.group(1)) / 10.0
            result['votes']  = rm.group(2).replace('.', '')

        genres = re.findall(r'class="series-genre-tag[^"]*"\s*>([^<]+)<', html)
        if genres:
            result['genre'] = ', '.join(_html.unescape(g).strip() for g in genres)

        extra = _between(html, 'series-desc__extra', '</div>')
        for label, key in (('Regisseur', 'director'), ('Produzent', 'studio'), ('Land', 'country')):
            gm = re.search(label + r':</strong>(.*?)</li>', extra, re.S)
            if gm:
                result[key] = ', '.join(re.findall(r'<a[^>]*>([^<]+)</a>', gm.group(1)))
        cm = re.search(r'Besetzung:</strong>(.*?)</li>', extra, re.S)
        if cm:
            result['cast'] = [_html.unescape(c).strip() for c in re.findall(r'<a[^>]*>([^<]+)</a>', cm.group(1))]

        return result
    except Exception:
        log.error()
        return {}
