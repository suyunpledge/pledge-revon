"""Keep the Windows taskbar group independent of the Python host executable."""
import sys


APP_USER_MODEL_ID = "Pledge.Revon.Desktop"


def set_taskbar_identity():
    if sys.platform == "win32":
        import ctypes

        # HRESULT failures raise OSError through OleDLL. Set this before the first window.
        set_id = ctypes.OleDLL("shell32").SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id(APP_USER_MODEL_ID)
