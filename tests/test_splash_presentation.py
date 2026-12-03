"""Test the startup card without running any initialization services."""

from __future__ import annotations

import pytest
from PyQt6 import sip
from PyQt6.QtCore import Qt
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
