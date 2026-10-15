import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import 'components'
ScaleWindow {
    id: root
    objectName: 'aiAnalysisWindow'
    title: 'DeepSeek AI 分析'
    baseWidth: 1000; baseHeight: 730
    minimumWidth: 760; minimumHeight: 560
    onActiveChanged: if (active && controller) controller.refreshFreshness()
    FileDialog {
        id: exportDialog
        objectName: 'analysisExportDialog'
        title: '导出 AI 分析'; fileMode: FileDialog.SaveFile
        nameFilters: ['文本文件 (*.txt)']; defaultSuffix: 'txt'
        onAccepted: { root.controller.exportTxt(selectedFile.toString()); root.focusWindow() }
        onRejected: root.focusWindow()
    }
    ScrollView {
        id: page
        objectName: 'pageScroll'
        anchors.fill: parent; padding: 22; clip: true
        Flickable {
            id: viewport
            contentWidth: width
            contentHeight: Math.max(height, content.implicitHeight)
        ColumnLayout {
            id: content
            objectName: 'analysisContent'
            width: viewport.width; height: viewport.contentHeight
            spacing: 0
            AILegacyLabel { text: 'DeepSeek 辅助分析'; Layout.fillWidth: true; font.pointSize: Math.max(19, Math.round(22 * root.zoom)); font.bold: true; color: '#102033' }
            AILegacyLabel { text: '仅发送业务摘要，不上传图片。AI 建议需要人工核实。'; Layout.fillWidth: true; Layout.topMargin: 5; Layout.bottomMargin: 14; wrapMode: Text.Wrap; color: '#5F7390'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
            Flow {
                Layout.fillWidth: true; spacing: 9
                Layout.bottomMargin: 14
                AIActionButton { objectName: 'generateAnalysis'; text: '生成 AI 分析'; zoom: root.zoom; enabled: !root.controller.busy; onClicked: root.controller.generate() }
                AIActionButton { objectName: 'loadLastAnalysis'; text: '读取上次分析'; soft: true; zoom: root.zoom; enabled: !root.controller.busy; onClicked: root.controller.loadLast() }
                AIActionButton { objectName: 'analysisSettings'; text: 'DeepSeek 设置'; soft: true; zoom: root.zoom; onClicked: root.controller.openSettings() }
                AIActionButton { objectName: 'exportAnalysis'; text: '导出 TXT'; ghost: true; zoom: root.zoom; onClicked: { if (root.controller.reportText.length) exportDialog.open(); else root.controller.exportTxt('unused.txt') } }
                AIActionButton { objectName: 'cancelAnalysis'; text: '取消'; visible: root.controller.busy; soft: true; zoom: root.zoom; onClicked: root.controller.cancel() }
            }
            Rectangle {
                objectName: 'analysisReportFrame'
                Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumHeight: 240 * root.zoom
                color: '#FFFFFF'; border.color: '#D6E6F8'
                ScrollView {
                    id: reportScroll
                    objectName: 'analysisReportScroll'
                    anchors.fill: parent; anchors.margins: 1; clip: true
                    rightPadding: 15
                    ScrollBar.vertical: ScrollBar {
                        objectName: 'analysisReportScrollbar'
                        parent: reportScroll
                        x: reportScroll.width - width; y: 0
                        width: 15; height: reportScroll.height
                        policy: ScrollBar.AlwaysOn; active: true
                    }
                    TextArea {
                        id: report
                        objectName: 'analysisReport'
                        text: root.controller.reportText
                        readOnly: true; selectByMouse: true; textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.Wrap
                        padding: 18; color: '#102033'; font.pointSize: Math.max(11, Math.round(12 * root.zoom))
                        background: null
                    }
                }
            }
            AILegacyLabel { objectName: 'analysisCounts'; text: root.controller.countText; Layout.fillWidth: true; Layout.topMargin: 10; Layout.bottomMargin: 2; wrapMode: Text.Wrap; color: '#5F7390'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
            AILegacyLabel { objectName: 'analysisStatus'; text: root.controller.statusText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: '#29405E'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
            AILegacyLabel { objectName: 'analysisFreshness'; text: root.controller.freshnessText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: '#FF9F43'; font.pointSize: Math.max(10, Math.round(11 * root.zoom)) }
        }
    }
    }
}
