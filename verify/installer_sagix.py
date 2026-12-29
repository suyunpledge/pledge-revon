"""Check the frozen desktop's two renderers without connecting to an existing profile."""
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    if not getattr(sys, "frozen", False):
        raise SystemExit("Use the bundled revon-python.exe")
    from qt_frontend.sagix import NAMES
    root = Path(sys.executable).parent / "app/sagix"
    qt = Path(sys._MEIPASS) / "PySide6"
    for path in (qt / "QtWebEngineProcess.exe", qt / "resources/qtwebengine_resources.pak",
                 root / "ui/shell.html", root / "webview2/msedgewebview2.exe", root / "webview2/msedge.dll"):
        if not path.is_file():
            raise SystemExit(f"Missing browser component: {path}")
    os.environ["WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"] = str(root / "webview2")
    sys.path.insert(0, str(root))
    import revon_host
    from edge_tabs import installed_runtime
    from edge_search import HOST
    if not HOST.is_file() or HOST.parent.resolve() != (root / "build/edge").resolve():
        raise SystemExit("Bundled Sagix bridge missing or outside this installation")
    version = installed_runtime()
    tools = json.loads((root / "sagix-tools.json").read_text("utf8"))
    if not version or not NAMES.issubset({tool["name"] for tool in tools}):
        raise SystemExit("Sagix tool or renderer unavailable")
    print("sagix-bundle-ok", version, len(NAMES), "tools")
