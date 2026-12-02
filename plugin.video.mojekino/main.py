# -*- coding: utf-8 -*-
import sys, os, re, json, time, hashlib, uuid, socket, unicodedata
import urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET
import difflib
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs

_addon = xbmcaddon.Addon()
_data_dir = xbmcvfs.translatePath('special://profile/addon_data/' + _addon.getAddonInfo('id'))
_creds_file = os.path.join(_data_dir, 'creds.json')
_conf_file = os.path.join(_data_dir, 'conf.json')
_cache_file = os.path.join(_data_dir, 'cache.json')
_lib_file = os.path.join(_data_dir, 'library.json')
_prog_file = os.path.join(_data_dir, 'progress.json')
_icon = os.path.join(_addon.getAddonInfo('path'), 'icon3.png')

TMDB_KEY = '44c9c4403a36b8eef3186db47ed91557'
TMDB = 'https://api.themoviedb.org/3'
IMG = 'https://image.tmdb.org/t/p/w342'
BASE = 'https://webshare.cz'
API = BASE + '/api/'
REALM = ':Webshare:'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
HEADERS = {'User-Agent': UA, 'Referer': BASE + '/',
           'Content-Type': 'application/x-www-form-urlencoded',
           'Accept-Encoding': 'identity'}
MIN_INTERVAL = 1.2
BACKOFF = (2, 5, 12)
CACHE_TTL = 6 * 3600
ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
GENRES = [(28, 'Akcia'), (12, 'Dobrodružné'), (16, 'Animované'), (35, 'Komédia'),
          (80, 'Krimi'), (18, 'Dráma'), (27, 'Horor'), (10749, 'Romantické'),
          (878, 'Sci-fi'), (53, 'Thriller'), (99, 'Dokument'), (14, 'Fantasy')]
QORDER = {'2160': 3, '1080': 2, '720': 1, '480': 0}

KRA_TEST = 'https://kodi-test.onrender.com/api'
KRA_SC = 'https://stream-cinema.online/kodi'
KRA_TOKEN = '9ajdu4xyn1ig8nxsodr3'
KRA_VER = '1.3.26'
KRA_PAGE = 30
KRA_GENRES = [('Action', 'Akcia'), ('Adventure', 'Dobrodružné'),
              ('Animation', 'Animované'), ('Comedy', 'Komédia'),
              ('Crime', 'Krimi'), ('Documentary', 'Dokument'),
              ('Drama', 'Dráma'), ('Family', 'Rodinné'), ('Fantasy', 'Fantasy'),
              ('Horror', 'Horor'), ('Romance', 'Romantické'),
              ('Science Fiction', 'Sci-fi'), ('Thriller', 'Thriller')]

FS_FREE = 'https://fastshare.cz/free/?lang=cs&u='

HS_API = 'https://api.hellspy.to/gw'
HS_HEADERS = {'User-Agent': UA, 'Accept': 'application/json',
              'Referer': 'https://www.hellspy.to/'}
HS_MAX = 8


def _to64(v, n):
    out = []
    while n > 0:
        n -= 1
        out.append(ITOA64[v & 0x3f])
        v >>= 6
    return ''.join(out)


def md5crypt(pw, salt):
    if isinstance(pw, str):
        pw = pw.encode()
    if isinstance(salt, str):
        salt = salt.encode()
    salt = salt.split(b'$', 1)[0][:8]
    ctx = bytearray(pw + b'$1$' + salt)
    final = hashlib.md5(pw + salt + pw).digest()
    for pl in range(len(pw), 0, -16):
        ctx.extend(final[:min(pl, 16)])
    i = len(pw)
    while i:
        ctx.append(0 if i & 1 else pw[0])
        i >>= 1
    final = hashlib.md5(ctx).digest()
    for i in range(1000):
        c = bytearray()
        c.extend(pw if (i & 1) else final[:16])
        if i % 3:
            c.extend(salt)
        if i % 7:
            c.extend(pw)
        c.extend(final[:16] if (i & 1) else pw)
        final = hashlib.md5(c).digest()
    return ('$1$' + salt.decode() + '$' +
            _to64((final[0] << 16) | (final[6] << 8) | final[12], 4) +
            _to64((final[1] << 16) | (final[7] << 8) | final[13], 4) +
            _to64((final[2] << 16) | (final[8] << 8) | final[14], 4) +
            _to64((final[3] << 16) | (final[9] << 8) | final[15], 4) +
            _to64((final[4] << 16) | (final[10] << 8) | final[5], 4) +
            _to64(final[11], 2))


def jload(p):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def jsave(p, d):
    xbmcvfs.mkdirs(_data_dir)
    with open(p, 'w') as f:
        json.dump(d, f)


def conf():
    c = jload(_conf_file)
    c.setdefault('tmdb', TMDB_KEY)
    c.setdefault('pref', 'any')
    c.setdefault('minq', '1080')
    c.setdefault('maxsrc', 12)
    c.setdefault('hs_on', '1')
    c.setdefault('srv', 'test')
    return c


def creds():
    c = jload(_creds_file)
    if c.get('u') and c.get('p'):
        return c
    d = xbmcgui.Dialog()
    u = d.input('Webshare e-mail')
    if not u:
        return {}
    p = d.input('Webshare heslo', option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not p:
        return {}
    jsave(_creds_file, {'u': u, 'p': p})
    return {'u': u, 'p': p}


def dev_uuid():
    c = jload(_conf_file)
    u = c.get('duuid') or ''
    if not u:
        u = str(uuid.uuid4())
        c['duuid'] = u
        jsave(_conf_file, c)
    return u


def cache_get(key):
    e = jload(_cache_file).get(key)
    if e and time.time() - e['ts'] < CACHE_TTL:
        return e['items']
    return None


def cache_put(key, items):
    d = jload(_cache_file)
    d[key] = {'ts': time.time(), 'items': items}
    if len(d) > 400:
        for k in sorted(d, key=lambda k: d[k]['ts'])[:120]:
            d.pop(k, None)
    jsave(_cache_file, d)


def lib_key(kind, t, y):
    return '%s|%s|%s' % (kind, norm(t), y)


def lib_all():
    return jload(_lib_file)


def lib_toggle(entry):
    lib = lib_all()
    k = lib_key(entry['kind'], entry['t'], entry.get('y', ''))
    if k in lib:
        lib.pop(k)
        jsave(_lib_file, lib)
        return False
    entry['added'] = time.time()
    entry['seen'] = 0
    lib[k] = entry
    jsave(_lib_file, lib)
    return True


def prog_set(show_id, show, season, ep):
    p = jload(_prog_file)
    p[show_id] = {'t': show, 'id': show_id, 's': season, 'e': ep, 'ts': time.time()}
    jsave(_prog_file, p)


class WsError(Exception):
    def __init__(self, code, msg=''):
        self.code = str(code)
        super().__init__(code + ': ' + msg)


class Ws:
    def __init__(self, user, pw):
        self.user, self.pw = user, pw
        self.tok = ''
        self._last = 0.0

    def _throttle(self):
        w = MIN_INTERVAL - (time.time() - self._last)
        if w > 0:
            time.sleep(w)
        self._last = time.time()

    def _call(self, fnct, data, retries=3):
        for a in range(retries):
            self._throttle()
            try:
                body = urllib.parse.urlencode(data).encode()
                req = urllib.request.Request(API + fnct + '/', data=body,
                                             headers=HEADERS, method='POST')
                with urllib.request.urlopen(req, timeout=20) as r:
                    root = ET.fromstring(r.read().decode('utf-8', 'replace'))
            except (urllib.error.URLError, socket.timeout, ET.ParseError) as e:
                if a == retries - 1:
                    raise WsError('network', str(e))
                time.sleep(BACKOFF[min(a, len(BACKOFF) - 1)])
                continue
            if root.findtext('status') == 'OK':
                return root
            st = root.findtext('status') or '?'
            er = root.findtext('error') or ''
            if er == 'Too many requests' and a < retries - 1:
                time.sleep(BACKOFF[min(a, len(BACKOFF) - 1)])
                continue
            raise WsError(er or ('%s/%s' % (fnct, st)))
        raise WsError('network')

    def login(self):
        if self.tok:
            return self.tok
        ud = {'username_or_email': self.user}
        salt = self._call('salt', ud).findtext('salt')
        enc = hashlib.sha1(md5crypt(self.pw, salt).encode()).hexdigest()
        digest = hashlib.md5((self.user + REALM + enc).encode()).hexdigest()
        ld = {'username_or_email': self.user, 'password': enc,
              'digest': digest, 'keep_logged_in': 1}
        tok = self._call('login', ld).findtext('token')
        if not tok:
            raise WsError('login', 'bez tokenu')
        self.tok = tok
        return tok

    def search(self, what, limit=40):
        ck = 's:' + what
        hit = cache_get(ck)
        if hit is not None:
            return hit
        self.login()
        root = self._call('search', {'what': what, 'category': 'video',
                                     'sort': 'relevance', 'limit': limit,
                                     'offset': 0, 'wst': self.tok,
                                     'maybe_removed': 'true'})
        items = [{'ident': f.findtext('ident'), 'name': f.findtext('name'),
                  'size': int(f.findtext('size') or 0),
                  'protected': f.findtext('password') == '1'} for f in root.iter('file')]
        cache_put(ck, items)
        return items

    def play_url(self, ident, password=None):
        self.login()
        pd = {'ident': ident, 'wst': self.tok}
        prot = self._call('file_protected', pd).findtext('protected')
        if prot == '1' and not password:
            raise WsError('protected', 'heslo')
        pw = {}
        if password:
            salt = self._call('file_password_salt', pd).findtext('salt')
            if salt:
                pw['password'] = hashlib.sha1(
                    md5crypt(password, salt).encode()).hexdigest()
            else:
                pw['password'] = password
        fails = []
        for dt in ('video_stream', 'file_download'):
            data = {'ident': ident, 'wst': self.tok, 'download_type': dt,
                    'device_uuid': dev_uuid()}
            data.update(pw)
            try:
                link = self._call('file_link', data).findtext('link')
            except WsError as e:
                fails.append('%s: %s' % (dt, e.code))
                continue
            if link:
                return link + '|' + urllib.parse.urlencode(
                    {'Cookie': 'wst=' + self.tok, 'User-Agent': UA})
            fails.append('%s: prazdny link' % dt)
        raise WsError('link', ' | '.join(fails))


# ---------------- Hellspy (free) ----------------

class HsError(Exception):
    pass


def hs_http(path):
    req = urllib.request.Request(HS_API + path, headers=HS_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        raise HsError('HTTP %d @ hellspy' % e.code)
    except (urllib.error.URLError, socket.timeout) as e:
        raise HsError('sieť: %s' % str(e)[:60])
    except ValueError:
        raise HsError('odpoveď nie je JSON')


def hs_search(query):
    ck = 'h:' + norm(query)
    hit = cache_get(ck)
    if hit is not None:
        return hit
    d = hs_http('/search?' + urllib.parse.urlencode(
        {'query': query, 'offset': 0, 'limit': 64}))
    out = []
    for it in d.get('items') or []:
        if it.get('objectType') != 'GWSearchVideo':
            continue
        if not it.get('id') or not it.get('fileHash'):
            continue
        it['title'] = it.get('title') or it.get('name') or ''
        if not it['title']:
            continue
        out.append(it)
    cache_put(ck, out)
    return out


def hs_detail(video_id, file_hash):
    d = hs_http('/video/%s/%s' % (video_id, file_hash))
    conv = d.get('conversions') or {}
    out = []
    for k, u in conv.items():
        try:
            q = int(k)
        except Exception:
            continue
        if not u:
            continue
        if u.startswith('//'):
            u = 'https:' + u
        out.append((q, u))
    out.sort(key=lambda x: -x[0])
    if not out and d.get('download'):
        u = d['download']
        if u.startswith('//'):
            u = 'https:' + u
        out.append((0, u))
    return out, (d.get('subtitles') or []), (d.get('title') or '')


def hs_collect(titles, year):
    if conf().get('hs_on') != '1':
        return []
    titles = [t for t in titles if t]
    queries = []
    for t in titles:
        for qq in (('%s %s' % (t, year)).strip(), t):
            if qq and qq not in queries:
                queries.append(qq)
    scored = {}
    for query in queries[:4]:
        try:
            res = hs_search(query)
        except HsError as e:
            xbmc.log('MKRA hs_collect: %s' % e, xbmc.LOGWARNING)
            continue
        for it in res:
            sc = 0
            for t in titles:
                sc = max(sc, match_score(it.get('title') or '', t, year))
            if sc > 0 and int(it.get('size') or 0) > 30 * 1024 * 1024:
                scored[str(it['id'])] = (sc, it)
    out = list(scored.values())
    out.sort(key=lambda x: -x[0])
    return out[:HS_MAX]


def hs_best(video_id, file_hash):
    conv, subs, _t = hs_detail(video_id, file_hash)
    if not conv:
        raise HsError('Hellspy nevrátil odkaz')
    url = conv[0][1]
    sub = ''
    for s in subs:
        lg = (s.get('language') or '').lower()
        if lg in ('sk', 'cz', 'cs') and s.get('link'):
            sub = s['link']
            if sub.startswith('//'):
                sub = 'https:' + sub
            break
    return url, sub


def hs_list(query, title, year, ot=''):
    try:
        res = hs_collect([title or query, ot], year)
    except HsError as e:
        err(e)
        return
    if not res:
        add('— na Hellspy nič —', 'hssearch', {'q': title or query})
        return
    for sc, it in res:
        conv, subs, ttl = ([], [], '')
        try:
            conv, subs, ttl = hs_detail(it['id'], it['fileHash'])
        except HsError:
            pass
        qq = conv[0][0] if conv else 0
        lbl = '%s · %s · %s' % (kra_qname(QORDER.get(str(qq), 0) if qq else 0),
                                (it.get('title') or '')[:70],
                                fmt_size(it.get('size') or 0))
        info = {'plot': (it.get('title') or '')[:300],
                'size': int(it.get('size') or 0)}
        if qq:
            info['duration'] = int(it.get('duration') or 0)
        add(lbl, 'hsplay', {'id': it['id'], 'h': it['fileHash']},
            folder=False, play=True, info=info)


# ---------------- kra.sk (stream-cinema backend) ----------------

class KraError(Exception):
    pass


def kra_base():
    return KRA_SC if conf().get('srv') == 'sc' else KRA_TEST


def kra_http(path, params=None):
    sc = conf().get('srv') == 'sc'
    uid = dev_uuid()
    p = {}
    h = {'User-Agent': UA, 'Accept': 'application/json'}
    if sc:
        p.update({'uid': uid, 'ver': KRA_VER, 'lang': 'sk', 'v': '1'})
        h['X-UID'] = uid
        h['X-LANG'] = 'sk'
        h['X-VER'] = KRA_VER
        h['Accept'] = 'application/vnd.bbaron.kodi-plugin-v%s+json' % KRA_VER
    else:
        p['access_token'] = KRA_TOKEN
    if params:
        p.update(params)
    url = (kra_base() + path) if path.startswith('/') else path
    url += ('&' if '?' in url else '?') + urllib.parse.urlencode(p)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        xbmc.log('MKRA http %d %s' % (e.code, url), xbmc.LOGWARNING)
        raise KraError('HTTP %d @ %s' % (e.code, path.split('?')[0]))
    except (urllib.error.URLError, socket.timeout) as e:
        raise KraError('sieť: %s' % str(e)[:70])
    try:
        return json.loads(raw)
    except ValueError:
        raise KraError('odpoveď nie je JSON')


def kra_lang(d):
    labels = d.get('i18n_info_labels') or []
    for want in ('sk', 'cs'):
        for l in labels:
            if l.get('lang') == want:
                return l
    return labels[0] if labels else {}


def kra_title(d):
    l = kra_lang(d)
    info = d.get('info_labels') or {}
    return l.get('title') or info.get('originaltitle') or info.get('title') or '?'


def kra_art(d):
    l = kra_lang(d)
    art = l.get('art') or {}
    out = {}
    if art.get('poster'):
        out['poster'] = art['poster']
    if art.get('fanart'):
        out['fanart'] = art['fanart']
    if not out:
        out['icon'] = _icon
    return out


def kra_info(d):
    l = kra_lang(d)
    info = d.get('info_labels') or {}
    y = info.get('year')
    out = {'plot': (l.get('plot') or '')[:600],
           'year': int(y) if y else 0,
           'mediatype': 'movie' if info.get('mediatype') == 'movie' else 'video'}
    if info.get('genre'):
        out['genre'] = info['genre']
    if info.get('duration'):
        out['duration'] = int(info['duration'])
    if info.get('mpaa'):
        out['mpaa'] = info['mpaa']
    if info.get('director'):
        out['director'] = ', '.join(info['director'])
    if info.get('season'):
        out['season'] = int(info['season'])
    if info.get('episode'):
        out['episode'] = int(info['episode'])
    return out


def kra_size(b):
    try:
        b = int(b)
    except Exception:
        return ''
    if b <= 0:
        return ''
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if b < 1024:
            return '%d %s' % (b, u)
        b //= 1024
    return '%d PB' % b


def kra_q(video):
    try:
        h = int((video or [{}])[0].get('height') or 0)
    except Exception:
        h = 0
    if h >= 2000:
        return 3
    if h >= 1000:
        return 2
    if h >= 700:
        return 1
    return 0


def kra_qname(q):
    return ('SD', '720p', '1080p', '4K')[q]


def kra_prov(s):
    return (s.get('provider') or '').lower()


def kra_streams_list(media_id):
    d = kra_http('/media/' + media_id + '/streams')
    out = []
    for s in d if isinstance(d, list) else []:
        if not isinstance(s, dict):
            continue
        prov = kra_prov(s)
        if prov not in ('webshare', 'fastshare'):
            continue
        if not s.get('available', True):
            continue
        if not s.get('ident'):
            continue
        out.append(s)
    out.sort(key=lambda s: (-kra_q(s.get('video')), -(int(s.get('size') or 0))))
    return out


def kra_langs(s):
    out = []
    for a in s.get('audio') or []:
        lg = (a.get('language') or '').upper()
        if lg and lg not in out:
            out.append(lg)
    return '/'.join(out)


def kra_best(streams):
    for s in streams:
        if kra_prov(s) == 'webshare' and kra_q(s.get('video')) >= 2:
            return s
    for s in streams:
        if kra_prov(s) == 'webshare':
            return s
    return streams[0] if streams else None


def kra_play(prm):
    ident = prm.get('ident') or ''
    if prm.get('fs') == '1' and ident:
        return FS_FREE + ident + '|' + urllib.parse.urlencode(
            {'User-Agent': UA, 'Referer': 'https://fastshare.cz/'})
    dl = prm.get('dl') or ''
    if dl:
        return dl
    if not ident:
        raise KraError('chýba ident')
    c = creds()
    if not c:
        raise KraError('chýba prihlásenie na Webshare')
    return Ws(c['u'], c['p']).play_url(ident)


def kra_list(fname, params=None, page=1):
    prm = {'size': KRA_PAGE}
    if page > 1:
        prm['from'] = (page - 1) * KRA_PAGE
    if params:
        prm.update(params)
    d = kra_http('/media/filter/v2/' + fname, prm)
    data = d.get('data') or []
    t = d.get('total')
    if isinstance(t, dict):
        t = t.get('value')
    try:
        total = int(t or 0)
    except Exception:
        total = 0
    return data, total


def kra_add_item(d, kind):
    info = kra_info(d)
    y = info.get('year') or 0
    title = kra_title(d)
    prm = {'id': d.get('_id') or '', 'kind': kind, 't': title, 'y': y,
           'ot': (d.get('info_labels') or {}).get('originaltitle') or ''}
    in_lib = lib_key(kind, title, str(y)) in lib_all()
    lbl = 'Odobrať z knižnice' if in_lib else 'Do knižnice'
    ctx = [(lbl, 'RunPlugin(%s?action=libtoggle&%s)' %
            (_url, urllib.parse.urlencode({'t': title, 'y': y, 'kind': kind,
                                           'id': d.get('_id') or '',
                                           'poster': kra_art(d).get('poster', '')})))]
    cnt = ((d.get('available_streams') or {}).get('count')) or 0
    label = title
    if y:
        label += ' (%s)' % y
    if cnt:
        label += ' · %d×' % cnt
    add(label, 'kradetail', prm, folder=True, art=kra_art(d), info=info, ctx=ctx)


def kra_render(d, kind, m, extra=None, page=1):
    data = d.get('data') if isinstance(d, dict) else d
    data = [x for x in (data or []) if isinstance(x, dict)]
    if not data:
        add('— nič sa nenašlo —', 'kra')
        return
    for it in data:
        src = it.get('_source') or it
        src.setdefault('_id', it.get('_id'))
        kra_add_item(src, kind)
    if len(data) >= KRA_PAGE - 2:
        p = dict(extra or {})
        p.update({'m': m, 'page': page + 1})
        if kind:
            p['kind'] = kind
        add('Ďalšia strana', 'kralist', p)


def kra_detail(media_id):
    return kra_http('/media/' + media_id)


def kra_probe():
    out = []
    out.append('server: %s' % conf().get('srv'))
    for nm, base in (('test', KRA_TEST), ('sc', KRA_SC)):
        try:
            req = urllib.request.Request(
                base + '/media/filter/v2/popular?type=movie&size=1&uid=%s&ver=%s&lang=sk&v=1'
                % (dev_uuid(), KRA_VER),
                headers={'User-Agent': UA, 'X-UID': dev_uuid(), 'X-LANG': 'sk',
                         'X-VER': KRA_VER,
                         'Accept': 'application/vnd.bbaron.kodi-plugin-v%s+json' % KRA_VER})
            with urllib.request.urlopen(req, timeout=25) as r:
                out.append('%s: %d' % (nm, r.status))
        except urllib.error.HTTPError as e:
            out.append('%s: HTTP %d' % (nm, e.code))
        except Exception as e:
            out.append('%s FAIL: %s' % (nm, str(e)[:80]))
    try:
        d = kra_http('/media/filter/v2/popular', {'type': 'movie', 'size': 1,
                                                  'sort': 'popularity', 'order': 'desc'})
        t = d.get('total')
        if isinstance(t, dict):
            t = t.get('value')
        out.append('katalóg OK, filmov: %s' % t)
    except Exception as e:
        out.append('katalóg FAIL: %s' % str(e)[:120])
    c = creds()
    out.append('webshare: %s' % ('áno' if c else 'nie'))
    mid = ''
    try:
        d = kra_http('/media/filter/v2/news', {'type': 'movie', 'size': 1,
                                               'sort': 'year', 'order': 'desc'})
        data = [x for x in (d.get('data') or []) if isinstance(x, dict)]
        mid = (data[0].get('_id') or '') if data else ''
        out.append('test film: %s' % (mid or 'žiadny'))
    except Exception as e:
        out.append('test film FAIL: %s' % str(e)[:120])
    sl = []
    if mid:
        try:
            det = kra_detail(mid)
            out.append('detail OK, kľúčov: %d' % len(det.keys()))
        except Exception as e:
            out.append('detail FAIL: %s' % str(e)[:120])
        try:
            sl = kra_streams_list(mid)
            ws = len([x for x in sl if kra_prov(x) == 'webshare'])
            fs = len([x for x in sl if kra_prov(x) == 'fastshare'])
            out.append('zdrojov: %d (WS %d, FS %d)' % (len(sl), ws, fs))
        except Exception as e:
            out.append('streams FAIL: %s' % str(e)[:120])
        wslist = [x for x in sl if kra_prov(x) == 'webshare']
        if wslist and c:
            try:
                u = Ws(c['u'], c['p']).play_url(wslist[0].get('ident') or '')
                out.append('WS odkaz OK, %d znakov' % len(u))
            except Exception as e:
                out.append('WS odkaz FAIL: %s' % str(e)[:200])
        fslist = [x for x in sl if kra_prov(x) == 'fastshare']
        if fslist:
            ident = fslist[0].get('ident') or ''
            try:
                req = urllib.request.Request(
                    FS_FREE + ident,
                    headers={'User-Agent': UA, 'Referer': 'https://fastshare.cz/'},
                    method='HEAD')
                with urllib.request.urlopen(req, timeout=25) as r:
                    out.append('FS free %d, typ %s, dĺžka %s' % (
                        r.status, r.headers.get('Content-Type') or '?',
                        r.headers.get('Content-Length') or '?'))
            except urllib.error.HTTPError as e:
                out.append('FS free FAIL HTTP %d' % e.code)
            except Exception as e:
                out.append('FS free FAIL: %s' % str(e)[:150])
    try:
        res = hs_search('spider man')
        out.append('hellspy OK, nájdené: %d' % len(res))
    except Exception as e:
        out.append('hellspy FAIL: %s' % str(e)[:120])
    txt = '\n'.join(out)
    xbmc.log('=== MKRA PROBE10 ===\n' + txt, xbmc.LOGWARNING)
    xbmcgui.Dialog().textviewer('Diagnostika kra.sk 10', txt)


def tmdb(path, **params):
    params['api_key'] = conf()['tmdb']
    params.setdefault('language', 'cs-CZ')
    url = TMDB + path + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9 ]+', ' ', s.lower())


def quality(name):
    n = name.lower()
    for k in ('2160', '1080', '720', '480'):
        if k in n:
            return k
    return '480'


def match_score(name, title, year):
    n = norm(name)
    m = re.search(r's(\d{2})e(\d{2})', norm(title))
    if m:
        s, e = m.group(1), m.group(2)
        if not ('s%se%s' % (s, e) in n or '%dx%s' % (int(s), e) in n
                or '%dx%d' % (int(s), int(e)) in n):
            return 0
        base = re.sub(r's\d{2}e\d{2}', ' ', norm(title))
    else:
        base = norm(title)
    toks = [t for t in base.split() if len(t) > 1]
    if not toks:
        return 0
    hit = sum(1 for t in toks if t in n)
    need = len(toks) if len(toks) <= 2 else -(-len(toks) * 7 // 10)
    if hit < need:
        return 0
    s = hit * 20
    years = re.findall(r'\b(19\d{2}|20\d{2})\b', n)
    if year:
        if year in years:
            s += 40
        elif years:
            if abs(int(years[0]) - int(year)) > 1:
                return 0
            s += 10
        else:
            s -= 10
    s += QORDER.get(quality(name), 0) * 12
    pref = conf().get('pref', 'any')
    if pref == 'cz':
        s += 30 if ('dabing' in n or re.search(r'\bcz\b', n)) else -20
    elif pref == 'sk':
        s += 30 if ('dabing' in n or re.search(r'\bsk\b', n)) else -20
    return s


def collect_sources(w, titles, year):
    titles = [t for t in titles if t]
    queries = []
    for t in titles:
        for suf in ('', 'cz dabing', 'dabing', 'titulky', 'cz', '4k', '2160p'):
            qq = ('%s %s %s' % (t, year, suf)).strip()
            if qq not in queries:
                queries.append(qq)
    queries = queries[:8]
    found = {}
    for query in queries:
        for f in w.search(query):
            found[f['ident']] = f
    scored = []
    for f in found.values():
        sc = max(match_score(f['name'], t, year) for t in titles)
        if sc > 0 and f['size'] > 30 * 1024 * 1024:
            scored.append((sc, f))
    scored.sort(key=lambda x: -x[0])
    minq = conf().get('minq', '1080')
    lim = QORDER.get(minq, 2)
    top = [x for x in scored if QORDER.get(quality(x[1]['name']), 0) >= lim]
    return (top or scored)[:int(conf().get('maxsrc', 12))]


def fmt_size(b):
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if b < 1024:
            return '%d %s' % (b, u)
        b //= 1024
    return '%d PB' % b


def add(label, act, params=None, folder=True, art=None, info=None, play=False, ctx=None):
    qs = '?action=' + act
    if params:
        qs += '&' + urllib.parse.urlencode(params)
    li = xbmcgui.ListItem(label=label, offscreen=True)
    if art:
        li.setArt(art)
    if info:
        li.setInfo('video', info)
    if play:
        li.setProperty('IsPlayable', 'true')
    if ctx:
        li.addContextMenuItems(ctx)
    xbmcplugin.addDirectoryItem(H, _url + qs, li, folder)


def err(e):
    xbmcgui.Dialog().ok('Chyba', str(e)[:400])


H = int(sys.argv[1])
_url = sys.argv[0]
q = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
action = q.get('action')
page = int(q.get('page', 1))


def media_list(items, kind):
    for it in items:
        y = (it.get('release_date') or it.get('first_air_date') or '')[:4]
        title = it.get('title') or it.get('name')
        if it.get('poster_path'):
            art = {'poster': IMG + it['poster_path']}
        else:
            art = {'icon': _icon}
        prm = {'t': title, 'y': y, 'kind': kind}
        if it.get('original_title') or it.get('original_name'):
            prm['ot'] = it.get('original_title') or it.get('original_name')
        in_lib = lib_key(kind, title, y) in lib_all()
        lbl = 'Odobrať z knižnice' if in_lib else 'Do knižnice'
        ctx = [(lbl, 'RunPlugin(%s?action=libtoggle&%s)' %
                (_url, urllib.parse.urlencode(prm)))]
        add('%s (%s)' % (title, y or '?'), 'sources', prm, folder=True, art=art,
            info={'plot': it.get('overview', '')[:400],
                  'year': int(y) if y.isdigit() else 0}, ctx=ctx)


try:
    if action == 'movies':
        add('Populárne', 'list', {'p': 'movie/popular', 'kind': 'movie'})
        add('Trending', 'list', {'p': 'trending/movie/week', 'kind': 'movie'})
        add('Žánre', 'genres')
        add('Hľadať film', 'search', {'kind': 'movie'})
        xbmcplugin.endOfDirectory(H)

    elif action == 'tv':
        add('Populárne', 'list', {'p': 'tv/popular', 'kind': 'tv'})
        add('Hľadať seriál', 'search', {'kind': 'tv'})
        xbmcplugin.endOfDirectory(H)

    elif action == 'genres':
        for gid, gname in GENRES:
            add(gname, 'genre', {'id': gid})
        xbmcplugin.endOfDirectory(H)

    elif action == 'genre':
        data = tmdb('/discover/movie', with_genres=q['id'],
                    sort_by='popularity.desc', page=page)
        media_list(data.get('results', []), 'movie')
        if page < data.get('total_pages', 1) and page < 20:
            add('Ďalšia strana', 'genre', {'id': q['id'], 'page': page + 1})
        xbmcplugin.endOfDirectory(H)

    elif action == 'list':
        data = tmdb('/' + q['p'], page=page)
        media_list(data.get('results', []), q.get('kind', 'movie'))
        if page < data.get('total_pages', 1) and page < 20:
            add('Ďalšia strana', 'list',
                {'p': q['p'], 'kind': q.get('kind'), 'page': page + 1})
        xbmcplugin.endOfDirectory(H)

    elif action == 'search':
        what = xbmcgui.Dialog().input('Hľadať v TMDB')
        if what:
            kind = q.get('kind', 'movie')
            media_list(tmdb('/search/' + kind, query=what).get('results', []), kind)
        xbmcplugin.endOfDirectory(H)

    # ---- kra.sk ----

    elif action == 'kra':
        add('Filmy', 'kralist', {'m': 'popular', 'kind': 'movie'}, art={'icon': _icon})
        add('Novinky filmy', 'kralist', {'m': 'news', 'kind': 'movie'},
            art={'icon': _icon})
        add('Seriály', 'kralist', {'m': 'popular', 'kind': 'tvshow'},
            art={'icon': _icon})
        add('Novinky seriály', 'kralist', {'m': 'news', 'kind': 'tvshow'},
            art={'icon': _icon})
        add('Žánre', 'kragenres', art={'icon': _icon})
        add('Hľadať', 'krasearch', art={'icon': _icon})
        add('Diagnostika kra.sk', 'kradiag', art={'icon': _icon})
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kragenres':
        for g, gl in KRA_GENRES:
            add(gl, 'kragenre', {'g': g})
        xbmcplugin.endOfDirectory(H)

    elif action == 'kragenre':
        kind = 'movie'
        d, _t = kra_list('genre', {'type': kind, 'value': q['g'],
                                   'sort': 'year', 'order': 'desc'}, page)
        kra_render(d, kind, 'genre', {'g': q['g']}, page)
        xbmcplugin.setContent(H, 'movies')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kralist':
        m = q.get('m') or 'popular'
        kind = q.get('kind') or 'movie'
        prm = {'type': kind, 'order': 'desc'}
        extra = {'kind': kind}
        if m == 'popular':
            prm['sort'] = 'popularity'
        elif m == 'news':
            prm['sort'] = 'year'
        elif m == 'trending':
            prm['sort'] = 'trending'
        elif m == 'genre':
            prm['sort'] = 'year'
            prm['value'] = q.get('g') or ''
            extra['g'] = q.get('g') or ''
        elif m == 'search':
            prm['sort'] = 'score'
            prm['value'] = q.get('v') or ''
            extra['v'] = q.get('v') or ''
        d, _t = kra_list(m, prm, page)
        kra_render(d, kind, m, extra, page)
        xbmcplugin.setContent(H, 'movies' if kind == 'movie' else 'tvshows')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krasearch':
        what = xbmcgui.Dialog().input('Hľadať na kra.sk')
        if what:
            d, _t = kra_list('search', {'type': 'movie', 'value': what,
                                        'sort': 'score', 'order': 'desc'})
            kra_render(d, 'movie', 'search', {'v': what})
        xbmcplugin.setContent(H, 'movies')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kradetail':
        mid = q.get('id')
        if not mid:
            xbmcplugin.endOfDirectory(H, succeeded=False)
            sys.exit()
        d = kra_detail(mid)
        info = kra_info(d)
        title = kra_title(d)
        year = str(info.get('year') or '')
        ot = (d.get('info_labels') or {}).get('originaltitle') or ''
        base = {'t': title, 'y': year, 'ot': ot, 'kind': q.get('kind') or 'movie'}
        add('▶ Prehrať najlepší zdroj', 'krastreams', {'id': mid, 'auto': '1'},
            folder=False, play=True, art=kra_art(d), info=info)
        add('Zdroje', 'krastreams', {'id': mid}, folder=True,
            art=kra_art(d), info=info)
        add('Hľadať na Hellspy', 'hssources', base, folder=True, art={'icon': _icon},
            info=info)
        if (q.get('kind') or '') == 'tvshow' or info.get('mediatype') != 'movie':
            kids, _t = kra_list('parent', {'value': mid, 'sort': 'episode', 'size': 300})
            for e in kids:
                src = e.get('_source') or e
                src.setdefault('_id', e.get('_id'))
                inf = kra_info(src)
                lbl = 'S%02dE%02d · %s' % (inf.get('season') or 0,
                                          inf.get('episode') or 0,
                                          kra_title(src))
                add(lbl, 'krastreams', {'id': src['_id'], 'auto': '1'},
                    folder=False, play=True, art=kra_art(src), info=inf)
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krastreams':
        mid = q.get('id')
        if not mid:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        streams = kra_streams_list(mid)
        if not streams:
            raise KraError('žiadne zdroje — skús Hellspy')
        if q.get('auto') == '1':
            s = kra_best(streams)
            xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(
                path=kra_play({'ident': s.get('ident') or '',
                               'dl': s.get('download_url') or '',
                               'fs': '1' if kra_prov(s) == 'fastshare' else ''})))
            sys.exit()
        for s in streams:
            fs = '1' if kra_prov(s) == 'fastshare' else ''
            lbl = '%s · %s · %s · %s' % ('WS' if not fs else 'FS',
                                         kra_qname(kra_q(s.get('video'))),
                                         kra_langs(s) or '?', kra_size(s.get('size')))
            add(lbl, 'krastream', {'ident': s.get('ident') or '',
                                   'dl': s.get('download_url') or '', 'fs': fs},
                folder=False, play=True,
                info={'plot': (s.get('name') or '')[:300],
                      'size': int(s.get('size') or 0)})
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krastream':
        xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(
            path=kra_play({'ident': q.get('ident') or '',
                           'dl': q.get('dl') or '', 'fs': q.get('fs') or ''})))

    elif action == 'kradiag':
        kra_probe()
        xbmcplugin.endOfDirectory(H)

    # ---- Hellspy ----

    elif action == 'hssearch':
        what = xbmcgui.Dialog().input('Hľadať na Hellspy', defaultt=q.get('q', ''))
        if what:
            hs_list(what, '', '')
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'hssources':
        title = q.get('t') or ''
        year = q.get('y') or ''
        ot = q.get('ot') or ''
        hs_list('%s %s' % (title, year), title, year, ot)
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'hsplay':
        vid = q.get('id') or ''
        hsh = q.get('h') or ''
        if not vid or not hsh:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        url, sub = hs_best(vid, hsh)
        li = xbmcgui.ListItem(path=url)
        if sub:
            li.setSubtitles([sub])
        xbmcplugin.setResolvedUrl(H, True, li)

    # ---- koniec Hellspy ----

    elif action == 'libtoggle':
        e = {'kind': q.get('kind', 'movie'), 't': q['t'], 'y': q.get('y', ''),
             'id': q.get('id', ''), 'poster': q.get('poster', '')}
        added = lib_toggle(e)
        xbmcgui.Dialog().notification('MojeKino',
                                      'Pridané do knižnice' if added else 'Odobrané')

    elif action == 'seen':
        lib = lib_all()
        k = lib_key(q['kind'], q['t'], q.get('y', ''))
        if k in lib:
            lib[k]['seen'] = 0 if lib[k].get('seen') else 1
            jsave(_lib_file, lib)
        xbmc.executebuiltin('Container.Refresh')

    elif action == 'library':
        lib = lib_all()
        if not lib:
            add('— knižnica je prázdna —', 'library')
        for k, e in sorted(lib.items(), key=lambda x: -x[1].get('added', 0)):
            prm = {'t': e['t'], 'y': e.get('y', ''), 'kind': e['kind'],
                   'id': e.get('id', '')}
            art = {'poster': e['poster']} if e.get('poster') else {'icon': _icon}
            l1 = 'Označiť ako nevidené' if e.get('seen') else 'Označiť ako videné'
            ctx = [(l1, 'RunPlugin(%s?action=seen&%s)' %
                    (_url, urllib.parse.urlencode(prm))),
                   ('Odobrať z knižnice', 'RunPlugin(%s?action=libtoggle&%s)' %
                    (_url, urllib.parse.urlencode(prm)))]
            add(e['t'], 'sources', prm, folder=True, art=art,
                info={'playcount': e.get('seen', 0),
                      'year': int(e['y']) if e.get('y', '').isdigit() else 0}, ctx=ctx)
        xbmcplugin.endOfDirectory(H)

    elif action == 'continue':
        p = jload(_prog_file)
        if not p:
            add('— zatiaľ nič —', 'continue')
        for sid, e in sorted(p.items(), key=lambda x: -x[1].get('ts', 0)):
            add('%s — S%02dE%02d' % (e['t'], e['s'], e['e']), 'episodes',
                {'id': sid, 't': e['t']})
        xbmcplugin.endOfDirectory(H)

    elif action == 'wssearch':
        what = xbmcgui.Dialog().input('Hľadať na Webshare', defaultt=q.get('q', ''))
        c = creds()
        if what and c:
            res = Ws(c['u'], c['p']).search(what)
            for f in sorted(res, key=lambda f: -QORDER.get(quality(f['name']), 0)):
                add(f['name'], 'play', {'ident': f['ident']}, folder=False, play=True,
                    info={'plot': fmt_size(f['size'])})
        xbmcplugin.endOfDirectory(H)

    elif action == 'sources':
        title, year = q['t'], q.get('y') or ''
        kind = q.get('kind', 'movie')
        if kind == 'tv' and q.get('id'):
            add('Epizódy', 'episodes', {'id': q['id'], 't': title}, folder=True)
        base = {'t': title, 'y': year, 'kind': kind, 'id': q.get('id', '')}
        c = creds()
        res = collect_sources(Ws(c['u'], c['p']), [title, q.get('ot', '')], year) if c else []
        if res:
            add('▶ Prehrať najlepší zdroj (Webshare)', 'play',
                dict(base, ident=res[0][1]['ident']), folder=False, play=True)
            for sc, f in res:
                add('WS · ' + f['name'], 'play', dict(base, ident=f['ident']),
                    folder=False, play=True, info={'plot': fmt_size(f['size'])})
        add('Hľadať na Hellspy', 'hssources',
            {'t': title, 'y': year, 'ot': q.get('ot', '')}, folder=True,
            art={'icon': _icon})
        if not res:
            add('Hľadať ručne na Webshare', 'wssearch', {'q': title})
        xbmcplugin.endOfDirectory(H)

    elif action == 'episodes':
        data = tmdb('/tv/' + q['id'])
        for s in data.get('seasons', []):
            if s.get('season_number', 0) == 0:
                continue
            add('Séria %d (%d ep.)' % (s['season_number'], s.get('episode_count', 0)),
                'season', {'id': q['id'], 't': q['t'], 's': s['season_number']})
        xbmcplugin.endOfDirectory(H)

    elif action == 'season':
        data = tmdb('/tv/%s/season/%s' % (q['id'], q['s']))
        for e in data.get('episodes', []):
            add('%02d. %s' % (e['episode_number'], e.get('name') or ''),
                'sources', {'t': '%s S%02dE%02d' % (q['t'], int(q['s']),
                                                    e['episode_number']),
                            'y': (e.get('air_date') or '')[:4],
                            'kind': 'tv', 'id': q['id']},
                folder=True, info={'plot': (e.get('overview') or '')[:300]})
        xbmcplugin.endOfDirectory(H)

    elif action == 'play':
        c = creds()
        if not c:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        if q.get('kind') == 'tv' and q.get('id'):
            m = re.search(r's(\d{2})e(\d{2})', norm(q.get('t', '')))
            if m:
                prog_set(q['id'], re.sub(r'\s*S\d{2}E\d{2}', '', q['t']),
                         int(m.group(1)), int(m.group(2)))
        w = Ws(c['u'], c['p'])
        ident = q.get('ident')
        pw = None
        try:
            w.play_url(ident)
        except WsError as e:
            if e.code == 'protected':
                pw = xbmcgui.Dialog().input('Heslo k súboru',
                                            option=xbmcgui.ALPHANUM_HIDE_INPUT)
        try:
            xbmcplugin.setResolvedUrl(H, True,
                                      xbmcgui.ListItem(path=w.play_url(ident, pw)))
        except WsError as e:
            err(e)
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())

    elif action == 'settings':
        c = conf()
        d = xbmcgui.Dialog()
        srv = d.input('Server: test / sc', defaultt=c['srv'])
        if srv in ('test', 'sc'):
            c['srv'] = srv
        pref = d.input('Dabing: any / cz / sk', defaultt=c['pref'])
        if pref in ('any', 'cz', 'sk'):
            c['pref'] = pref
        mq = d.input('Kvalita: 2160 / 1080 / 720 / 480', defaultt=c['minq'])
        if mq in ('2160', '1080', '720', '480'):
            c['minq'] = mq
        hs = d.input('Hellspy zapnuté: 1 / 0', defaultt=c['hs_on'])
        if hs in ('0', '1'):
            c['hs_on'] = hs
        jsave(_conf_file, c)
        d.ok('Nastavenia', 'Uložené: %s / %s / %s / HS %s' %
             (c['srv'], c['pref'], c['minq'], c['hs_on']))

    else:
        add('Filmy', 'movies')
        add('Seriály', 'tv')
        add('kra.sk', 'kra', art={'icon': _icon})
        add('Hellspy', 'hssearch', art={'icon': _icon})
        add('Knižnica', 'library')
        add('Pokračovať v sledovaní', 'continue')
        add('Hľadať na Webshare', 'wssearch')
        add('Nastavenia', 'settings')
        xbmcplugin.endOfDirectory(H)
# -*- coding: utf-8 -*-
import sys, os, re, json, time, hashlib, uuid, socket, unicodedata
import urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET
import difflib
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs

_addon = xbmcaddon.Addon()
_data_dir = xbmcvfs.translatePath('special://profile/addon_data/' + _addon.getAddonInfo('id'))
_creds_file = os.path.join(_data_dir, 'creds.json')
_conf_file = os.path.join(_data_dir, 'conf.json')
_cache_file = os.path.join(_data_dir, 'cache.json')
_lib_file = os.path.join(_data_dir, 'library.json')
_prog_file = os.path.join(_data_dir, 'progress.json')
_icon = os.path.join(_addon.getAddonInfo('path'), 'icon3.png')

TMDB_KEY = '44c9c4403a36b8eef3186db47ed91557'
TMDB = 'https://api.themoviedb.org/3'
IMG = 'https://image.tmdb.org/t/p/w342'
BASE = 'https://webshare.cz'
API = BASE + '/api/'
REALM = ':Webshare:'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
HEADERS = {'User-Agent': UA, 'Referer': BASE + '/',
           'Content-Type': 'application/x-www-form-urlencoded',
           'Accept-Encoding': 'identity'}
MIN_INTERVAL = 1.2
BACKOFF = (2, 5, 12)
CACHE_TTL = 6 * 3600
ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
GENRES = [(28, 'Akcia'), (12, 'Dobrodružné'), (16, 'Animované'), (35, 'Komédia'),
          (80, 'Krimi'), (18, 'Dráma'), (27, 'Horor'), (10749, 'Romantické'),
          (878, 'Sci-fi'), (53, 'Thriller'), (99, 'Dokument'), (14, 'Fantasy')]
QORDER = {'2160': 3, '1080': 2, '720': 1, '480': 0}

KRA_TEST = 'https://kodi-test.onrender.com/api'
KRA_SC = 'https://stream-cinema.online/kodi'
KRA_TOKEN = '9ajdu4xyn1ig8nxsodr3'
KRA_VER = '1.3.26'
KRA_PAGE = 30
KRA_GENRES = [('Action', 'Akcia'), ('Adventure', 'Dobrodružné'),
              ('Animation', 'Animované'), ('Comedy', 'Komédia'),
              ('Crime', 'Krimi'), ('Documentary', 'Dokument'),
              ('Drama', 'Dráma'), ('Family', 'Rodinné'), ('Fantasy', 'Fantasy'),
              ('Horror', 'Horor'), ('Romance', 'Romantické'),
              ('Science Fiction', 'Sci-fi'), ('Thriller', 'Thriller')]

FS_FREE = 'https://fastshare.cz/free/?lang=cs&u='

HS_API = 'https://api.hellspy.to/gw'
HS_HEADERS = {'User-Agent': UA, 'Accept': 'application/json',
              'Referer': 'https://www.hellspy.to/'}
HS_MAX = 8


def _to64(v, n):
    out = []
    while n > 0:
        n -= 1
        out.append(ITOA64[v & 0x3f])
        v >>= 6
    return ''.join(out)


def md5crypt(pw, salt):
    if isinstance(pw, str):
        pw = pw.encode()
    if isinstance(salt, str):
        salt = salt.encode()
    salt = salt.split(b'$', 1)[0][:8]
    ctx = bytearray(pw + b'$1$' + salt)
    final = hashlib.md5(pw + salt + pw).digest()
    for pl in range(len(pw), 0, -16):
        ctx.extend(final[:min(pl, 16)])
    i = len(pw)
    while i:
        ctx.append(0 if i & 1 else pw[0])
        i >>= 1
    final = hashlib.md5(ctx).digest()
    for i in range(1000):
        c = bytearray()
        c.extend(pw if (i & 1) else final[:16])
        if i % 3:
            c.extend(salt)
        if i % 7:
            c.extend(pw)
        c.extend(final[:16] if (i & 1) else pw)
        final = hashlib.md5(c).digest()
    return ('$1$' + salt.decode() + '$' +
            _to64((final[0] << 16) | (final[6] << 8) | final[12], 4) +
            _to64((final[1] << 16) | (final[7] << 8) | final[13], 4) +
            _to64((final[2] << 16) | (final[8] << 8) | final[14], 4) +
            _to64((final[3] << 16) | (final[9] << 8) | final[15], 4) +
            _to64((final[4] << 16) | (final[10] << 8) | final[5], 4) +
            _to64(final[11], 2))


def jload(p):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def jsave(p, d):
    xbmcvfs.mkdirs(_data_dir)
    with open(p, 'w') as f:
        json.dump(d, f)


def conf():
    c = jload(_conf_file)
    c.setdefault('tmdb', TMDB_KEY)
    c.setdefault('pref', 'any')
    c.setdefault('minq', '1080')
    c.setdefault('maxsrc', 12)
    c.setdefault('hs_on', '1')
    c.setdefault('srv', 'test')
    return c


def creds():
    c = jload(_creds_file)
    if c.get('u') and c.get('p'):
        return c
    d = xbmcgui.Dialog()
    u = d.input('Webshare e-mail')
    if not u:
        return {}
    p = d.input('Webshare heslo', option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not p:
        return {}
    jsave(_creds_file, {'u': u, 'p': p})
    return {'u': u, 'p': p}


def dev_uuid():
    c = jload(_conf_file)
    u = c.get('duuid') or ''
    if not u:
        u = str(uuid.uuid4())
        c['duuid'] = u
        jsave(_conf_file, c)
    return u


def cache_get(key):
    e = jload(_cache_file).get(key)
    if e and time.time() - e['ts'] < CACHE_TTL:
        return e['items']
    return None


def cache_put(key, items):
    d = jload(_cache_file)
    d[key] = {'ts': time.time(), 'items': items}
    if len(d) > 400:
        for k in sorted(d, key=lambda k: d[k]['ts'])[:120]:
            d.pop(k, None)
    jsave(_cache_file, d)


def lib_key(kind, t, y):
    return '%s|%s|%s' % (kind, norm(t), y)


def lib_all():
    return jload(_lib_file)


def lib_toggle(entry):
    lib = lib_all()
    k = lib_key(entry['kind'], entry['t'], entry.get('y', ''))
    if k in lib:
        lib.pop(k)
        jsave(_lib_file, lib)
        return False
    entry['added'] = time.time()
    entry['seen'] = 0
    lib[k] = entry
    jsave(_lib_file, lib)
    return True


def prog_set(show_id, show, season, ep):
    p = jload(_prog_file)
    p[show_id] = {'t': show, 'id': show_id, 's': season, 'e': ep, 'ts': time.time()}
    jsave(_prog_file, p)


class WsError(Exception):
    def __init__(self, code, msg=''):
        self.code = str(code)
        super().__init__(code + ': ' + msg)


class Ws:
    def __init__(self, user, pw):
        self.user, self.pw = user, pw
        self.tok = ''
        self._last = 0.0

    def _throttle(self):
        w = MIN_INTERVAL - (time.time() - self._last)
        if w > 0:
            time.sleep(w)
        self._last = time.time()

    def _call(self, fnct, data, retries=3):
        for a in range(retries):
            self._throttle()
            try:
                body = urllib.parse.urlencode(data).encode()
                req = urllib.request.Request(API + fnct + '/', data=body,
                                             headers=HEADERS, method='POST')
                with urllib.request.urlopen(req, timeout=20) as r:
                    root = ET.fromstring(r.read().decode('utf-8', 'replace'))
            except (urllib.error.URLError, socket.timeout, ET.ParseError) as e:
                if a == retries - 1:
                    raise WsError('network', str(e))
                time.sleep(BACKOFF[min(a, len(BACKOFF) - 1)])
                continue
            if root.findtext('status') == 'OK':
                return root
            st = root.findtext('status') or '?'
            er = root.findtext('error') or ''
            if er == 'Too many requests' and a < retries - 1:
                time.sleep(BACKOFF[min(a, len(BACKOFF) - 1)])
                continue
            raise WsError(er or ('%s/%s' % (fnct, st)))
        raise WsError('network')

    def login(self):
        if self.tok:
            return self.tok
        ud = {'username_or_email': self.user}
        salt = self._call('salt', ud).findtext('salt')
        enc = hashlib.sha1(md5crypt(self.pw, salt).encode()).hexdigest()
        digest = hashlib.md5((self.user + REALM + enc).encode()).hexdigest()
        ld = {'username_or_email': self.user, 'password': enc,
              'digest': digest, 'keep_logged_in': 1}
        tok = self._call('login', ld).findtext('token')
        if not tok:
            raise WsError('login', 'bez tokenu')
        self.tok = tok
        return tok

    def search(self, what, limit=40):
        ck = 's:' + what
        hit = cache_get(ck)
        if hit is not None:
            return hit
        self.login()
        root = self._call('search', {'what': what, 'category': 'video',
                                     'sort': 'relevance', 'limit': limit,
                                     'offset': 0, 'wst': self.tok,
                                     'maybe_removed': 'true'})
        items = [{'ident': f.findtext('ident'), 'name': f.findtext('name'),
                  'size': int(f.findtext('size') or 0),
                  'protected': f.findtext('password') == '1'} for f in root.iter('file')]
        cache_put(ck, items)
        return items

    def play_url(self, ident, password=None):
        self.login()
        pd = {'ident': ident, 'wst': self.tok}
        prot = self._call('file_protected', pd).findtext('protected')
        if prot == '1' and not password:
            raise WsError('protected', 'heslo')
        pw = {}
        if password:
            salt = self._call('file_password_salt', pd).findtext('salt')
            if salt:
                pw['password'] = hashlib.sha1(
                    md5crypt(password, salt).encode()).hexdigest()
            else:
                pw['password'] = password
        fails = []
        for dt in ('video_stream', 'file_download'):
            data = {'ident': ident, 'wst': self.tok, 'download_type': dt,
                    'device_uuid': dev_uuid()}
            data.update(pw)
            try:
                link = self._call('file_link', data).findtext('link')
            except WsError as e:
                fails.append('%s: %s' % (dt, e.code))
                continue
            if link:
                return link + '|' + urllib.parse.urlencode(
                    {'Cookie': 'wst=' + self.tok, 'User-Agent': UA})
            fails.append('%s: prazdny link' % dt)
        raise WsError('link', ' | '.join(fails))


# ---------------- Hellspy (free) ----------------

class HsError(Exception):
    pass


def hs_http(path):
    req = urllib.request.Request(HS_API + path, headers=HS_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        raise HsError('HTTP %d @ hellspy' % e.code)
    except (urllib.error.URLError, socket.timeout) as e:
        raise HsError('sieť: %s' % str(e)[:60])
    except ValueError:
        raise HsError('odpoveď nie je JSON')


def hs_search(query):
    ck = 'h:' + norm(query)
    hit = cache_get(ck)
    if hit is not None:
        return hit
    d = hs_http('/search?' + urllib.parse.urlencode(
        {'query': query, 'offset': 0, 'limit': 64}))
    out = []
    for it in d.get('items') or []:
        if it.get('objectType') != 'GWSearchVideo':
            continue
        if not it.get('id') or not it.get('fileHash'):
            continue
        it['title'] = it.get('title') or it.get('name') or ''
        if not it['title']:
            continue
        out.append(it)
    cache_put(ck, out)
    return out


def hs_detail(video_id, file_hash):
    d = hs_http('/video/%s/%s' % (video_id, file_hash))
    conv = d.get('conversions') or {}
    out = []
    for k, u in conv.items():
        try:
            q = int(k)
        except Exception:
            continue
        if not u:
            continue
        if u.startswith('//'):
            u = 'https:' + u
        out.append((q, u))
    out.sort(key=lambda x: -x[0])
    if not out and d.get('download'):
        u = d['download']
        if u.startswith('//'):
            u = 'https:' + u
        out.append((0, u))
    return out, (d.get('subtitles') or []), (d.get('title') or '')


def hs_collect(titles, year):
    if conf().get('hs_on') != '1':
        return []
    titles = [t for t in titles if t]
    queries = []
    for t in titles:
        for qq in (('%s %s' % (t, year)).strip(), t):
            if qq and qq not in queries:
                queries.append(qq)
    scored = {}
    for query in queries[:4]:
        try:
            res = hs_search(query)
        except HsError as e:
            xbmc.log('MKRA hs_collect: %s' % e, xbmc.LOGWARNING)
            continue
        for it in res:
            sc = 0
            for t in titles:
                sc = max(sc, match_score(it.get('title') or '', t, year))
            if sc > 0 and int(it.get('size') or 0) > 30 * 1024 * 1024:
                scored[str(it['id'])] = (sc, it)
    out = list(scored.values())
    out.sort(key=lambda x: -x[0])
    return out[:HS_MAX]


def hs_best(video_id, file_hash):
    conv, subs, _t = hs_detail(video_id, file_hash)
    if not conv:
        raise HsError('Hellspy nevrátil odkaz')
    url = conv[0][1]
    sub = ''
    for s in subs:
        lg = (s.get('language') or '').lower()
        if lg in ('sk', 'cz', 'cs') and s.get('link'):
            sub = s['link']
            if sub.startswith('//'):
                sub = 'https:' + sub
            break
    return url, sub


def hs_list(query, title, year, ot=''):
    try:
        res = hs_collect([title or query, ot], year)
    except HsError as e:
        err(e)
        return
    if not res:
        add('— na Hellspy nič —', 'hssearch', {'q': title or query})
        return
    for sc, it in res:
        conv, subs, ttl = ([], [], '')
        try:
            conv, subs, ttl = hs_detail(it['id'], it['fileHash'])
        except HsError:
            pass
        qq = conv[0][0] if conv else 0
        lbl = '%s · %s · %s' % (kra_qname(QORDER.get(str(qq), 0) if qq else 0),
                                (it.get('title') or '')[:70],
                                fmt_size(it.get('size') or 0))
        info = {'plot': (it.get('title') or '')[:300],
                'size': int(it.get('size') or 0)}
        if qq:
            info['duration'] = int(it.get('duration') or 0)
        add(lbl, 'hsplay', {'id': it['id'], 'h': it['fileHash']},
            folder=False, play=True, info=info)


# ---------------- kra.sk (stream-cinema backend) ----------------

class KraError(Exception):
    pass


def kra_base():
    return KRA_SC if conf().get('srv') == 'sc' else KRA_TEST


def kra_http(path, params=None):
    sc = conf().get('srv') == 'sc'
    uid = dev_uuid()
    p = {}
    h = {'User-Agent': UA, 'Accept': 'application/json'}
    if sc:
        p.update({'uid': uid, 'ver': KRA_VER, 'lang': 'sk', 'v': '1'})
        h['X-UID'] = uid
        h['X-LANG'] = 'sk'
        h['X-VER'] = KRA_VER
        h['Accept'] = 'application/vnd.bbaron.kodi-plugin-v%s+json' % KRA_VER
    else:
        p['access_token'] = KRA_TOKEN
    if params:
        p.update(params)
    url = (kra_base() + path) if path.startswith('/') else path
    url += ('&' if '?' in url else '?') + urllib.parse.urlencode(p)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        xbmc.log('MKRA http %d %s' % (e.code, url), xbmc.LOGWARNING)
        raise KraError('HTTP %d @ %s' % (e.code, path.split('?')[0]))
    except (urllib.error.URLError, socket.timeout) as e:
        raise KraError('sieť: %s' % str(e)[:70])
    try:
        return json.loads(raw)
    except ValueError:
        raise KraError('odpoveď nie je JSON')


def kra_lang(d):
    labels = d.get('i18n_info_labels') or []
    for want in ('sk', 'cs'):
        for l in labels:
            if l.get('lang') == want:
                return l
    return labels[0] if labels else {}


def kra_title(d):
    l = kra_lang(d)
    info = d.get('info_labels') or {}
    return l.get('title') or info.get('originaltitle') or info.get('title') or '?'


def kra_art(d):
    l = kra_lang(d)
    art = l.get('art') or {}
    out = {}
    if art.get('poster'):
        out['poster'] = art['poster']
    if art.get('fanart'):
        out['fanart'] = art['fanart']
    if not out:
        out['icon'] = _icon
    return out


def kra_info(d):
    l = kra_lang(d)
    info = d.get('info_labels') or {}
    y = info.get('year')
    out = {'plot': (l.get('plot') or '')[:600],
           'year': int(y) if y else 0,
           'mediatype': 'movie' if info.get('mediatype') == 'movie' else 'video'}
    if info.get('genre'):
        out['genre'] = info['genre']
    if info.get('duration'):
        out['duration'] = int(info['duration'])
    if info.get('mpaa'):
        out['mpaa'] = info['mpaa']
    if info.get('director'):
        out['director'] = ', '.join(info['director'])
    if info.get('season'):
        out['season'] = int(info['season'])
    if info.get('episode'):
        out['episode'] = int(info['episode'])
    return out


def kra_size(b):
    try:
        b = int(b)
    except Exception:
        return ''
    if b <= 0:
        return ''
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if b < 1024:
            return '%d %s' % (b, u)
        b //= 1024
    return '%d PB' % b


def kra_q(video):
    try:
        h = int((video or [{}])[0].get('height') or 0)
    except Exception:
        h = 0
    if h >= 2000:
        return 3
    if h >= 1000:
        return 2
    if h >= 700:
        return 1
    return 0


def kra_qname(q):
    return ('SD', '720p', '1080p', '4K')[q]


def kra_prov(s):
    return (s.get('provider') or '').lower()


def kra_streams_list(media_id):
    d = kra_http('/media/' + media_id + '/streams')
    out = []
    for s in d if isinstance(d, list) else []:
        if not isinstance(s, dict):
            continue
        prov = kra_prov(s)
        if prov not in ('webshare', 'fastshare'):
            continue
        if not s.get('available', True):
            continue
        if not s.get('ident'):
            continue
        out.append(s)
    out.sort(key=lambda s: (-kra_q(s.get('video')), -(int(s.get('size') or 0))))
    return out


def kra_langs(s):
    out = []
    for a in s.get('audio') or []:
        lg = (a.get('language') or '').upper()
        if lg and lg not in out:
            out.append(lg)
    return '/'.join(out)


def kra_best(streams):
    for s in streams:
        if kra_prov(s) == 'webshare' and kra_q(s.get('video')) >= 2:
            return s
    for s in streams:
        if kra_prov(s) == 'webshare':
            return s
    return streams[0] if streams else None


def kra_play(prm):
    ident = prm.get('ident') or ''
    if prm.get('fs') == '1' and ident:
        return FS_FREE + ident + '|' + urllib.parse.urlencode(
            {'User-Agent': UA, 'Referer': 'https://fastshare.cz/'})
    dl = prm.get('dl') or ''
    if dl:
        return dl
    if not ident:
        raise KraError('chýba ident')
    c = creds()
    if not c:
        raise KraError('chýba prihlásenie na Webshare')
    return Ws(c['u'], c['p']).play_url(ident)


def kra_list(fname, params=None, page=1):
    prm = {'size': KRA_PAGE}
    if page > 1:
        prm['from'] = (page - 1) * KRA_PAGE
    if params:
        prm.update(params)
    d = kra_http('/media/filter/v2/' + fname, prm)
    data = d.get('data') or []
    t = d.get('total')
    if isinstance(t, dict):
        t = t.get('value')
    try:
        total = int(t or 0)
    except Exception:
        total = 0
    return data, total


def kra_add_item(d, kind):
    info = kra_info(d)
    y = info.get('year') or 0
    title = kra_title(d)
    prm = {'id': d.get('_id') or '', 'kind': kind, 't': title, 'y': y,
           'ot': (d.get('info_labels') or {}).get('originaltitle') or ''}
    in_lib = lib_key(kind, title, str(y)) in lib_all()
    lbl = 'Odobrať z knižnice' if in_lib else 'Do knižnice'
    ctx = [(lbl, 'RunPlugin(%s?action=libtoggle&%s)' %
            (_url, urllib.parse.urlencode({'t': title, 'y': y, 'kind': kind,
                                           'id': d.get('_id') or '',
                                           'poster': kra_art(d).get('poster', '')})))]
    cnt = ((d.get('available_streams') or {}).get('count')) or 0
    label = title
    if y:
        label += ' (%s)' % y
    if cnt:
        label += ' · %d×' % cnt
    add(label, 'kradetail', prm, folder=True, art=kra_art(d), info=info, ctx=ctx)


def kra_render(d, kind, m, extra=None, page=1):
    data = d.get('data') if isinstance(d, dict) else d
    data = [x for x in (data or []) if isinstance(x, dict)]
    if not data:
        add('— nič sa nenašlo —', 'kra')
        return
    for it in data:
        src = it.get('_source') or it
        src.setdefault('_id', it.get('_id'))
        kra_add_item(src, kind)
    if len(data) >= KRA_PAGE - 2:
        p = dict(extra or {})
        p.update({'m': m, 'page': page + 1})
        if kind:
            p['kind'] = kind
        add('Ďalšia strana', 'kralist', p)


def kra_detail(media_id):
    return kra_http('/media/' + media_id)


def kra_probe():
    out = []
    out.append('server: %s' % conf().get('srv'))
    for nm, base in (('test', KRA_TEST), ('sc', KRA_SC)):
        try:
            req = urllib.request.Request(
                base + '/media/filter/v2/popular?type=movie&size=1&uid=%s&ver=%s&lang=sk&v=1'
                % (dev_uuid(), KRA_VER),
                headers={'User-Agent': UA, 'X-UID': dev_uuid(), 'X-LANG': 'sk',
                         'X-VER': KRA_VER,
                         'Accept': 'application/vnd.bbaron.kodi-plugin-v%s+json' % KRA_VER})
            with urllib.request.urlopen(req, timeout=25) as r:
                out.append('%s: %d' % (nm, r.status))
        except urllib.error.HTTPError as e:
            out.append('%s: HTTP %d' % (nm, e.code))
        except Exception as e:
            out.append('%s FAIL: %s' % (nm, str(e)[:80]))
    try:
        d = kra_http('/media/filter/v2/popular', {'type': 'movie', 'size': 1,
                                                  'sort': 'popularity', 'order': 'desc'})
        t = d.get('total')
        if isinstance(t, dict):
            t = t.get('value')
        out.append('katalóg OK, filmov: %s' % t)
    except Exception as e:
        out.append('katalóg FAIL: %s' % str(e)[:120])
    c = creds()
    out.append('webshare: %s' % ('áno' if c else 'nie'))
    mid = ''
    try:
        d = kra_http('/media/filter/v2/news', {'type': 'movie', 'size': 1,
                                               'sort': 'year', 'order': 'desc'})
        data = [x for x in (d.get('data') or []) if isinstance(x, dict)]
        mid = (data[0].get('_id') or '') if data else ''
        out.append('test film: %s' % (mid or 'žiadny'))
    except Exception as e:
        out.append('test film FAIL: %s' % str(e)[:120])
    sl = []
    if mid:
        try:
            det = kra_detail(mid)
            out.append('detail OK, kľúčov: %d' % len(det.keys()))
        except Exception as e:
            out.append('detail FAIL: %s' % str(e)[:120])
        try:
            sl = kra_streams_list(mid)
            ws = len([x for x in sl if kra_prov(x) == 'webshare'])
            fs = len([x for x in sl if kra_prov(x) == 'fastshare'])
            out.append('zdrojov: %d (WS %d, FS %d)' % (len(sl), ws, fs))
        except Exception as e:
            out.append('streams FAIL: %s' % str(e)[:120])
        wslist = [x for x in sl if kra_prov(x) == 'webshare']
        if wslist and c:
            try:
                u = Ws(c['u'], c['p']).play_url(wslist[0].get('ident') or '')
                out.append('WS odkaz OK, %d znakov' % len(u))
            except Exception as e:
                out.append('WS odkaz FAIL: %s' % str(e)[:200])
        fslist = [x for x in sl if kra_prov(x) == 'fastshare']
        if fslist:
            ident = fslist[0].get('ident') or ''
            try:
                req = urllib.request.Request(
                    FS_FREE + ident,
                    headers={'User-Agent': UA, 'Referer': 'https://fastshare.cz/'},
                    method='HEAD')
                with urllib.request.urlopen(req, timeout=25) as r:
                    out.append('FS free %d, typ %s, dĺžka %s' % (
                        r.status, r.headers.get('Content-Type') or '?',
                        r.headers.get('Content-Length') or '?'))
            except urllib.error.HTTPError as e:
                out.append('FS free FAIL HTTP %d' % e.code)
            except Exception as e:
                out.append('FS free FAIL: %s' % str(e)[:150])
    try:
        res = hs_search('spider man')
        out.append('hellspy OK, nájdené: %d' % len(res))
    except Exception as e:
        out.append('hellspy FAIL: %s' % str(e)[:120])
    txt = '\n'.join(out)
    xbmc.log('=== MKRA PROBE10 ===\n' + txt, xbmc.LOGWARNING)
    xbmcgui.Dialog().textviewer('Diagnostika kra.sk 10', txt)


def tmdb(path, **params):
    params['api_key'] = conf()['tmdb']
    params.setdefault('language', 'cs-CZ')
    url = TMDB + path + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9 ]+', ' ', s.lower())


def quality(name):
    n = name.lower()
    for k in ('2160', '1080', '720', '480'):
        if k in n:
            return k
    return '480'


def match_score(name, title, year):
    n = norm(name)
    m = re.search(r's(\d{2})e(\d{2})', norm(title))
    if m:
        s, e = m.group(1), m.group(2)
        if not ('s%se%s' % (s, e) in n or '%dx%s' % (int(s), e) in n
                or '%dx%d' % (int(s), int(e)) in n):
            return 0
        base = re.sub(r's\d{2}e\d{2}', ' ', norm(title))
    else:
        base = norm(title)
    toks = [t for t in base.split() if len(t) > 1]
    if not toks:
        return 0
    hit = sum(1 for t in toks if t in n)
    need = len(toks) if len(toks) <= 2 else -(-len(toks) * 7 // 10)
    if hit < need:
        return 0
    s = hit * 20
    years = re.findall(r'\b(19\d{2}|20\d{2})\b', n)
    if year:
        if year in years:
            s += 40
        elif years:
            if abs(int(years[0]) - int(year)) > 1:
                return 0
            s += 10
        else:
            s -= 10
    s += QORDER.get(quality(name), 0) * 12
    pref = conf().get('pref', 'any')
    if pref == 'cz':
        s += 30 if ('dabing' in n or re.search(r'\bcz\b', n)) else -20
    elif pref == 'sk':
        s += 30 if ('dabing' in n or re.search(r'\bsk\b', n)) else -20
    return s


def collect_sources(w, titles, year):
    titles = [t for t in titles if t]
    queries = []
    for t in titles:
        for suf in ('', 'cz dabing', 'dabing', 'titulky', 'cz', '4k', '2160p'):
            qq = ('%s %s %s' % (t, year, suf)).strip()
            if qq not in queries:
                queries.append(qq)
    queries = queries[:8]
    found = {}
    for query in queries:
        for f in w.search(query):
            found[f['ident']] = f
    scored = []
    for f in found.values():
        sc = max(match_score(f['name'], t, year) for t in titles)
        if sc > 0 and f['size'] > 30 * 1024 * 1024:
            scored.append((sc, f))
    scored.sort(key=lambda x: -x[0])
    minq = conf().get('minq', '1080')
    lim = QORDER.get(minq, 2)
    top = [x for x in scored if QORDER.get(quality(x[1]['name']), 0) >= lim]
    return (top or scored)[:int(conf().get('maxsrc', 12))]


def fmt_size(b):
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if b < 1024:
            return '%d %s' % (b, u)
        b //= 1024
    return '%d PB' % b


def add(label, act, params=None, folder=True, art=None, info=None, play=False, ctx=None):
    qs = '?action=' + act
    if params:
        qs += '&' + urllib.parse.urlencode(params)
    li = xbmcgui.ListItem(label=label, offscreen=True)
    if art:
        li.setArt(art)
    if info:
        li.setInfo('video', info)
    if play:
        li.setProperty('IsPlayable', 'true')
    if ctx:
        li.addContextMenuItems(ctx)
    xbmcplugin.addDirectoryItem(H, _url + qs, li, folder)


def err(e):
    xbmcgui.Dialog().ok('Chyba', str(e)[:400])


H = int(sys.argv[1])
_url = sys.argv[0]
q = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
action = q.get('action')
page = int(q.get('page', 1))


def media_list(items, kind):
    for it in items:
        y = (it.get('release_date') or it.get('first_air_date') or '')[:4]
        title = it.get('title') or it.get('name')
        if it.get('poster_path'):
            art = {'poster': IMG + it['poster_path']}
        else:
            art = {'icon': _icon}
        prm = {'t': title, 'y': y, 'kind': kind}
        if it.get('original_title') or it.get('original_name'):
            prm['ot'] = it.get('original_title') or it.get('original_name')
        in_lib = lib_key(kind, title, y) in lib_all()
        lbl = 'Odobrať z knižnice' if in_lib else 'Do knižnice'
        ctx = [(lbl, 'RunPlugin(%s?action=libtoggle&%s)' %
                (_url, urllib.parse.urlencode(prm)))]
        add('%s (%s)' % (title, y or '?'), 'sources', prm, folder=True, art=art,
            info={'plot': it.get('overview', '')[:400],
                  'year': int(y) if y.isdigit() else 0}, ctx=ctx)


try:
    if action == 'movies':
        add('Populárne', 'list', {'p': 'movie/popular', 'kind': 'movie'})
        add('Trending', 'list', {'p': 'trending/movie/week', 'kind': 'movie'})
        add('Žánre', 'genres')
        add('Hľadať film', 'search', {'kind': 'movie'})
        xbmcplugin.endOfDirectory(H)

    elif action == 'tv':
        add('Populárne', 'list', {'p': 'tv/popular', 'kind': 'tv'})
        add('Hľadať seriál', 'search', {'kind': 'tv'})
        xbmcplugin.endOfDirectory(H)

    elif action == 'genres':
        for gid, gname in GENRES:
            add(gname, 'genre', {'id': gid})
        xbmcplugin.endOfDirectory(H)

    elif action == 'genre':
        data = tmdb('/discover/movie', with_genres=q['id'],
                    sort_by='popularity.desc', page=page)
        media_list(data.get('results', []), 'movie')
        if page < data.get('total_pages', 1) and page < 20:
            add('Ďalšia strana', 'genre', {'id': q['id'], 'page': page + 1})
        xbmcplugin.endOfDirectory(H)

    elif action == 'list':
        data = tmdb('/' + q['p'], page=page)
        media_list(data.get('results', []), q.get('kind', 'movie'))
        if page < data.get('total_pages', 1) and page < 20:
            add('Ďalšia strana', 'list',
                {'p': q['p'], 'kind': q.get('kind'), 'page': page + 1})
        xbmcplugin.endOfDirectory(H)

    elif action == 'search':
        what = xbmcgui.Dialog().input('Hľadať v TMDB')
        if what:
            kind = q.get('kind', 'movie')
            media_list(tmdb('/search/' + kind, query=what).get('results', []), kind)
        xbmcplugin.endOfDirectory(H)

    # ---- kra.sk ----

    elif action == 'kra':
        add('Filmy', 'kralist', {'m': 'popular', 'kind': 'movie'}, art={'icon': _icon})
        add('Novinky filmy', 'kralist', {'m': 'news', 'kind': 'movie'},
            art={'icon': _icon})
        add('Seriály', 'kralist', {'m': 'popular', 'kind': 'tvshow'},
            art={'icon': _icon})
        add('Novinky seriály', 'kralist', {'m': 'news', 'kind': 'tvshow'},
            art={'icon': _icon})
        add('Žánre', 'kragenres', art={'icon': _icon})
        add('Hľadať', 'krasearch', art={'icon': _icon})
        add('Diagnostika kra.sk', 'kradiag', art={'icon': _icon})
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kragenres':
        for g, gl in KRA_GENRES:
            add(gl, 'kragenre', {'g': g})
        xbmcplugin.endOfDirectory(H)

    elif action == 'kragenre':
        kind = 'movie'
        d, _t = kra_list('genre', {'type': kind, 'value': q['g'],
                                   'sort': 'year', 'order': 'desc'}, page)
        kra_render(d, kind, 'genre', {'g': q['g']}, page)
        xbmcplugin.setContent(H, 'movies')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kralist':
        m = q.get('m') or 'popular'
        kind = q.get('kind') or 'movie'
        prm = {'type': kind, 'order': 'desc'}
        extra = {'kind': kind}
        if m == 'popular':
            prm['sort'] = 'popularity'
        elif m == 'news':
            prm['sort'] = 'year'
        elif m == 'trending':
            prm['sort'] = 'trending'
        elif m == 'genre':
            prm['sort'] = 'year'
            prm['value'] = q.get('g') or ''
            extra['g'] = q.get('g') or ''
        elif m == 'search':
            prm['sort'] = 'score'
            prm['value'] = q.get('v') or ''
            extra['v'] = q.get('v') or ''
        d, _t = kra_list(m, prm, page)
        kra_render(d, kind, m, extra, page)
        xbmcplugin.setContent(H, 'movies' if kind == 'movie' else 'tvshows')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krasearch':
        what = xbmcgui.Dialog().input('Hľadať na kra.sk')
        if what:
            d, _t = kra_list('search', {'type': 'movie', 'value': what,
                                        'sort': 'score', 'order': 'desc'})
            kra_render(d, 'movie', 'search', {'v': what})
        xbmcplugin.setContent(H, 'movies')
        xbmcplugin.endOfDirectory(H)

    elif action == 'kradetail':
        mid = q.get('id')
        if not mid:
            xbmcplugin.endOfDirectory(H, succeeded=False)
            sys.exit()
        d = kra_detail(mid)
        info = kra_info(d)
        title = kra_title(d)
        year = str(info.get('year') or '')
        ot = (d.get('info_labels') or {}).get('originaltitle') or ''
        base = {'t': title, 'y': year, 'ot': ot, 'kind': q.get('kind') or 'movie'}
        add('▶ Prehrať najlepší zdroj', 'krastreams', {'id': mid, 'auto': '1'},
            folder=False, play=True, art=kra_art(d), info=info)
        add('Zdroje', 'krastreams', {'id': mid}, folder=True,
            art=kra_art(d), info=info)
        add('Hľadať na Hellspy', 'hssources', base, folder=True, art={'icon': _icon},
            info=info)
        if (q.get('kind') or '') == 'tvshow' or info.get('mediatype') != 'movie':
            kids, _t = kra_list('parent', {'value': mid, 'sort': 'episode', 'size': 300})
            for e in kids:
                src = e.get('_source') or e
                src.setdefault('_id', e.get('_id'))
                inf = kra_info(src)
                lbl = 'S%02dE%02d · %s' % (inf.get('season') or 0,
                                          inf.get('episode') or 0,
                                          kra_title(src))
                add(lbl, 'krastreams', {'id': src['_id'], 'auto': '1'},
                    folder=False, play=True, art=kra_art(src), info=inf)
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krastreams':
        mid = q.get('id')
        if not mid:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        streams = kra_streams_list(mid)
        if not streams:
            raise KraError('žiadne zdroje — skús Hellspy')
        if q.get('auto') == '1':
            s = kra_best(streams)
            xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(
                path=kra_play({'ident': s.get('ident') or '',
                               'dl': s.get('download_url') or '',
                               'fs': '1' if kra_prov(s) == 'fastshare' else ''})))
            sys.exit()
        for s in streams:
            fs = '1' if kra_prov(s) == 'fastshare' else ''
            lbl = '%s · %s · %s · %s' % ('WS' if not fs else 'FS',
                                         kra_qname(kra_q(s.get('video'))),
                                         kra_langs(s) or '?', kra_size(s.get('size')))
            add(lbl, 'krastream', {'ident': s.get('ident') or '',
                                   'dl': s.get('download_url') or '', 'fs': fs},
                folder=False, play=True,
                info={'plot': (s.get('name') or '')[:300],
                      'size': int(s.get('size') or 0)})
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'krastream':
        xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(
            path=kra_play({'ident': q.get('ident') or '',
                           'dl': q.get('dl') or '', 'fs': q.get('fs') or ''})))

    elif action == 'kradiag':
        kra_probe()
        xbmcplugin.endOfDirectory(H)

    # ---- Hellspy ----

    elif action == 'hssearch':
        what = xbmcgui.Dialog().input('Hľadať na Hellspy', defaultt=q.get('q', ''))
        if what:
            hs_list(what, '', '')
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'hssources':
        title = q.get('t') or ''
        year = q.get('y') or ''
        ot = q.get('ot') or ''
        hs_list('%s %s' % (title, year), title, year, ot)
        xbmcplugin.setContent(H, 'videos')
        xbmcplugin.endOfDirectory(H)

    elif action == 'hsplay':
        vid = q.get('id') or ''
        hsh = q.get('h') or ''
        if not vid or not hsh:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        url, sub = hs_best(vid, hsh)
        li = xbmcgui.ListItem(path=url)
        if sub:
            li.setSubtitles([sub])
        xbmcplugin.setResolvedUrl(H, True, li)

    # ---- koniec Hellspy ----

    elif action == 'libtoggle':
        e = {'kind': q.get('kind', 'movie'), 't': q['t'], 'y': q.get('y', ''),
             'id': q.get('id', ''), 'poster': q.get('poster', '')}
        added = lib_toggle(e)
        xbmcgui.Dialog().notification('MojeKino',
                                      'Pridané do knižnice' if added else 'Odobrané')

    elif action == 'seen':
        lib = lib_all()
        k = lib_key(q['kind'], q['t'], q.get('y', ''))
        if k in lib:
            lib[k]['seen'] = 0 if lib[k].get('seen') else 1
            jsave(_lib_file, lib)
        xbmc.executebuiltin('Container.Refresh')

    elif action == 'library':
        lib = lib_all()
        if not lib:
            add('— knižnica je prázdna —', 'library')
        for k, e in sorted(lib.items(), key=lambda x: -x[1].get('added', 0)):
            prm = {'t': e['t'], 'y': e.get('y', ''), 'kind': e['kind'],
                   'id': e.get('id', '')}
            art = {'poster': e['poster']} if e.get('poster') else {'icon': _icon}
            l1 = 'Označiť ako nevidené' if e.get('seen') else 'Označiť ako videné'
            ctx = [(l1, 'RunPlugin(%s?action=seen&%s)' %
                    (_url, urllib.parse.urlencode(prm))),
                   ('Odobrať z knižnice', 'RunPlugin(%s?action=libtoggle&%s)' %
                    (_url, urllib.parse.urlencode(prm)))]
            add(e['t'], 'sources', prm, folder=True, art=art,
                info={'playcount': e.get('seen', 0),
                      'year': int(e['y']) if e.get('y', '').isdigit() else 0}, ctx=ctx)
        xbmcplugin.endOfDirectory(H)

    elif action == 'continue':
        p = jload(_prog_file)
        if not p:
            add('— zatiaľ nič —', 'continue')
        for sid, e in sorted(p.items(), key=lambda x: -x[1].get('ts', 0)):
            add('%s — S%02dE%02d' % (e['t'], e['s'], e['e']), 'episodes',
                {'id': sid, 't': e['t']})
        xbmcplugin.endOfDirectory(H)

    elif action == 'wssearch':
        what = xbmcgui.Dialog().input('Hľadať na Webshare', defaultt=q.get('q', ''))
        c = creds()
        if what and c:
            res = Ws(c['u'], c['p']).search(what)
            for f in sorted(res, key=lambda f: -QORDER.get(quality(f['name']), 0)):
                add(f['name'], 'play', {'ident': f['ident']}, folder=False, play=True,
                    info={'plot': fmt_size(f['size'])})
        xbmcplugin.endOfDirectory(H)

    elif action == 'sources':
        title, year = q['t'], q.get('y') or ''
        kind = q.get('kind', 'movie')
        if kind == 'tv' and q.get('id'):
            add('Epizódy', 'episodes', {'id': q['id'], 't': title}, folder=True)
        base = {'t': title, 'y': year, 'kind': kind, 'id': q.get('id', '')}
        c = creds()
        res = collect_sources(Ws(c['u'], c['p']), [title, q.get('ot', '')], year) if c else []
        if res:
            add('▶ Prehrať najlepší zdroj (Webshare)', 'play',
                dict(base, ident=res[0][1]['ident']), folder=False, play=True)
            for sc, f in res:
                add('WS · ' + f['name'], 'play', dict(base, ident=f['ident']),
                    folder=False, play=True, info={'plot': fmt_size(f['size'])})
        add('Hľadať na Hellspy', 'hssources',
            {'t': title, 'y': year, 'ot': q.get('ot', '')}, folder=True,
            art={'icon': _icon})
        if not res:
            add('Hľadať ručne na Webshare', 'wssearch', {'q': title})
        xbmcplugin.endOfDirectory(H)

    elif action == 'episodes':
        data = tmdb('/tv/' + q['id'])
        for s in data.get('seasons', []):
            if s.get('season_number', 0) == 0:
                continue
            add('Séria %d (%d ep.)' % (s['season_number'], s.get('episode_count', 0)),
                'season', {'id': q['id'], 't': q['t'], 's': s['season_number']})
        xbmcplugin.endOfDirectory(H)

    elif action == 'season':
        data = tmdb('/tv/%s/season/%s' % (q['id'], q['s']))
        for e in data.get('episodes', []):
            add('%02d. %s' % (e['episode_number'], e.get('name') or ''),
                'sources', {'t': '%s S%02dE%02d' % (q['t'], int(q['s']),
                                                    e['episode_number']),
                            'y': (e.get('air_date') or '')[:4],
                            'kind': 'tv', 'id': q['id']},
                folder=True, info={'plot': (e.get('overview') or '')[:300]})
        xbmcplugin.endOfDirectory(H)

    elif action == 'play':
        c = creds()
        if not c:
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())
            sys.exit()
        if q.get('kind') == 'tv' and q.get('id'):
            m = re.search(r's(\d{2})e(\d{2})', norm(q.get('t', '')))
            if m:
                prog_set(q['id'], re.sub(r'\s*S\d{2}E\d{2}', '', q['t']),
                         int(m.group(1)), int(m.group(2)))
        w = Ws(c['u'], c['p'])
        ident = q.get('ident')
        pw = None
        try:
            w.play_url(ident)
        except WsError as e:
            if e.code == 'protected':
                pw = xbmcgui.Dialog().input('Heslo k súboru',
                                            option=xbmcgui.ALPHANUM_HIDE_INPUT)
        try:
            xbmcplugin.setResolvedUrl(H, True,
                                      xbmcgui.ListItem(path=w.play_url(ident, pw)))
        except WsError as e:
            err(e)
            xbmcplugin.setResolvedUrl(H, False, xbmcgui.ListItem())

    elif action == 'settings':
        c = conf()
        d = xbmcgui.Dialog()
        srv = d.input('Server: test / sc', defaultt=c['srv'])
        if srv in ('test', 'sc'):
            c['srv'] = srv
        pref = d.input('Dabing: any / cz / sk', defaultt=c['pref'])
        if pref in ('any', 'cz', 'sk'):
            c['pref'] = pref
        mq = d.input('Kvalita: 2160 / 1080 / 720 / 480', defaultt=c['minq'])
        if mq in ('2160', '1080', '720', '480'):
            c['minq'] = mq
        hs = d.input('Hellspy zapnuté: 1 / 0', defaultt=c['hs_on'])
        if hs in ('0', '1'):
            c['hs_on'] = hs
        jsave(_conf_file, c)
        d.ok('Nastavenia', 'Uložené: %s / %s / %s / HS %s' %
             (c['srv'], c['pref'], c['minq'], c['hs_on']))

    else:
        add('Filmy', 'movies')
        add('Seriály', 'tv')
        add('kra.sk', 'kra', art={'icon': _icon})
        add('Hellspy', 'hssearch', art={'icon': _icon})
        add('Knižnica', 'library')
        add('Pokračovať v sledovaní', 'continue')
        add('Hľadať na Webshare', 'wssearch')
        add('Nastavenia', 'settings')
        xbmcplugin.endOfDirectory(H)

except (WsError, KraError, HsError) as e:
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)
except Exception as e:
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)
except (WsError, KraError, HsError) as e:
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)
except Exception as e:
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)
