import QtQuick
import QtQuick.Controls
Button {
    id: root
    property real zoom: 1
    property bool soft: false
    property bool ghost: false
    padding: 7; leftPadding: 12; rightPadding: 12
    font.pointSize: Math.max(12, Math.round(13 * zoom)); font.bold: true
    implicitWidth: metrics.textWidth(text) + leftPadding + rightPadding + 4
    implicitHeight: metrics.lineHeight + topPadding + bottomPadding + 4
    AILegacyMetrics { id: metrics; font: root.font }
    contentItem: Text {
        text: root.text; font: root.font
        color: !root.enabled ? '#9AAAC0' : root.soft || root.ghost ? '#3B618A' : '#FFFFFF'
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        color: !root.enabled ? '#E4EDF7' : root.ghost ? (root.hovered ? '#F7FBFF' : '#FFFFFF') : root.soft ? (root.hovered ? '#E8F1FF' : '#F2F8FF') : (root.down ? '#256DFF' : root.hovered ? '#2F7BFF' : '#3A86FF')
        border.color: root.soft ? '#C9DCF3' : root.ghost ? '#D6E6F8' : '#87B9FF'
        border.width: 1
    }
}
