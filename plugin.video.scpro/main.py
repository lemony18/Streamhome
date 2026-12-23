# -*- coding: utf-8 -*-
import os, xbmcaddon
_a = xbmcaddon.Addon()
_p = os.path.join(_a.getAddonInfo('path'), 'scpro_code.py')
with open(_p, encoding='utf-8', errors='replace') as f:
    _src = f.read().replace('\x00', '').replace('\ufeff', '')
exec(compile(_src, _p, 'exec'), globals())