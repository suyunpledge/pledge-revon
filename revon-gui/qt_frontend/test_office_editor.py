"""Exercise the actual Office WebChannel and editor without stealing desktop focus."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest


class OfficeEditorTests(unittest.TestCase):
    def test_grid_review_embed_find_and_undo(self):
        # QtQuick tests may already own a QGuiApplication. WebEngineWidgets needs a separate QApplication.
        gui = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(gui), str(gui.parent), os.getenv("PYTHONPATH", ""))))
        process = subprocess.run([sys.executable, "-B", "-m", "qt_frontend.test_office_editor"],
                                 capture_output=True, timeout=60, env=env,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", "replace")[-2000:])


def exercise(root):
    from PySide6.QtCore import Qt, Signal, Slot, QUrl
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from .office_controller import OfficeController
    from .office_workspace import OfficeWorkspace

    class Bridge(OfficeController):
        updated = Signal()
        imported = Signal(str)
        agentStatus = Signal(str)
        openDocument = Signal(str)
        ready = False

        @Slot()
        def initialized(self):
            self.ready = True

        @Slot(bool)
        def presentationOpened(self, active):
            pass

    app = QApplication([])
    view = QWebEngineView()
    channel = QWebChannel(view)
    office = Bridge(lambda: root)
    store = OfficeWorkspace(root)
    channel.registerObject("office", office)
    view.page().setWebChannel(channel)
    view.setAttribute(Qt.WA_ShowWithoutActivating, True)
    view.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    view.resize(1080, 720)
    view.move(-3800, -2600)
    view.show()

    def wait(condition, description):
        end = time.monotonic() + 8
        while not condition():
            if time.monotonic() > end:
                raise AssertionError(description)
            # WebChannel requests now run on a Python worker. Give it an
            # explicit scheduling point while waiting on the GUI thread.
            app.processEvents()
            time.sleep(.006)

    def js(code):
        results = []
        view.page().runJavaScript(code, results.append)
        wait(lambda: results, code)
        return results[0]

    def check(code):
        wait(lambda: js(code), code)

    def show(d):
        office.openDocument.emit(d["id"])
        check(f"doc?.id === '{d['id']}'")

    try:
        view.setUrl(QUrl.fromLocalFile(str(Path(__file__).parent / "office" / "index.html")))
        wait(lambda: office.ready, "Office bridge did not initialize")
        sheet = store.create("spreadsheet", "Regions")
        show(sheet)
        js(r"""
            const data = new DataTransfer();
            data.setData("text/plain","Area\tOrders\nEast\t126\nSouth\t=40+52\nWest\t-16");
            const origin = document.querySelector('input[data-field="A1"]');
            origin.focus();
            origin.dispatchEvent(new ClipboardEvent("paste",{clipboardData:data,bubbles:true,cancelable:true}));
        """)
        check("activeRegion()?.stats?.sum === 202")
        js("$('chartDesign').click()")
        check("document.querySelectorAll('#chartPreview rect').length === 3")
        view.resize(414, 710)
        QTest.qWait(150)
        check("$('chartDialog').scrollWidth <= $('chartDialog').clientWidth")
        view.resize(1080, 720)
        js("$('chartForm').requestSubmit()")
        check("document.querySelectorAll('#sheetChart rect').length === 3")
        js(r"""
            document.querySelector('input[data-field="A1"]').focus();
            document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
            document.querySelector('input[data-field="B4"]').dispatchEvent(
                new MouseEvent("mousedown",{shiftKey:true,bubbles:true,cancelable:true}));
        """)
        check("activeRegion()?.range === 'A2:B4'")
        saved = store.load(sheet["id"])
        new = dict(json.loads(saved["fields"]["T1.chart"]), title="Updated")
        result = office.call("office_apply", root, dict(id=saved["id"], version=saved["version"],
                             suggestions={"T1.chart": json.dumps(new)}), Event())
        if not result["ok"]:
            raise AssertionError(result)
        office.updated.emit()
        check("!!document.querySelector('.preview-change')")
        js("document.querySelector('.preview-change').click()")
        check("document.querySelectorAll('#reviewCharts svg').length === 2")
        js("$('reviewClose').click();document.querySelector('.proposal .accept').click()")
        check("!doc.pending.length && doc.fields['T1.chart'].includes('Updated')")
        js("$('undoAI').click()")
        check("!doc.fields['T1.chart'].includes('Updated')")
        for kind, key in (("document", "P1"), ("presentation", "S1")):
            show(store.create(kind, "Report", {key: "Order summary"}))
            js("$('embedChart').click()")
            check("$('embedDialog').open && !$('embedSave').disabled")
            js("$('embedSave').click()")
            check("!!document.querySelector('#canvas .chart-graphic')")
            js("$('findText').click()")
            check("$('findDialog').open")
            js("$('findQuery').value='Order'; $('findQuery').dispatchEvent(new Event('input'))")
            check("!$('replaceAll').disabled")
            js("$('replaceWith').value='Sales'; $('replaceWith').dispatchEvent(new Event('input')); $('replaceAll').click()")
            check(f"doc.fields['{key}'] === 'Sales summary'")
            js("$('undo').click()")
            check(f"doc.fields['{key}'] === 'Order summary'")
            js("$('undo').click()")
            check("!document.querySelector('#canvas .chart-graphic')")
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        exercise(Path(tmp))
