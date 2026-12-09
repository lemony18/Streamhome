import os, sys
_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scpro_code.py')
_src = open(_p, encoding='utf-8', errors='replace').read().replace('\x00', '')
exec(compile(_src, _p, 'exec'), globals())
