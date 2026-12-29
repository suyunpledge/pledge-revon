"""Context menu tests use only the disposable pet window and local settings."""
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QUrl, QEvent
from PySide6.QtGui import QWindow, QKeyEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

from ._test_app import APP
from .pets import PetController
from .test_workbench import until


class ContextMenuTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.model = PetController(home)
        self.model.select("aurora")
        self.model.setEnabled(True)
        self.host = QWindow()
        self.engine = QQmlEngine()
        self.warnings = []
        self.engine.warnings.connect(lambda warnings: self.warnings.extend(map(str, warnings)))
        url = QUrl.fromLocalFile(str(Path(__file__).parent / "qml/PetWindow.qml"))
        self.component = QQmlComponent(self.engine, url)
        self.pet = self.component.createWithInitialProperties(dict(
            pets=self.model, host=self.host, reduced=False))
        self.assertIsNotNone(self.pet, self.component.errorString())
        self.pet.show()
        until(self.pet.isExposed)

    def tearDown(self):
        self.pet.hide()
        self.pet.deleteLater()
        self.engine.deleteLater()
        APP.processEvents()
        self.assertFalse(self.warnings)

    def popups(self):
        return [w for w in APP.allWindows() if isinstance(w, QQuickWindow)
                and w.isVisible() and w is not self.pet and w.flags() & Qt.WindowType.WindowType_Mask == Qt.Popup]

    def menu(self):
        p = self.pet
        # A synthetic Qt button click bypasses Windows' normal mouse
        # activation. Restore that precondition for the popup keyboard grab.
        p.requestActivate()
        until(p.isActive,timeout=2)
        at = QPoint(p.width() // 2, p.height() // 2)
        QTest.mouseClick(p, Qt.RightButton, Qt.NoModifier, at)
        until(lambda: len(self.popups()) == 1, timeout=3)
        return self.popups()[0]

    @staticmethod
    def find(menu, name):
        stack = [menu.contentItem()]
        while stack:
            item = stack.pop()
            if item.isVisible():
                if item.objectName() == name:
                    return item
                stack.extend(item.childItems())

    def choose(self, window, name):
        item = self.find(window, name)
        self.assertIsNotNone(item, name)
        p = item.mapToScene(QPoint(int(item.width()/2), int(item.height()/2)))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, p.toPoint())
        QTest.qWait(80)

    def test_only_requested_branch_opens_and_escape_dismisses_it(self):
        menu = self.menu()
        self.assertIsNotNone(self.find(menu,"petCmdClose"))
        self.choose(menu, "petCmdMini")
        until(lambda: len(self.popups()) == 2, timeout=2)
        child = next(w for w in self.popups() if w is not menu)
        self.assertIsNotNone(self.find(child, "petCmdQPat"))
        APP.sendEvent(child, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        APP.sendEvent(child, QKeyEvent(QEvent.KeyRelease, Qt.Key_Escape, Qt.NoModifier))
        until(lambda: not child.isVisible(),timeout=2)
        self.assertTrue(menu.isVisible())
        self.assertTrue(self.model.enabled)

    def test_check_follows_menu_and_external_change(self):
        for name, key, change in [('petCmdRoam','roaming',self.model.setRoaming),
                                  ('petCmdChibi','chibi',self.model.setChibi)]:
            menu = self.menu()
            self.assertTrue(self.find(menu, name).property("checked"))
            self.choose(menu, name)
            until(lambda: not self.model.property(key),timeout=2)
            menu = self.menu()
            self.assertFalse(self.find(menu, name).property("checked"))
            change(True)
            until(lambda:self.find(menu, name).property("checked"),timeout=2)
            self.choose(menu,'petCmdHost')

    def test_switch_and_close_changes_only_the_resident_pet(self):
        self.host.show()
        menu = self.menu()
        self.choose(menu, "petCmdSwitch")
        until(lambda:len(self.popups()) == 2,timeout=2)
        child = next(w for w in self.popups() if w is not menu)
        self.choose(child,"petCmdPick_robot")
        until(lambda:self.model.currentId == "robot",timeout=2)
        menu = self.menu()
        self.assertIsNone(self.find(menu,"petCmdMini"))
        self.assertIsNone(self.find(menu,"petCmdFox"))
        self.assertIsNone(self.find(menu,"petCmdRoam"))
        self.assertEqual(self.find(menu,"petCmdClose").property("text"),"关闭桌宠")
        self.choose(menu,"petCmdClose")
        until(lambda:not self.model.enabled,timeout=2)
        self.assertTrue(self.host.isVisible())
        self.host.hide()
