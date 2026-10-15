import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import 'components'
ScaleWindow {
    id: root; objectName:'legacyHome'
    title:'桥路慧检——基于视觉识别与振动频谱分析的土木设施智能检测平台'
    baseWidth:1200; baseHeight:860; minimumWidth:980; minimumHeight:720
    ScrollView { id:page; objectName:"pageScroll"; anchors.fill:parent; clip:true; contentWidth:Math.max(availableWidth,980*root.zoom); contentHeight:Math.max(availableHeight,720*root.zoom); padding:24*root.zoom
    ColumnLayout { objectName:"pageContent"; width:page.contentWidth; height:page.contentHeight; spacing:16*root.zoom
        Card { Layout.fillWidth:true; Layout.preferredHeight:230*root.zoom; Layout.maximumHeight:230*root.zoom; zoom:root.zoom
            ColumnLayout { anchors.fill:parent; spacing:10*root.zoom
                Label { Layout.fillWidth:true; text:'桥路慧检\n基于视觉识别与振动频谱分析的土木设施智能检测平台'; color:'#102033'; font.pointSize:32*root.zoom; font.bold:true; wrapMode:Text.Wrap }
                Label { Layout.fillWidth:true; text:'面向道路、桥梁、索力与养护决策场景的一体化智能检测平台，集成视觉识别、频谱分析与业务工作区协同能力。'; color:'#5F7390'; wrapMode:Text.Wrap; font.pointSize:12*root.zoom }
                Rectangle { Layout.fillWidth:true; height:1; color:'#D6E6F8' }
            }
        }
        RowLayout { Layout.fillWidth:true; Layout.maximumHeight:56*root.zoom
            Label { Layout.fillWidth:true; text:'工作入口总览'; font.pointSize:22*root.zoom; font.bold:true; color:'#102033' }
            ActionButton { text:'资产工作区预览'; soft:true; zoom:root.zoom; onClicked:root.controller.openRole('workspace') }
        }
        GridLayout { columns:2; Layout.fillWidth:true; Layout.fillHeight:true; rowSpacing:20*root.zoom; columnSpacing:20*root.zoom; uniformCellWidths:true; uniformCellHeights:true
            Repeater { model:[{name:'决策者仪表盘',desc:'风险预警、方案对比与本地决策下发',role:'decision',color:'#3A86FF'},{name:'管理员控制台',desc:'本地能力清单、预算阈值设置与运行状态监控',role:'admin',color:'#708AAB'},{name:'检测人员工作台',desc:'采集、预览、现场检测与记录导出的一体化操作台',role:'inspector',color:'#1FA97A'},{name:'工程师分析平台',desc:'桥梁、隧道、索力与道路算法模块的统一入口',role:'engineer',color:'#FF9F43'}]
                Card { required property var modelData; Layout.fillWidth:true; Layout.fillHeight:true; accent:modelData.color; zoom:root.zoom
                    ColumnLayout { anchors.fill:parent; spacing:10*root.zoom
                        Label { Layout.fillWidth:true; text:modelData.name; font.pointSize:22*root.zoom; font.bold:true; color:'#102033'; wrapMode:Text.Wrap }
                        Label { Layout.fillWidth:true; Layout.fillHeight:true; Layout.maximumWidth:Math.max(240,root.width*.22); text:modelData.desc; color:'#5F7390'; font.pointSize:12*root.zoom; wrapMode:Text.Wrap }
                        ActionButton { objectName:'open-'+modelData.role; Layout.alignment:Qt.AlignRight; Layout.bottomMargin:16*root.zoom; text:'进入工作区'; accent:modelData.color; zoom:root.zoom; onClicked:root.controller.openRole(modelData.role) }
                    }
                }
            }
        }
    }
    }
}
