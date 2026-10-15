import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ColumnLayout {
    id: panel
    spacing: 10
    function previewText() {
        var p = workspaceController.importPreview
        if (!p || !p.source) return "尚未准备导入。请选择 ImportBatch JSON，或 LTPP CSV/JSONL 与显式 mapping JSON。"
        var counts = {}; var sample = {}
        for (var name in p.entities) { counts[name] = p.entities[name].length; sample[name] = p.entities[name].slice(0, 10) }
        return JSON.stringify({source:p.source, row_counts:counts, errors:p.errors,
            content_hash:p.content_hash, target_snapshot_hash:p.target_snapshot_hash,
            note:"下方每类最多10行仅为预览；正式确认绑定完整批次。任何行错误都会阻止批准。", sample:sample}, null, 2)
    }
    Label { text: "导入与人工确认"; font.pixelSize: 23; font.bold: true; color: "#173648" }
    Label { text: "先只读预览，再确认完整批次与目标。只支持本地文件；不自动迁移数据库。"; wrapMode: Text.WordWrap; Layout.fillWidth: true; color: "#637684" }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: importPath; objectName: "importPath"; Layout.fillWidth: true; placeholderText: "ImportBatch JSON 或 LTPP 导出文件" }
        Button { objectName: "importFileButton"; text: "选择文件"; onClicked: importFile.open() }
    }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: mappingPath; objectName: "importMappingPath"; Layout.fillWidth: true; placeholderText: "LTPP mapping JSON（ImportBatch JSON 留空）" }
        Button { text: "选择映射"; onClicked: mappingFile.open() }
        Button { text: "清空"; onClicked: mappingPath.clear() }
    }
    RowLayout {
        Button { objectName: "prepareImportButton"; text: "只读预览"; enabled: !workspaceController.operationBusy && importPath.text.length > 0; onClicked: workspaceController.prepareImport(importPath.text, mappingPath.text) }
        Button { text: "取消任务"; enabled: workspaceController.operationBusy; onClicked: workspaceController.cancelOperation() }
        Item { Layout.fillWidth: true }
    }
    WorkspaceText { Layout.fillWidth: true; Layout.fillHeight: true; text: panel.previewText() }
    Label { Layout.fillWidth: true; color: "#946617"; wrapMode: Text.WrapAnywhere; text: workspaceController.pendingAction.id ? "待确认：" + workspaceController.pendingAction.command + "\n目标：" + workspaceController.pendingAction.business_path + "\n目标哈希：" + workspaceController.pendingAction.expected_hash + "\n完整载荷哈希：" + workspaceController.pendingAction.payload_hash : "没有可批准操作。错误批次、已拒绝或过期预览必须重新准备。" }
    RowLayout {
        Button {
            objectName: "openApprovalButton"; text: "核对并确认…"
            enabled: !workspaceController.operationBusy && !!workspaceController.pendingAction.id
            onClicked: {
                approval.boundId = workspaceController.pendingAction.id
                approval.boundHash = workspaceController.pendingAction.payload_hash
                approval.descriptor = JSON.stringify(workspaceController.pendingAction, null, 2)
                approval.open()
            }
        }
        Button { objectName: "rejectActionButton"; text: "拒绝本次操作"; enabled: !workspaceController.operationBusy && !!workspaceController.pendingAction.id; onClicked: workspaceController.confirmAction(workspaceController.pendingAction.id, workspaceController.pendingAction.payload_hash, false) }
    }
    Label { text: workspaceController.lastReceipt && Object.keys(workspaceController.lastReceipt).length ? "回执：" + JSON.stringify(workspaceController.lastReceipt) : "未产生业务写入回执"; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; font.pixelSize: 12; color: "#637684" }
    FileDialog { id: importFile; title: "选择本地导入文件"; nameFilters: ["数据文件 (*.json *.csv *.jsonl *.tsv)"]; onAccepted: importPath.text = selectedFile.toString() }
    FileDialog { id: mappingFile; title: "选择显式 LTPP 映射"; nameFilters: ["JSON (*.json)"]; onAccepted: mappingPath.text = selectedFile.toString() }
    Dialog {
        id: approval
        objectName: "workspaceApprovalDialog"
        property string boundId: ""
        property string boundHash: ""
        property string descriptor: ""
        title: "确认写入以下目标数据库？"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(760, Overlay.overlay.width - 48)
        height: Math.min(600, Overlay.overlay.height - 48)
        closePolicy: Popup.CloseOnEscape
        contentItem: ColumnLayout {
            Label { text: "仅此按钮会批准。返回、Esc 或关闭窗口不会批准；过期后需新预览与新确认。"; Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#946617" }
            WorkspaceText { Layout.fillWidth: true; Layout.fillHeight: true; text: approval.descriptor }
        }
        footer: DialogButtonBox {
            Button { objectName: "approvalConfirmButton"; text: "确认写入这一完整批次"; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole; onClicked: { approval.close(); workspaceController.confirmAction(approval.boundId, approval.boundHash, true) } }
            Button { objectName: "approvalCancelButton"; text: "返回，不批准"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole; onClicked: approval.close() }
        }
    }
}
