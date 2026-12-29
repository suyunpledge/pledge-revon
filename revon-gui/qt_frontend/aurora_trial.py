"""Run the desktop companion without starting a gateway or loading the user's profile."""
import argparse
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QFont
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtQml import QQmlApplicationEngine

from qt_frontend.pets import AURORA_OUTFITS, PetController


def main():
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    if os.environ.get("QT_QUICK_BACKEND") == "software":
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    elif sys.platform == "win32":
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Direct3D11)
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", nargs=3, metavar=("PET", "X", "Y"),
                        help="Reopen an existing trial at its desktop position with the panel folded")
    parser.add_argument("--outfit", choices=("classic", *AURORA_OUTFITS), default="classic")
    parser.add_argument("--tab", choices=("regular", "chibi", "festival"),
                        help="Open a supported action tab for this trial only")
    args = parser.parse_args()
    app = QGuiApplication([sys.argv[0]])
    app.setApplicationDisplayName("Revon · Aurora 01")
    app.setApplicationName("Revon-Aurora-Trial")
    app.setFont(QFont(["Segoe UI", "Microsoft YaHei UI", "Noto Sans SC"], 10))
    with TemporaryDirectory(prefix="Revon-Aurora-", ignore_cleanup_errors=True) as folder:
        pets = PetController(Path(folder))
        if not pets._packs.get("aurora", {}).get("motion"):
            raise RuntimeError("雪狐图集未安装完整。")
        pets.select("aurora")
        pets.setOutfit(args.outfit)
        if args.restore:
            pack, x, y = args.restore
            pets.select(pack)
            pets.savePosition(int(x), int(y))
        pets.setEnabled(True)
        engine = QQmlApplicationEngine()
        if args.restore:
            engine.setInitialProperties({"visible": False})
        engine.rootContext().setContextProperty("trialPets", pets)
        engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml/AuroraTrial.qml")))
        if not engine.rootObjects():
            return 1
        if args.tab:
            window = engine.rootObjects()[0]
            if (args.tab == "regular"
                    or (args.tab == "chibi" and window.property("hasMini"))
                    or (args.tab == "festival" and window.property("hasFestival"))):
                window.setProperty("selection", args.tab)
        status = app.exec()
        del engine
        return status


if __name__ == "__main__":
    raise SystemExit(main())
