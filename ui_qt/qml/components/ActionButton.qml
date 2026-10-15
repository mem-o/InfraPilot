import QtQuick
import QtQuick.Controls
Button {
    id: root
    property color accent: '#3A86FF'
    property bool soft: false
    property real zoom: 1
    font.pointSize: 13*zoom; font.bold: true
    padding: 12*zoom; leftPadding: 18*zoom; rightPadding: 18*zoom
    contentItem: Text { text: root.text; font: root.font; color: !root.enabled?'#9AAAC0':root.soft?root.accent:'#FFFFFF'; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap }
    background: Rectangle { color: !root.enabled?'#E4EDF7':root.soft?(root.hovered?'#E5F0FF':'#F5FAFF'):(root.down?Qt.darker(root.accent,1.2):root.hovered?Qt.lighter(root.accent,1.08):root.accent); border.color: root.soft?'#D6E6F8':root.accent; border.width: 1 }
}
