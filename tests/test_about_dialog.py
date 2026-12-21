"""Regression tests for the About dialog with no application services."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent, QRect, QSize, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QScrollArea, QVBoxLayout,
)

from app.gui.app_icon import load_app_icon
from app.gui import dashboard
from app.gui.dashboard import DupeZDashboard, _AboutDialog


def test_long_about_version_retains_full_identifier_after_reflow(layout_qapp, monkeypatch):
    build = "5.8.0-preview.20261221+" + "123456789abcdef" * 2
    monkeypatch.setattr(dashboard, "CURRENT_VERSION", build)
    dialog = _AboutDialog()
    dialog.setWindowIcon(load_app_icon())
    DupeZDashboard._about_build_header(QVBoxLayout(dialog), dialog)
    try:
        dialog.resize(360, 340)
        dialog.show()
        version = dialog.findChild(QLabel, "shell_version")
        for width in (360, 920, 400):
            dialog.resize(width, 340)
            layout_qapp.processEvents()
            assert version.toolTip() == version.accessibleName() == f"v{build}"
            assert version.fontMetrics().horizontalAdvance(version.text()) <= version.width()
            assert (version.text() == f"v{build}") == (width == 920)
            assert version.text().startswith("v5.") and version.text().endswith("def")
            assert dialog.rect().contains(dialog.findChild(QPushButton).geometry())
    finally:
        dialog.close()
        dialog.deleteLater()


def test_about_header_close_button_is_accessible_and_functional() -> None:
    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    layout = QVBoxLayout(dialog)

    DupeZDashboard._about_build_header(layout, dialog)

    close_buttons = [
        button
        for button in dialog.findChildren(QPushButton)
        if button.accessibleName() == "Close About DupeZ"
    ]
    assert len(close_buttons) == 1

    dialog.setResult(QDialog.DialogCode.Accepted)
    close_buttons[0].click()
    app.processEvents()

    assert dialog.result() == QDialog.DialogCode.Rejected


@pytest.mark.parametrize("width,height", [(320, 260), (360, 400), (440, 520)])
def test_about_fits_small_work_area_and_wraps_details(layout_qapp, monkeypatch, width, height):
    class AboutHost(QMainWindow):
        _show_about = DupeZDashboard._show_about
        _about_build_header = staticmethod(DupeZDashboard._about_build_header)
        _about_build_info_block = staticmethod(DupeZDashboard._about_build_info_block)
        _about_build_credits = staticmethod(DupeZDashboard._about_build_credits)
        _about_build_support = staticmethod(DupeZDashboard._about_build_support)

    host = AboutHost()
    host.setWindowIcon(load_app_icon())
    monkeypatch.setitem(
        sys.modules, "app.firewall_helper.feature_flag", SimpleNamespace(get_arch=lambda: "split"),
    )

    def inspect(dialog):
        area = QRect(-width, 20, width, height)
        monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
        monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
        dialog.show()
        dialog.activateWindow()
        layout_qapp.processEvents()
        assert dialog.size() == QSize(width - 16, height - 40)
        scroll = dialog.findChild(QScrollArea)
        rows = scroll.findChildren(QHBoxLayout, "about_fact")
        assert rows
        bar = scroll.verticalScrollBar()
        assert scroll.hasFocus()
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_PageDown)
        assert bar.value() > 0
        for control in (scroll, dialog.findChild(QPushButton)):
            control.setFocus()
            QTest.keyClick(control, Qt.Key.Key_End)
            assert bar.value() == bar.maximum() > 0
            QTest.keyClick(control, Qt.Key.Key_PageUp)
            assert bar.value() < bar.maximum()
            QTest.keyClick(control, Qt.Key.Key_Home)
            assert bar.value() == 0
            assert control.hasFocus()
        for target in (width - 16, 500, 360):
            dialog.resize(target, 360)
            layout_qapp.processEvents()
            assert dialog.width() == target
            assert scroll.horizontalScrollBar().maximum() == 0
            assert scroll.verticalScrollBar().maximum() > 0
            for row in rows:
                key, value = (row.itemAt(i).widget().geometry() for i in range(2))
                if target == 500:
                    assert key.right() < value.left()
                elif target <= 360:
                    assert key.bottom() < value.top()
            for label in scroll.findChildren(QLabel):
                if label.wordWrap():
                    assert label.height() >= label.heightForWidth(label.width())
            for button in dialog.findChildren(QPushButton):
                assert dialog.rect().contains(button.geometry())
                assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
        scroll.verticalScrollBar().setValue(0)
        QTest.keyClick(scroll, Qt.Key.Key_PageDown)
        assert scroll.verticalScrollBar().value() > 0
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", inspect)
    try:
        host._show_about()
    finally:
        host.deleteLater()
        layout_qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
