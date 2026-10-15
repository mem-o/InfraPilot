import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtLocation
import QtPositioning
import "components"

ScrollView {
    id: mapScroll
    objectName: "workspaceMapPanel"
    // StackLayout owns this viewport size. Do not feed content-derived implicit
    // dimensions back into its parent while this page is hidden.
    implicitWidth: 0
    implicitHeight: 0
    clip: true
    contentWidth: availableWidth
    contentHeight: panel.implicitHeight
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    onVisibleChanged: if (visible) panel.queueFreshFit()
    onWidthChanged: panel.queueFreshFit()
    onHeightChanged: panel.queueFreshFit()
ColumnLayout {
    id: panel
    width: mapScroll.availableWidth
    height: implicitHeight
    spacing: 8
    property string fittedDataset: ""
    function coordinates(path) {
        return path.map(function(p) { return QtPositioning.coordinate(p.latitude, p.longitude) })
    }
    function fitAll() { if (offlineMap.mapReady && offlineMap.mapItems.length) offlineMap.fitViewportToVisibleMapItems() }
    function queueFreshFit() {
        if (mapController.datasetId !== fittedDataset) fitTimer.restart()
    }
    function fitFreshSnapshot() {
        if (!mapScroll.visible || !offlineMap.mapReady || !mapController.datasetId
                || mapController.datasetId === fittedDataset) return
        const expectedItems = 1 + mapController.markers.length + mapController.lines.length + mapController.trackLines.length
        if (offlineMap.mapItems.length < expectedItems) {
            fitTimer.restart()
            return
        }
        fitAll()
        fittedDataset = mapController.datasetId
    }
    Label { textFormat: Text.PlainText; text: "地图与录制回放"; color: "#173648"; font.pixelSize: 23; font.bold: true }
    RowLayout {
        Layout.fillWidth: true
        Label { textFormat: Text.PlainText; text: "资产类型"; color: "#526674" }
        ComboBox {
            id: typeFilter; objectName: "mapAssetFilter"
            model: ["全部资产", "道路", "桥梁", "隧道"]
            property var keys: ["all", "road", "bridge", "tunnel"]
            currentIndex: Math.max(0, keys.indexOf(workspaceController.assetTypeFilter))
            onActivated: workspaceController.refresh(keys[currentIndex])
        }
        Button { text: "查询"; enabled: !workspaceController.busy; onClicked: workspaceController.refresh(typeFilter.keys[typeFilter.currentIndex]) }
        Button { text: "取消查询"; visible: workspaceController.busy; onClicked: workspaceController.cancelQuery() }
        Label { textFormat: Text.PlainText; text: "完整筛选 " + mapController.totalCount + " · 资产已定位 " + mapController.locatedCount + " · 无位置 " + mapController.unlocatedCount; color: "#146e62"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        Button { objectName: "mapConfigButton"; text: "底图 / 坐标配置"; onClicked: configuration.open() }
    }
    Label { textFormat: Text.PlainText; text: "来源（同一完整快照）：" + workspaceController.sourceSummary; color: "#526674"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
    RowLayout {
        Layout.fillWidth: true; Layout.preferredHeight: Math.max(220, mapScroll.height - 380); spacing: 10
        Rectangle {
            id: mapFrame
            Layout.fillWidth: true; Layout.fillHeight: true
            Layout.minimumWidth: 240; Layout.minimumHeight: 220
            color: "#dce6ec"; border.color: "#ccd9df"; clip: true
            Loader {
                id: baseLoader
                anchors.fill: parent
                active: mapController.onlineEnabled
                sourceComponent: Component {
                    Map {
                        id: baseMap; objectName: "configuredBasemap"
                        center: offlineMap.center; zoomLevel: offlineMap.zoomLevel
                        bearing: offlineMap.bearing; tilt: offlineMap.tilt
                        copyrightsVisible: true
                        plugin: Plugin {
                            name: "osm"
                            PluginParameter { name: "osm.mapping.providersrepository.disabled"; value: true }
                            PluginParameter { name: "osm.mapping.prefetching_style"; value: "NoPrefetching" }
                            PluginParameter { name: "osm.mapping.custom.host"; value: mapController.providerConfig.tile_host }
                            PluginParameter { name: "osm.mapping.custom.mapcopyright"; value: mapController.providerConfig.copyright_html }
                            PluginParameter { name: "osm.mapping.custom.datacopyright"; value: mapController.providerConfig.copyright_html }
                            PluginParameter { name: "osm.useragent"; value: "InfraPilot/0.2 (explicit custom basemap)" }
                        }
                        activeMapType: supportedMapTypes.length ? supportedMapTypes[supportedMapTypes.length - 1] : null
                    }
                }
            }
            Map {
                id: offlineMap; objectName: "workspaceQtLocationMap"
                anchors.fill: parent
                plugin: Plugin { name: "itemsoverlay" }
                color: mapController.onlineEnabled ? "transparent" : "#dce6ec"
                center: QtPositioning.coordinate(0, 0); zoomLevel: 2
                copyrightsVisible: true
                onMapReadyChanged: if (mapReady) fitTimer.restart()
                WheelHandler { property: "zoomLevel"; rotationScale: 1 / 120; acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad }
                DragHandler { target: null; onTranslationChanged: (delta) => offlineMap.pan(-delta.x, -delta.y) }
                MapItemView {
                    add: null
                    remove: null
                    model: mapController.lines
                    delegate: MapPolyline {
                        required property var modelData
                        property string assetId: modelData.asset_id
                        line.width: mapController.selectedAssetId === assetId ? 7 : 4
                        line.color: mapController.selectedAssetId === assetId ? "#da8200" : "#12708a"
                        path: panel.coordinates(modelData.path)
                        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: mapController.selectAsset(parent.assetId) }
                    }
                }
                MapItemView {
                    add: null
                    remove: null
                    model: mapController.markers
                    delegate: MapQuickItem {
                        required property var modelData
                        property string assetId: modelData.asset_id
                        coordinate: QtPositioning.coordinate(modelData.latitude, modelData.longitude)
                        anchorPoint.x: 12; anchorPoint.y: 12
                        sourceItem: Rectangle {
                            width: 24; height: 24; radius: 12
                            color: mapController.selectedAssetId === modelData.asset_id ? "#ffcf48" : "#12708a"
                            border.color: "white"; border.width: 3
                            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: mapController.selectAsset(modelData.asset_id) }
                            ToolTip {
                                id: assetTip
                                visible: markerHover.hovered
                                text: modelData.name + " · " + modelData.source_id
                                contentItem: Text {
                                    text: assetTip.text
                                    textFormat: Text.PlainText
                                    font: assetTip.font
                                    color: assetTip.palette.toolTipText
                                    wrapMode: Text.WrapAnywhere
                                }
                            }
                            HoverHandler { id: markerHover }
                        }
                    }
                }
                MapItemView {
                    add: null
                    remove: null
                    model: mapController.trackLines
                    delegate: MapPolyline {
                        required property var modelData
                        property string assetId: modelData.asset_id
                        line.width: 4; line.color: "#d45a2a"; opacity: 0.85
                        path: panel.coordinates(modelData.path)
                    }
                }
                MapQuickItem {
                    objectName: "replayPosition"
                    visible: mapController.currentPosition.latitude !== undefined
                    coordinate: visible ? QtPositioning.coordinate(mapController.currentPosition.latitude, mapController.currentPosition.longitude) : QtPositioning.coordinate(0, 0)
                    anchorPoint.x: 9; anchorPoint.y: 9
                    sourceItem: Rectangle {
                        width: 18; height: 18; color: "#f0733d"; border.width: 2; border.color: "white"
                        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: mapController.selectAsset(mapController.currentRecord.asset_ref || "") }
                    }
                }
            }
            Row {
                anchors.top: parent.top; anchors.left: parent.left; anchors.margins: 10; spacing: 5
                Button { objectName: "mapZoomIn"; text: "+"; onClicked: offlineMap.zoomLevel += 1 }
                Button { objectName: "mapZoomOut"; text: "−"; onClicked: offlineMap.zoomLevel -= 1 }
                Button { objectName: "mapFitAll"; text: "适配全部"; onClicked: panel.fitAll() }
                Button {
                    text: "适配所选"; enabled: mapController.selectedAssetId.length > 0
                    onClicked: {
                        const items = offlineMap.mapItems.filter(function(item) { return item.assetId === mapController.selectedAssetId })
                        if (items.length) offlineMap.fitViewportToMapItems(items)
                    }
                }
            }

        }
        ColumnLayout {
            Layout.minimumWidth: 230; Layout.preferredWidth: 270; Layout.maximumWidth: 285; Layout.fillHeight: true; spacing: 4
            TabBar {
                id: listTabs; Layout.fillWidth: true
                TabButton { text: "全部 " + mapController.totalCount }
                TabButton { text: "无位置 " + mapController.unlocatedCount }
            }
            ListView {
                id: assetMapList; objectName: "mapAssetList"
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                model: listTabs.currentIndex === 0 ? mapController.assetRows : mapController.unlocatedAssets
                ScrollBar.vertical: ScrollBar {}
                delegate: Rectangle {
                    required property var modelData
                    width: assetMapList.width; height: assetText.implicitHeight + 18
                    color: modelData.asset_id === mapController.selectedAssetId ? "#d7eceb" : "#ffffff"
                    Label { textFormat: Text.PlainText;
                        id: assetText; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 7; wrapMode: Text.WrapAnywhere; color: "#173648"; font.pixelSize: 12
                        text: modelData.name + " · " + modelData.location_status + "\n" + modelData.source_id
                              + (modelData.reason ? "\n" + modelData.reason : "")
                    }
                    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: mapController.selectAsset(modelData.asset_id) }
                }
                Label { textFormat: Text.PlainText; visible: assetMapList.count === 0; anchors.centerIn: parent; text: listTabs.currentIndex ? "没有无位置资产" : "暂无资产，请先查询"; color: "#637684" }
            }
            Label { textFormat: Text.PlainText; text: mapController.coordinateSummary; Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 11; color: "#526674" }
        }
    }
    Label { textFormat: Text.PlainText;
        Layout.fillWidth: true; Layout.minimumWidth: 0; wrapMode: Text.WordWrap
        padding: 5; font.pixelSize: 11; color: "#173648"
        background: Rectangle { color: "#e6f0f3" }
        text: (!offlineMap.mapReady ? "地图初始化中。" : mapController.basemapStatus)
              + (baseLoader.item && baseLoader.item.error ? " · 底图错误：" + baseLoader.item.errorString : "")
              + "\n" + (mapController.providerConfig.attribution || "离线资产与回放：保留各记录来源；未加载第三方底图")
    }
    RowLayout {
        Layout.fillWidth: true
        TextField { id: recordingPath; objectName: "mapReplayPath"; Layout.fillWidth: true; Layout.minimumWidth: 70; Layout.preferredWidth: 180; placeholderText: "本地检测车 CSV / JSONL（仅读取）" }
        Button { text: "记录文件"; onClicked: recordingDialog.open() }
        TextField { id: mappingPath; objectName: "mapReplayMapping"; Layout.fillWidth: true; Layout.minimumWidth: 70; Layout.preferredWidth: 180; placeholderText: "映射 JSON；省略则明确按模拟 canonical-replay" }
        Button { text: "映射"; onClicked: mappingDialog.open() }
        Button { objectName: "mapLoadReplay"; text: mapController.replayBusy ? "重新读取" : "读取回放"; enabled: recordingPath.text.length > 0; onClicked: mapController.loadReplay(recordingPath.text, mappingPath.text) }
    }
    RowLayout {
        Layout.fillWidth: true
        Button { text: "取消读取"; visible: mapController.replayBusy; onClicked: mapController.cancelReplayLoad() }
        Button { objectName: "mapReplayPlay"; text: mapController.replayPlaying ? "暂停" : "播放"; enabled: mapController.replayCount > 1; onClicked: mapController.replayPlaying ? mapController.pauseReplay() : mapController.playReplay() }
        Button { objectName: "mapReplayStop"; text: "停止 / 复位"; enabled: mapController.replayCount > 0; onClicked: mapController.stopReplay() }
        Slider { objectName: "mapReplaySeek"; Layout.fillWidth: true; from: 0; to: Math.max(0, mapController.replayCount - 1); stepSize: 1; value: mapController.replayIndex; enabled: mapController.replayCount > 0; onMoved: mapController.seekReplay(Math.round(value)) }
        Label { textFormat: Text.PlainText; text: (mapController.replayCount ? mapController.replayIndex + 1 : 0) + " / " + mapController.replayCount + " · 排除未匹配 " + mapController.replayExcludedCount; color: "#526674" }
    }
    Label { textFormat: Text.PlainText;
        Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; color: "#526674"; font.pixelSize: 11
        text: mapController.replayCount || mapController.replayExcludedCount ?
              "录制回放 · " + (mapController.replaySummary.source_kind || "未知来源") + " · " + (mapController.replaySummary.source_id || "")
              + " · 拒绝 " + (mapController.replaySummary.rejected || 0) + " · 坐标记录 " + (mapController.replaySummary.coordinate_count || 0)
              + "\nUTC " + (mapController.currentRecord.observed_at || "无匹配记录") + " · 记录 " + (mapController.currentRecord.source_record_id || "")
              + " · 质量 " + (mapController.currentRecord.quality_flag || "") + " · 媒体 " + (mapController.currentRecord.evidence_status || "未提供")
              + (mapController.currentRecord.media_captured_at ? " · 媒体时间 " + mapController.currentRecord.media_captured_at : "")
              + (mapController.currentRecord.evidence_path ? " · 媒体 " + mapController.currentRecord.evidence_path + " · 证据 " + (mapController.currentRecord.evidence_id || "无") : "")
              : "回放只显示当前完整快照中相同 asset_ref 的记录；观测点不冒充资产几何，桩号不推算经纬度。"
    }
    Label { textFormat: Text.PlainText; visible: mapController.errorText.length + mapController.replayError.length + workspaceController.errorText.length > 0; text: mapController.errorText + " " + mapController.replayError + " " + workspaceController.errorText; color: "#a14c35"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
    Label { textFormat: Text.PlainText; text: "数据集 " + (mapController.datasetId || "尚未查询") + " · 快照 " + mapController.snapshotId + " · " + mapController.snapshotHash; Layout.fillWidth: true; elide: Text.ElideMiddle; color: "#82909b"; font.pixelSize: 10 }
    Timer { id: fitTimer; interval: 50; onTriggered: panel.fitFreshSnapshot() }
    Connections {
        target: mapController
        function onChanged() {
            if (!mapController.datasetId) panel.fittedDataset = ""
            panel.queueFreshFit()
        }
    }
    FileDialog { id: recordingDialog; title: "选择本地录制文件"; nameFilters: ["记录文件 (*.csv *.jsonl)"]; onAccepted: recordingPath.text = selectedFile.toString() }
    FileDialog { id: mappingDialog; title: "选择检测车映射"; nameFilters: ["JSON (*.json)"]; onAccepted: mappingPath.text = selectedFile.toString() }
    Dialog {
        id: configuration; objectName: "mapConfigDialog"; title: "底图与坐标呈现（仅本次运行）"
        parent: mapScroll
        modal: true; width: Math.min(mapScroll.width - 40, 660); anchors.centerIn: parent
        standardButtons: Dialog.Save | Dialog.Cancel
        onOpened: {
            provider.currentIndex = mapController.providerConfig.provider === "osm" ? 1 : 0
            coordinateCrs.currentIndex = coordinateCrs.model.indexOf(mapController.providerConfig.coordinate_crs)
            attribution.text = mapController.providerConfig.attribution
            tileHost.text = mapController.providerConfig.tile_host
        }
        onAccepted: mapController.configure(provider.currentText, coordinateCrs.currentText, attribution.text, tileHost.text)
        contentItem: ColumnLayout {
            ComboBox { id: provider; Layout.fillWidth: true; model: ["itemsoverlay", "osm"] }
            ComboBox { id: coordinateCrs; Layout.fillWidth: true; model: ["EPSG:4326", "WGS84", "EPSG:3857"] }
            Label { textFormat: Text.PlainText; text: "坐标呈现只改变位置读数；原始 CRS 仍须在每条几何上明确提供，地图内部统一 WGS84。"; Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredWidth: 0; wrapMode: Text.WordWrap }
            TextField { id: tileHost; Layout.fillWidth: true; placeholderText: "osm 自定义 HTTPS 瓦片地址（无密钥/查询参数）"; visible: provider.currentText === "osm" }
            TextField { id: attribution; Layout.fillWidth: true; placeholderText: "数据 / 底图归属标注；osm 必填" }
            Label { textFormat: Text.PlainText; text: "配置不会开启联网。在线瓦片需符合提供商使用条款；开启后提供商会收到视野瓦片请求。没有底图仍可操作资产与轨迹。"; Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredWidth: 0; wrapMode: Text.WordWrap; color: "#946617" }
        }
    }
    CheckBox {
        objectName: "mapOnlineEnabled"; text: "显式开启配置的在线底图（发送当前视野的瓦片请求）"
        enabled: mapController.providerConfig.provider === "osm"
        checked: mapController.onlineEnabled
        onToggled: mapController.setOnlineEnabled(checked)
    }
}

}
