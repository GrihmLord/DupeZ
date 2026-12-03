"""Exercise workspace navigation with inert views and no service startup."""

import platform
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QTableWidget, QTableWidgetItem, QWidget

from app.__version__ import __version__
from app.core.safety_policy import SafetyPolicy
from app.core.state import AppSettings
from app.gui import dashboard
from app.themes import theme_manager


class _ControlView(QWidget):
    scan_started = pyqtSignal()
    scan_finished = pyqtSignal(list)

    def __init__(self, **_kwargs):
        super().__init__()


class _MapView(QWidget):
    webengine_status = "unavailable"
    manual_url_ready = True


class _AccountsView(QWidget):
    def __init__(self):
        super().__init__()
        self.table = QTableWidget(2, 1, self)
        self.table.setItem(0, 0, QTableWidgetItem("Sample account"))


@pytest.fixture
def workspace(monkeypatch, request, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    old_style = app.styleSheet()
    theme = theme_manager.ThemeManager()
    monkeypatch.setattr(theme_manager, "get_theme_manager", lambda: theme)
    monkeypatch.setattr(dashboard, "ClumsyControlView", _ControlView)
    monkeypatch.setattr(dashboard, "DayZMapGUI", _MapView)
    monkeypatch.setattr(dashboard, "consume_prewarmed_map_gui", lambda: None)
    monkeypatch.setattr(dashboard, "DayZAccountTracker", _AccountsView)
    monkeypatch.setattr(dashboard, "NetworkToolsView", lambda **_kwargs: QWidget())
    monkeypatch.setattr(dashboard, "HelpPanel", QWidget)
    monkeypatch.setattr(dashboard, "_get_is_admin", lambda: False)
    monkeypatch.setattr(dashboard.DupeZDashboard, "_setup_tray", lambda self: setattr(self, "tray_icon", None))
    for method in ("_setup_tray_hotkey", "_setup_disruption_hotkeys",
                   "_register_gui_toast", "_check_npcap_on_startup"):
        monkeypatch.setattr(dashboard.DupeZDashboard, method, lambda _self: None)

    extension = SimpleNamespace(
        name="fixture",
        instance=SimpleNamespace(
            get_panel_info=lambda: {"name": "Reports", "tooltip": "Open reports"},
            create_widget=lambda parent: QWidget(parent),
        ),
    )
    controller = SimpleNamespace(
        state=SimpleNamespace(settings=getattr(request, "param", AppSettings())),
        safety_policy=SafetyPolicy(dry_run=True),
        get_startup_health=lambda: {},
        plugin_loader=SimpleNamespace(get_ui_panel_plugins=lambda: [extension]),
    )
    window = dashboard.DupeZDashboard(controller)
    window._status_timer.stop()
    window._stats_timer.stop()
    window.resize(900, 600)
    window.show()
    app.processEvents()
    try:
        yield window
    finally:
        sip.delete(window)
        theme.stop_rainbow_mode()
        app.setStyleSheet(old_style)
        app.processEvents()


def test_visible_navigation_names_follow_views_and_preserve_extension_order(workspace):
    labels = ["Clumsy Control", "Map", "Accounts", "Network Tools", "Getting Started", "Reports"]
    assert [button.text() for button in workspace.nav_buttons] == labels
    assert [button.accessibleName() for button in workspace.nav_buttons] == labels
    for index, button in enumerate(workspace.nav_buttons):
        button.click()
        assert workspace.view_stack.currentIndex() == index
        assert [item.isChecked() for item in workspace.nav_buttons] == [
            other == index for other in range(len(labels))
        ]
        assert workspace._section_title.text() == labels[index]


def test_keyboard_can_open_a_labelled_view_and_see_safety_state(workspace):
    workspace.btn_map.setFocus()
    assert workspace.btn_map.focusPolicy() == Qt.FocusPolicy.StrongFocus
    QTest.keyClick(workspace.btn_map, Qt.Key.Key_Space)
    assert workspace.view_stack.currentWidget() is workspace.map_view
    assert workspace._section_title.text() == "Map"
    assert workspace.status_indicator.text() == "Dry run"
    assert workspace._gpu_tier_label.text().strip() == "Map: Manual URL"


def test_title_bar_displays_the_window_icon(workspace):
    assert not workspace.windowIcon().isNull()
    mark = workspace.title_bar.findChild(QLabel, "shell_icon")
    assert mark is not None
    assert mark.width() == mark.height() == 24
    assert not mark.pixmap().isNull()
    assert mark.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_title_and_about_show_the_running_build_version(workspace, monkeypatch):
    version = f"v{__version__}"
    assert workspace.windowTitle() == f"DupeZ {version}"
    assert workspace.title_bar.findChild(QLabel, "shell_version").text() == version
    about = []

    def read_about(dialog):
        about.append(dialog.findChild(QLabel, "shell_version").text())
        about.extend(label.text() for label in dialog.findChildren(QLabel))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", read_about)
    workspace._show_about()
    assert about[0] == version
    assert f"Python {platform.python_version()} · PyQt6" in about
    assert "Python 3.12–3.13 supported" in about


@pytest.mark.parametrize("workspace", [AppSettings(theme="rainbow", rainbow_speed=4.5)], indirect=True)
def test_dashboard_starts_with_saved_appearance(workspace):
    theme = theme_manager.get_theme_manager()
    assert theme.get_current_theme() == "rainbow"
    assert theme.get_rainbow_speed() == 4.5
    assert theme.is_rainbow_active()


@pytest.mark.parametrize("workspace", [AppSettings(compact_view=True)], indirect=True)
def test_saved_compact_view_applies_to_existing_and_new_rows(workspace):
    table = workspace.accounts_view.table
    regular_table = QTableWidget()
    regular_height = regular_table.verticalHeader().defaultSectionSize()

    assert table.sizeHintForRow(0) <= table.rowHeight(0) < regular_height
    assert not table.wordWrap()
    table.insertRow(2)
    assert table.rowHeight(2) == table.rowHeight(0)


def test_compact_view_changes_only_when_settings_are_saved(workspace, monkeypatch):
    table = workspace.accounts_view.table
    table.setStyleSheet("QTableWidget { border: 1px solid gray; }")
    regular_style = table.styleSheet()
    regular_height = table.rowHeight(0)
    regular_wrap = table.wordWrap()
    table.setCurrentCell(0, 0)
    state = workspace.controller.state
    state.load_settings = lambda: None
    workspace.controller.update_settings = lambda settings: setattr(state, "settings", settings)
    monkeypatch.setattr(workspace, "_apply_disruption_hotkeys", lambda: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args: QMessageBox.StandardButton.Ok)
    choices = iter(((True, True), (False, False), (False, True)))

    def run_dialog(dialog):
        compact, save = next(choices)
        dialog.compact_view_checkbox.setChecked(compact)
        if save:
            dialog.save_settings()
        else:
            dialog.reject()
        return dialog.result()

    monkeypatch.setattr(dashboard.SettingsDialog, "exec", run_dialog)
    workspace._open_settings()
    compact_height = table.rowHeight(0)
    assert state.settings.compact_view is True
    assert table.sizeHintForRow(0) <= compact_height < regular_height

    workspace._open_settings()
    assert state.settings.compact_view is True
    assert table.rowHeight(0) == compact_height

    workspace._open_settings()
    assert state.settings.compact_view is False
    assert table.rowHeight(0) == regular_height
    assert table.styleSheet() == regular_style
    assert table.wordWrap() is regular_wrap
    assert table.currentItem().text() == "Sample account"


@pytest.mark.parametrize("maximized", [False, True])
@pytest.mark.parametrize("hide_method", ["_minimize_to_tray_action", "showMinimized"])
def test_tray_restore_preserves_the_window_state(workspace, maximized, hide_method):
    if maximized:
        workspace.showMaximized()
    getattr(workspace, hide_method)()
    workspace._tray_show_window()
    QApplication.processEvents()

    assert workspace.isVisible()
    assert not workspace.isMinimized()
    assert workspace.isMaximized() is maximized
    label = "Restore window" if maximized else "Maximize window"
    assert workspace.btn_maximize.accessibleName() == label
    assert workspace.btn_maximize.toolTip() == label


def test_native_window_state_changes_update_the_maximize_button(workspace):
    workspace.showMaximized()
    QApplication.processEvents()
    assert workspace.btn_maximize.accessibleName() == "Restore window"

    workspace.showNormal()
    QApplication.processEvents()
    assert workspace.btn_maximize.accessibleName() == "Maximize window"


def test_window_geometry_is_saved_only_after_close_is_accepted(workspace, monkeypatch):
    saved = []
    monkeypatch.setattr(dashboard, "save_window_geometry", saved.append)
    monkeypatch.setattr(workspace, "_release_owned_resources", lambda: False)
    assert not workspace.close()
    assert saved == []

    monkeypatch.setattr(workspace, "_release_owned_resources", lambda: True)
    assert workspace.close()
    assert saved == [workspace]
