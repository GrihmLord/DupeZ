"""Keyboard behavior of the Help accordion with synthetic section titles."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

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


@pytest.mark.parametrize("title", [
    "Window settings & appearance at higher display scales",
    "Keep Unicode text 📐 and R&D names intact on narrow screens",
    "LongUnbrokenExample" * 3,
])
def test_help_title_wraps_without_widening_the_page(layout_qapp, title):
    page = QScrollArea()
    page.setWidgetResizable(True)
    inner = QWidget()
    layout = QVBoxLayout(inner)
    layout.setContentsMargins(24, 12, 24, 12)
    section = _CollapsibleSection(title, QLabel("Sample text"))
    layout.addWidget(section)
    layout.addStretch()
    page.setWidget(inner)
    header = section.findChild(QPushButton)
    try:
        page.resize(360, 420)
        page.show()
        for width in (360, 400, 960, 360):
            page.resize(width, 420)
            layout_qapp.processEvents()
            layout_qapp.processEvents()
            assert page.horizontalScrollBar().maximum() == 0
            assert ("\n" in header.text()) == (width < 500)
            shown = header.text().strip()[1:].replace("&&", "&")
            assert "".join(shown.split()) == "".join(title.split())
            assert header.accessibleName() == f"{title} help section"
            assert header.shortcut().isEmpty()
            assert header.height() >= header.sizeHint().height()
            assert header.width() >= header.sizeHint().width()
    finally:
        page.close()
        page.deleteLater()


def test_enter_toggles_only_the_focused_section(layout_qapp):
    page = QWidget()
    layout = QVBoxLayout(page)
    first = _CollapsibleSection("Window layout", QLabel("One"))
    second = _CollapsibleSection("Colors", QLabel("Two"))
    layout.addWidget(first)
    layout.addWidget(second)
    try:
        page.show()
        page.activateWindow()
        layout_qapp.processEvents()
        header = second.findChild(QPushButton)
        header.setFocus()
        for key, expanded in ((Qt.Key.Key_Return, True), (Qt.Key.Key_Enter, False)):
            QTest.keyClick(header, key)
            assert header.isChecked() is expanded
            assert header.hasFocus()
            assert not first.findChild(QPushButton).isChecked()
    finally:
        page.close()
        page.deleteLater()
