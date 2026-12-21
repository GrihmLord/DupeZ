"""Persist dashboard geometry and fit dialogs to the available desktop."""

from PyQt6.QtCore import QByteArray, QPoint, QRect, QSettings, QSize, Qt, QTimer, pyqtSlot
from PyQt6.QtWidgets import QWidget

from app.core.app_paths import user_root
from app.logs.logger import log_warning


_GEOMETRY_KEY = "dashboard/geometry"


def fit_dialog_to_screen(dialog: QWidget, minimum: QSize) -> None:
    """Keep the full native frame within the current screen's work area at show time."""
    if dialog.isMinimized() or dialog.isMaximized() or dialog.isFullScreen():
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

    if _contain_frame(dialog, area):
        _FrameCheck(dialog)


class _FrameCheck(QTimer):
    """Recheck once after Qt delivers the native window's initial move events."""

    def __init__(self, dialog: QWidget) -> None:
        super().__init__(dialog)
        self.setSingleShot(True)
        # Parent both the timer and its queued receiver to the dialog. Closing
        # it early must discard the callback without retaining its wrapper.
        self.timeout.connect(self._check, Qt.ConnectionType.QueuedConnection)
        self.start(0)

    @pyqtSlot()
    def _check(self) -> None:
        self.deleteLater()
        dialog = self.parent()
        if not dialog.isVisible() or dialog.isMinimized() or dialog.isMaximized() or dialog.isFullScreen():
            return
        screen = dialog.screen()
        if screen is not None:
            _contain_frame(dialog, screen.availableGeometry())


def _contain_frame(dialog: QWidget, area: QRect) -> bool:
    """Translate only the overflow, preserving the user's placement on each axis."""
    if area.isEmpty():
        return False
    frame = dialog.frameGeometry()
    dx = max(area.left() - frame.left(), min(0, area.right() - frame.right()))
    dy = max(area.top() - frame.top(), min(0, area.bottom() - frame.bottom()))
    if dx or dy:
        dialog.move(dialog.pos() + QPoint(dx, dy))
        return True
    return False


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
