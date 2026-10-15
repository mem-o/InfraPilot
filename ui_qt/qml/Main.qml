import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

ApplicationWindow {
    id: window
    objectName: "infrapilotWorkspace"
    width: 1280; height: 860
    minimumWidth: 1000; minimumHeight: 700
    visible: true
    title: "InfraPilot · v0.2 工作区"
    color: "#f3f6f8"
    font.family: "Noto Sans CJK SC"; font.pixelSize: 14
    Shortcut { sequence: "Ctrl+Q"; onActivated: window.close() }
    onClosing: workspaceController.close()
    Component.onCompleted: workspaceController.initialize()
    header: Rectangle {
        height: 78; color: "#122b3d"
        RowLayout {
            anchors.fill: parent; anchors.margins: 20; spacing: 16
            Rectangle { width: 6; height: 36; radius: 3; color: "#5dd8c3" }
            ColumnLayout {
                Label { text: "InfraPilot"; color: "white"; font.pixelSize: 24; font.bold: true }
                Label { text: "数据 · 助手 · 可追溯证据"; color: "#b9cbd5"; font.pixelSize: 12 }
            }
            Item { Layout.fillWidth: true }
            Label { text: "v0.2 · 本地工作区"; color: "#d4ebe8" }
            Button { objectName: "workspaceSettingsButton"; text: "DeepSeek 设置"; onClicked: workspaceController.openSettings() }
        }
    }
    RowLayout {
        anchors.fill: parent; anchors.margins: 18; spacing: 18
        Panel {
            Layout.preferredWidth: 162; Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 12; spacing: 9
                Repeater {
                    model: ["资产与来源", "助手与会话", "导入 / 确认", "图表与报告", "本地知识", "地图与轨迹", "资产详情"]
                    Button { required property string modelData; required property int index; Layout.fillWidth: true; text: modelData; checkable: true; checked: pages.currentIndex === index; onClicked: pages.currentIndex = index }
                }
                Item { Layout.fillHeight: true }
                Label { text: "正式写入需要本次人工确认。\n\n模拟、真实、预测来源始终区分。"; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#637684"; font.pixelSize: 12 }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 10
            StackLayout {
                id: pages
                objectName: "workspacePages"
                Layout.fillWidth: true; Layout.fillHeight: true
                WorkspaceAssets {}
                WorkspaceAssistant { onShowApproval: pages.currentIndex = 2 }
                WorkspaceImport {}
                WorkspaceReport {}
                WorkspaceKnowledge {}
                WorkspaceMap {}
                WorkspaceDetails {}
            }
            Label { visible: workspaceController.operationError.length > 0; text: workspaceController.operationError; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#a14c35"; font.pixelSize: 12 }
            RowLayout {
                visible: workspaceController.operationBusy
                BusyIndicator { running: workspaceController.operationBusy; Layout.preferredWidth: 24; Layout.preferredHeight: 24 }
                Label { text: "后台处理中，界面可继续响应。"; color: "#637684" }
                Item { Layout.fillWidth: true }
            }
        }
    }
    Connections {
        target: workspaceController
        function onAssetSelected(assetId) { pages.currentIndex = 6 }
    }
}
