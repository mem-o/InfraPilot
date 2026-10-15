"""Shared view state; no Tk imports and no independent business service instances."""
from pathlib import Path
import uuid
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl
from matplotlib import rc_context, font_manager
from matplotlib.text import Text
from ui_qt.chart_style import style_figure

CHART_STYLE={'font.sans-serif':['Microsoft YaHei','Noto Sans CJK SC','Noto Sans CJK JP','DejaVu Sans'], 'axes.unicode_minus':False}


def local_path(value):
    if isinstance(value,QUrl): return value.toLocalFile() if value.isLocalFile() else ''
    value=str(value)
    if value.startswith('file:'):
        url=QUrl(value); return url.toLocalFile() if url.isLocalFile() else ''
    return value


class ViewController(QObject):
    changed=Signal()
    messageRaised=Signal(str,str)
    def __init__(self,context,images,parent=None):
        super().__init__(parent); self.context=context; self.images=images
        self._closed=False; self._message=''; self._image_url=''; self._image_key=uuid.uuid4().hex
        self._chart_zoom=1.0
    @Property(str,notify=changed)
    def messageText(self): return self._message
    @Property(str,notify=changed)
    def imageUrl(self): return self._image_url
    def message(self,title,text):
        if self._closed: return
        self._message=str(text); self.changed.emit(); self.messageRaised.emit(title,self._message)
    def publish(self,figure):
        style_figure(figure,self._chart_zoom)
        available={font.name for font in font_manager.fontManager.ttflist}
        family=next((name for name in CHART_STYLE['font.sans-serif'] if name in available),'DejaVu Sans')
        for text in figure.findobj(Text):text.set_fontfamily(family)
        with rc_context(CHART_STYLE):
            figure.tight_layout()
            self._image_url=self.images.publish(figure,key=self._image_key)
    @Slot(float)
    def setZoom(self,zoom):
        if self._closed:return
        self._chart_zoom=max(.85,min(2,float(zoom)))
        if hasattr(self,'figure') and self.figure.axes:
            self.publish(self.figure); self.changed.emit()
    @Slot(float,float)
    def resizeChart(self,width,height):
        if self._closed or width<2 or height<2 or not hasattr(self,'figure'):return
        width,height=min(4096,round(width)),min(4096,round(height))
        self.figure.set_size_inches(width/self.figure.dpi,height/self.figure.dpi,forward=False)
        if self.figure.axes:self.publish(self.figure);self.changed.emit()
    @Slot()
    def aiPending(self): self.message('尚未迁移','DeepSeek 设置与分析窗口将在 T9 阶段迁移；旧入口仍保留。')
    @Slot()
    def close(self,*,wait=False):
        self._closed=True; self.images.release(self._image_key)
        if hasattr(self,"figure"): self.figure.clear()
