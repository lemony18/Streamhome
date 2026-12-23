# -*- coding: utf-8 -*-
import sys, os, re, json, time, socket, uuid, hashlib
import urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET
import xbmc, xbmcaddon, xbmcgui, xbmcplugin, xbmcvfs
import base64

_addon = xbmcaddon.Addon()
_data_dir = xbmcvfs.translatePath('special://profile/addon_data/' + _addon.getAddonInfo('id'))
_creds_file = os.path.join(_data_dir, 'creds.json')
_conf_file = os.path.join(_data_dir, 'conf.json')
_hist_file = os.path.join(_data_dir, 'hist.json')
_static_file = os.path.join(_data_dir, 'menu.json')
_TOK_PATHS = [
    '/storage/emulated/0/Download/sc.json',
    '/sdcard/Download/sc.json',
    os.path.join(_data_dir, 'sc.json'),
    '/storage/emulated/0/Download/token.txt',
    '/sdcard/Download/token.txt',
    os.path.join(_data_dir, 'token.txt'),
]


def _pick_file(names, fallback):
    base = _addon.getAddonInfo('path')
    for n in names:
        p = os.path.join(base, n)
        if os.path.exists(p):
            return p
    return os.path.join(base, fallback)


_icon = _pick_file(('icon6.png', 'icon5.png', 'icon4.png'), 'icon4.png')
_fan = _pick_file(('fanart13.jpg', 'fanart4.png', 'fanart4.jpg', 'fanart.jpg'),
                  'fanart13.jpg')

SC_API = 'https://stream-cinema.online/kodi'
KRA_API = 'https://api.kra.sk'
SC_VER = '2.0'
_VER = ''
_VER_ALT = ['1.3.28', '2.5.10.7']
WS_BASE = 'https://webshare.cz'
WS_API = WS_BASE + '/api/'
REALM = ':Webshare:'
FS_FREE = 'https://fastshare.cz/free/?lang=cs&u='
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 (sk; ver1.3.28)')
WS_HEADERS = {'User-Agent': UA, 'Referer': WS_BASE + '/',
              'Content-Type': 'application/x-www-form-urlencoded',
              'Accept-Encoding': 'identity'}
ITOA64 = './0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
MIN_INTERVAL = 1.2
QORDER = {'2160': 3, '1080': 2, '720': 1, '480': 0}
MENU_URL = 'https://stream-cinema.online/menu.0.json'

_MENU = None
_CS_ONLY = False
_PATH_Q = re.compile(r'[?#].*$')


def jload(p):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def jsave(p, d):
    xbmcvfs.mkdirs(_data_dir)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f)


def _clean(s):
    return (s or '').replace('\x00', '').strip() if isinstance(s, str) else ''


def conf():
    c = jload(_conf_file)
    c.setdefault('kru', '')
    c.setdefault('krp', '')
    c.setdefault('krt', '')
    c.setdefault('wst', '')
    c.setdefault('sctok', '')
    c.setdefault('lang', 'sk')
    c.setdefault('download_path', '')
    c.setdefault('skin', 'skin.estuary.stream-cinema.matrix')
    if c.get('skin') in ('', 'skin.estuary'):
        c['skin'] = 'skin.estuary.stream-cinema.matrix'
    for _k in ('kru', 'krp', 'krt', 'wst', 'sctok', 'lang', 'skin',
               'download_path'):
        c[_k] = _clean(c.get(_k))
    return c


def _read_tok(p):
    try:
        with open(p, encoding='utf-8') as f:
            raw = f.read().strip()
    except Exception:
        return ''
    if not raw:
        return ''
    try:
        d = json.loads(raw)
    except Exception:
        return _clean(raw)
    if isinstance(d, str):
        return _clean(d)
    if isinstance(d, dict):
        for k in ('token', 'auth_token', 'auth', 'wst', 'access_token'):
            v = d.get(k)
            if isinstance(v, str) and _clean(v):
                return _clean(v)
    return ''


def wst():
    t = _clean(conf().get('wst'))
    if t:
        return t
    for p in _TOK_PATHS:
        t = _read_tok(p)
        if t:
            return t
    return ''


def wst_src():
    if _clean(conf().get('wst')):
        return 'nastavenia'
    for p in _TOK_PATHS:
        if os.path.exists(p):
            return p
    return 'ziadny'


def creds():
    c = jload(_creds_file)
    u = _clean(c.get('u'))
    p = _clean(c.get('p'))
    if u and p:
        return {'u': u, 'p': p}
    return {}


def dev_uuid():
    c = conf()
    u = _clean(c.get('duuid'))
    if not u or '-' not in u:
        u = str(uuid.uuid4())
        c['duuid'] = u
        c['sctok'] = ''
        jsave(_conf_file, c)
    return u


class ScError(Exception):
    pass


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
    ctx = pw + b'$1$' + salt
    final = hashlib.md5(pw + salt + pw).digest()
    for pl in range(len(pw), 0, -16):
        ctx += final[:min(16, pl)]
    i = len(pw)
    while i:
        ctx += b'\x00' if i & 1 else pw[:1]
        i >>= 1
    final = hashlib.md5(ctx).digest()
    for i in range(1000):
        c = b'' if i & 1 else pw
        c += salt if i % 3 else b''
        c += pw if i % 7 else b''
        c += pw if i & 1 else b''
        final = hashlib.md5(c + final).digest()
    out = ''
    for a, b, c2 in ((0, 6, 12), (1, 7, 13), (2, 8, 14), (3, 9, 15), (4, 10, 5)):
        out += _to64(final[a] << 16 | final[b] << 8 | final[c2], 4)
    return out + _to64(final[11], 2)


class Ws:
    def __init__(self, user='', pw=''):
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
                req = urllib.request.Request(WS_API + fnct + '/', data=body,
                                             headers=WS_HEADERS, method='POST')
                with urllib.request.urlopen(req, timeout=20) as r:
                    root = ET.fromstring(r.read().decode('utf-8', 'replace'))
            except (urllib.error.URLError, socket.timeout, ET.ParseError) as e:
                if a == retries - 1:
                    raise ScError('ws siet: %s' % str(e)[:60])
                time.sleep(2 * (a + 1))
                continue
            if root.findtext('status') == 'OK':
                return root
            err = root.findtext('error') or 'unknown'
            if err == 'Too many requests' and a < retries - 1:
                time.sleep(2 * (a + 1))
                continue
            raise ScError('ws %s' % err)
        raise ScError('ws siet')

    def login(self):
        if self.tok:
            return self.tok
        c = creds()
        u, p = self.user or c.get('u'), c.get('p')
        if u and p:
            try:
                sr = self._call('salt', {'username_or_email': u})
                salt = sr.findtext('salt') or ''
                appv = sr.findtext('app_version') or '30'
                enc = hashlib.sha1(md5crypt(p, salt).encode()).hexdigest()
                digest = hashlib.md5((u + REALM + enc).encode()).hexdigest()
                tok = self._call('login', {'username_or_email': u, 'password': enc,
                                           'digest': digest, 'keep_logged_in': 1,
                                           'app_version': appv}).findtext('token')
                if tok:
                    self.tok = tok
                    return tok
            except Exception:
                pass
        t = wst()
        if t:
            self.tok = t
            return t
        raise ScError('chyba Webshare ucet')

    def file_link(self, ident, password=None):
        self.login()
        data = {'ident': ident, 'wst': self.tok, 'device_uuid': dev_uuid(),
                'download_type': 'video_stream', 'iframe': 0,
                'app_version': '30'}
        if password:
            salt = self._call('file_password_salt',
                              {'ident': ident, 'wst': self.tok}).findtext('salt')
            data['password'] = (hashlib.sha1(md5crypt(password, salt).encode()).hexdigest()
                                if salt else password)
        link = self._call('file_link', data).findtext('link')
        if not link:
            raise ScError('ws prazdny odkaz')
        return link

    def play_url(self, ident, password=None):
        link = self.file_link(ident, password)
        return link + '|' + urllib.parse.urlencode({'Cookie': 'wst=' + self.tok,
                                                    'User-Agent': UA})


def kra_post(url, data):
    body = json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, method='POST',
                                 headers={'User-Agent': UA,
                                          'Content-Type': 'application/json',
                                          'X-UUID': dev_uuid()})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        raise ScError('kra HTTP %d' % e.code)
    except (urllib.error.URLError, socket.timeout) as e:
        raise ScError('kra siet: %s' % str(e)[:60])
    except ValueError:
        raise ScError('kra: odpoved nie je JSON')


def kra_login():
    c = conf()
    u = _clean(c.get('kru'))
    p = _clean(c.get('krp'))
    if not (u and p):
        raise ScError('chyba kra.sk ucet v nastaveniach')
    last = ''
    for keys in (('username', 'password'), ('email', 'password'), ('login', 'password')):
        try:
            d = kra_post(KRA_API + '/api/user/login', {'data': {keys[0]: u, keys[1]: p}})
        except Exception as e:
            last = str(e)[:60]
            continue
        sid = _clean(d.get('session_id'))
        if sid:
            c = conf()
            c['krt'] = sid
            jsave(_conf_file, c)
            return sid
        last = ('%s %s' % (d.get('error') or '', (d.get('msg') or '')[:50])).strip()
    raise ScError('kra login: %s' % (last or 'zlyhalo'))


def sc_token(force=False):
    c = conf()
    w = wst()
    if w and not force:
        return w
    t = '' if force else _clean(c.get('sctok'))
    if t:
        return t
    krt = _clean(c.get('krt')) or kra_login()
    body = urllib.parse.urlencode({'krt': krt, 'ver': SC_VER, 'uid': dev_uuid(),
                                   'lang': _clean(c.get('lang')) or 'sk',
                                   'pro': 'kraska'}).encode()
    req = urllib.request.Request(SC_API + '/auth/token', data=body, method='POST',
                                 headers={'User-Agent': UA,
                                          'X-UUID': dev_uuid(),
                                          'Content-Type':
                                              'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            d = json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        raise ScError('token HTTP %d' % e.code)
    except Exception as e:
        raise ScError('token: %s' % str(e)[:80])
    t = _clean(d.get('token'))
    if not t:
        raise ScError('token: %s' % str(d)[:120])
    c = conf()
    c['sctok'] = t
    jsave(_conf_file, c)
    return t


def _sc_get(url, tok):
    req = urllib.request.Request(url, headers={'User-Agent': UA,
                                               'X-UUID': dev_uuid(),
                                               'X-AUTH-TOKEN': tok})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode('utf-8', 'replace')


def sc_ver():
    global _VER
    return _VER or SC_VER


def sc_qs():
    return 'ver=%s&uid=%s&skin=%s&lang=%s&pro=kraska' % (
        sc_ver(), dev_uuid(), _clean(conf().get('skin')) or 'skin.estuary',
        _clean(conf().get('lang')) or 'sk')


def sc_url(path):
    return path if path.startswith('http') else SC_API + path


def sc_http(path, retry=True):
    global _VER
    tok = sc_token()
    first = sc_ver()
    vers = [first] + [v for v in _VER_ALT if v != first]
    last = 0
    for ver in vers:
        for attempt in range(2):
            p = {'ver': ver, 'uid': dev_uuid(),
                 'lang': _clean(conf().get('lang')) or 'sk',
                 'skin': _clean(conf().get('skin')) or 'skin.estuary',
                 'pro': 'kraska'}
            url = SC_API + path + ('&' if '?' in path else '?') + urllib.parse.urlencode(p)
            try:
                raw = _sc_get(url, tok)
            except urllib.error.HTTPError as e:
                last = e.code
                xbmc.log('SC http %d %s' % (e.code, url), xbmc.LOGWARNING)
                if e.code in (401, 403) and attempt == 0:
                    tok = sc_token(True)
                    continue
                break
            except (urllib.error.URLError, socket.timeout) as e:
                raise ScError('siet: %s' % str(e)[:70])
            _VER = ver
            try:
                return json.loads(raw)
            except ValueError:
                raise ScError('odpoved nie je JSON')
    raise ScError('HTTP %d @ %s' % (last or 404, path))


def sc_post(path, data):
    tok = sc_token()
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(SC_API + path + '?' + sc_qs(), data=body,
                                 method='POST',
                                 headers={'User-Agent': UA,
                                          'X-UUID': dev_uuid(),
                                          'X-AUTH-TOKEN': tok,
                                          'Content-Type':
                                              'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _pick(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v:
            return v
    return ''


def _cands(u):
    out = []
    if '/ws' not in u:
        return out
    p = [x for x in u.split('/') if x]
    if len(p) >= 2 and p[0].startswith('ws'):
        a = p[1]
        out.append(a)
        if len(p) >= 3:
            out.append(a + '/' + p[2])
            out.append(a + p[2])
    return out


def _fetch_one(u, tok):
    url = sc_url(u) + ('&' if '?' in u else '?') + sc_qs()
    req = urllib.request.Request(url, headers={'User-Agent': UA,
                                               'X-UUID': dev_uuid(),
                                               'X-AUTH-TOKEN': tok})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read(8000).decode('utf-8', 'replace')
            fin = r.geturl()
    except urllib.error.HTTPError as e:
        return '', '', 'HTTP %d' % e.code
    except Exception as e:
        return '', '', str(e)[:50]
    if fin and fin != url and 'stream-cinema.online' not in fin:
        return '', fin, 'redirect'
    raw = body.strip()
    try:
        d = json.loads(raw)
    except Exception:
        if 20 <= len(raw) <= 64 and ' ' not in raw and '<' not in raw:
            return raw, '', 'plain'
        return '', '', raw[:60].replace('\n', ' ')
    if isinstance(d, dict):
        for src in (d.get('data'), d):
            if isinstance(src, dict):
                i = _pick(src, ('ident', 'v1', 'v2', 'hash', 'code', 'id'))
                if i:
                    return i, '', 'ident'
                lk = _pick(src, ('link', 'url', 'stream', 'src'))
                if lk.startswith('http'):
                    return '', lk, 'link'
        if isinstance(d.get('strms'), list) and d['strms']:
            return _fetch_one(d['strms'][0].get('url') or '', tok)
    return '', '', raw[:60].replace('\n', ' ')


def _fetch_ident(u, tok):
    cands = []
    if '/ws2/' in u:
        cands.append(u.replace('/ws2/', '/ws/', 1))
    cands.append(u)
    last = ''
    for cu in cands:
        ident, link, note = _fetch_one(cu, tok)
        if ident or link:
            return ident, link, note
        last = note
    return '', '', last


def _strm_ident(s, tok):
    u = s.get('url') or ''
    if u:
        ident, link, note = _fetch_ident(u, tok)
        if ident or link:
            return ident, link, note
        i = _pick(s, ('ident', 'hash', 'code'))
        if i:
            return i, '', 'item'
        return '', '', note
    i = _pick(s, ('ident', 'hash', 'code'))
    if i:
        return i, '', 'item'
    return '', '', 'bez url'


def kra_resolve(ident):
    sid = _clean(conf().get('krt')) or kra_login()
    last = ''
    for fnct in ('download', 'video_stream'):
        try:
            d = kra_post(KRA_API + '/api/file/' + fnct,
                         {'data': {'ident': ident}, 'session_id': sid})
        except Exception as e:
            last = '%s: %s' % (fnct, str(e)[:60])
            continue
        dat = d.get('data') or {}
        link = dat.get('link') or dat.get('url') or ''
        if link:
            return link
        last = '%s: %s' % (fnct, d.get('error') or d.get('status') or 'bez odkazu')
    raise ScError('kra: %s' % (last or 'zdroj nedostupny'))


def ws_play(ident):
    return Ws().play_url(ident)


def resolve(s):
    prov = (s.get('provider') or '').lower()
    u0 = s.get('url') or ''
    ident = ''
    link = ''
    try:
        ident, link, _n = _strm_ident(s, sc_token())
    except Exception:
        pass
    if ident:
        if 'webshare' in prov or 'online-files' in prov:
            return ws_play(ident)
        if 'fastshare' in prov:
            return FS_FREE + ident + '|' + urllib.parse.urlencode(
                {'User-Agent': UA, 'Referer': 'https://fastshare.cz/'})
        return kra_resolve(ident)
    if link:
        return link
    if u0:
        base = sc_url(u0) + ('&' if '?' in u0 else '?') + sc_qs()
        return base + '|' + urllib.parse.urlencode(
            {'User-Agent': UA, 'X-AUTH-TOKEN': sc_token()})
    raise ScError('zdroj bez identu')


def fmt(b):
    try:
        b = int(b)
    except Exception:
        return str(b or '')
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if b < 1024:
            return '%d %s' % (b, u)
        b //= 1024
    return '%d PB' % b


def _ws_raw(fnct, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(WS_API + fnct + '/', data=body,
                                 headers=WS_HEADERS, method='POST')
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(600).decode('utf-8', 'replace')


def _diag_body(out):
    c = conf()
    out.append('ver: %s' % SC_VER)
    out.append('skin: %s' % (c.get('skin') or ''))
    out.append('fanart: %s, %d B' % ('áno' if os.path.exists(_fan) else 'chýba',
                                     os.path.getsize(_fan) if os.path.exists(_fan) else 0))
    out.append('icon: %s' % os.path.basename(_icon))
    for _n, _v in (('token', wst()), ('kra user', c.get('kru') or ''),
                   ('ws user', (creds() or {}).get('u') or ''),
                   ('skin', c.get('skin') or '')):
        if '\x00' in (_v or ''):
            out.append('NUL v %s (%d)' % (_n, len(_v)))
    out.append('ucet kra: %s' % ('ano' if (c.get('kru') and c.get('krp')) else 'nie'))
    out.append('ucet ws: %s' % ('ano' if creds() else 'nie'))
    out.append('wst token: %s (%d znakov)'
               % ('ano' if wst() else 'nie', len(wst())))
    try:
        out.append('login: OK %s' % (kra_login() or '')[:12])
    except Exception as e:
        out.append('login FAIL: %s' % str(e)[:120])
    try:
        req = urllib.request.Request(MENU_URL, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            m = json.loads(r.read().decode('utf-8', 'replace'))
        out.append('menu.0.json: OK, kľúčov %d' % len(m))
    except Exception as e:
        out.append('menu.0.json FAIL: %s' % str(e)[:120])
    for _u in ('/FMovies/latest', '/FSeries/latest'):
        try:
            _m = (sc_http(_u).get('menu') or [])
            out.append('%s: %d | %s'
                       % (_u, len(_m), (_i18n(_m[0], 'title') if _m else '-')))
        except Exception as e:
            out.append('%s FAIL: %s' % (_u, str(e)[:50]))
    for _u in ('/Search/search-movie?search=prison+break&id=search-movie',
               '/Search/search-series?search=prison+break&id=search-series'):
        try:
            _m = (sc_http(_u).get('menu') or [])
            out.append('%s: %d | %s'
                       % (_u, len(_m), (_i18n(_m[0], 'title') if _m else '-')))
        except Exception as e:
            out.append('%s FAIL: %s' % (_u, str(e)[:50]))
    try:
        it = (sc_http('/FMovies/latest').get('menu') or [{}])[0]
        out.append('art: %s' % str(_art(it))[:160])
        u = it.get('url') or ''
        out.append('item: %s' % (u or '-'))
        if u:
            st = sc_http(u).get('strms') or []
            if isinstance(st, dict):
                st = list(st.values())
            st = [s for s in st if isinstance(s, dict)]
            out.append('strms: %d' % len(st))
            idn = ''
            for s in st:
                if s.get('ident'):
                    idn = s['ident']
                    break
            out.append('ident: %s (%d)' % (idn or '-', len(idn)))
            for fnct in ('download', 'video_stream'):
                if not idn:
                    break
                try:
                    r = kra_post(KRA_API + '/api/file/' + fnct,
                                 {'data': {'ident': idn},
                                  'session_id': c.get('krt') or ''})
                    out.append('kra %s: %s' % (fnct, str(r.get('msg') or r)[:60]))
                except Exception as e:
                    out.append('kra %s FAIL: %s' % (fnct, str(e)[:50]))
    except Exception as e:
        out.append('strms FAIL: %s' % str(e)[:80])


def diag():
    out = []
    try:
        _diag_body(out)
    except Exception as e:
        out.append('DIAG ERR: %s' % str(e)[:200])
    txt = '\n'.join(out).replace('\x00', '')
    xbmc.log('=== SCPRO DIAG ===\n' + txt, xbmc.LOGWARNING)
    xbmcgui.Dialog().textviewer('Diagnostika SC Kino', txt)


_ART_KEYS = ('poster', 'postersmall', 'posterbig', 'thumb', 'cover', 'image',
             'img', 'fanart', 'icon')


def _img(v):
    if not isinstance(v, str) or not v:
        return ''
    if v.startswith('//'):
        return 'https:' + v
    if v.startswith('http'):
        return v
    if v.startswith('/'):
        return 'https://stream-cinema.online' + v
    return 'https://stream-cinema.online/' + v


def _take(out, d):
    if not isinstance(d, dict):
        return
    for k in _ART_KEYS:
        u = _img(d.get(k))
        if not u:
            continue
        if 'poster' not in out:
            out['poster'] = u
        else:
            out.setdefault(k, u)


def _art(i):
    out = {}
    if not isinstance(i, dict):
        return {'icon': _icon}
    ia = i.get('i18n_art')
    if isinstance(ia, dict):
        for lg in (_clean(conf().get('lang')) or 'sk', 'cs', 'en'):
            if isinstance(ia.get(lg), dict):
                _take(out, ia[lg])
                break
        if 'poster' not in out:
            for v in ia.values():
                if isinstance(v, dict):
                    _take(out, v)
    _take(out, i.get('info'))
    _take(out, i)
    if not out:
        out = {'icon': _icon}
    return out


def add(label, act, params=None, folder=True, art=None, info=None, play=False,
        sorttitle=None):
    qs = '?action=' + act
    if params:
        qs += '&' + urllib.parse.urlencode(params)
    li = xbmcgui.ListItem(label=label, offscreen=True)
    a = dict(art or {})
    if a.get('poster') and not a.get('thumb'):
        a['thumb'] = a['poster']
    if not a.get('icon') and not a.get('poster') and not a.get('thumb'):
        a['icon'] = _icon
    if not a.get('fanart'):
        a['fanart'] = _fan
    li.setArt(a)
    if info:
        li.setInfo('video', info)
    if play:
        li.setProperty('IsPlayable', 'true')
    if sorttitle:
        try:
            li.setSortLabel(str(sorttitle))
        except Exception:
            pass
    xbmcplugin.addDirectoryItem(H, _url + qs, li, folder)


def err(e):
    xbmcgui.Dialog().ok('Chyba', str(e)[:400])


def hist_all():
    h = jload(_hist_file)
    return h if isinstance(h, list) else []


def hist_push(cur, title, url):
    if not url:
        return
    k = '/' + ((cur or '/').strip('/').split('/') or [''])[0]
    h = [e for e in hist_all() if e.get('u') != url]
    h.insert(0, {'t': title, 'u': url, 'k': k})
    jsave(_hist_file, h[:80])


def _i18n(it, key):
    i = it.get('i18n_info') or {}
    for lg in (_clean(conf().get('lang')) or 'sk', 'cs', 'en'):
        v = (i.get(lg) or {}).get(key)
        if v:
            return str(v)
    inf = it.get('info')
    if isinstance(inf, dict):
        v = inf.get(key)
        if v:
            return str(v)
    return str(it.get(key) or '')


def _vis(v):
    if not v:
        return True
    if v.startswith('sc://history('):
        return bool(hist_all())
    if v.startswith('sc://storagelen('):
        return False
    if v.startswith('sc://config('):
        parts = v[12:].rstrip(')').split(',')
        key = parts[0]
        val = conf().get(key) or conf().get(key.replace('.', '_')) or ''
        if len(parts) == 1 or parts[1] == 'notempty':
            return bool(val)
        return str(val).lower() == parts[1].lower()
    return True


def norm_path(p):
    p = (p or '/').strip()
    p = _PATH_Q.sub('', p)
    if not p.startswith('/'):
        p = '/' + p
    if len(p) > 1:
        p = p.rstrip('/')
    return p or '/'


def static_menu(force=False):
    global _MENU
    if _MENU is not None and not force:
        return _MENU
    d = {}
    if not force:
        d = jload(_static_file)
        if not isinstance(d, dict):
            d = {}
    if not d:
        try:
            req = urllib.request.Request(MENU_URL, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                d = json.loads(r.read().decode('utf-8', 'replace'))
            if not isinstance(d, dict):
                raise ScError('zly format menu')
            jsave(_static_file, d)
        except ScError:
            raise
        except Exception as e:
            raise ScError('menu.0.json: %s' % str(e)[:80])
    _MENU = {norm_path(k): v for k, v in d.items()}
    return _MENU


def static_dir(path):
    try:
        return static_menu().get(norm_path(path))
    except ScError:
        return None


def route(path):
    p = norm_path(path)
    d = static_dir(p)
    if isinstance(d, dict):
        render(d, p)
        return
    render(sc_http(p), p)


def _render_cs(u):
    global _CS_ONLY
    out = []
    seen = set()
    base = norm_path(u)
    cur = u
    for _page in range(10):
        try:
            d = sc_http(cur)
        except Exception:
            break
        nxt = ''
        for i in d.get('menu') or []:
            if not isinstance(i, dict):
                continue
            if i.get('type') == 'next':
                nxt = i.get('url') or ''
                continue
            langs = ((i.get('stream_info') or {}).get('langs') or {})
            if any(str(k).upper() in ('CZ', 'SK') for k in langs):
                key = i.get('url') or _i18n(i, 'title')
                if key not in seen:
                    seen.add(key)
                    out.append(i)
        if nxt:
            cur = nxt if nxt.startswith('/') else base + nxt
        else:
            cur = base + '?p=%d' % (_page + 2)
    if not out:
        add('- ziadne CS tituly -', 'go', {'u': u})
        return
    _CS_ONLY = True
    try:
        render({'menu': out}, base)
    finally:
        _CS_ONLY = False


def render(d, cur):
    if cur == '/FMovies':
        add('Novinky CZ dab', 'csdab', {'u': '/FMovies/latest'})
    if cur == '/FMovies/latest' and not _CS_ONLY:
        d = dict(d)
        d['menu'] = [i for i in (d.get('menu') or [])
                     if not any(str(k).upper() in ('CZ', 'SK')
                                for k in ((i.get('stream_info') or {}).get('langs') or {}))]

    try:
        xbmcplugin.setPluginFanart(H, _fan)
    except Exception:
        pass
    sysd = d.get('system') or {}
    nset = 0

    m = sysd.get('msgERROR')
    if m:
        if isinstance(m, dict):
            m = _i18n(m, 'text') or _i18n(m, 'title') or 'chyba'
        xbmcgui.Dialog().ok('SC Kino', str(m)[:400])

    if sysd.get('setContent'):
        xbmcplugin.setContent(H, sysd['setContent'])
    if sysd.get('setPluginCategory'):
        xbmcplugin.setPluginCategory(H, str(sysd['setPluginCategory']))
    fan = sysd.get('setPluginFanart')
    if isinstance(fan, dict) and fan.get('image'):
        try:
            xbmcplugin.setPluginFanart(H, fan['image'], fan.get('color1') or '0xFF000000')
        except Exception:
            pass
    for sm in sysd.get('addSortMethods') or []:
        try:
            xbmcplugin.addSortMethod(H, int(sm))
        except Exception:
            pass

    if 'strms' in d or 'streams' in d:
        inf = d.get('info')
        if not isinstance(inf, dict):
            inf = {}
        plot = _i18n(inf, 'plot') or _i18n(d, 'plot')
        st = d.get('strms') or d.get('streams') or []
        if isinstance(st, dict):
            st = list(st.values())
        st = [s for s in st if isinstance(s, dict)]
        st.sort(key=lambda s: -QORDER.get(str(s.get('quality') or ''), 0))
        sart = _art(d)
        if q.get('p') and not sart.get('poster'):
            sart['poster'] = q.get('p')
            sart['thumb'] = q.get('p')
        if not st:
            add('- ziadne zdroje -', 'go', {'u': cur})
            return 0
        for s in st:
            qq = str(s.get('quality') or s.get('q') or '')
            sz = s.get('size') or 0
            prov = (s.get('provider') or '').upper()[:2]
            lng = str(s.get('lang') or '')
            vin = str(s.get('vinfo') or '')
            lab = '%s | %s | %s' % (prov or 'KR', qq, fmt(sz))
            if lng:
                lab += ' | ' + lng
            if vin:
                lab += ' | ' + vin
            add(lab, 'play',
                {'ident': s.get('ident') or '',
                 'provider': s.get('provider') or '',
                 'url': s.get('url') or ''},
                folder=False, play=True, art=sart,
                info={'plot': plot[:800],
                      'title': str(s.get('title') or s.get('fname') or '')[:200]})
        return 0

    for i in d.get('menu') or []:
        if not isinstance(i, dict):
            continue
        if not _vis(i.get('visible')):
            continue
        t = i.get('type') or 'dir'
        u = i.get('url') or ''
        title = _i18n(i, 'title')
        if t == 'next' and not title:
            title = 'Dalsia strana'
        if not title:
            continue
        art = _art(i)
        plot = _i18n(i, 'plot')
        info = {'plot': plot[:400]} if plot else None
        stl = i.get('sorttitle')

        if t == 'cmd':
            c = u[6:] if u.startswith('cmd://') else u
            c = c.replace('__self__', _addon.getAddonInfo('id'))
            if 'OpenSettings' in c:
                add(title, 'settings', art=art, sorttitle=stl)
                nset += 1
            else:
                add(title, 'cmd', {'c': c}, folder=False, art=art, sorttitle=stl)
        elif t == 'action':
            a = i.get('action') or ''
            if a == 'csearch':
                add(title, 'csearch', {'p': cur, 'id': i.get('id') or ''},
                    art=art, sorttitle=stl)
            elif a == 'last':
                add(title, 'last', {'p': cur}, art=art, sorttitle=stl)
            else:
                add(title, 'soon', {'t': title}, art=art, sorttitle=stl)
        elif u.startswith('sc://'):
            if 'download' in u:
                add(title, 'dl', art=art, sorttitle=stl)
        elif not u:
            continue
        elif t == 'video':
            add(title, 'vod', {'u': u, 't': title,
                               'p': art.get('poster') or ''},
                folder=True, art=art, info=info, sorttitle=stl)
        else:
            add(title, 'go', {'u': u}, art=art, info=info, sorttitle=stl)

    return nset


H = int(sys.argv[1])
_url = sys.argv[0]
q = dict(urllib.parse.parse_qsl(sys.argv[2][1:]))
action = q.get('action')

try:
    if action == 'go':
        u = q.get('u') or '/'
        if norm_path(u) == '/Search/menu':
            add('Filmy', 'csearch', {'id': 'search-movie'}, art={'icon': _icon})
            add('Seriály', 'csearch', {'id': 'search-series'}, art={'icon': _icon})
        else:
            route(u)
        xbmcplugin.endOfDirectory(H)

    elif action == 'vod':
        u = q.get('u') or ''
        hist_push(q.get('p') or u, q.get('t') or '', u)
        route(u)
        xbmcplugin.endOfDirectory(H)

    elif action == 'csdab':
        _render_cs(q.get('u') or '/FMovies/latest')
        xbmcplugin.endOfDirectory(H)

    elif action == 'csearch':
        sid = q.get('id') or 'search-movie'
        what = xbmcgui.Dialog().input('Hladat')
        if what:
            u = '/Search/' + sid + '?search=' + urllib.parse.quote_plus(what) + '&id=' + sid
            if 'people' in sid:
                u += '&ms=1'
            try:
                d = sc_http(u)
                _q = what.strip().lower()
                _m = d.get('menu') or []
                _m.sort(key=lambda i: 0 if _q in (_i18n(i, 'title') or '').lower() else 1)
                d['menu'] = _m
                render(d, u)
            except Exception as e:
                xbmcgui.Dialog().ok('SC Kino', str(e)[:300])
        xbmcplugin.endOfDirectory(H)

    elif action == 'last':
        p = q.get('p') or '/'
        k = '/' + (p.strip('/').split('/') or [''])[0]
        h = [e for e in hist_all() if e.get('k') == k]
        if not h:
            xbmcgui.Dialog().notification('SC Kino', 'Zatial nic prehrane')
        for e in h[:60]:
            add(e.get('t') or '?', 'vod',
                {'u': e.get('u') or '', 't': e.get('t') or ''},
                folder=False, art={'icon': _icon})
        xbmcplugin.endOfDirectory(H)

    elif action == 'dl':
        p = q.get('p') or conf().get('download_path') or xbmcvfs.translatePath(
            'special://profile/addon_data/' + _addon.getAddonInfo('id') + '/downloads')
        xbmcvfs.mkdirs(p)
        dirs, files = xbmcvfs.listdir(p)
        for x in files:
            add(x, 'playfile', {'p': os.path.join(p, x)}, folder=False, play=True)
        for x in dirs:
            add(x + '/', 'dl', {'p': os.path.join(p, x)})
        xbmcplugin.endOfDirectory(H)

    elif action == 'playfile':
        xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(path=q.get('p') or ''))

    elif action == 'soon':
        xbmcgui.Dialog().ok('SC Kino',
                            'Polozka "%s" zatial nie je podporovana.' % (q.get('t') or ''))
        xbmcplugin.endOfDirectory(H)

    elif action == 'play':
        s = {'ident': q.get('ident') or '', 'provider': q.get('provider') or '',
             'url': q.get('url') or ''}
        xbmcplugin.setResolvedUrl(H, True, xbmcgui.ListItem(path=resolve(s)))

    elif action == 'cmd':
        xbmc.executebuiltin(q.get('c') or '')
        xbmcplugin.endOfDirectory(H)

    elif action == 'diag':
        diag()
        xbmcplugin.endOfDirectory(H)

    elif action == 'settings':
        c = conf()
        d = xbmcgui.Dialog()
        i = d.select('Jazyk', ['sk', 'cs', 'en'], {'sk': 0, 'cs': 1, 'en': 2}.get(c['lang'], 0))
        if i >= 0:
            c['lang'] = ['sk', 'cs', 'en'][i]
        u = d.input('kra.sk e-mail (prazdne = nezmenit)', defaultt=c['kru'])
        if _clean(u) != c['kru']:
            c['kru'] = _clean(u)
            c['krt'] = ''
            c['sctok'] = ''
        p = d.input('kra.sk heslo (prazdne = nezmenit)',
                    option=xbmcgui.ALPHANUM_HIDE_INPUT)
        if p:
            c['krp'] = _clean(p)
            c['krt'] = ''
            c['sctok'] = ''
        w0 = d.input('kra.sk token zo stranky (nepovinne, prazdne = nezmenit)',
                     defaultt=c.get('wst') or '')
        if _clean(w0) != c.get('wst'):
            c['wst'] = _clean(w0)
            c['sctok'] = ''
        jsave(_conf_file, c)

        w = jload(_creds_file)
        wu = d.input('Webshare e-mail (prazdne = nezmenit)', defaultt=w.get('u', ''))
        if _clean(wu) != w.get('u', ''):
            w['u'] = _clean(wu)
        wp = d.input('Webshare heslo (prazdne = nezmenit)',
                     option=xbmcgui.ALPHANUM_HIDE_INPUT)
        if wp:
            w['p'] = _clean(wp)
        jsave(_creds_file, w)
        d.ok('Nastavenia', 'Ulozene')

    else:
        n = 0
        try:
            root = sc_http('/')
        except ScError:
            root = static_dir('/')
        if isinstance(root, dict):
            n = render(root, '/')
        else:
            add('Katalog', 'go', {'u': '/'}, art={'icon': _icon})
        if not n:
            add('Nastavenia', 'settings', art={'icon': _icon})
        add('Diagnostika', 'diag', art={'icon': _icon})
        xbmcplugin.endOfDirectory(H)

except ScError as e:
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)
except Exception as e:
    xbmc.log('SCPRO: %s' % str(e), xbmc.LOGERROR)
    err(e)
    xbmcplugin.endOfDirectory(H, succeeded=False)