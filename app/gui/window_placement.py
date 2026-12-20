"""Persist dashboard geometry and fit dialogs to the available desktop."""

from PyQt6.QtCore import QByteArray, QSettings, QSize
from PyQt6.QtWidgets import QWidget

from app.core.app_paths import user_root
from app.logs.logger import log_warning


_GEOMETRY_KEY = "dashboard/geometry"


def fit_dialog_to_screen(dialog: QWidget, minimum: QSize) -> None:
    """Fit the client area at show time, when Qt can measure the native frame."""
    if dialog.isMaximized() or dialog.isFullScreen():
        return
    frame = dialog.frameGeometry().size() - dialog.size()
    available = dialog.screen().availableGeometry().size() - frame
    if available.isEmpty():
        return
    dialog.setMinimumSize(minimum.boundedTo(available))
    dialog.resize(dialog.size().boundedTo(available))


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
