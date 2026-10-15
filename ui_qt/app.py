"""A real Qt Quick runtime around the shared AppContext."""
from dataclasses import dataclass
from pathlib import Path
import sys

from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from ui_qt.controllers.workspace import WorkspaceController
from ui_qt.image_provider import FigureImageProvider

# QQuickStyle is selected once by ui_qt before any page is imported.


@dataclass
class QtRuntime:
    engine: QQmlApplicationEngine
    controller: WorkspaceController
    images: FigureImageProvider
    context: object
    settings_window: object = None
    settings_controller: object = None

    def open_settings(self):
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        from ui_qt.controllers.ai import AISettingsController
        if self.controller._closed:
            return None
        if self.settings_window is not None and self.settings_window.isVisible():
            self.settings_window.raise_(); self.settings_window.requestActivate()
            return self.settings_window
        if self.settings_controller is not None:
            # Connection tests are bounded. Retain a pure runner state until
            # final join rather than destroying a live worker's resources.
            self._retired_settings = [state for state in self._retired_settings if state.pending]
            state = self.settings_controller._runner._state
            if state.pending:self._retired_settings.append(state)
            self.settings_window.deleteLater(); self.settings_controller.deleteLater()
        controller = AISettingsController(self.context, self.images)
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(Path(__file__).parent / 'qml' / 'AISettingsWindow.qml')))
        owner = self.engine.rootObjects()[0]
        window = component.createWithInitialProperties({'controller': controller, 'ownerWindow': owner})
        if window is None:
            controller.close(wait=True)
            raise RuntimeError('AI settings QML could not be loaded')
        component.setParent(window)
        QQmlEngine.setObjectOwnership(window, QQmlEngine.CppOwnership)
        window.setTransientParent(owner)
        controller.settingsApplied.connect(self.controller.refreshModel)
        self.settings_window, self.settings_controller = window, controller
        window.show(); window.raise_(); window.requestActivate()
        return window

    def close(self, *, wait=False):
        if self.settings_window is not None and self.settings_window.isVisible():
            self.settings_window.close()
        if self.settings_controller is not None:
            self.settings_controller.close(wait=wait)
        for state in self._retired_settings:
            state.close(wait=wait)
        self._retired_settings = [state for state in self._retired_settings if state.pending]
        self.controller.close(wait=wait)
        if wait:
            # Transient-parent is not QObject ownership. These CppOwnership
            # windows otherwise outlive their Python controller at shutdown.
            if self.settings_window is not None:self.settings_window.deleteLater()
            if self.settings_controller is not None:self.settings_controller.deleteLater()
            self.settings_window = self.settings_controller = None


def _session_model(context):
    """Use only the current application's in-memory configuration, never env."""
    from services.deepseek_client import DeepSeekClient
    from services.mas.model_client import DeepSeekAgentModel
    config = context.ai_service.config
    return DeepSeekAgentModel(DeepSeekClient(config)) if config.api_key else None


def create_runtime(context, *, data_mode='外部传入上下文', state_dir=None,
                   model=None, model_mode=None, model_root=None):
    """Caller owns AppContext; no business migration or credential discovery."""
    if QGuiApplication.instance() is None:
        raise RuntimeError('QGuiApplication must exist before creating the QML runtime')
    controller = WorkspaceController(context, data_mode=data_mode,
        state_dir=state_dir or context.storage.db_path.parent / 'assistant-state',
        model=model, model_mode=model_mode, model_root=model_root,
        model_provider=(lambda: _session_model(context)) if model is None else None)
    engine = QQmlApplicationEngine()
    images = FigureImageProvider()
    engine.addImageProvider('figures', images)
    engine.rootContext().setContextProperty('workspaceController', controller)
    engine.rootContext().setContextProperty('mapController', controller.mapController)
    engine.rootContext().setContextProperty('assetDetailsController', controller.detailsController)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / 'qml' / 'Main.qml')))
    if not engine.rootObjects():
        controller.close(wait=True)
        raise RuntimeError('InfraPilot QML workspace could not be loaded')
    runtime = QtRuntime(engine, controller, images, context)
    runtime._retired_settings = []
    controller.settingsRequested.connect(runtime.open_settings)
    engine.rootObjects()[0].visibleChanged.connect(lambda visible: runtime.close() if not visible else None)
    return runtime


def run_qt(context, *, data_mode='外部传入上下文', model_root=None) -> int:
    application = QGuiApplication.instance() or QGuiApplication(sys.argv)
    application.setApplicationName('InfraPilot')
    runtime = create_runtime(context, data_mode=data_mode, model_root=model_root)
    application.aboutToQuit.connect(runtime.close)
    try:
        return application.exec()
    finally:
        # Queries are bounded SQLite reads. Never close the shared storage while
        # a cancelled query is still using the same database path.
        runtime.close(wait=True)
        runtime.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class RolesRuntime:
    """Own independent role windows; reopening creates a fresh controller generation."""
    def __init__(self, context, *, output_dir=None, data_mode='外部传入上下文', model_root=None):
        from ui_qt.controllers.main import MainController
        self.context=context
        self.output_dir=output_dir
        self.data_mode=data_mode
        self.model_root=model_root
        self.engine=QQmlApplicationEngine()
        self.images=FigureImageProvider()
        self.engine.addImageProvider('figures',self.images)
        self.controllers={}
        self.windows={}
        self._owners={}
        self._pending_workers=[]
        self._workspace=None
        self._closing=False
        controller=MainController(context,self.images)
        self.controllers['home']=controller
        self.engine.setInitialProperties({'controller':controller})
        self.engine.load(QUrl.fromLocalFile(str(Path(__file__).parent/'qml'/'MainWindow.qml')))
        if not self.engine.rootObjects():
            controller.close(); raise RuntimeError('QML role homepage failed to load')
        self.home=self.engine.rootObjects()[0]
        self.windows['home']=self.home
        controller.navigate.connect(lambda role:self.open_window(role,self.home))
        self.home.visibleChanged.connect(lambda visible: self.close() if not visible else None)

    def open_window(self, kind, owner=None):
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        if self._closing:return None
        owner=owner or self.home
        key=(kind,id(owner)) if kind=='ai-settings' else kind
        old=self.windows.get(key)
        if old is not None and old.isVisible():
            old.raise_(); old.requestActivate()
            if kind=='decision':self.controllers[key].refresh()
            return old
        if kind=='workspace':
            if self._workspace is not None:
                self._workspace.close(wait=True)
                self._workspace.engine.deleteLater()
            self._workspace=create_runtime(self.context,data_mode=self.data_mode,model_root=self.model_root)
            window=self._workspace.engine.rootObjects()[0]
            self.windows[key]=window
            return window
        if old is not None:
            # Keep a closed controller until final join: model inference may be
            # uninterruptible, but it cannot deliver to a replacement window.
            retired=self.controllers.pop(key)
            runner=getattr(retired,'_runner',None)
            self._pending_workers=[state for state in self._pending_workers if state.pending]
            if runner is not None and runner._state.pending:
                self._pending_workers.append(runner._state)
            old.deleteLater()
            retired.deleteLater()
        if kind=='admin':
            from ui_qt.controllers.admin import AdminController
            controller=AdminController(self.context,self.images); filename='AdminWindow.qml'
        elif kind=='inspector':
            from ui_qt.controllers.inspector import InspectorController
            controller=InspectorController(self.context,self.images); filename='InspectorWindow.qml'
        elif kind=='decision':
            from ui_qt.controllers.decision import DecisionController
            controller=DecisionController(self.context,self.images,output_dir=self.output_dir); filename='DecisionWindow.qml'
        elif kind=='ai-settings':
            from ui_qt.controllers.ai import AISettingsController
            controller=AISettingsController(self.context,self.images); filename='AISettingsWindow.qml'
        elif kind=='ai-analysis':
            from ui_qt.controllers.ai import AIAnalysisController
            controller=AIAnalysisController(self.context,self.images); filename='AIAnalysisWindow.qml'
        elif kind=='engineer':
            from ui_qt.controllers.engineering import EngineeringController
            controller=EngineeringController(self.context,self.images); filename='EngineerWindow.qml'
        elif kind in ('road','bridge'):
            from ui_qt.controllers.engineering import DetectorController
            controller=DetectorController(self.context,self.images,scene=kind); filename='DetectorWindow.qml'
        elif kind=='cable':
            from ui_qt.controllers.cable_force import CableForceController
            controller=CableForceController(self.context,self.images); filename='CableForceWindow.qml'
        else:raise ValueError('Unknown Qt window')
        component=QQmlComponent(self.engine,QUrl.fromLocalFile(str(Path(__file__).parent/'qml'/filename)))
        window=component.createWithInitialProperties({'controller':controller,'ownerWindow':owner})
        if window is None:
            controller.close(wait=True)
            raise RuntimeError('\n'.join(error.toString() for error in component.errors()))
        # Its creation context must live for exactly this window generation.
        component.setParent(window)
        QQmlEngine.setObjectOwnership(window, QQmlEngine.CppOwnership)
        self.controllers[key]=controller; self.windows[key]=window
        self._owners[key]=owner
        window.setTransientParent(owner)
        window.visibleChanged.connect(lambda visible: self._window_hidden(key,window) if not visible else None)
        if kind=='admin':controller.settingsRequested.connect(lambda:self.open_window('ai-settings',window))
        if kind=='decision':controller.analysisRequested.connect(lambda:self.open_window('ai-analysis',window))
        if kind=='ai-analysis':controller.settingsRequested.connect(lambda:self.open_window('ai-settings',window))
        if kind=='engineer':controller.navigate.connect(lambda target:self.open_window(target,window))
        window.show(); window.raise_(); window.requestActivate()
        return window

    def _window_hidden(self, kind, window):
        self._close_descendants(window)
        if self.windows.get(kind) is window:
            self._owners.pop(kind,None)
            if isinstance(kind, tuple) and kind[0] == 'ai-settings':
                # A settings key includes its parent's generation. No future
                # parent can reopen that old key, so retire it on close rather
                # than retaining a hidden QML tree until application exit.
                self.windows.pop(kind)
                controller = self.controllers.pop(kind)
                controller.close()
                state = controller._runner._state
                self._pending_workers = [item for item in self._pending_workers if item.pending]
                if state.pending:
                    self._pending_workers.append(state)
                window.deleteLater()
                controller.deleteLater()

    def _close_descendants(self, owner):
        for kind, parent in tuple(self._owners.items()):
            if parent is owner:
                child=self.windows.get(kind)
                if child is not None and child.isVisible():child.close()

    def close(self, *, wait=False):
        if not self._closing:
            self._closing=True
            for window in tuple(self.windows.values()):
                if window.isVisible():window.close()
        for controller in self.controllers.values():controller.close(wait=wait)
        for state in self._pending_workers:state.close(wait=wait)
        self._pending_workers=[state for state in self._pending_workers if state.pending]
        if wait:
            for window in self.windows.values():window.deleteLater()
        if self._workspace:self._workspace.close(wait=wait)


def create_roles_runtime(context, *, output_dir=None, data_mode='外部传入上下文', model_root=None):
    if QGuiApplication.instance() is None:
        raise RuntimeError('QGuiApplication must exist before creating the QML runtime')
    return RolesRuntime(context,output_dir=output_dir,data_mode=data_mode,model_root=model_root)


def run_roles_qt(context, *, output_dir=None, data_mode='外部传入上下文', model_root=None):
    application=QGuiApplication.instance() or QGuiApplication(sys.argv)
    application.setApplicationName('InfraPilot')
    runtime=create_roles_runtime(context,output_dir=output_dir,data_mode=data_mode,model_root=model_root)
    application.aboutToQuit.connect(runtime.close)
    try:return application.exec()
    finally:
        runtime.close(wait=True)
        runtime.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
