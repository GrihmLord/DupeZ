"""Keyboard behavior of the Help accordion with synthetic section titles."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.gui.panels import help_panel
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


def test_header_navigation_keeps_the_target_visible_and_sections_unchanged(layout_qapp):
    page = QScrollArea()
    page.setWidgetResizable(True)
    inner = QWidget()
    layout = QVBoxLayout(inner)
    sections = []
    for index in range(7):
        body = QLabel("Sample text")
        body.setFixedHeight(190)
        section = _CollapsibleSection(f"Topic {index}", body, start_open=index == 0)
        layout.addWidget(section)
        sections.append(section)
    layout.insertWidget(1, QPushButton("Unrelated action"))
    layout.addStretch()
    sections[1].hide()
    sections[2].setEnabled(False)
    page.setWidget(inner)
    headers = [section.findChild(QPushButton) for section in sections]
    try:
        page.resize(320, 185)
        page.show()
        page.activateWindow()
        headers[0].setFocus()
        layout_qapp.processEvents()
        assert page.verticalScrollBar().maximum() > 0
        current = headers[0]
        for key, index in (
            (Qt.Key.Key_Down, 3),
            (Qt.Key.Key_End, 6),
            (Qt.Key.Key_Down, 0),
            (Qt.Key.Key_Up, 6),
            (Qt.Key.Key_Home, 0),
        ):
            QTest.keyClick(current, key)
            layout_qapp.processEvents()
            current = headers[index]
            assert current.hasFocus()
            top_left = current.mapTo(page.viewport(), current.rect().topLeft())
            bounds = current.rect().translated(top_left)
            assert page.viewport().rect().contains(bounds)
            assert [h.isChecked() for h in headers] == [True] + [False] * 6
        sections[1].show()
        layout_qapp.processEvents()
        QTest.keyClick(current, Qt.Key.Key_Down)
        assert headers[1].hasFocus()
    finally:
        page.close()
        page.deleteLater()


def test_help_page_recovers_space_for_wrapped_headings(layout_qapp, monkeypatch):
    monkeypatch.setattr(help_panel, "_SECTIONS", [
        ("Choosing an appearance for a small screen", "Example body", True),
        ("More options", "More examples", False),
    ])
    page = help_panel.HelpPanel()
    scroll = page.findChild(QScrollArea)
    inner = scroll.widget()
    first, second = inner.findChildren(_CollapsibleSection)
    try:
        page.show()
        page.activateWindow()
        second._header.setFocus()
        assert not inner.autoFillBackground()
        assert not scroll.viewport().autoFillBackground()
        for width, margin in ((340, 12), (760, 24), (280, 12)):
            page.resize(width, 310)
            layout_qapp.processEvents()
            layout_qapp.processEvents()
            assert inner.layout().contentsMargins().left() == margin
            assert inner.width() == scroll.viewport().width()
            assert first._header.isChecked() and not second._header.isChecked()
            assert first._header.width() >= first._header.sizeHint().width()
            assert second._header.hasFocus()
    finally:
        page.close()
        page.deleteLater()
