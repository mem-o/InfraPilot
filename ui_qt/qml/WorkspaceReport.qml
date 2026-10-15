import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    spacing: 12
    Label { text: "图表与本地报告"; font.pixelSize: 23; font.bold: true; color: "#173648" }
    Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: "使用当前查询的完整、不可变数据集；表格预览不会限制图表与统计。输出为受控目录中的 PNG、Markdown 与纯文本。"; color: "#637684" }
    Label { Layout.fillWidth: true; elide: Text.ElideMiddle; text: "证据：" + workspaceController.datasetId + "\n完整查询哈希：" + workspaceController.snapshotHash; color: "#146e62"; font.pixelSize: 12 }
    RowLayout {
        Layout.fillWidth: true
        Button { objectName: "generateReportButton"; text: "生成图表 + MD / TXT 报告"; enabled: !workspaceController.operationBusy && !workspaceController.busy && workspaceController.totalCount > 0; onClicked: workspaceController.generateReport() }
        Button { objectName: "cancelReportButton"; text: "取消当前处理"; enabled: workspaceController.operationBusy; onClicked: workspaceController.cancelOperation() }
        Item { Layout.fillWidth: true }
    }
    // Each view owns the remaining height. Long evidence paths cannot consume
    // the text viewport, and the chart never competes with report reading space.
    TabBar {
        id: reportTabs
        Layout.fillWidth: true
        TabButton { objectName: "reportTextTab"; text: "报告正文" }
        TabButton { objectName: "reportChartTab"; text: "统计图表" }
        TabButton { objectName: "reportFilesTab"; text: "工件与路径（" + workspaceController.artifacts.length + "）" }
    }
    StackLayout {
        Layout.fillWidth: true; Layout.fillHeight: true
        currentIndex: reportTabs.currentIndex
        WorkspaceText { objectName: "reportTextReader"; text: workspaceController.reportText; placeholderText: "生成后显示实际 TXT 证据报告。" }
        Image {
            objectName: "reportChart"
            fillMode: Image.PreserveAspectFit
            source: {
                for (var i=0; i<workspaceController.artifacts.length; ++i)
                    if (workspaceController.artifacts[i].kind === "chart") return workspaceController.artifacts[i].url
                return ""
            }
        }
        ScrollView {
            id: artifactScroll
            objectName: "reportArtifactScroll"
            clip: true
            contentWidth: availableWidth
            contentHeight: artifactList.implicitHeight
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ColumnLayout {
                id: artifactList
                objectName: "reportArtifactContent"
                width: artifactScroll.availableWidth
                spacing: 16
                Repeater {
                    model: workspaceController.artifacts
                    RowLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 12
                        Label { Layout.fillWidth: true; Layout.minimumWidth: 0; wrapMode: Text.WrapAnywhere; font.pixelSize: 11; color: "#637684"; text: modelData.kind + " · " + modelData.id + "\n" + modelData.local_file + "\nSHA-256 " + modelData.file_hash }
                        Button { objectName: "openReportArtifact-" + modelData.id; text: "校验并打开"; enabled: !workspaceController.operationBusy; onClicked: workspaceController.openArtifact(modelData.id) }
                    }
                }
                Label { visible: workspaceController.artifacts.length === 0; text: "生成后显示已登记工件、完整本地路径与哈希。"; color: "#637684" }
            }
        }
    }
}
