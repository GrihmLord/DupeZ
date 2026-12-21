"""Persist dashboard geometry and fit dialogs to the available desktop."""

from PyQt6.QtCore import QByteArray, QPoint, QSettings, QSize
from PyQt6.QtWidgets import QWidget

from app.core.app_paths import user_root
from app.logs.logger import log_warning


_GEOMETRY_KEY = "dashboard/geometry"


def fit_dialog_to_screen(dialog: QWidget, minimum: QSize) -> None:
    """Keep the full native frame within the current screen's work area at show time."""
    if dialog.isMaximized() or dialog.isFullScreen():
        return
    screen = dialog.screen()
    if screen is None:
        return
    area = screen.availableGeometry()
    decorations = dialog.frameGeometry().size() - dialog.size()
    available = area.size() - decorations
    if available.isEmpty():
        return
    dialog.setMinimumSize(minimum.boundedTo(available))
    dialog.resize(dialog.size().boundedTo(available))

    # Translate only the overflow, preserving the user's placement on each axis.
    frame = dialog.frameGeometry()
    dx = max(area.left() - frame.left(), min(0, area.right() - frame.right()))
    dy = max(area.top() - frame.top(), min(0, area.bottom() - frame.bottom()))
    if dx or dy:
        dialog.move(dialog.pos() + QPoint(dx, dy))


def _window_settings() -> QSettings:
    path = user_root() / "config" / "window.ini"
    return QSettings(str(path), QSettings.Format.IniFormat)


def restore_window_geometry(window: QWidget) -> None:
    settings = _window_settings()
    geometry = settings.value(_GEOMETRY_KEY)
    if isinstance(geometry, QByteArray) and not geometry.isEmpty():
        window.restoreGeometry(geometry)


def save_window_geometry(window: QWidget) -> None:
    settings = _window_settings()
    settings.setValue(_GEOMETRY_KEY, window.saveGeometry())
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        log_warning("Could not save dashboard window placement")
