"""Exercise workspace navigation with inert views and no service startup."""

from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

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
    monkeypatch.setattr(dashboard, "DayZAccountTracker", QWidget)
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


@pytest.mark.parametrize("workspace", [AppSettings(theme="rainbow", rainbow_speed=4.5)], indirect=True)
def test_dashboard_starts_with_saved_appearance(workspace):
    theme = theme_manager.get_theme_manager()
    assert theme.get_current_theme() == "rainbow"
    assert theme.get_rainbow_speed() == 4.5
    assert theme.is_rainbow_active()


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
