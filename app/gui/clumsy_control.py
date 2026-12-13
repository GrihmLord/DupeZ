# app/gui/clumsy_control.py — Main View: Device List + Full Clumsy Disruption Controls
"""Device scanner and per-device disruption control panel.

``ClumsyControlView`` is the primary DupeZ interaction surface: a split-pane
with a device table on the left and the disruption controls on the right —
the PRESET, DIRECTION, MODULES, and LIVE STATS cards,
plus the inline scheduler/macro row. Smart Mode, Voice, and GPC were moved
out to the Network Tools view (the AI / Smart Ops and GPC / Cronus Zen
tabs); they are not part of this view.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import Q_ARG, QMetaObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QDoubleSpinBox,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.clumsy_controls import CLUMSY_NUMERIC_LIMITS
from app.core.data_persistence import nickname_manager
from app.logs.logger import log_error, log_info
from app.utils.helpers import mask_ip as _log_mask_ip

# Extracted panel widgets
from app.gui.panels.stats_panel import StatsPanel
from app.gui.panels.voice_panel import VoicePanel
from app.gui.panels.gpc_panel import GPCPanel
from app.gui.panels.smart_mode_panel import SmartModePanel, SMART_ENGINE_AVAILABLE
from app.gui.panels.ai_panel import (
    AIPanel,
)

# Profile system
try:
    from app.core.profiles import ProfileManager, ProfilePersistenceError
    PROFILES_AVAILABLE = True
except ImportError:
    PROFILES_AVAILABLE = False

# GPC / CronusZEN integration
try:
    from app.gpc.gpc_generator import (GPCGenerator, list_templates,
                                        get_template)
    from app.gpc.device_bridge import DeviceMonitor, scan_devices
    GPC_AVAILABLE = True
except ImportError:
    GPC_AVAILABLE = False

from app.core.builtin_presets import (
    AUTOMATIC_CONNECTION_TEST,
    BUILTIN_PRESETS,
)

__all__ = ["ClumsyControlView", "PRESETS", "MODULE_DEFS", "CollapsibleCard"]

# Shared reusable widget — extracted to app/gui/widgets/
from app.gui.widgets.collapsible_card import CollapsibleCard  # noqa: E402

# ── Disruption presets ──────────────────────────────────────────────
# Each preset defines a named disruption configuration with the modules
# to enable, their parameter values, and a short user-facing description.

# Backward-compatible public name; authoritative data lives in app.core.
PRESETS = BUILTIN_PRESETS

_NORMAL_GUI_FORBIDDEN_PARAMS = frozenset({
    "_engine_preference",
    "_force_self_disrupt",
    "_network_local",
})


# NOTE: Platform-specific presets (pc_local / ps5_hotspot / xbox_hotspot)
# are no longer exposed in the GUI dropdown. They live in the game profile
# JSON as internal tunings, and the backend auto-selects the correct one at
# disrupt time based on target subnet, MAC OUI, hostname, and device_type.
# See app/firewall/target_profile.py::resolve_target_profile.

# ── Module definitions ──────────────────────────────────────────────
# Each entry maps a disruption module key to its UI label, description,
# and slider parameter specs: (label, param_key, min, max, default).

def _mdef(key: str, label: str, desc: str,
          params: Optional[List[Tuple]] = None) -> Dict[str, Any]:
    """Build a module definition dict for the controls panel."""
    return {"key": key, "label": label, "desc": desc, "params": params or []}


def _clumsy_param(label: str, key: str, default: int) -> Tuple:
    """Use the same numeric bounds as validation and the owned adapter."""
    minimum, maximum = CLUMSY_NUMERIC_LIMITS[key]
    return label, key, minimum, maximum, default


MODULE_DEFS: List[Dict[str, Any]] = [
    _mdef("lag", "LAG", "Add delay to packets", [_clumsy_param("Delay (ms)", "lag_delay", 500)]),
    _mdef("drop", "DROP", "Drop packets randomly", [_clumsy_param("Chance %", "drop_chance", 100)]),
    _mdef("disconnect", "DISCONNECT", "Timed cut — arm → cut → release", [
        ("Chance %",       "disconnect_chance",        0, 100,   100),
        ("Arm Delay (ms)", "disconnect_arm_delay_ms",  0, 30000,   0),
        ("Duration (ms)",  "disconnect_duration_ms",   0, 60000,   0),
    ]),
    _mdef("bandwidth", "BANDWIDTH", "Limit bandwidth", [
        _clumsy_param("Limit (KB/s)", "bandwidth_limit", 5), _clumsy_param("Queue Size", "bandwidth_queue", 0)]),
    _mdef("throttle", "THROTTLE", "Throttle packet flow", [
        _clumsy_param("Chance %", "throttle_chance", 80), _clumsy_param("Frame (ms)", "throttle_frame", 100)]),
    _mdef("duplicate", "DUPLICATE", "Duplicate network packets", [
        _clumsy_param("Chance %", "duplicate_chance", 50), _clumsy_param("Extra copies", "duplicate_count", 5)]),
    _mdef("ood", "OUT OF ORDER", "Reorder packets", [_clumsy_param("Chance %", "ood_chance", 50)]),
    _mdef("corrupt", "TAMPER", "Corrupt packet data (limited vs DayZ)", [_clumsy_param("Chance %", "tamper_chance", 30)]),
    _mdef("rst", "TCP RST", "Inject RST flags (kicks you too!)", [_clumsy_param("Chance %", "rst_chance", 100)]),
]

class ClumsyControlView(QWidget):
    """Main view: Device scanner + per-device Clumsy disruption with full controls."""

    scan_started = pyqtSignal()
    scan_finished = pyqtSignal(list)
    _scan_results_ready = pyqtSignal(list)   # internal: thread-safe scan delivery
    _automatic_event_ready = pyqtSignal(int, object)
    _status_snapshot_ready = pyqtSignal(int, object, object)
    _status_snapshot_failed = pyqtSignal(int, str)

    @staticmethod
    def _format_count(n: int) -> str:
        """Compatibility wrapper for legacy stats formatting tests."""
        if n >= 1_000_000:
            return f"{n / 1_000_000:.1f}M"
        if n >= 1_000:
            return f"{n / 1_000:.1f}K"
        return str(n)

    @staticmethod
    def _cb_qss(radius=2, color="#cbd3a0", margin=False):
        m = "margin-left: 6px; " if margin else ""
        return (f"QCheckBox {{ {m}color: {color}; font-size: 11px; font-weight: 600; }}"
                f"QCheckBox::indicator {{ width: 16px; height: 16px; }}"
                f"QCheckBox::indicator:unchecked {{ border: 1px solid rgba(98,105,86,0.5); "
                f"background: rgba(28,32,25,0.6); border-radius: {radius}px; }}"
                f"QCheckBox::indicator:unchecked:hover {{ border-color: rgba(203,211,160,0.4); }}"
                f"QCheckBox::indicator:checked {{ border: 1px solid #cbd3a0; "
                f"background: #cbd3a0; border-radius: {radius}px; }}")
    _MODULE_CB_QSS = _cb_qss.__func__(3)
    _MUTED_QSS = "color: #a5aa96; font-size: 11px;"
    _MUTED_PAD_QSS = "color: #a5aa96; font-size: 11px; padding: 4px;"
    _SPINBOX_QSS = ("QSpinBox { background: rgba(28,32,25,0.6); color: #f4f1e5; "
                    "border: 1px solid rgba(98,105,86,0.5); border-radius: 6px; padding: 4px 8px; }")
    _SUBTLE_QSS = "color: #bbbdaf; font-size: 10px;"
    _LABEL_BOLD_QSS = "color: #bbbdaf; font-size: 11px; font-weight: 700;"
    _SCHED_PURPLE_QSS = "color: #c2b8db; font-size: 11px; font-weight: 600;"
    _SCHED_PINK_QSS = "color: #e8b9bf; font-size: 11px; font-weight: 600;"
    _WARNING_QSS = "color: #f0aa87; font-size: 11px; font-weight: 600;"
    _RADIO_CB_QSS = _cb_qss.__func__(8, margin=False)
    _SLIDER_QSS = ("QSlider::groove:horizontal { border: 1px solid rgba(98,105,86,0.4); height: 6px; "
                   "background: rgba(28,32,25,0.6); border-radius: 3px; } "
                   "QSlider::handle:horizontal { background: #cbd3a0; border: none; "
                   "width: 14px; margin: -4px 0; border-radius: 7px; } "
                   "QSlider::handle:horizontal:hover { background: #e0e8bd; "
                   "width: 16px; margin: -5px 0; border-radius: 8px; } "
                   "QSlider::sub-page:horizontal { background: qlineargradient("
                   "x1:0,y1:0,x2:1,y2:0, stop:0 rgba(203,211,160,0.15), "
                   "stop:1 rgba(203,211,160,0.35)); border-radius: 3px; }")
    _COMBO_QSS = ("QComboBox { background: rgba(28,32,25,0.6); color: #f4f1e5; "
                  "border: 1px solid rgba(98,105,86,0.5); "
                  "border-radius: 8px; padding: 7px 12px; font-size: 12px; } "
                  "QComboBox:focus { border-color: rgba(203,211,160,0.5); } "
                  "QComboBox QAbstractItemView { background: #22271f; color: #f4f1e5; "
                  "selection-background-color: rgba(203,211,160,0.15); selection-color: #cbd3a0; "
                  "border: 1px solid rgba(98,105,86,0.5); border-radius: 8px; padding: 4px; }")
    _CARD_QSS = ("QGroupBox { color: #cbd3a0; font-size: 11px; font-weight: 700; "
                 "letter-spacing: 1px; border: 1px solid rgba(65,70,56,0.45); border-radius: 10px; "
                 "margin-top: 14px; padding: 16px 12px 12px 12px; "
                 "background: rgba(27,31,25,0.55); } "
                 "QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 8px; "
                 "letter-spacing: 1px; }")

    def __init__(self, controller: Any = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller

        # Device state
        self.devices: List[Any] = []
        self.selected_ip: Optional[str] = None
        self.selected_ips: Set[str] = set()
        self._disruption_timers: Dict[str, float] = {}
        self._ip_hidden: bool = False
        self._row_checkboxes: List[Tuple[QCheckBox, str]] = []
        self._automatic_ui_generation = 0
        self._automatic_target_ip: Optional[str] = None
        self._status_poll_generation = 0
        self._status_poll_in_flight = False
        self._clumsy_status_snapshot: Dict[str, Any] = {}
        self._disrupted_devices_snapshot: frozenset[str] = frozenset()
        self._status_snapshot_ready.connect(self._apply_status_snapshot)
        self._status_snapshot_failed.connect(self._apply_status_snapshot_error)

        # Lazy-initialised by extracted panels
        self._voice_controller: Any = None
        self._gpc_generator: Any = None
        self._gpc_last_source: str = ""
        self._gpc_monitor: Any = None

        self._build_ui()
        self._connect_signals()
        self._apply_network_availability()

        # Auto-refresh disruption status
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self._refresh_disruption_status)
        self.status_timer.start(2000)

        # Session timer display
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self._update_session_timers)
        self.session_timer.start(1000)

        # Hook macro step callback for timer/status updates
        if self.controller and hasattr(self.controller, 'scheduler'):
            self.controller.scheduler._on_macro_step = self._on_macro_step_event

        # Stats dashboard refresh
        self.stats_refresh_timer = QTimer(self)
        self.stats_refresh_timer.timeout.connect(
            lambda: self._stats_panel.refresh() if hasattr(self, '_stats_panel') else None)
        self.stats_refresh_timer.start(1500)

    def _apply_network_availability(self) -> None:
        """Disable new mutations when startup recovery is fail-closed."""
        available = bool(
            self.controller is None
            or getattr(
                self.controller,
                "network_operations_available",
                True,
            )
        )
        if available:
            return
        reason = "Previous network state has not been fully restored."
        for attr in ("btn_disrupt", "btn_sched_once", "btn_run_macro"):
            button = getattr(self, attr, None)
            if button is not None:
                button.setEnabled(False)
                button.setToolTip(reason)
        self.sched_status.setText("SAFE MODE: new network operations disabled")
        self.sched_status.setStyleSheet(
            "color: #f0c581; font-size: 11px; font-weight: bold;"
        )

    def stop_background_refresh(self) -> None:
        """Stop GUI refresh timers and reject any late status result."""
        self._status_poll_generation += 1
        self._status_poll_in_flight = False
        for timer_name in (
            "status_timer",
            "session_timer",
            "stats_refresh_timer",
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        stats_panel = getattr(self, "_stats_panel", None)
        if stats_panel is not None and hasattr(stats_panel, "stop_refresh"):
            stats_panel.stop_refresh()

    # ── UI Construction ──────────────────────────────────────────────

    def _build_ui(self) -> None:
        """Construct the full split-pane UI."""
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        self.setLayout(main_layout)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ---- LEFT: Device List ----
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 12, 6, 12)
        left_layout.setSpacing(8)

        # Header
        header = QHBoxLayout()
        title = QLabel("NETWORK DEVICES")
        title.setMinimumWidth(120)
        title.setStyleSheet(
            "font-size: 13px; font-weight: 800; color: #cbd3a0;"
            " letter-spacing: 2px;")
        header.addWidget(title)
        header.addStretch()

        self.hide_ip_btn = QPushButton("HIDE IPs")
        self.hide_ip_btn.setCheckable(True)
        self.hide_ip_btn.setStyleSheet("""
            QPushButton {
                background: rgba(28,32,25,0.5); color: #bbbdaf;
                border: 1px solid rgba(98,105,86,0.4);
                border-radius: 6px; font-size: 10px; font-weight: 700;
                padding: 4px 12px; letter-spacing: 1px;
            }
            QPushButton:checked {
                background: rgba(255,68,68,0.1); color: #f6a297;
                border: 1px solid rgba(255,68,68,0.4);
            }
            QPushButton:hover { color: #f4f1e5; border-color: rgba(115,123,99,0.6); }
        """)
        self.hide_ip_btn.setFixedHeight(30)
        self.hide_ip_btn.setAccessibleName("Hide device IP addresses")
        self.hide_ip_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.hide_ip_btn.clicked.connect(self._toggle_ip_visibility)
        header.addWidget(self.hide_ip_btn)

        self.scan_btn = self._make_btn("SCAN", "#cbd3a0", "#1b1f19", h=30, w=80)
        header.addWidget(self.scan_btn)
        left_layout.addLayout(header)

        # Network filter dropdown
        net_filter_row = QHBoxLayout()
        net_label = self._lbl("NETWORK:", bold=True, size=11)
        net_filter_row.addWidget(net_label)

        self.network_combo = QComboBox()
        self.network_combo.setAccessibleName("Filter devices by network")
        self.network_combo.addItem("All Networks")
        self.network_combo.setStyleSheet("""
            QComboBox {
                background-color: rgba(28,32,25,0.6); color: #cbd3a0;
                border: 1px solid rgba(98,105,86,0.5);
                padding: 5px 10px; font-size: 11px; border-radius: 6px;
                font-weight: 600;
            }
            QComboBox:focus { border-color: rgba(203,211,160,0.5); }
            QComboBox QAbstractItemView {
                background-color: #22271f; color: #f4f1e5;
                selection-background-color: rgba(203,211,160,0.15);
                selection-color: #cbd3a0; border: 1px solid rgba(98,105,86,0.5);
                border-radius: 6px; padding: 4px;
            }
        """)
        self.network_combo.currentTextChanged.connect(self._on_network_filter_changed)
        net_filter_row.addWidget(self.network_combo, 1)

        self.multi_target_btn = QPushButton("MULTI")
        self.multi_target_btn.setCheckable(True)
        self.multi_target_btn.setToolTip("Multi-Target Mode — select multiple devices for simultaneous disruption")
        self.multi_target_btn.setStyleSheet("""
            QPushButton {
                background: transparent; color: #a5aa96;
                border: 1px solid rgba(65,70,56,0.5);
                padding: 3px 12px; font-size: 10px; font-weight: 700;
                border-radius: 6px; letter-spacing: 0.5px;
            }
            QPushButton:checked {
                background: rgba(194,184,219,0.1); color: #c2b8db;
                border: 1px solid rgba(194,184,219,0.4);
            }
            QPushButton:hover { color: #f4f1e5; border-color: rgba(115,123,99,0.5); }
        """)
        self.multi_target_btn.setFixedHeight(26)
        self.multi_target_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        net_filter_row.addWidget(self.multi_target_btn)

        left_layout.addLayout(net_filter_row)

        # Device table — col 0=select, 1=IP, 2=Nickname, 3=Hostname, 4=Vendor, 5=Status, 6=Session
        self.device_table = QTableWidget()
        self.device_table.setColumnCount(7)
        self.device_table.setHorizontalHeaderLabels(["", "IP", "Nickname", "Hostname", "Vendor", "Status", "Session"])
        self.device_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.device_table.customContextMenuRequested.connect(self._device_context_menu)
        hdr = self.device_table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setStretchLastSection(True)
        self.device_table.setColumnWidth(0, 40)
        self.device_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.device_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.device_table.setAlternatingRowColors(True)
        self.device_table.verticalHeader().setVisible(False)
        self.device_table.setStyleSheet("""
            QTableWidget {
                background-color: rgba(28,32,25,0.8); color: #f4f1e5;
                border: 1px solid rgba(65,70,56,0.5); gridline-color: rgba(65,70,56,0.3);
                border-radius: 8px; font-size: 12px;
            }
            QTableWidget::item {
                padding: 8px 10px; border-bottom: 1px solid rgba(65,70,56,0.2);
            }
            QTableWidget::item:selected {
                background-color: rgba(203,211,160,0.12); color: #ffffff;
            }
            QTableWidget::item:hover {
                background-color: rgba(203,211,160,0.05);
            }
            QTableWidget::item:alternate { background-color: rgba(28,32,25,0.4); }
            QHeaderView::section {
                background-color: rgba(27,31,25,0.9); color: #a5aa96; padding: 8px 10px;
                border: none; border-bottom: 2px solid rgba(203,211,160,0.12);
                font-weight: 700; font-size: 11px; letter-spacing: 0.5px;
            }
        """)
        for column, preferred_width in enumerate((112, 88, 96, 84), start=1):
            hdr.resizeSection(column, max(preferred_width, hdr.sectionSizeHint(column)))
        left_layout.addWidget(self.device_table)

        # Device count
        self.device_count_label = QLabel("0 devices found")
        self.device_count_label.setStyleSheet(self._MUTED_QSS)
        left_layout.addWidget(self.device_count_label)

        # ---- RIGHT: Disruption Controls (scrollable) ----
        right_scroll = QScrollArea()
        right_scroll.setObjectName("control_scroll")
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(6, 12, 12, 12)
        right_layout.setSpacing(8)

        # Target display
        self.target_label = QLabel("NO TARGET SELECTED")
        self.target_label.setStyleSheet(
            "font-size: 13px; font-weight: 800; color: #f6a297; letter-spacing: 2px;"
            " padding: 10px; background: rgba(255,68,68,0.04);"
            " border: 1px solid rgba(255,68,68,0.15); border-radius: 8px;"
        )
        self.target_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(self.target_label)

        # Preset selector
        preset_group = self._card("PRESET")
        preset_layout = QVBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.setStyleSheet(self._COMBO_QSS)
        # v5.6.9: dropdown lists built-in + custom presets. Built-ins
        # come first (preserves muscle memory) followed by a "─── Custom
        # ───" separator then user-authored presets sorted by name. The
        # merged dict is what PRESETS.get() reads later in the handlers,
        # so we shadow the module-level name with the live merged view.
        self._refresh_preset_dropdown()
        # Connect ALL combo signals for maximum reliability across PyQt6 versions.
        self.preset_combo.currentIndexChanged.connect(self._on_preset_index_changed)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        self.preset_combo.activated.connect(self._on_preset_index_changed)
        preset_layout.addWidget(self.preset_combo)
        self.preset_desc = QLabel()
        self.preset_desc.setTextFormat(Qt.TextFormat.PlainText)
        self.preset_desc.setText(PRESETS[AUTOMATIC_CONNECTION_TEST]["description"])
        self.preset_desc.setStyleSheet(self._MUTED_PAD_QSS)
        self.preset_desc.setWordWrap(True)
        preset_layout.addWidget(self.preset_desc)

        # Profile save/load buttons
        if PROFILES_AVAILABLE:
            self._profile_manager = ProfileManager()
            profile_btn_row = QHBoxLayout()
            profile_btn_row.setSpacing(6)

            for attr, text, color, bg, handler, kw in [
                ("btn_save_profile", "SAVE", "#b9d59a", "#242d1f", self._on_save_profile, {"h": 26, "tip": "Save current settings as a named profile"}),
                ("btn_load_profile", "LOAD", "#cbd3a0", "#1b1f19", self._on_load_profile, {"h": 26, "tip": "Load a saved profile"}),
                ("btn_delete_profile", "DEL", "#f6a297", "#2e211f", self._on_delete_profile, {"h": 26, "w": 50, "tip": "Delete a saved profile"}),
            ]:
                btn = self._make_btn(text, color, bg, **kw)
                btn.clicked.connect(handler); setattr(self, attr, btn); profile_btn_row.addWidget(btn)

            io_row = QHBoxLayout()
            io_row.setSpacing(4)
            for handler, text in [(self._on_import_profile, "IMPORT"), (self._on_export_profile, "EXPORT")]:
                btn = self._make_btn(text, "#bbbdaf", "#1b1f19", h=24, tip=f"{text.title()} a profile {'from' if text == 'IMPORT' else 'to'} JSON file")
                btn.clicked.connect(handler); io_row.addWidget(btn)
            preset_layout.addLayout(io_row)

            preset_layout.addLayout(profile_btn_row)

        preset_group.setLayout(preset_layout)

        # ── Collapsible sections container ──
        # All major sections go into this layout so they can be reordered.
        self._sections_layout = QVBoxLayout()
        self._sections_layout.setSpacing(8)
        self._sections_layout.setContentsMargins(0, 4, 0, 4)
        right_layout.addLayout(self._sections_layout)

        self._section_preset = CollapsibleCard(
            "PRESET", preset_group,
            parent_layout=self._sections_layout)
        self._sections_layout.addWidget(self._section_preset)

        # ---- SMART MODE: AI AUTO-TUNE (extracted panel) ----
        # Built here but NOT added as a card on this view. Reparented to
        # AIPanel and rendered inside NetworkToolsView's "AI / Smart Ops" tab.
        self._smart_panel = SmartModePanel(self)
        # Smart Mode tri-state (off/learn/assist) — flipped by AIPanel, read
        # on DISRUPT by _collect_params. Default off preserves prior behavior.
        self._smart_mode_auto_tune = False

        # Global direction toggle
        dir_group = self._card("DIRECTION")
        dir_layout = QHBoxLayout()
        self.dir_inbound = QCheckBox("INBOUND")
        self.dir_outbound = QCheckBox("OUTBOUND")
        self.dir_outbound.setChecked(True)  # default outbound
        for cb in (self.dir_inbound, self.dir_outbound):
            cb.setStyleSheet("color: #f4f1e5; font-size: 11px; font-weight: bold;")
        dir_layout.addWidget(self.dir_inbound)
        dir_layout.addWidget(self.dir_outbound)
        dir_layout.addStretch()
        dir_group.setLayout(dir_layout)
        self._section_direction = CollapsibleCard(
            "DIRECTION", dir_group,
            parent_layout=self._sections_layout, collapsed=True)
        self._sections_layout.addWidget(self._section_direction)

        # Legacy multi-mode timing controls were consolidated into the
        # stateful DISCONNECT module, so no separate timing UI is needed.

        # ---- MODULE CONTROLS ----
        # Each module: [enable checkbox] NAME  [param sliders]
        modules_group = self._card("MODULES")
        modules_layout = QVBoxLayout()
        modules_layout.setSpacing(6)

        self.module_checks = {}   # key -> QCheckBox
        self.sliders = {}         # param_key -> QSlider
        self.slider_labels = {}   # param_key -> QLabel (value display)
        self.extra_checks = {}    # key -> QCheckBox (tamper_checksum, throttle_drop)
        self.module_param_widgets = {}  # module_key -> list of child widgets to enable/disable

        for mdef in MODULE_DEFS:
            key = mdef["key"]
            child_widgets = []  # track sliders/labels/extras for this module
            row_widget = QWidget()
            row_layout = QVBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(2)

            # Module header: [checkbox] LABEL — desc
            header_row = QHBoxLayout()
            header_row.setSpacing(6)

            cb = QCheckBox(mdef["label"])
            cb.setStyleSheet(self._MODULE_CB_QSS)
            header_row.addWidget(cb)
            self.module_checks[key] = cb

            desc = QLabel(mdef["desc"])
            desc.setStyleSheet("color: #a5aa96; font-size: 10px;")
            header_row.addWidget(desc)
            header_row.addStretch()

            row_layout.addLayout(header_row)

            # Parameter sliders
            for plabel, pkey, pmin, pmax, pdefault in mdef["params"]:
                param_row = QHBoxLayout()
                param_row.setContentsMargins(20, 0, 0, 0)  # indent under module

                plbl = QLabel(plabel)
                plbl.setFixedWidth(75)
                plbl.setStyleSheet(self._SUBTLE_QSS)
                param_row.addWidget(plbl)

                slider = QSlider(Qt.Orientation.Horizontal)
                slider.setRange(pmin, pmax)
                slider.setValue(pdefault)
                slider.setMinimumWidth(60)
                slider.setStyleSheet(self._SLIDER_QSS)
                param_row.addWidget(slider, 1)

                val_lbl = QLabel(str(pdefault))
                val_lbl.setFixedWidth(45)
                val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                val_lbl.setStyleSheet("color: #cbd3a0; font-weight: 700; font-size: 10px;"
                                     " font-family: 'Cascadia Code', 'Consolas', monospace;")
                param_row.addWidget(val_lbl)

                slider.valueChanged.connect(lambda v, l=val_lbl: l.setText(str(v)))
                self.sliders[pkey] = slider
                self.slider_labels[pkey] = val_lbl
                child_widgets.extend([plbl, slider, val_lbl])

                row_layout.addLayout(param_row)

            # Extra checkboxes (tamper redo checksum, throttle drop)
            _EXTRAS = {"corrupt": ("Redo Checksum", "tamper_checksum", True),
                       "throttle": ("Drop Throttled", "throttle_drop", False)}
            if key in _EXTRAS:
                label, ekey, checked = _EXTRAS[key]
                extra_row = QHBoxLayout()
                extra_row.setContentsMargins(20, 0, 0, 0)
                ecb = QCheckBox(label)
                ecb.setChecked(checked)
                ecb.setStyleSheet(self._SUBTLE_QSS)
                extra_row.addWidget(ecb); extra_row.addStretch()
                self.extra_checks[ekey] = ecb
                child_widgets.append(ecb)
                row_layout.addLayout(extra_row)

            # Store child widgets and connect checkbox to enable/disable them
            self.module_param_widgets[key] = child_widgets
            # Initially disable params for unchecked modules
            is_checked = cb.isChecked()
            for w in child_widgets:
                w.setEnabled(is_checked)
                if not is_checked:
                    w.setStyleSheet(w.styleSheet())  # keep style, just disabled
            # Connect toggle signal
            cb.toggled.connect(lambda checked, k=key: self._on_module_toggled(k, checked))

            # Separator line
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setStyleSheet("color: rgba(65,70,56,0.3);")
            row_layout.addWidget(sep)

            modules_layout.addWidget(row_widget)

        modules_group.setLayout(modules_layout)
        self._section_modules = CollapsibleCard(
            "MODULES", modules_group,
            parent_layout=self._sections_layout)
        self._sections_layout.addWidget(self._section_modules)

        # Action buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        btn_layout.setContentsMargins(0, 8, 0, 4)

        self.btn_disrupt = self._make_btn("DISRUPT", "#f6a297", "#2e211f", h=40)
        btn_layout.addWidget(self.btn_disrupt)
        self.btn_stop = self._make_btn("STOP", "#b9d59a", "#242d1f", h=40)
        btn_layout.addWidget(self.btn_stop)
        self.btn_stop_all = self._make_btn("STOP ALL", "#f0c581", "#302a20", h=40)
        btn_layout.addWidget(self.btn_stop_all)

        right_layout.addLayout(btn_layout)

        # ── Scheduler / Macro controls (inline, no group box) ──
        # Pinned permanent controls below DISRUPT / STOP / STOP ALL. Rendered
        # as a flat continuation of the action-button cluster — no title,
        # no border — so the whole control strip reads as one unit.
        sched_layout = QVBoxLayout()
        sched_layout.setSpacing(6)
        sched_layout.setContentsMargins(0, 4, 0, 0)

        # Quick-schedule row
        sched_row1 = QHBoxLayout()
        sched_row1.setSpacing(4)
        # Duration: sub-second resolution for reproducible lab diagnostics
        self.sched_duration = QDoubleSpinBox()
        self.sched_duration.setRange(0.5, 3600.0)
        self.sched_duration.setDecimals(1)
        self.sched_duration.setSingleStep(0.5)
        self.sched_duration.setValue(3.0)
        self.sched_duration.setSuffix("s")
        self.sched_duration.setToolTip("Disruption duration (seconds, 0.5s resolution)")
        self.sched_duration.setFixedWidth(80)
        self.sched_duration.setStyleSheet(self._SPINBOX_QSS)
        sched_row1.addWidget(QLabel("Duration:")); sched_row1.addWidget(self.sched_duration)

        self.sched_delay = QSpinBox()
        self.sched_delay.setRange(0, 3600); self.sched_delay.setValue(0); self.sched_delay.setSuffix("s")
        self.sched_delay.setToolTip("Delay before starting (0 = now)")
        self.sched_delay.setFixedWidth(80); self.sched_delay.setStyleSheet(self._SPINBOX_QSS)
        sched_row1.addWidget(QLabel("Delay:")); sched_row1.addWidget(self.sched_delay)
        sched_layout.addLayout(sched_row1)

        sched_row2 = QHBoxLayout()
        sched_row2.setSpacing(4)
        for attr, text, color, bg, handler, tip in [
            ("btn_sched_once", "TIMED DISRUPT", "#c2b8db", "#2b2532", self._on_timed_disrupt, "Disrupt for set duration, then auto-stop"),
            ("btn_run_macro", "RUN MACRO", "#e8b9bf", "#2e242a", self._on_run_macro, "Chain disruption steps in sequence"),
            ("btn_stop_macro", "STOP MACRO", "#f0c581", "#302a20", self._on_stop_macro, ""),
        ]:
            btn = self._make_btn(text, color, bg, tip=tip if tip else None)
            btn.clicked.connect(handler)
            setattr(self, attr, btn)
            sched_row2.addWidget(btn)
        sched_layout.addLayout(sched_row2)

        self.sched_status = QLabel("No scheduled disruptions")
        self.sched_status.setTextFormat(Qt.TextFormat.PlainText)
        self.sched_status.setStyleSheet(self._MUTED_QSS)
        sched_layout.addWidget(self.sched_status)

        right_layout.addLayout(sched_layout)

        # ---- LIVE STATS (extracted panel) ----
        self._stats_panel = StatsPanel(self)
        self._section_stats = CollapsibleCard(
            "LIVE STATS", self._stats_panel,
            parent_layout=self._sections_layout, collapsed=True)
        self._sections_layout.addWidget(self._section_stats)

        # ---- ML DATA CAPTURE ----
        # Opt-in: writes per-window feature vectors + cut_start/cut_end
        # events to the per-user episodes folder for offline training. Hot path
        # cost is zero when unchecked.
        _ml_group = QGroupBox("ML DATA CAPTURE")
        _ml_group.setStyleSheet(self._CARD_QSS)
        _ml_layout = QVBoxLayout()
        _ml_layout.setSpacing(6)
        self.record_episodes_cb = QCheckBox("Record session (feature vectors + cut labels)")
        self.record_episodes_cb.setStyleSheet(self._MODULE_CB_QSS)
        self.record_episodes_cb.setToolTip(
            "Writes JSONL episodes to the per-user DupeZ data folder for "
            "training the "
            "cut-duration regressor and flush detector."
        )
        _ml_layout.addWidget(self.record_episodes_cb)
        _ml_hint = QLabel("Off by default. Leave off for normal use.")
        _ml_hint.setStyleSheet(self._SUBTLE_QSS)
        _ml_layout.addWidget(_ml_hint)

        # Model-informed duration suggestion.
        self.suggest_duration_btn = QPushButton("SUGGEST DURATION (from model)")
        self.suggest_duration_btn.setStyleSheet(
            "QPushButton { background: rgba(203,211,160,0.12); color: #cbd3a0; "
            "border: 1px solid rgba(203,211,160,0.35); border-radius: 6px; "
            "padding: 6px 10px; font-size: 11px; font-weight: 700; } "
            "QPushButton:hover { background: rgba(203,211,160,0.22); }"
        )
        self.suggest_duration_btn.setToolTip(
            "Query the survival model for the cut length that reaches the "
            "target success probability (p90 by default), then push it "
            "onto the Duration (ms) slider. Floor: 15s (DayZ combat-log "
            "window)."
        )
        self.suggest_duration_btn.clicked.connect(self._on_suggest_duration)
        _ml_layout.addWidget(self.suggest_duration_btn)
        self.suggest_status = QLabel("")
        self.suggest_status.setTextFormat(Qt.TextFormat.PlainText)
        self.suggest_status.setStyleSheet(self._SUBTLE_QSS)
        self.suggest_status.setWordWrap(True)
        _ml_layout.addWidget(self.suggest_status)

        # ── Outcome labels — feed the survival trainer. Without these,
        # every cut is right-censored and the model can only report the
        # empirical duration distribution. One click per cut is the
        # cheapest possible label schema.
        _outcome_row = QHBoxLayout()
        _outcome_row.setSpacing(6)
        self.mark_success_btn = QPushButton("✓ MARK POSITIVE OUTCOME")
        self.mark_success_btn.setStyleSheet(
            "QPushButton { background: rgba(185,213,154,0.12); color: #b9d59a; "
            "border: 1px solid rgba(185,213,154,0.35); border-radius: 6px; "
            "padding: 6px 10px; font-size: 11px; font-weight: 700; } "
            "QPushButton:hover { background: rgba(185,213,154,0.22); }"
        )
        self.mark_success_btn.setToolTip(
            "Label the current/last cut as a positive lab outcome "
            "(persisted=False, event observed)."
        )
        self.mark_success_btn.clicked.connect(
            lambda: self._on_mark_cut_outcome(persisted=False))
        self.mark_fail_btn = QPushButton("✗ MARK NEGATIVE OUTCOME")
        self.mark_fail_btn.setStyleSheet(
            "QPushButton { background: rgba(255,70,70,0.12); color: #f6a297; "
            "border: 1px solid rgba(255,70,70,0.35); border-radius: 6px; "
            "padding: 6px 10px; font-size: 11px; font-weight: 700; } "
            "QPushButton:hover { background: rgba(255,70,70,0.22); }"
        )
        self.mark_fail_btn.setToolTip(
            "Label the current/last cut as a negative lab outcome "
            "(persisted=True)."
        )
        self.mark_fail_btn.clicked.connect(
            lambda: self._on_mark_cut_outcome(persisted=True))
        _outcome_row.addWidget(self.mark_success_btn)
        _outcome_row.addWidget(self.mark_fail_btn)
        _ml_layout.addLayout(_outcome_row)

        self.outcome_status = QLabel("")
        self.outcome_status.setTextFormat(Qt.TextFormat.PlainText)
        self.outcome_status.setStyleSheet(self._SUBTLE_QSS)
        self.outcome_status.setWordWrap(True)
        _ml_layout.addWidget(self.outcome_status)

        _ml_group.setLayout(_ml_layout)
        # ML group is owned here but rendered inside AIPanel (not as a card
        # on this view). Exposed via attribute so the reparenting survives.
        self._ml_group = _ml_group

        # ---- VOICE CONTROL (extracted panel) ----
        # Built here so event handlers bind to this view, reparented into
        # AIPanel for display inside NetworkToolsView "AI / Smart Ops" tab.
        self._voice_panel = VoicePanel(self)

        # ---- GPC / CRONUS (extracted panel) ----
        # Built here, reparented to its own tab in NetworkToolsView.
        self._gpc_panel = GPCPanel(self)

        # ---- LAN CUT (NetCut-style ARP severance) ----
        # Lives in the GPC tab area so it's one click away from the
        # scripting/controller tools but separate from DISRUPT flow.
        try:
            from app.gui.panels.lan_cut_panel import LanCutPanel
            self._lan_cut_panel = LanCutPanel(self)
        except Exception as _lc_err:  # noqa: BLE001 — never fatal
            from app.logs.logger import log_error as _lerr
            _lerr(f"LanCutPanel init failed: {_lc_err}")
            self._lan_cut_panel = None

        # ---- Consolidated AI / Smart Ops panel ----
        # Hosts Smart Mode tri-state + SmartModePanel + ML widget + VoicePanel.
        # Dashboard pulls self._ai_panel over to NetworkToolsView as a tab.
        if self._smart_panel.available:
            self._ai_panel = AIPanel(
                clumsy_view=self,
                smart_panel=self._smart_panel,
                ml_widget=self._ml_group,
                voice_panel=self._voice_panel,
            )
        else:
            # Smart engine unavailable — still offer ML capture + voice in a
            # minimal AI panel so the tab isn't empty.
            self._ai_panel = AIPanel(
                clumsy_view=self,
                smart_panel=None,
                ml_widget=self._ml_group,
                voice_panel=self._voice_panel,
            )

        # Clumsy status
        self.clumsy_status_label = QLabel("Clumsy: Checking...")
        self.clumsy_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.clumsy_status_label.setStyleSheet(self._MUTED_PAD_QSS)
        right_layout.addWidget(self.clumsy_status_label)

        right_layout.addStretch()
        right_scroll.setWidget(right)
        right.setAutoFillBackground(False)
        right_scroll.viewport().setAutoFillBackground(False)

        # Splitter setup — enforce minimum widths so neither panel
        # collapses into an unreadable sliver.
        left.setMinimumWidth(320)
        right_scroll.setMinimumWidth(300)
        splitter.addWidget(left)
        splitter.addWidget(right_scroll)
        splitter.setSizes([360, 390])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setStyleSheet(
            "QSplitter::handle { background: rgba(203,211,160,0.06); width: 1px; }"
            " QSplitter::handle:hover { background: rgba(203,211,160,0.2); }"
        )
        main_layout.addWidget(splitter)

        # The one-click workflow is the first and default built-in.
        self._on_preset_changed(AUTOMATIC_CONNECTION_TEST)

    # ── Signal wiring ──────────────────────────────────────────────

    def _connect_signals(self) -> None:
        """Wire all button/table signals to their handlers."""
        self.scan_btn.clicked.connect(self.start_scan)
        self.device_table.itemSelectionChanged.connect(self._on_device_selected)
        self.btn_disrupt.clicked.connect(self._on_disrupt)
        self.btn_stop.clicked.connect(self._on_stop)
        self.btn_stop_all.clicked.connect(self._on_stop_all)
        self._scan_results_ready.connect(self._update_device_table)
        self._automatic_event_ready.connect(self._on_automatic_event)

    # ── Scanning ────────────────────────────────────────────────────

    def start_scan(self) -> None:
        """Trigger a background network scan."""
        self.scan_started.emit()
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("...")

        if self.controller:
            def _scan():
                devices = self.controller.scan_devices()
                self._scan_results_ready.emit(devices if isinstance(devices, list) else [])
            threading.Thread(target=_scan, daemon=True).start()
        else:
            self.scan_btn.setEnabled(True)
            self.scan_btn.setText("SCAN")

    @staticmethod
    def _get_subnet(ip: str) -> str:
        """Return the /24 subnet prefix of an IPv4 address."""
        parts = ip.split('.')
        if len(parts) == 4:
            return '.'.join(parts[:3])
        return ip

    def _update_device_table(self, devices: list) -> None:
        """Slot: populate device table from scan results."""
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("SCAN")

        self.devices = devices if isinstance(devices, list) else []

        subnets = set()
        for d in self.devices:
            ip = d.ip if hasattr(d, 'ip') else d.get('ip', '')
            if ip:
                subnets.add(self._get_subnet(ip))

        current_filter = self.network_combo.currentText()
        self.network_combo.blockSignals(True)
        self.network_combo.clear()
        self.network_combo.addItem("All Networks")
        for subnet in sorted(subnets):
            self.network_combo.addItem(f"{subnet}.x")
        idx = self.network_combo.findText(current_filter)
        self.network_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.network_combo.blockSignals(False)

        self._apply_device_filter()

    def _on_network_filter_changed(self, text: str) -> None:
        """Refilter device table when network combo changes."""
        self._apply_device_filter()

    def _apply_device_filter(self) -> Any:
        """Rebuild visible rows from ``self.devices`` honouring the network filter."""
        self.device_table.setRowCount(0)
        self._row_checkboxes = []

        network_filter = self.network_combo.currentText()
        disrupted = self._disrupted_devices_snapshot

        visible_count = 0
        def _attr(obj, key, default=''):
            return getattr(obj, key, None) or (obj.get(key, default) if isinstance(obj, dict) else default)

        for d in self.devices:
            ip, hostname, vendor = _attr(d, 'ip'), _attr(d, 'hostname'), _attr(d, 'vendor')

            if network_filter != "All Networks":
                subnet_prefix = network_filter.replace('.x', '')
                if not ip.startswith(subnet_prefix + '.'):
                    continue

            row = self.device_table.rowCount()
            self.device_table.insertRow(row)
            visible_count += 1

            # Col 0: Selection checkbox (radio-like — only one at a time)
            cb = QCheckBox()
            cb.setStyleSheet(self._RADIO_CB_QSS)
            cb_widget = QWidget()
            cb_layout = QHBoxLayout(cb_widget)
            cb_layout.addWidget(cb)
            cb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb_layout.setContentsMargins(0, 0, 0, 0)
            self.device_table.setCellWidget(row, 0, cb_widget)

            # Store reference with real IP
            self._row_checkboxes.append((cb, ip))
            cb.stateChanged.connect(lambda state, r_ip=ip, r_cb=cb: self._on_row_checkbox(r_ip, r_cb, state))

            # If this IP was previously selected, re-check it
            if ip in self.selected_ips or ip == self.selected_ip:
                cb.setChecked(True)

            # Col 1: IP (masked or real)
            display_ip = self._mask_ip(ip) if self._ip_hidden else ip
            ip_item = QTableWidgetItem(display_ip)
            ip_item.setData(Qt.ItemDataRole.UserRole, ip)  # store real IP
            self.device_table.setItem(row, 1, ip_item)

            # Col 2: Nickname
            mac = d.mac if hasattr(d, 'mac') else d.get('mac', '')
            nick = nickname_manager.get_nickname(mac=mac, ip=ip)
            nick_item = QTableWidgetItem(nick or "—")
            if nick:
                nick_item.setForeground(QColor("#f0c581"))
            self.device_table.setItem(row, 2, nick_item)

            # Col 3-4: Hostname, Vendor
            self.device_table.setItem(row, 3, QTableWidgetItem(hostname or "—"))
            self.device_table.setItem(row, 4, QTableWidgetItem(vendor or "—"))

            # Col 5: Status
            if ip in disrupted:
                status_item = QTableWidgetItem("DISRUPTED")
                status_item.setForeground(QColor("#f6a297"))
            else:
                status_item = QTableWidgetItem("ONLINE")
                status_item.setForeground(QColor("#b9d59a"))
            self.device_table.setItem(row, 5, status_item)

            # Col 6: Session timer
            if ip in self._disruption_timers:
                elapsed = int(time.time() - self._disruption_timers[ip])
                session_text = f"{elapsed // 60}:{elapsed % 60:02d}"
            else:
                session_text = "—"
            self.device_table.setItem(row, 6, QTableWidgetItem(session_text))

        total = len(self.devices)
        if network_filter == "All Networks":
            self.device_count_label.setText(f"{total} devices found")
        else:
            self.device_count_label.setText(f"{visible_count} of {total} devices ({network_filter})")
        self.scan_finished.emit(self.devices)

    def _update_target_label(self) -> None:
        """Update the target label based on current selection state."""
        base = "font-size: 14px; font-weight: bold; letter-spacing: 1px; padding: 8px; color: "
        if not self.selected_ips:
            self.target_label.setText("NO TARGET SELECTED")
            self.target_label.setStyleSheet(base + "#f6a297;")
        elif len(self.selected_ips) > 1:
            self.target_label.setText(f"TARGETS: {len(self.selected_ips)} devices")
            self.target_label.setStyleSheet(base + "#c2b8db;")
        else:
            ip = next(iter(self.selected_ips))
            display = self._mask_ip(ip) if self._ip_hidden else ip
            self.target_label.setText(f"TARGET: {display}")
            self.target_label.setStyleSheet(base + "#cbd3a0;")

    def _on_row_checkbox(self, ip: str, checkbox: QCheckBox, state: int) -> None:
        """Handle row checkbox click — radio-like or multi-select depending on mode."""
        multi = hasattr(self, 'multi_target_btn') and self.multi_target_btn.isChecked()

        if state == 2:  # Qt.CheckState.Checked
            if multi:
                self.selected_ips.add(ip)
                self.selected_ip = ip
            else:
                for cb, cb_ip in self._row_checkboxes:
                    if cb is not checkbox:
                        cb.blockSignals(True)
                        cb.setChecked(False)
                        cb.blockSignals(False)
                self.selected_ips = {ip}
                self.selected_ip = ip
        else:
            self.selected_ips.discard(ip)
            if self.selected_ip == ip:
                self.selected_ip = next(iter(self.selected_ips), None)

        self._update_target_label()

    @staticmethod
    def _mask_ip(ip: str) -> str:
        """Mask an IP: 198.51.100.5 → 198.51.***.***"""
        parts = ip.split('.')
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.***.***"
        return "***"

    def _toggle_ip_visibility(self) -> None:
        """Toggle IP masking on/off."""
        self._ip_hidden = self.hide_ip_btn.isChecked()
        for row in range(self.device_table.rowCount()):
            ip_item = self.device_table.item(row, 1)
            if ip_item:
                real_ip = ip_item.data(Qt.ItemDataRole.UserRole)
                if real_ip:
                    ip_item.setText(self._mask_ip(real_ip) if self._ip_hidden else real_ip)
        if self.selected_ip:
            display = self._mask_ip(self.selected_ip) if self._ip_hidden else self.selected_ip
            self.target_label.setText(f"TARGET: {display}")

    # Device Context Menu (right-click)
    def _device_context_menu(self, pos) -> None:
        """Right-click context menu on device table — set/clear nickname."""
        from PyQt6.QtWidgets import QMenu as _QMenu, QInputDialog
        row_idx = self.device_table.rowAt(pos.y())
        if row_idx < 0:
            return
        ip_item = self.device_table.item(row_idx, 1)
        if not ip_item:
            return
        real_ip = ip_item.data(Qt.ItemDataRole.UserRole) or ip_item.text()

        # Find MAC for this device
        mac = ""
        for d in self.devices:
            d_ip = d.ip if hasattr(d, 'ip') else d.get('ip', '')
            if d_ip == real_ip:
                mac = d.mac if hasattr(d, 'mac') else d.get('mac', '')
                break

        key = mac or real_ip
        current_nick = nickname_manager.get_nickname(mac=mac, ip=real_ip)

        menu = _QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #151813; color: #f4f1e5; border: 1px solid #2b3025; }
            QMenu::item { padding: 6px 20px; }
            QMenu::item:selected { background: rgba(203,211,160,0.2); }
        """)

        set_action = menu.addAction("Set Nickname..." if not current_nick else f"Rename \"{current_nick}\"...")
        clear_action = None
        if current_nick:
            clear_action = menu.addAction("Clear Nickname")

        action = menu.exec(self.device_table.viewport().mapToGlobal(pos))
        if action == set_action:
            text, ok = QInputDialog.getText(self, "Device Nickname",
                                            f"Nickname for {real_ip}:", text=current_nick)
            if ok and text.strip():
                nickname_manager.set_nickname(key, text.strip())
                nick_item = self.device_table.item(row_idx, 2)
                if nick_item:
                    nick_item.setText(text.strip())
                    nick_item.setForeground(QColor("#f0c581"))
        elif clear_action and action == clear_action:
            nickname_manager.remove_nickname(key)
            nick_item = self.device_table.item(row_idx, 2)
            if nick_item:
                nick_item.setText("—")
                nick_item.setForeground(QColor("#f4f1e5"))

    # Device Selection
    def _on_device_selected(self) -> None:
        rows = self.device_table.selectionModel().selectedRows()
        if rows:
            row = rows[0].row()
            ip_item = self.device_table.item(row, 1)  # IP is col 1 now
            if ip_item:
                real_ip = ip_item.data(Qt.ItemDataRole.UserRole) or ip_item.text()
                # Check the corresponding checkbox (which triggers _on_row_checkbox)
                for cb, cb_ip in self._row_checkboxes:
                    if cb_ip == real_ip:
                        cb.setChecked(True)
                        break

    # ── Shared Helpers ──
    def _get_targets(self) -> list:
        """Return list of target IPs (multi-select aware)."""
        if self.selected_ips:
            return list(self.selected_ips)
        return [self.selected_ip] if self.selected_ip else []

    def _lookup_device_meta(self, ip: str) -> Dict[str, Optional[str]]:
        """Return {mac, hostname, device_type} for *ip* from self.devices.

        Used to thread auto-detection signals into the disrupt call so the
        engine can resolve the correct platform profile. All fields default
        to ``None`` when the device is not found or lacks the attribute.
        """
        for d in self.devices:
            d_ip = d.ip if hasattr(d, "ip") else d.get("ip", "")
            if d_ip != ip:
                continue
            def _field(key: str) -> Optional[str]:
                if hasattr(d, key):
                    v = getattr(d, key)
                    return v if v else None
                if isinstance(d, dict):
                    return d.get(key) or None
                return None
            return {
                "target_mac": _field("mac"),
                "target_hostname": _field("hostname"),
                "target_device_type": _field("device_type") or _field("vendor"),
            }
        return {"target_mac": None, "target_hostname": None, "target_device_type": None}

    def _get_active_methods(self) -> list:
        """Return checked module keys plus any preset-only methods.

        Some modules (for example ``dupez.godmode``) have no GUI checkbox because they
        are preset-activated.  These are injected from the active preset's
        method list so they reach the engine even though no checkbox exists.
        """
        methods = [key for key, cb in self.module_checks.items() if cb.isChecked()]

        # Inject preset methods that have no GUI checkbox (e.g. "dupez.godmode")
        preset_name = self.preset_combo.currentText()
        # v5.6.9: lookup includes custom presets
        preset = self._presets_lookup().get(preset_name, {})
        for m in preset.get("methods", []):
            if m not in self.module_checks and m not in methods:
                methods.append(m)

        if not methods:
            # v5.6.9: lookup includes custom presets
            methods = self._presets_lookup().get(preset_name, {}).get(
                "methods", []
            ) or ["drop", "lag"]
        return methods

    def _end_smart_session(self) -> None:
        """End smart session tracking if active."""
        panel = getattr(self, "_smart_panel", None)
        if SMART_ENGINE_AVAILABLE and panel is not None:
            panel.end_active_session()

    def _invoke_main(self, slot: str, *args) -> None:
        """Thread-safe invokeMethod shorthand — marshals to main thread."""
        q_args = [Q_ARG(object, a) for a in args]
        QMetaObject.invokeMethod(self, slot, Qt.ConnectionType.QueuedConnection, *q_args)

    # ── Disruption actions ────────────────────────────────────────────

    def _start_automatic_connection_test(self, targets: List[str]) -> None:
        """Start the single-target controller-owned automatic workflow."""
        if len(targets) != 1:
            QMessageBox.warning(
                self,
                "One Target Required",
                "Automatic Connection Test runs on exactly one selected "
                "device. Clear the other selections and try again.",
            )
            return
        if not self.controller or not hasattr(
            self.controller, "start_automatic_workflow"
        ):
            QMessageBox.warning(
                self,
                "Automatic Test Unavailable",
                "The controller does not support the automatic workflow.",
            )
            return

        target_ip = targets[0]
        params = self._collect_params()
        metadata = self._lookup_device_meta(target_ip)
        self._automatic_ui_generation += 1
        ui_generation = self._automatic_ui_generation
        self._automatic_target_ip = target_ip

        def _on_event(event: object) -> None:
            self._automatic_event_ready.emit(ui_generation, event)

        generation = self.controller.start_automatic_workflow(
            target_ip,
            common_params=params,
            disrupt_kwargs=metadata,
            on_event=_on_event,
        )
        if not generation:
            self._automatic_ui_generation += 1
            self._automatic_target_ip = None
            QMessageBox.warning(
                self,
                "Automatic Test Failed",
                "The automatic connection test could not be started. "
                "Check the selected target and logs.",
            )
            return

        self._disruption_timers[target_ip] = time.time()
        self.sched_status.setText("Automatic: preparing Lag (1/2)")
        self.sched_status.setStyleSheet(self._SCHED_PURPLE_QSS)
        self._refresh_device_table_status()

    @pyqtSlot(int, object)
    def _on_automatic_event(self, generation: int, event: object) -> None:
        """Render only progress belonging to the current GUI generation."""
        if generation != self._automatic_ui_generation:
            return
        kind = getattr(event, "kind", "")
        stage_idx = int(getattr(event, "stage_idx", -1))
        detail = str(getattr(event, "detail", "") or "")

        if kind == "stage_start":
            if stage_idx == 0:
                text = "Automatic: Lag active; maturing delayed traffic (1/2)"
            else:
                text = "Automatic: Red Disconnect active (2/2)"
            self.sched_status.setText(text)
            self.sched_status.setStyleSheet(self._SCHED_PURPLE_QSS)
            return
        if kind == "stage_end":
            stage_name = "Lag" if stage_idx == 0 else "Disconnect"
            if detail.startswith(("lag verified", "disconnect verified")):
                label = f"{stage_name} verified"
            elif "runtime unobservable" in detail:
                label = f"{stage_name} configured (runtime unobservable)"
            else:
                label = f"{stage_name} complete"
            self.sched_status.setText(f"Automatic: {label}")
            self.sched_status.setStyleSheet(self._SCHED_PURPLE_QSS)
            return

        target_ip = self._automatic_target_ip
        if target_ip:
            self._disruption_timers.pop(target_ip, None)
        self._automatic_target_ip = None
        if kind == "complete":
            self.sched_status.setText("Automatic: complete — connection released")
            self.sched_status.setStyleSheet(self._SCHED_PINK_QSS)
        elif kind == "halt":
            self.sched_status.setText("Automatic: stopped — connection released")
            self.sched_status.setStyleSheet(self._MUTED_QSS)
        else:
            suffix = f" ({detail})" if detail else ""
            self.sched_status.setText(f"Automatic: failed{suffix}")
            self.sched_status.setStyleSheet("color: #f6a297; font-size: 11px;")
        self._refresh_device_table_status()

    def _on_suggest_duration(self) -> None:
        """Query the survival model for p90-success cut length.

        Falls back to the legacy QRF regressor when the survival artefact
        is missing so the button keeps working through the transition.
        The slider is populated with the p75 midpoint; the status line
        reports the full (p50, p75, p90) interval.
        """
        try:
            from app.ai.models.survival_model import (
                load_default, HIVE_FLUSH_FLOOR_S,
            )
            from app.ai.train_survival_model import extract_samples
            from pathlib import Path
        except Exception as exc:
            self.suggest_status.setText(f"Model dependencies unavailable: {exc}")
            return

        model = load_default()
        if not model.ready:
            self.suggest_status.setText(
                "No trained model found. Record ≥3 real cuts with outcome "
                "labels and run `python -m app.ai.train_survival_model`."
            )
            return

        from app.core.data_persistence import _resolve_data_directory

        X, _d, _e, _paths = extract_samples(
            Path(_resolve_data_directory()) / "episodes",
            real_only=True,
        )
        if len(X) == 0:
            # Model is loaded but has no recent features — use the KM
            # baseline at a neutral feature vector. The wrapper handles
            # the fallback internally.
            from app.ai.feature_extractor import FEATURE_DIM
            feat = [0.0] * FEATURE_DIM
        else:
            feat = list(X[-1])

        # Survival-axis quantiles: probability of the labeled outcome.
        p50, p75, p90 = model.predict_interval(feat, 0.5, 0.9)
        chosen_ms = int(round(p75 * 1000))
        slider = self.sliders.get("disconnect_duration_ms")
        if slider is not None:
            slider.setValue(
                max(slider.minimum(), min(slider.maximum(), chosen_ms))
            )
        meta_src = getattr(model, "meta", {}) or {}
        if callable(meta_src):
            try:
                meta_src = meta_src()
            except Exception:
                meta_src = {}
        n = meta_src.get("n_samples", "?")
        ev = meta_src.get("n_events", "?")
        self.suggest_status.setText(
            f"p75={p75:.1f}s  (p50={p50:.1f}s, p90={p90:.1f}s) · "
            f"n={n}, events={ev} · floor {int(HIVE_FLUSH_FLOOR_S)}s"
        )

    def _on_mark_cut_outcome(self, persisted: bool) -> None:
        """Forward an outcome label to every live engine.

        ``persisted=False`` marks the configured positive lab outcome.
        The label lands on the survival trainer as the event indicator.
        """
        if not self.controller:
            self.outcome_status.setText("No controller — cannot label cuts.")
            return
        try:
            count = self.controller.mark_cut_outcome(persisted=persisted)
        except AttributeError:
            self.outcome_status.setText(
                "Controller missing mark_cut_outcome — rebuild to get the "
                "latest binding."
            )
            return
        except Exception as exc:
            self.outcome_status.setText(f"Label failed: {exc}")
            return
        word = "SUCCESS (persisted=False)" if not persisted else "FAIL (persisted=True)"
        if count == 0:
            self.outcome_status.setText(
                f"No active engines — start a cut first. Label queued: {word}"
            )
        else:
            self.outcome_status.setText(
                f"Labeled {count} active cut{'s' if count != 1 else ''} as {word}"
            )

    def _collect_params(self) -> Dict[str, Any]:
        """Read all slider + checkbox values into a params dict.

        Also merges per-module direction overrides from the active preset
        (e.g. lag_direction, drop_direction) which have no GUI slider but
        must be passed to the engine.
        """
        params = {}

        # Slider values
        for key, slider in self.sliders.items():
            params[key] = slider.value()

        # Extra checkboxes
        for key, cb in self.extra_checks.items():
            params[key] = cb.isChecked()

        # ML data capture (opt-in; also flipped by Smart Mode tri-state)
        if getattr(self, "record_episodes_cb", None) is not None:
            params["_record_episodes"] = self.record_episodes_cb.isChecked()

        # Smart Mode may still learn and rank recommendations, but standard
        # effects must remain exactly representable by Kalirenegade Clumsy.
        # Native-only duration tuning is therefore not injected here.

        # Direction
        inb = self.dir_inbound.isChecked()
        outb = self.dir_outbound.isChecked()
        if inb and outb:
            params["direction"] = "both"
        elif inb:
            params["direction"] = "inbound"
        else:
            params["direction"] = "outbound"

        # Merge ALL preset params that don't have a corresponding slider or
        # checkbox in the GUI. This catches per-module direction overrides
        # (lag_direction, drop_direction), engine hints (lag_passthrough,
        # lag_preserve_connection), and any other params the preset defines
        # that have no UI control.
        preset_name = self.preset_combo.currentText()
        # v5.6.9: lookup includes custom presets
        preset = self._presets_lookup().get(preset_name)
        if preset:
            gui_keys = self.sliders.keys() | self.extra_checks.keys() | {"direction"}
            for k, v in preset.get("params", {}).items():
                if k not in gui_keys and k not in _NORMAL_GUI_FORBIDDEN_PARAMS:
                    params[k] = v

        # Profiles and legacy presets may still contain old routing/engine
        # keys.  The normal-user GUI never forwards them; backend detection is
        # authoritative for every start.
        for key in _NORMAL_GUI_FORBIDDEN_PARAMS:
            params.pop(key, None)
        return params

    def _on_disrupt(self) -> None:
        """Handle the DISRUPT button press."""
        targets = self._get_targets()
        if not targets:
            QMessageBox.warning(self, "No Target", "Select a device from the list first.")
            return

        preset_name = self.preset_combo.currentText()
        if preset_name == AUTOMATIC_CONNECTION_TEST:
            self._start_automatic_connection_test(targets)
            return

        # Any direct/manual start replaces and invalidates automatic progress.
        self._automatic_ui_generation += 1
        self._automatic_target_ip = None

        methods = self._get_active_methods()
        params = self._collect_params()

        # ── Comprehensive disruption debug ──
        log_info("=" * 60)
        log_info("[DISRUPT] BUTTON PRESSED")
        log_info(f"[DISRUPT] Preset: '{preset_name}'")
        log_info(f"[DISRUPT] Targets: {[_log_mask_ip(t) for t in targets]}")
        log_info(f"[DISRUPT] Methods (from checkboxes): {methods}")

        # Show checked vs unchecked modules
        checked = [k for k, cb in self.module_checks.items() if cb.isChecked()]
        unchecked = [k for k, cb in self.module_checks.items() if not cb.isChecked()]
        log_info(f"[DISRUPT] Checked modules: {checked}")
        log_info(f"[DISRUPT] Unchecked modules: {unchecked}")

        # Show ALL params being sent to engine
        log_info(f"[DISRUPT] ── Full params dict ({len(params)} keys) ──")
        # Group: direction params
        dir_params = {k: v for k, v in sorted(params.items()) if "direction" in k}
        log_info(f"[DISRUPT]   Directions: {dir_params}")
        # Group: module values (sliders)
        for mod_key in methods:
            mod_params = {k: v for k, v in params.items()
                          if k.startswith(mod_key.replace("disconnect", "disconnect"))}
            # Also grab params by common prefixes
            related = {}
            for k, v in params.items():
                if any(k.startswith(p) for p in (mod_key, mod_key[:4])):
                    related[k] = v
            if related:
                log_info(f"[DISRUPT]   {mod_key}: {related}")
        # Group: engine hints (non-slider, non-direction)
        hint_keys = {k: v for k, v in params.items()
                     if k not in self.sliders
                     and k not in self.extra_checks
                     and "direction" not in k}
        if hint_keys:
            log_info(f"[DISRUPT]   Engine hints (non-GUI): {hint_keys}")

        # Verify preset params were merged (v5.6.9: includes custom)
        preset_cfg = self._presets_lookup().get(preset_name, {})
        preset_params = preset_cfg.get("params", {})
        missing = []
        for k, v in preset_params.items():
            if k not in params:
                missing.append(k)
            elif params[k] != v and k in self.sliders:
                pass  # slider may have been manually adjusted
            elif params[k] != v and k not in self.sliders:
                log_info(f"[DISRUPT]   WARNING: preset param '{k}' expected={v} got={params[k]}")
        if missing:
            log_info(f"[DISRUPT]   MISSING from params: {missing}")
        else:
            log_info("[DISRUPT]   All preset params present in engine params ✓")

        log_info(f"[DISRUPT] Controller present: {self.controller is not None}")
        log_info("=" * 60)

        if self.controller:
            failed = []
            for ip in targets:
                meta = self._lookup_device_meta(ip)
                success = self.controller.disrupt_device(ip, methods, params, **meta)
                if success:
                    self._disruption_timers[ip] = time.time()
                    log_info(f"Disruption started on {_log_mask_ip(ip)}: methods={methods}")
                else:
                    failed.append(ip)

            self._refresh_device_table_status()

            if failed:
                QMessageBox.warning(
                    self, "Partial Failure",
                    f"Could not start disruption on: {', '.join(failed)}\n"
                    "Check admin privileges, WinDivert files, and logs."
                )

    def _on_stop(self) -> None:
        """Stop disruption on selected target(s)."""
        targets = self._get_targets()
        if not self.controller:
            return
        automatic_target = self._automatic_target_ip
        self._automatic_ui_generation += 1
        self._automatic_target_ip = None
        automatic_stopped = True
        if automatic_target and hasattr(self.controller, "stop_automatic_workflow"):
            automatic_stopped = bool(self.controller.stop_automatic_workflow())
        if automatic_target and automatic_stopped:
            self.sched_status.setText(
                "Automatic: stopped — connection released"
            )
            self.sched_status.setStyleSheet(self._MUTED_QSS)
        elif automatic_target:
            self._automatic_target_ip = automatic_target
            self.sched_status.setText(
                "Automatic cleanup failed — disruption ownership retained"
            )
            self.sched_status.setStyleSheet(self._WARNING_QSS)
        if not targets and automatic_target:
            targets = [automatic_target]
        if not targets:
            return
        failed = []
        for ip in targets:
            if ip == automatic_target and automatic_stopped:
                self._disruption_timers.pop(ip, None)
            elif self.controller.stop_disruption(ip):
                self._disruption_timers.pop(ip, None)
                log_info(f"Disruption stopped on {_log_mask_ip(ip)}")
            else:
                failed.append(ip)
        if automatic_target and automatic_target not in failed:
            self._automatic_target_ip = None
        self._refresh_device_table_status()
        if failed:
            QMessageBox.warning(
                self,
                "Cleanup Not Confirmed",
                "Could not confirm cleanup for: " + ", ".join(failed),
            )
        else:
            self._end_smart_session()

    def _on_stop_all(self) -> None:
        """Emergency-stop all active disruptions."""
        if self.controller:
            automatic_target = self._automatic_target_ip
            self._automatic_ui_generation += 1
            self._automatic_target_ip = None
            automatic_stopped = True
            if hasattr(self.controller, "stop_automatic_workflow"):
                automatic_stopped = bool(
                    self.controller.stop_automatic_workflow()
                )
            stopped = bool(self.controller.stop_all_disruptions())
            stopped = stopped and automatic_stopped
            if stopped:
                self._disruption_timers.clear()
                log_info("All disruptions stopped")
            else:
                if automatic_target:
                    self._automatic_target_ip = automatic_target
                self.sched_status.setText(
                    "Stop All incomplete — cleanup ownership retained"
                )
                self.sched_status.setStyleSheet(self._WARNING_QSS)
                QMessageBox.warning(
                    self,
                    "Cleanup Not Confirmed",
                    "One or more disruptions could not be confirmed stopped. "
                    "Use Panic Stop or retry cleanup.",
                )
            self._refresh_device_table_status()
            if stopped:
                self._end_smart_session()

    # ── Scheduled / timed disruption + macros ──────────────────────
    def _on_timed_disrupt(self) -> None:
        """Start a disruption with auto-stop after duration."""
        targets = self._get_targets()
        if not targets:
            QMessageBox.warning(self, "No Target", "Select a device first.")
            return
        if not self.controller:
            return
        if self.preset_combo.currentText() == AUTOMATIC_CONNECTION_TEST:
            QMessageBox.information(
                self,
                "Use DISRUPT",
                "Automatic Connection Test controls its own bounded timing. "
                "Use the main DISRUPT button to run it.",
            )
            return

        from app.core.scheduler import ScheduledRule
        duration = self.sched_duration.value()
        delay = self.sched_delay.value()
        methods = self._get_active_methods()
        params = self._collect_params()

        if delay == 0:
            failed = []
            for ip in targets:
                meta = self._lookup_device_meta(ip)
                if self.controller.disrupt_device(ip, methods, params, **meta):
                    self._disruption_timers[ip] = time.time()
                else:
                    failed.append(ip)

            # Schedule auto-stop — use QTimer to stay on the GUI thread
            _targets_copy = [ip for ip in targets if ip not in failed]
            _dur = float(duration)
            if _targets_copy:
                QTimer.singleShot(int(_dur * 1000), lambda: self._timed_auto_stop(_targets_copy, _dur))
            self.sched_status.setText(
                f"Timed: {duration}s on {len(_targets_copy)} target(s)"
            )
            self.sched_status.setStyleSheet(self._SCHED_PURPLE_QSS)
            self._refresh_device_table_status()
            if failed:
                QMessageBox.warning(
                    self,
                    "Timed Start Refused",
                    "Could not start disruption on: " + ", ".join(failed),
                )
        else:
            # Delayed start via scheduler — use epoch-based start_time
            for ip in targets:
                rule = ScheduledRule(
                    name=f"Timed-{ip}-{duration}s",
                    target_ip=ip,
                    methods=methods,
                    params=dict(params),
                    start_time=str(time.time() + delay),  # epoch trigger
                    duration_seconds=duration,
                    repeat_interval=0,
                )
                self.controller.scheduler.add_rule(rule)
            self.sched_status.setText(
                f"Scheduled: {delay}s delay → {duration}s on {len(targets)} target(s)"
            )
            self.sched_status.setStyleSheet(self._SCHED_PURPLE_QSS)

    def _on_macro_step_event(self, event: str, ip: str, step_info: dict) -> None:
        """Called from scheduler background thread — marshal to Qt thread."""
        QTimer.singleShot(0, lambda: self._handle_macro_step(event, ip, step_info))

    def _handle_macro_step(self, event: str, ip: str, step_info: dict) -> None:
        """Process macro step events on the Qt main thread."""
        macro_name = step_info.get("macro", "Macro")
        if event == "start":
            self._disruption_timers[ip] = time.time()
            step_num = step_info.get("step", "?")
            total = step_info.get("total_steps", "?")
            cycle = step_info.get("cycle", 1)
            self.sched_status.setText(
                f"{macro_name}: step {step_num}/{total} (cycle {cycle})")
            self.sched_status.setStyleSheet(self._SCHED_PINK_QSS)
        elif event == "stop":
            self._disruption_timers.pop(ip, None)
        elif event == "done":
            self._disruption_timers.pop(ip, None)
            self.sched_status.setText(f"{macro_name} complete")
            self.sched_status.setStyleSheet(self._MUTED_QSS)
        elif event == "cancelled":
            self._disruption_timers.pop(ip, None)
            self.sched_status.setText(f"{macro_name} cancelled and released")
            self.sched_status.setStyleSheet(self._MUTED_QSS)
        elif event == "failed":
            if step_info.get("reason") != "stop_failed":
                self._disruption_timers.pop(ip, None)
            reason = str(step_info.get("reason") or "execution_failed")
            self.sched_status.setText(f"{macro_name} failed: {reason}")
            self.sched_status.setStyleSheet(self._WARNING_QSS)
        self._refresh_device_table_status()

    def _timed_auto_stop(self, targets, duration) -> None:
        """Auto-stop callback — runs on the Qt main thread via QTimer.singleShot."""
        if self.controller:
            failed = []
            for ip in targets:
                if self.controller.stop_disruption(ip):
                    self._disruption_timers.pop(ip, None)
                else:
                    failed.append(ip)
            if not failed:
                log_info(f"Timed disruption ended after {duration}s")
            self._refresh_device_table_status()
            if failed:
                self.sched_status.setText(
                    "Timed cleanup failed for: " + ", ".join(failed)
                )
                self.sched_status.setStyleSheet(self._WARNING_QSS)
            else:
                self.sched_status.setText(f"Timed disruption finished ({duration}s)")
                self.sched_status.setStyleSheet(self._MUTED_QSS)

    def _on_run_macro(self) -> None:
        """Run a disruption macro — chain preset steps in sequence."""
        if not self.selected_ip:
            QMessageBox.warning(self, "No Target", "Select a device first.")
            return
        if not self.controller:
            return

        from app.core.scheduler import DisruptionMacro, MacroStep

        macros = self.controller.scheduler.get_macros()
        if macros:
            # Let user pick an existing macro
            from PyQt6.QtWidgets import QInputDialog
            names = [m.name for m in macros]
            names.insert(0, "-- Create Quick Macro --")
            choice, ok = QInputDialog.getItem(
                self, "Run Macro", "Select macro:", names, 0, False)
            if not ok:
                return
            if choice != "-- Create Quick Macro --":
                macro = next(m for m in macros if m.name == choice)
                if self.controller.scheduler.run_macro(
                    macro.macro_id, self.selected_ip
                ):
                    self.sched_status.setText(f"Macro '{macro.name}' running...")
                    self.sched_status.setStyleSheet(self._SCHED_PINK_QSS)
                else:
                    self.sched_status.setText(
                        f"Macro '{macro.name}' was not started"
                    )
                    self.sched_status.setStyleSheet(self._WARNING_QSS)
                return

        # Quick macro: current settings → light → heavy → stop
        duration = max(1, (self.sched_duration.value() + 2) // 3)
        methods = self._get_active_methods()
        params = self._collect_params()

        macro = DisruptionMacro(
            name="Quick Macro",
            target_ip=self.selected_ip,
            repeat_count=1,
            steps=[
                MacroStep(methods=["lag", "drop"], params={"lag_delay": 500, "drop_chance": 40, "direction": "both"}, duration_seconds=duration),
                MacroStep(methods=methods, params=params, duration_seconds=duration),
                MacroStep(methods=["lag", "drop", "bandwidth"], params={"lag_delay": 2000, "drop_chance": 90, "bandwidth_limit": 1, "direction": "both"}, duration_seconds=duration),
            ]
        )
        mid = self.controller.scheduler.add_macro(macro)
        if self.controller.scheduler.run_macro(mid, self.selected_ip):
            self.sched_status.setText(f"Quick Macro running ({duration}s x 3 steps)...")
            self.sched_status.setStyleSheet(self._SCHED_PINK_QSS)
        else:
            self.sched_status.setText("Quick Macro was not started")
            self.sched_status.setStyleSheet(self._WARNING_QSS)

    def _on_stop_macro(self) -> None:
        """Stop the active macro."""
        if self.controller:
            automatic_target = self._automatic_target_ip
            self._automatic_ui_generation += 1
            automatic_stopped = automatic_target is None
            if hasattr(self.controller, "stop_automatic_workflow"):
                automatic_stopped = (
                    self.controller.stop_automatic_workflow() is True
                )
            macro_stopped = self.controller.scheduler.stop_macro() is True
            stopped = automatic_stopped and macro_stopped
            if stopped:
                self._automatic_target_ip = None
                self.sched_status.setText(
                    "Automatic stopped" if automatic_target else "Macro stopped"
                )
                self.sched_status.setStyleSheet(self._MUTED_QSS)
            else:
                self.sched_status.setText(
                    "Automatic cleanup not confirmed — retry Stop"
                    if automatic_target
                    else "Macro cleanup not confirmed — retry Stop"
                )
                self.sched_status.setStyleSheet(self._WARNING_QSS)

    # ── Profile management ──────────────────────────────────────────
    def _on_save_profile(self) -> None:
        """Save current slider/module state as a named profile."""
        if not PROFILES_AVAILABLE:
            return
        from PyQt6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(
            self, "Save Profile", "Profile name:",
            text=self.preset_combo.currentText())
        if not ok or not name.strip():
            return

        methods = self._get_active_methods()
        params = self._collect_params()
        try:
            self._profile_manager.save(
                name=name.strip(), methods=methods, params=params,
                description=f"Saved from DupeZ ({len(methods)} modules)")
        except (ProfilePersistenceError, OSError, TypeError, ValueError):
            log_error("Profile save rejected")
            QMessageBox.warning(
                self,
                "Save Failed",
                "The profile was not saved. Check the name and storage access, "
                "then try again.",
            )
            return
        log_info(f"Profile saved: {name.strip()}")
        QMessageBox.information(self, "Saved", f"Profile '{name.strip()}' saved.")

    def _pick_profile(self, title: str, prompt: str, empty_msg: str = "No saved profiles found.") -> Optional[str]:
        """Shared helper: check availability, list profiles, pick one via dialog. Returns name or None."""
        if not PROFILES_AVAILABLE:
            return None
        profiles = self._profile_manager.list_profiles()
        if not profiles:
            QMessageBox.information(self, "No Profiles", empty_msg)
            return None
        from PyQt6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getItem(self, title, prompt, [p.name for p in profiles], 0, False)
        return name if ok and name else None

    def _on_load_profile(self) -> None:
        name = self._pick_profile("Load Profile", "Select profile:")
        if not name:
            return
        profile = self._profile_manager.load(name)
        if profile:
            self._apply_config(profile.methods, profile.params,
                               description=profile.description, switch_to_custom=True)
            log_info(f"Profile loaded: {name}")

    def _on_delete_profile(self) -> None:
        name = self._pick_profile("Delete Profile", "Select profile to delete:")
        if not name:
            return
        confirm = QMessageBox.question(
            self, "Confirm Delete", f"Delete profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if confirm == QMessageBox.StandardButton.Yes:
            if self._profile_manager.delete(name):
                log_info(f"Profile deleted: {name}")
            else:
                QMessageBox.warning(
                    self,
                    "Delete Failed",
                    "The profile could not be deleted. Check storage access and "
                    "try again.",
                )

    def _on_export_profile(self) -> None:
        name = self._pick_profile("Export Profile", "Select profile:", "No saved profiles to export.")
        if not name:
            return
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, "Export Profile", f"{name}.json", "JSON (*.json)")
        if path:
            if self._profile_manager.export_profile(name, path):
                QMessageBox.information(self, "Exported", f"Profile '{name}' exported to:\n{path}")
            else:
                QMessageBox.warning(self, "Failed", "Export failed — check logs.")

    def _on_import_profile(self) -> None:
        """Import a profile from a JSON file."""
        if not PROFILES_AVAILABLE:
            return
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Profile", "", "JSON (*.json)")
        if not path:
            return
        profile = self._profile_manager.import_profile(path)
        if profile:
            QMessageBox.information(self, "Imported", f"Profile '{profile.name}' imported.")
        else:
            QMessageBox.warning(self, "Failed", "Import failed — check file format and logs.")

    # ── Smart mode panel bridges ────────────────────────────────────
    @pyqtSlot(object, object)
    def _panel_smart_update_ui(self, profile, rec) -> None:
        self._smart_panel.update_ui(profile, rec)

    @pyqtSlot(object, object)
    def _panel_smart_apply_and_disrupt(self, profile, rec) -> None:
        self._smart_panel.apply_and_disrupt(profile, rec)

    @pyqtSlot(object)
    def _panel_smart_apply_llm_result(self, result) -> None:
        self._smart_panel.apply_llm_result(result)

    def _on_module_toggled(self, module_key: str, checked: bool) -> None:
        """Enable/disable parameter widgets when a module checkbox is toggled."""
        widgets = self.module_param_widgets.get(module_key, [])
        for w in widgets:
            w.setEnabled(checked)

    def _sync_param_widget_states(self) -> None:
        """Sync all module parameter widgets enabled/disabled to checkbox state."""
        for key, cb in self.module_checks.items():
            widgets = self.module_param_widgets.get(key, [])
            checked = cb.isChecked()
            for w in widgets:
                w.setEnabled(checked)

    # Unified config application (presets, profiles, AI, voice all use this)
    def _apply_config(self, methods: list, params: dict,
                      description: str = "", switch_to_custom: bool = False) -> None:
        """Apply a disruption config to all UI controls.

        Used by presets, profiles, AI recommendations, and voice commands.
        """
        # Guard: module_checks may not exist yet during early init
        if not hasattr(self, 'module_checks') or not self.module_checks:
            return

        # Toggle module checkboxes to match preset methods
        for key, cb in self.module_checks.items():
            should_check = key in methods
            cb.blockSignals(True)
            cb.setChecked(should_check)
            cb.blockSignals(False)

        # Build mapping: slider param key → (parent module key, default value)
        _slider_defaults = {}
        for mdef in MODULE_DEFS:
            for _label, pkey, _lo, _hi, default in mdef["params"]:
                _slider_defaults[pkey] = (mdef["key"], default)

        # Set slider values from params; reset unchecked modules to defaults
        for key, slider in self.sliders.items():
            if key in params:
                val = int(params[key])
                val = max(slider.minimum(), min(slider.maximum(), val))
                slider.setValue(val)
                if key in self.slider_labels:
                    self.slider_labels[key].setText(str(val))
            elif key in _slider_defaults:
                parent_mod, default_val = _slider_defaults[key]
                if parent_mod not in methods:
                    slider.setValue(int(default_val))
                    if key in self.slider_labels:
                        self.slider_labels[key].setText(str(int(default_val)))

        # Direction checkboxes
        direction = params.get("direction", "both")
        self.dir_inbound.setChecked(direction in ("inbound", "both"))
        self.dir_outbound.setChecked(direction in ("outbound", "both"))

        # Extra checkboxes (tamper_checksum, throttle_drop, etc.)
        # Reset to False when preset doesn't specify them, so they don't bleed
        for key, cb in self.extra_checks.items():
            cb.setChecked(bool(params.get(key, False)))

        if switch_to_custom:
            idx = self.preset_combo.findText("Custom")
            if idx >= 0:
                self.preset_combo.blockSignals(True)
                self.preset_combo.setCurrentIndex(idx)
                self.preset_combo.blockSignals(False)
        if description:
            self.preset_desc.setText(description)

        # Enable/disable parameter widgets based on checkbox state
        self._sync_param_widget_states()

        # Force full UI repaint to ensure checkbox visuals sync
        self.update()

    def _apply_recommendation(self, rec) -> None:
        """Apply a DisruptionRecommendation to the manual controls."""
        self._apply_config(rec.methods, rec.params,
                           description=rec.description, switch_to_custom=True)

    # ── Presets ──────────────────────────────────────────────────────

    _last_applied_preset: str = ""  # dedup guard for triple-signal

    def _refresh_preset_dropdown(self) -> None:
        """Repopulate ``preset_combo`` from built-in + custom stores.

        v5.6.9: built-in presets keep their original order; a divider
        item separates them from user-authored custom presets sorted
        alphabetically. The divider is a non-selectable item — clicking
        it does nothing.

        Also re-publishes the merged ``{name: preset_dict}`` view as
        ``self._merged_presets`` so the existing handler code paths
        (``PRESETS.get(name, {})``) keep working when we substitute
        the read site with ``self._presets_lookup()``.
        """
        try:
            from app.core.preset_store import list_custom_presets
            customs = list_custom_presets()
        except Exception as exc:
            log_error(f"failed to list custom presets: {exc}")
            customs = []

        # Build the merged dict view first so handlers can read it.
        self._merged_presets = dict(PRESETS)
        for p in customs:
            if p.name in self._merged_presets:
                # Defensive: validate_preset already blocks reserved
                # names on save, but if a stale custom preset somehow
                # got in with the same name, the built-in wins.
                continue
            self._merged_presets[p.name] = {
                "description": p.description,
                "methods": list(p.methods),
                "params": dict(p.params),
            }

        # Now rebuild the dropdown.
        self.preset_combo.blockSignals(True)
        try:
            self.preset_combo.clear()
            for name in PRESETS.keys():
                self.preset_combo.addItem(name)
            custom_names = sorted(p.name for p in customs)
            if custom_names:
                self.preset_combo.insertSeparator(self.preset_combo.count())
                for name in custom_names:
                    self.preset_combo.addItem(name)
        finally:
            self.preset_combo.blockSignals(False)

    def _presets_lookup(self) -> Dict[str, Any]:
        """Return the merged built-in + custom preset dict.

        Existing handler code reads from ``PRESETS`` directly. To stay
        backward-compatible we keep ``PRESETS`` as the built-in source
        of truth and add this lookup that handlers can consult when
        they need to find a custom preset's definition. A future
        refactor can replace every ``PRESETS.get(name)`` callsite with
        ``self._presets_lookup().get(name)`` for full coverage.
        """
        return getattr(self, "_merged_presets", PRESETS)

    def _open_preset_editor(self) -> None:
        """Open the custom preset editor and refresh the dropdown on close."""
        try:
            from app.gui.dialogs.preset_editor_dialog import PresetEditorDialog
        except Exception as exc:
            log_error(f"failed to import preset editor: {exc}")
            QMessageBox.critical(
                self, "Preset Editor",
                f"Could not open the editor: {exc}"
            )
            return
        dialog = PresetEditorDialog(self)
        dialog.exec()
        # Editor may have added / renamed / deleted presets — re-sync.
        self._refresh_preset_dropdown()

    def _on_preset_index_changed(self, index: int) -> None:
        """Fires when the combo box index changes or user activates an item."""
        self._last_applied_preset = ""  # reset dedup so re-select works
        preset_name = self.preset_combo.itemText(index) if index >= 0 else ""
        self._on_preset_changed(preset_name)

    def _on_preset_changed(self, preset_name: str) -> None:
        if not preset_name:
            return
        # Dedup: all three signals may fire for same selection
        if preset_name == self._last_applied_preset:
            return
        self._last_applied_preset = preset_name

        # v5.6.9: lookup includes custom presets (built-in + user-authored)
        preset = self._presets_lookup().get(preset_name)
        if preset is None:
            log_info(f"[PRESET] Unknown preset: '{preset_name}'")
            return

        methods = preset.get("methods", [])
        params = preset.get("params", {})
        description = preset.get("description", "")
        self._apply_config(methods, params, description=description)


    # ── Status refresh ──────────────────────────────────────────────

    def _refresh_disruption_status(self) -> None:
        """Request one controller status snapshot outside the Qt thread."""
        controller = self.controller
        if controller is None:
            self._render_disruption_status({})
            return
        if self._status_poll_in_flight:
            return

        self._status_poll_generation += 1
        generation = self._status_poll_generation
        self._status_poll_in_flight = True

        def _fetch() -> None:
            try:
                status = controller.get_clumsy_status()
                disrupted = controller.get_disrupted_devices()
                self._status_snapshot_ready.emit(
                    generation,
                    status,
                    disrupted,
                )
            except Exception as exc:
                self._status_snapshot_failed.emit(
                    generation,
                    f"{type(exc).__name__}: {exc}",
                )

        threading.Thread(
            target=_fetch,
            daemon=True,
            name="DupeZClumsyStatusRefresh",
        ).start()

    @pyqtSlot(int, object, object)
    def _apply_status_snapshot(
        self,
        generation: int,
        status: object,
        disrupted: object,
    ) -> None:
        """Apply only the newest worker result on the Qt thread."""
        if generation != self._status_poll_generation:
            return
        self._status_poll_in_flight = False

        if not isinstance(status, dict):
            self._apply_status_snapshot_error(
                generation,
                "controller returned non-dict engine status",
            )
            return

        if not isinstance(disrupted, (list, tuple, set, frozenset)):
            self._apply_status_snapshot_error(
                generation,
                "controller returned invalid disrupted-device state",
            )
            return
        snapshot = frozenset(
            ip for ip in disrupted if isinstance(ip, str) and ip
        )

        self._clumsy_status_snapshot = dict(status)
        self._disrupted_devices_snapshot = snapshot
        self._render_disruption_status(self._clumsy_status_snapshot)
        self._refresh_device_table_status()

    @pyqtSlot(int, str)
    def _apply_status_snapshot_error(
        self,
        generation: int,
        message: str,
    ) -> None:
        """Release the in-flight guard while preserving last-known devices."""
        if generation != self._status_poll_generation:
            return
        self._status_poll_in_flight = False
        log_error(f"Disruption status refresh error: {message}")
        self.clumsy_status_label.setText(f"Engine: Error - {message}")
        self.clumsy_status_label.setStyleSheet(
            "color: #f6a297; font-size: 11px; padding: 4px;"
        )

    def _render_disruption_status(self, status: Dict[str, Any]) -> None:
        """Render a previously fetched engine status snapshot."""
        _qss = lambda c, bold=False: f"color: {c}; font-size: 11px; padding: 4px;{' font-weight: bold;' if bold else ''}"
        try:
            admin, exe, dll = (status.get(k, False)
                               for k in ("is_admin", "clumsy_exe_exists", "windivert_dll_exists"))
            if admin and exe and dll:
                count = status.get("disrupted_devices_count", 0)
                if count > 0:
                    self.clumsy_status_label.setText(f"Engine: ACTIVE | {count} disruption(s)")
                    self.clumsy_status_label.setStyleSheet(_qss("#f6a297", bold=True))
                else:
                    self.clumsy_status_label.setText("Engine: Ready")
                    self.clumsy_status_label.setStyleSheet(_qss("#b9d59a"))
            else:
                checks = [("no admin", admin), ("clumsy.exe missing", exe), ("WinDivert.dll missing", dll)]
                issues = [msg for msg, ok in checks if not ok]
                self.clumsy_status_label.setText(f"Engine: UNAVAILABLE ({', '.join(issues)})")
                self.clumsy_status_label.setStyleSheet(_qss("#f6a297"))
        except Exception as e:
            self.clumsy_status_label.setText(f"Engine: Error — {e}")


    def _refresh_device_table_status(self) -> None:
        """Render disruption state from the last completed worker snapshot."""
        disrupted = self._disrupted_devices_snapshot
        for row in range(self.device_table.rowCount()):
            ip_item = self.device_table.item(row, 1)
            status_item = self.device_table.item(row, 5)
            if ip_item and status_item:
                ip = ip_item.data(Qt.ItemDataRole.UserRole) or ip_item.text()
                if ip in disrupted:
                    deadline = (
                        self.controller.get_operation_deadline_status(ip)
                        if hasattr(
                            self.controller,
                            "get_operation_deadline_status",
                        )
                        else {}
                    )
                    remaining = deadline.get("remaining_seconds")
                    if remaining is not None:
                        mins, secs = divmod(int(remaining), 60)
                        text = f"ACTIVE · {mins}:{secs:02d} LEFT"
                        status_item.setToolTip(
                            "Automatic safety stop is armed"
                        )
                    else:
                        text = "ACTIVE · NO DEADLINE"
                        status_item.setToolTip(
                            "Warning: no automatic safety stop is visible"
                        )
                    color = "#f6a297"
                else:
                    text, color = "ONLINE", "#b9d59a"
                    status_item.setToolTip("")
                status_item.setText(text)
                status_item.setForeground(QColor(color))

    def _update_session_timers(self) -> None:
        for row in range(self.device_table.rowCount()):
            ip_item = self.device_table.item(row, 1)  # IP col
            if ip_item:
                ip = ip_item.data(Qt.ItemDataRole.UserRole) or ip_item.text()
                session_item = self.device_table.item(row, 6)  # Session col
                if session_item:
                    if ip in self._disruption_timers:
                        elapsed = int(time.time() - self._disruption_timers[ip])
                        mins = elapsed // 60
                        secs = elapsed % 60
                        session_item.setText(f"{mins}:{secs:02d}")
                    else:
                        session_item.setText("—")

    # ---- Panel bridge methods (thread-safe _invoke_main targets) ----
    # These are called by extracted panels via _invoke_main to marshal
    # background-thread callbacks onto the Qt main thread.

    @pyqtSlot(object)
    def _panel_voice_init_done(self, ok) -> None:
        self._voice_panel.voice_init_done(ok)

    @pyqtSlot(object)
    def _panel_voice_listening_changed(self, listening) -> None:
        self._voice_panel.update_listen_btn(listening)

    @pyqtSlot(object)
    def _panel_voice_apply_command(self, config) -> None:
        self._voice_panel.apply_command(config)

    @pyqtSlot(object)
    def _panel_voice_set_status(self, msg) -> None:
        self._voice_panel.set_status(msg)

    @pyqtSlot(object)
    def _panel_gpc_set_device_label(self, msg) -> None:
        self._gpc_panel.set_device_label(msg)

    # ---- REMOVED: Old inline panel methods ----
    # _build_stats_panel, _refresh_stats_panel, _format_count,
    # _build_voice_panel and voice handlers,
    # _build_gpc_panel and GPC handlers
    # have been extracted to app/gui/panels/

    # ── Widget factory helpers ────────────────────────────────────────

    def _card(self, title: str) -> QGroupBox:
        """Create the body of a card with a separate visible header."""
        box = QGroupBox()
        box.setAccessibleName(title.title())
        box.setStyleSheet(self._CARD_QSS + "QGroupBox { margin-top: 0px; padding: 10px; }")
        return box

    def _make_btn(self, text: str, color: str, bg: str, h: int = 30,
                  w: int = 0, tip: str = "", enabled: bool = True) -> QPushButton:
        """Factory: create a styled button with cursor, height, optional tooltip."""
        btn = QPushButton(text)
        btn.setStyleSheet(self._btn_style(color, bg))
        btn.setFixedHeight(h)
        if w:
            btn.setFixedWidth(w)
        btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        if tip:
            btn.setToolTip(tip)
        if not enabled:
            btn.setEnabled(False)
        return btn

    @staticmethod
    def _voice_status_qss(color: str) -> str:
        """QSS for the voice status label with a given accent color."""
        return (f"color: {color}; font-size: 10px; padding: 2px; "
                f"background: #151813; border: 1px solid {color}; border-radius: 3px;")

    def _lbl(self, text: str, color: str = "#bbbdaf", size: int = 10,
             bold: bool = False, italic: bool = False, w: int = 0) -> QLabel:
        """Factory: create a styled QLabel."""
        lbl = QLabel(text)
        parts = [f"color: {color}", f"font-size: {size}px"]
        if bold: parts.append("font-weight: bold")
        if italic: parts.append("font-style: italic")
        lbl.setStyleSheet("; ".join(parts) + ";")
        if w: lbl.setFixedWidth(w)
        return lbl

    def _progress_bar(self, fmt: str, h: int, color1: str, color2: str) -> QProgressBar:
        """Factory: create a styled progress bar."""
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setFormat(fmt)
        bar.setFixedHeight(h)
        bar.setStyleSheet(f"""
            QProgressBar {{
                background: rgba(28,32,25,0.5); border: 1px solid rgba(65,70,56,0.4);
                border-radius: 4px; font-size: 9px; color: #bbbdaf;
                text-align: center; font-weight: 600;
            }}
            QProgressBar::chunk {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {color1}, stop:1 {color2});
                border-radius: 3px;
            }}
        """)
        return bar

    @staticmethod
    def _btn_style(color: str, bg: str) -> str:
        return f"""
            QPushButton {{
                background: {bg};
                color: {color};
                border: 1px solid {color};
                border-radius: 4px;
                font-weight: 600;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background: {color};
                color: #151813;
            }}
            QPushButton:pressed {{
                background: {color};
                color: #151813;
                border-color: #c9c4a8;
            }}
            QPushButton:focus {{ border-color: #f4f1e5; }}
            QPushButton:disabled {{
                background: rgba(28,32,25,0.4);
                color: #929782;
                border: 1px solid rgba(65,70,56,0.3);
            }}
        """
