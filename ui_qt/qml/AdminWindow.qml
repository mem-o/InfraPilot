import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import 'components'
ScaleWindow {
    id:root; objectName:'adminWindow'; title:'管理员控制台（系统配置）'; baseWidth:1200; baseHeight:820; minimumWidth:1020; minimumHeight:760
    Component.onCompleted:controller.activate()
    ScrollView { id:page; objectName:"pageScroll"; anchors.fill:parent; clip:true; contentWidth:Math.max(availableWidth,980*root.zoom); contentHeight:Math.max(availableHeight,764*root.zoom); padding:24*root.zoom
    ColumnLayout { objectName:"pageContent"; width:page.contentWidth; height:page.contentHeight; spacing:16*root.zoom
        RowLayout { Layout.fillWidth:true; Layout.maximumHeight:100*root.zoom
            ColumnLayout { Layout.fillWidth:true
                Label { text:'系统管理与配置'; font.pointSize:32*root.zoom; font.bold:true; color:'#102033' }
                Label { text:'统一管理本地能力清单、预算阈值与运行状态。'; color:'#5F7390'; font.pointSize:12*root.zoom }
            }
            Item { Layout.fillWidth:true }
            ActionButton { objectName:'openAISettings'; text:'DeepSeek 设置'; soft:true; zoom:root.zoom; onClicked:root.controller.openSettings() }
            ActionButton { text:'返回主界面'; soft:true; accent:'#708AAB'; zoom:root.zoom; onClicked:root.close() }
        }
        RowLayout { Layout.fillWidth:true; Layout.preferredHeight:260*root.zoom; Layout.maximumHeight:260*root.zoom; spacing:20*root.zoom
            Card { heading:'本地能力清单'; objectName:'capabilityCard'; Layout.fillWidth:true; Layout.preferredWidth:837; Layout.fillHeight:true; zoom:root.zoom
                DataTable { anchors.fill:parent; zoom:root.zoom; rows:root.controller.capabilityRows; columns:[{title:'',field:'@index',weight:.5},{title:'能力',field:'name',weight:1.4},{title:'状态',field:'status',weight:.9},{title:'方式',field:'method',weight:1.2},{title:'说明',field:'note',weight:2.2}] }
            }
            Card { heading:'本地参数配置'; objectName:'configCard'; Layout.preferredWidth:275*root.zoom; Layout.minimumWidth:275*root.zoom; Layout.maximumWidth:275*root.zoom; Layout.fillHeight:true; zoom:root.zoom
                ColumnLayout { anchors.fill:parent; spacing:10*root.zoom
                    Label { text:'月度养护预算（万元）'; font.pointSize:13*root.zoom; font.bold:true }
                    RowLayout { Layout.fillWidth:true
                        TextField { id:budget; objectName:'budgetInput'; text:String(root.controller.budget); Layout.fillWidth:true; font.pointSize:12*root.zoom; selectByMouse:true }
                        ActionButton { text:'保存配置'; soft:true; zoom:root.zoom; onClicked:root.controller.saveBudget(budget.text) }
                    }
                    Label { text:'风险关注阈值（分）'; font.pointSize:13*root.zoom; font.bold:true }
                    RowLayout { Layout.fillWidth:true
                        TextField { id:threshold; objectName:'thresholdInput'; text:String(root.controller.threshold); Layout.fillWidth:true; font.pointSize:12*root.zoom; selectByMouse:true }
                        ActionButton { text:'保存配置'; soft:true; zoom:root.zoom; onClicked:root.controller.saveThreshold(threshold.text) }
                    }
                }
            }
        }
        Card { heading:'当前版本范围'; accent:'#FF9F43'; Layout.fillWidth:true; Layout.preferredHeight:128*root.zoom; Layout.maximumHeight:128*root.zoom; zoom:root.zoom
            Label { anchors.fill:parent; text:'• 当前版本仅支持单机本地业务流，不接外部审批系统。\n• 角色、用户、数据权限和插件生命周期管理未纳入本期实现。\n• 预算和风险阈值会直接影响决策页的方案过滤与风险关注提示。'; color:'#5F7390'; font.pointSize:11*root.zoom; wrapMode:Text.Wrap }
        }
        Card { heading:'系统运行状态'; accent:'#1FA97A'; Layout.fillWidth:true; Layout.fillHeight:true; Layout.minimumHeight:220*root.zoom; zoom:root.zoom
            DataTable { anchors.fill:parent; zoom:root.zoom; objectName:'statusTable'; rows:root.controller.statusRows; columns:[{title:'',field:'@index',weight:.5},{title:'监控项',field:'name',weight:1.8},{title:'状态',field:'status',weight:1},{title:'数值',field:'value',weight:1.6},{title:'最后更新',field:'updated_at',weight:2}] }
        }
    }
    }
}
