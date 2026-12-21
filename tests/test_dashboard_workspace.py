"""Exercise workspace navigation with inert views and no service startup."""

import platform
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QDialog, QLabel, QMessageBox, QPushButton, QScrollArea,
    QStyle, QStyleOptionButton, QStyleOptionComboBox, QTableWidget, QTableWidgetItem, QWidget,
)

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
def extension_name():
    return "Reports"


@pytest.fixture
def show_admin_tag():
    return False


@pytest.fixture
def workspace(monkeypatch, request, tmp_path, layout_qapp, extension_name, show_admin_tag):
    monkeypatch.setenv("DUPEZ_USER_ROOT", str(tmp_path))
    app = layout_qapp
    old_style = app.styleSheet()
    theme = theme_manager.ThemeManager()
    monkeypatch.setattr(theme_manager, "get_theme_manager", lambda: theme)
    monkeypatch.setattr(dashboard, "ClumsyControlView", _ControlView)
    monkeypatch.setattr(dashboard, "DayZMapGUI", _MapView)
    monkeypatch.setattr(dashboard, "consume_prewarmed_map_gui", lambda: None)
    monkeypatch.setattr(dashboard, "DayZAccountTracker", _AccountsView)
    monkeypatch.setattr(dashboard, "NetworkToolsView", lambda **_kwargs: QWidget())
    monkeypatch.setattr(dashboard, "HelpPanel", QWidget)
    monkeypatch.setattr(dashboard, "_get_is_admin", lambda: show_admin_tag)
    monkeypatch.setattr(dashboard.DupeZDashboard, "_setup_tray", lambda self: setattr(self, "tray_icon", None))
    for method in ("_setup_tray_hotkey", "_setup_disruption_hotkeys",
                   "_register_gui_toast", "_check_npcap_on_startup"):
        monkeypatch.setattr(dashboard.DupeZDashboard, method, lambda _self: None)

    extension = SimpleNamespace(
        name="fixture",
        instance=SimpleNamespace(
            get_panel_info=lambda: {"name": extension_name, "tooltip": "Open reports"},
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


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_keyboard_opens_focused_page_and_tracks_navigation_across_resize(workspace, key):
    button = workspace.nav_buttons[-1]
    workspace.activateWindow()
    button.setFocus()
    QApplication.processEvents()
    QTest.keyClick(button, key)
    assert workspace.view_stack.currentIndex() == len(workspace.nav_buttons) - 1
    assert button.hasFocus()
    for width, height in [(360, 400), (920, 450), (900, 600)]:
        workspace.resize(width, height)
        QApplication.processEvents()
        assert workspace.workspace_picker.currentText() == button.accessibleName()
        assert workspace.focusWidget() is (workspace.workspace_picker if height < 510 else button)


@pytest.mark.parametrize("extension_name", [("Reports & workspace preferences " * 4).strip()])
def test_long_page_names_keep_navigation_and_status_visible(workspace, extension_name):
    workspace.resize(360, 400)
    QApplication.processEvents()
    picker = workspace.workspace_picker
    picker.setFocus()
    QTest.keyClick(picker, Qt.Key.Key_End)
    QApplication.processEvents()
    assert picker.currentText() == extension_name
    assert picker.toolTip() == extension_name
    assert picker.minimumSizeHint().width() <= picker.width()
    for widget in (picker, workspace.status_indicator):
        bounds = QRect(widget.mapTo(workspace, QPoint()), widget.size())
        assert workspace.rect().contains(bounds)
        assert widget.width() > 0
    assert workspace.status_indicator.width() >= workspace.status_indicator.minimumSizeHint().width()
    workspace.resize(900, 600)
    QApplication.processEvents()
    button = workspace.nav_buttons[-1]
    assert button.accessibleName() == extension_name
    assert button.text().endswith("…")
    assert button.shortcut().isEmpty()
    assert button.toolTip() == "Open reports"
    assert workspace._section_title.text() == extension_name
    assert workspace._section_title.height() >= workspace._section_title.heightForWidth(
        workspace._section_title.width()
    )
    for widget in (workspace._section_title, workspace.status_indicator):
        bounds = QRect(widget.mapTo(workspace, QPoint()), widget.size())
        assert workspace.rect().contains(bounds)


def test_sidebar_restores_literal_title_when_space_returns(layout_qapp):
    title = "Colors & text sizes"
    button = dashboard.DupeZDashboard._nav_btn(title)
    try:
        button.show()
        for width in (80, 380, 80, 380):
            button.resize(width, 44)
            layout_qapp.processEvents()
            assert button.accessibleName() == title
            assert button.shortcut().isEmpty()
            if width == 80:
                assert button.text().endswith("…")
            else:
                assert button.text() == "Colors && text sizes"
    finally:
        button.close()
        button.deleteLater()


def test_title_bar_displays_the_window_icon(workspace):
    assert not workspace.windowIcon().isNull()
    mark = workspace.title_bar.findChild(QLabel, "shell_icon")
    assert mark is not None
    assert mark.width() == mark.height() == 24
    assert not mark.pixmap().isNull()
    assert mark.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


@pytest.mark.parametrize("width,height", [(360, 400), (440, 720), (740, 500), (900, 450)])
def test_compact_dry_run_preserves_selection_and_safety_status(workspace, width, height):
    workspace.btn_map.click()
    workspace.resize(width, height)
    QApplication.processEvents()
    assert workspace.size() == QSize(width, height)
    picker = workspace.workspace_picker
    assert picker.isVisible() and not workspace.sidebar_rail.isVisible()
    assert picker.currentText() == "Map"
    assert picker.count() == len(workspace.nav_buttons)
    assert workspace.status_indicator.isVisible()
    assert workspace.status_indicator.text() == "Dry run"
    assert not workspace._section_caption.isVisible()
    for widget in (picker, workspace.btn_close, workspace.status_indicator, workspace.view_stack):
        bounds = QRect(widget.mapTo(workspace, QPoint()), widget.size())
        assert workspace.rect().contains(bounds)
    assert workspace.view_stack.height() > 100
    picker.setFocus()
    QTest.keyClick(picker, Qt.Key.Key_End)
    assert workspace.view_stack.currentIndex() == picker.count() - 1
    assert picker.currentText() == "Reports"
    workspace.resize(1000, 680)
    QApplication.processEvents()
    assert workspace.sidebar_rail.isVisible() and not picker.isVisible()
    assert workspace.nav_buttons[-1].isChecked()
    assert workspace._section_title.text() == "Reports"
    assert workspace._section_caption.isVisible()
    workspace.btn_help.click()
    workspace.resize(width, height)
    QApplication.processEvents()
    assert picker.currentText() == "Getting Started"


@pytest.mark.parametrize("show_admin_tag", [False, True])
@pytest.mark.parametrize("area", [QRect(0, 0, 304, 240), QRect(0, 0, 320, 320)])
def test_tiny_work_area_keeps_page_names_and_shell_readable(workspace, monkeypatch, area, show_admin_tag):
    monkeypatch.setattr(workspace, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    workspace._fit_window_to_screen(initial=True)
    workspace.device_status_label.setText("Devices: 12")
    workspace.map_view.manual_url_ready = False
    workspace._refresh_map_status()
    picker = workspace.workspace_picker
    workspace.activateWindow()
    picker.setFocus()
    QApplication.processEvents()
    for theme in ("dark", "hacker", "light", "rainbow"):
        assert theme_manager.get_theme_manager().apply_theme(theme)
        QApplication.processEvents()
        assert workspace.geometry() == area
        assert workspace.view_stack.height() >= 80
        assert workspace.status_indicator.text() == "Dry run"
        option = QStyleOptionComboBox()
        picker.initStyleOption(option)
        field = picker.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, picker
        )
        for index, button in enumerate(workspace.nav_buttons):
            QTest.keyClick(picker, Qt.Key.Key_Down if index else Qt.Key.Key_Home)
            assert picker.hasFocus()
            assert workspace.view_stack.currentIndex() == index
            assert picker.currentText() == button.accessibleName()
            assert field.width() >= picker.fontMetrics().horizontalAdvance(picker.currentText())
        for widget in (
            *workspace.title_bar.findChildren(QLabel), workspace.btn_close, workspace.status_indicator,
            workspace.device_status_label, workspace.disruption_status_label, workspace._gpu_tier_label,
        ):
            assert workspace.rect().contains(QRect(widget.mapTo(workspace, QPoint()), widget.size()))
            assert widget.width() >= widget.minimumSizeHint().width(), widget.objectName()
    if show_admin_tag:
        admin = workspace.title_bar.findChild(QLabel, "shell_admin")
        assert admin.text() == "Admin"
        assert admin.accessibleName() == "Administrator"
        workspace.resize(900, 600)
        QApplication.processEvents()
        assert admin.text() == "Administrator"


def test_tiny_work_area_keeps_wrapped_recovery_notice_readable(workspace, monkeypatch):
    area = QRect(0, 0, 304, 240)
    monkeypatch.setattr(workspace, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    workspace.controller.get_startup_health = lambda: {"recovery_blocked": True}
    workspace._apply_startup_health()
    workspace._fit_window_to_screen(initial=True)
    QApplication.processEvents()
    state = workspace.status_indicator
    assert state.text() == "SAFE MODE · Network disabled"
    assert state.height() >= state.heightForWidth(state.width())
    assert state.geometry().left() > workspace.workspace_picker.geometry().right()
    assert workspace.view_stack.height() >= 60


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


def _check_button_text_fits(button):
    option = QStyleOptionButton()
    button.initStyleOption(option)
    area = button.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, button)
    assert area.width() >= button.fontMetrics().horizontalAdvance(button.text()), button.accessibleName()
    assert area.height() >= button.fontMetrics().height(), button.accessibleName()


def test_window_controls_and_navigation_fit_each_theme(workspace):
    manager = theme_manager.get_theme_manager()
    for name in ("light", "hacker", "dark", "rainbow"):
        assert manager.apply_theme(name)
        if name == "rainbow":
            manager.update_rainbow_colors()
        QApplication.processEvents()
        for button in (workspace.btn_minimize, workspace.btn_maximize, workspace.btn_close, *workspace.nav_buttons):
            _check_button_text_fits(button)


def test_about_details_wrap_and_closed_dialogs_are_released(workspace, monkeypatch):
    manager = theme_manager.get_theme_manager()

    def show_about(dialog):
        dialog.resize(390, 350)
        dialog.show()
        QApplication.processEvents()
        close = next(button for button in dialog.findChildren(QPushButton)
                     if button.accessibleName() == "Close About DupeZ")
        _check_button_text_fits(close)
        scroll = dialog.findChild(QScrollArea)
        assert scroll and scroll.horizontalScrollBar().maximum() == 0
        assert scroll.verticalScrollBar().maximum() > 0
        assert dialog.height() <= 350
        for label in scroll.findChildren(QLabel):
            if label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), label.text()
        close.click()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", show_about)
    for name in ("light", "hacker", "dark", "rainbow"):
        assert manager.apply_theme(name)
        QApplication.processEvents()
        workspace._show_about()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not any(d.windowTitle() == "About DupeZ" for d in workspace.findChildren(QDialog))


@pytest.mark.parametrize("start_open", [False, True])
def test_help_section_exposes_keyboard_toggle_state(workspace, start_open):
    from app.gui.panels.help_panel import _CollapsibleSection

    body = QLabel("Sample information")
    section = _CollapsibleSection("Example", body, workspace, start_open=start_open)
    section.show()
    header = section.findChild(QPushButton)
    assert header.isCheckable()
    for expanded in (start_open, not start_open):
        assert header.isChecked() is expanded
        assert body.isVisible() is expanded
        assert ("Expanded" if expanded else "Collapsed") in header.accessibleDescription()
        QTest.keyClick(header, Qt.Key.Key_Space)


@pytest.mark.parametrize("workspace", [AppSettings(theme="rainbow", rainbow_speed=4.5)], indirect=True)
def test_dashboard_starts_with_saved_appearance(workspace):
    theme = theme_manager.get_theme_manager()
    assert theme.get_current_theme() == "rainbow"
    assert theme.get_rainbow_speed() == 4.5
    assert theme.is_rainbow_active()


@pytest.mark.parametrize(
    "workspace",
    [AppSettings(compact_view=True, theme=name) for name in ("dark", "light", "hacker", "rainbow")],
    ids=["dark", "light", "hacker", "rainbow"],
    indirect=True,
)
def test_saved_compact_view_applies_to_existing_and_new_rows(workspace):
    table = workspace.accounts_view.table
    regular_table = QTableWidget()
    regular_table.ensurePolished()
    regular_height = regular_table.verticalHeader().defaultSectionSize()

    assert table.sizeHintForRow(0) <= table.rowHeight(0) < regular_height
    assert not table.wordWrap()
    table.insertRow(2)
    table.setItem(2, 0, QTableWidgetItem("Another sample"))
    assert table.rowHeight(2) == table.rowHeight(0)
    assert table.sizeHintForRow(2) <= table.rowHeight(2)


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


@pytest.mark.parametrize("area,initial", [
    (QRect(-800, 40, 800, 560), QRect(-800, 40, 800, 560)),
    (QRect(40, 10, 1000, 680), QRect(90, 50, 900, 600)),
    (QRect(0, 0, 1600, 1000), QRect(120, 75, 1360, 850)),
    (QRect(20, 10, 340, 380), QRect(20, 10, 340, 380)),
])
def test_initial_window_fits_and_centers_in_work_area(workspace, monkeypatch, area, initial):
    monkeypatch.setattr(workspace, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    workspace._fit_window_to_screen(initial=True)
    assert workspace.minimumSize() == QSize(360, 400).boundedTo(area.size())
    assert workspace.geometry() == initial
    assert area.contains(workspace.btn_close.mapToGlobal(workspace.btn_close.rect().center()))


def test_recovered_placement_respects_smaller_work_area_and_maximized_state(workspace, monkeypatch):
    area = QRect(40, 24, 850, 580)
    monkeypatch.setattr(workspace, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    workspace.setGeometry(250, 100, 1200, 780)
    workspace._fit_window_to_screen()
    assert workspace.geometry() == area
    workspace.showMaximized()
    workspace._fit_window_to_screen()
    assert workspace.isMaximized()


def test_recovered_placement_only_moves_when_offscreen(workspace, monkeypatch):
    area = QRect(-1400, 24, 1400, 860)
    monkeypatch.setattr(workspace, "screen", lambda: SimpleNamespace(availableGeometry=lambda: area))
    saved = QRect(-1220, 60, 1100, 720)
    workspace.setGeometry(saved)
    workspace._fit_window_to_screen()
    assert workspace.geometry() == saved
    workspace.move(-1020, -20)
    workspace._fit_window_to_screen()
    assert workspace.geometry() == QRect(-1100, 24, 1100, 720)


def test_missing_screen_keeps_current_placement(workspace, monkeypatch):
    monkeypatch.setattr(workspace, "screen", lambda: None)
    before = (workspace.geometry(), workspace.minimumSize())
    workspace._fit_window_to_screen()
    assert (workspace.geometry(), workspace.minimumSize()) == before


def test_only_left_title_double_click_toggles_maximize(workspace):
    title = workspace.title_bar.geometry().center()
    for button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
        QTest.mouseDClick(workspace, button, pos=title)
        assert not workspace.isMaximized()
    QTest.mouseDClick(workspace, Qt.MouseButton.LeftButton, pos=title)
    assert workspace.isMaximized()
    QTest.mouseDClick(workspace, Qt.MouseButton.LeftButton, pos=title)
    assert not workspace.isMaximized()


def test_maximized_edges_ignore_resize_and_small_title_movements(workspace):
    workspace.showMaximized()
    QApplication.processEvents()
    for start, offset in ((QPoint(3, 100), QPoint(16, 0)), (QPoint(450, 20), QPoint(1, 0))):
        QTest.mousePress(workspace, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(workspace, start + offset)
        QTest.mouseRelease(workspace, Qt.MouseButton.LeftButton, pos=start + offset)
        assert workspace.isMaximized()


def test_maximized_title_drag_preserves_relative_grab_point(workspace):
    workspace.showMaximized()
    QApplication.processEvents()
    start = QPoint(workspace.width() // 4, 21)
    fraction = start.x() / workspace.width()
    end = start + QPoint(0, QApplication.startDragDistance() + 15)
    target = workspace.mapToGlobal(end)
    QTest.mousePress(workspace, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(workspace, end)
    grab = workspace.mapFromGlobal(target)
    QTest.mouseRelease(workspace, Qt.MouseButton.LeftButton, pos=grab)
    assert not workspace.isMaximized()
    assert abs(grab.x() - workspace.width() * fraction) <= 1
    assert grab.y() == start.y()


def test_resize_can_start_at_global_origin(workspace):
    workspace.setGeometry(-2, -60, 1050, 640)
    start = QPoint(2, 60)
    assert workspace.mapToGlobal(start) == QPoint(0, 0)
    before = workspace.geometry()
    QTest.mousePress(workspace, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(workspace, start + QPoint(32, 0))
    QTest.mouseRelease(workspace, Qt.MouseButton.LeftButton, pos=start)
    assert workspace.geometry() == before.adjusted(32, 0, 0, 0)


def test_window_geometry_is_saved_only_after_close_is_accepted(workspace, monkeypatch):
    saved = []
    monkeypatch.setattr(dashboard, "save_window_geometry", saved.append)
    monkeypatch.setattr(workspace, "_release_owned_resources", lambda: False)
    assert not workspace.close()
    assert saved == []

    monkeypatch.setattr(workspace, "_release_owned_resources", lambda: True)
    assert workspace.close()
    assert saved == [workspace]
