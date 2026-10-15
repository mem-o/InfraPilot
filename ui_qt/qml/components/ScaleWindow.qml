import QtQuick
import QtQuick.Controls
import QtQuick.Window
ApplicationWindow {
    id: root
    property var controller: null
    property var ownerWindow: null
    property bool disposeController: true
    property real baseWidth: 1200
    property real baseHeight: 820
    property real manualZoom: 1.0
    readonly property real zoom: Math.max(0.85, Math.min(2.0, Math.min(Math.max(width,baseWidth)/baseWidth, Math.max(height,baseHeight)/baseHeight)*manualZoom))
    // Keep the legacy initial screen fit; do not bind the live dimensions back
    // to baseWidth/baseHeight when a native file chooser restores its parent.
    readonly property int initialWidth: Math.min(Math.floor(Screen.width*0.92),Math.floor(baseWidth*1.48))
    readonly property int initialHeight: Math.min(Math.floor(Screen.height*0.90),Math.floor(baseHeight*1.48))
    width: Math.max(minimumWidth,initialWidth); height: Math.max(minimumHeight,initialHeight)
    // Initial placement uses the initial effective size, never live dimensions:
    // resizing by hand should keep the top-left corner where the user left it.
    x: Math.max(24,Math.floor((Screen.width-Math.max(minimumWidth,initialWidth))/2))
    y: Math.max(24,Math.floor((Screen.height-Math.max(minimumHeight,initialHeight))/3))
    Component.onCompleted: {
        // Native/C++ resize and move operations leave QML bindings installed.
        // Snapshot once so screen/initial-size changes cannot undo user geometry.
        const startWidth = width, startHeight = height, startX = x, startY = y
        width = startWidth; height = startHeight
        x = startX; y = startY
    }
    visible: true
    color: '#EEF6FF'
    font.family: 'Noto Sans CJK SC'
    font.pointSize: 12 * zoom
    palette.window: '#EEF6FF'; palette.windowText: '#102033'; palette.text: '#102033'
    palette.base: '#FFFFFF'; palette.button: '#FFFFFF'; palette.highlight: '#3A86FF'
    function focusWindow() {
        // show() also restores the normal window state. A chooser's visible
        // parent must keep its maximized state and the desktop's actual geometry.
        if (!visible) show()
        raise(); requestActivate()
    }
    function changeZoom(delta) { manualZoom = Math.max(0.85,Math.min(2.0,manualZoom+delta)) }
    Shortcut { sequences: ['Ctrl++','Ctrl+=']; context: Qt.WindowShortcut; enabled:root.activeFocusItem !== null; onActivated: root.changeZoom(0.1) }
    Shortcut { sequence: 'Ctrl+-'; context: Qt.WindowShortcut; enabled:root.activeFocusItem !== null; onActivated: root.changeZoom(-0.1) }
    Shortcut { sequence: 'Ctrl+0'; context: Qt.WindowShortcut; enabled:root.activeFocusItem !== null; onActivated: root.manualZoom=1 }
    Shortcut { sequence: 'Ctrl+Q'; context: Qt.WindowShortcut; enabled:root.activeFocusItem !== null; onActivated: root.close() }
    WheelHandler { target: null; acceptedModifiers: Qt.ControlModifier; onWheel: function(event) { root.changeZoom(event.angleDelta.y>0?0.1:-0.1); event.accepted=true } }
    onClosing: {
        if (controller && disposeController) controller.close()
        if (ownerWindow && ownerWindow.visible) { ownerWindow.raise(); ownerWindow.requestActivate() }
    }
    Dialog {
        id: message; modal: true; title: ''; anchors.centerIn: parent
        width: Math.min(root.width-48,650*root.zoom); standardButtons: Dialog.Ok
        property string bodyText: ''
        contentItem: Label { text: message.bodyText; wrapMode: Text.Wrap; font.pointSize: 12*root.zoom }
    }
    Connections { target: root.controller; ignoreUnknownSignals: true
        function onMessageRaised(title,text) { message.title=title; message.bodyText=text; message.open() }
        function onNotice(title,text) { message.title=title; message.bodyText=text; message.open() }
    }
}
