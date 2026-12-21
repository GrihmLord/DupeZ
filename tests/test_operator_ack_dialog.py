"""Exercise the safety notice in isolation, without starting the app or storing consent."""

from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QScrollArea

from app.gui.operator_ack_dialog import OperatorAcknowledgementDialog


@pytest.mark.parametrize("width,height", [(320, 250), (360, 400), (640, 520)])
def test_short_screen_keeps_policy_readable_and_actions_visible(layout_qapp, monkeypatch, width, height):
    dialog = OperatorAcknowledgementDialog()
    area = QRect(-width, 40, width, height)
    screen = SimpleNamespace(availableGeometry=lambda: area)
    monkeypatch.setattr(dialog, "screen", lambda: screen)
    monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
    try:
        dialog.show()
        dialog.activateWindow()
        for _ in range(4):
            layout_qapp.processEvents()
        assert area.contains(dialog.frameGeometry())
        scroll = dialog.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum() == 0
        assert scroll.verticalScrollBar().value() == 0
        for label in scroll.findChildren(QLabel):
            assert label.height() >= label.heightForWidth(label.width()) > 0
        actions = dialog.findChild(QDialogButtonBox)
        assert len(actions.buttons()) == 2
        for button in actions.buttons():
            bounds = QRect(button.mapTo(dialog, QPoint()), button.size())
            assert dialog.rect().contains(bounds)
            assert bounds.top() >= scroll.geometry().bottom()
            assert button.width() >= button.minimumSizeHint().width()
        if height <= 250:
            assert scroll.verticalScrollBar().maximum() > 0
            QTest.keyClick(scroll, Qt.Key.Key_PageDown)
            assert scroll.verticalScrollBar().value() > 0
        assert not dialog.confirm_checkbox.isChecked()
        assert not dialog.continue_button.isEnabled()
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_keyboard_can_reach_checkbox_and_exit_without_consent(layout_qapp):
    dialog = OperatorAcknowledgementDialog()
    checkbox = dialog.confirm_checkbox
    original = checkbox.text()
    try:
        dialog.resize(320, 265)
        dialog.show()
        dialog.activateWindow()
        layout_qapp.processEvents()
        scroll = dialog.findChild(QScrollArea)
        scroll.setFocus()
        QTest.keyClick(scroll, Qt.Key.Key_Tab)
        for width in (320, 760, 340):
            dialog.resize(width, 285)
            for _ in range(4):
                layout_qapp.processEvents()
            assert checkbox.hasFocus()
            assert " ".join(checkbox.text().split()) == original
            assert checkbox.width() >= checkbox.minimumSizeHint().width()
            assert checkbox.height() >= checkbox.minimumSizeHint().height()
            bounds = QRect(checkbox.mapTo(scroll.viewport(), QPoint()), checkbox.size())
            assert scroll.viewport().rect().contains(bounds)
            assert not dialog.continue_button.isEnabled()
        QTest.keyClick(checkbox, Qt.Key.Key_Space)
        assert dialog.continue_button.isEnabled() and dialog.isVisible()
        QTest.keyClick(checkbox, Qt.Key.Key_Space)
        assert not dialog.continue_button.isEnabled()
        QTest.keyClick(checkbox, Qt.Key.Key_Escape)
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert not dialog.isVisible()
    finally:
        dialog.reject()
        dialog.deleteLater()
