"""Keyboard behavior of the Help accordion with synthetic section titles."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton

from app.gui.panels.help_panel import _CollapsibleSection


@pytest.mark.parametrize("title", ["Window & appearance", "R&D"])
def test_literal_ampersands_do_not_register_help_shortcuts(layout_qapp, title):
    body = QLabel("Sample text")
    section = _CollapsibleSection(title, body)
    header = section.findChild(QPushButton)
    try:
        section.show()
        layout_qapp.processEvents()
        for step, expanded in enumerate((False, True, False)):
            if step:
                QTest.keyClick(header, Qt.Key.Key_Space)
            assert header.shortcut().isEmpty()
            assert header.text().endswith(title.replace("&", "&&"))
            assert header.accessibleName() == f"{title} help section"
            assert header.isChecked() is expanded
            assert body.isVisible() is expanded
    finally:
        section.close()
        section.deleteLater()
