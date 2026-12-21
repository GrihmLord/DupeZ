"""Offscreen layout and keyboard checks using ordinary Qt controls."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from app.gui.responsive_grid import ResponsiveGrid


def _settle(app):
    # A child layout request can trigger another pass on the containing page.
    for _ in range(3):
        app.processEvents()


@pytest.fixture
def page(layout_qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    buttons = [QPushButton(text) for text in "ABCD"]
    for button in buttons:
        button.setMinimumWidth(100)
    grid = ResponsiveGrid(buttons, (4, 3, 2))
    layout.addWidget(grid)
    window.resize(335, 180)
    window.show()
    window.activateWindow()
    _settle(layout_qapp)
    try:
        yield window, grid, buttons
    finally:
        window.close()
        window.deleteLater()


def test_hidden_button_reflows_without_changing_focus_or_tab_order(page, layout_qapp):
    window, grid, (first, second, third, last) = page
    assert first.y() < last.y()
    original_height = grid.minimumHeight()
    first.setFocus()
    second.hide()
    _settle(layout_qapp)
    assert second.isHidden()
    assert first.y() == third.y() == last.y()
    assert grid.minimumHeight() < original_height
    assert first.hasFocus()
    QTest.keyClick(first, Qt.Key.Key_Tab)
    assert third.hasFocus()

    second.setMinimumWidth(500)
    window.resize(340, 180)
    _settle(layout_qapp)
    assert first.y() == third.y() == last.y()
    window.resize(220, 180)
    _settle(layout_qapp)
    assert first.y() == third.y() < last.y()
    assert third.hasFocus()

    second.setMinimumWidth(100)
    second.show()
    _settle(layout_qapp)
    assert first.y() == second.y() < third.y() == last.y()
    assert third.hasFocus()
    QTest.keyClick(third, Qt.Key.Key_Backtab)
    assert second.hasFocus()


def test_retained_hidden_space_and_empty_grid(page, layout_qapp):
    _, grid, buttons = page
    second = buttons[1]
    policy = second.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    second.setSizePolicy(policy)
    second.hide()
    _settle(layout_qapp)
    assert buttons[0].y() < buttons[-1].y()
    policy.setRetainSizeWhenHidden(False)
    second.setSizePolicy(policy)
    for button in buttons:
        button.hide()
    _settle(layout_qapp)
    assert grid.minimumHeight() == 0
    second.show()
    _settle(layout_qapp)
    assert second.isVisible()
    assert grid.minimumHeight() >= second.minimumSizeHint().height()


def test_initially_hidden_button_returns_to_original_tab_position(layout_qapp):
    first, second, third = (QPushButton(text) for text in "ABC")
    second.hide()
    grid = ResponsiveGrid([first, second, third], (3,))
    grid.resize(400, 100)
    grid.show()
    grid.activateWindow()
    try:
        _settle(layout_qapp)
        assert second.isHidden()
        assert first.y() == third.y()
        second.show()
        _settle(layout_qapp)
        assert first.x() < second.x() < third.x()
        first.setFocus()
        QTest.keyClick(first, Qt.Key.Key_Tab)
        assert second.hasFocus()
    finally:
        grid.close()
        grid.deleteLater()


def test_label_change_reflows_without_window_resize(page, layout_qapp):
    window, _, (first, second, third, last) = page
    window.resize(450, 180)
    _settle(layout_qapp)
    assert first.y() == last.y()
    second.setText("W" * 20)
    _settle(layout_qapp)
    assert first.y() < last.y()
    assert second.width() >= second.minimumSizeHint().width()
    second.setText("B")
    _settle(layout_qapp)
    assert first.y() == second.y() == third.y() == last.y()
