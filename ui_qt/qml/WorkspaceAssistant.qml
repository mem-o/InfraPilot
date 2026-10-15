import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    signal showApproval()
    spacing: 12
    Label { text: "助手与证据"; font.pixelSize: 23; font.bold: true; color: "#173648" }
    RowLayout {
        Layout.fillWidth: true
        ComboBox {
            id: sessionBox
            objectName: "workspaceSessionSelector"
            Layout.fillWidth: true
            textRole: "title"; valueRole: "id"
            model: workspaceController.sessions
            currentIndex: {
                for (var i=0; i<workspaceController.sessions.length; ++i)
                    if (workspaceController.sessions[i].id === workspaceController.sessionId) return i
                return -1
            }
            enabled: !workspaceController.operationBusy
            onActivated: workspaceController.selectSession(currentValue)
        }
        Button { text: "新会话"; objectName: "newSessionButton"; enabled: !workspaceController.operationBusy; onClicked: workspaceController.newSession("新工作会话") }
        Button { text: "恢复/刷新"; enabled: !workspaceController.operationBusy; onClicked: workspaceController.initialize() }
    }
    Label { text: workspaceController.modelStatus; color: "#946617"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
    Label { text: "六角色权限由后端约束；模型审查分数 ≥0.8 不代表工程准确率，也不代替人工批准。"; color: "#637684"; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
    RowLayout {
        Label { text: "运行状态：" + workspaceController.runStatus; color: "#146e62"; Layout.fillWidth: true }
        Button { visible: !!workspaceController.pendingAction.id; text: "查看待确认操作"; onClicked: showApproval() }
    }
    TabBar {
        id: detailTabs
        Layout.fillWidth: true
        TabButton { text: "消息" }
        TabButton { text: "步骤 / 工具" }
        TabButton { text: "证据 / 工件" }
    }
    StackLayout {
        Layout.fillWidth: true; Layout.fillHeight: true
        currentIndex: detailTabs.currentIndex
        WorkspaceText { text: workspaceController.transcriptText; placeholderText: "暂无消息。缺少 Key 时可继续使用本地功能。" }
        WorkspaceText { text: workspaceController.eventText; placeholderText: "真实步骤与工具事件将在这里显示。" }
        ColumnLayout {
            WorkspaceText { Layout.fillWidth: true; Layout.fillHeight: true; text: JSON.stringify(workspaceController.evidence, null, 2); placeholderText: "证据来自当前会话的不可变记录。" }
            Repeater {
                model: workspaceController.assistantArtifacts
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    Label { Layout.fillWidth: true; text: modelData.kind + " · " + modelData.id; elide: Text.ElideMiddle; color: "#637684"; font.pixelSize: 12 }
                    Button { text: "校验并打开"; enabled: !workspaceController.operationBusy; onClicked: workspaceController.openArtifact(modelData.id) }
                }
            }
        }
    }
    ScrollView {
        Layout.fillWidth: true; Layout.preferredHeight: 90
        TextArea { id: prompt; objectName: "assistantPrompt"; placeholderText: "输入问题。要继续中断/澄清会话，请明确发送下一条消息。"; wrapMode: TextEdit.Wrap; textFormat: TextEdit.PlainText }
    }
    RowLayout {
        Button { objectName: "assistantSendButton"; text: "发送"; enabled: !workspaceController.operationBusy && prompt.text.trim().length > 0; onClicked: { workspaceController.sendMessage(prompt.text); prompt.clear() } }
        Button { text: "取消运行"; objectName: "assistantCancelButton"; enabled: workspaceController.operationBusy; onClicked: workspaceController.cancelOperation() }
        Item { Layout.fillWidth: true }
        Label { text: "关闭窗口仅停止/中断，不会自动批准。"; color: "#637684"; font.pixelSize: 12 }
    }
}
