"""Entry point for the embedded Windows Python runtime."""
import os
import subprocess
import sys
import traceback
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
os.environ.setdefault('PATH', str(root / 'runtime'))
os.environ['QT_PLUGIN_PATH'] = str(root / 'vendor' / 'PyQt6' / 'Qt6' / 'plugins')
os.environ.pop('QT_QPA_PLATFORM_PLUGIN_PATH', None)
probing = any(arg.startswith('--update-probe=') for arg in sys.argv[1:])

try:
    from microtest.updater import VERSIONS_DIR, active_portable
    base = root.parent.parent if root.parent.name == VERSIONS_DIR else root
    os.environ['MICROTEST_PORTABLE_ROOT'] = str(base)
    os.environ['MICROTEST_DATA_DIR'] = str(base / 'data')
    active = active_portable(base) if root == base and not probing else None
    if active:
        subprocess.Popen([str(active), *sys.argv[1:]], cwd=active.parent)
        code = 0
    else:
        from microtest.gui import run
        code = run()
except Exception:
    message = traceback.format_exc()
    try:
        data = Path(os.environ['MICROTEST_UPDATE_PROBE_DIR' if probing else 'MICROTEST_DATA_DIR'])
        data.mkdir(parents=True, exist_ok=True)
        (data / 'startup-error.log').write_text(message, encoding='utf-8')
    except (KeyError, OSError):
        pass
    if not probing:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,
            'Не удалось запустить МикроТест. Подробности: data\\startup-error.log.\n\n' + message[-1800:],
            'МикроТест', 0x10)
    code = 1
raise SystemExit(code)
