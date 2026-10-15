"""Independent Qt Quick frontend; never imports the legacy Tk entry point."""

from PySide6.QtQuickControls2 import QQuickStyle

# Page/controller imports may precede app.py in independent embedding/tests.
QQuickStyle.setStyle('Basic')
