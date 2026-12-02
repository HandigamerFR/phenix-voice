"""Handle Win32 partagé (issue #18 : sorti de main.py pour éviter un import circulaire)."""

import ctypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
