import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Label {
    id: root
    // Tk Labels include two logical pixels on each side of the glyph box.
    // Preserve those extents instead of accumulating shorter Qt implicit rows.
    padding: 2
    verticalAlignment: Text.AlignVCenter
    Layout.preferredHeight: Math.max(contentHeight, metrics.lineHeight * lineCount) + topPadding + bottomPadding
    AILegacyMetrics { id: metrics; font: root.font }
}
