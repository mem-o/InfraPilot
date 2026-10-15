import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

ColumnLayout {
            spacing: 14
            Label { textFormat: Text.PlainText; text: "资产总览"; font.pixelSize: 23; font.bold: true; color: "#173648" }
            Label { textFormat: Text.PlainText;
                Layout.fillWidth: true
                text: workspaceController.dataMode
                color: "#946617"
                font.pixelSize: 13
                wrapMode: Text.WordWrap
            }
            Panel {
                Layout.fillWidth: true
                Layout.preferredHeight: 70
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 12
                    Label { textFormat: Text.PlainText; text: "资产类型"; color: "#526674" }
                    ComboBox {
                        id: assetFilter
                        objectName: "assetFilter"
                        Layout.preferredWidth: 160
                        textRole: "label"
                        valueRole: "value"
                        currentIndex: ["all", "road", "bridge", "tunnel"].indexOf(workspaceController.assetTypeFilter)
                        model: [ {label: "全部资产", value: "all"}, {label: "道路", value: "road"},
                                 {label: "桥梁", value: "bridge"}, {label: "隧道", value: "tunnel"} ]
                    }
                    Button {
                        objectName: "refreshButton"
                        text: workspaceController.busy ? "重新查询" : "查询"
                        onClicked: workspaceController.refresh(assetFilter.currentValue)
                    }
                    Button {
                        objectName: "cancelButton"
                        text: "取消"
                        enabled: workspaceController.busy
                        onClicked: workspaceController.cancelQuery()
                    }
                    Item { Layout.fillWidth: true }
                    BusyIndicator { running: workspaceController.busy; visible: running; Layout.preferredWidth: 28; Layout.preferredHeight: 28 }
                }
            }
            RowLayout {
                spacing: 12
                Panel {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 94
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 16; spacing: 4
                        Label { textFormat: Text.PlainText; text: "完整筛选总数 · " + workspaceController.filterLabel; color: "#637684"; font.pixelSize: 12 }
                        Label { textFormat: Text.PlainText; objectName: "totalCount"; text: workspaceController.busy ? "…" : workspaceController.totalCount; color: "#173648"; font.pixelSize: 28; font.bold: true }
                    }
                }
                Panel {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 94
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 16; spacing: 4
                        Label { textFormat: Text.PlainText; text: "当前表格预览"; color: "#637684"; font.pixelSize: 12 }
                        Label { textFormat: Text.PlainText; text: workspaceController.returnedCount + " / " + workspaceController.totalCount; color: "#173648"; font.pixelSize: 28; font.bold: true }
                    }
                }
            }
            Panel {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 12
                    Label { textFormat: Text.PlainText; text: "来源（完整筛选范围）：" + workspaceController.sourceSummary + " · 点击资产查看构件与历史"; color: "#146e62"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Rectangle { Layout.fillWidth: true; height: 1; color: "#e5eaed" }
                    RowLayout {
                        Layout.fillWidth: true
                        Label { textFormat: Text.PlainText; text: "资产名称"; Layout.fillWidth: true; color: "#71828e" }
                        Label { textFormat: Text.PlainText; text: "类型"; Layout.preferredWidth: 62; color: "#71828e" }
                        Label { textFormat: Text.PlainText; text: "外部编号"; Layout.preferredWidth: 128; color: "#71828e" }
                        Label { textFormat: Text.PlainText; text: "来源 ID"; Layout.preferredWidth: 175; color: "#71828e" }
                    }
                    ListView {
                        id: assetList
                        objectName: "assetList"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        model: workspaceController.assets
                        ScrollBar.vertical: ScrollBar {}
                        delegate: ItemDelegate {
                            required property string assetId
                            required property string assetName
                            required property string assetType
                            required property string sourceId
                            required property string externalId
                            required property int index
                            width: assetList.width
                            height: 44
                            padding: 6
                            onClicked: workspaceController.selectAsset(assetId)
                            Accessible.name: assetName + "，查看资产详情"
                            background: Rectangle { color: index % 2 === 0 ? "#f6f9fa" : "#ffffff" }
                            contentItem: RowLayout {
                                Label { textFormat: Text.PlainText; text: assetName; Layout.fillWidth: true; elide: Text.ElideRight; color: "#253f50" }
                                Label { textFormat: Text.PlainText; text: ({road: "道路", bridge: "桥梁", tunnel: "隧道"})[assetType] || assetType; Layout.preferredWidth: 62; color: "#526674" }
                                Label { textFormat: Text.PlainText; text: externalId || "—"; Layout.preferredWidth: 128; elide: Text.ElideRight; color: "#526674" }
                                Label { textFormat: Text.PlainText; text: sourceId; Layout.preferredWidth: 169; elide: Text.ElideRight; color: "#526674"; ToolTip { id: sourceTip; objectName: "assetSourceToolTip"; visible: sourceHover.hovered; text: sourceId; contentItem: Text { text: sourceTip.text; textFormat: Text.PlainText; font: sourceTip.font; color: sourceTip.palette.toolTipText; wrapMode: Text.WrapAnywhere } } HoverHandler { id: sourceHover } }
                            }
                        }
                        Label { textFormat: Text.PlainText;
                            anchors.centerIn: parent
                            visible: assetList.count === 0 && !workspaceController.busy
                            text: workspaceController.errorText ? "暂无可显示结果" : "暂无资产。可用 --demo 启动临时模拟示例。"
                            color: "#82909b"
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                        }
                    }
                    Label { textFormat: Text.PlainText;
                        Layout.fillWidth: true
                        visible: workspaceController.errorText.length > 0
                        text: workspaceController.errorText
                        color: "#a14c35"
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                }
            }
            Label { textFormat: Text.PlainText;
                Layout.fillWidth: true
                text: workspaceController.snapshotId ? "快照 " + workspaceController.snapshotId + "  ·  " + workspaceController.asOf : "查询结果、来源计数与列表共享一个只读数据快照。"
                color: "#82909b"
                font.pixelSize: 11
                elide: Text.ElideMiddle
            }
        }
