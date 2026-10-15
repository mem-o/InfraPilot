import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

ColumnLayout {
    id: panel
    spacing: 10
    property var detail: assetDetailsController.details
    property string historyKey: ["inspections", "assessments", "forecasts", "maintenance"][historyTabs.currentIndex]
    property var history: detail.histories ? detail.histories[historyKey] : ({rows: [], total_count: 0, returned_count: 0, source_counts: {}})

    function value(v) { return v === null || v === undefined || v === "" ? "未提供" : String(v) }
    function kinds(items) {
        var names = {simulated: "模拟", ltpp: "LTPP", vehicle: "检测车", legacy: "历史系统", manual: "人工", unattributed: "未归属", mixed: "混合来源"}
        var result = []
        for (var i=0; i<(items || []).length; ++i) result.push(names[items[i]] || items[i])
        return result.length ? result.join(" / ") : "未归属"
    }
    function status(s) {
        var names = {complete: "输入完整", partial: "部分结果", insufficient_data: "数据不足", not_applicable: "不适用", approved: "已批准方案", performed: "已执行历史", draft: "草稿"}
        return (names[s] || value(s)) + (s ? "（" + s + "）" : "")
    }
    function sourceText(source) {
        if (!source || !source.id) return "未归属"
        return kinds([source.kind]) + " · " + source.id + " · 版本 " + value(source.dataset_version)
    }
    function sourceSummary(counts) {
        var lines = []
        for (var key in counts) lines.push(kinds([key]) + " " + counts[key])
        return lines.length ? lines.join(" · ") : "暂无来源记录"
    }
    function list(items) { return (items || []).length ? items.join("、") : "无已登记关联" }
    function metricLabel(field) {
        var labels={dr_percent: "损坏率 DR (%)", weighted_damage_area_m2: "加权破损面积 (m²)",
            surveyed_area_m2: "调查面积 (m²)", iri_m_per_km: "IRI (m/km)",
            available_weighted_area_m2: "现有加权破损面积 (m²)", a0: "系数 a0", a1: "系数 a1"}
        return labels[field] || field
    }
    function performedDate(row) {
        if (!row.performed_at) return "未提供"
        if (row.date_precision === "day") {
            if (row.source_performed_at) return row.source_performed_at + "（来源按日记录；具体时刻未知）"
            return "来源按日记录，原始日期 / 时区未提供（UTC 存储锚点：" + row.performed_at + "）"
        }
        return value(row.source_performed_at || row.performed_at) + "（来源精度：" + value(row.date_precision) + "）"
    }
    function componentMetadata() {
        var components=assetDetailsController.components
        for (var i=0; i<components.length; ++i) {
            var c=components[i]
            if (c.id === assetDetailsController.componentId)
                return "构件：" + value(c.name) + " · " + value(c.id) + " · 类型 " + value(c.component_type)
                    + "\n上级构件：" + value(c.parent_id) + " · 道路等级：" + value(c.road_class) + " · 路面类型：" + value(c.pavement_type)
        }
        return "所属构件 " + components.length + " 个；选择构件可查看其类型、上级与适用性元数据。"
    }
    function historyText() {
        var rows = panel.history.rows || [], blocks = []
        for (var n=0; n<rows.length; ++n) {
            var r=rows[n], text = "记录 " + r.id + "\n构件：" + value(r.component_id) + "\n来源：" + kinds(r.source_kinds)
            if (panel.historyKey === "inspections") {
                text += "\n观测时间：" + value(r.observed_at) + "\n记录时间：" + value(r.recorded_at)
                text += "\n方法：" + value(r.method) + " · " + value(r.method_version)
                text += "\n调查批次：" + value(r.survey_batch_id) + " · 方向 " + value(r.direction) + " · 车道 " + value(r.lane)
                text += "\n桩号：" + value(r.chainage_start_m) + " 至 " + value(r.chainage_end_m) + " m"
                text += "\n调查长度：" + value(r.surveyed_length_m) + " m · 面积：" + value(r.surveyed_area_m2) + " m²"
                text += "\n来源详情：" + sourceText(r.source) + "\n来源记录：" + value(r.source_record_id)
                text += "\n观测项（" + r.observations.length + "）："
                for (var j=0; j<r.observations.length; ++j) {
                    var o=r.observations[j]
                    text += "\n  " + o.id + " · " + value(o.metric_code)
                    text += "\n  原值：" + value(o.raw_value) + " " + value(o.raw_unit) + "；规范化值：" + value(o.value) + " " + value(o.unit)
                    text += "\n  质量：" + value(o.quality_flag) + "；缺测原因：" + value(o.missing_reason)
                    text += "\n  病害原类：" + value(o.raw_label) + "；标准类：" + value(o.standard_label) + "；严重度：" + value(o.severity_class)
                    text += "\n  校准依据：" + value(o.calibration_ref) + "；证据 ID：" + value(o.evidence_id)
                }
            } else if (panel.historyKey === "assessments") {
                text += "\n评定时点：" + value(r.as_of) + "\n状态：" + status(r.status)
                text += "\n规范：" + value(r.standard_id) + "；算法：" + value(r.algorithm_version)
                for (var metric in r.metrics) {
                    text += "\n" + metric + "："
                    var fields = r.metrics[metric]
                    for (var field in fields) text += " " + metricLabel(field) + "=" + value(fields[field])
                }
                text += "\n缺少输入：" + ((r.missing_inputs || []).length ? r.missing_inputs.join("；") : "无已登记缺项")
                text += "\n限制：" + ((r.limitations || []).length ? r.limitations.join("；") : "未登记")
                text += "\n关联观测：" + list(r.observation_ids)
                for (var c=0; c<r.clauses.length; ++c) {
                    var clause=r.clauses[c]
                    text += "\n条款 " + value(clause.clause) + " · 印刷页 " + value(clause.printed_page) + " · PDF 页 " + value(clause.pdf_page) + " · " + value(clause.purpose)
                }
                text += "\n输入哈希：" + value(r.input_hash)
            } else if (panel.historyKey === "forecasts") {
                text += "\n起报：" + value(r.origin_time) + "；预测跨度：" + value(r.horizon_months) + " 个月"
                text += "\n状态：" + status(r.status) + "；指标：" + value(r.metric_code) + "\n模型版本：" + value(r.model_version)
                for (var f=0; f<r.values.length; ++f) text += "\n预测 " + value(r.values[f].predicted_at) + "：" + value(r.values[f].value) + " " + value(r.values[f].unit)
                if (!r.values.length) text += "\n没有已登记预测值"
                text += "\n限制：" + ((r.limitations || []).length ? r.limitations.join("；") : "未登记")
                text += "\n关联观测：" + list(r.observation_ids) + "\n输入哈希：" + value(r.input_hash)
            } else {
                text += "\n状态：" + status(r.status) + "\n处治：" + value(r.action) + "\n候选 ID：" + value(r.candidate_id)
                text += "\n计划日期：" + value(r.planned_at) + "；执行日期：" + performedDate(r)
                text += "\n养护历史覆盖：" + value(r.maintenance_coverage) + "；费用记录：" + value(r.cost_status)
                text += "\n工程量：" + value(r.quantity) + " " + value(r.quantity_unit) + "；单价：" + value(r.unit_price) + " " + value(r.currency)
                text += "\n估算费用：" + value(r.estimated_cost) + " " + value(r.currency) + "；实际费用：" + value(r.actual_cost) + " " + value(r.currency)
                text += "\n费用依据：" + value(r.cost_basis) + "；目录版本：" + value(r.cost_catalog_version) + "\n效果依据：" + value(r.effect_basis)
                text += "\n假设：" + ((r.assumptions || []).length ? r.assumptions.join("；") : "未登记")
                text += "\n关联评定：" + list(r.assessment_ids) + "\n关联预测：" + list(r.forecast_ids)
                text += "\n历史来源：" + sourceText(r.source) + "；来源记录：" + value(r.source_record_id)
                text += "\n输入哈希：" + value(r.input_hash)
            }
            blocks.push(text)
        }
        return blocks.join("\n\n────────────────────────\n\n")
    }

    Label { text: "资产 / 构件与历史"; font.pixelSize: 23; font.bold: true; color: "#173648" }
    Label {
        objectName: "detailsAssetHeader"; textFormat: Text.PlainText
        Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; color: "#253f50"; font.pixelSize: 13
        text: panel.detail.asset ? panel.detail.asset.name + " · " + panel.detail.asset.asset_type + " · " + panel.detail.asset.id + "\n外部编号：" + panel.value(panel.detail.asset.external_id) + " · 上级资产：" + panel.value(panel.detail.asset.parent_id) + " · 坐标系：" + panel.value(panel.detail.asset.crs) + "\n来源：" + panel.sourceText(panel.detail.source) : "从资产列表或地图选择资产，查看所属构件与已保存历史。"
    }
    RowLayout {
        Layout.fillWidth: true
        Label { text: "查看范围"; color: "#526674" }
        ComboBox {
            objectName: "assetComponentSelector"; Layout.fillWidth: true; textRole: "name"; valueRole: "id"
            model: [{id: "", name: "整个资产（包含未指定构件记录）"}].concat(assetDetailsController.components)
            currentIndex: {
                for (var i=0; i<model.length; ++i) if (model[i].id === assetDetailsController.componentId) return i
                return 0
            }
            enabled: !!assetDetailsController.assetId && !assetDetailsController.busy
            contentItem: Text {
                text: parent.displayText; textFormat: Text.PlainText; elide: Text.ElideRight
                color: "#253f50"; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 24
            }
            delegate: ItemDelegate {
                width: parent.width; required property var modelData; text: modelData.name
                contentItem: Text { text: parent.text; textFormat: Text.PlainText; elide: Text.ElideRight; color: "#253f50" }
            }
            onActivated: assetDetailsController.selectComponent(currentValue)
        }
        Button { text: "刷新历史"; enabled: !!assetDetailsController.assetId && !assetDetailsController.busy; onClicked: assetDetailsController.selectComponent(assetDetailsController.componentId) }
        Button { text: "取消"; enabled: assetDetailsController.busy; onClicked: assetDetailsController.cancel() }
        BusyIndicator { running: assetDetailsController.busy; visible: running; Layout.preferredWidth: 28; Layout.preferredHeight: 28 }
    }
    Label {
        objectName: "detailsComponentMetadata"; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere
        color: "#526674"; font.pixelSize: 12; textFormat: Text.PlainText; text: panel.componentMetadata()
    }
    Label {
        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#946617"; font.pixelSize: 12; textFormat: Text.PlainText
        text: assetDetailsController.componentId ? "当前仅显示这一构件的记录。资产级记录请切回整个资产查看。" : "历史读取为只读。模拟观测、评定输入完整、已批准方案均不等于真实工程验收或已经实施。"
    }
    TabBar {
        id: historyTabs; objectName: "detailsHistoryTabs"; Layout.fillWidth: true
        TabButton { objectName: "inspectionHistoryTab"; text: "检测 / 观测" }
        TabButton { objectName: "assessmentHistoryTab"; text: "评定" }
        TabButton { objectName: "forecastHistoryTab"; text: "预测 / 模型" }
        TabButton { objectName: "maintenanceHistoryTab"; text: "养护" }
    }
    Label {
        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#146e62"; font.pixelSize: 12; textFormat: Text.PlainText
        text: "完整范围 " + panel.history.total_count + " 条 · 当前预览 " + panel.history.returned_count + " 条 · 来源：" + panel.sourceSummary(panel.history.source_counts)
    }
    WorkspaceText {
        objectName: "detailsHistoryView"; Layout.fillWidth: true; Layout.fillHeight: true
        text: panel.historyText()
        placeholderText: assetDetailsController.busy ? "正在读取新的历史快照…" : "当前范围没有已保存的此类记录。"
    }
    Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: "#a14c35"; font.pixelSize: 12; textFormat: Text.PlainText; text: assetDetailsController.errorText; visible: text.length > 0 }
    Label {
        objectName: "detailsSnapshotLabel"; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; color: "#71828e"; font.pixelSize: 11; textFormat: Text.PlainText
        text: "资产筛选快照：" + panel.value(assetDetailsController.scopeHash) + "\n本次独立历史快照：" + panel.value(assetDetailsController.historyAsOf) + " · " + panel.value(assetDetailsController.historyHash) + "\n历史读取时点与先前资产筛选时点分别记录。"
    }
}
