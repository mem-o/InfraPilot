import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "components"

ScaleWindow {
    id: root
    objectName: "cableForceWindow"
    baseWidth: 1380; baseHeight: 920
    minimumWidth: 1140; minimumHeight: 800
    title: "工程师 - 索力识别"
    color: "#EEF6FF"
    onZoomChanged: if (controller) controller.setZoom(zoom)
    Component.onCompleted: controller.refreshChart()
    Shortcut { sequence: "Escape"; onActivated: root.controller.cancelAnalysis() }
    ScrollView {
        id: scroll
        anchors.fill: parent; clip: true
        contentWidth: Math.max(availableWidth, 1100 * root.zoom)
        contentHeight: Math.max(availableHeight, 740 * root.zoom)
        Item {
            width: scroll.contentWidth; height: scroll.contentHeight
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 24; spacing: 14
                Item {
                    Layout.fillWidth: true; Layout.preferredHeight: 88 * root.zoom
                    ColumnLayout {
                        anchors.left: parent.left; anchors.top: parent.top; spacing: 6
                        Label { text: "工程师 - 索力识别"; font.pixelSize: 41 * root.zoom; font.bold: true; color: "#102033" }
                        Label { text: "视频点选、轨迹跟踪、分解与频谱分析统一展示。"; font.pixelSize: 16 * root.zoom; color: "#5F7390" }
                    }
                    Button {
                        objectName: "cableReturnButton"
                        anchors.right: parent.right; anchors.top: parent.top; anchors.topMargin: 20
                        width: 120 * root.zoom; height: 54 * root.zoom
                        text: "返回上一页"; font.pixelSize: 17 * root.zoom; font.bold: true
                        palette.buttonText: "#356491"
                        background: Rectangle { color: "#FFFFFF"; border.color: "#D6E6F8" }
                        onClicked: root.close()
                    }
                }
                Rectangle {
                    objectName: "cableChartPanel"
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredHeight: 460 * root.zoom; Layout.minimumHeight: 240 * root.zoom
                    color: "#FFFFFF"; border.color: "#D6E6F8"
                    Rectangle { width: parent.width; height: 4; color: "#87B9FF" }
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 14 * root.zoom; spacing: 10 * root.zoom
                        Label { text: "分解频谱分析图"; font.pixelSize: 20 * root.zoom; font.bold: true; color: "#102033" }
                        Item {
                            id: spectrumViewport
                            Layout.fillWidth: true; Layout.fillHeight: true
                            onWidthChanged: chartResize.restart()
                            onHeightChanged: chartResize.restart()
                            Timer { id: chartResize; interval: 40; running: true; onTriggered: root.controller.resizeChart(spectrumViewport.width, spectrumViewport.height) }
                            Image { objectName: "cableSpectrumImage"; anchors.fill: parent; source: root.controller.chartUrl; cache: false; fillMode: Image.PreserveAspectFit }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredHeight: 330 * root.zoom
                    Layout.minimumHeight: 330 * root.zoom; spacing: 20 * root.zoom
                    Rectangle {
                        objectName: "cableParamsPanel"
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 400 * root.zoom; Layout.minimumWidth: 330 * root.zoom
                        color: "#FFFFFF"; border.color: "#D6E6F8"
                        Rectangle { width: parent.width; height: 4; color: "#FFC77F" }
                        ColumnLayout {
                            anchors.fill: parent; anchors.margins: 16; spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: "参数设置"; font.pixelSize: 20 * root.zoom; font.bold: true; color: "#102033" }
                                Item { Layout.fillWidth: true }
                                Label { text: root.controller.statusText; font.pixelSize: 13 * root.zoom; font.bold: true; color: "#256DFF"; padding: 4 * root.zoom; background: Rectangle { color: "#E9F4FF" } }
                            }
                            GridLayout {
                                Layout.fillWidth: true; columns: 2; columnSpacing: 10; rowSpacing: 6
                                Label { text: "块大小"; font.pixelSize: 15 * root.zoom; font.bold: true; color: "#102033" }
                                TextField { id: blockSize; Layout.preferredHeight: 28 * root.zoom; implicitHeight: 28 * root.zoom; padding: 4 * root.zoom; objectName: "blockSizeField"; Layout.fillWidth: true; text: "91"; font.pixelSize: 15 * root.zoom; enabled: !root.controller.busy; selectByMouse: true; background: Rectangle { color: "#F7FBFF"; border.color: "#D6E6F8" } }
                                Label { text: "最大双向误差"; font.pixelSize: 15 * root.zoom; font.bold: true; color: "#102033" }
                                TextField { id: maxError; Layout.preferredHeight: 28 * root.zoom; implicitHeight: 28 * root.zoom; padding: 4 * root.zoom; objectName: "maxErrorField"; Layout.fillWidth: true; text: "3"; font.pixelSize: 15 * root.zoom; enabled: !root.controller.busy; selectByMouse: true; background: Rectangle { color: "#F7FBFF"; border.color: "#D6E6F8" } }
                                Label { text: "采样频率（次/秒）"; font.pixelSize: 15 * root.zoom; font.bold: true; color: "#102033" }
                                TextField { id: sampleRate; Layout.preferredHeight: 28 * root.zoom; implicitHeight: 28 * root.zoom; padding: 4 * root.zoom; objectName: "sampleRateField"; Layout.fillWidth: true; text: "30"; font.pixelSize: 15 * root.zoom; enabled: !root.controller.busy; selectByMouse: true; background: Rectangle { color: "#F7FBFF"; border.color: "#D6E6F8" } }
                                Label { text: "视频帧率（帧/秒）"; font.pixelSize: 15 * root.zoom; font.bold: true; color: "#102033" }
                                TextField { id: videoFps; Layout.preferredHeight: 28 * root.zoom; implicitHeight: 28 * root.zoom; padding: 4 * root.zoom; objectName: "videoFpsField"; Layout.fillWidth: true; text: "30"; font.pixelSize: 15 * root.zoom; enabled: !root.controller.busy; selectByMouse: true; background: Rectangle { color: "#F7FBFF"; border.color: "#D6E6F8" } }
                            }
                            RowLayout {
                                Layout.fillWidth: true; spacing: 16 * root.zoom
                                Button { objectName: "selectVideoButton"; Layout.fillWidth: true; Layout.preferredHeight: 54 * root.zoom; text: root.controller.busy ? "处理中..." : "选择视频"; enabled: !root.controller.busy; font.pixelSize: 16 * root.zoom; font.bold: true; palette.buttonText: "#FFFFFF"; background: Rectangle { color: "#3A86FF"; opacity: parent.enabled ? 1 : .55 } onClicked: videoDialog.open() }
                                Button { objectName: "startCableAnalysisButton"; Layout.fillWidth: true; Layout.preferredHeight: 54 * root.zoom; text: root.controller.busy ? "分析中..." : "开始分析"; enabled: !root.controller.busy; font.pixelSize: 16 * root.zoom; font.bold: true; palette.buttonText: "#1FA97A"; background: Rectangle { color: "#E8F8F0"; border.color: "#1FA97A"; opacity: parent.enabled ? 1 : .55 } onClicked: root.controller.startAnalysis(blockSize.text, maxError.text, sampleRate.text, videoFps.text) }
                            }
                            Label { Layout.fillWidth: true; text: root.controller.progressText; color: "#5F7390"; font.pixelSize: 13 * root.zoom }
                            ProgressBar { objectName: "cableProgressBar"; Layout.fillWidth: true; Layout.preferredHeight: 18 * root.zoom; from: 0; to: 100; value: root.controller.progress }
                        }
                    }
                    Rectangle {
                        objectName: "cableResultPanel"
                        Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 800 * root.zoom; Layout.minimumWidth: 500 * root.zoom
                        color: "#FFFFFF"; border.color: "#D6E6F8"
                        Rectangle { width: parent.width; height: 4; color: "#7DD8B7" }
                        ColumnLayout {
                            anchors.fill: parent; anchors.margins: 16 * root.zoom; spacing: 12 * root.zoom
                            Label { text: "结果分析"; font.pixelSize: 20 * root.zoom; font.bold: true; color: "#102033" }
                            ScrollView {
                                Layout.fillWidth: true; Layout.fillHeight: true
                                TextArea { objectName: "cableResultLog"; text: root.controller.resultText; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap; font.family: "Noto Sans Mono CJK SC"; font.pixelSize: 15 * root.zoom; color: "#102033"; background: Rectangle { color: "#F7FBFF"; border.color: "#D6E6F8" } }
                            }
                        }
                    }
                }
            }
            DropArea { objectName: "videoDropArea"; anchors.fill: parent; enabled: !root.controller.busy; onDropped: function(drop) { root.controller.dropFiles(drop.urls); drop.acceptProposedAction() } }
        }
    }
    FileDialog { id: videoDialog; title: "选择视频"; nameFilters: ["视频文件 (*.mp4 *.avi *.mov *.mkv)", "所有文件 (*)"]; onAccepted: { root.controller.selectFile(selectedFile.toString()); root.focusWindow() } onRejected: root.focusWindow() }
}
