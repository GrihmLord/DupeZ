"""Test dialog placement and dashboard geometry with isolated Qt settings."""

import gc
from types import SimpleNamespace
from weakref import ref

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QByteArray, QRect, QSettings, QSize, Qt
from PyQt6.QtWidgets import QApplication, QWidget

from app.gui.window_placement import fit_dialog_to_screen, restore_window_geometry, save_window_geometry


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    opened = []

    def make_window():
        widget = QWidget()
        widget.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        opened.append(widget)
        return widget

    yield app, make_window
    for widget in opened:
        sip.delete(widget)


@pytest.mark.parametrize("maximized", [False, True])
@pytest.mark.parametrize("minimized", [False, True])
def test_restores_geometry_and_maximized_state_without_opening_minimized(windows, maximized, minimized):
    app, make_window = windows
    original = make_window()
    # At 200% scaling the virtual desktop is only 400 logical pixels wide.
    # Use an in-bounds position so this tests a round trip, not Qt's clamping.
    available = original.screen().availableGeometry().adjusted(24, 48, -24, -24)
    rectangle = QRect(50, 75, 480, 360).intersected(available)
    assert not rectangle.isEmpty()
    original.setGeometry(rectangle)
    original.show()
    if maximized:
        original.showMaximized()
    app.processEvents()
    if minimized:
        original.showMinimized()
        app.processEvents()
    save_window_geometry(original)

    reopened = make_window()
    restore_window_geometry(reopened)
    reopened.show()
    app.processEvents()
    assert reopened.isVisible()
    assert not reopened.isMinimized()
    assert reopened.isMaximized() is maximized
    if maximized:
        reopened.showNormal()
        app.processEvents()
    assert reopened.geometry() == rectangle


def test_offscreen_geometry_returns_to_the_available_work_area(windows):
    app, make_window = windows
    original = make_window()
    original.setGeometry(-5000, -5000, 480, 360)
    save_window_geometry(original)

    reopened = make_window()
    restore_window_geometry(reopened)
    reopened.show()
    app.processEvents()
    assert reopened.screen().availableGeometry().contains(reopened.geometry())


@pytest.mark.parametrize("invalid", ["not a byte array", QByteArray(b"invalid geometry")])
def test_malformed_geometry_keeps_the_default_placement(windows, tmp_path, invalid):
    settings = QSettings(str(tmp_path / "config" / "window.ini"), QSettings.Format.IniFormat)
    settings.setValue("dashboard/geometry", invalid)
    settings.sync()

    _, make_window = windows
    widget = make_window()
    rectangle = QRect(30, 45, 520, 380)
    widget.setGeometry(rectangle)
    restore_window_geometry(widget)
    assert widget.geometry() == rectangle
    assert not widget.isMaximized()


@pytest.mark.parametrize(
    ("area", "client", "expected"),
    [
        (QRect(-1280, 40, 1280, 860), QRect(-220, 520, 480, 420), QRect(-496, 440, 496, 460)),
        (QRect(1120, -500, 800, 660), QRect(1080, -490, 480, 420), QRect(1120, -500, 496, 460)),
        (QRect(60, 40, 320, 350), QRect(300, 180, 480, 420), QRect(60, 40, 320, 350)),
        (QRect(60, 40, 900, 620), QRect(200, 50, 480, 420), QRect(192, 40, 496, 460)),
        (QRect(60, 40, 900, 620), QRect(478, 120, 480, 420), QRect(464, 88, 496, 460)),
        (QRect(60, 40, 900, 620), QRect(200, 120, 480, 420), QRect(192, 88, 496, 460)),
    ],
    ids=["negative-origin", "offset-origin", "smaller-than-minimum", "title-bar", "right-border", "already-visible"],
)
def test_dialog_keeps_its_frame_on_screen_when_reopened(windows, monkeypatch, area, client, expected):
    app, make_window = windows
    dialog = make_window()
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
    dialog.setGeometry(client)
    for _ in range(2):
        dialog.show()
        fit_dialog_to_screen(dialog, QSize(360, 400))
        app.processEvents()
        assert dialog.frameGeometry() == expected
        assert area.contains(dialog.frameGeometry())
        dialog.hide()


@pytest.mark.parametrize("mode", ["no-screen", "minimized", "maximized", "full-screen"])
def test_dialog_preserves_geometry_when_fitting_is_unavailable(windows, monkeypatch, mode):
    app, make_window = windows
    dialog = make_window()
    if mode == "minimized":
        dialog.showMinimized()
    elif mode == "maximized":
        dialog.showMaximized()
    elif mode == "full-screen":
        dialog.showFullScreen()
    else:
        dialog.show()
        monkeypatch.setattr(dialog, "screen", lambda: None)
    app.processEvents()
    before = dialog.geometry(), dialog.minimumSize(), dialog.windowState()
    fit_dialog_to_screen(dialog, QSize(360, 400))
    app.processEvents()
    assert (dialog.geometry(), dialog.minimumSize(), dialog.windowState()) == before


@pytest.mark.parametrize("state", ["visible", "hidden", "deleted"])
def test_only_visible_dialog_is_corrected_after_native_frame_shift(layout_qapp, monkeypatch, state):
    dialog = QWidget()
    dialog.setWindowFlags(Qt.WindowType.FramelessWindowHint)
    area = QRect(10, 30, 340, 280)
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    try:
        dialog.setGeometry(480, 32, 320, 240)
        dialog.show()
        fit_dialog_to_screen(dialog, QSize(300, 200))
        assert area.contains(dialog.frameGeometry())
        dialog.move(dialog.pos().x() + 2, dialog.pos().y())
        layout_qapp.processEvents()
        if state == "hidden":
            dialog.hide()
        elif state == "deleted":
            sip.delete(dialog)
        for _ in range(3):
            layout_qapp.processEvents()
        if state != "deleted":
            assert area.contains(dialog.frameGeometry()) == (state == "visible")
    finally:
        if not sip.isdeleted(dialog):
            sip.delete(dialog)


def test_pending_frame_check_does_not_retain_a_closed_dialog(layout_qapp):
    # Drop the last Python reference between the timer and the queued Qt slot.
    # Calling deleteLater here would conceal a retained callback on Python 3.12.
    def close_before_recheck():
        dialog = QWidget()
        dialog.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        dialog.screen = lambda: SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 320, 260))
        dialog.setGeometry(400, 35, 330, 280)
        dialog.show()
        fit_dialog_to_screen(dialog, QSize(300, 240))
        layout_qapp.processEvents()
        dialog.close()
        return ref(dialog)

    for _ in range(3):
        closed = close_before_recheck()
        gc.collect()
        assert closed() is None
        layout_qapp.processEvents()
