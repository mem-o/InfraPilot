import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "components"

ScaleWindow {
    id: root
    objectName: "detectorWindow"
    baseWidth: 1100; baseHeight: 760
    minimumWidth: 900; minimumHeight: 680
    title: controller && controller.scene === "road" ? "智慧工程 - 道路病害识别系统" : "工程师 - 智能桥梁病害识别系统"
    color: "#EEF6FF"
    onZoomChanged: if (controller) controller.setZoom(zoom)
    readonly property bool road: controller && controller.scene === "road"
    readonly property string sceneName: road ? "道路" : "桥梁"
    readonly property color accent: road ? "#1FA97A" : "#FF9F43"

    component ActionButton: Button {
        property color tone: "#3A86FF"
        property bool soft: false
        Layout.fillWidth: true; Layout.preferredHeight: 54 * root.zoom
        font.pixelSize: 17 * root.zoom; font.bold: true
        palette.buttonText: soft ? (root.road ? "#178663" : "#D77A18") : "#FFFFFF"
        background: Rectangle { color: parent.down ? "#D8F4FF" : (parent.soft ? (root.road ? "#E9FAF6" : "#FFF4E8") : parent.tone); border.color: parent.soft ? (root.road ? "#B2E6D4" : "#FFD2AA") : parent.tone; opacity: parent.enabled ? 1 : .55 }
    }
    ScrollView {
        id: scroll
        anchors.fill: parent; clip: true
        contentWidth: Math.max(availableWidth, 860 * root.zoom)
        contentHeight: Math.max(availableHeight, 650 * root.zoom)
        Item {
            width: scroll.contentWidth; height: scroll.contentHeight
            RowLayout {
                anchors.fill: parent; anchors.margins: 24; spacing: 24
                Rectangle {
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 4
                    color: "#FFFFFF"; border.color: "#D6E6F8"
                    Rectangle { width: parent.width; height: 4; color: root.road ? "#7ED1B1" : "#FFBF73" }
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 20; anchors.topMargin: 28; spacing: 12
                        Label { Layout.fillWidth: true; text: root.sceneName + "病害识别"; color: "#102033"; font.pixelSize: 41 * root.zoom; font.bold: true }
                        Item {
                            Layout.fillWidth: true; Layout.preferredHeight: intro.implicitHeight
                            Label { id: intro; width: Math.max(260, root.width * .16); text: root.road ? "导入道路巡检图像后，执行裂缝、坑槽、破损与修补痕迹识别。" : "导入桥梁现场照片后，调用识别模型对裂缝、锈蚀与掉块进行自动定位。"; color: "#5F7390"; font.pixelSize: 16 * root.zoom; wrapMode: Text.Wrap }
                        }
                        ActionButton { objectName: "importImageButton"; text: "导入" + root.sceneName + "图像"; Layout.topMargin: root.road ? 13 : 14; onClicked: fileDialog.open() }
                        ActionButton { objectName: "runDetectionButton"; text: root.controller.busy ? "识别中..." : (root.road ? "开始道路识别" : "开始智能识别"); tone: root.accent; soft: true; enabled: !root.controller.busy; onClicked: root.controller.runDetection() }
                        Rectangle {
                            Layout.preferredWidth: statusLabel.implicitWidth + 24 * root.zoom; Layout.preferredHeight: 32 * root.zoom
                            color: "#E9F4FF"; border.color: "#B8D5F2"
                            Label { id: statusLabel; anchors.centerIn: parent; text: root.controller.statusText; color: "#256DFF"; font.pixelSize: 13 * root.zoom; font.bold: true }
                        }
                        Rectangle {
                            Layout.fillWidth: true; Layout.fillHeight: true; Layout.topMargin: 12
                            color: "#F7FBFF"; border.color: "#B8D5F2"
                            Label { anchors.fill: parent; anchors.margins: 16 * root.zoom; text: root.controller.paramsText; color: "#5F7390"; font.pixelSize: 16 * root.zoom; wrapMode: Text.Wrap }
                        }
                        Button { Layout.fillWidth: true; Layout.preferredHeight: 54 * root.zoom; text: "返回上一页"; font.pixelSize: 17 * root.zoom; font.bold: true; palette.buttonText: "#356491"; background: Rectangle { color: "#FFFFFF"; border.color: "#D6E6F8" } onClicked: root.close() }
                    }
                }
                Rectangle {
                    id: viewPanel
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 5
                    color: "#FFFFFF"; border.color: dropArea.containsDrag ? "#3A86FF" : "#D6E6F8"
                    Rectangle { width: parent.width; height: 4; color: "#4FD1FF" }
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 14 * root.zoom; spacing: 10 * root.zoom
                        Label { text: root.road ? "道路病害分析视窗" : "桥梁识别视窗"; color: "#102033"; font.pixelSize: 20 * root.zoom; font.bold: true; Layout.margins: 4 * root.zoom }
                        Item {
                            id: detectorViewport
                            Layout.fillWidth: true; Layout.fillHeight: true
                            onWidthChanged: chartResize.restart()
                            onHeightChanged: chartResize.restart()
                            Timer { id: chartResize; interval: 40; running: true; onTriggered: root.controller.resizeChart(detectorViewport.width, detectorViewport.height) }
                            Image { anchors.fill: parent; source: root.controller.chartUrl; cache: false; fillMode: Image.PreserveAspectFit }
                            Label { anchors.centerIn: parent; visible: !root.controller.chartUrl; text: "请拖拽" + root.sceneName + "图像到此处\n或点击左侧按钮导入"; horizontalAlignment: Text.AlignHCenter; color: "#5F7390"; font.pixelSize: 16 * root.zoom }
                            DropArea { id: dropArea; objectName: "imageDropArea"; anchors.fill: parent; onDropped: function(drop) { root.controller.dropFiles(drop.urls); drop.acceptProposedAction() } }
                        }
                    }
                }
            }
        }
    }
    FileDialog { id: fileDialog; title: root.road ? "选择道路检测照片" : "选择桥梁照片"; nameFilters: ["图像文件 (*.jpg *.png *.jpeg *.bmp)"]; onAccepted: { root.controller.selectFile(selectedFile.toString()); root.focusWindow() } onRejected: root.focusWindow() }
}
