# app/gui/dashboard.py — DupeZ Dashboard (3-View Architecture)
"""Main application window for DupeZ.

``DupeZDashboard`` is a frameless ``QMainWindow`` with a custom title bar,
four sidebar-navigated views (Clumsy Control, iZurvive Map, Account Tracker,
Network Tools), a system tray integration, and a plugin panel extension
point.
"""

from __future__ import annotations

import gc
import html
import os
import platform
import threading
import webbrowser
from typing import Any, List, Optional

from PyQt6.QtCore import (
    Q_ARG,
    QEvent,
    QMetaObject,
    QPoint,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QAction, QCursor
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QStyleOptionButton,
    QSystemTrayIcon,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.updater import CURRENT_VERSION
from app.gui.app_icon import load_app_icon
from app.gui.clumsy_control import ClumsyControlView
from app.gui.dayz_account_tracker import DayZAccountTracker
from app.gui.dayz_map_gui_new import DayZMapGUI, consume_prewarmed_map_gui
from app.gui.dialogs.update_available_dialog import UpdateAvailableDialog
from app.gui.disruption_hotkeys import DisruptionHotkeys
from app.core.safety_policy import is_safety_dry_run
from app.gui.network_tools import NetworkToolsView
from app.gui.panels.help_panel import HelpPanel
from app.gui.settings_dialog import SettingsDialog
from app.gui.window_placement import fit_dialog_to_screen, restore_window_geometry, save_window_geometry
from app.logs.logger import log_error, log_info, log_warning
from app.utils.helpers import is_admin

try:
    from app.gui.hotkey import KEYBOARD_AVAILABLE, hotkey_manager
except ImportError:
    KEYBOARD_AVAILABLE = False
    hotkey_manager = None

__all__ = ["DupeZDashboard"]

# ── Lazy admin check (avoid side-effect at import time) ─────────────

_IS_ADMIN: Optional[bool] = None


def _get_is_admin() -> bool:
    """Return cached admin/root status."""
    global _IS_ADMIN
    if _IS_ADMIN is None:
        _IS_ADMIN = is_admin()
    return _IS_ADMIN


# View order is shared with the existing menu and keyboard shortcuts.
_SHELL_VIEWS = (
    ("Clumsy Control", "Devices and connection status"),
    ("Map", "Map availability and browser fallback"),
    ("Accounts", "Profiles and account notes"),
    ("Network Tools", "Connection health and diagnostics"),
    ("Getting Started", "Setup, diagnostics, and keyboard shortcuts"),
)

_FALLBACK_THEME_QSS: str = """
    QMainWindow, QWidget#main_container { background-color: #151813; color: #f4f1e5; }
    QPushButton {
        background: #1b1f19; color: #f4f1e5;
        border: 1px solid #626956; padding: 7px 12px; border-radius: 4px;
    }
    QPushButton:hover { background: #2b3025; }
    QPushButton:focus, QPushButton:checked { border-color: #cbd3a0; }
    QPushButton[uiRole="window"], QPushButton[uiRole="windowClose"] { padding: 0px; }
    QLabel { color: #f4f1e5; }
"""

# ── Cursor map for frameless resize ────────────────────────────────

_RESIZE_CURSOR_MAP = {
    "left": Qt.CursorShape.SizeHorCursor,
    "right": Qt.CursorShape.SizeHorCursor,
    "top": Qt.CursorShape.SizeVerCursor,
    "bottom": Qt.CursorShape.SizeVerCursor,
    "left+top": Qt.CursorShape.SizeFDiagCursor,
    "right+bottom": Qt.CursorShape.SizeFDiagCursor,
    "right+top": Qt.CursorShape.SizeBDiagCursor,
    "left+bottom": Qt.CursorShape.SizeBDiagCursor,
}

_RESIZE_MARGIN: int = 6


class _AboutDialog(QDialog):
    """Keep About controls reachable and let the details scroll vertically."""

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        fit_dialog_to_screen(self, QSize(360, 320))
        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setFocus()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Keep long details reachable when a button has keyboard focus.
        scroll = self.findChild(QScrollArea)
        if scroll is not None and not event.modifiers():
            bar = scroll.verticalScrollBar()
            positions = {
                Qt.Key.Key_Home: bar.minimum(),
                Qt.Key.Key_End: bar.maximum(),
                Qt.Key.Key_PageUp: bar.value() - bar.pageStep(),
                Qt.Key.Key_PageDown: bar.value() + bar.pageStep(),
            }
            if event.key() in positions:
                bar.setValue(positions[event.key()])
                event.accept()
                return
        super().keyPressEvent(event)

    def eventFilter(self, target, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.FontChange) and (
            isinstance(target, QLabel) and target.objectName() == "shell_version"
        ):
            target.setText(target.fontMetrics().elidedText(
                target.accessibleName(), Qt.TextElideMode.ElideMiddle, target.contentsRect().width()
            ))
        return super().eventFilter(target, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        compact = self.width() < 420
        self.layout().setContentsMargins(*((12, 10, 12, 10) if compact else (20, 18, 20, 18)))
        self.layout().setSpacing(8 if compact else 14)
        direction = QHBoxLayout.Direction
        for row in self.findChildren(QHBoxLayout, "about_fact"):
            row.setDirection(direction.TopToBottom if compact else direction.LeftToRight)
            row.setSpacing(2 if compact else 8)


# ═══════════════════════════════════════════════════════════════════
#  DupeZDashboard
# ═══════════════════════════════════════════════════════════════════

class _WorkspacePicker(QComboBox):
    """Keep the selected page stable when scrolling over the navigation bar."""

    def __init__(self) -> None:
        super().__init__()
        # Extension names can be much wider than the entire compact header.
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.currentTextChanged.connect(self.setToolTip)

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class _WorkspaceButton(QPushButton):
    """Keep the full page name accessible when it won't fit the sidebar."""

    def __init__(self, label: str) -> None:
        super().__init__(label.replace("&", "&&"))
        self._label = label
        self.setMinimumWidth(1)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() in (
            Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier,
        ):
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)

    def event(self, event) -> bool:
        result = super().event(event)
        if event.type() in (
            QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.StyleChange,
        ) and self.isVisible():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            area = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
            title = self.fontMetrics().elidedText(self._label, Qt.TextElideMode.ElideRight, area.width())
            self.setText(title.replace("&", "&&"))
        return result


class DupeZDashboard(QMainWindow):
    """DupeZ main window — sidebar-navigated 4-view architecture.

    Views: Clumsy Control | iZurvive Map | Account Tracker | Network Tools.
    Supports system-tray minimisation, global hotkey toggle, and plugin
    panel extensions.
    """

    _dashboard_snapshot_ready = pyqtSignal(int, int, object)
    _dashboard_snapshot_failed = pyqtSignal(int, str)
    _cut_chain_event_ready = pyqtSignal(int, object)
    _update_check_ready = pyqtSignal(int, object)
    _update_progress_ready = pyqtSignal(int, object, object)
    _update_download_ready = pyqtSignal(int, bool, str)
    _update_prepared_ready = pyqtSignal(int, object)

    def __init__(self, controller: Any = None) -> None:
        super().__init__()
        from app.core.overlay_server import OverlayServerOwner

        self.controller = controller
        self.overlay_server_owner = OverlayServerOwner(controller)
        self._minimize_to_tray: bool = True
        self._force_quit: bool = False
        self._hotkeys_closing = False
        self._dashboard_poll_generation = 0
        self._dashboard_poll_in_flight = False
        self._device_count_snapshot = 0
        self._disrupted_devices_snapshot: frozenset[str] = frozenset()
        self._cut_chain_ui_generation = 0
        self._dashboard_snapshot_ready.connect(
            self._apply_dashboard_status_snapshot
        )
        self._dashboard_snapshot_failed.connect(
            self._apply_dashboard_status_error
        )
        self._cut_chain_event_ready.connect(self._on_cut_chain_event)
        self._setup_update_flow()

        # Frameless drag/resize state
        self._drag_pos: Optional[QPoint] = None
        self._resizing: bool = False
        self._resize_edge: Optional[str] = None
        self._start_geometry = None

        self._setup_ui()
        self._apply_startup_health()
        self._setup_menu()
        self._setup_status_bar()
        restore_window_geometry(self)
        self._fit_window_to_screen()
        self._setup_tray()
        self._setup_tray_hotkey()
        self._setup_disruption_hotkeys()
        self._connect_signals()
        self._register_gui_toast()
        self._check_npcap_on_startup()

        # Periodic timers
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._update_status_bar)
        self._status_timer.start(3000)

        self._stats_timer = QTimer(self)
        self._stats_timer.timeout.connect(self._update_header_stats)
        self._stats_timer.start(2000)

    # ── UI Construction ─────────────────────────────────────────────

    def _fit_window_to_screen(self, *, initial: bool = False) -> None:
        """Keep the frameless title bar reachable on small or scaled displays."""
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if area.isEmpty():
            return
        preferred = QSize(900, 600).boundedTo(area.size())
        minimum = QSize(360, 400) if is_safety_dry_run(self.controller) else preferred
        self.setMinimumSize(minimum.boundedTo(area.size()))
        if self.isMaximized() or self.isFullScreen():
            return  # Setting geometry here would undo the saved window state.

        rect = self.geometry()
        if initial:
            desired = QSize(int(area.width() * 0.85), int(area.height() * 0.85))
            rect.setSize(desired.expandedTo(preferred))
            rect.moveTo(
                area.x() + (area.width() - rect.width()) // 2,
                area.y() + (area.height() - rect.height()) // 2,
            )
        else:
            rect.setSize(rect.size().boundedTo(area.size()))
            rect.moveLeft(max(area.left(), min(rect.left(), area.right() - rect.width() + 1)))
            rect.moveTop(max(area.top(), min(rect.top(), area.bottom() - rect.height() + 1)))
        if rect != self.geometry():
            self.setGeometry(rect)

    def _setup_ui(self) -> None:
        """Build the complete UI hierarchy."""
        admin_text = "ADMIN " if _get_is_admin() else ""
        self.setWindowTitle(f"{admin_text}DupeZ v{CURRENT_VERSION}")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

        self._fit_window_to_screen(initial=True)
        settings = getattr(getattr(self.controller, "state", None), "settings", None)
        self._apply_theme(
            getattr(settings, "theme", "dark"),
            rainbow_speed=getattr(settings, "rainbow_speed", 2.0),
        )

        # Central widget
        central = QWidget()
        central.setObjectName("main_container")
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(0)
        main_layout.setContentsMargins(0, 0, 0, 0)

        self._build_title_bar(main_layout)
        self._build_menubar(main_layout)
        self._build_content_area(main_layout)
        self._apply_compact_rows(getattr(settings, "compact_view", False))

        self.switch_view(0)

    def _build_title_bar(self, parent_layout: QVBoxLayout) -> None:
        """Custom frameless title bar with min/max/close buttons."""
        self.title_bar = QWidget()
        self.title_bar.setObjectName("title_bar")
        self.title_bar.setFixedHeight(44)

        tb = QHBoxLayout(self.title_bar)
        tb.setContentsMargins(16, 0, 8, 0)
        tb.setSpacing(6)

        icon = self.windowIcon()
        if not icon.isNull():
            brand_icon = QLabel()
            brand_icon.setObjectName("shell_icon")
            brand_icon.setFixedSize(24, 24)
            brand_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            brand_icon.setPixmap(icon.pixmap(QSize(24, 24), self.devicePixelRatioF()))
            tb.addWidget(brand_icon)

        brand = QLabel("DupeZ")
        brand.setObjectName("shell_brand")
        tb.addWidget(brand)
        version = QLabel(f"v{CURRENT_VERSION}")
        version.setObjectName("shell_version")
        tb.addWidget(version)

        self._admin_tag: Optional[QLabel] = None
        if _get_is_admin():
            admin_tag = QLabel("Administrator")
            admin_tag.setObjectName("shell_admin")
            admin_tag.setAccessibleName("Administrator")
            admin_tag.setToolTip("Administrator")
            self._admin_tag = admin_tag
            tb.addWidget(admin_tag)
        tb.addStretch()

        for attr, char, label, handler in (
            ("btn_minimize", "−", "Minimize window", self.showMinimized),
            ("btn_maximize", "□", "Maximize window", self._toggle_maximize),
            ("btn_close", "×", "Close window", self.close),
        ):
            btn = QPushButton(char)
            btn.setProperty("uiRole", "windowClose" if attr == "btn_close" else "window")
            btn.setFixedSize(36, 34)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(handler)
            btn.setAccessibleName(label)
            btn.setToolTip(label)
            setattr(self, attr, btn)
            tb.addWidget(btn)

        parent_layout.addWidget(self.title_bar)

    def _build_menubar(self, parent_layout: QVBoxLayout) -> None:
        """Embedded custom menu bar (below title bar, not native)."""
        self._custom_menubar = QMenuBar()
        parent_layout.addWidget(self._custom_menubar)

    def _build_header(self, parent_layout: QVBoxLayout) -> None:
        """Show the current view, session state, and local resource usage."""
        header = QWidget()
        header.setObjectName("header_bar")
        hl = QHBoxLayout(header)
        self._header_layout = hl
        hl.setContentsMargins(16, 10, 16, 10)
        hl.setSpacing(12)

        heading = QVBoxLayout()
        self._heading_layout = heading
        heading.setSpacing(4)
        self._section_title = QLabel()
        self._section_title.setObjectName("shell_section")
        self._section_title.setTextFormat(Qt.TextFormat.PlainText)
        self._section_title.setWordWrap(True)
        self._section_caption = QLabel()
        self._section_caption.setObjectName("shell_caption")
        heading.addWidget(self._section_title)
        heading.addWidget(self._section_caption)
        hl.addLayout(heading, 1)

        dry_run = is_safety_dry_run(self.controller)
        self.status_indicator = QLabel("Dry run" if dry_run else "Ready")
        self.status_indicator.setObjectName("shell_state")
        self.status_indicator.setProperty("uiState", "safe" if dry_run else "ready")
        self.status_indicator.setAccessibleName("Application safety status")
        self.status_indicator.setToolTip("Safety dry-run is active." if dry_run else "The workspace has started.")

        resource_status = QVBoxLayout()
        resource_status.setSpacing(5)
        resource_status.addWidget(self.status_indicator, 0, Qt.AlignmentFlag.AlignRight)
        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        metrics.addStretch()
        self.cpu_label = QLabel("CPU: —")
        self.ram_label = QLabel("RAM: —")
        for metric in (self.cpu_label, self.ram_label):
            metric.setObjectName("shell_metric")
            metrics.addWidget(metric)
        resource_status.addLayout(metrics)
        hl.addLayout(resource_status)

        parent_layout.addWidget(header)

    def _apply_startup_health(self) -> None:
        """Surface controller recovery-safe mode in the persistent header."""
        if self.controller is None or not hasattr(
            self.controller,
            "get_startup_health",
        ):
            return
        health = self.controller.get_startup_health()
        if not health.get("recovery_blocked"):
            return
        self.status_indicator.setText("SAFE MODE · Network disabled")
        self.status_indicator.setProperty("uiState", "safe")
        self.status_indicator.style().unpolish(self.status_indicator)
        self.status_indicator.style().polish(self.status_indicator)
        self.status_indicator.setToolTip(str(health.get("message", "")))

    def _build_content_area(self, parent_layout: QVBoxLayout) -> None:
        """Sidebar rail + stacked view container."""
        content = QWidget()
        cl = QHBoxLayout(content)
        cl.setSpacing(0)
        cl.setContentsMargins(0, 0, 0, 0)

        self.sidebar_rail = QWidget()
        self.sidebar_rail.setObjectName("sidebar_rail")
        self.sidebar_rail.setFixedWidth(166)
        sl = QVBoxLayout(self.sidebar_rail)
        sl.setContentsMargins(10, 12, 10, 12)
        sl.setSpacing(8)

        sidebar_title = QLabel("WORKSPACE")
        sidebar_title.setObjectName("shell_eyebrow")
        sl.addWidget(sidebar_title)

        navigation_scroll = QScrollArea()
        navigation_scroll.setObjectName("shell_navigation_scroll")
        navigation_scroll.setFrameShape(QFrame.Shape.NoFrame)
        navigation_scroll.setWidgetResizable(True)
        navigation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        navigation_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        navigation = QWidget()
        navigation.setObjectName("shell_navigation")
        nav_layout = QVBoxLayout(navigation)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)
        navigation_scroll.setWidget(navigation)
        sl.addWidget(navigation_scroll, 1)

        self.nav_buttons = [self._nav_btn(title) for title, _caption in _SHELL_VIEWS]
        (self.btn_clumsy, self.btn_map, self.btn_accounts,
         self.btn_nettools, self.btn_help) = self.nav_buttons
        for idx, btn in enumerate(self.nav_buttons):
            btn.clicked.connect(lambda _checked, i=idx: self.switch_view(i))
            if btn is not self.btn_help:
                nav_layout.addWidget(btn)
        sl.addWidget(self.btn_help)

        cl.addWidget(self.sidebar_rail)

        workspace = QWidget()
        workspace.setObjectName("workspace_content")
        workspace_layout = QVBoxLayout(workspace)
        self._workspace_layout = workspace_layout
        workspace_layout.setContentsMargins(12, 12, 12, 0)
        workspace_layout.setSpacing(8)
        self._build_header(workspace_layout)
        self.view_stack = QStackedWidget()
        self.clumsy_view = ClumsyControlView(controller=self.controller)
        # Adopt the splash-prewarmed map widget if main.py built one.
        # Fallback to a cold construction so dashboard still builds
        # cleanly when prewarm was skipped or failed.
        self.map_view = consume_prewarmed_map_gui() or DayZMapGUI()
        map_status_signal = getattr(
            self.map_view,
            "webengineStatusChanged",
            None,
        )
        if (
            map_status_signal is not None
            and hasattr(map_status_signal, "connect")
        ):
            map_status_signal.connect(self._on_map_webengine_status)
        self.accounts_view = DayZAccountTracker()
        # NetworkToolsView adopts the AI / Smart Ops and GPC tabs built inside
        # ClumsyControlView. Panels stay owned by clumsy_view so their event
        # handlers (selected_ip, disrupt, etc.) keep working after reparenting.
        ai_tab = getattr(self.clumsy_view, "_ai_panel", None)
        gpc_tab = getattr(self.clumsy_view, "_gpc_panel", None)
        lan_cut_tab = getattr(self.clumsy_view, "_lan_cut_panel", None)
        self.nettools_view = NetworkToolsView(
            controller=self.controller, ai_tab=ai_tab, gpc_tab=gpc_tab,
            lan_cut_tab=lan_cut_tab,
        )
        self.help_view = HelpPanel()
        for view in (self.clumsy_view, self.map_view,
                     self.accounts_view, self.nettools_view,
                     self.help_view):
            self.view_stack.addWidget(view)

        # Plugin panels (extends sidebar + view stack)
        self._load_plugin_panels(nav_layout)
        nav_layout.addStretch()

        if is_safety_dry_run(self.controller):
            self.workspace_picker = _WorkspacePicker()
            self.workspace_picker.setAccessibleName("Workspace page")
            self.workspace_picker.addItems([btn.accessibleName() for btn in self.nav_buttons])
            self.workspace_picker.activated.connect(self.switch_view)
            self.view_stack.currentChanged.connect(self.workspace_picker.setCurrentIndex)
            self.workspace_picker.hide()
            # Share the heading's stretch so hidden titles reserve no space.
            self._heading_layout.addWidget(self.workspace_picker)

        workspace_layout.addWidget(self.view_stack, 1)
        cl.addWidget(workspace, 1)
        parent_layout.addWidget(content, 1)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not hasattr(self, "workspace_picker"):
            return
        compact = self.width() < 760 or self.height() < 510
        if self.workspace_picker.isHidden() != compact:
            return
        transfer_focus = self.workspace_picker.hasFocus() or any(
            button.hasFocus() for button in self.nav_buttons
        )
        if self._admin_tag is not None:
            self._admin_tag.setText("Admin" if compact else "Administrator")
            self.title_bar.layout().setContentsMargins(*((6, 0, 6, 0) if compact else (16, 0, 8, 0)))
            self.title_bar.layout().setSpacing(3 if compact else 6)
        self._workspace_layout.setContentsMargins(*((6, 4, 6, 0) if compact else (12, 12, 12, 0)))
        self._workspace_layout.setSpacing(4 if compact else 8)
        self._header_layout.setContentsMargins(*((6, 4, 6, 4) if compact else (16, 10, 16, 10)))
        self._header_layout.setSpacing(6 if compact else 12)
        self.sidebar_rail.setVisible(not compact)
        self.workspace_picker.setVisible(compact)
        for label in (self._section_title, self._section_caption, self.cpu_label, self.ram_label):
            label.setVisible(not compact)
        self.status_indicator.setWordWrap(compact)
        if transfer_focus:
            target = self.workspace_picker if compact else self.nav_buttons[self.view_stack.currentIndex()]
            target.setFocus()

    @staticmethod
    def _nav_btn(label: str) -> QPushButton:
        """Create a labelled keyboard-accessible navigation button."""
        btn = _WorkspaceButton(label)
        btn.setToolTip(label)
        btn.setAccessibleName(label)
        btn.setCheckable(True)
        btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        btn.setMinimumHeight(36)
        btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn.setObjectName("shell_nav")
        btn.setProperty("uiRole", "nav")
        return btn

    # ── View switching ──────────────────────────────────────────────

    def switch_view(self, index: int) -> None:
        """Activate the view at *index* and update sidebar selection."""
        self.view_stack.setCurrentIndex(index)
        current = self.view_stack.currentIndex()
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == current)
        if hasattr(self, "_section_title") and 0 <= current < len(self.nav_buttons):
            if current < len(_SHELL_VIEWS):
                title, caption = _SHELL_VIEWS[current]
            else:
                title, caption = self.nav_buttons[current].accessibleName(), "Extension"
            self._section_title.setText(title)
            self._section_caption.setText(caption)
        self._refresh_map_status()
        if index == 1:
            status = str(
                getattr(self.map_view, "webengine_status", "unavailable")
            )
            if status == "unavailable" and getattr(self.map_view, "manual_url_ready", False) is True:
                log_info("Map: dashboard view active with manual approved URL")
            elif status == "ready" and getattr(
                self.map_view, "webengine_ready", False
            ):
                log_info("Map: dashboard view active with WebEngine ready")
            elif status in {"deferred", "initializing", "loading"}:
                log_info(f"Map: dashboard view active while WebEngine is {status}")
            else:
                log_error("Map: dashboard view active without WebEngine")

    def _on_map_webengine_status(self, status: str) -> None:
        """Record actual navigation readiness, including async failures."""

        self._refresh_map_status()
        normalized = str(status)
        if normalized == "ready":
            log_info("Map: dashboard WebEngine navigation ready")
            if self.view_stack.currentIndex() == 1:
                log_info("Map: dashboard view active with WebEngine ready")
        elif normalized == "unavailable" and getattr(self.map_view, "manual_url_ready", False) is True:
            if self.view_stack.currentIndex() == 1:
                log_info("Map: dashboard view active with manual approved URL")
        elif normalized in {"failed", "crashed", "unavailable"}:
            log_error(f"Map: dashboard WebEngine state is {normalized}")

    # ── Plugin panels ───────────────────────────────────────────────

    def _load_plugin_panels(self, sidebar_layout: QVBoxLayout) -> None:
        """Discover and mount UI-panel plugins into sidebar + view stack."""
        if not self.controller or not hasattr(self.controller, "plugin_loader"):
            return
        try:
            ui_plugins = self.controller.plugin_loader.get_ui_panel_plugins()
            if not ui_plugins:
                return

            separator = QLabel("EXTENSIONS")
            separator.setObjectName("shell_eyebrow")
            sidebar_layout.addWidget(separator)

            for loaded in ui_plugins:
                try:
                    info = loaded.instance.get_panel_info()
                    widget = loaded.instance.create_widget(parent=self.view_stack)
                    if widget is None:
                        continue
                    view_idx = self.view_stack.count()
                    self.view_stack.addWidget(widget)

                    btn = self._nav_btn(str(info.get("name") or info.get("tooltip") or loaded.name))
                    if info.get("tooltip"):
                        btn.setToolTip(str(info["tooltip"]))
                    btn.clicked.connect(
                        lambda _checked, i=view_idx: self.switch_view(i),
                    )
                    self.nav_buttons.append(btn)
                    sidebar_layout.addWidget(btn)
                    log_info(f"Plugin UI panel loaded: {loaded.name}")
                except Exception as exc:
                    log_error(f"Failed to load plugin UI panel '{loaded.name}': {exc}")
        except Exception as exc:
            log_error(f"Plugin panel loading error: {exc}")

    # ── Header stats ────────────────────────────────────────────────

    def _update_header_stats(self) -> None:
        """Refresh CPU / RAM labels from psutil."""
        try:
            import psutil
            self.cpu_label.setText(f"CPU: {psutil.cpu_percent():.0f}%")
            self.ram_label.setText(f"RAM: {psutil.virtual_memory().percent:.0f}%")
        except Exception:
            pass

    # ── System tray ─────────────────────────────────────────────────

    def _setup_tray(self) -> None:
        """Initialise system-tray icon with context menu."""
        self.tray_icon: Optional[QSystemTrayIcon] = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log_info("System tray not available on this platform")
            self._minimize_to_tray = False
            return

        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setIcon(self.windowIcon())
        self.tray_icon.setToolTip("DupeZ \u2014 No active disruptions")

        tray_menu = QMenu(self)

        self.tray_action_show = QAction("Show DupeZ", self)
        self.tray_action_show.triggered.connect(self._tray_show_window)
        tray_menu.addAction(self.tray_action_show)
        tray_menu.addSeparator()

        self.tray_action_status = QAction("Disruptions: 0", self)
        self.tray_action_status.setEnabled(False)
        tray_menu.addAction(self.tray_action_status)

        self.tray_action_stop_all = QAction("Stop All Disruptions", self)
        self.tray_action_stop_all.triggered.connect(self._stop_all_disruptions)
        tray_menu.addAction(self.tray_action_stop_all)
        tray_menu.addSeparator()

        tray_action_quit = QAction("Quit", self)
        tray_action_quit.triggered.connect(self._tray_quit)
        tray_menu.addAction(tray_action_quit)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        self.tray_icon.show()
        log_info("System tray icon initialized")

    def _setup_tray_hotkey(self) -> None:
        """Register Ctrl+Shift+D to toggle window visibility."""
        if is_safety_dry_run(getattr(self, "controller", None)):
            return
        if not self._minimize_to_tray:
            return
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
            return
        if not KEYBOARD_AVAILABLE or hotkey_manager is None:
            return
        try:
            listener = hotkey_manager.add_listener(
                "tray_toggle",
                callback=self._hotkey_toggle_visibility,
                keys=["ctrl+shift+d"],
                config={"cooldown": 0.5, "enabled": True, "trigger_on_release": True},
            )
            if listener.start():
                log_info("Tray hotkey registered: Ctrl+Shift+D")
            else:
                log_warning(f"Tray hotkey unavailable: {listener.last_error}")
        except Exception as exc:
            log_error(f"Failed to register tray hotkey: {exc}")

    def _setup_disruption_hotkeys(self) -> None:
        self._disruption_hotkeys = DisruptionHotkeys(
            self, manager=hotkey_manager,
            callbacks={
                "start": self._start_disruption_hotkey,
                "stop": self._stop_all_disruptions,
                "panic": self._kill_switch_panic,
            },
            backend_available=(
                KEYBOARD_AVAILABLE
                and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"
            ),
        )
        # The panel owns its existing clicked handlers. Cancel queued global
        # Starts on press, before those handlers can restore network state.
        for name in ("btn_stop", "btn_stop_all"):
            button = getattr(self.clumsy_view, name, None)
            if button is not None:
                button.pressed.connect(self._disruption_hotkeys.cancel_pending_starts)
        self._apply_disruption_hotkeys()

    def _apply_disruption_hotkeys(self) -> None:
        if getattr(self, "_hotkeys_closing", False):
            return
        if is_safety_dry_run(getattr(self, "controller", None)):
            # Never register hooks for a dry-run session. If a live session
            # changes mode, cancel Starts while retaining emergency cleanup.
            self._disruption_hotkeys.cancel_pending_starts()
            if hotkey_manager is not None:
                hotkey_manager.remove_listener("tray_toggle")
            self._sync_panic_shortcut()
            return
        settings = getattr(getattr(self.controller, "state", None), "settings", None)
        if not self._disruption_hotkeys.configure(settings):
            self.statusBar().showMessage(
                "Some global hotkeys are unavailable — press F1 for actual binding status", 10000
            )
        self._sync_panic_shortcut()

    def _sync_panic_shortcut(self) -> None:
        action = getattr(self, "_panic_stop_action", None)
        if action is None:
            return
        owner = getattr(self, "_disruption_hotkeys", None)
        shared_chord = owner is not None and "ctrl+alt+x" in owner.active_keys("panic")
        # Keep the menu action usable, but do not invoke it twice for one chord.
        action.setShortcut("" if shared_chord else "Ctrl+Alt+X")

    def _start_disruption_hotkey(self) -> None:
        """Use the normal selected-target action, only in a ready GUI session."""
        if (
            is_safety_dry_run(getattr(self, "controller", None))
            or getattr(self, "_hotkeys_closing", False)
            or getattr(self, "_update_launch_in_flight", False)
            or getattr(self, "_update_cleanup_confirmed", False)
            or not self.isEnabled()
            or QApplication.activeModalWidget() is not None
        ):
            self.statusBar().showMessage("Global Start ignored while the application is busy", 5000)
            return
        self.clumsy_view._on_disrupt()

    def _stop_global_hotkeys(self) -> bool:
        """Disarm queued starts before independent hook-removal attempts."""
        self._hotkeys_closing = True
        confirmed = True
        owner = getattr(self, "_disruption_hotkeys", None)
        try:
            if owner is not None and not owner.close():
                confirmed = False
        except Exception as exc:
            confirmed = False
            log_error(f"Disruption hotkey cleanup failed: {exc}")
        try:
            if hotkey_manager is not None and hotkey_manager.stop_all() is False:
                confirmed = False
        except Exception as exc:
            confirmed = False
            log_error(f"Global hotkey cleanup failed: {exc}")
        DupeZDashboard._sync_panic_shortcut(self)
        return confirmed

    def _hotkey_toggle_visibility(self) -> None:
        """Thread-safe visibility toggle triggered from hotkey."""
        if is_safety_dry_run(getattr(self, "controller", None)):
            return
        try:
            from PyQt6.QtCore import QMetaObject
            QMetaObject.invokeMethod(
                self, "_toggle_visibility_slot",
                Qt.ConnectionType.QueuedConnection,
            )
        except Exception as exc:
            log_error(f"Hotkey toggle error: {exc}")

    @pyqtSlot()
    def _toggle_visibility_slot(self) -> None:
        """Slot for thread-safe visibility toggle."""
        if (getattr(self, "_hotkeys_closing", False)
                or is_safety_dry_run(getattr(self, "controller", None))):
            return
        if self.isVisible() and not self.isMinimized():
            self._minimize_to_tray_action()
        else:
            self._tray_show_window()

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Handle tray icon activation (double-click to show)."""
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._tray_show_window()

    def _tray_show_window(self) -> None:
        """Restore window from tray."""
        if self.isMaximized():
            self.showMaximized()
        else:
            self.showNormal()
        self._sync_maximize_button()
        self.activateWindow()
        self.raise_()
        if self.tray_icon:
            self.tray_action_show.setText("Hide DupeZ")

    def _minimize_to_tray_action(self) -> None:
        """Minimise the window to system tray."""
        self.hide()
        if self.tray_icon:
            self.tray_action_show.setText("Show DupeZ")
            self.tray_icon.showMessage(
                "DupeZ",
                "Running in background. Ctrl+Shift+D to toggle.",
                QSystemTrayIcon.MessageIcon.Information,
                2000,
            )

    def _tray_quit(self) -> None:
        """Fully quit from tray context menu."""
        self._force_quit = True
        # Hidden prewarmed WebEngine widgets are top-level windows. Closing
        # only the dashboard can therefore leave Qt's event loop alive even
        # after every owned service has shut down. Quit the application only
        # after closeEvent positively accepts the cleanup boundary.
        if self.close():
            application = QApplication.instance()
            if application is not None:
                application.quit()

    def _update_tray_tooltip(self) -> None:
        """Render the tray from the last completed background snapshot."""
        if not self.tray_icon:
            return
        try:
            count = len(self._disrupted_devices_snapshot)
            tip = (
                f"DupeZ \u2014 {count} active disruption{'s' if count != 1 else ''}"
                if count > 0
                else "DupeZ \u2014 No active disruptions"
            )
            self.tray_icon.setToolTip(tip)
            if hasattr(self, "tray_action_status"):
                self.tray_action_status.setText(f"Disruptions: {count}")
        except Exception:
            pass

    # ── Theme ───────────────────────────────────────────────────────

    def _apply_theme(self, theme_name: str = "dark", *, rainbow_speed: float = 2.0) -> None:
        """Apply the shared theme to the entire workspace."""
        try:
            from app.themes.theme_manager import get_theme_manager
            theme = get_theme_manager()
            theme.set_rainbow_speed(rainbow_speed)
            if theme.apply_theme(theme_name) or theme.apply_theme("dark"):
                if self.styleSheet():
                    self.setStyleSheet("")
                return
        except Exception:
            pass
        self.setStyleSheet(_FALLBACK_THEME_QSS)

    # ── Menu bar ────────────────────────────────────────────────────

    def _setup_menu(self) -> None:
        """Populate the custom embedded menu bar."""
        self.menuBar().setVisible(False)
        menubar = self._custom_menubar

        # File
        file_menu = menubar.addMenu("&File")
        self._add_action(file_menu, "&Scan Network", "Ctrl+S",
                         lambda: self.clumsy_view.start_scan())
        self._add_action(file_menu, "&Export Data", "Ctrl+E", self._export_data)
        self._add_action(
            file_menu,
            "Export Active Scenario &Report…",
            "Ctrl+Shift+E",
            self._export_active_scenario_report,
        )
        file_menu.addSeparator()
        self._add_action(file_menu, "Minimize to &Tray", "", self._minimize_to_tray_action)
        self._add_action(file_menu, "E&xit", "Ctrl+Q", self._tray_quit)

        # Tools
        tools_menu = menubar.addMenu("&Tools")
        self._add_action(tools_menu, "&Settings", "Ctrl+,", self._open_settings)
        self._add_action(tools_menu, "Stop All &Disruptions", "Ctrl+D",
                         self._stop_all_disruptions)
        # v5.6.9 additions
        tools_menu.addSeparator()
        self._add_action(tools_menu, "Custom &Preset Editor…", "Ctrl+Shift+P",
                         self._open_preset_editor)
        self._add_action(tools_menu, "&Backup → File…", "",
                         self._on_create_backup)
        self._add_action(tools_menu, "Restore from &Backup…", "",
                         self._on_restore_backup)

        # v5.7.1: multi-account quick-switch. Forward / backward cycle
        # through the tracker accounts plus a "clear" entry. The active
        # account is persisted in app/data/active_account.json and
        # consumed by the episode recorder + audit log for tagging.
        tools_menu.addSeparator()
        self._add_action(tools_menu, "&Next Account", "Ctrl+Alt+A",
                         self._cycle_account_next)
        self._add_action(tools_menu, "Pre&vious Account", "Ctrl+Alt+Shift+A",
                         self._cycle_account_prev)
        self._add_action(tools_menu, "C&lear Active Account", "",
                         self._clear_active_account)

        # v5.7.4: wire the previously-orphaned v5.7.0/v5.7.1 feature
        # backends to actual menu entry points.
        tools_menu.addSeparator()
        self._add_action(tools_menu, "&Risk Score…", "",
                         self._show_risk_score)
        self._add_action(tools_menu, "&Diagnostics…", "F2",
                         self._show_diagnostics)
        self._add_action(tools_menu, "Audit &Webhook…", "",
                         self._show_audit_webhook_config)
        self._add_action(
            tools_menu,
            "Cut-&Chain Configurator…",
            "Ctrl+Shift+C",
            self._open_cut_chain_configurator,
        )
        self._add_action(tools_menu, "Network &Health…", "Ctrl+F2",
                         self._show_network_health)
        self._panic_stop_action = self._add_action(
            tools_menu, "&Kill Switch — Panic Stop", "Ctrl+Alt+X", self._kill_switch_panic
        )
        self._add_action(tools_menu, "Toggle &OBS Overlay Server", "",
                         self._toggle_obs_overlay)

        # View
        view_menu = menubar.addMenu("&View")
        self._add_action(view_menu, "&Clumsy Control", "Ctrl+1",
                         lambda: self.switch_view(0))
        self._add_action(view_menu, "&Map", "Ctrl+2",
                         lambda: self.switch_view(1))
        self._add_action(view_menu, "&Accounts", "Ctrl+3",
                         lambda: self.switch_view(2))
        self._add_action(view_menu, "&Network Tools", "Ctrl+4",
                         lambda: self.switch_view(3))

        # Help
        help_menu = menubar.addMenu("&Help")
        self._add_action(help_menu, "Check for &Updates", "", self._check_for_updates)
        help_menu.addSeparator()
        self._add_action(help_menu, "&Hotkeys", "F1", self._show_hotkeys)
        self._add_action(help_menu, "&About", "", self._show_about)

    def _add_action(self, menu: QMenu, text: str, shortcut: str,
                    callback: Any) -> QAction:
        """Helper: add a ``QAction`` to *menu*."""
        action = QAction(text, self)
        action.setAutoRepeat(False)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(callback)
        menu.addAction(action)
        return action

    # ── Status bar ──────────────────────────────────────────────────

    def _setup_status_bar(self) -> None:
        """Create the bottom status bar with counts and actual map readiness."""
        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.setStatusBar(self.status_bar)
        self.device_status_label = QLabel("Devices: 0")
        self.disruption_status_label = QLabel("Disruptions: 0")
        self.device_status_label.setAccessibleName("Discovered device count")
        self.disruption_status_label.setAccessibleName(
            "Active operation count"
        )
        self.status_bar.addWidget(self.device_status_label)
        self.status_bar.addPermanentWidget(self.disruption_status_label)

        self._gpu_tier_label = QLabel()
        self._gpu_tier_label.setContentsMargins(0, 0, 2, 0)
        self._gpu_tier_label.setAccessibleName("Map renderer status")
        self.status_bar.addPermanentWidget(self._gpu_tier_label)
        self._refresh_map_status()

    def _refresh_map_status(self) -> None:
        """Show available map behavior before advertising a renderer setting."""
        label = getattr(self, "_gpu_tier_label", None)
        if label is None:
            return  # Map signals can arrive before the status bar is created.
        view = getattr(self, "map_view", None)
        status = getattr(view, "webengine_status", "unavailable")
        state = "neutral"
        if status == "unavailable" and getattr(view, "manual_url_ready", False) is True:
            text, tooltip = "Manual URL", "Open the approved map URL manually in your browser."
        elif status == "ready" and getattr(view, "webengine_ready", False) is True:
            tier = os.environ.get("DUPEZ_MAP_RENDERER_TIER", "tier3_cpu")
            text = {"tier1_hw": "GPU", "tier3_cpu": "CPU"}.get(tier, "Ready")
            tooltip = "Embedded map ready."
            if text in {"GPU", "CPU"}:
                tooltip += f" Configured renderer: {text}."
            state = "ready"
        elif status in {"deferred", "initializing", "loading"}:
            text = {"deferred": "Not loaded", "initializing": "Starting", "loading": "Loading"}[status]
            tooltip = "Embedded map navigation is not ready."
        else:
            text = {"failed": "Failed", "crashed": "Crashed"}.get(status, "Unavailable")
            tooltip = "Embedded map unavailable. Open the Map view for details."
            state = "warning"
        label.setText(f"Map: {text}")
        label.setToolTip(tooltip)
        label.setAccessibleDescription(tooltip)
        if label.property("uiState") != state:
            label.setProperty("uiState", state)
            label.style().unpolish(label)
            label.style().polish(label)

    def _update_status_bar(self) -> None:
        """Request the shared status-bar/tray snapshot off the Qt thread."""
        self._refresh_map_status()
        controller = self.controller
        if controller is None or self._dashboard_poll_in_flight:
            return

        self._dashboard_poll_generation += 1
        generation = self._dashboard_poll_generation
        self._dashboard_poll_in_flight = True

        def _fetch() -> None:
            try:
                devices = controller.get_devices()
                disrupted = controller.get_disrupted_devices()
                self._dashboard_snapshot_ready.emit(
                    generation,
                    len(devices),
                    disrupted,
                )
            except Exception as exc:
                self._dashboard_snapshot_failed.emit(
                    generation,
                    f"{type(exc).__name__}: {exc}",
                )

        threading.Thread(
            target=_fetch,
            daemon=True,
            name="DupeZDashboardStatusRefresh",
        ).start()

    @pyqtSlot(int, int, object)
    def _apply_dashboard_status_snapshot(
        self,
        generation: int,
        device_count: int,
        disrupted: object,
    ) -> None:
        """Update status bar and tray from the newest worker result."""
        if generation != self._dashboard_poll_generation:
            return
        self._dashboard_poll_in_flight = False
        if not isinstance(disrupted, (list, tuple, set, frozenset)):
            self._apply_dashboard_status_error(
                generation,
                "controller returned invalid disrupted-device state",
            )
            return
        self._device_count_snapshot = max(0, int(device_count))
        self._disrupted_devices_snapshot = frozenset(
            ip for ip in disrupted if isinstance(ip, str) and ip
        )

        self.device_status_label.setText(
            f"Devices: {self._device_count_snapshot}"
        )
        count = len(self._disrupted_devices_snapshot)
        self.disruption_status_label.setText(f"Disruptions: {count}")
        status = self.disruption_status_label
        state = "danger" if count else "neutral"
        if status.property("uiState") != state:
            status.setProperty("uiState", state)
            status.style().unpolish(status)
            status.style().polish(status)
        self._update_tray_tooltip()

    @pyqtSlot(int, str)
    def _apply_dashboard_status_error(
        self,
        generation: int,
        message: str,
    ) -> None:
        """Release the guard after a failed snapshot without clearing state."""
        if generation != self._dashboard_poll_generation:
            return
        self._dashboard_poll_in_flight = False
        log_error(f"Dashboard status refresh error: {message}")

    # ── Signal wiring ───────────────────────────────────────────────

    def _connect_signals(self) -> None:
        """Wire up cross-widget signals."""
        try:
            if hasattr(self, "clumsy_view"):
                self.clumsy_view.scan_started.connect(
                    lambda: self.status_bar.showMessage("Scanning network...", 3000),
                )
                self.clumsy_view.scan_finished.connect(
                    lambda devs: self.status_bar.showMessage(
                        f"Scan complete \u2014 {len(devs)} devices", 3000,
                    ),
                )
        except Exception as exc:
            log_error(f"Signal connection error: {exc}")

    # ── GUI toast / Npcap status ────────────────────────────────────

    def _register_gui_toast(self) -> None:
        """Route backend toast emissions to our status bar on the main thread."""
        try:
            from app.logs.gui_notify import register_gui_toast
            from PyQt6.QtCore import QMetaObject, Q_ARG, Qt as _Qt

            def _emit(level: str, msg: str) -> None:
                ms = 4000 if level == "info" else 8000
                prefix = {"info": "", "warn": "\u26A0 ", "error": "\u2716 "}.get(level, "")
                try:
                    QMetaObject.invokeMethod(
                        self.status_bar, "showMessage",
                        _Qt.ConnectionType.QueuedConnection,
                        Q_ARG(str, f"{prefix}{msg}"),
                        Q_ARG(int, ms),
                    )
                except Exception:
                    pass

            register_gui_toast(_emit)
        except Exception as exc:
            log_error(f"gui_toast register failed: {exc}")

    def _check_npcap_on_startup(self) -> None:
        """Surface Npcap status once at startup so the operator knows
        whether WiFi same-net interception / LAN Cut is available."""
        try:
            from app.network.npcap_check import check_npcap
            status = check_npcap()
            if status.available:
                self.status_bar.showMessage(status.short(), 4000)
            else:
                self.status_bar.showMessage(
                    f"\u26A0 {status.short()} \u2014 LAN Cut + WiFi "
                    f"same-net interception unavailable. See LAN Cut tab.",
                    10000,
                )
        except Exception as exc:
            log_error(f"npcap check failed: {exc}")

    # ── User actions ────────────────────────────────────────────────

    def _apply_compact_rows(self, compact: bool) -> None:
        """Apply the saved row density to the built-in workspace tables."""
        for view in (self.clumsy_view, self.accounts_view, self.nettools_view):
            for table in view.findChildren(QTableWidget):
                header = table.verticalHeader()
                regular_style = table.property("regularRowStyle")
                if compact:
                    if regular_style is None:
                        regular_style = table.styleSheet()
                        table.setProperty("regularRowStyle", regular_style)
                        table.setProperty("regularRowWordWrap", table.wordWrap())
                        table.setWordWrap(False)
                        table.setStyleSheet(
                            regular_style
                            + "\nQTableWidget::item { padding-top: 2px; padding-bottom: 2px; }"
                        )
                    # Startup runs before show(), when the theme's font may still be pending.
                    table.ensurePolished()
                    content_height = max(table.fontMetrics().height(), table.iconSize().height())
                    header.setDefaultSectionSize(max(header.minimumSectionSize(), content_height + 6))
                elif regular_style is not None:
                    table.setStyleSheet(regular_style)
                    table.setWordWrap(table.property("regularRowWordWrap"))
                    header.resetDefaultSectionSize()
                    table.setProperty("regularRowStyle", None)
                    table.setProperty("regularRowWordWrap", None)

    def _open_settings(self) -> None:
        """Launch the settings dialog."""
        try:
            if not self.controller:
                return
            self.controller.state.load_settings()
            dialog = SettingsDialog(
                self.controller.state.settings,
                self,
                controller=self.controller,
            )
            try:
                result = dialog.exec()
            finally:
                dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted:
                self._apply_compact_rows(self.controller.state.settings.compact_view)
                self._apply_disruption_hotkeys()
        except Exception as exc:
            log_error(f"Settings error: {exc}")

    def _stop_all_disruptions(self) -> None:
        """Emergency-stop all active disruptions."""
        owner = getattr(self, "_disruption_hotkeys", None)
        if owner is not None:
            owner.cancel_pending_starts()
        if not self.controller:
            self.status_bar.showMessage(
                "Stop unavailable — controller is not initialized", 5000
            )
            return
        if self.controller.stop_all_disruptions() is True:
            self.status_bar.showMessage("All disruptions stopped", 3000)
            return
        log_error("Stop All cleanup was not confirmed")
        self.status_bar.showMessage(
            "Cleanup not confirmed — retry Stop All or Panic Stop", 8000
        )

    # v5.6.9 menu handlers ─────────────────────────────────────────────
    def _open_preset_editor(self) -> None:
        """Open the custom preset editor dialog.

        On close, refresh the clumsy-control dropdown so newly-saved
        custom presets appear without requiring an app restart.
        """
        try:
            from app.gui.dialogs.preset_editor_dialog import PresetEditorDialog
            PresetEditorDialog(self).exec()
        except Exception as exc:
            log_error(f"open preset editor failed: {exc}")
            QMessageBox.critical(
                self, "Preset Editor",
                f"Could not open the editor: {exc}"
            )
            return
        # Best-effort: trigger the dropdown refresh on the clumsy view.
        # The view may not be initialized yet on very early invocations,
        # so guard with hasattr and swallow internal errors.
        try:
            view = getattr(self, "clumsy_view", None)
            refresh = getattr(view, "_refresh_preset_dropdown", None)
            if callable(refresh):
                refresh()
        except Exception as exc:
            log_warning(f"preset dropdown refresh failed: {exc}")

    def _on_create_backup(self) -> None:
        """Create a one-click backup bundle of all DupeZ data."""
        try:
            from app.core.backup import create_backup
            from app.core.app_paths import backups_dir

            default_dir = backups_dir()
            default_dir.mkdir(parents=True, exist_ok=True)
            path, _ = QFileDialog.getSaveFileName(
                self, "Create Backup",
                str(
                    default_dir
                    / f"dupez-backup-{__import__('time').strftime('%Y%m%d_%H%M%S')}.zip"
                ),
                "DupeZ Backup (*.zip);;Encrypted DupeZ Backup (*.zip.dpapi)",
            )
            if not path:
                return
            encrypt = path.endswith(".dpapi")
            out = create_backup(path, encrypt=encrypt)
            QMessageBox.information(
                self, "Backup Complete",
                f"Bundle written to:\n{out}"
            )
        except Exception as exc:
            log_error(f"create_backup failed: {exc}")
            QMessageBox.critical(
                self, "Backup Failed", f"{exc}"
            )

    # v5.7.1 multi-account quick-switch handlers ──────────────────────
    def _cycle_account_next(self) -> None:
        """Cycle the active-account marker forward to the next tracker entry."""
        try:
            from app.core import account_quick_switch as aqs
            new_name = aqs.cycle_active_account(1)
            if new_name:
                self.status_bar.showMessage(
                    f"Active account: {new_name}", 4000
                )
            else:
                self.status_bar.showMessage(
                    "Could not save active account; selection unchanged"
                    if aqs.active_account_names()
                    else "No accounts in tracker — add one first", 4000
                )
        except Exception as exc:
            log_error(f"cycle_account_next failed: {exc}")

    def _cycle_account_prev(self) -> None:
        """Cycle the active-account marker backward to the prior tracker entry."""
        try:
            from app.core import account_quick_switch as aqs
            new_name = aqs.cycle_active_account(-1)
            if new_name:
                self.status_bar.showMessage(
                    f"Active account: {new_name}", 4000
                )
            else:
                self.status_bar.showMessage(
                    "Could not save active account; selection unchanged"
                    if aqs.active_account_names()
                    else "No accounts in tracker — add one first", 4000
                )
        except Exception as exc:
            log_error(f"cycle_account_prev failed: {exc}")

    def _clear_active_account(self) -> None:
        """Unset the active-account marker. Episodes will no longer be tagged."""
        try:
            from app.core import account_quick_switch as aqs
            if aqs.clear_active_account():
                self.status_bar.showMessage("Active account cleared", 3000)
            else:
                self.status_bar.showMessage(
                    "Could not clear active account; selection unchanged", 4000,
                )
        except Exception as exc:
            log_error(f"clear_active_account failed: {exc}")

    # v5.7.4 — wire the orphaned v5.7.0/v5.7.1 feature backends ─────────
    def _show_risk_score(self) -> None:
        """Compute and display the current risk score with its breakdown."""
        try:
            from app.core.risk_score import compute_risk_score
            score = compute_risk_score()
            lines = [
                f"Risk score: {score.score}/100  ({score.band.upper()})",
                "",
                score.advisory,
                "",
                "Factor breakdown:",
            ]
            for c in score.contributions:
                lines.append(f"  +{c.value:>3}/{c.cap:<3}  {c.label}")
                if c.detail:
                    lines.append(f"           {c.detail}")
            QMessageBox.information(
                self, "DupeZ Risk Score", "\n".join(lines)
            )
        except Exception as exc:
            log_error(f"risk score display failed: {exc}")
            QMessageBox.warning(self, "Risk Score", f"Could not compute: {exc}")

    def _show_diagnostics(self) -> None:
        """Display diagnostics while local checks run outside the UI thread."""
        try:
            from app.core.diagnostics import run_all_checks
            from app.gui.diagnostics_dialog import DiagnosticsDialog

            dialog = getattr(self, "_diagnostics_dialog", None)
            if dialog is None:
                dialog = DiagnosticsDialog([], self)
                self._diagnostics_dialog = dialog
            if dialog.isVisible():
                dialog.raise_()
                dialog.activateWindow()
                return
            dialog.start_checks(run_all_checks)
            dialog.exec()
        except Exception as exc:
            log_error(
                f"diagnostics display failed ({type(exc).__name__})"
            )
            QMessageBox.warning(
                self,
                "Diagnostics",
                "Could not run diagnostics. Review the local application log "
                "and try again.",
            )

    def _show_audit_webhook_config(self) -> None:
        """Open the sealed audit-webhook configuration surface."""
        try:
            from app.gui.audit_webhook_dialog import AuditWebhookDialog

            AuditWebhookDialog(self).exec()
        except Exception:
            log_error("Audit webhook configuration dialog failed")
            QMessageBox.warning(
                self,
                "Audit Webhook",
                "Could not open audit webhook configuration. No stored URL "
                "was read or displayed.",
            )

    def _open_cut_chain_configurator(self) -> None:
        """Edit and start one authorized, controller-owned cut chain."""
        controller = self.controller
        if controller is None or not hasattr(controller, "start_cut_chain"):
            QMessageBox.warning(
                self,
                "Cut Chain Unavailable",
                "The active controller does not support configured chains.",
            )
            return

        view = getattr(self, "clumsy_view", None)
        selected = set(getattr(view, "selected_ips", set()) or set())
        if len(selected) > 1:
            QMessageBox.warning(
                self,
                "One Target Required",
                "A cut chain runs on exactly one device. Clear the other "
                "selections and try again.",
            )
            return
        target_ip = next(iter(selected), "")
        if not target_ip:
            target_ip = str(getattr(view, "selected_ip", "") or "")
        if not target_ip:
            state = getattr(controller, "state", None)
            target_ip = str(getattr(state, "selected_ip", "") or "")

        try:
            from app.gui.cut_chain_dialog import CutChainConfiguratorDialog

            dialog = CutChainConfiguratorDialog(
                target_ip,
                safety_policy=getattr(controller, "safety_policy", None),
                parent=self,
            )
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            config = dialog.selected_config()
            if config is None:
                raise ValueError("dialog returned no validated configuration")

            self._cut_chain_ui_generation += 1
            ui_generation = self._cut_chain_ui_generation

            def _on_event(event: object) -> None:
                self._cut_chain_event_ready.emit(ui_generation, event)

            generation = controller.start_cut_chain(
                config,
                on_event=_on_event,
            )
            if not generation:
                self._cut_chain_ui_generation += 1
                QMessageBox.warning(
                    self,
                    "Cut Chain Refused",
                    "The chain did not start. Recheck the target, safety "
                    "scope, engine readiness, and local application log.",
                )
                return
            self.status_bar.showMessage(
                f"Cut chain started ({len(config.stages)} stages)",
                5000,
            )
        except Exception as exc:
            log_error(
                "Cut-chain configurator failed "
                f"({type(exc).__name__})"
            )
            QMessageBox.warning(
                self,
                "Cut Chain",
                "Could not open or start the chain. No unvalidated "
                "configuration was executed.",
            )

    @pyqtSlot(int, object)
    def _on_cut_chain_event(self, generation: int, event: object) -> None:
        """Render runner progress only for the newest configured chain."""
        if generation != self._cut_chain_ui_generation:
            return
        kind = str(getattr(event, "kind", "") or "")
        stage_idx = int(getattr(event, "stage_idx", -1))
        if kind == "stage_start":
            self.status_bar.showMessage(
                f"Cut chain stage {stage_idx + 1} active",
                5000,
            )
        elif kind == "stage_end":
            self.status_bar.showMessage(
                f"Cut chain stage {stage_idx + 1} released",
                5000,
            )
        elif kind == "complete":
            self.status_bar.showMessage(
                "Cut chain complete — target released",
                6000,
            )
        elif kind == "halt":
            self.status_bar.showMessage(
                "Cut chain stopped — target released",
                6000,
            )
        elif kind == "error":
            detail = str(getattr(event, "detail", "") or "").casefold()
            if "release could not be confirmed" in detail:
                self.status_bar.showMessage(
                    "Cut chain failed — release not confirmed; retry Panic Stop",
                    8000,
                )
            else:
                self.status_bar.showMessage(
                    "Cut chain failed — target released; review the local log",
                    8000,
                )

    def _show_network_health(self) -> None:
        """Display a concise, privacy-preserving health summary."""
        try:
            from app.core.network_health import build_network_health_snapshot

            snapshot = build_network_health_snapshot()
            overall = snapshot["overall"]
            summary = overall["summary"]
            adapters = snapshot["network"]["adapters"]
            route = snapshot["network"]["default_route"]
            lines = [
                f"Health score: {overall['score']}/100",
                f"Status: {overall['status'].upper()}",
                (
                    "Checks: "
                    f"{summary['pass']} pass, {summary['warn']} warn, "
                    f"{summary['fail']} fail"
                ),
                "",
                (
                    "Adapters: "
                    f"{adapters.get('up_adapter_count', '?')}/"
                    f"{adapters.get('adapter_count', '?')} up"
                ),
                f"Default route: {route.get('kind', 'unknown')}",
                (
                    "Windows Packet Monitor: "
                    f"{'available' if snapshot['capabilities']['pktmon_available'] else 'unavailable'}"
                ),
                f"Recovery pending: {snapshot['recovery']['pending']}",
            ]
            if snapshot["recommendations"]:
                lines.extend(["", "Recommended next actions:"])
                lines.extend(
                    f"• {item}" for item in snapshot["recommendations"]
                )
            box = QMessageBox(self)
            box.setWindowTitle("DupeZ Network Health")
            box.setAccessibleName("DupeZ Network Health summary")
            box.setAccessibleDescription(
                "Network readiness, safety, recovery, and diagnostic results"
            )
            box.setIcon(
                QMessageBox.Icon.Critical
                if summary["fail"]
                else QMessageBox.Icon.Warning
                if summary["warn"]
                else QMessageBox.Icon.Information
            )
            box.setText("\n".join(lines))
            box.exec()
        except Exception as exc:
            log_error(f"network health display failed: {exc}")
            QMessageBox.warning(
                self,
                "Network Health",
                f"Could not build health snapshot: {exc}",
            )

    def _kill_switch_panic(self) -> None:
        """Immediate panic-stop of all disruptions (manual kill switch)."""
        owner = getattr(self, "_disruption_hotkeys", None)
        if owner is not None:
            owner.cancel_pending_starts()
        try:
            stopped = bool(
                self.controller
                and self.controller.fire_manual_kill_switch(
                    "dashboard panic stop"
                ) is True
            )
            if not stopped:
                log_error("Kill switch panic cleanup was not confirmed")
                self.status_bar.showMessage(
                    "KILL SWITCH — cleanup not confirmed; retry Panic Stop",
                    8000,
                )
                QMessageBox.critical(
                    self,
                    "Kill Switch",
                    "Panic-stop could not confirm that every disruption was "
                    "released. Retry Panic Stop and verify network state.",
                )
                return
            self.status_bar.showMessage(
                "KILL SWITCH — all disruptions stopped", 5000
            )
            log_warning("Kill switch panic-stop invoked by operator")
        except Exception as exc:
            log_error(f"kill switch panic failed: {exc}")
            QMessageBox.critical(
                self, "Kill Switch",
                f"Panic-stop encountered an error: {exc}\n"
                f"Check that disruptions actually stopped."
            )

    def _toggle_obs_overlay(self) -> None:
        """Start or stop the OBS overlay HTTP server."""
        try:
            from app.core.overlay_server import OverlayServerOwner
            from app.core.data_persistence import settings_manager

            owner = getattr(self, "overlay_server_owner", None)
            if owner is None:
                owner = OverlayServerOwner(self.controller)
                self.overlay_server_owner = owner

            if owner.owned:
                if not owner.stop():
                    QMessageBox.warning(
                        self,
                        "OBS Overlay",
                        "The overlay server did not confirm shutdown. Its "
                        "resources remain owned so cleanup can be retried.",
                    )
                    return
                try:
                    settings_manager.update_setting(
                        "obs_overlay_enabled",
                        False,
                    )
                except Exception as exc:
                    log_error(
                        "OBS overlay stopped, but the disabled preference "
                        f"could not be saved: {exc}"
                    )
                    QMessageBox.warning(
                        self,
                        "OBS Overlay Stopped",
                        "The overlay server stopped, but that preference "
                        "could not be saved. It may auto-start next launch.",
                    )
                    return
                self.status_bar.showMessage("OBS overlay stopped", 4000)
                return

            if not owner.start():
                retained = (
                    " Cleanup resources remain owned for a retry."
                    if owner.owned
                    else ""
                )
                QMessageBox.warning(
                    self, "OBS Overlay",
                    "Could not start the overlay server. The configured "
                    f"address ({owner.base_url}) may already be in use."
                    f"{retained}"
                )
                return

            try:
                settings_manager.update_setting("obs_overlay_enabled", True)
            except Exception as exc:
                rollback_ok = owner.stop()
                log_error(
                    "OBS overlay enabled preference could not be saved; "
                    f"runtime rollback confirmed={rollback_ok}: {exc}"
                )
                QMessageBox.warning(
                    self,
                    "OBS Overlay",
                    (
                        "The overlay start was rolled back because its "
                        "enabled preference could not be saved."
                        if rollback_ok
                        else "The enabled preference could not be saved and "
                        "server cleanup was not confirmed. Cleanup ownership "
                        "has been retained for another stop attempt."
                    ),
                )
                return
            QMessageBox.information(
                self, "OBS Overlay Started",
                f"Overlay server running. Add this as a Browser Source "
                f"in OBS:\n\n{owner.base_url}/overlay.html\n\n"
                f"It auto-starts on future launches until you toggle "
                f"it off here."
            )
        except Exception as exc:
            log_error(f"OBS overlay toggle failed: {exc}")
            QMessageBox.warning(
                self, "OBS Overlay", f"Could not toggle: {exc}"
            )

    def _on_restore_backup(self) -> None:
        """Restore from a previously-created backup bundle."""
        try:
            from app.core.backup import restore_backup
            path, _ = QFileDialog.getOpenFileName(
                self, "Restore Backup", "",
                "DupeZ Backup (*.zip *.zip.dpapi);;All Files (*)",
            )
            if not path:
                return
            # Dry-run preview first so the operator can confirm impact.
            preview = restore_backup(path, dry_run=True)
            if not preview.ok:
                reason = preview.error or next(
                    iter(preview.failed.values()),
                    "The backup contains corrupted files.",
                )
                QMessageBox.critical(
                    self, "Restore Failed",
                    f"The backup could not be restored completely.\n\n"
                    f"{reason}\n\nNo files were restored.",
                )
                return
            count = len(preview.restored)
            if QMessageBox.question(
                self, "Confirm Restore",
                f"This will overwrite {count} files in your DupeZ "
                f"install with the bundle's contents.\n\nContinue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            result = restore_backup(path, dry_run=False)
            if result.ok:
                QMessageBox.information(
                    self, "Restore Complete",
                    f"Restored {len(result.restored)} files. "
                    f"Restart DupeZ for changes to take full effect."
                )
            else:
                reason = result.error or next(
                    iter(result.failed.values()),
                    "The backup contains corrupted files.",
                )
                QMessageBox.warning(
                    self, "Restore Issues",
                    f"Restored {len(result.restored)}, "
                    f"failed {len(result.failed)}.\n\n"
                    f"{reason}\n\nSee logs for details."
                )
        except Exception as exc:
            log_error(f"restore_backup failed: {exc}")
            QMessageBox.critical(
                self, "Restore Failed", f"{exc}"
            )

    def _export_data(self) -> None:
        """Export device list to CSV."""
        try:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Export", "dupez_devices.csv", "CSV (*.csv)",
            )
            if filename and self.controller:
                devices = self.controller.get_devices()
                with open(filename, "w", encoding="utf-8") as fh:
                    fh.write("IP,MAC,Hostname,Vendor,Blocked\n")
                    for d in devices:
                        fh.write(f"{d.ip},{d.mac},{d.hostname},{d.vendor},{d.blocked}\n")
                self.status_bar.showMessage(f"Exported to {filename}", 3000)
        except Exception as exc:
            log_error(f"Export error: {exc}")

    def _export_active_scenario_report(self) -> None:
        """Export scope/deadline state without raw targets or parameters."""
        try:
            if not self.controller:
                return
            directory = QFileDialog.getExistingDirectory(
                self,
                "Choose Scenario Report Folder",
            )
            if not directory:
                return
            from app.core.scenario_report import (
                build_scenario_report,
                write_scenario_report,
            )

            report = build_scenario_report(
                self.controller.get_active_operations()
            )
            path = write_scenario_report(report, output_dir=directory)
            QMessageBox.information(
                self,
                "Scenario Report Exported",
                "Privacy-preserving report written to:\n"
                f"{path}\n\n"
                "Targets are masked and parameter values are fingerprinted.",
            )
        except Exception as exc:
            log_error(f"scenario report export failed: {exc}")
            QMessageBox.warning(
                self,
                "Scenario Report",
                f"Could not export report: {exc}",
            )

    def _show_hotkeys(self) -> None:
        """Show actual window shortcuts and backend registration status."""
        rows: list[str] = []
        try:
            for menu_action in self._custom_menubar.actions():
                menu = menu_action.menu()
                if menu is None:
                    continue
                for act in menu.actions():
                    if act.isSeparator():
                        continue
                    sc = act.shortcut().toString()
                    if not sc:
                        continue
                    label = act.text().replace("&", "").strip()
                    rows.append(
                        f"<tr><td style='padding-right:18px;'><b>{html.escape(sc)}</b>"
                        f"</td><td>{html.escape(label)}</td></tr>"
                    )
        except Exception as exc:  # pragma: no cover - defensive
            log_error(f"hotkey reference build failed: {exc}")
        global_rows: list[str] = []
        tray = hotkey_manager.get_listener("tray_toggle") if hotkey_manager is not None else None
        tray_keys = tray.get_active_keys() if tray is not None else []
        tray_status = "Registered (key release)" if tray_keys else "Disabled / unavailable"
        global_rows.append(
            "<tr><td>Toggle Window</td><td>ctrl+shift+d</td>"
            f"<td>{html.escape(', '.join(tray_keys) or 'None')}</td>"
            f"<td>{tray_status}</td></tr>"
        )
        owner = getattr(self, "_disruption_hotkeys", None)
        if owner is not None:
            labels = {"start": "Start selected disruption", "stop": "Stop All", "panic": "Panic Stop"}
            for binding in owner.status():
                state = binding["state"]
                if binding["error"]:
                    state += ": " + binding["error"]
                cells = [labels[binding["action"]], binding["configured"],
                         ", ".join(binding["active"]) or "None", state]
                global_rows.append("<tr>" + "".join(
                    f"<td>{html.escape(cell)}</td>" for cell in cells
                ) + "</tr>")
        QMessageBox.information(self, "Hotkeys", (
            "<h3>DupeZ window shortcuts</h3>"
            "<table cellpadding='3'>" + "".join(rows) + "</table>"
            "<h3>Global hooks</h3><table cellpadding='3'>"
            "<tr><th>Action</th><th>Configured</th><th>Armed</th><th>Status</th></tr>"
            + "".join(global_rows) + "</table>"
            "<p>Configure in Settings → Hotkeys. Global actions fire on key release. "
            "Registered means the backend accepted the hook; other applications "
            "may consume it. Verify Stop/Panic in your controlled test environment. "
            "Menu emergency actions remain available.</p>"
        ))

    def _setup_update_flow(self) -> None:
        """Keep updater workers and delayed installation handoff owned by Qt."""
        self._update_generation = 0
        self._update_check_in_flight = False
        self._update_download_in_flight = False
        self._update_launch_in_flight = False
        self._update_cleanup_confirmed = False
        self._prepared_update = None
        self._update_check_ready.connect(
            self._on_update_check_ready, Qt.ConnectionType.QueuedConnection,
        )
        self._update_progress_ready.connect(
            self._on_update_progress, Qt.ConnectionType.QueuedConnection,
        )
        self._update_download_ready.connect(
            self._on_update_download_ready, Qt.ConnectionType.QueuedConnection,
        )
        self._update_prepared_ready.connect(
            self._on_update_prepared, Qt.ConnectionType.QueuedConnection,
        )
        self._update_handoff_timer = QTimer(self)
        self._update_handoff_timer.setSingleShot(True)
        self._update_handoff_timer.setInterval(1500)
        self._update_handoff_timer.timeout.connect(self._tray_quit)

    def _stop_update_callbacks(self) -> None:
        """Discard pending updater UI callbacks when leaving the dashboard."""
        self._update_generation = getattr(self, "_update_generation", 0) + 1
        self._update_check_in_flight = False
        self._update_download_in_flight = False
        prepared = getattr(self, "_prepared_update", None)
        self._prepared_update = None
        if prepared is not None:
            prepared.cancel()
        timer = getattr(self, "_update_handoff_timer", None)
        if timer is not None:
            timer.stop()

    def _check_for_updates(self) -> None:
        """Check asynchronously, allowing only one update interaction at once."""
        if is_safety_dry_run(getattr(self, "controller", None)):
            return
        if (
            self._update_check_in_flight
            or self._update_download_in_flight
            or self._update_handoff_timer.isActive()
        ):
            return
        self._update_generation += 1
        self._update_check_in_flight = True
        generation = self._update_generation
        self.statusBar().showMessage("Checking for updates...", 0)

        def on_result(result: object) -> None:
            try:
                self._update_check_ready.emit(generation, result)
            except RuntimeError:
                pass  # The window may have been destroyed during the check.

        try:
            from app.core.updater import updater
            updater.check_async(callback=on_result)
        except Exception as exc:
            self._on_update_check_ready(generation, {"error": str(exc)})

    @pyqtSlot(int, object)
    def _on_update_check_ready(self, generation: int, result: object) -> None:
        """Present a completed check on the GUI thread, including consent."""
        if generation != self._update_generation or not self._update_check_in_flight:
            return
        try:
            from app.core.updater import updater
            self.statusBar().clearMessage()
            if not isinstance(result, dict):
                raise ValueError("Invalid update check response")
            if result.get("error"):
                QMessageBox.warning(
                    self, "Update Check",
                    f"Could not check for updates:\n{result['error']}",
                )
            elif result.get("update_available"):
                prompt = UpdateAvailableDialog(
                    self, result["latest_version"], result["current_version"],
                    result.get("release_notes") or "",
                )
                prompt.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                choice = prompt.exec()
                if generation != self._update_generation:
                    return
                if choice == UpdateAvailableDialog.INSTALL:
                    self._do_auto_update()
                elif choice == UpdateAvailableDialog.BROWSER:
                    updater.open_download()
            else:
                version = result.get("current_version") or CURRENT_VERSION
                message = f"You're running DupeZ v{version}."
                latest = result.get("latest_version")
                if latest:
                    message += f"\nThe latest published release is v{latest}."
                QMessageBox.information(
                    self, "Update Check", message,
                )
        except Exception as exc:
            log_error(f"Update check error: {exc}")
            QMessageBox.warning(self, "Update Check",
                                f"Error checking for updates:\n{exc}")
        finally:
            if generation == self._update_generation:
                self._update_check_in_flight = False

    def _do_auto_update(self) -> None:
        """Download the new installer and launch it for in-place upgrade."""
        if self._update_download_in_flight or self._update_handoff_timer.isActive():
            return
        self._update_generation += 1
        self._update_check_in_flight = False
        self._update_download_in_flight = True
        generation = self._update_generation
        self.statusBar().showMessage("Downloading update...", 0)

        def on_progress(done: int, total: int) -> None:
            try:
                self._update_progress_ready.emit(generation, done, total)
            except RuntimeError:
                pass

        def on_done(success: bool, message: str) -> None:
            try:
                self._update_download_ready.emit(generation, success, message)
            except RuntimeError:
                pass

        def on_prepared(prepared: object) -> None:
            try:
                self._update_prepared_ready.emit(generation, prepared)
            except RuntimeError:
                prepared.cancel()

        try:
            from app.core.updater import updater
            updater.download_and_install(
                on_progress=on_progress, on_done=on_done, on_prepared=on_prepared,
            )
        except Exception as exc:
            self._on_update_download_ready(generation, False, str(exc))

    @pyqtSlot(int, object)
    def _on_update_prepared(self, generation: int, prepared: object) -> None:
        if (
            generation != self._update_generation
            or not self._update_download_in_flight
            or self._prepared_update is not None
        ):
            prepared.cancel()
            return
        self._prepared_update = prepared
        self._update_launch_in_flight = True
        self.statusBar().showMessage("Update verified. Releasing application resources...", 0)
        try:
            if not self._release_owned_resources():
                prepared.cancel()
                self._prepared_update = None
                self._update_launch_in_flight = False
                self._on_update_download_ready(
                    generation, False, "application cleanup was not confirmed; installer not launched",
                )
                return
            self._update_cleanup_confirmed = True
            # Keep the Qt event loop alive for the launch result, but do not
            # permit new work after controller and service shutdown.
            self.setEnabled(False)
            self.statusBar().showMessage("Application cleanup confirmed. Launching update...", 0)
            if not prepared.launch():
                raise RuntimeError("prepared update is no longer available")
        except Exception as exc:
            prepared.cancel()
            self._on_update_download_ready(generation, False, str(exc))

    @pyqtSlot(int, object, object)
    def _on_update_progress(self, generation: int, done: int, total: int) -> None:
        if generation != self._update_generation or not self._update_download_in_flight:
            return
        if total > 0:
            pct = max(0, min(100, int(done / total * 100)))
            self.statusBar().showMessage(f"Downloading update... {pct}%", 0)

    @pyqtSlot(int, bool, str)
    def _on_update_download_ready(
        self, generation: int, success: bool, message: str,
    ) -> None:
        if generation != self._update_generation or not self._update_download_in_flight:
            return
        self._update_download_in_flight = False
        self._update_launch_in_flight = False
        self._prepared_update = None
        if success and not self._update_cleanup_confirmed:
            success = False
            message = "installer completion arrived without confirmed application cleanup"
        if success:
            self.statusBar().showMessage("Update downloaded — installing...", 3000)
            # Use the same confirmed-cleanup exit as the tray's Quit action.
            self._update_handoff_timer.start()
        else:
            self.statusBar().showMessage(f"Update failed: {message}", 5000)
            log_error(f"Auto-update failed: {message}")
            if self._update_cleanup_confirmed:
                QMessageBox.warning(
                    self, "Update Launch Failed",
                    f"The installer could not be launched:\n{message}\n\n"
                    "Application services have already stopped. DupeZ will close; "
                    "restart it to try again.",
                )
                self._tray_quit()

    def _show_about(self) -> None:
        """Display the About dialog with credits and support info."""
        dlg = _AboutDialog(self)
        dlg.setWindowTitle("About DupeZ")
        dlg.resize(500, 520)
        dlg.setStyleSheet("""
            QLabel#shell_section { font-size: 20px; font-weight: 600; }
            QLabel#shell_eyebrow { font-size: 11px; font-weight: 600; }
            QScrollArea { background: transparent; border: none; }
        """)

        layout = QVBoxLayout(dlg)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 18, 20, 18)
        self._about_build_header(layout, dlg)

        scroll = QScrollArea()
        scroll.setAccessibleName("Version details, credits, and support")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        details = QWidget()
        body = QVBoxLayout(details)
        body.setSpacing(8)
        body.setContentsMargins(0, 0, 8, 0)
        self._about_build_info_block(body)
        self._about_build_credits(body)
        self._about_build_support(body)
        body.addStretch()
        scroll.setWidget(details)
        scroll.viewport().setAutoFillBackground(False)
        details.setAutoFillBackground(False)
        layout.addWidget(scroll, 1)

        # ── Bottom button row: GitHub + Close ──
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        gh_btn = QPushButton("View on GitHub")
        gh_btn.setAutoDefault(False)
        gh_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        gh_btn.clicked.connect(
            lambda: webbrowser.open("https://github.com/GrihmLord/DupeZ"),
        )

        done_btn = QPushButton("Close")
        done_btn.setDefault(True)
        done_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        done_btn.setProperty("role", "primary")
        done_btn.clicked.connect(dlg.close)

        btn_row.addStretch()
        btn_row.addWidget(gh_btn)
        btn_row.addWidget(done_btn)
        layout.addLayout(btn_row)

        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    # ── About dialog helpers ────────────────────────────────────────

    @staticmethod
    def _about_build_header(layout: QVBoxLayout, dialog: QDialog) -> None:
        """Keep the app identity and close action visible above the details."""
        header = QHBoxLayout()
        header.setSpacing(10)
        icon = dialog.windowIcon()
        if not icon.isNull():
            mark = QLabel()
            mark.setPixmap(icon.pixmap(QSize(36, 36), dialog.devicePixelRatioF()))
            header.addWidget(mark)
        title = QLabel("DupeZ")
        title.setObjectName("shell_section")
        header.addWidget(title)
        version = QLabel(f"v{CURRENT_VERSION}")
        version.setObjectName("shell_version")
        version.setMinimumWidth(1)
        version.setTextFormat(Qt.TextFormat.PlainText)
        version.setAccessibleName(version.text())
        version.setToolTip(version.text())
        version.installEventFilter(dialog)
        header.addWidget(version, 1)
        close_btn = QPushButton("×")
        close_btn.setAccessibleName("Close About DupeZ")
        close_btn.setToolTip("Close")
        close_btn.setAutoDefault(False)
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        close_btn.setProperty("uiRole", "windowClose")
        close_btn.clicked.connect(dialog.reject)
        header.addWidget(close_btn)
        layout.addLayout(header)

    @staticmethod
    def _about_build_info_block(layout: QVBoxLayout) -> None:
        """Display the architecture, platform, and Python versions."""
        from app.firewall_helper.feature_flag import get_arch

        desc = QLabel(
            "Owned-lab network-condition testing and diagnostics.\n"
            "Reproduce connection faults with bounded, auditable recovery."
        )
        desc.setWordWrap(True)
        desc.setObjectName("shell_caption")
        layout.addWidget(desc)
        layout.addSpacing(10)

        arch = get_arch()
        arch_label = (
            "Split (GUI + elevated helper)"
            if arch == "split"
            else "In-process (single elevated)"
        )

        DupeZDashboard._about_build_facts(layout, [
            ("ENGINE", "WinDivert + Clumsy core"),
            ("ARCH", arch_label),
            ("PLATFORM", "Windows 11 / Windows 10 LTSC or ESU (x64)"),
            ("RUNTIME", f"Python {platform.python_version()} \u00b7 PyQt6"),
            ("SOURCE", "Python 3.12\u20133.13 supported"),
        ])

    @staticmethod
    def _about_build_facts(layout: QVBoxLayout, rows: list[tuple[str, str]]) -> None:
        """Use labelled rows which the dialog can stack on a narrow screen."""
        for label_text, value_text in rows:
            row = QHBoxLayout()
            row.setObjectName("about_fact")
            lbl = QLabel(label_text)
            lbl.setObjectName("shell_eyebrow")
            lbl.setMinimumWidth(90)
            val = QLabel(value_text)
            val.setTextFormat(Qt.TextFormat.PlainText)
            val.setWordWrap(True)
            row.addWidget(lbl)
            row.addWidget(val, 1)
            layout.addLayout(row)

    @staticmethod
    def _about_build_credits(layout: QVBoxLayout) -> None:
        """Credits section."""
        layout.addSpacing(10)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        credits_title = QLabel("CREDITS")
        credits_title.setObjectName("shell_eyebrow")
        layout.addWidget(credits_title)

        credits_text = QLabel()
        layout.addWidget(credits_text)
        credits_text.ensurePolished()
        color = credits_text.palette().windowText().color().name()
        credits_text.setText(
            f"<style>a {{ color: {color}; text-decoration: underline; }}</style>"
            "Created by "
            '<a href="https://github.com/GrihmLord">GrihmLord</a>'
            "<br>"
            "Built on the work of:<br>"
            '<a href="https://github.com/jagt/clumsy">Clumsy</a>'
            " \u2014 jagt (Chen Tao)"
            " &nbsp;\u00b7&nbsp; "
            '<a href="https://github.com/kalirenegade-dev/clumsy">Keybind Edition</a>'
            " \u2014 Kalirenegade"
        )
        credits_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        credits_text.setOpenExternalLinks(True)
        credits_text.setWordWrap(True)

    @staticmethod
    def _about_build_support(layout: QVBoxLayout) -> None:
        """Support / donation section."""
        layout.addSpacing(10)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        support_title = QLabel("SUPPORT")
        support_title.setObjectName("shell_eyebrow")
        layout.addWidget(support_title)

        support_text = QLabel(
            "DupeZ is free and open-source.\n"
            "If it saves you time, consider tipping:\n"
            "CashApp: $YngTycoon"
        )
        support_text.setWordWrap(True)
        layout.addWidget(support_text)

    # ── Frameless window: drag & resize ─────────────────────────────

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        """Keep the title-bar action in sync with native window changes."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "btn_maximize"):
            self._sync_maximize_button()

    def _toggle_maximize(self) -> None:
        """Toggle between maximised and normal window state."""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self._sync_maximize_button()

    def _sync_maximize_button(self) -> None:
        maximized = self.isMaximized()
        label = "Restore window" if maximized else "Maximize window"
        self.btn_maximize.setText("▣" if maximized else "□")
        self.btn_maximize.setAccessibleName(label)
        self.btn_maximize.setToolTip(label)

    def _detect_resize_edge(self, pos: QPoint, rect_width: int, rect_height: int) -> Optional[str]:
        """Return the edge/corner string for the given position, or ``None``."""
        if self.isMaximized() or self.isFullScreen():
            return None
        m = _RESIZE_MARGIN
        edges: List[str] = []
        if pos.x() <= m:
            edges.append("left")
        elif pos.x() >= rect_width - m:
            edges.append("right")
        if pos.y() <= m:
            edges.append("top")
        elif pos.y() >= rect_height - m:
            edges.append("bottom")
        return "+".join(edges) if edges else None

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            rect = self.rect()
            edge = self._detect_resize_edge(point, rect.width(), rect.height())
            if edge:
                self._resizing = True
                self._resize_edge = edge
                self._drag_pos = event.globalPosition().toPoint()
                self._start_geometry = self.geometry()
            elif self.title_bar.geometry().contains(point):
                self._drag_pos = (
                    event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                )
            else:
                self._drag_pos = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self._resizing and self._drag_pos is not None:
            self._handle_resize(event)
        elif self._drag_pos is not None:
            self._handle_drag(event)
        else:
            point = event.position().toPoint()
            rect = self.rect()
            edge = self._detect_resize_edge(point, rect.width(), rect.height())
            self.setCursor(
                _RESIZE_CURSOR_MAP.get(edge, Qt.CursorShape.ArrowCursor),
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        self._drag_pos = None
        self._resizing = False
        self._resize_edge = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.title_bar.geometry().contains(event.position().toPoint())
        ):
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _handle_resize(self, event: Any) -> None:
        """Apply resize delta based on the active edge."""
        delta = event.globalPosition().toPoint() - self._drag_pos
        geo = self._start_geometry
        new_geo = self.geometry()
        edge = self._resize_edge or ""

        if "right" in edge:
            new_geo.setWidth(max(self.minimumWidth(), geo.width() + delta.x()))
        if "bottom" in edge:
            new_geo.setHeight(max(self.minimumHeight(), geo.height() + delta.y()))
        if "left" in edge:
            new_w = max(self.minimumWidth(), geo.width() - delta.x())
            new_geo.setLeft(geo.left() + geo.width() - new_w)
            new_geo.setWidth(new_w)
        if "top" in edge:
            new_h = max(self.minimumHeight(), geo.height() - delta.y())
            new_geo.setTop(geo.top() + geo.height() - new_h)
            new_geo.setHeight(new_h)

        self.setGeometry(new_geo)

    def _handle_drag(self, event: Any) -> None:
        """Preserve the grab point when dragging away from a maximized window."""
        cursor = event.globalPosition().toPoint()
        if self.isMaximized():
            origin = self.frameGeometry().topLeft() + self._drag_pos
            if (cursor - origin).manhattanLength() < QApplication.startDragDistance():
                return
            fraction = self._drag_pos.x() / max(1, self.width())
            self.showNormal()
            self._sync_maximize_button()
            self._drag_pos = QPoint(round(self.width() * fraction), self._drag_pos.y())
        self.move(cursor - self._drag_pos)

    # ── Lifecycle ───────────────────────────────────────────────────

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        """Minimise to tray on close, unless force-quit is set."""
        if getattr(self, "_update_launch_in_flight", False):
            # The launch worker must report success/failure before Qt exits.
            event.ignore()
            return
        if self._minimize_to_tray and self.tray_icon and not self._force_quit:
            event.ignore()
            self._minimize_to_tray_action()
            return

        self._stop_update_callbacks()
        if not getattr(self, "_update_cleanup_confirmed", False):
            if not self._release_owned_resources():
                event.ignore()
                return
        try:
            gc.collect()
        except Exception as exc:
            log_error(f"Close garbage collection failed: {exc}")
        save_window_geometry(self)
        event.accept()

    def _release_owned_resources(self) -> bool:
        """Confirm shutdown before either closing Qt or launching an installer."""
        cleanup_confirmed = True
        try:
            if not DupeZDashboard._stop_global_hotkeys(self):
                cleanup_confirmed = False
                log_error("Dashboard hotkey cleanup was not confirmed")
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"Dashboard hotkey cleanup failed: {exc}")
        try:
            self._dashboard_poll_generation += 1
            self._dashboard_poll_in_flight = False
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"Dashboard poll cleanup failed: {exc}")
        # Each timer/service is an independent owner. A deleted Qt wrapper or
        # failed stop must not skip the remaining restoration attempts.
        for timer_name in ("_status_timer", "_stats_timer"):
            try:
                getattr(self, timer_name).stop()
            except Exception as exc:
                cleanup_confirmed = False
                log_error(f"Dashboard {timer_name} cleanup failed: {exc}")
        try:
            if hasattr(self, "clumsy_view"):
                self.clumsy_view.stop_background_refresh()
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"Dashboard background refresh cleanup failed: {exc}")

        try:
            if hasattr(self, "nettools_view"):
                if self.nettools_view.cleanup() is False:
                    cleanup_confirmed = False
                    log_error(
                        "Network Tools shutdown completed with unconfirmed cleanup"
                    )
        except Exception as exc:
            # Continue into the controller's independent restoration path even
            # when a child panel fails; active network state must never be
            # skipped because an earlier GUI cleanup raised.
            cleanup_confirmed = False
            log_error(f"Network Tools shutdown failed: {exc}")

        try:
            if self.tray_icon:
                self.tray_icon.hide()
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"Dashboard tray cleanup failed: {exc}")
        try:
            owner = getattr(self, "overlay_server_owner", None)
            if owner is not None and owner.owned and not owner.stop():
                cleanup_confirmed = False
                log_error(
                    "OBS overlay close cleanup was not confirmed; ownership retained"
                )
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"OBS overlay close cleanup failed: {exc}")

        try:
            if self.controller:
                if self.controller.shutdown() is False:
                    cleanup_confirmed = False
                    log_error("Controller close cleanup was not confirmed")
        except Exception as exc:
            cleanup_confirmed = False
            log_error(f"Controller close shutdown failed: {exc}")

        if not cleanup_confirmed:
            log_error(
                "Application close refused because one or more owned resources "
                "were not released"
            )
            try:
                QMessageBox.critical(
                    self,
                    "Cleanup Not Confirmed",
                    "DupeZ could not confirm that every network operation and "
                    "background service was released. The application will stay "
                    "open so you can use Panic Stop and retry Exit.",
                )
            except Exception as exc:
                log_error(f"Cleanup failure dialog could not be shown: {exc}")
        return cleanup_confirmed
