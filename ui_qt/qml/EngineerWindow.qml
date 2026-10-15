import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

ScaleWindow {
    id: root
    objectName: "engineerWindow"
    baseWidth: 1080; baseHeight: 760
    minimumWidth: 940; minimumHeight: 680
    title: "工程师分析平台"
    color: "#EEF6FF"
    property real minimumModuleHeight: 220
    function measuredModuleHeight() {
        var result = 0
        for (var index = 0; index < moduleRepeater.count; ++index) {
            var card = moduleRepeater.itemAt(index)
            if (card) result = Math.max(result, card.implicitHeight)
        }
        return result
    }
    Component.onCompleted: minimumModuleHeight = Qt.binding(measuredModuleHeight)

    ScrollView {
        id: scroll
        anchors.fill: parent
        clip: true
        contentWidth: Math.max(availableWidth, 900 * root.zoom)
        // Independent natural metrics break the layout-height/scroll-height
        // cycle. Include outer margins, hero, section gaps, 2x2 cards and footer.
        contentHeight: Math.max(availableHeight, 42 + 142 * root.zoom + 28 * root.zoom +
                                33 + 2 * root.minimumModuleHeight + 24 +
                                Math.max(80, 54 * root.zoom + 20))
        Item {
            id: pageContent
            objectName: "engineerPageContent"
            width: scroll.contentWidth
            height: scroll.contentHeight
            ColumnLayout {
                id: pageLayout
                anchors.fill: parent; anchors.margins: 24; anchors.bottomMargin: 18
                spacing: 14 * root.zoom
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 142 * root.zoom
                    color: "#FFFFFF"; border.color: "#D6E6F8"
                    Rectangle { anchors.top: parent.top; width: parent.width; height: 4; color: "#4FD1FF" }
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 20 * root.zoom; spacing: 8 * root.zoom
                        Label { text: "工程师分析平台"; color: "#102033"; font.pixelSize: 41 * root.zoom; font.bold: true }
                        Label { Layout.fillWidth: true; text: "面向桥梁、隧道、索力与道路场景的统一分析入口，集成识别、诊断与结果查看能力。"; color: "#5F7390"; font.pixelSize: 15 * root.zoom; wrapMode: Text.Wrap }
                    }
                }
                GridLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    Layout.minimumHeight: 2 * root.minimumModuleHeight + rowSpacing
                    uniformCellHeights: true
                    Layout.leftMargin: 10; Layout.rightMargin: 10; Layout.topMargin: 12; Layout.bottomMargin: 21
                    columns: 2; rowSpacing: 24; columnSpacing: 20
                    Repeater {
                        id: moduleRepeater
                        model: [
                            {kind: "bridge", title: "桥梁识别", description: "桥梁裂缝、锈蚀、掉块识别与结果可视化。", accent: "#FF9F43"},
                            {kind: "tunnel", title: "隧道识别", description: "当前单机版未接入隧道识别能力。", accent: "#5F7390"},
                            {kind: "cable", title: "索力识别", description: "视频点选、分解与频谱分析一体化页面。", accent: "#3A86FF"},
                            {kind: "road", title: "道路识别", description: "道路裂缝、坑槽与破损检测的统一分析工作区。", accent: "#1FA97A"}
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true; Layout.fillHeight: true
                            implicitHeight: moduleTitle.implicitHeight + moduleDescription.implicitHeight + 54 * root.zoom + 66
                            Layout.minimumHeight: implicitHeight
                            Layout.preferredWidth: 1; Layout.preferredHeight: implicitHeight
                            color: "#FFFFFF"; border.color: "#D6E6F8"
                            Rectangle { width: parent.width; height: 4; color: modelData.kind === "bridge" ? "#FFBF73" : modelData.kind === "tunnel" ? "#AFC7E4" : modelData.kind === "cable" ? "#87B9FF" : "#7ED1B1" }
                            ColumnLayout {
                                id: cardContents
                                anchors.fill: parent; anchors.margins: 18; anchors.topMargin: 24; spacing: 12
                                Label { id: moduleTitle; text: modelData.title; color: "#102033"; font.pixelSize: 29 * root.zoom; font.bold: true }
                                Item {
                                    Layout.fillWidth: true; Layout.fillHeight: true
                                    implicitHeight: moduleDescription.implicitHeight
                                    Layout.minimumHeight: implicitHeight
                                    Label { id: moduleDescription; width: Math.max(260, root.width * .24); text: modelData.description; color: "#5F7390"; font.pixelSize: 16 * root.zoom; wrapMode: Text.Wrap }
                                }
                                Button {
                                    objectName: modelData.kind + "ModuleButton"
                                    Layout.fillWidth: true; Layout.preferredHeight: 54 * root.zoom
                                    text: "进入模块"; font.pixelSize: 17 * root.zoom; font.bold: true
                                    palette.buttonText: modelData.kind === "tunnel" ? "#3B618A" : "#FFFFFF"
                                    background: Rectangle { color: parent.down ? Qt.darker(modelData.accent, 1.1) : (modelData.kind === "tunnel" ? "#F3F8FE" : modelData.accent); border.color: modelData.kind === "tunnel" ? "#C7DFF9" : modelData.accent }
                                    onClicked: root.controller.openModule(modelData.kind)
                                }
                            }
                        }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(80, engineerReturn.height + 20)
                    Layout.preferredHeight: Math.max(80, engineerReturn.height + 20)
                    color: "#F5FAFF"; border.color: "#B8D5F2"
                    Button { id: engineerReturn; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.rightMargin: 14; width: 128 * root.zoom; height: 54 * root.zoom; text: "返回主界面"; font.pixelSize: 17 * root.zoom; font.bold: true; palette.buttonText: "#356491"; background: Rectangle { color: "#FFFFFF"; border.color: "#D6E6F8" } onClicked: root.close() }
                }
            }
        }
    }
}
