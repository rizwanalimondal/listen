"""Listen - highlight text anywhere, right-click, Read aloud. Add --tray to start quietly."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from listen.app import main
except ImportError as e:
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, "Listen needs a few Python packages.\n\nInstall them with:\n    pip install -r requirements.txt\n\n"
              f"({e})", "Listen", 0x10)
    sys.exit(1)

sys.exit(main())
