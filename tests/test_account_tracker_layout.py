"""Compact account pages must scroll instead of hiding their controls."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QScrollArea  # noqa: E402

from app.gui.dayz_account_tracker import DayZAccountTracker  # noqa: E402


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
