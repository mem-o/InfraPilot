"""Runtime-only map state: no DB connection, business writes or credential lookup."""
from copy import deepcopy
import json
from pathlib import Path
import time

from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from ui_qt.map_data import display_coordinate, project_snapshot, provider_config, replay_tracks, to_wgs84
from ui_qt.workers import TaskRunner


def _read_replay(payload, cancel, progress):
    from services.infra.vehicle import replay_vehicle
    from ui_qt.workspace_services import local_path
    recording=local_path(payload['recording'])
    mapping=json.loads(local_path(payload['mapping']).read_text(encoding='utf-8')) if payload['mapping'] else None
    records=[]
    def receive(record):
        if cancel.is_set():raise RuntimeError('Replay read cancelled')
        records.append(record)
    if cancel.is_set():return {}
    summary=replay_vehicle(recording,on_record=receive,mapping=mapping)
    return {'records':records,'summary':summary,'recording':recording.name,
            'source_id':mapping['source']['id'] if mapping else 'canonical-replay'}


class WorkspaceMapController(QObject):
    changed=Signal()
    assetSelected=Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self._closed=False; self._data={}; self._error=''; self._selected=''
        self._config=provider_config('itemsoverlay','EPSG:4326','',''); self._online=False
        self._records=[]; self._summary={}; self._excluded=0; self._index=0
        self._replay_busy=False; self._replay_error=''; self._position=0.0; self._started=0.0
        self._timer=QTimer(self); self._timer.setInterval(50); self._timer.timeout.connect(self._tick)
        self._runner=TaskRunner(parent=self); self._runner.succeeded.connect(self._loaded); self._runner.failed.connect(self._failed)

    @Property(str,notify=changed)
    def datasetId(self):return self._data.get('dataset_id','')
    @Property(str,notify=changed)
    def snapshotId(self):return self._data.get('snapshot',{}).get('id','')
    @Property(str,notify=changed)
    def snapshotHash(self):return self._data.get('snapshot',{}).get('content_hash','')
    @Property(int,notify=changed)
    def totalCount(self):return self._data.get('snapshot',{}).get('total_count',0)
    @Property('QVariantMap',notify=changed)
    def sourceCounts(self):return deepcopy(self._data.get('snapshot',{}).get('source_counts',{}))
    @Property(int,notify=changed)
    def locatedCount(self):return self._data.get('located_count',0)
    @Property(int,notify=changed)
    def unlocatedCount(self):return len(self._data.get('unlocated',[]))
    @Property('QVariantList',notify=changed)
    def markers(self):return deepcopy(self._data.get('markers',[]))
    @Property('QVariantList',notify=changed)
    def lines(self):return deepcopy(self._data.get('lines',[]))
    @Property('QVariantList',notify=changed)
    def unlocatedAssets(self):return deepcopy(self._data.get('unlocated',[]))
    @Property('QVariantList',notify=changed)
    def assetRows(self):return deepcopy(self._data.get('assets',[]))
    @Property(str,notify=changed)
    def selectedAssetId(self):return self._selected
    @Property(str,notify=changed)
    def errorText(self):return self._error
    @Property('QVariantMap',notify=changed)
    def providerConfig(self):return deepcopy(self._config)
    @Property(str,notify=changed)
    def effectiveProvider(self):return 'osm' if self._online else 'itemsoverlay'
    @Property(bool,notify=changed)
    def onlineEnabled(self):return self._online
    @Property(str,notify=changed)
    def basemapStatus(self):return '在线底图已请求；未显示时底图不可用，资产与轨迹仍可操作' if self._online else '底图不可用 · 离线模式；资产与轨迹仍可操作'
    @Property(str,notify=changed)
    def coordinateSummary(self):
        marker=next((row for row in self.markers if row['asset_id']==self._selected),None)
        if marker:return display_coordinate(marker['longitude'],marker['latitude'],self._config['coordinate_crs'])
        return '点选资产查看位置；线资产无推断中心点'
    @Property(bool,notify=changed)
    def replayBusy(self):return self._replay_busy
    @Property(str,notify=changed)
    def replayError(self):return self._replay_error
    @Property(int,notify=changed)
    def replayCount(self):return len(self._records)
    @Property(int,notify=changed)
    def replayExcludedCount(self):return self._excluded
    @Property('QVariantMap',notify=changed)
    def replaySummary(self):return deepcopy(self._summary)
    @Property('QVariantList',notify=changed)
    def replayRecords(self):return deepcopy(self._records)
    @Property('QVariantList',notify=changed)
    def trackLines(self):return replay_tracks(self._records)
    @Property(int,notify=changed)
    def replayIndex(self):return self._index
    @Property(bool,notify=changed)
    def replayPlaying(self):return self._timer.isActive()
    @Property('QVariantMap',notify=changed)
    def currentRecord(self):return deepcopy(self._records[self._index]) if self._records else {}
    @Property('QVariantMap',notify=changed)
    def currentPosition(self):
        record=self.currentRecord
        try:
            lon,lat=to_wgs84(record.get('longitude'),record.get('latitude'),record.get('crs'))
            from ui_qt.map_data import MERCATOR_LATITUDE
            if abs(lat)>MERCATOR_LATITUDE:return {}
            return {'longitude':lon,'latitude':lat}
        except ValueError:return {}

    def setSnapshot(self,full_snapshot,dataset_id):
        if self._closed:return
        self.clear()
        try:self._data=project_snapshot(full_snapshot,dataset_id)
        except (KeyError,ValueError,TypeError):self._error='地图快照不完整或哈希不符；已清空，避免混用筛选结果。'
        self.changed.emit()

    @Slot()
    def clear(self):
        if self._closed:return
        self._runner.cancel('replay-read'); self._timer.stop()
        self._data={}; self._error=''; self._selected=''; self._records=[]; self._summary={}
        self._excluded=0; self._index=0; self._position=0; self._replay_busy=False; self._replay_error=''
        self.changed.emit()

    @Slot(str)
    def selectAsset(self,ident):
        if self._closed or ident not in {row['asset_id'] for row in self.assetRows}:return
        if self._selected!=ident:
            self._selected=ident; self.changed.emit()
        self.assetSelected.emit(ident)

    @Slot(str,str,str,str)
    def configure(self,provider,crs,attribution,tile_host=''):
        if self._closed:return
        self._online=False
        try:self._config=provider_config(provider,crs,attribution,tile_host); self._error=''
        except (ValueError,TypeError):self._error='底图配置无效：请选择支持的提供商/坐标系，在线自定义底图须 HTTPS、无凭据 URL 和归属标注。'
        self.changed.emit()

    @Slot(bool)
    def setOnlineEnabled(self,enabled):
        if self._closed:return
        self._online=bool(enabled) and self._config['provider']=='osm'
        self.changed.emit()

    @Slot(str,str)
    def loadReplay(self,recording,mapping=''):
        if self._closed:return
        self.stopReplay(); self._records=[]; self._summary={}; self._excluded=0; self._replay_error=''
        if not self.datasetId:
            self._replay_error='请先查询资产快照。'; self.changed.emit(); return
        self._replay_busy=True; self.changed.emit()
        self._runner.start('replay-read',_read_replay,{'recording':recording,'mapping':mapping})

    @Slot()
    def cancelReplayLoad(self):
        if self._closed:return
        self._runner.cancel('replay-read'); self._replay_busy=False
        self._replay_error='已取消回放读取。'; self.changed.emit()

    @Slot(str,object)
    def _loaded(self,task_id,result):
        if self._closed or task_id!='replay-read':return
        self._replay_busy=False
        allowed={row['asset_id'] for row in self.assetRows}
        records=result.get('records',[])
        self._records=[deepcopy(row) for row in records if row['asset_ref'] in allowed]
        self._excluded=len(records)-len(self._records)
        self._summary={**result.get('summary',{}),'source_id':result.get('source_id',''),
                       'recording':result.get('recording',''),'matched':len(self._records),
                       'excluded':self._excluded,'coordinate_count':sum(bool(row.get('crs')) for row in self._records)}
        if not self._records:self._replay_error='没有与当前快照资产 ID 匹配的回放记录；未按名称或编号猜测关联。'
        self._index=0; self._position=self._records[0]['elapsed_seconds'] if self._records else 0
        self.changed.emit()

    @Slot(str,str)
    def _failed(self,task_id,message):
        if self._closed:return
        self._replay_busy=False; self._replay_error='回放读取失败；请检查本地记录与映射，未写入业务数据。'; self.changed.emit()

    @Slot()
    def playReplay(self):
        if self._closed or len(self._records)<2:return
        if self._index>=len(self._records)-1:self.seekReplay(0)
        if not self._timer.isActive():self._started=time.monotonic(); self._timer.start(); self.changed.emit()

    @Slot()
    def pauseReplay(self):
        if self._timer.isActive():self._tick(); self._timer.stop(); self.changed.emit()

    @Slot()
    def stopReplay(self):
        self._timer.stop(); self._index=0; self._position=self._records[0]['elapsed_seconds'] if self._records else 0
        self.changed.emit()

    @Slot(int)
    def seekReplay(self,index):
        if self._closed or not self._records:return
        self._index=max(0,min(int(index),len(self._records)-1)); self._position=self._records[self._index]['elapsed_seconds']
        self._started=time.monotonic(); self.changed.emit()

    @Slot()
    def _tick(self):
        if self._closed or not self._records:self._timer.stop(); return
        now=time.monotonic(); self._position+=now-self._started; self._started=now
        previous=self._index
        while self._index+1<len(self._records) and self._records[self._index+1]['elapsed_seconds']<=self._position:self._index+=1
        if self._index==len(self._records)-1:self._timer.stop()
        if previous!=self._index or not self._timer.isActive():self.changed.emit()

    @Slot()
    def close(self,*,wait=False):
        self._closed=True; self._timer.stop(); self._replay_busy=False; self._online=False
        self._runner.close(wait=wait)
