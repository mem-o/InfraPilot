import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import 'components'
ScaleWindow {
    onZoomChanged: if(controller)controller.setZoom(zoom)
    id:root; objectName:'decisionWindow'; title:'决策者仪表盘（决策场景）'; baseWidth:1200; baseHeight:800; minimumWidth:980; minimumHeight:720
    property string selectedPlan:''
    Component.onCompleted:controller.refresh()
    Dialog { id:confirm; title:root.controller.confirmationKind==='migration'?'业务数据库升级':'确认下发'; modal:true; anchors.centerIn:parent; width:Math.min(root.width-48,650*root.zoom); standardButtons:Dialog.Yes|Dialog.No
        property string token:''
        contentItem:Label { text:root.controller.confirmationText; wrapMode:Text.Wrap; font.pointSize:12*root.zoom }
        onAccepted:root.controller.confirmApproval(token)
        onRejected:root.controller.cancelApproval()
    }
    Connections { target:root.controller
        function onConfirmationRequested(){confirm.token=root.controller.confirmationToken;confirm.open()}
        function onChanged(){if(!root.controller.canApprove)root.selectedPlan=''}
    }
    ScrollView { id:page; objectName:"pageScroll"; anchors.fill:parent; clip:true; contentWidth:Math.max(availableWidth,980*root.zoom); contentHeight:Math.max(availableHeight,720*root.zoom); padding:24*root.zoom
    ColumnLayout { objectName:"pageContent"; width:page.contentWidth; height:page.contentHeight; spacing:16*root.zoom
        RowLayout { Layout.fillWidth:true; Layout.preferredHeight:100*root.zoom; Layout.maximumHeight:100*root.zoom; spacing:14*root.zoom
            Card { heading:'告警总线'; accent:'#FF9F43'; Layout.fillWidth:true; Layout.fillHeight:true; zoom:root.zoom
                Label { anchors.fill:parent; text:root.controller.alertText; color:root.controller.alertColor; wrapMode:Text.Wrap; font.pointSize:12*root.zoom; font.bold:true }
            }
            ActionButton { text:'返回主界面'; soft:true; accent:'#708AAB'; zoom:root.zoom; onClicked:root.close() }
        }
        Card { heading:'养护方案对比（月度预算：'+root.controller.budget+' 万）'; Layout.fillWidth:true; Layout.preferredHeight:330*root.zoom; Layout.maximumHeight:330*root.zoom; zoom:root.zoom
            DataTable { objectName:'planTable'; anchors.fill:parent; zoom:root.zoom; rows:root.controller.planRows; onSelected:function(row){root.selectedPlan=row.plan_id}; columns:[{title:'方案编号',field:'plan_id',weight:1.1},{title:'方案名称',field:'plan_name',weight:1.4},{title:'预计成本(万)',field:'estimated_cost',weight:1},{title:'风险降低率(%)',field:'risk_reduction',weight:1.2},{title:'主导病害',field:'dominant_label',weight:1.4},{title:'优先级',field:'priority',weight:.8}] }
        }
        RowLayout { Layout.fillWidth:true; Layout.fillHeight:true; Layout.minimumHeight:280*root.zoom; spacing:14*root.zoom
            Card { heading:'最近 7 天风险趋势'; Layout.fillWidth:true; Layout.preferredWidth:2; Layout.fillHeight:true; zoom:root.zoom
                Image { anchors.fill:parent; source:root.controller.imageUrl; onWidthChanged:root.controller.resizeChart(width,height); onHeightChanged:root.controller.resizeChart(width,height); fillMode:Image.PreserveAspectFit; cache:false; asynchronous:true }
            }
            Card { heading:'决策操作控制台'; accent:'#FF9F43'; Layout.fillWidth:true; Layout.preferredWidth:1; Layout.fillHeight:true; zoom:root.zoom
                ColumnLayout { anchors.fill:parent; spacing:14*root.zoom
                    Label { Layout.fillWidth:true; text:'基于最近 30 天待处理检测记录生成本地方案。\n当前月度预算：'+root.controller.budget+' 万 | 风险关注阈值：'+root.controller.threshold+' 分。'; wrapMode:Text.Wrap; color:'#5F7390'; font.pointSize:12*root.zoom }
                    ActionButton { objectName:'approvePlan'; text:'批准方案并下发'; Layout.fillWidth:true; accent:'#1FA97A'; zoom:root.zoom; enabled:root.controller.canApprove; onClicked:root.controller.requestApproval(root.selectedPlan) }
                    ActionButton { objectName:'openAIAnalysis'; text:'DeepSeek 养护分析'; Layout.fillWidth:true; soft:true; zoom:root.zoom; onClicked:root.controller.openAnalysis() }
                    Item { Layout.fillHeight:true }
                }
            }
        }
    }
    }
}
