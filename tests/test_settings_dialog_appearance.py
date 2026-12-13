"""Test appearance changes with an isolated theme manager and settings file."""

import sys
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox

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


def test_unavailable_theme_is_not_an_option(appearance):
    manager, open_dialog = appearance
    manager.theme_styles.pop("light")
    dialog = open_dialog(AppSettings(theme="light"))
    assert dialog.theme_combo.findText("light") == -1
    assert dialog.theme_combo.currentText() == "dark"
