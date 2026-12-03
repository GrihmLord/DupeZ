"""Compact account pages must scroll instead of hiding their controls."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QFontDatabase  # noqa: E402
from PyQt6.QtWidgets import QApplication, QScrollArea  # noqa: E402

from app.gui.dayz_account_tracker import DayZAccountTracker  # noqa: E402


def test_compact_tracker_keeps_controls_and_table_reachable(monkeypatch):
    app = QApplication.instance() or QApplication([])
    previous_theme = app.styleSheet()
    font_ids = []
    # Sandboxed Windows offscreen Qt can have no registered system fonts.
    # Register local Segoe fonts so the layout uses the real desktop metrics.
    if os.name == "nt":
        font_dir = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf"):
            font_path = font_dir / name
            if font_path.is_file():
                font_ids.append(QFontDatabase.addApplicationFont(str(font_path)))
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
        for font_id in font_ids:
            if font_id >= 0:
                QFontDatabase.removeApplicationFont(font_id)
