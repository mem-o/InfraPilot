import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Templates as T
import 'components'
ScaleWindow {
    id: root
    objectName: 'aiSettingsWindow'
    title: 'DeepSeek 设置'
    baseWidth: 640; baseHeight: 440
    property int fixedWindowWidth: Math.max(560, initialWidth)
    property int fixedWindowHeight: Math.max(440, initialHeight)
    minimumWidth: fixedWindowWidth; minimumHeight: fixedWindowHeight
    Component.onCompleted: { fixedWindowWidth = width; fixedWindowHeight = height }
    // The old settings window is fixed-size. Overflow remains scrollable when
    // the user increases the original manual zoom controls.
    maximumWidth: fixedWindowWidth; maximumHeight: fixedWindowHeight
    ScrollView {
        id: page
        objectName: 'pageScroll'
        anchors.fill: parent
        padding: 22
        clip: true
        Flickable {
            id: viewport
            contentWidth: width
            contentHeight: Math.max(height, body.implicitHeight)
        Rectangle {
            id: body
            width: viewport.width
            height: viewport.contentHeight
            implicitHeight: form.implicitHeight + 36
            color: '#FFFFFF'; border.color: '#D6E6F8'
            ColumnLayout {
                id: form
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.leftMargin: 21; anchors.rightMargin: 21
                anchors.topMargin: 19
                spacing: 0
                AILegacyLabel { text: 'DeepSeek 连接设置'; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pointSize: Math.max(19, Math.round(22 * root.zoom)); font.bold: true; color: '#102033'; Layout.bottomMargin: 12 }
                AILegacyLabel { text: 'API 密钥（仅当前会话；本预览入口不读取环境变量中的密钥）'; Layout.fillWidth: true; wrapMode: Text.Wrap; color: '#5F7390'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
                TextField {
                    id: keyInput; objectName: 'apiKeyInput'
                    implicitHeight: keyMetrics.lineHeight + 18
                    AILegacyMetrics { id: keyMetrics; font: keyInput.font }
                    Layout.fillWidth: true; Layout.topMargin: 5; Layout.bottomMargin: 14
                    text: root.controller.apiKey; echoMode: TextInput.Password
                    selectByMouse: true; font.pointSize: Math.max(11, Math.round(12 * root.zoom))
                    padding: 7; leftPadding: 2; rightPadding: 2
                    background: Rectangle { objectName: 'apiKeyBackground'; color: '#F7FBFF'; border.color: '#D6E6F8'; border.width: 1 }
                    inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                    enabled: !root.controller.busy
                }
                AILegacyLabel { text: '模型（可输入其他模型名称）'; Layout.fillWidth: true; color: '#5F7390'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
                ComboBox {
                    id: modelInput; objectName: 'modelInput'
                    implicitHeight: modelMetrics.lineHeight + 14
                    AILegacyMetrics { id: modelMetrics; font: modelInput.font }
                    Layout.fillWidth: true; Layout.topMargin: 5; Layout.bottomMargin: 14
                    leftPadding: 2; rightPadding: 16
                    background: Rectangle { color: '#FFFFFF'; border.color: '#9A9A9A'; border.width: 1 }
                    // The default editable ComboBox adds a second padded,
                    // opaque field. Keep the original two-pixel text inset
                    // and let the outer rectangle draw the complete border.
                    contentItem: T.TextField {
                        objectName: 'modelEditor'
                        padding: 0
                        // ttk's captured editor baseline sits four pixels
                        // above a geometrically centred Qt text line.
                        bottomPadding: 8
                        text: modelInput.editable ? modelInput.editText : modelInput.displayText
                        font: modelInput.font
                        enabled: modelInput.editable
                        autoScroll: modelInput.editable
                        readOnly: modelInput.down
                        inputMethodHints: modelInput.inputMethodHints
                        validator: modelInput.validator
                        selectByMouse: modelInput.selectTextByMouse
                        color: modelInput.palette.text
                        selectionColor: modelInput.palette.highlight
                        selectedTextColor: modelInput.palette.highlightedText
                        verticalAlignment: Text.AlignVCenter
                        background: null
                    }
                    indicator: Rectangle {
                        x: modelInput.width - width - 1; y: 1; width: 13; height: modelInput.height - 2
                        color: '#D9D9D9'
                        Text { anchors.centerIn: parent; text: '▾'; color: '#102033'; font.pixelSize: 10 }
                    }
                    editable: true; model: ['deepseek-flash', 'deepseek-v4-pro']
                    editText: root.controller.model; font.pointSize: Math.max(11, Math.round(12 * root.zoom))
                    enabled: !root.controller.busy
                }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    AIActionButton { objectName: 'applyAISettings'; text: '应用设置'; zoom: root.zoom; enabled: !root.controller.busy; onClicked: root.controller.applySettings(keyInput.text, modelInput.editText) }
                    AIActionButton { objectName: 'testAIConnection'; text: '测试连接'; soft: true; zoom: root.zoom; enabled: !root.controller.busy; onClicked: root.controller.testConnection(keyInput.text, modelInput.editText) }
                    AIActionButton { objectName: 'cancelAIConnection'; visible: root.controller.busy; text: '取消'; soft: true; zoom: root.zoom; onClicked: root.controller.cancel() }
                }
                AILegacyLabel { objectName: 'aiSettingsStatus'; text: root.controller.statusText; Layout.fillWidth: true; Layout.topMargin: 16; wrapMode: Text.Wrap; color: '#5F7390'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
            }
        }
    }
    }
}
