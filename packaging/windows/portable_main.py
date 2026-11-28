"""Entry point for the embedded Windows Python runtime."""
import os
import sys
import traceback
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
os.environ.setdefault('PATH', str(root / 'runtime'))
os.environ.setdefault('MICROTEST_DATA_DIR', str(root / 'data'))
os.environ['QT_PLUGIN_PATH'] = str(root / 'vendor' / 'PyQt6' / 'Qt6' / 'plugins')
os.environ.pop('QT_QPA_PLATFORM_PLUGIN_PATH', None)

try:
    from microtest.gui import run
    code = run()
except Exception:
    message = traceback.format_exc()
    try:
        data = Path(os.environ['MICROTEST_DATA_DIR'])
        data.mkdir(parents=True, exist_ok=True)
        (data / 'startup-error.log').write_text(message, encoding='utf-8')
    except OSError:
        pass
    import ctypes
    ctypes.windll.user32.MessageBoxW(None,
        'Не удалось запустить МикроТест. Подробности: data\\startup-error.log.\n\n' + message[-1800:],
        'МикроТест', 0x10)
    code = 1
raise SystemExit(code)
