"""Launch Qt Quick on the platform RHI; compile shaders during development only."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer, QUrl, Qt, qVersion, qInstallMessageHandler
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication
from .desktop_system import DesktopSystem
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from .controller import ChatController
from .pet_chat import PetChat
from .media_generation import tool_set as media_tool_set
from .workbench import WorkbenchController
from .productivity_tools import with_productivity
from .pack_tools import with_packs
from .tutor_lessons import bind as with_tutor
from .writer_tools import bind as with_writer
from revon.compat import default_home
from revon.agent_templates import science_role, role_owns


def main(argv=None):
    from desktop.windows_identity import set_taskbar_identity
    set_taskbar_identity()
    parser = argparse.ArgumentParser(description="revon Qt Quick desktop")
    parser.add_argument("--demo", action="store_true", help="isolated material preview; no model requests or writes")
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--software", action="store_true", help="opaque compatibility mode without optical shaders")
    parser.add_argument("--minimized", action="store_true", help="start minimized without activating the desktop window")
    parser.add_argument("--smoke", type=Path, help="write renderer diagnostics and screenshot, then exit")
    parser.add_argument("--page", default="chat", help="initial integrated workbench page")
    parser.add_argument("--browser", default="", help="open URL in the browser side panel")
    parser.add_argument("paths", nargs="*", help="files or folders to open in Coding (Explorer \"Open with\")")
    args = parser.parse_args(argv)
    render_messages = []
    if args.smoke:
        os.environ["QSG_INFO"] = "1"
        qInstallMessageHandler(lambda _kind, _context, message: render_messages.append(str(message)))
    root = Path(__file__).resolve().parent
    if not args.software:
        shaders = root / "shaders"
        missing = [p for p in (*shaders.glob("*.frag"), *shaders.glob("*.vert"))
                   if not p.with_name(p.name+".qsb").is_file()
                   or p.stat().st_mtime > p.with_name(p.name+".qsb").stat().st_mtime]
        if missing:
            from .build_shaders import build
            build()
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    if args.software:
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
    elif sys.platform == "win32" and not os.environ.get("QSG_RHI_BACKEND"):
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Direct3D11)
    from . import rich_view
    rich_view.register()
    from PySide6.QtWebEngineQuick import QtWebEngineQuick
    QtWebEngineQuick.initialize()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Keystone")
    app.setApplicationDisplayName("pledge-revon")
    app.setOrganizationName("Keystone")  # Existing QSettings and WebEngine profiles
    from .open_paths import OpenRequests, forward, normalize
    args.paths = normalize(args.paths)
    # A window for this home is already open: hand it the files instead of starting a second one.
    if args.paths and not (args.demo or args.smoke) and forward(args.paths, args.home):
        return 0
    ui_font = QFont()
    ui_font.setFamilies(["Segoe UI", "Microsoft YaHei UI", "Noto Sans SC"])
    ui_font.setPointSize(10)
    ui_font.setStyleStrategy(QFont.StyleStrategy.ContextFontMerging)
    app.setFont(ui_font)
    icon = root.parent / "desktop" / "revon.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    brand = QUrl.fromLocalFile(str(root.parent / "assets" / "revon-logo-104.png"))
    # Launch animation slot: shown before the heavy main-window load, ended by its first frame.
    from .launch import LaunchSlot, should_play
    launch = None
    if not args.minimized and should_play(args.home, smoke=bool(args.smoke)):
        app.setQuitOnLastWindowClosed(False)
        launch = LaunchSlot(args.home, brand).show()
    controller = ChatController(args.home, demo=args.demo)
    controller.cards.registered = True
    controller.templates.routing_enabled = True
    if not args.demo:
        from .team_service import work_context
        controller.work_context = lambda messages, model, cancel, status: work_context(args.home, messages, model, cancel, status)
        from .conversation import turn_limit
        controller.turn_limit = lambda: turn_limit(args.home, controller.templates.active())
    preview_home = tempfile.TemporaryDirectory(prefix='revon-workbench-preview-', ignore_cleanup_errors=True) if args.demo else None
    system = DesktopSystem(app, enabled=not (args.demo or args.smoke))
    workbench = WorkbenchController(Path(preview_home.name) if preview_home else args.home, demo=args.demo, system=system)
    prefs = workbench.desktopPrefs
    controller.promptHint.bind(prefs)

    def update_wake(*_):
        prefs.update_wake(app.applicationState() == Qt.ApplicationState.ApplicationActive
                          or controller.anyBusy or workbench.busy)

    app.applicationStateChanged.connect(update_wake)
    controller.changed.connect(update_wake)
    workbench.changed.connect(update_wake)
    prefs.changed.connect(update_wake)
    controller.taskFinished.connect(prefs.notify_result)
    workbench.taskFinished.connect(prefs.notify_result)
    app.aboutToQuit.connect(system.shutdown)
    update_wake()
    controller.decisions = workbench.decisions
    workbench._input_busy = lambda: controller.anyBusy
    from .permissions import authorize, tool_available
    def tool_authorizer():
        profile, workspace = workbench.permission, workbench.workspace
        template = controller.templates.active()
        from .card_review import ask
        def request(title, payload, cancel):
            return ask(workbench.approve, workspace, title, payload, cancel)
        return lambda name, arguments, cancel: authorize(
            profile, workspace, name, arguments, request, cancel, template=template)
    import platform
    controller.work_environment = lambda: (f'系统 {platform.system()}，工作区 {workbench.workspace}，'
        f'桌面权限 {workbench.permission}。工具调用还须通过当前角色和执行端的权限检查。')
    controller.tool_authorizer = tool_authorizer

    def code_undo_authorizer():
        profile, root = workbench.permission, workbench.workspace
        def undo(name,args,cancel):
            if (name not in {'delete_file','write_file'} or set(args)!={'path'} or
                    not Path(args['path']).resolve().is_relative_to(Path(root).resolve()) or
                    workbench.permission!=profile or workbench.workspace!=root or workbench.hasUnsavedDocuments):
                raise PermissionError('请保存编辑器内容并确认仍在原项目后再回退。')
            return authorize(profile,root,name,args,workbench.approve,cancel)
        return undo
    controller.code_undo_authorizer = code_undo_authorizer
    controller.workspace_path = lambda: workbench.workspace
    controller.background_code = lambda: (workbench.call_code, workbench.permission)
    from .work_png import session_refs
    controller.outputsProduced.connect(lambda root, files: workbench.showChatOutputs(
        root, files, uploads=session_refs(controller._history), folder=controller.store.folder))
    controller.tool_filter = lambda: partial(tool_available, workbench.permission)

    from . import visual_tools
    from .gateway_service import chat_model_routes, model_rows

    def active_provider():
        if controller.model not in (controller._managed_models or ()):
            return {}
        try:
            return chat_model_routes(model_rows(args.home)).get(controller.model, (None, {}))[1]
        except (OSError, ValueError):
            return {}

    controller.active_provider = active_provider
    controller.end_tool_turn = workbench.sagix.end_turn

    def mcp_tools():
        from .image_space import SceneReader
        scene_reader = SceneReader()
        workspace = workbench.workspace
        uploads = session_refs(controller._history)
        role = controller.templates.active()
        mcp_filter = role.mcp_row_allowed if role is not None else None
        tools = {} if workbench.permission == 'sandbox' else workbench.mcp.chat_tools(workspace, row_filter=mcp_filter)
        if workbench.permission != 'sandbox':
            tools.update(workbench.service_tools())
            tools.update(workbench.sagix.tools())
        tools.update(workbench.localTools.tools())
        if role_owns(role,'office_list'):
            tools.update(workbench.office.tools(workspace))
        tools.update(visual_tools.tools(active_provider()))
        if not args.demo:
            from .project_checks import definition, execute
            tools['keystone_run_check'] = definition(), ('project_check',)
        tools.update(media_tool_set())
        tools['keystone_public_search'] = workbench.search.work_tool()
        science = None
        if controller.conversationMode == 'work' and science_role(role):
            from .science_tools import ScienceTools, catalog
            science = ScienceTools(controller.store.folder, controller.sessionId, demo=args.demo,
                                   sources=controller.toolSettings.scienceSources,
                                   status=controller.toolSettings.universeProgress.emit)
            tools.update(catalog(science.sources))
        skipped_media = {}

        def dispatch(target, arguments, cancel):
            if science and isinstance(target, tuple) and target[0] == 'science':
                return science.call(target[1], arguments, cancel)
            if isinstance(target, tuple) and target[0] == 'sagix':
                return workbench.sagix.call(target[1], arguments, cancel)
            if isinstance(target, tuple) and target[0] == 'visual':
                return visual_tools.call(target, arguments, workspace, controller.store.folder, cancel,
                                         uploads=uploads, scene_reader=scene_reader)
            if target == ('project_check',):
                return execute(args.home, workspace, workbench.permission, workbench.approve, arguments, cancel)
            if isinstance(target, str):
                return workbench.search.call_work_tool(target, arguments, cancel)
            if target[0] == 'media':
                kind = target[1]
                if kind in skipped_media:
                    return skipped_media[kind]
                response = workbench.mediaModels.call(kind, workspace, arguments, cancel)
                if response['meta'].get('error_code') == 'media_setup_skipped':
                    skipped_media[kind] = response
                return response
            if target[0] == 'local':
                return workbench.localTools.call(target[1], workspace, arguments, cancel)
            if target[0] == 'office':
                return workbench.office.call(target[1], target[2], arguments, cancel)
            if target[0] == 'service':
                return workbench.call_service(target[1], arguments, cancel, target[2])
            return workbench.mcp.call_chat_tool(target, arguments, cancel)

        shared = with_productivity((tools, dispatch), controller.store.folder)
        if role and role.id == 'fullstack' and role.builtin and not args.demo:
            from .project_extensions import for_work
            return for_work(({k:v for k,v in shared[0].items() if role_owns(role,k)},shared[1]),controller,workspace)
        bound=with_writer(with_tutor(with_packs(shared, args.home, workspace), controller), controller)
        return {k:v for k,v in bound[0].items() if role_owns(role,k)},bound[1]

    controller.mcp_tools = mcp_tools
    from .project_extensions import shared_rows
    controller.toolSettings.project_catalog = lambda:shared_rows(workbench)
    controller.office_review = workbench.office.wait_review
    def chat_mcp_tools():
        role = controller.templates.active()
        mcp_filter = role.mcp_row_allowed if role is not None else None
        tools = {} if workbench.permission == 'sandbox' else workbench.mcp.chat_tools(
            workbench.workspace, remote_only=True, row_filter=mcp_filter)
        tools.update(visual_tools.tools(active_provider(), chat=True))
        uploads = session_refs(controller._history)

        def dispatch(target, arguments, cancel):
            if isinstance(target, tuple) and target[0] == 'visual':
                return visual_tools.call(target, arguments, None, controller.store.folder, cancel, chat=True, uploads=uploads)
            return workbench.mcp.call_chat_tool(target, arguments, cancel)

        shared = with_productivity((tools, dispatch), controller.store.folder)
        bound=with_writer(with_tutor(with_packs(shared, args.home, workbench.workspace), controller), controller)
        return {k:v for k,v in bound[0].items() if role_owns(role,k)},bound[1]

    controller.chat_mcp_tools = chat_mcp_tools
    workbench.pets.bind(controller, workbench)
    pet_chat = PetChat(controller, workbench.pets)
    controller.navigateRequested.connect(workbench.navigate)
    controller.browseRequested.connect(workbench.openBrowser)
    controller.modelRequested.connect(workbench.switchChatModel)
    workbench.gatewayCatalog.connect(controller.setManagedModels)
    workbench.gatewayChanged.connect(controller.setManagedGateway)
    workbench.gatewayChanging.connect(controller.gatewayChanging)
    workbench.gatewayFailed.connect(controller.gatewayChangeFailed)
    engine = QQmlApplicationEngine()
    renderer = rich_view.RichRenderer(app, controller.store.folder)
    engine.rootContext().setContextProperty("messageRenderer", renderer)
    engine.rootContext().setContextProperty("controller", controller)
    engine.rootContext().setContextProperty("workbench", workbench)
    engine.rootContext().setContextProperty("desktopPrefs", prefs)
    engine.rootContext().setContextProperty("petChatService", pet_chat)
    engine.rootContext().setContextProperty("smokeMode", bool(args.smoke))
    engine.rootContext().setContextProperty("uiFont", ui_font)
    engine.rootContext().setContextProperty("gpuEnabled", not args.software)
    engine.rootContext().setContextProperty("brandUrl", brand)
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(item) for item in items))
    if args.minimized:
        engine.setInitialProperties({"visible": False})
    engine.load(QUrl.fromLocalFile(str(root / "qml" / "Main.qml")))
    if not engine.rootObjects():
        if launch is not None:
            launch.skip()
        print("\n".join(warnings), file=sys.stderr, flush=True)
        return 1
    window = engine.rootObjects()[0]
    if args.minimized:
        window.setProperty("_q_showWithoutActivating", True)
        window.showMinimized()
        window.setProperty("_q_showWithoutActivating", False)
    if launch is not None:
        launch.finished.connect(lambda: app.setQuitOnLastWindowClosed(True))
        window.frameSwapped.connect(launch.markReady, Qt.ConnectionType.SingleShotConnection)
    if args.smoke:
        window.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        if sys.platform == 'win32' and args.page == 'aurora':
            # D3D11 skips the threaded Canvas on a fully off-screen surface.
            # Keep the surface exposed, invisible and transparent to input.
            window.setFlag(Qt.WindowType.WindowTransparentForInput, True)
            window.setFlag(Qt.WindowType.Tool, True)
            window.setOpacity(0)
            window.setPosition(app.primaryScreen().availableGeometry().topLeft())
        else:
            window.setPosition(-4000, -3000)
        window.show()
    app.aboutToQuit.connect(controller.shutdown)
    app.aboutToQuit.connect(controller.toolSettings.universe.cancel)
    app.aboutToQuit.connect(workbench.shutdown)
    app.aboutToQuit.connect(pet_chat.shutdown)
    if not args.demo:
        QTimer.singleShot(250, workbench.start_host)
    if not (args.demo or args.smoke):
        def open_requested(paths):
            workbench.openPaths(paths)
            if window.windowState() & Qt.WindowState.WindowMinimized or not window.isVisible():
                window.showNormal()
            window.raise_()
            window.requestActivate()
        open_requests = OpenRequests(args.home, app)
        open_requests.received.connect(open_requested)
        if args.paths:
            QTimer.singleShot(0, lambda: workbench.openPaths(args.paths))
    # Aurora is an overlay. Opening it must not navigate the workbench or
    # start a page service in the isolated preview.
    if args.page == 'aurora':
        from PySide6.QtCore import QMetaObject, QObject
        aurora = window.findChild(QObject, 'auroraPopup')
        QTimer.singleShot(100, lambda: QMetaObject.invokeMethod(aurora, 'open'))
    elif args.page != 'chat':
        QTimer.singleShot(100, lambda: workbench.navigate(args.page))
    if args.browser:
        QTimer.singleShot(150, lambda: workbench.openBrowser(args.browser))
    if args.smoke:
        def capture():
            args.smoke.parent.mkdir(parents=True, exist_ok=True)
            image = window.grabWindow()
            image.save(str(args.smoke.with_suffix(".png")))
            data = {"qt": qVersion(), "renderer": str(window.rendererInterface().graphicsApi()),
                    "source": str(root.parent), "title": window.title(),
                    "size": [window.width(), window.height()], "image": [image.width(), image.height()],
                    "qml_warnings": warnings, "render_messages": render_messages,
                    "workbench": {"page": workbench.page, "ready": workbench.nativePageReady,
                                  "error": workbench.error, "status": workbench.status}}
            if args.page == 'aurora':
                gallery = window.findChild(QObject, 'auroraGallery')
                sky = window.findChild(QObject, 'auroraSky')
                painted = bool(sky and sky.property('rendered'))
                ready = bool(aurora.property('opened') and gallery and gallery.property('selectedName') and painted)
                data["aurora"] = {"models": gallery.property('count') if gallery else 0, "painted": painted}
            elif args.page == 'connectors':
                ready = workbench.page == 'connectors' and workbench.mcp.loaded
            elif args.page == 'office':
                ready = workbench.page == 'office' and window.property('officeReady')
            else:
                ready = args.page == 'chat' or workbench.nativePageReady
            data["workbench"]["ready"] = ready
            args.smoke.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            app.exit(0 if not image.isNull() and not warnings and ready and not workbench.error else 2)
        QTimer.singleShot(20000 if not args.demo else 7000 if args.page != 'chat' or args.browser else 1800, capture)
    result = app.exec()
    if preview_home:
        preview_home.cleanup()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
