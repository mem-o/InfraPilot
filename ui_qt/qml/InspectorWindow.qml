import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import 'components'
ScaleWindow {
    onZoomChanged: if(controller)controller.setZoom(zoom)
    id:root; objectName:'inspectorWindow'; title:'检测人员工作台（户外场景）'; baseWidth:1220; baseHeight:840; minimumWidth:980; minimumHeight:720
    FileDialog { id:choose; title:'选择采集图像'; nameFilters:['图像文件 (*.jpg *.png *.jpeg *.bmp)']; onAccepted:root.controller.collect(selectedFile.toString()) }
    FileDialog { id:save; title:'导出检测记录'; fileMode:FileDialog.SaveFile; nameFilters:['记录文件 (*.csv)']; defaultSuffix:'csv'; onAccepted:root.controller.exportRecords(selectedFile.toString()) }
    ScrollView { id:page; objectName:"pageScroll"; anchors.fill:parent; clip:true; contentWidth:Math.max(availableWidth,980*root.zoom); contentHeight:Math.max(availableHeight,764*root.zoom); padding:24*root.zoom
    ColumnLayout { objectName:"pageContent"; width:page.contentWidth; height:page.contentHeight; spacing:14*root.zoom
        Label { Layout.minimumHeight:63*root.zoom; Layout.maximumHeight:63*root.zoom; text:'检测人员工作台'; font.pointSize:32*root.zoom; font.bold:true; color:'#102033' }
        Label { Layout.maximumHeight:24*root.zoom; text:'支持道路/桥梁图像采集、真实检测、同步标记与记录汇总导出。'; color:'#5F7390'; font.pointSize:12*root.zoom }
        Card { Layout.fillWidth:true; Layout.fillHeight:true; zoom:root.zoom
            ColumnLayout { anchors.fill:parent; spacing:14*root.zoom
                Flow { Layout.fillWidth:true; Layout.preferredHeight:childrenRect.height; Layout.maximumHeight:childrenRect.height; spacing:10*root.zoom
                    ActionButton { text:'一键采集'; zoom:root.zoom; enabled:!root.controller.busy; onClicked:choose.open() }
                    ActionButton { text:root.controller.busy?'检测中...':'一键检测'; accent:'#1FA97A'; zoom:root.zoom; enabled:!root.controller.busy; onClicked:root.controller.detect() }
                    ActionButton { text:'记录导出'; soft:true; accent:'#708AAB'; zoom:root.zoom; onClicked:save.open() }
                    Row { spacing:4*root.zoom
                        Label { text:'识别场景'; font.pointSize:12*root.zoom; anchors.verticalCenter:parent.verticalCenter }
                        RadioButton { text:'道路'; checked:root.controller.scene==='道路'; enabled:!root.controller.busy; font.pointSize:12*root.zoom; onClicked:root.controller.setScene('道路') }
                        RadioButton { text:'桥梁'; checked:root.controller.scene==='桥梁'; enabled:!root.controller.busy; font.pointSize:12*root.zoom; onClicked:root.controller.setScene('桥梁') }
                        CheckBox { text:'离线模式'; checked:root.controller.offline; enabled:!root.controller.busy; font.pointSize:12*root.zoom; onClicked:root.controller.setOffline(checked) }
                    }
                    Label { text:root.controller.offline?'状态：缓存中':'状态：同步中'; color:root.controller.offline?'#E75F72':'#1FA97A'; font.pointSize:12*root.zoom; padding:12*root.zoom }
                    ActionButton { text:'返回主界面'; soft:true; accent:'#708AAB'; zoom:root.zoom; onClicked:root.close() }
                    ActionButton { visible:root.controller.busy; text:'取消检测'; soft:true; accent:'#E75F72'; zoom:root.zoom; onClicked:root.controller.cancel() }
                }
                Card { heading:'实时预览（原图 / 标注结果）'; Layout.fillWidth:true; Layout.fillHeight:true; Layout.preferredHeight:280*root.zoom; Layout.minimumHeight:220*root.zoom; zoom:root.zoom
                    Image { anchors.fill:parent; source:root.controller.imageUrl; onWidthChanged:root.controller.resizeChart(width,height); onHeightChanged:root.controller.resizeChart(width,height); fillMode:Image.PreserveAspectFit; cache:false; asynchronous:true; visible:source.toString()!=='' }
                    Label { anchors.centerIn:parent; visible:root.controller.imageUrl===''; text:'请选择道路或桥梁图像后开始检测'; color:'#5F7390'; font.pointSize:12*root.zoom }
                    DropArea { anchors.fill:parent; onDropped:function(drop){root.controller.dropFiles(drop.urls);drop.acceptProposedAction()} }
                }
                RowLayout { Layout.fillWidth:true; Layout.fillHeight:true; Layout.preferredHeight:220*root.zoom; Layout.minimumHeight:200*root.zoom; spacing:20*root.zoom
                    Card { heading:'检测结果日志'; accent:'#FF9F43'; Layout.fillWidth:true; Layout.preferredWidth:3; Layout.fillHeight:true; zoom:root.zoom
                        ScrollView { anchors.fill:parent; TextArea { readOnly:true; text:root.controller.logText; wrapMode:TextEdit.Wrap; color:'#102033'; font.pointSize:12*root.zoom; selectByMouse:true; onTextChanged:cursorPosition=length } }
                    }
                    Card { heading:'工作台状态'; accent:'#1FA97A'; Layout.fillWidth:true; Layout.preferredWidth:2; Layout.fillHeight:true; zoom:root.zoom
                        DataTable { anchors.fill:parent; zoom:root.zoom; objectName:'deviceTable'; rows:root.controller.deviceRows; columns:[{title:'序号',field:'@index',weight:.7},{title:'设备项',field:'name',weight:1.6},{title:'状态',field:'status',weight:2}] }
                    }
                }
            }
        }
    }
    }
}
