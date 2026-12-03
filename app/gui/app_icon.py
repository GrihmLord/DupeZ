"""Load the desktop icon from the source tree or the frozen bundle."""

from PyQt6.QtGui import QIcon

from app.utils.helpers import get_resource_path


def load_app_icon() -> QIcon:
    for name in ("resources/dupez.ico", "resources/dupez.png", "assets/icon.ico"):
        icon = QIcon(get_resource_path(name))
        if icon.availableSizes():
            return icon
    return QIcon()
