import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Rectangle {
    id: root; objectName: "dataTable"
    property var rows: []
    property var columns: []
    property real zoom: 1
    property int selectedIndex: -1
    signal selected(var row)
    color: '#FFFFFF'; border.color: '#D6E6F8'; clip: true
    ColumnLayout { anchors.fill: parent; spacing: 0
        RowLayout { objectName: "dataTableHeader"; Layout.fillWidth: true; Layout.preferredHeight: 38*root.zoom; Layout.minimumHeight: 38*root.zoom; Layout.maximumHeight: 38*root.zoom; spacing: 0
            Repeater { model: root.columns
                Rectangle { required property var modelData; Layout.fillWidth: true; Layout.preferredWidth: modelData.weight||1; Layout.fillHeight: true; color:'#F1F7FE'
                    Label { anchors.fill: parent; anchors.margins: 6; text: modelData.title; color:'#29405E'; font.pointSize: 11*root.zoom; font.bold: true; wrapMode:Text.Wrap; verticalAlignment: Text.AlignVCenter }
                }
            }
        }
        ListView { id: list; objectName: "dataTableRows"; Layout.fillHeight: true; Layout.fillWidth: true; model: root.rows; clip:true; ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle { id: row; required property var modelData; required property int index
                width: list.width; height: 32*root.zoom; color:index===root.selectedIndex?'#D8F4FF':index%2?'#F7FBFF':'#FFFFFF'
                RowLayout { id: rowContent; anchors.fill: parent; spacing:0
                    Repeater { model: root.columns
                        Label { required property var modelData; Layout.fillWidth:true; Layout.preferredWidth:modelData.weight||1; Layout.fillHeight:true; padding:7*root.zoom; text:modelData.field==='@index'?String(row.index+1):String(row.modelData[modelData.field]??''); color:'#102033'; font.pointSize:11*root.zoom; wrapMode:Text.Wrap; verticalAlignment:Text.AlignVCenter }
                    }
                }
                MouseArea { anchors.fill:parent; onClicked:{root.selectedIndex=row.index;root.selected(row.modelData)} }
            }
        }
    }
}
