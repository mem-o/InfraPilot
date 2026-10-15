import QtQuick
import QtQuick.Controls
Rectangle {
    id: root
    property string heading: ''
    property color accent: '#4FD1FF'
    property real zoom: 1
    default property alias body: host.data
    color: '#FFFFFF'; border.color: '#D6E6F8'; border.width: 1
    Rectangle { width: parent.width; height: 4; color: root.accent }
    Label { id: title; x: 18*root.zoom; y: 14*root.zoom; width: parent.width-36*root.zoom; visible: root.heading!==''; text: root.heading; color: '#102033'; font.pointSize: 16*root.zoom; font.bold: true; wrapMode: Text.Wrap }
    Item { id: host; anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; leftMargin: 18*root.zoom; rightMargin: 18*root.zoom; topMargin: root.heading!==''?title.y+title.implicitHeight+12*root.zoom:18*root.zoom; bottomMargin: 18*root.zoom } }
}
