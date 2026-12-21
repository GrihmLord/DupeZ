"""Test appearance changes with an isolated theme manager and settings file."""

import sys
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLabel, QMessageBox

from app.core.state import AppSettings, AppState
from app.gui.settings_dialog import SettingsDialog
from app.themes.theme_manager import ThemeManager


@pytest.fixture
def appearance(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    previous_stylesheet = app.styleSheet()
    manager = ThemeManager()
    manager.apply_theme("dark")
    monkeypatch.setattr(SettingsDialog, "_tm", staticmethod(lambda: manager))
    opened = []

    def open_dialog(settings=None, *, controller=None):
        dialog = SettingsDialog(settings or AppSettings(), controller=controller)
        opened.append(dialog)
        return dialog

    yield manager, open_dialog
    for dialog in opened:
        sip.delete(dialog)
    manager.stop_rainbow_mode()
    app.setStyleSheet(previous_stylesheet)


def test_opening_settings_does_not_apply_saved_appearance(appearance):
    manager, open_dialog = appearance
    dialog = open_dialog(AppSettings(theme="light", rainbow_speed=4.2))
    assert dialog.theme_combo.currentText() == "light"
    assert dialog.rainbow_speed_slider.value() == 42
    assert dialog.speed_label.text() == "4.2"
    assert dialog.rainbow_speed_slider.accessibleDescription() == "Current speed 4.2"
    assert manager.get_current_theme() == "dark"
    assert manager.get_rainbow_speed() == 2.0


def test_packaged_map_explains_manual_access_and_preserves_preference(appearance, monkeypatch):
    _, open_dialog = appearance
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("DUPEZ_MAP_RENDERER_TIER", "tier1_hw")
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(SettingsDialog, "_prompt_restart_for_renderer",
                        lambda *_args: pytest.fail("A manual map must not prompt for a restart"))
    saved = []
    dialog = open_dialog(AppSettings(map_renderer="software"),
                         controller=SimpleNamespace(update_settings=saved.append))
    page = dialog.tab_widget.widget(3)
    content = " ".join(label.text() for label in page.findChildren(QLabel))
    assert "Manual browser URL" in content
    assert "GPU hardware raster" not in content
    assert "prompt a restart" not in content
    assert dialog.map_renderer_combo is None
    dialog.reset_to_defaults()
    dialog.save_settings()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert len(saved) == 1 and saved[0].map_renderer == "software"


def test_source_settings_keep_renderer_preference_editable(appearance, monkeypatch):
    _, open_dialog = appearance
    monkeypatch.delattr(sys, "frozen", raising=False)
    dialog = open_dialog(AppSettings(map_renderer="software"))
    assert dialog.map_renderer_combo.currentText() == "software"
    dialog.map_renderer_combo.setCurrentText("auto")
    assert dialog._read_widgets_to_dict()["map_renderer"] == "auto"


@pytest.mark.parametrize("dismiss", ["cancel", "escape", "close"])
def test_dismissing_settings_reverts_the_theme_and_animation_speed(appearance, dismiss):
    manager, open_dialog = appearance
    manager.set_rainbow_speed(3.2)
    manager.apply_theme("light")
    dialog = open_dialog(AppSettings(theme="light", rainbow_speed=3.2))
    dialog.show()
    dialog.rainbow_speed_slider.setValue(74)
    dialog.start_rainbow_btn.click()
    assert manager.is_rainbow_active()

    if dismiss == "cancel":
        dialog.cancel_btn.click()
    elif dismiss == "escape":
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
    else:
        assert dialog.close()

    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.isVisible()
    assert manager.get_current_theme() == "light"
    assert manager.get_rainbow_speed() == 3.2
    assert not manager.is_rainbow_active()


def test_save_persists_rainbow_selection_and_speed(appearance, monkeypatch, tmp_path):
    manager, open_dialog = appearance
    config = tmp_path / "settings.json"
    state = AppState(str(config))

    def update_settings(new_settings):
        state.settings = new_settings
        assert state.save_settings()

    dialog = open_dialog(state.settings, controller=SimpleNamespace(update_settings=update_settings))
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    dialog.start_rainbow_btn.click()
    dialog.rainbow_speed_slider.setValue(51)
    assert dialog.rainbow_speed_slider.accessibleName() == "Rainbow animation speed in tenths"
    assert dialog.rainbow_speed_slider.accessibleDescription() == "Current speed 5.1"
    assert dialog.theme_combo.currentText() == "rainbow"
    dialog.save_settings()

    assert dialog.result() == QDialog.DialogCode.Accepted
    reloaded = AppState(str(config)).settings
    assert reloaded.theme == "rainbow"
    assert reloaded.rainbow_speed == 5.1
    assert manager.is_rainbow_active()
    reopened = open_dialog(reloaded)
    assert reopened.theme_combo.currentText() == "rainbow"
    assert reopened.speed_label.text() == "5.1"


def _wheel_down(control):
    center = control.rect().center()
    event = QWheelEvent(
        QPointF(center), QPointF(control.mapToGlobal(center)), QPoint(), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(control, event)
    QApplication.processEvents()


@pytest.mark.parametrize("index,name", [
    (0, "max_devices_spinbox"), (0, "log_level_combo"),
    (1, "ping_timeout_spinbox"), (2, "kill_switch_poll_interval_spinbox"),
    (5, "cache_duration_spinbox"),
])
def test_wheel_in_a_short_form_does_not_edit_unfocused_fields(appearance, index, name):
    _, open_dialog = appearance
    dialog = open_dialog()
    dialog.tab_widget.setCurrentIndex(index)
    dialog.show()
    dialog.activateWindow()
    dialog.setMinimumSize(304, 200)
    dialog.resize(304, 200)
    dialog.cancel_btn.setFocus()
    QApplication.processEvents()
    page = dialog.tab_widget.currentWidget()
    field = getattr(dialog, name)
    bar = page.verticalScrollBar()
    # Include the last row, where there is nowhere further to scroll.
    page.ensureWidgetVisible(field, 0, 0)
    before = bar.value()
    value = field.currentIndex if isinstance(field, QComboBox) else field.value
    initial = value()
    _wheel_down(field)
    assert value() == initial
    assert dialog.cancel_btn.hasFocus()
    assert bar.value() > before or before == bar.maximum()
    assert field.focusPolicy() == Qt.FocusPolicy.StrongFocus


def test_backtab_from_footer_reveals_last_field_on_every_page(layout_qapp, appearance):
    _, open_dialog = appearance
    dialog = open_dialog()
    dialog.show()
    dialog.activateWindow()
    dialog.setMinimumSize(304, 200)
    dialog.resize(304, 200)
    tabs = dialog.tab_widget
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        page = tabs.currentWidget()
        dialog.reset_btn.setFocus()
        layout_qapp.processEvents()
        page.verticalScrollBar().setValue(0)
        QTest.keyClick(dialog.reset_btn, Qt.Key.Key_Backtab)
        for _ in range(3):
            layout_qapp.processEvents()
        field = dialog.focusWidget()
        view = page.viewport()
        assert view.isAncestorOf(field), index
        assert view.rect().contains(field.rect().translated(field.mapTo(view, QPoint()))), index


@pytest.mark.parametrize("name", ["theme_combo", "rainbow_speed_slider", "refresh_interval_spinbox"])
def test_interface_wheel_scrolls_past_unfocused_controls(appearance, name):
    manager, open_dialog = appearance
    dialog = open_dialog()
    dialog.tab_widget.setCurrentIndex(3)
    dialog.resize(620, 480)
    dialog.show()
    dialog.activateWindow()
    dialog.refresh_interval_spinbox.setValue(120)
    dialog.cancel_btn.setFocus()
    QApplication.processEvents()
    page = dialog.tab_widget.currentWidget()
    control = getattr(dialog, name)
    page.ensureWidgetVisible(control)
    bar = page.verticalScrollBar()
    before = bar.value()
    assert before < bar.maximum() and not control.hasFocus()

    _wheel_down(control)
    assert manager.get_current_theme() == "dark"
    assert dialog.rainbow_speed_slider.value() == 20
    assert dialog.refresh_interval_spinbox.value() == 120
    assert bar.value() > before
    assert dialog.cancel_btn.hasFocus()

    control.setFocus()
    QApplication.processEvents()
    assert control.hasFocus()
    value = control.currentIndex if name == "theme_combo" else control.value
    old = value()
    _wheel_down(control)
    assert value() != old


def test_interface_speed_and_save_have_distinct_keyboard_shortcuts(appearance, monkeypatch):
    _, open_dialog = appearance
    monkeypatch.setattr(SettingsDialog, "save_settings", lambda self: self.accept())
    dialog = open_dialog()
    dialog.tab_widget.setCurrentIndex(3)
    dialog.show()
    dialog.activateWindow()
    QApplication.processEvents()
    dialog.theme_combo.setFocus()
    saved = QSignalSpy(dialog.accepted)
    QTest.keyClick(dialog, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
    assert dialog.rainbow_speed_slider.hasFocus()
    assert not saved
    QTest.keyClick(dialog, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier)
    assert saved or saved.wait(1000)
    assert len(saved) == 1


@pytest.mark.parametrize("previous", ["light", "hacker"])
def test_stopping_rainbow_restores_the_last_preview_before_save(
    appearance, monkeypatch, tmp_path, previous,
):
    manager, open_dialog = appearance
    config = tmp_path / "settings.json"
    state = AppState(str(config))

    def update_settings(settings):
        state.settings = settings
        assert state.save_settings()

    monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
    dialog = open_dialog(state.settings, controller=SimpleNamespace(update_settings=update_settings))
    dialog.theme_combo.setCurrentText(previous)
    dialog.start_rainbow_btn.click()
    dialog.rainbow_theme_btn.click()
    dialog.stop_rainbow_btn.click()
    assert not manager.is_rainbow_active()
    assert manager.get_current_theme() == previous
    assert dialog.theme_combo.currentText() == previous
    dialog.save_settings()
    assert AppState(str(config)).settings.theme == previous


def test_failed_save_can_still_revert_the_preview(appearance, monkeypatch):
    manager, open_dialog = appearance

    def update_settings(_settings):
        raise OSError("settings file unavailable")

    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *_args: errors.append(True))
    dialog = open_dialog(controller=SimpleNamespace(update_settings=update_settings))
    dialog.apply_theme("light")
    dialog.save_settings()
    assert errors == [True]
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert manager.get_current_theme() == "light"

    dialog.reject()
    assert manager.get_current_theme() == "dark"


@pytest.mark.parametrize("theme", ["dark", "light", "hacker", "rainbow"])
def test_appearance_actions_reflow_without_horizontal_scrolling(layout_qapp, appearance, theme):
    manager, open_dialog = appearance
    manager.apply_theme(theme)
    dialog = open_dialog(AppSettings(theme=theme))
    dialog.tab_widget.setCurrentIndex(3)
    dialog.show()
    page = dialog.tab_widget.currentWidget()
    buttons = list(dialog._theme_buttons.values())
    for width, rows in ((400, 2), (360, 2), (860, 1), (400, 2)):
        dialog.resize(width, 520)
        if theme == "rainbow":
            manager.update_rainbow_colors()
        for _ in range(3):
            QApplication.processEvents()
        assert dialog.width() == width
        assert page.horizontalScrollBar().maximum() == 0
        assert len({button.mapTo(page, QPoint()).y() for button in buttons}) == rows
        assert [b.accessibleName() for b in buttons if b.isChecked()] == [theme.title()]
        for button in [*buttons, dialog.start_rainbow_btn, dialog.stop_rainbow_btn]:
            assert button.isVisible()
            assert button.width() >= button.minimumSizeHint().width()
            assert button.parentWidget().rect().contains(button.geometry())
    dialog.light_theme_btn.click()
    assert dialog.theme_combo.currentText() == "light"
    dialog.start_rainbow_btn.click()
    assert manager.is_rainbow_active()
    dialog.stop_rainbow_btn.click()
    assert manager.get_current_theme() == "light"


def test_unavailable_theme_is_not_an_option(appearance):
    manager, open_dialog = appearance
    manager.theme_styles.pop("light")
    dialog = open_dialog(AppSettings(theme="light"))
    assert dialog.theme_combo.findText("light") == -1
    assert dialog.theme_combo.currentText() == "dark"
    assert dialog.dark_theme_btn.isChecked()


def test_quick_theme_selection_tracks_the_preference_and_live_preview(appearance):
    manager, open_dialog = appearance
    dialog = open_dialog(AppSettings(theme="light"))
    names = ("dark", "light", "hacker", "rainbow")

    def check_selection(expected):
        assert dialog.theme_combo.currentText() == expected
        for name in names:
            button = getattr(dialog, f"{name}_theme_btn")
            assert button.isChecked() == (name == expected)
            assert button.text().startswith("✓") == button.isChecked()
            assert button.accessibleName() == name.title()
            assert not button.autoDefault()

    check_selection("light")
    assert manager.get_current_theme() == "dark"
    dialog.light_theme_btn.click()
    check_selection("light")
    assert manager.get_current_theme() == "light"
    dialog.theme_combo.setCurrentText("hacker")
    check_selection("hacker")
    dialog.start_rainbow_btn.click()
    check_selection("rainbow")
    dialog.stop_rainbow_btn.click()
    check_selection("hacker")
    dialog.dark_theme_btn.click()
    check_selection("dark")


def test_enter_activates_only_the_focused_settings_button(appearance, monkeypatch):
    manager, open_dialog = appearance
    dialog = open_dialog()
    dialog.tab_widget.setCurrentIndex(3)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("Unexpected reset"))
    dialog.show()
    dialog.activateWindow()
    QApplication.processEvents()
    dialog.theme_combo.setCurrentText("light")
    for field in (dialog.theme_combo, dialog.rainbow_speed_slider, dialog.refresh_interval_spinbox):
        field.setFocus()
        assert field.hasFocus()
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            QTest.keyClick(field, key)
            assert manager.get_current_theme() == "light"
            assert dialog.isVisible()
    dialog.hacker_theme_btn.setFocus()
    QTest.keyClick(dialog.hacker_theme_btn, Qt.Key.Key_Return)
    assert manager.get_current_theme() == "hacker"
    dialog.cancel_btn.setFocus()
    QTest.keyClick(dialog.cancel_btn, Qt.Key.Key_Enter)
    assert not dialog.isVisible()
    assert manager.get_current_theme() == "dark"


@pytest.mark.parametrize("width,height", [(360, 460), (400, 520), (800, 560)])
def test_small_desktop_keeps_settings_actions_in_view(appearance, monkeypatch, width, height):
    _, open_dialog = appearance
    dialog = open_dialog()
    area = QRect(0, 0, width, height)
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    dialog.tab_widget.setCurrentIndex(3)
    dialog.show()
    QApplication.processEvents()
    assert dialog.frameGeometry().width() <= area.width()
    assert dialog.frameGeometry().height() <= area.height()
    actions = (dialog.save_btn, dialog.cancel_btn, dialog.reset_btn)
    for button in actions:
        assert dialog.rect().contains(button.geometry())
        assert button.width() >= button.sizeHint().width()
        assert all(
            not button.geometry().intersects(other.geometry()) for other in actions if other != button
        )
    title = dialog.findChild(QLabel, "dialog_title")
    assert title.width() >= title.sizeHint().width()
    subtitle = dialog.findChild(QLabel, "dialog_subtitle")
    assert subtitle.height() >= subtitle.heightForWidth(subtitle.width())
    assert dialog.tab_widget.currentWidget().viewport().height() > 100
    if width >= 800:
        assert len({button.y() for button in actions}) == 1


@pytest.mark.parametrize("theme", ["dark", "light", "rainbow", "hacker"])
def test_short_settings_window_leaves_space_for_every_category(layout_qapp, appearance, monkeypatch, theme):
    manager, open_dialog = appearance
    manager.apply_theme(theme)
    dialog = open_dialog(AppSettings(theme=theme))
    area = QRect(0, 0, 320, 270)
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    monkeypatch.setattr(dialog, "frameGeometry", lambda: dialog.geometry().adjusted(-8, -32, 8, 8))
    dialog.show()
    tabs = dialog.tab_widget
    actions = (dialog.reset_btn, dialog.cancel_btn, dialog.save_btn)
    for width, height in ((304, 230), (320, 270), (340, 360), (360, 400), (560, 240), (840, 590), (304, 230)):
        dialog.resize(width, height)
        for index in range(tabs.count()):
            tabs.setCurrentIndex(index)
            for _ in range(4):
                layout_qapp.processEvents()
            pane = tabs.currentWidget()
            assert (dialog.width(), dialog.height()) == (width, height)
            assert pane.viewport().height() >= 80, (width, height, index)
            if height in (360, 400):
                assert pane.viewport().height() >= height // 2
            assert pane.horizontalScrollBar().maximum() == 0, (width, height, index)
            for button in actions:
                assert button.width() >= button.sizeHint().width()
                assert button.height() >= button.sizeHint().height()
                assert dialog.rect().contains(button.geometry())
                assert not button.geometry().intersects(tabs.geometry())
                assert not any(
                    button.geometry().intersects(other.geometry()) for other in actions if other is not button
                )
        if height > 400:
            assert dialog.findChild(QLabel, "dialog_title").isVisible()
            assert dialog.findChild(QLabel, "dialog_subtitle").isVisible()
            assert len({button.y() for button in actions}) == 1


def test_compact_settings_navigation_preserves_category_when_resized(appearance, monkeypatch):
    _, open_dialog = appearance
    dialog = open_dialog()
    area = QRect(0, 0, 400, 520)
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    tabs = dialog.tab_widget
    tabs.setCurrentIndex(3)
    dialog.show()
    QApplication.processEvents()
    assert not tabs.tabBar().isVisible()
    selector = dialog.category_combo
    assert selector.isVisible() and selector.accessibleName()
    assert selector.currentText() == "Interface"
    assert [selector.itemText(i) for i in range(selector.count())] == [
        tabs.tabText(i) for i in range(tabs.count())
    ]
    dialog.cancel_btn.setFocus()
    _wheel_down(selector)
    assert tabs.currentIndex() == 3
    selector.setFocus()
    QTest.keyClick(selector, Qt.Key.Key_Home)
    assert tabs.currentIndex() == 0
    dialog.resize(900, 560)
    QApplication.processEvents()
    assert not selector.isVisible() and tabs.tabBar().isVisible()
    assert tabs.tabBar().hasFocus()
    assert tabs.currentIndex() == 0
    tabs.setCurrentIndex(3)
    dialog.resize(360, 480)
    QApplication.processEvents()
    assert selector.isVisible() and selector.currentText() == "Interface"
    assert selector.hasFocus()


@pytest.mark.parametrize("theme", ["dark", "light", "hacker", "rainbow"])
def test_all_categories_fit_at_compact_widths(layout_qapp, appearance, monkeypatch, theme):
    manager, open_dialog = appearance
    manager.apply_theme(theme)
    dialog = open_dialog(AppSettings(theme=theme))
    tabs = dialog.tab_widget
    captions = {box: box.text() for box in tabs.findChildren(QCheckBox)}
    area = QRect(0, 0, 320, 400)
    monkeypatch.setattr(dialog, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    dialog.show()
    for width in (320, 360, 400, 860, 320):
        dialog.resize(width, 400)
        for index in range(tabs.count()):
            tabs.setCurrentIndex(index)
            for _ in range(4):
                layout_qapp.processEvents()
            page = tabs.currentWidget()
            assert dialog.width() == width
            assert page.horizontalScrollBar().maximum() == 0, (width, index)
            assert page.widget().width() == page.viewport().width()
            for box in page.findChildren(QCheckBox):
                assert box.text().replace("\n", " ") == captions[box]
                assert box.width() >= box.minimumSizeHint().width()
                assert box.height() >= box.minimumSizeHint().height()
                if width == 860:
                    assert box.text() == captions[box]


def test_resizing_settings_keeps_visible_editor_in_view_and_respects_manual_scroll(layout_qapp, appearance):
    _, open_dialog = appearance
    dialog = open_dialog()
    dialog.tab_widget.setCurrentIndex(3)
    dialog.show()
    dialog.activateWindow()
    layout_qapp.processEvents()
    page = dialog.tab_widget.currentWidget()
    editor = dialog.refresh_interval_spinbox
    editor.setFocus()
    page.ensureWidgetVisible(editor)
    for width, height in ((360, 400), (860, 560), (400, 430)):
        dialog.resize(width, height)
        for _ in range(4):
            layout_qapp.processEvents()
        assert editor.hasFocus()
        bounds = editor.rect().translated(editor.mapTo(page.viewport(), QPoint()))
        assert page.viewport().rect().contains(bounds)
    page.verticalScrollBar().setValue(0)
    dialog.resize(450, 480)
    for _ in range(4):
        layout_qapp.processEvents()
    assert page.verticalScrollBar().value() == 0
