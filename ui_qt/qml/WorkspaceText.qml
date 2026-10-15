import QtQuick
import QtQuick.Controls

ScrollView {
    property alias text: area.text
    property alias placeholderText: area.placeholderText
    clip: true
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    TextArea {
        id: area
        readOnly: true
        selectByMouse: true
        wrapMode: TextEdit.Wrap
        textFormat: TextEdit.PlainText
        color: "#253f50"
        font.pixelSize: 12
        background: Rectangle { color: "#f6f9fa"; radius: 6 }
    }
}
