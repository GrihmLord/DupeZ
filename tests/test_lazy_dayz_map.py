from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.gui.lazy_dayz_map import LazyDayZMapGUI
from app.gui import lazy_dayz_map as lazy_module
from app.gui.manual_map_notice import ManualMapNotice


@pytest.fixture(autouse=True)
def reviewed_runtime(monkeypatch):
    monkeypatch.setattr(lazy_module, "assess_webengine_security", lambda: SimpleNamespace(allowed=True, reason=""))


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance() or QApplication(["dupez-lazy-map-tests"])
    return app


def test_map_factory_is_deferred_until_requested(qapp: QApplication) -> None:
    calls: list[int] = []

    def factory() -> QWidget:
        calls.append(1)
        return QLabel("map-ready")

    lazy = LazyDayZMapGUI(map_factory=factory)

    assert calls == []
    assert lazy.is_loaded is False
    assert lazy.webengine_status == "deferred"

    assert lazy.load_now() is True
    assert calls == [1]
    assert lazy.is_loaded is True
    assert lazy.webengine_ready is False

    # Repeated tab activations must not create another Chromium instance.
    assert lazy.load_now() is True
    assert calls == [1]

    lazy.deleteLater()
    qapp.processEvents()


def test_ready_state_delegates_to_loaded_map(qapp: QApplication) -> None:
    class ReadyMap(QWidget):
        webengine_ready = True

    lazy = LazyDayZMapGUI(map_factory=ReadyMap)

    assert lazy.webengine_ready is False
    assert lazy.load_now() is True
    assert lazy.webengine_ready is True
    assert lazy.webengine_status == "ready"

    lazy.deleteLater()
    qapp.processEvents()


def test_failed_initialization_can_retry_without_restart(qapp: QApplication) -> None:
    attempts: list[str] = []

    def failing_factory() -> QWidget:
        attempts.append("failed")
        raise RuntimeError("simulated QtWebEngine failure")

    lazy = LazyDayZMapGUI(map_factory=failing_factory)

    assert lazy.load_now() is False
    assert attempts == ["failed"]
    assert lazy.is_loaded is False
    assert lazy.webengine_status == "failed"
    assert lazy._retry.isVisible() is False  # parent is not shown in headless CI
    assert "simulated QtWebEngine failure" in lazy._status.text()

    def working_factory() -> QWidget:
        attempts.append("loaded")
        return QWidget()

    lazy._map_factory = working_factory
    lazy.retry()

    assert attempts == ["failed", "loaded"]
    assert lazy.is_loaded is True

    lazy.deleteLater()
    qapp.processEvents()


def test_failure_status_is_current_inside_dashboard_callback(qapp: QApplication) -> None:
    def failing_factory() -> QWidget:
        raise RuntimeError("simulated map initialization failure")

    lazy = LazyDayZMapGUI(map_factory=failing_factory)
    observed = []
    lazy.webengineStatusChanged.connect(
        lambda status: observed.append((status, lazy.webengine_status))
    )
    try:
        assert lazy.load_now() is False
        assert observed == [("failed", "failed")]
    finally:
        lazy.deleteLater()
        qapp.processEvents()


def test_manual_url_fits_on_the_first_frame_when_readiness_is_announced(
    layout_qapp, monkeypatch,
) -> None:
    monkeypatch.setattr(
        lazy_module, "assess_webengine_security",
        lambda: SimpleNamespace(allowed=False, reason="This build omits the embedded browser."),
    )
    lazy = LazyDayZMapGUI()
    lazy.resize(710, 416)
    sizes = []

    def record_size(_status):
        label = lazy._status
        sizes.append((lazy.manual_url_ready, label.height(), label.heightForWidth(label.width())))

    lazy.webengineStatusChanged.connect(record_size)
    try:
        lazy.show()
        layout_qapp.processEvents()
        assert len(sizes) == 1
        ready, actual, required = sizes[0]
        assert ready and actual >= required > 0
    finally:
        lazy.close()
        lazy.deleteLater()
        layout_qapp.processEvents()


def test_manual_notice_can_scroll_on_short_narrow_pages(layout_qapp, monkeypatch):
    reason = "This build omits the embedded browser runtime. Use the manual browser URL."
    monkeypatch.setattr(
        lazy_module, "assess_webengine_security",
        lambda: SimpleNamespace(allowed=False, reason=reason),
    )
    lazy = LazyDayZMapGUI(map_factory=lambda: pytest.fail("Unexpected browser construction"))
    lazy.resize(340, 225)
    try:
        lazy.show()
        layout_qapp.processEvents()
        label = lazy._status
        original = label.text()
        assert reason in original
        assert label.height() >= label.heightForWidth(label.width()) > 0
        scroll = lazy.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert label.focusPolicy() & Qt.FocusPolicy.TabFocus
        for width, height in ((300, 160), (710, 416), (340, 225)):
            lazy.resize(width, height)
            layout_qapp.processEvents()
            assert lazy.manual_url_ready and not lazy.webengine_ready
            assert label.text() == original
            assert label.height() >= label.heightForWidth(label.width()) > 0
            assert scroll.horizontalScrollBar().maximum() == 0
            assert not label.openExternalLinks()
            label.select_address()
            assert label.selectedText() == "https://izurvive.com/chernarusplussatmap"
            if height == 160:
                QTest.keyClick(label, Qt.Key.Key_PageDown)
                assert scroll.verticalScrollBar().value() > 0
        lazy.load_now()
        assert lazy.manual_url_ready
        assert len(lazy.findChildren(QScrollArea)) == 1
    finally:
        lazy.close()
        lazy.deleteLater()
        layout_qapp.processEvents()


def test_notice_selects_the_whole_unicode_address_and_ignores_other_text(layout_qapp):
    label = ManualMapNotice()
    address = "https://example.invalid/📐/sample"
    try:
        label.show_address("📍 Example only.", address)
        label.select_address()
        assert label.selectedText() == address
        assert label.selected_address_y() is not None
        label.show_address("📍 Example only.", address)
        assert label.selectedText() == address
        label.show_address("Example only.", "https://example.invalid/other")
        assert not label.hasSelectedText()
        label.setSelection(0, 4)
        assert label.selected_address_y() is None
        label.show_address("Example only.", address, "Close the preview.")
        label.select_address()
        assert label.selected_address_y() is None
        assert not label.hasSelectedText()
    finally:
        label.deleteLater()


def test_keyboard_focus_reveals_the_address_on_short_pages(layout_qapp, monkeypatch):
    reason = "This browser is unavailable. " * 6
    monkeypatch.setattr(
        lazy_module, "assess_webengine_security",
        lambda: SimpleNamespace(allowed=False, reason=reason),
    )
    window = QWidget()
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    previous, following = QPushButton("Previous"), QPushButton("Following")
    page = LazyDayZMapGUI(map_factory=lambda: pytest.fail("Unexpected browser construction"))
    for widget in (previous, page, following):
        layout.addWidget(widget)
    try:
        window.resize(360, 180)
        window.show()
        window.activateWindow()
        layout_qapp.processEvents()
        label = page._status
        scroll = page.findChild(QScrollArea)
        assert scroll.verticalScrollBar().maximum() > 0
        for source, key in ((previous, Qt.Key.Key_Tab), (following, Qt.Key.Key_Backtab)):
            source.setFocus()
            scroll.verticalScrollBar().setValue(0)
            QTest.keyClick(source, key)
            for width in (360, 320, 540, 360):
                window.resize(width, 180)
                for _ in range(4):
                    layout_qapp.processEvents()
                assert label.hasFocus()
                assert label.selectedText() == "https://izurvive.com/chernarusplussatmap"
                # The address occupies its own line after the wrapped instructions.
                metrics = label.fontMetrics()
                through_address = label.text().split(label.selectedText())[0] + label.selectedText()
                lines = metrics.boundingRect(
                    label.contentsRect(), Qt.TextFlag.TextWordWrap, through_address
                )
                bottom = label.mapTo(scroll.viewport(), QPoint(0, lines.bottom())).y()
                assert metrics.height() <= bottom < scroll.viewport().height()
            QTest.keyClick(label, Qt.Key.Key_PageUp)
            scroll.verticalScrollBar().setValue(0)
            layout_qapp.processEvents()
            assert scroll.verticalScrollBar().value() == 0
    finally:
        window.close()
        window.deleteLater()


def test_denied_retry_reports_mounted_manual_url_after_factory_failure(
    qapp: QApplication, monkeypatch,
) -> None:
    calls = []

    def failing_factory() -> QWidget:
        calls.append("attempt")
        raise RuntimeError("simulated map initialization failure")

    lazy = LazyDayZMapGUI(map_factory=failing_factory)
    try:
        assert lazy.load_now() is False
        assert lazy.webengine_status == "failed"
        monkeypatch.setattr(
            lazy_module, "assess_webengine_security",
            lambda: SimpleNamespace(allowed=False, reason="Embedded browser unavailable."),
        )
        observed = []
        lazy.webengineStatusChanged.connect(
            lambda status: observed.append((status, lazy.manual_url_ready))
        )
        lazy.retry()
        assert observed == [("unavailable", True)]
        assert lazy.manual_url_ready
        assert not lazy.webengine_ready
        assert lazy._retry.isHidden()
        assert calls == ["attempt"]
    finally:
        lazy.deleteLater()
        qapp.processEvents()
