"""Real Qt scene graph tests: input/IME, geometry, and optical texture sampling."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
from PySide6.QtCore import QObject, QCoreApplication, QMetaObject, QPointF, Qt, QUrl
from PySide6.QtGui import QFont, QGuiApplication, QInputMethodEvent
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtTest import QTest
from .controller import ChatController
from .workbench import WorkbenchController
from ._test_app import APP, FONT
from .test_backend import until
ROOT = Path(__file__).parent


def type_keys(window, text):
    for character in text:
        modifier = Qt.KeyboardModifier.ShiftModifier if character.isupper() else Qt.KeyboardModifier.NoModifier
        QTest.keyClick(window, Qt.Key(ord(character.upper())), modifier)


class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.controller = ChatController(self.temp.name, demo=True)
        self.workbench = WorkbenchController(self.temp.name, demo=True)
        self.engine = QQmlApplicationEngine()
        self.warnings = []
        self.engine.warnings.connect(lambda rows: self.warnings.extend(str(x) for x in rows))
        context = self.engine.rootContext()
        context.setContextProperty("controller", self.controller)
        context.setContextProperty("workbench", self.workbench)
        context.setContextProperty("gpuEnabled", True)
        context.setContextProperty("uiFont", FONT)
        context.setContextProperty("brandUrl", QUrl.fromLocalFile(str(ROOT.parent / "assets" / "revon-logo-104.png")))
        self.engine.load(QUrl.fromLocalFile(str(ROOT / "qml" / "Main.qml")))
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.window.requestActivate()
        QTest.qWait(250)

    def tearDown(self):
        self.workbench.shutdown()
        self.controller.shutdown()
        self.window.close()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, 0)
        APP.processEvents()
        self.temp.cleanup()
        self.assertFalse(self.warnings, self.warnings)

    def test_worker_updates_only_the_timeline_status_and_usage_bindings(self):
        from revon_client import ChatMessage
        owner = self.controller
        owner._history = [ChatMessage("user", "Test the retry status")]
        owner._reply_index = 0
        owner._connected = True
        owner._busy = True
        owner.messages.reset([{"roleName": "assistant", "textContent": "", "state": "streaming"}])
        owner.changed.emit()
        self.window.showMinimized()
        QTest.qWait(20)
        notifications = []
        owner.changed.connect(lambda: notifications.append("view"))
        owner.statusChanged.connect(lambda: notifications.append("status"))
        owner.turnUsageChanged.connect(lambda: notifications.append("usage"))
        generation = owner._generation
        label = "正在重试请求"
        for kind, data in (("timeline", ("retry", label, 1500)), ("status", label),
                           ("usage", (0, {"requests": 1, "inputReports": 1, "input": 53}))):
            owner._events.message.emit(kind, (generation, data))
        QTest.qWait(30)
        self.assertEqual(notifications, ["status", "usage"])
        self.assertEqual(owner.messages.rows[0]["steps"][-1]["phase"], "retry")
        self.window.showNormal()
        QTest.qWait(20)
        status = self.window.findChild(QObject, "turnStatusText")
        footer = self.window.findChild(QObject, "chatUsageFooter")
        self.assertIn(label, status.property("text"))
        self.assertIn("53", footer.property("text"))
        # A session transition still invalidates both properties.
        owner._busy = False
        owner.newSession()
        QTest.qWait(20)
        self.assertNotIn(label, status.property("text"))
        self.assertNotIn("53", footer.property("text"))

    def test_hidden_transcript_skips_streamed_drafts_and_restores_latest_markdown(self):
        messages = self.controller.messages
        messages.reset([{"roleName": "assistant", "textContent": "Initial", "state": "streaming"}])
        QTest.qWait(20)
        transcript = self.window.findChild(QObject, "conversationList")
        delegate = transcript.property("currentItem")
        body = delegate.findChild(QObject, "messageBodyText")
        quick_document = body.property("textDocument")
        document = quick_document.textDocument()
        self.assertEqual(document.toPlainText(), "Initial")

        self.window.showMinimized()
        QTest.qWait(20)
        self.assertFalse(transcript.property("presented"))
        messages.update(0, textContent="**First draft**")
        messages.update(0, textContent="**Second draft**")
        self.assertEqual(document.toPlainText(), "Initial")
        self.window.showNormal()
        QTest.qWait(20)
        self.assertTrue(transcript.property("presented"))
        self.assertEqual(document.toPlainText(), "Second draft")

        self.workbench.navigate("office")
        self.assertFalse(transcript.property("presented"))
        final = "## Final\n\n[Details](https://example.invalid/result)"
        messages.update(0, textContent=final)
        self.assertEqual(document.toPlainText(), "Second draft")
        messages.update(0, state="complete")
        QTest.qWait(20)
        self.assertEqual(document.toPlainText(), "Final\nDetails")
        self.assertIn('href="https://example.invalid/result"', document.toHtml())
        revision = document.revision()
        self.workbench.navigate("chat")
        QTest.qWait(20)
        self.assertTrue(transcript.property("presented"))
        self.assertEqual(document.revision(), revision)

    def test_native_input_ime_commit_and_resize_keep_cursor_inside_editor(self):
        editor = self.window.findChild(QObject, "messageEditor")
        editor.forceActiveFocus()
        type_keys(self.window, "abc 123")
        self.assertEqual(self.controller.draft, "abc 123")
        preedit = QInputMethodEvent("zhong", [])
        QCoreApplication.sendEvent(editor, preedit)
        self.assertTrue(editor.property("inputMethodComposing"))
        commit = QInputMethodEvent()
        commit.setCommitString("中文 ABC")
        QCoreApplication.sendEvent(editor, commit)
        self.assertIn("中文 ABC", self.controller.draft)
        for width, height in ((820, 620), (1280, 860), (1600, 1000)):
            self.window.resize(width, height)
            QTest.qWait(100)
            cursor = editor.property("cursorRectangle")
            point = editor.mapToScene(QPointF(cursor.x(), cursor.y()))
            self.assertGreaterEqual(point.y(), 0)
            self.assertLess(point.y() + cursor.height(), height)
            self.assertLess(point.x(), width)
            ime_rect = APP.inputMethod().cursorRectangle()
            self.assertAlmostEqual(ime_rect.y(), point.y(), delta=2)
        self.window.showMaximized()
        QTest.qWait(100)
        maximized_cursor = APP.inputMethod().cursorRectangle()
        self.window.showNormal()
        self.window.resize(820, 620)
        QTest.qWait(100)
        self.assertGreater(maximized_cursor.y(), APP.inputMethod().cursorRectangle().y())

    def test_popover_returns_focus_and_preserves_draft(self):
        editor = self.window.findChild(QObject, "messageEditor")
        editor.forceActiveFocus()
        type_keys(self.window, "draft")
        popup = self.window.findChild(QObject, "glassOptions")
        QMetaObject.invokeMethod(popup, "open")
        QTest.qWait(50)
        glass = self.window.findChild(QObject, "optionsGlass")
        actual = glass.mapToScene(QPointF(0, 0))
        sampled = glass.property("scenePoint")
        self.assertAlmostEqual(sampled.x(), actual.x(), delta=1)
        self.assertAlmostEqual(sampled.y(), actual.y(), delta=1)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertFalse(popup.property("opened"))
        self.assertTrue(editor.hasActiveFocus())
        type_keys(self.window, "123")
        self.assertEqual(self.controller.draft, "draft123")

    def test_aurora_catalog_filter_navigation_and_compact_layout(self):
        window = self.window
        self.assertIsNone(window.findChild(QObject, "auroraGallery"))
        window.findChild(QObject, "auroraEntry").clicked.emit()
        until(lambda: window.findChild(QObject, "auroraGallery") is not None)
        gallery = window.findChild(QObject, "auroraGallery")
        self.assertEqual(gallery.property("count"), 46)
        sky = gallery.findChild(QObject, "auroraSky")
        until(lambda: sky.property("rendered"))
        capture = window.grabWindow()
        # A missing Canvas can still leave the labels and controls intact.
        def band(start):
            samples = []
            for x in range(start, start + 25, 2):
                for y in range(52, 74, 2):
                    pt = sky.mapToScene(QPointF(sky.width()*x/100, sky.height()*y/100))
                    samples.append(capture.pixelColor(round(pt.x()*capture.width()/window.width()),
                                                      round(pt.y()*capture.height()/window.height())))
            return samples
        self.assertGreater(sum(c.green() - c.red() > 50 for c in band(10)), 20)
        self.assertGreater(sum(c.blue() - c.green() > 40 for c in band(62)), 20)
        portrait = gallery.findChild(QObject, "auroraPortrait")
        note = gallery.findChild(QObject, "auroraNote")
        self.assertTrue(portrait.isVisible())
        self.assertFalse(note.isVisible())
        names = {b.property("text") for b in portrait.childItems() if b.objectName().startswith("auroraBadge")}
        self.assertEqual(len(names), 46)
        all_names = set()
        for _ in range(46):
            QTest.keyClick(window, Qt.Key_Right)
            self.assertTrue(note.isVisible())
            all_names.add(gallery.property("selectedName"))
        self.assertEqual(names, all_names)
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertTrue(portrait.isVisible())
        self.assertFalse(note.isVisible())

        def descendants(item):
            for child in item.childItems():
                yield child
                yield from descendants(child)

        def click(name):
            item = next(c for c in descendants(gallery) if c.objectName() == name)
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, pos=point)
            QTest.qWait(30)

        families = set()
        shapes = set()
        for index in range(1, 13):
            click(f"auroraFamily{index}")
            self.assertFalse(portrait.isVisible())
            shapes.add(sky.property("form"))
            self.assertTrue(gallery.findChild(QObject, "auroraPhenomenon").property("text"))
            for _ in range(gallery.property("count")):
                selected = gallery.property("selectedName")
                families.add(selected)
                peaks = sorted((c for c in gallery.childItems() if c.objectName().startswith("auroraPeak")),
                               key=lambda c: c.x())
                self.assertIn(selected, [p.property("text") for p in peaks])
                right = 0
                for peak in peaks:
                    self.assertGreaterEqual(peak.x(), right)
                    self.assertGreaterEqual(peak.y(), 60)
                    right = peak.x() + peak.width()
                self.assertLessEqual(right, gallery.width())
                QTest.keyClick(window, Qt.Key_Right)
        self.assertEqual(names, families)
        self.assertEqual(len(shapes), 12)
        self.assertNotIn("", shapes)
        click("auroraFamily5")
        click("auroraPeak1")
        self.assertEqual(gallery.property("selectedName"), "Kimi K3.1 Pro")
        self.assertEqual(gallery.findChild(QObject, "auroraRole").property("text"), "维护者补录")
        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
        type_keys(window, "seedcode")
        self.assertEqual(gallery.property("count"), 1)
        self.assertEqual(gallery.property("selectedName"), "Seed Code")
        type_keys(window, "z")
        self.assertEqual(gallery.property("count"), 0)
        click("auroraReset")
        self.assertEqual(gallery.property("count"), 46)
        self.assertTrue(portrait.isVisible())
        self.assertFalse(note.isVisible())
        click("auroraClose")
        until(lambda: window.findChild(QObject, "auroraGallery") is None)

    def test_aurora_portrait_shows_all_models_with_individual_notes(self):
        window = self.window
        window.findChild(QObject, "auroraEntry").clicked.emit()
        until(lambda: window.findChild(QObject, "auroraGallery") is not None)
        gallery = window.findChild(QObject, "auroraGallery")
        photo = gallery.findChild(QObject, "auroraPortrait")
        note = gallery.findChild(QObject, "auroraNote")
        title = note.findChild(QObject, "auroraModel")
        story = note.findChild(QObject, "auroraStory")
        alias = note.findChild(QObject, "auroraAlias")

        def click(item):
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, pos=point)
            QTest.qWait(5)

        for width, height in [(1280, 860), (820, 620), (964, 708), (1029, 758), (1280, 620), (820, 860)]:
            window.resize(width, height)
            QTest.qWait(120)
            badges = [c for c in photo.childItems() if c.objectName().startswith("auroraBadge")]
            self.assertEqual(len(badges), 46)
            boxes = []
            for badge in badges:
                self.assertTrue(badge.isVisible())
                self.assertGreaterEqual(badge.height(), 24)
                rect = badge.mapRectToItem(gallery, badge.boundingRect())
                self.assertTrue(gallery.boundingRect().contains(rect))
                self.assertGreaterEqual(rect.top(), 60)
                self.assertLess(rect.bottom(), note.y())
                self.assertFalse(any(rect.intersects(other) for other in boxes))
                boxes.append(rect)
                label = badge.findChild(QObject, "auroraBadgeLabel")
                self.assertEqual(label.property("text"), badge.property("text"))
                nickname = badge.findChild(QObject, "auroraBadgeAlias")
                for line in (label, nickname):
                    box = line.mapRectToItem(badge, line.boundingRect())
                    self.assertGreaterEqual(box.top(), 1)
                    self.assertLessEqual(box.bottom(), badge.height() - 1)
                    self.assertLessEqual(box.right(), badge.width() - 3)
                if (width, height) in [(1280, 860), (820, 620)]:
                    click(badge)
                    self.assertTrue(note.isVisible())
                    self.assertTrue(badge.property("picked"))
                    self.assertEqual(title.property("text"), badge.property("text"))
                    self.assertEqual(alias.property("text"), nickname.property("text"))
                    self.assertTrue(story.property("text"))
                    self.assertEqual(story.property("text"), badge.property("record").toVariant()["story"][0])
                    self.assertEqual(rect, badge.mapRectToItem(gallery, badge.boundingRect()))
            if note.isVisible():
                click(note.findChild(QObject, "auroraNoteClose"))
                self.assertFalse(note.isVisible())
                self.assertTrue(photo.isVisible())

    def test_aurora_aliases_are_unique_searchable_and_color_filters_keep_identity(self):
        self.window.resize(820, 620)
        self.window.findChild(QObject, "auroraEntry").clicked.emit()
        until(lambda: self.window.findChild(QObject, "auroraGallery") is not None)
        gallery = self.window.findChild(QObject, "auroraGallery")
        photo = gallery.findChild(QObject, "auroraPortrait")
        search = gallery.findChild(QObject, "auroraSearch")
        sky = gallery.findChild(QObject, "auroraSky")
        records = [b.property("record").toVariant() for b in photo.childItems()
                   if b.objectName().startswith("auroraBadge")]
        self.assertEqual(len(records), 46)
        for lang in (0, 1):
            gallery.setProperty("english", bool(lang))
            QTest.qWait(50)
            self.assertEqual(len({m["alias"][lang] for m in records}), 46)
            for m in records:
                query = m["alias"][lang]
                search.setProperty("text", query)
                self.assertEqual(gallery.property("count"), 1, query)
                self.assertEqual(gallery.property("selectedName"), m["name"])
                self.assertEqual(gallery.property("selectedAlias"), query)
            search.setProperty("text", "")
            QTest.qWait(50)
            seen = set()
            for i in range(8):
                hue = next(b for b in gallery.findChild(QObject, "auroraLegend").childItems()
                           if b.objectName() == f"auroraHue{i}")
                point = hue.mapToScene(QPointF(hue.width()/2, hue.height()/2)).toPoint()
                QTest.mouseClick(self.window, Qt.LeftButton, pos=point)
                QTest.qWait(35)
                results = gallery.property("results").toVariant()
                self.assertTrue(results)
                self.assertEqual(len({m["hue"] for m in results}), 1)
                self.assertEqual(len({m["family"] for m in results}), len(results))
                self.assertEqual(sky.property("tones").toVariant()[0], results[0]["color"])
                seen.update(m["name"] for m in results)
                search.setProperty("text", "")
                QTest.qWait(35)
            self.assertEqual(seen, {m["name"] for m in records})

    def test_work_footer_stays_below_scrollable_content_and_keeps_permissions(self):
        window = self.window
        entry = window.findChild(QObject, "auroraEntry")
        permission = window.findChild(QObject, "permissionButton")
        navigation = window.findChild(QObject, "workToolsEntry")
        popup = window.findChild(QObject, "permissionPopup")

        def top(item):
            return item.mapToScene(QPointF(0, 0)).y()

        def click(item):
            center = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, pos=center)
            QTest.qWait(40)

        for size in ((1280, 860), (820, 620)):
            window.resize(*size)
            QTest.qWait(100)
            self.assertTrue(entry.isVisible())
            self.assertEqual(entry.width(), permission.width())
            self.assertLessEqual(top(entry) + entry.height(), top(permission))
            self.assertLessEqual(top(permission) - top(entry) - entry.height(), 8)
            for name in ("sessionList", "workNavigation"):
                scroll = window.findChild(QObject, name)
                self.assertTrue(scroll.isVisible())
                self.assertLess(top(scroll) + scroll.height(), top(entry))
                click(navigation)

        for profile in ("manual", "full", "sandbox"):
            click(permission)
            self.assertTrue(popup.property("opened"))
            self.assertLess(popup.property("y") + popup.property("height"), top(permission))
            choices = popup.property("contentItem")
            button = next(button for column in choices.childItems() for button in column.childItems()
                          if button.objectName() == "permissionChoice_" + profile)
            click(button)
            self.assertEqual(permission.property("glyph"), profile)
            click(entry)
            self.assertTrue(window.findChild(QObject, "auroraPopup").property("opened"))
            QTest.keyClick(window, Qt.Key_Escape)
            self.assertEqual(self.workbench.permission, profile)

    def test_aurora_escape_preserves_active_task_and_draft(self):
        window = self.window
        editor = window.findChild(QObject, "messageEditor")
        editor.forceActiveFocus()
        type_keys(window, "draft")
        self.controller._busy = True
        self.controller.changed.emit()
        popup = window.findChild(QObject, "auroraPopup")
        try:
            QTest.keyClick(window, Qt.Key_K, Qt.ControlModifier)
            until(lambda: window.findChild(QObject, "paletteField").hasActiveFocus())
            type_keys(window, "aurora")
            QTest.keyClick(window, Qt.Key_Return)
            until(lambda: popup.property("opened"))
            self.controller.setReduceMotion(True)
            self.assertTrue(window.findChild(QObject, "auroraGallery").property("reduced"))
            QTest.keyClick(window, Qt.Key_Escape)
            until(lambda: not popup.property("visible"))
            self.assertTrue(self.controller.busy)
            self.assertTrue(editor.hasActiveFocus())
            self.assertEqual(self.controller.draft, "draft")
        finally:
            self.controller._busy = False
            self.controller.changed.emit()

    def test_quick_setup_restores_provider_and_selected_region(self):
        setup = self.workbench.onboarding
        setup._preferred_vendor = 'openrouter'
        panel = self.window.findChild(QObject, "onboardingPopup")
        QMetaObject.invokeMethod(panel, "open")
        QTest.qWait(100)
        vendor = self.window.findChild(QObject, "setupVendor")
        endpoint = self.window.findChild(QObject, "setupEndpoint")
        self.assertEqual(vendor.property("currentValue"), "openrouter")
        self.assertEqual(endpoint.property("text"), "https://openrouter.ai/api/v1")
        openrouter_icon = vendor.property("currentIcon")
        self.assertTrue(openrouter_icon)
        self.assertEqual(vendor.findChild(QObject, "comboModelIcon").property("source"), QUrl(openrouter_icon))
        def evaluate(script):
            expression = QQmlExpression(self.engine.contextForObject(vendor), vendor, script)
            value, _ = expression.evaluate()
            self.assertFalse(expression.hasError(), expression.error().toString())
            return value
        evaluate("popup.open()")
        QTest.qWait(50)
        self.assertEqual(QUrl(evaluate("popup.contentItem.itemAtIndex(currentIndex).icon.source.toString()")), QUrl(openrouter_icon))
        evaluate("popup.close()")
        QMetaObject.invokeMethod(panel, "close")
        QTest.qWait(100)
        catalog = self.window.findChild(QObject, "providerCatalog")
        self.workbench.showProviderCatalog("阿里云")
        QTest.qWait(100)
        preset = next(row for row in self.workbench.providers if row['key'] == 'qwen')
        def row_with_text(item, text):
            if item.property('text') == text and item.property('detail') is not None:
                return item
            for child in item.childItems():
                found = row_with_text(child, text)
                if found is not None:
                    return found
        def click_row(text):
            item = row_with_text(self.window.contentItem(), text)
            self.assertIsNotNone(item, text)
            point = item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, pos=point)
            QTest.qWait(100)
        click_row(preset['name'])
        click_row("国际 · 新加坡")
        QTest.qWait(100)
        self.assertFalse(catalog.property("opened"))
        self.assertTrue(panel.property("opened"))
        plan = self.window.findChild(QObject, "setupPlan")
        self.assertEqual(vendor.property("currentValue"), "qwen")
        self.assertTrue(vendor.property("currentIcon"))
        self.assertNotEqual(vendor.property("currentIcon"), openrouter_icon)
        model_field = self.window.findChild(QObject, "setupModel")
        model_mark = model_field.findChild(QObject, "modelFieldIcon")
        self.assertEqual(model_mark.property("source"),
                         QUrl(self.controller.modelIcon(model_field.property("text"), endpoint.property("text"))))
        self.assertEqual(plan.property("currentIndex"), 1)
        self.assertEqual(plan.property("currentValue"), endpoint.property("text"))
        QMetaObject.invokeMethod(panel, "close")

    def test_media_settings_keep_actions_visible_in_small_window(self):
        self.window.resize(820, 620)
        service = self.workbench.mediaModels
        service._save('', 'openai-images', 'http://127.0.0.1:1/v1', 'gpt-image-1', '', True)
        service._config = service._read()
        service.changed.emit()
        panel = self.window.findChild(QObject, "mediaModelsPopup")
        QMetaObject.invokeMethod(panel, "showSettings")
        QTest.qWait(100)
        profile = self.window.findChild(QObject, "mediaSavedProfiles")
        field = self.window.findChild(QObject, "mediaModelId")
        mark = field.findChild(QObject, "modelFieldIcon")
        saved_icon = profile.property("currentIcon")
        self.assertTrue(saved_icon)
        self.assertEqual(mark.property("source"), QUrl(saved_icon))
        field.setProperty("text", "qwen-image")
        self.assertTrue(mark.property("source").toString())
        self.assertNotEqual(mark.property("source"), QUrl(saved_icon))
        self.assertEqual(profile.property("currentIcon"), saved_icon)
        field.setProperty("text", "")
        self.assertTrue(mark.property("source").isEmpty())
        service._notice = "请检查接口配置，保存后可以继续生成。" * 10
        service.changed.emit()
        QTest.qWait(100)
        self.assertGreaterEqual(panel.property("y"), 0)
        self.assertLessEqual(panel.property("y") + panel.property("height"), self.window.height())
        for name in ("mediaSave", "mediaSkip"):
            button = self.window.findChild(QObject, name)
            bottom = button.mapToScene(QPointF(0, button.height())).y()
            self.assertLess(bottom, self.window.height())
            self.assertTrue(button.isVisible())
        self.window.grabWindow().save(str(Path(tempfile.gettempdir()) / "revon-audit-media-small.png"))
        QMetaObject.invokeMethod(panel, "close")

    def test_long_draft_does_not_hide_send_at_minimum_window(self):
        self.window.resize(820, 620)
        self.controller.draft = "long draft 中文\n" * 60
        QTest.qWait(150)
        editor = self.window.findChild(QObject, "messageEditor")
        send = self.window.findChild(QObject, "sendButton")
        composer = self.window.findChild(QObject, "composer")
        point = send.mapToScene(QPointF(0, 0))
        self.assertLess(point.y() + send.height(), 620)
        self.assertLess(point.x() + send.width(), 820)
        self.assertGreater(composer.y(), 150)
        self.assertEqual(editor.property("text"), self.controller.draft)

    def test_role_grid_and_side_panel_label_fit_at_each_breakpoint(self):
        self.controller.newSession()
        roles = self.window.findChild(QObject, "templatePicker")
        button = self.window.findChild(QObject, "sidePanelEntry")
        tools = self.window.findChild(QObject, "composerToolsViewport")
        label = button.findChild(QObject, "glassButtonLabel")
        for width in (820, 999, 1000, 1080, 1280):
            self.window.resize(width, 720)
            QTest.qWait(80)
            self.assertTrue(roles.isVisible())
            self.assertLessEqual(tools.property("contentWidth"), tools.width() + 1)
            left = label.mapToItem(button, 0, 0).x()
            self.assertGreaterEqual(left, 4)
            self.assertLessEqual(left + label.width(), button.width() - 4)
            chips = [child for child in roles.childItems() if child.objectName().startswith("templateChip_")]
            self.assertGreater(len(chips), 1)
            for chip in chips:
                self.assertGreaterEqual(chip.x(), 0)
                self.assertLessEqual(chip.x() + chip.width(), roles.width() + 1)
                self.assertLessEqual(chip.y() + chip.height(), roles.height() + 1)
        starters = self.window.findChild(QObject, "templateStarters")
        action = next(child for child in starters.childItems() if child.property("text"))
        action.clicked.emit()
        self.assertEqual(self.controller.draft, action.property("text"))

    def test_mode_group_uses_one_surface_and_tracks_the_selected_button(self):
        group = self.window.findChild(QObject, "modeSegments")
        mark = group.findChild(QObject, "modeIndicator")
        self.assertEqual(len(group.findChildren(QObject, "glassShader")), 1)
        for mode, width, reduced in (("Chat", 900, False), ("Work", 1280, True)):
            self.controller.setReduceMotion(reduced)
            self.window.resize(width, 750)
            button = group.findChild(QObject, "select" + mode + "Mode")
            button.clicked.emit()
            until(lambda: button.property("selected") and mark.isVisible()
                  and abs(mark.mapToItem(button, 0, 0).x()) < 0.5)
            self.assertAlmostEqual(mark.width(), button.width(), delta=0.5)

    def test_gpu_shader_refracts_live_background_pixels(self):
        probe_engine = QQmlApplicationEngine()
        probe_engine.load(QUrl.fromLocalFile(str(ROOT / "qml" / "ShaderProbe.qml")))
        probe = probe_engine.rootObjects()[0]
        try:
            QTest.qWait(180)
            initial = probe.grabWindow()
            self.assertFalse(initial.isNull())
            self.assertNotEqual(probe.rendererInterface().graphicsApi(), QSGRendererInterface.GraphicsApi.Software)
            probe.setProperty("strength", 1.0)
            QTest.qWait(100)
            refracted = probe.grabWindow()
            scale = initial.width() / probe.width()
            changes = []
            for x in range(75, 91):
                for y in range(110, 240, 3):
                    a = initial.pixelColor(round(x * scale), round(y * scale))
                    b = refracted.pixelColor(round(x * scale), round(y * scale))
                    changes.append(abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()))
            self.assertGreater(sum(changes) / len(changes), 12, "optics must change pixels beyond the 1px outline")
            probe.setProperty("phase", 9)
            QTest.qWait(100)
            moved = probe.grabWindow()
            live_changes = []
            for x in range(160, 360, 3):
                a = refracted.pixelColor(round(x * scale), round(170 * scale))
                b = moved.pixelColor(round(x * scale), round(170 * scale))
                live_changes.append(abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()))
            self.assertGreater(sum(live_changes) / len(live_changes), 30,
                               "glass must sample the live scene, not a fixed texture")
        finally:
            probe.close()
            probe_engine.deleteLater()
            APP.processEvents()

    def test_change_card_diff_popup_and_confirmed_revert(self):
        from revon.change_review import ChangeReviewStore
        from .test_backend import until
        project = Path(self.temp.name) / 'project'
        project.mkdir()
        store = ChangeReviewStore(Path(self.temp.name) / 'host', project)
        file = project / 'composer.qml'
        original = b'Item {\n    width: 640\n    height: 100\n}\n'
        file.write_bytes(original)
        before = store.capture(file)
        file.write_bytes(b'Item {\n    width: Math.min(800, parent.width - 48)\n    height: content.height + 32\n    clip: true\n}\n')
        ids = [store.record(file, before)]
        added = project / 'typography.py'
        before = store.capture(added)
        added.write_bytes(b'BODY_SIZE = 15\nLINE_HEIGHT = 1.4\n')
        ids.append(store.record(added, before))
        class LocalClient:
            def review_changes(self, identifiers, revert=False):
                return store.revert(identifiers, lambda *_: None) if revert else store.review(identifiers)
        self.controller.factory = lambda *_: LocalClient()
        self.controller.tool_authorizer = lambda: lambda *_: None
        service = self.controller.changeReview
        service.entries['fixture'] = {'ids': ids, 'endpoint': 'isolated-fixture', 'anchor': 0, **store.review(ids)}
        self.controller.messages.reset([{'roleName': 'assistant', 'textContent': '已调整输入区域的宽度与留白，并统一正文排版。\n\n' * 24,
            'state': 'complete', 'changeKey': 'fixture', 'changeInfo': service.card('fixture')}])
        QTest.qWait(200)
        def find_card(item):
            if item.objectName() == 'replyChangeCard':
                return item
            for child in item.childItems():
                found = find_card(child)
                if found is not None:
                    return found
        card = find_card(self.window.contentItem())
        self.assertIsNotNone(card)
        composer = self.window.findChild(QObject, 'composer')
        self.assertLessEqual(card.mapToScene(QPointF(0, card.height())).y(), composer.y())
        capture = os.environ.get('REVON_TEST_CAPTURE_DIR')
        if capture:
            target = Path(capture); target.mkdir(parents=True, exist_ok=True)
            self.window.grabWindow().save(str(target / 'reply-change-card.png'))
        service.open('fixture')
        until(lambda: not service.busy)
        popup = self.window.findChild(QObject, 'changeReviewPopup')
        self.assertTrue(popup.property('opened'))
        self.assertTrue(service.data['canRevert'])
        selector = self.window.findChild(QObject, 'changeFileSelector')
        point = selector.mapToScene(QPointF(selector.width() / 2, selector.height() / 2)).toPoint()
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, pos=point)
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertEqual(popup.property('fileIndex'), 1)
        self.assertEqual(selector.property('currentText'), 'typography.py')
        button = self.window.findChild(QObject, 'confirmRevertButton')
        self.assertTrue(button.property('enabled'))
        if capture:
            self.window.grabWindow().save(str(target / 'reply-change-diff.png'))
        self.window.resize(820, 620)
        QTest.qWait(150)
        self.assertLessEqual(popup.property('width'), 820 - 60)
        self.assertLessEqual(popup.property('height'), 620 - 60)
        self.assertGreater(self.window.findChild(QObject, 'changeDiffLines').height(), 100)
        if capture:
            self.window.grabWindow().save(str(target / 'reply-change-compact.png'))
        QMetaObject.invokeMethod(button, 'clicked')
        self.assertTrue(popup.property('confirmUndo'))
        self.assertNotEqual(file.read_bytes(), original)
        QMetaObject.invokeMethod(button, 'clicked')
        until(lambda: not service.busy)
        self.assertTrue(service.data['restored'], service.error)
        self.assertEqual(file.read_bytes(), original)
        self.assertFalse(added.exists())
        # Refreshing the model after revert must not leave the selector and diff on different files.
        self.assertEqual(popup.property('fileIndex'), selector.property('currentIndex'))
        current_file = popup.property('currentFile')
        self.assertEqual(current_file['name'], selector.property('currentText'))
        QMetaObject.invokeMethod(popup, 'close')


if __name__ == "__main__":
    unittest.main()
