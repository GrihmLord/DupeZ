"""Round-trip the desktop placement using an isolated Qt settings file."""

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QByteArray, QRect, QSettings, Qt
from PyQt6.QtWidgets import QApplication, QWidget

from app.gui.window_placement import restore_window_geometry, save_window_geometry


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
    rectangle = QRect(50, 75, 480, 360)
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
