"""Compact account pages must scroll instead of hiding their controls."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QWheelEvent  # noqa: E402
from PyQt6.QtTest import QSignalSpy, QTest  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QComboBox, QDialog, QLineEdit, QPushButton, QScrollArea, QTextEdit,
)

from app.gui.dayz_account_tracker import DayZAccountTracker  # noqa: E402


def _settle(app):
    for _ in range(5):
        app.processEvents()


def test_long_selection_does_not_widen_the_workspace(monkeypatch, layout_qapp):
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    try:
        name = "W" * 90
        tracker.accounts = [{"account": name, "updated_at": "2025-03-03T18:30:00"}, {"account": "Bob"}]
        tracker._setup_account_table()
        tracker.resize(340, 360)
        tracker.show()
        _settle(layout_qapp)
        page = tracker.findChild(QScrollArea, "account_workspace_scroll")
        item = tracker.account_table.findItems(name, Qt.MatchFlag.MatchExactly)[0]
        tracker.account_table.setCurrentItem(item)
        _settle(layout_qapp)
        status = tracker.status_label
        assert status.text() == f"Selected: {name}"
        assert tracker.last_modified_label.text()
        assert page.horizontalScrollBar().maximum() == 0
        assert page.widget().width() == page.viewport().width()
        assert status.height() >= status.heightForWidth(status.width()) > 2 * status.fontMetrics().height()
        tracker.account_table.setCurrentItem(tracker.account_table.findItems("Bob", Qt.MatchFlag.MatchExactly)[0])
        assert not tracker.last_modified_label.text()
    finally:
        tracker.close()
        tracker.deleteLater()


def test_table_focus_survives_compact_reflow(monkeypatch, layout_qapp):
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    try:
        tracker.accounts = [{"account": "Sample"}]
        tracker._setup_account_table()
        tracker.resize(710, 416)
        tracker.show()
        tracker.activateWindow()
        _settle(layout_qapp)
        page = tracker.findChild(QScrollArea, "account_workspace_scroll")
        table = tracker.account_table
        tracker.value_filter_combo.setFocus()
        QTest.keyClick(tracker.value_filter_combo, Qt.Key.Key_Tab)
        for width in (710, 330, 620, 340):
            tracker.resize(width, 320)
            _settle(layout_qapp)
            assert table.hasFocus()
            bounds = table.rect().translated(table.mapTo(page.viewport(), QPoint()))
            assert page.viewport().rect().contains(bounds)
        page.verticalScrollBar().setValue(0)
        tracker.resize(540, 380)
        _settle(layout_qapp)
        assert page.verticalScrollBar().value() == 0
    finally:
        tracker.close()
        tracker.deleteLater()


def test_editor_scrolls_fields_above_fixed_actions(monkeypatch, layout_qapp):
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    dialogs = []

    def inspect(dialog):
        dialogs.append(dialog)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect)
    try:
        assert tracker._show_account_dialog() is None
        (dialog,) = dialogs
        dialog.show()
        dialog.resize(340, 330)
        _settle(layout_qapp)
        assert (dialog.width(), dialog.height()) == (340, 330)
        page = dialog.findChild(QScrollArea)
        assert page.verticalScrollBar().maximum() > 0
        assert page.widget().width() <= page.viewport().width()
        page.ensureWidgetVisible(page.findChildren(QTextEdit)[-1], 0, 0)
        _settle(layout_qapp)
        assert page.verticalScrollBar().value() > 0
        for button in dialog.findChildren(QPushButton):
            assert button.y() >= page.geometry().bottom()
            assert dialog.rect().contains(button.geometry())
    finally:
        for dialog in dialogs:
            dialog.reject()
        tracker.close()
        tracker.deleteLater()


@pytest.fixture
def bulk_dialog(monkeypatch, layout_qapp):
    """Reject before executing any operation, then exercise just the form."""
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    tracker.accounts = [{"account": "Sample"}]
    dialogs = []

    def inspect(dialog):
        dialogs.append(dialog)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect)
    try:
        tracker._show_bulk_operations()
        (dialog,) = dialogs
        dialog.show()
        dialog.activateWindow()
        dialog.resize(320, 300)
        _settle(layout_qapp)
        yield dialog
    finally:
        for dialog in dialogs:
            dialog.reject()
        tracker.close()
        tracker.deleteLater()


def test_bulk_dialog_scrolls_conditional_fields_above_actions(bulk_dialog, layout_qapp):
    dialog = bulk_dialog
    scope, status, operation, value = dialog.findChildren(QComboBox)
    scope.setCurrentText("Filtered by Status")
    scope.setFocus()
    _settle(layout_qapp)
    assert (dialog.width(), dialog.height()) == (320, 300)
    page = dialog.findChild(QScrollArea)
    assert page.verticalScrollBar().maximum() > 0
    for expected in (status, operation, value):
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
        _settle(layout_qapp)
        assert expected.hasFocus()
        bounds = expected.rect().translated(expected.mapTo(page.viewport(), QPoint()))
        assert page.viewport().rect().contains(bounds)
    operation.setCurrentText("Set Location")
    field = next(edit for edit in dialog.findChildren(QLineEdit) if edit.isVisible())
    field.setText("Sample")
    field.setFocus()
    for width, height in ((620, 520), (320, 300), (360, 330)):
        dialog.resize(width, height)
        _settle(layout_qapp)
        assert field.hasFocus() and field.text() == "Sample"
        assert page.horizontalScrollBar().maximum() == 0
        assert page.viewport().rect().contains(field.rect().translated(field.mapTo(page.viewport(), QPoint())))
        for button in dialog.findChildren(QPushButton):
            assert dialog.rect().contains(button.geometry())
            assert button.y() > page.geometry().bottom()
    next(button for button in dialog.findChildren(QPushButton) if button.text() == "Cancel").click()
    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected


def test_bulk_dialog_wheel_moves_page_without_changing_operation(bulk_dialog, layout_qapp):
    dialog = bulk_dialog
    scope, _, operation, _ = dialog.findChildren(QComboBox)
    scope.setCurrentText("Filtered by Status")
    scope.setFocus()
    _settle(layout_qapp)
    center = operation.rect().center()
    wheel = QWheelEvent(
        QPointF(center), QPointF(operation.mapToGlobal(center)), QPoint(), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    layout_qapp.sendEvent(operation, wheel)
    _settle(layout_qapp)
    assert operation.currentText() == "Change Status"
    assert dialog.findChild(QScrollArea).verticalScrollBar().value() > 0


def test_bulk_dialog_enter_in_editor_does_not_submit(bulk_dialog):
    dialog = bulk_dialog
    accepted = QSignalSpy(dialog.accepted)
    _, _, operation, value = dialog.findChildren(QComboBox)
    value.setFocus()
    QTest.keyClick(value, Qt.Key.Key_Enter)
    assert dialog.isVisible() and len(accepted) == 0
    operation.setCurrentText("Set Location")
    field = next(edit for edit in dialog.findChildren(QLineEdit) if edit.isVisible())
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert dialog.isVisible() and len(accepted) == 0
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected


def test_filtering_accounts_preserves_compact_wrapping(monkeypatch, layout_qapp):
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    try:
        table = tracker.account_table
        assert table.wordWrap()
        table.setWordWrap(False)
        for sample_rows in ([{}], [], [{}, {}]):
            tracker._setup_account_table(sample_rows)
            assert table.rowCount() == len(sample_rows)
            assert not table.wordWrap()
    finally:
        tracker.close()
        tracker.deleteLater()


def test_only_table_columns_scroll_horizontally_in_narrow_windows(monkeypatch, layout_qapp):
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    previous = layout_qapp.styleSheet()
    try:
        tracker.show()
        page = tracker.findChild(QScrollArea, "account_workspace_scroll")
        for theme in ("dark", "light", "hacker", "rainbow"):
            layout_qapp.setStyleSheet(
                (Path(__file__).resolve().parents[1] / f"app/themes/{theme}.qss").read_text(encoding="utf-8")
            )
            for width in (328, 410, 710, 328):
                tracker.resize(width, 350)
                for _ in range(3):
                    layout_qapp.processEvents()
                assert page.widget().width() <= page.viewport().width(), (width, theme)
                assert page.horizontalScrollBar().maximum() == 0
                assert tracker.account_table.horizontalScrollBar().maximum() > 0
                for item in (
                    tracker.search_input, tracker.refresh_btn, tracker._all_chip,
                    tracker.map_filter_combo, tracker.value_filter_combo,
                    tracker.offline_label, tracker.account_table,
                ):
                    # Qt scrolls a line edit to the caret rectangle, inside the padded control.
                    page.ensureWidgetVisible(item, 0, 20)
                    layout_qapp.processEvents()
                    assert page.viewport().rect().contains(item.mapTo(page.viewport(), QPoint()))
                    assert page.viewport().rect().contains(item.mapTo(page.viewport(), item.rect().bottomRight()))
    finally:
        tracker.close()
        tracker.deleteLater()
        layout_qapp.setStyleSheet(previous)


def test_compact_tracker_keeps_controls_and_table_reachable(monkeypatch, layout_qapp):
    app = layout_qapp
    previous_theme = app.styleSheet()
    app.setStyleSheet(
        (Path(__file__).resolve().parents[1] / "app/themes/dark.qss").read_text(encoding="utf-8")
    )
    monkeypatch.setattr(DayZAccountTracker, "_load_accounts", lambda self: None)
    tracker = DayZAccountTracker()
    try:
        tracker.resize(710, 416)
        tracker.show()
        app.processEvents()
        scroll = tracker.findChild(QScrollArea, "account_workspace_scroll")
        assert scroll is not None
        assert tracker.width() == 710
        assert tracker.height() == 416
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.horizontalScrollBar().maximum() == 0

        viewport = scroll.viewport()
        controls = [
            tracker.add_account_btn, tracker.edit_account_btn, tracker.duplicate_btn,
            tracker.delete_account_btn, tracker.bulk_ops_btn, tracker.upload_btn,
            tracker.export_csv_btn, tracker.template_btn, tracker.clear_table_btn,
            tracker.refresh_btn, tracker.search_input,
        ]
        for control in controls:
            assert control.height() >= control.sizeHint().height()
            assert viewport.rect().contains(control.mapTo(viewport, QPoint(0, 0)))
            assert viewport.rect().contains(
                control.mapTo(viewport, control.rect().bottomRight())
            )

        table = tracker.account_table
        scroll.ensureWidgetVisible(table, 0, 0)
        app.processEvents()
        assert table.height() >= 240
        assert table.viewport().height() >= 160
        assert viewport.rect().contains(table.mapTo(viewport, QPoint(0, 0)))
        assert viewport.rect().contains(table.mapTo(viewport, table.rect().bottomRight()))
        assert table.horizontalScrollBar().maximum() > 0
    finally:
        tracker.close()
        tracker.deleteLater()
        app.setStyleSheet(previous_theme)
