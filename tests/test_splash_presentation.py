"""Test the startup card without running any initialization services."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtWidgets import QApplication, QLabel

from app.__version__ import __version__
from app.gui.splash import DupeZSplash


@pytest.fixture
def splash(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    card = DupeZSplash()
    card.show()
    app.processEvents()
    try:
        yield card
    finally:
        card.close()
        sip.delete(card)


@pytest.mark.parametrize("work_area", [
    QRect(-360, 40, 360, 460),
    QRect(32, -520, 400, 520),
    QRect(0, 0, 360, 192),
    QRect(0, 0, 300, 168),
    QRect(16, 45, 960, 192),
    QRect(100, 30, 1024, 720),
])
def test_splash_fits_the_desktop_without_overlapping_status(layout_qapp, monkeypatch, work_area):
    screen = SimpleNamespace(availableGeometry=lambda: work_area)
    monkeypatch.setattr(DupeZSplash, "screen", lambda _: screen)
    card = DupeZSplash()
    try:
        card.show()
        card._set_status("Restoring your window layout and preparing the workspace for the next session...")
        card._set_progress(1.0)
        layout_qapp.processEvents()
        assert work_area.contains(card.frameGeometry())
        assert (card.frameGeometry().center() - work_area.center()).manhattanLength() <= 2
        logo = card.findChild(QLabel, "startup_icon")
        title = card.findChild(QLabel, "startup_title")
        version = card.findChild(QLabel, "startup_version")
        if work_area.width() < 500 or work_area.height() < 220:
            assert logo.width() < 64
            assert title.geometry().right() < version.geometry().left()
        else:
            assert card.size() == QSize(520, 230)
            assert logo.size() == QSize(64, 64)
            assert title.geometry().bottom() < version.geometry().top()
        status = card._status_label
        assert status.height() >= status.heightForWidth(status.width())
        assert card._percent_label.text() == "100%"
        for label in (title, version, card._percent_label):
            assert label.width() >= label.sizeHint().width()
            assert label.height() >= label.sizeHint().height()
        occupied = []
        for part in (logo, title, version, status, card._percent_label, card._progress_bar):
            assert card.rect().contains(part.geometry())
            assert not any(part.geometry().intersects(other) for other in occupied)
            occupied.append(part.geometry())
    finally:
        card.close()
        sip.delete(card)


def test_splash_keeps_status_and_progress_separate_in_a_narrow_window(splash):
    splash.setFixedSize(300, 210)
    splash._status_signal.emit("Checking administrator privileges while the workspace loads…")
    splash._progress_signal.emit(0.65)
    QApplication.processEvents()

    status = splash._status_label
    progress = splash._progress_bar
    assert splash.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert status.text().startswith("Checking administrator")
    assert status.wordWrap()
    assert status.geometry().right() < splash._percent_label.geometry().left()
    assert status.geometry().bottom() < progress.geometry().top()
    assert progress.value() == 65
    assert progress.accessibleName() == "Startup progress"
    assert splash._percent_label.text() == "65%"
    assert splash.findChild(QLabel, "startup_version").text() == f"v{__version__}"
    assert not splash.grab().isNull()


def test_splash_preserves_error_details_and_completion_callback(splash):
    completed = []
    splash._on_complete = lambda: completed.append(True)
    splash._progress_signal.emit(1.25)
    assert splash._progress_bar.value() == 100
    splash._progress_signal.emit(-0.1)
    assert splash._progress_bar.value() == 0

    detail = "Synthetic startup error with a detailed cause"
    splash._error_signal.emit(detail)
    splash._status_signal.emit("A late progress update")
    splash._done_signal.emit()

    assert splash.init_error == detail
    assert splash._status_label.text() == "Startup failed"
    assert splash._progress_bar.isHidden()
    assert splash._percent_label.isHidden()
    assert completed == [True]
