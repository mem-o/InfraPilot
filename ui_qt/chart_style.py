"""Shared Figure/Agg styling, retaining the legacy UiManager palette and sizes."""
from matplotlib import font_manager


def style_figure(figure, zoom=1.):
    """Mirror UiManager.apply_chart_style without importing its Tk UI layer."""
    available = {font.name for font in font_manager.fontManager.ttflist}
    family = next((name for name in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Noto Sans CJK SC', 'Noto Sans CJK JP', 'SimHei') if name in available), 'DejaVu Sans')
    figure.patch.set_facecolor('#FFFFFF')
    for axis in figure.axes:
        axis.set_facecolor('#F7FBFF')
        if axis.axison:
            axis.title.set_fontsize(max(12, int(14 * zoom))); axis.title.set_color('#102033')
            for label in (axis.xaxis.label, axis.yaxis.label):
                label.set_fontsize(max(10, int(11 * zoom))); label.set_color('#29405E')
            axis.tick_params(axis='both', colors='#5F7390', labelsize=max(9, int(10 * zoom)))
            for spine in axis.spines.values(): spine.set_color('#B8D5F2')
            axis.grid(True, linestyle='--', linewidth=max(.7, zoom * .8), color='#DCEAF7', alpha=.95)
        else:
            for spine in axis.spines.values(): spine.set_visible(False)
        for text in (axis.title, axis.xaxis.label, axis.yaxis.label, *axis.get_xticklabels(), *axis.get_yticklabels(), *axis.texts):
            text.set_fontfamily(family)
        for line in axis.lines:
            if line.get_color() in {'b', '#1f77b4', '#0000ff'}: line.set_color('#3A86FF')
            line.set_linewidth(max(1.4, round(2. * zoom, 2))); line.set_alpha(.95)
            line.set_markersize(max(4, int(5 * zoom)))
            if line.get_marker() not in (None, '', 'None'):
                line.set_markeredgecolor('#4FD1FF'); line.set_markeredgewidth(1.)
        for text in axis.texts:
            text.set_fontsize(max(10, int(11 * zoom))); text.set_color('#29405E')

        legend=axis.get_legend()
        if legend:
            legend.get_frame().set_facecolor('#FFFFFF')
            legend.get_frame().set_edgecolor('#D6E6F8')
            legend.get_frame().set_alpha(.98)
            for text in legend.get_texts():
                text.set_fontfamily(family)
                text.set_fontsize(max(9,int(10*zoom)))
                text.set_color('#29405E')
