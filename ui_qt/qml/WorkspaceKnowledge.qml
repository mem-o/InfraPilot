import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ColumnLayout {
    spacing: 10
    RowLayout {
        Layout.fillWidth: true
        Label { text: "本地知识与检索模式"; font.pixelSize: 23; font.bold: true; color: "#173648" }
        Item { Layout.fillWidth: true }
        Label {
            objectName: "localModelSummary"
            text: "模型文件：" + ({not_configured:"未配置", files_verified:"已校验", partial:"部分可用", unavailable:"不可用"}[workspaceController.localModelStatus.status] || "未检查")
            color: "#637684"; font.pixelSize: 12
        }
        Button { objectName: "checkLocalModelsButton"; text: "检查模型文件"; implicitHeight: 32; enabled: !workspaceController.operationBusy; onClicked: workspaceController.checkLocalModels() }
        Button { text: "模型详情"; implicitHeight: 32; enabled: !!workspaceController.localModelStatus.status; onClicked: modelDetails.open() }
    }
    Label { text: "知识文件与来源元数据单独选择。真实规范需已核验来源/版本/页码；模拟材料保持 is_fixture 标记。"; color: "#637684"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: knowledgePath; Layout.fillWidth: true; placeholderText: "TXT / MD / PDF / 核验节选 JSON" }
        Button { text: "选择知识"; onClicked: knowledgeFile.open() }
    }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: metadataPath; Layout.fillWidth: true; placeholderText: "元数据 JSON（来源、版本、核验和适用条件）" }
        Button { text: "选择元数据"; onClicked: metadataFile.open() }
        Button { text: "导入本地索引"; enabled: !workspaceController.operationBusy && knowledgePath.text.length > 0 && metadataPath.text.length > 0; onClicked: workspaceController.importKnowledge(knowledgePath.text, metadataPath.text) }
    }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: knowledgeQuery; objectName: "knowledgeQuery"; Layout.fillWidth: true; placeholderText: "输入短问题或条文关键词" }
        Button { objectName: "knowledgeSearchButton"; text: "检索"; enabled: !workspaceController.operationBusy && knowledgeQuery.text.trim().length > 0; onClicked: workspaceController.searchKnowledge(knowledgeQuery.text, filters.text) }
    }
    TextField { id: filters; Layout.fillWidth: true; text: "{}"; placeholderText: "严格过滤 JSON，例如 standard_id、edition、is_fixture；不自动跨版本" }
    RowLayout {
        Layout.fillWidth: true
        Label { objectName: "knowledgeSummary"; text: workspaceController.knowledgeSummary; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#946617"; font.pixelSize: 12 }
        Button { objectName: "knowledgeDiagnosticsButton"; text: "完整诊断"; onClicked: diagnostics.open() }
    }
    Label {
        objectName: "knowledgeNotice"
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        text: workspaceController.knowledgeStatus.startsWith("{")
            ? "最近一次检索 · BM25 不算真实语义模型通过；无模式时保持未执行。"
            : workspaceController.knowledgeStatus
        color: "#637684"; font.pixelSize: 12
    }
    WorkspaceText { objectName: "knowledgeResults"; Layout.fillWidth: true; Layout.fillHeight: true; text: JSON.stringify(workspaceController.knowledgeResults, null, 2); placeholderText: "结果保留来源、页码、节号与哈希。无结果时不编造依据。" }
    Dialog {
        id: modelDetails
        objectName: "localModelStatusDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent.width - 64, 900)
        height: Math.min(parent.height - 64, 640)
        title: "本地模型文件状态（不等于真实推理验收）"
        modal: true
        standardButtons: Dialog.Close
        contentItem: WorkspaceText { text: JSON.stringify(workspaceController.localModelStatus, null, 2) }
    }
    Dialog {
        id: diagnostics
        objectName: "knowledgeDiagnosticsDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent.width - 64, 900)
        height: Math.min(parent.height - 64, 640)
        title: "完整检索诊断（原始值）"
        modal: true
        standardButtons: Dialog.Close
        contentItem: WorkspaceText { objectName: "knowledgeDiagnosticsText"; text: workspaceController.knowledgeDiagnosticsText }
    }
    FileDialog { id: knowledgeFile; title: "选择本地知识"; nameFilters: ["知识文件 (*.txt *.md *.pdf *.json)"]; onAccepted: knowledgePath.text = selectedFile.toString() }
    FileDialog { id: metadataFile; title: "选择知识来源元数据"; nameFilters: ["JSON (*.json)"]; onAccepted: metadataPath.text = selectedFile.toString() }
}
