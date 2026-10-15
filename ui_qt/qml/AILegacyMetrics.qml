import QtQuick
QtObject {
    id: root
    property font font
    property FontMetrics measured: FontMetrics { font: root.font }
    // Frozen T0 Tk 8.6 / Noto Sans CJK SC logical row extents. Qt's
    // fractional text metrics omit Tk's integer line rounding. Keep those
    // layout extents at the captured font sizes; other sizes use Qt metrics.
    readonly property var lineHeights: ({11:22, 12:24, 13:26, 14:28, 16:32, 18:35, 19:38, 22:44, 24:48, 33:65})
    readonly property real lineHeight: Math.max(measured.height,
        lineHeights[Math.round(font.pointSize)] !== undefined ? lineHeights[Math.round(font.pointSize)] : Math.ceil(measured.height))
    // Tk rounds glyph advances before packing a button. These are the T0
    // text widths, excluding its unchanged 12px padding and 2px inset/side.
    readonly property var textWidths: ({
        '应用设置': {13:68, 19:100}, '测试连接': {13:68, 19:100},
        '生成 AI 分析': {13:93, 14:102}, '读取上次分析': {13:102, 14:114},
        'DeepSeek 设置': {13:122, 14:134}, '导出 TXT': {13:71, 14:78}
    })
    function textWidth(text) {
        const sizes = textWidths[text]
        const captured = sizes ? sizes[Math.round(font.pointSize)] : undefined
        return captured !== undefined ? captured : Math.ceil(measured.advanceWidth(text))
    }
}
