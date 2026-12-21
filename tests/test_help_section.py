"""Keyboard behavior and reflow of the Help accordion with synthetic topics."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget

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


def _settle_topics(app):
    # Rich-text size, wrapped headings and the outer scrollbar reflow in turn.
    for _ in range(8):
        app.processEvents()


@pytest.mark.parametrize("template", [
    "<p><b>Example</b></p><code>{}</code>",
    "<table><tr><td>Name</td><td>{}</td></tr></table>",
])
def test_rich_body_wraps_without_clipping_or_inner_scrolling(layout_qapp, monkeypatch, template):
    value = "LongUnicodeExample" * 12 + "📐"
    monkeypatch.setattr(help_panel, "_SECTIONS", [("Colors", template.format(value), True)])
    page = help_panel.HelpPanel()
    scroll = page.findChild(QScrollArea)
    inner = scroll.widget()
    try:
        page.show()
        heights = []
        for width in (304, 760, 304):
            page.resize(width, 210)
            _settle_topics(layout_qapp)
            assert inner.width() == scroll.viewport().width()
            body = inner.findChild(QTextEdit)
            assert body.isReadOnly() and body.focusPolicy() == Qt.FocusPolicy.NoFocus
            assert value in body.toPlainText()
            assert body.horizontalScrollBar().maximum() == 0
            assert body.verticalScrollBar().maximum() == 0
            heights.append(body.height())
        assert heights[0] == heights[2] > heights[1]
    finally:
        page.close()
        page.deleteLater()


@pytest.mark.parametrize("background", [False, True])
def test_expanding_last_topic_reveals_body_and_keeps_keyboard_focus(layout_qapp, monkeypatch, background):
    monkeypatch.setattr(help_panel, "_SECTIONS", [
        (f"Choosing a color for a small screen, example {i}", "Example text " * 120, False)
        for i in range(7)
    ])
    page = help_panel.HelpPanel()
    scroll = page.findChild(QScrollArea)
    first, *_, last = scroll.widget().findChildren(_CollapsibleSection)
    try:
        page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, background)
        page.resize(304, 210)
        page.show()
        if not background:
            page.activateWindow()
        first._header.setFocus()
        _settle_topics(layout_qapp)
        QTest.keyClick(first._header, Qt.Key.Key_End)
        QTest.keyClick(last._header, Qt.Key.Key_Return)
        for width, height in ((304, 210), (760, 340), (304, 200), (304, 170)):
            page.resize(width, height)
            _settle_topics(layout_qapp)
            header = last._header
            assert page.focusWidget() is header and header.isChecked()
            top = header.mapTo(scroll.viewport(), header.rect().topLeft()).y()
            assert top >= 0
            assert top + header.height() + 40 <= scroll.viewport().height()
        bar = scroll.verticalScrollBar()
        position = bar.value()
        QTest.keyClick(header, Qt.Key.Key_PageDown)
        layout_qapp.processEvents()
        assert bar.value() > position
        QTest.keyClick(header, Qt.Key.Key_PageUp)
        layout_qapp.processEvents()
        assert bar.value() == position
        QTest.keyClick(header, Qt.Key.Key_PageDown)
        layout_qapp.processEvents()
        reading_position = bar.value()
        page.resize(304, 200)
        _settle_topics(layout_qapp)
        assert bar.value() == reading_position
        QTest.keyClick(header, Qt.Key.Key_Space)
        _settle_topics(layout_qapp)
        assert page.focusWidget() is header and not header.isChecked()
        assert not header.visibleRegion().isEmpty()
    finally:
        page.close()
        page.deleteLater()
