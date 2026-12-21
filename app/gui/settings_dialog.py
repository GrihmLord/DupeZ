# app/gui/settings_dialog.py
"""Application settings dialog with tabbed UI for all DupeZ configuration."""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTabWidget,
                              QWidget, QLabel, QSpinBox, QDoubleSpinBox,
                              QCheckBox, QComboBox, QLineEdit,
                              QPushButton, QGroupBox, QFormLayout,
                              QTextEdit, QSlider, QMessageBox, QScrollArea,
                              QFrame, QStyle, QStyleOptionButton)
from PyQt6.QtCore import QEvent, QObject, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QKeyEvent
from app.gui.responsive_grid import ResponsiveGrid
from app.gui.scroll_controls import ScrollControlGuard
from app.gui.window_placement import fit_dialog_to_screen
from app.logs.logger import log_info, log_error
from app.core.state import AppSettings

__all__ = ["SETTINGS_STYLE", "SettingsDialog"]

# Keep colors in the active application theme; these rules only shape the dialog.
SETTINGS_STYLE = """
SettingsDialog { font-size: 13px; }
QTabWidget::pane { border-radius: 3px; }
QTabBar::tab { padding: 11px 16px; font-size: 12px; font-weight: 500; }
QGroupBox { margin-top: 20px; padding: 22px 16px 16px; border-radius: 3px; font-weight: 600; }
QGroupBox::title { left: 16px; padding: 0 5px; }
QLabel#dialog_title { font-size: 24px; font-weight: 600; }
QLabel#dialog_subtitle, QLabel#theme_info { font-size: 13px; }
QLabel#speed_value { font-family: 'JetBrains Mono', Consolas, monospace; font-weight: 600; min-width: 32px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { border-radius: 3px; padding: 7px 10px; min-height: 24px; font-size: 13px; }
QSpinBox, QDoubleSpinBox { padding-right: 28px; }
QCheckBox { spacing: 9px; min-height: 26px; }
QTextEdit { border-radius: 3px; padding: 10px; font-family: 'JetBrains Mono', Consolas, monospace; font-size: 13px; }
QPushButton { border-radius: 3px; padding: 9px 16px; min-height: 20px; font-size: 13px; }
QPushButton#save_btn { font-weight: 600; min-width: 116px; }
QPushButton#cancel_btn { min-width: 82px; }
QPushButton#quick_theme_btn { min-width: 72px; }
QFrame#separator { max-height: 1px; }
QScrollArea { border: none; background: transparent; }
"""


class _CheckBoxCaption(QObject):
    """Wrap a native check box caption without replacing its focus or click target."""

    def __init__(self, button: QCheckBox) -> None:
        super().__init__(button)
        self._caption = button.text()
        # Allow long captions to shrink, but give the form a useful minimum
        # field width so it moves the label above the field when necessary.
        button.setMinimumWidth(min(160, button.sizeHint().width()))
        button.installEventFilter(self)

    def eventFilter(self, button, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            option = QStyleOptionButton()
            button.initStyleOption(option)
            area = button.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, button)
            metrics = button.fontMetrics()
            # Measure the original caption each time so widening restores it.
            lines = [""]
            for word in self._caption.split():
                line = (lines[-1] + " " + word).strip()
                if lines[-1] and metrics.horizontalAdvance(line) > area.width() - 2:
                    lines.append(word)
                else:
                    lines[-1] = line
            text = "\n".join(lines)
            if button.text() != text:
                button.setText(text)
        return False


class SettingsDialog(QDialog):
    """Theme-aware settings with readable, scrollable configuration pages."""

    settings_changed = pyqtSignal(dict)

    def __init__(
        self,
        current_settings: AppSettings,
        parent=None,
        *,
        controller=None,
    ) -> None:
        super().__init__(parent)
        self.current_settings = current_settings
        self.new_settings = current_settings
        self.controller = controller
        self._opening_appearance = self._appearance()
        opening_theme = self._opening_appearance[0]
        self._theme_before_rainbow = "dark" if opening_theme == "rainbow" else opening_theme

        self.setWindowTitle("DupeZ Settings")
        self.setModal(True)
        self.resize(860, 680)
        self.setAccessibleName("DupeZ settings")
        self.setStyleSheet(SETTINGS_STYLE)

        self._build_ui()
        # Enter on an editor must not trigger the first available dialog action.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._load_settings()
        self.update_theme_info()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        fit_dialog_to_screen(self, QSize(360, 400))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Switch navigation before the tab bar crops labels behind scroll arrows.
        bar = self.tab_widget.tabBar()
        compact = self.width() < bar.sizeHint().width() + 48
        navigation_focused = bar.hasFocus() or self.category_combo.hasFocus()
        self.category_combo.setVisible(compact)
        bar.setVisible(not compact)
        if navigation_focused:
            (self.category_combo if compact else bar).setFocus()
        if self.width() < 360:
            self.layout().setContentsMargins(6, 10, 6, 10)
        elif compact:
            self.layout().setContentsMargins(12, 12, 12, 12)
        else:
            self.layout().setContentsMargins(24, 22, 24, 22)
        self.layout().setSpacing(8 if compact else 16)

        # Keep Reset and Cancel together unless even that pair would clip.
        room = self.rect().marginsRemoved(self.layout().contentsMargins()).width()
        gap = self._actions.spacing()
        pair = self.reset_btn.sizeHint().width() + self.cancel_btn.sizeHint().width() + gap
        row = pair + self.save_btn.sizeHint().width() + gap
        direction = QHBoxLayout.Direction
        self._secondary.setDirection(direction.TopToBottom if room < pair else direction.LeftToRight)
        self._actions.setDirection(direction.TopToBottom if room < row else direction.LeftToRight)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            button = self.focusWidget()
            if isinstance(button, QPushButton) and not event.isAutoRepeat():
                button.click()
            return
        super().keyPressEvent(event)

    # UI Construction
    def _build_ui(self) -> None:
        root = QVBoxLayout()
        root.setSpacing(16)
        root.setContentsMargins(24, 22, 24, 22)

        # Header
        header = QVBoxLayout()
        header.setSpacing(4)
        title = QLabel("Settings")
        title.setObjectName("dialog_title")
        header.addWidget(title)
        subtitle = QLabel("Preferences, appearance, and keyboard controls.")
        subtitle.setObjectName("dialog_subtitle")
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)
        header.addWidget(subtitle)
        root.addLayout(header)

        # Separator
        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFrameShape(QFrame.Shape.HLine)
        root.addWidget(sep)

        # Tab widget
        self.category_combo = QComboBox()
        self.category_combo.setAccessibleName("Settings category")
        self.category_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.category_combo.installEventFilter(ScrollControlGuard(self))
        self.category_combo.hide()
        root.addWidget(self.category_combo)
        self.tab_widget = QTabWidget()
        self.tab_widget.setAccessibleName("Settings categories")
        self.tab_widget.setUsesScrollButtons(True)
        self.tab_widget.setElideMode(Qt.TextElideMode.ElideNone)
        for page, label in (
            (self._tab_general(), "General"),
            (self._tab_network(), "Network"),
            (self._tab_smart(), "Smart Mode"),
            (self._tab_interface(), "Interface"),
            (self._tab_hotkeys(), "Hotkeys"),
            (self._tab_advanced(), "Advanced"),
        ):
            self.tab_widget.addTab(self._scrollable_page(page), label)
            self.category_combo.addItem(label)
        self.category_combo.currentIndexChanged.connect(self.tab_widget.setCurrentIndex)
        self.tab_widget.currentChanged.connect(self.category_combo.setCurrentIndex)
        root.addWidget(self.tab_widget, 1)

        # Bottom buttons
        self._actions = QHBoxLayout()
        self._actions.setSpacing(10)

        self.save_btn = QPushButton("&Save changes")
        self.save_btn.setObjectName("save_btn")
        self.save_btn.setProperty("role", "primary")
        self.save_btn.setAccessibleName("Save settings changes")
        self.save_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.save_btn.clicked.connect(self.save_settings)

        self.cancel_btn = QPushButton("&Cancel")
        self.cancel_btn.setObjectName("cancel_btn")
        self.cancel_btn.setAccessibleName("Cancel settings changes")
        self.cancel_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.cancel_btn.clicked.connect(self.reject)

        self.reset_btn = QPushButton("&Reset defaults")
        self.reset_btn.setObjectName("reset_btn")
        self.reset_btn.setAccessibleName("Reset settings to defaults")
        self.reset_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.reset_btn.clicked.connect(self.reset_to_defaults)

        self._secondary = QHBoxLayout()
        self._secondary.addWidget(self.reset_btn)
        self._secondary.addStretch()
        self._secondary.addWidget(self.cancel_btn)
        self._actions.addLayout(self._secondary)
        self._actions.addWidget(self.save_btn)
        root.addLayout(self._actions)

        self.setLayout(root)
        for form in self.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            # Group boxes already provide a horizontal inset. A second inset
            # here leaves too little room for long values on a small display.
            margins = form.contentsMargins()
            form.setContentsMargins(0, margins.top(), 0, margins.bottom())
            form.setHorizontalSpacing(10)
            form.setVerticalSpacing(12)
            for row in range(form.rowCount()):
                label_item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                field_item = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
                label = label_item.widget() if label_item else None
                field = field_item.widget() if field_item else None
                if isinstance(label, QLabel) and field is not None:
                    label.setBuddy(field)
                    if not field.accessibleName():
                        field.setAccessibleName(label.text().rstrip(":"))

    @staticmethod
    def _scrollable_page(page: QWidget) -> QScrollArea:
        """Keep every settings page reachable at small window sizes."""
        if isinstance(page, QScrollArea):
            scroll = page
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
        # setWidget enables autofill by default, which would paint the platform's
        # light window color behind a dark dialog instead of inheriting it.
        scroll.viewport().setAutoFillBackground(False)
        if scroll.widget() is not None:
            scroll.widget().setAutoFillBackground(False)
            for button in scroll.widget().findChildren(QCheckBox):
                _CheckBoxCaption(button)
        scroll.viewport().installEventFilter(ScrollControlGuard(scroll))
        return scroll

    # --- General Tab ---
    def _tab_general(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout()
        lay.setSpacing(12)
        lay.setContentsMargins(4, 4, 4, 4)

        g = QGroupBox("Auto-Scan")
        fl = QFormLayout()
        fl.setVerticalSpacing(10)
        fl.setContentsMargins(10, 8, 10, 8)
        self.auto_scan_checkbox = QCheckBox("Enable automatic scanning")
        fl.addRow("Auto-Scan:", self.auto_scan_checkbox)

        self.scan_interval_spinbox = QSpinBox()
        self.scan_interval_spinbox.setRange(30, 3600)
        self.scan_interval_spinbox.setSuffix(" sec")
        fl.addRow("Interval:", self.scan_interval_spinbox)

        self.max_devices_spinbox = QSpinBox()
        self.max_devices_spinbox.setRange(10, 500)
        self.max_devices_spinbox.setSuffix(" devices")
        fl.addRow("Max Devices:", self.max_devices_spinbox)
        g.setLayout(fl)
        lay.addWidget(g)

        g2 = QGroupBox("Logging")
        fl2 = QFormLayout()
        fl2.setVerticalSpacing(10)
        fl2.setContentsMargins(10, 8, 10, 8)
        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        fl2.addRow("Log Level:", self.log_level_combo)
        g2.setLayout(fl2)
        lay.addWidget(g2)

        lay.addStretch()
        w.setLayout(lay)
        return w

    # --- Network Tab ---
    def _tab_network(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout()
        lay.setSpacing(12)
        lay.setContentsMargins(4, 4, 4, 4)

        g = QGroupBox("Scanning")
        fl = QFormLayout()
        fl.setVerticalSpacing(10)
        fl.setContentsMargins(10, 8, 10, 8)

        self.ping_timeout_spinbox = QSpinBox()
        self.ping_timeout_spinbox.setRange(1, 10)
        self.ping_timeout_spinbox.setSuffix(" sec")
        fl.addRow("Ping Timeout:", self.ping_timeout_spinbox)

        self.max_threads_spinbox = QSpinBox()
        self.max_threads_spinbox.setRange(5, 50)
        self.max_threads_spinbox.setSuffix(" threads")
        fl.addRow("Threads:", self.max_threads_spinbox)

        self.quick_scan_checkbox = QCheckBox("Fast ARP-only mode")
        fl.addRow("Quick Scan:", self.quick_scan_checkbox)
        g.setLayout(fl)
        lay.addWidget(g)

        lay.addStretch()
        w.setLayout(lay)
        return w

    # --- Smart Mode Tab ---
    def _tab_smart(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        w = QWidget()
        lay = QVBoxLayout()
        lay.setSpacing(12)
        lay.setContentsMargins(4, 4, 4, 4)

        g1 = QGroupBox("Smart Mode")
        fl1 = QFormLayout()
        fl1.setVerticalSpacing(10)
        fl1.setContentsMargins(10, 8, 10, 8)
        self.smart_mode_checkbox = QCheckBox("Enable traffic analysis")
        fl1.addRow("Smart Mode:", self.smart_mode_checkbox)
        self.auto_block_checkbox = QCheckBox("Auto-block suspicious devices")
        fl1.addRow("Auto-Block:", self.auto_block_checkbox)
        g1.setLayout(fl1)
        lay.addWidget(g1)

        g2 = QGroupBox("Thresholds")
        fl2 = QFormLayout()
        fl2.setVerticalSpacing(10)
        fl2.setContentsMargins(10, 8, 10, 8)
        self.high_traffic_threshold = QSpinBox()
        self.high_traffic_threshold.setRange(100, 10000)
        self.high_traffic_threshold.setSuffix(" KB/s")
        fl2.addRow("High Traffic:", self.high_traffic_threshold)

        self.connection_limit = QSpinBox()
        self.connection_limit.setRange(10, 1000)
        self.connection_limit.setSuffix(" conn")
        fl2.addRow("Connection Limit:", self.connection_limit)

        self.suspicious_activity_threshold = QSpinBox()
        self.suspicious_activity_threshold.setRange(5, 100)
        self.suspicious_activity_threshold.setSuffix(" events/min")
        fl2.addRow("Suspicious Activity:", self.suspicious_activity_threshold)
        g2.setLayout(fl2)
        lay.addWidget(g2)

        g3 = QGroupBox("Blocking")
        fl3 = QFormLayout()
        fl3.setVerticalSpacing(10)
        fl3.setContentsMargins(10, 8, 10, 8)
        self.block_duration_spinbox = QSpinBox()
        self.block_duration_spinbox.setRange(1, 1440)
        self.block_duration_spinbox.setSuffix(" min")
        fl3.addRow("Block Duration:", self.block_duration_spinbox)

        self.whitelist_edit = QTextEdit()
        self.whitelist_edit.setAcceptRichText(False)
        self.whitelist_edit.setMaximumHeight(70)
        self.whitelist_edit.setPlaceholderText("One IP per line")
        fl3.addRow("Whitelist:", self.whitelist_edit)
        g3.setLayout(fl3)
        lay.addWidget(g3)

        g4 = QGroupBox("Active Operation Safety")
        fl4 = QFormLayout()
        fl4.setVerticalSpacing(10)
        fl4.setContentsMargins(10, 8, 10, 8)

        self.safety_dry_run_checkbox = QCheckBox(
            "Validate and audit without changing network traffic"
        )
        fl4.addRow("Dry Run:", self.safety_dry_run_checkbox)

        self.max_operation_seconds_spinbox = QSpinBox()
        self.max_operation_seconds_spinbox.setRange(1, 3600)
        self.max_operation_seconds_spinbox.setSuffix(" sec")
        self.max_operation_seconds_spinbox.setToolTip(
            "Hard auto-stop deadline applied to every active operation"
        )
        fl4.addRow("Maximum Duration:", self.max_operation_seconds_spinbox)

        self.allowed_target_cidrs_edit = QTextEdit()
        self.allowed_target_cidrs_edit.setAcceptRichText(False)
        self.allowed_target_cidrs_edit.setMaximumHeight(85)
        self.allowed_target_cidrs_edit.setPlaceholderText(
            "One owned local CIDR per line, e.g. 192.168.1.0/24"
        )
        fl4.addRow("Allowed CIDRs:", self.allowed_target_cidrs_edit)

        g4.setLayout(fl4)
        lay.addWidget(g4)

        g5 = QGroupBox("Automatic Kill Switch")
        self.kill_switch_group = g5
        g5.setAccessibleName("Automatic Kill Switch settings")
        g5.setAccessibleDescription(
            "Configure automatic safety triggers. The manual panic stop is always available."
        )
        fl5 = QFormLayout()
        fl5.setVerticalSpacing(10)
        fl5.setContentsMargins(10, 8, 10, 8)

        self.kill_switch_enabled_checkbox = QCheckBox(
            "Enable automatic safety triggers"
        )
        self.kill_switch_enabled_checkbox.setAccessibleName(
            "Enable Automatic Kill Switch"
        )
        fl5.addRow("Automation:", self.kill_switch_enabled_checkbox)

        self.kill_switch_process_watch_checkbox = QCheckBox(
            "Watch for anti-cheat processes"
        )
        self.kill_switch_process_watch_checkbox.setAccessibleName(
            "Enable process watch trigger"
        )
        fl5.addRow("Process Watch:", self.kill_switch_process_watch_checkbox)

        self.kill_switch_process_names_edit = QTextEdit()
        self.kill_switch_process_names_edit.setAcceptRichText(False)
        self.kill_switch_process_names_edit.setMaximumHeight(85)
        self.kill_switch_process_names_edit.setPlaceholderText(
            "Optional process basenames, one per line; built-in list used when empty"
        )
        self.kill_switch_process_names_edit.setAccessibleName(
            "Custom process basenames"
        )
        self.kill_switch_process_names_edit.setAccessibleDescription(
            "Optional executable basenames to watch, one per line"
        )
        fl5.addRow("Custom Processes:", self.kill_switch_process_names_edit)

        self.kill_switch_risk_threshold_spinbox = QSpinBox()
        self.kill_switch_risk_threshold_spinbox.setRange(1, 100)
        self.kill_switch_risk_threshold_spinbox.setSuffix(" / 100")
        self.kill_switch_risk_threshold_spinbox.setAccessibleName(
            "Risk score trigger threshold"
        )
        fl5.addRow("Risk Threshold:", self.kill_switch_risk_threshold_spinbox)

        self.kill_switch_packet_drop_ceiling_spinbox = QSpinBox()
        self.kill_switch_packet_drop_ceiling_spinbox.setRange(1, 10_000_000)
        self.kill_switch_packet_drop_ceiling_spinbox.setSuffix(" packets/sec")
        self.kill_switch_packet_drop_ceiling_spinbox.setAccessibleName(
            "Packet drop rate ceiling"
        )
        fl5.addRow(
            "Packet Drop Ceiling:",
            self.kill_switch_packet_drop_ceiling_spinbox,
        )

        self.kill_switch_packet_sustain_spinbox = QDoubleSpinBox()
        self.kill_switch_packet_sustain_spinbox.setRange(0.05, 60.0)
        self.kill_switch_packet_sustain_spinbox.setDecimals(2)
        self.kill_switch_packet_sustain_spinbox.setSingleStep(0.25)
        self.kill_switch_packet_sustain_spinbox.setSuffix(" sec")
        self.kill_switch_packet_sustain_spinbox.setAccessibleName(
            "Packet drop sustain duration"
        )
        fl5.addRow("Sustain Duration:", self.kill_switch_packet_sustain_spinbox)

        self.kill_switch_poll_interval_spinbox = QDoubleSpinBox()
        self.kill_switch_poll_interval_spinbox.setRange(0.05, 60.0)
        self.kill_switch_poll_interval_spinbox.setDecimals(2)
        self.kill_switch_poll_interval_spinbox.setSuffix(" sec")
        self.kill_switch_poll_interval_spinbox.setAccessibleName(
            "Automatic trigger poll interval"
        )
        fl5.addRow("Poll Interval:", self.kill_switch_poll_interval_spinbox)

        self.kill_switch_cooldown_spinbox = QDoubleSpinBox()
        self.kill_switch_cooldown_spinbox.setRange(0.0, 3600.0)
        self.kill_switch_cooldown_spinbox.setDecimals(1)
        self.kill_switch_cooldown_spinbox.setSuffix(" sec")
        self.kill_switch_cooldown_spinbox.setAccessibleName(
            "Automatic trigger cooldown"
        )
        fl5.addRow("Cooldown:", self.kill_switch_cooldown_spinbox)

        g5.setLayout(fl5)
        lay.addWidget(g5)

        lay.addStretch()
        w.setLayout(lay)
        scroll.setWidget(w)
        return scroll

    # --- Interface Tab ---
    def _tab_interface(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        w = QWidget()
        lay = QVBoxLayout()
        lay.setSpacing(12)
        lay.setContentsMargins(4, 4, 4, 4)

        # Theme selection
        g1 = QGroupBox("Theme")
        t_lay = QVBoxLayout()

        row = QHBoxLayout()
        self.theme_combo = QComboBox()
        available = self._tm().get_available_themes()
        themes = [name for name in ("dark", "light", "hacker", "rainbow") if name in available]
        self.theme_combo.addItems(themes)
        self.theme_combo.currentTextChanged.connect(self.apply_theme)
        theme_label = QLabel("&Theme:")
        theme_label.setBuddy(self.theme_combo)
        row.addWidget(theme_label)
        row.addWidget(self.theme_combo, 1)
        t_lay.addLayout(row)
        hint = QLabel("Preview a theme here. Save changes to use it next time.")
        hint.setWordWrap(True)
        t_lay.addWidget(hint)

        # Keep the selected preference visible without relying on theme colors.
        self._theme_buttons = {}
        for name in themes:
            btn = QPushButton(name.title())
            btn.setObjectName("quick_theme_btn")
            btn.setAccessibleName(name.title())
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda checked, n=name: self.apply_theme(n))
            self._theme_buttons[name] = btn
            setattr(self, f"{name.lower()}_theme_btn", btn)
        t_lay.addWidget(ResponsiveGrid(list(self._theme_buttons.values()), (len(themes), 2)))

        g1.setLayout(t_lay)
        lay.addWidget(g1)

        # Rainbow controls
        g2 = QGroupBox("Rainbow Mode")
        r_lay = QVBoxLayout()

        speed_row = QHBoxLayout()
        self.rainbow_speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.rainbow_speed_slider.setAccessibleName("Rainbow animation speed in tenths")
        self.rainbow_speed_slider.setRange(1, 100)
        self.rainbow_speed_slider.setValue(20)
        self.rainbow_speed_slider.valueChanged.connect(self.on_rainbow_speed_changed)
        speed_caption = QLabel("&Animation speed:")
        speed_caption.setBuddy(self.rainbow_speed_slider)
        speed_row.addWidget(speed_caption)
        speed_row.addWidget(self.rainbow_speed_slider, 1)

        self.speed_label = QLabel()
        self.speed_label.setObjectName("speed_value")
        speed_row.addWidget(self.speed_label)
        self._update_rainbow_speed_label(self.rainbow_speed_slider.value() / 10)
        r_lay.addLayout(speed_row)

        rainbow_buttons = []
        for attr, text, handler in [
            ("start_rainbow_btn", "Start Rainbow", self.start_rainbow_mode),
            ("stop_rainbow_btn", "Stop Rainbow", self.stop_rainbow_mode),
        ]:
            btn = QPushButton(text)
            btn.setObjectName(attr)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(handler)
            setattr(self, attr, btn)
            rainbow_buttons.append(btn)
        r_lay.addWidget(ResponsiveGrid(rainbow_buttons, (2,), spacing=8))

        self.theme_info_label = QLabel("Current Theme: Dark")
        self.theme_info_label.setObjectName("theme_info")
        r_lay.addWidget(self.theme_info_label)

        g2.setLayout(r_lay)
        lay.addWidget(g2)

        # Display settings
        g3 = QGroupBox("Display")
        fl3 = QFormLayout()
        fl3.setVerticalSpacing(10)
        fl3.setContentsMargins(10, 8, 10, 8)

        for attr, label, row_label in [
            ("auto_refresh_checkbox", "Auto-refresh device list", "Auto-Refresh:"),
            ("show_device_icons_checkbox", "Show device type icons", "Device Icons:"),
            ("show_status_indicators_checkbox", "Show status indicators", "Status Indicators:"),
            ("compact_view_checkbox", "Use shorter table rows", "Compact View:"),
        ]:
            cb = QCheckBox(label); setattr(self, attr, cb); fl3.addRow(row_label, cb)

        self.refresh_interval_spinbox = QSpinBox()
        self.refresh_interval_spinbox.setRange(10, 300)
        self.refresh_interval_spinbox.setSuffix(" sec")
        fl3.addRow("Refresh Interval:", self.refresh_interval_spinbox)
        g3.setLayout(fl3)
        lay.addWidget(g3)

        lay.addWidget(self._map_settings_group())

        # Notifications
        g4 = QGroupBox("Notifications")
        fl4 = QFormLayout()
        fl4.setVerticalSpacing(10)
        fl4.setContentsMargins(10, 8, 10, 8)
        for attr, label, row_label in [
            ("show_notifications_checkbox", "Desktop notifications", "Notifications:"),
            ("sound_alerts_checkbox", "Sound alerts", "Sound:"),
        ]:
            cb = QCheckBox(label)
            setattr(self, attr, cb)
            fl4.addRow(row_label, cb)
        g4.setLayout(fl4)
        lay.addWidget(g4)

        lay.addStretch()
        w.setLayout(lay)
        scroll.setWidget(w)
        guard = ScrollControlGuard(scroll)
        for control in w.findChildren((QComboBox, QSlider, QSpinBox)):
            control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            control.installEventFilter(guard)
        return scroll

    def _map_settings_group(self) -> QGroupBox:
        """Only offer renderer changes where the browser runtime is packaged."""
        if getattr(sys, "frozen", False):
            self.map_renderer_combo = None
            group = QGroupBox("Map access")
            info = QLabel(
                "Manual browser URL available on the Map tab. Copy the address into your "
                "usual browser. This build does not include an embedded browser."
            )
            info.setWordWrap(True)
            QVBoxLayout(group).addWidget(info)
            return group

        g_map = QGroupBox("Map Renderer")
        fl_map = QFormLayout()
        fl_map.setVerticalSpacing(10)
        fl_map.setContentsMargins(10, 8, 10, 8)

        self.map_renderer_combo = QComboBox()
        # Values match DUPEZ_MAP_RENDERER env var expectations
        self.map_renderer_combo.addItems(["auto", "gpu", "software"])
        fl_map.addRow("Renderer:", self.map_renderer_combo)

        _renderer_desc = QLabel(
            "auto = use hardware only after a successful probe · "
            "gpu = force hardware · software = CPU only")
        _renderer_desc.setWordWrap(True)
        _renderer_desc.setProperty("role", "muted")
        _renderer_desc.setStyleSheet("font-size: 12px;")
        fl_map.addRow("", _renderer_desc)

        import os as _os
        _cur_tier = _os.environ.get("DUPEZ_MAP_RENDERER_TIER", "tier3_cpu")
        _tier_names = {
            "tier1_hw": "GPU hardware raster",
            "tier3_cpu": "CPU raster (no GPU)",
        }
        self._map_tier_label = QLabel(
            f"Current session: {_tier_names.get(_cur_tier, _cur_tier)}")
        self._map_tier_label.setObjectName("map_tier_info")
        self._map_tier_label.setWordWrap(True)
        self._map_tier_label.setProperty("role", "muted")
        self._map_tier_label.setStyleSheet("font-size: 12px;")
        fl_map.addRow("Active:", self._map_tier_label)

        self._map_restart_label = QLabel(
            "Changing this will prompt a restart.")
        self._map_restart_label.setProperty("role", "muted")
        self._map_restart_label.setStyleSheet("font-size: 12px;")
        self._map_restart_label.setWordWrap(True)
        fl_map.addRow("", self._map_restart_label)

        g_map.setLayout(fl_map)
        return g_map

    # --- Hotkeys Tab ---
    def _tab_hotkeys(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(14)

        self.hotkeys_group = QGroupBox("Global operation hotkeys")
        self.hotkeys_group.setAccessibleName("Global operation hotkey settings")
        form = QFormLayout(self.hotkeys_group)
        form.setVerticalSpacing(10)
        self.disruption_hotkeys_enabled_checkbox = QCheckBox(
            "Enable global Stop All and Panic Stop hotkeys"
        )
        self.disruption_hotkeys_enabled_checkbox.setAccessibleName(
            "Enable global operation hotkeys"
        )
        self.disruption_hotkeys_enabled_checkbox.setAccessibleDescription(
            "Opt in to global operation shortcuts, including while DupeZ is in the tray."
        )
        form.addRow(self.disruption_hotkeys_enabled_checkbox)
        self.disruption_start_hotkey_enabled_checkbox = QCheckBox(
            "Also enable the global Start hotkey"
        )
        self.disruption_start_hotkey_enabled_checkbox.setAccessibleName(
            "Enable global Start hotkey"
        )
        self.disruption_start_hotkey_enabled_checkbox.setAccessibleDescription(
            "Requires global operation hotkeys to be enabled. Uses the currently "
            "selected target and the same validation as the Start button."
        )
        form.addRow(self.disruption_start_hotkey_enabled_checkbox)

        for action, label in (
            ("start", "Start selected operation:"),
            ("stop", "Stop All:"),
            ("panic", "Panic Stop:"),
        ):
            edit = QLineEdit()
            edit.setAccessibleName(label.rstrip(":"))
            edit.setAccessibleDescription(
                "One chord containing Ctrl, Alt, or Win plus a letter, number, "
                "or function key. F12 and existing DupeZ shortcuts are reserved."
            )
            edit.setPlaceholderText("ctrl+alt+f8")
            setattr(self, f"disruption_{action}_hotkey_edit", edit)
            form.addRow(label, edit)
        layout.addWidget(self.hotkeys_group)

        self.hotkeys_help_label = QLabel(
            "Global hotkeys are off by default. Start is a separate opt-in and "
            "uses the currently selected target and normal Start-button checks. "
            "Start only arms when both emergency hooks are registered. "
            "Stop All and Panic Stop do not require a selected target.\n\n"
            "Global actions fire on key release; Stop/Panic cancel pending Starts. "
            "Use one chord such as Ctrl+Alt+F8. Timing sequences and macros are "
            "not supported. Definitions stay editable and are validated even "
            "when disabled. Saving does not guarantee registration or that other "
            "apps pass through the keys; press F1 to check actual binding status."
        )
        self.hotkeys_help_label.setWordWrap(True)
        layout.addWidget(self.hotkeys_help_label)
        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    # --- Advanced Tab ---
    @staticmethod
    def _make_row_widget(label_text: str, control: QWidget) -> QWidget:
        """Build a labelled control without clipping larger text sizes."""
        container = QWidget()
        container.setMinimumHeight(44)
        container.setStyleSheet("background: transparent;")
        row = QFormLayout(container)
        row.setContentsMargins(0, 4, 0, 4)
        lbl = QLabel(label_text)
        lbl.setMinimumWidth(140)
        lbl.setWordWrap(True)
        lbl.setBuddy(control)
        if not control.accessibleName():
            control.setAccessibleName(label_text.rstrip(":"))
        row.addRow(lbl, control)
        return container

    def _tab_advanced(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        w = QWidget()
        lay = QVBoxLayout()
        lay.setSpacing(14)
        lay.setContentsMargins(4, 4, 4, 4)

        # ── Performance ──
        g1 = QGroupBox("Performance")
        g1_lay = QVBoxLayout()
        g1_lay.setSpacing(4)
        g1_lay.setContentsMargins(12, 24, 12, 12)

        self.cache_duration_spinbox = QSpinBox()
        self.cache_duration_spinbox.setRange(30, 600)
        self.cache_duration_spinbox.setSuffix(" sec")
        g1_lay.addWidget(self._make_row_widget("Cache Duration:", self.cache_duration_spinbox))

        self.memory_limit_spinbox = QSpinBox()
        self.memory_limit_spinbox.setRange(50, 1000)
        self.memory_limit_spinbox.setSuffix(" MB")
        g1_lay.addWidget(self._make_row_widget("Memory Limit:", self.memory_limit_spinbox))

        g1.setLayout(g1_lay)
        lay.addWidget(g1)

        # ── Security ──
        g2 = QGroupBox("Security")
        g2_lay = QVBoxLayout()
        g2_lay.setSpacing(4)
        g2_lay.setContentsMargins(12, 24, 12, 12)

        self.require_admin_checkbox = QCheckBox("Require administrator")
        g2_lay.addWidget(self._make_row_widget("Admin Required:", self.require_admin_checkbox))
        self.encrypt_logs_checkbox = QCheckBox("Encrypt log files")
        g2_lay.addWidget(self._make_row_widget("Encrypt Logs:", self.encrypt_logs_checkbox))

        g2.setLayout(g2_lay)
        lay.addWidget(g2)

        # ── Debug ──
        g3 = QGroupBox("Debug")
        g3_lay = QVBoxLayout()
        g3_lay.setSpacing(4)
        g3_lay.setContentsMargins(12, 24, 12, 12)

        self.debug_mode_checkbox = QCheckBox("Enable debug mode")
        g3_lay.addWidget(self._make_row_widget("Debug Mode:", self.debug_mode_checkbox))
        self.verbose_logging_checkbox = QCheckBox("Verbose logging")
        g3_lay.addWidget(self._make_row_widget("Verbose:", self.verbose_logging_checkbox))

        g3.setLayout(g3_lay)
        lay.addWidget(g3)

        lay.addStretch()
        w.setLayout(lay)
        scroll.setWidget(w)
        return scroll

    def _widget_map(self) -> list:
        """Return (widget, setting_key) pairs for all settings controls."""
        controls = [
            (self.auto_scan_checkbox, 'auto_scan'), (self.scan_interval_spinbox, 'scan_interval'),
            (self.max_devices_spinbox, 'max_devices'), (self.log_level_combo, 'log_level'),
            (self.ping_timeout_spinbox, 'ping_timeout'), (self.max_threads_spinbox, 'max_threads'),
            (self.quick_scan_checkbox, 'quick_scan'), (self.smart_mode_checkbox, 'smart_mode'),
            (self.auto_block_checkbox, 'auto_block'), (self.high_traffic_threshold, 'high_traffic_threshold'),
            (self.connection_limit, 'connection_limit'),
            (self.suspicious_activity_threshold, 'suspicious_activity_threshold'),
            (self.block_duration_spinbox, 'block_duration'), (self.theme_combo, 'theme'),
            (self.auto_refresh_checkbox, 'auto_refresh'), (self.refresh_interval_spinbox, 'refresh_interval'),
            (self.show_device_icons_checkbox, 'show_device_icons'),
            (self.show_status_indicators_checkbox, 'show_status_indicators'),
            (self.compact_view_checkbox, 'compact_view'),
            (self.show_notifications_checkbox, 'show_notifications'),
            (self.sound_alerts_checkbox, 'sound_alerts'), (self.cache_duration_spinbox, 'cache_duration'),
            (self.memory_limit_spinbox, 'memory_limit'), (self.require_admin_checkbox, 'require_admin'),
            (self.encrypt_logs_checkbox, 'encrypt_logs'), (self.debug_mode_checkbox, 'debug_mode'),
            (self.verbose_logging_checkbox, 'verbose_logging'),
            (self.disruption_hotkeys_enabled_checkbox, 'disruption_hotkeys_enabled'),
            (self.disruption_start_hotkey_enabled_checkbox, 'disruption_start_hotkey_enabled'),
            (self.disruption_start_hotkey_edit, 'disruption_start_hotkey'),
            (self.disruption_stop_hotkey_edit, 'disruption_stop_hotkey'),
            (self.disruption_panic_hotkey_edit, 'disruption_panic_hotkey'),
            (self.safety_dry_run_checkbox, 'safety_dry_run'),
            (self.max_operation_seconds_spinbox, 'max_operation_seconds'),
            (self.kill_switch_enabled_checkbox, 'kill_switch_enabled'),
            (self.kill_switch_process_watch_checkbox, 'kill_switch_process_watch_enabled'),
            (self.kill_switch_risk_threshold_spinbox, 'kill_switch_risk_threshold'),
            (self.kill_switch_packet_drop_ceiling_spinbox, 'kill_switch_packet_drop_ceiling'),
            (self.kill_switch_packet_sustain_spinbox, 'kill_switch_packet_sustain_seconds'),
            (self.kill_switch_poll_interval_spinbox, 'kill_switch_poll_interval_seconds'),
            (self.kill_switch_cooldown_spinbox, 'kill_switch_cooldown_seconds'),
        ]
        if self.map_renderer_combo is not None:
            controls.append((self.map_renderer_combo, 'map_renderer'))
        return controls

    def _apply_settings_to_widgets(self, s) -> None:
        """Set widget values from an AppSettings object."""
        for widget, key in self._widget_map():
            val = getattr(s, key, None)
            if val is None:
                continue
            if isinstance(widget, QCheckBox):
                widget.setChecked(val is True if key.startswith('disruption_') else val)
            elif isinstance(widget, QDoubleSpinBox):
                widget.setValue(float(val))
            elif isinstance(widget, QSpinBox):
                widget.setValue(val)
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(str(val))
            elif isinstance(widget, QLineEdit):
                widget.setText(str(val))
        self.rainbow_speed_slider.setValue(round(s.rainbow_speed * 10))
        self._update_rainbow_speed_label(self.rainbow_speed_slider.value() / 10)
        if hasattr(s, 'whitelist') and s.whitelist:
            self.whitelist_edit.setPlainText('\n'.join(s.whitelist))
        cidrs = getattr(s, 'allowed_target_cidrs', None)
        if cidrs:
            self.allowed_target_cidrs_edit.setPlainText('\n'.join(cidrs))
        process_names = getattr(s, 'kill_switch_process_names', None)
        if isinstance(process_names, list):
            self.kill_switch_process_names_edit.setPlainText(
                '\n'.join(str(name) for name in process_names)
            )

    def _read_widgets_to_dict(self) -> dict:
        """Read all widget values into a dict keyed by setting name."""
        d = {}
        if self.map_renderer_combo is None:
            # Keep a source installation's preference when editing unrelated settings.
            d["map_renderer"] = self.current_settings.map_renderer
        for widget, key in self._widget_map():
            if isinstance(widget, QCheckBox):
                d[key] = widget.isChecked()
            elif isinstance(widget, QDoubleSpinBox):
                d[key] = widget.value()
            elif isinstance(widget, QSpinBox):
                d[key] = widget.value()
            elif isinstance(widget, QComboBox):
                d[key] = widget.currentText()
            elif isinstance(widget, QLineEdit):
                d[key] = widget.text()
        d['rainbow_speed'] = self.rainbow_speed_slider.value() / 10
        d['whitelist'] = (self.whitelist_edit.toPlainText().split('\n')
                          if self.whitelist_edit.toPlainText() else [])
        d['allowed_target_cidrs'] = [
            line.strip()
            for line in self.allowed_target_cidrs_edit.toPlainText().splitlines()
            if line.strip()
        ]
        d['kill_switch_process_names'] = [
            line.strip()
            for line in self.kill_switch_process_names_edit.toPlainText().splitlines()
            if line.strip()
        ]
        return d

    def _load_settings(self) -> None:
        """Populate all controls from current_settings."""
        try:
            with QSignalBlocker(self.theme_combo), QSignalBlocker(self.rainbow_speed_slider):
                self._apply_settings_to_widgets(self.current_settings)
        except Exception as e:
            log_error(f"Error loading settings: {e}")

    def save_settings(self) -> None:
        """Collect all controls → AppSettings → emit → accept."""
        try:
            d = self._read_widgets_to_dict()
            new_settings = AppSettings(**d)
            from app.core.hotkey_settings import validate_hotkey_settings
            for action, chord in validate_hotkey_settings(new_settings).items():
                setattr(new_settings, f"disruption_{action}_hotkey", chord)
            from app.core.safety_policy import SafetyPolicy
            SafetyPolicy.from_settings(new_settings)
            from app.core.kill_switch import (
                build_kill_switch_config,
                sanitize_process_basenames,
            )
            new_settings.kill_switch_process_names = sanitize_process_basenames(
                new_settings.kill_switch_process_names
            )
            build_kill_switch_config(
                new_settings,
                get_drop_counters=lambda: {"packets_dropped": 0},
            )
            if self.controller:
                self.controller.update_settings(new_settings)
            self.new_settings = new_settings
            self.on_rainbow_speed_changed(self.rainbow_speed_slider.value())
            self.apply_theme(new_settings.theme)
            self._opening_appearance = self._appearance()
            self.settings_changed.emit({k: d[k] for k in (
                'theme', 'rainbow_speed', 'auto_refresh', 'refresh_interval', 'show_device_icons',
                'show_status_indicators', 'compact_view', 'show_notifications', 'sound_alerts')})
            log_info("Settings saved")

            # Check if map renderer changed — requires app restart
            old_renderer = getattr(self.current_settings, 'map_renderer', 'auto')
            new_renderer = d.get('map_renderer', 'auto')
            if new_renderer != old_renderer:
                self._prompt_restart_for_renderer(new_renderer)
            else:
                QMessageBox.information(self, "Settings", "Settings saved successfully.")

            self.accept()
        except Exception as e:
            log_error(f"Error saving settings: {e}")
            QMessageBox.critical(self, "Error", f"Failed to save settings:\n{e}")

    def _prompt_restart_for_renderer(self, new_renderer: str) -> None:
        """Ask the user to restart for a map renderer change, then relaunch."""
        _labels = {
            "auto": "Auto-detect",
            "gpu": "GPU (hardware)",
            "software": "CPU (software)",
        }
        label = _labels.get(new_renderer, new_renderer)
        reply = QMessageBox.question(
            self,
            "Restart Required",
            f"Map renderer changed to <b>{label}</b>.<br><br>"
            "DupeZ needs to restart for this to take effect.<br>"
            "Restart now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._do_restart()
        else:
            QMessageBox.information(
                self, "Settings",
                "Settings saved. The new renderer will apply next time you launch DupeZ."
            )

    @staticmethod
    def _do_restart() -> None:
        """Relaunch the application and exit the current process."""
        import os
        import sys

        log_info("Restarting DupeZ for map renderer change...")

        if getattr(sys, "frozen", False):
            # PyInstaller frozen exe — relaunch the same exe
            exe = sys.executable
            args = sys.argv[1:]
        else:
            # Dev mode — relaunch python with the entry script
            exe = sys.executable
            # Find the entry point (dupez.py in the repo root)
            entry = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(
                    os.path.abspath(__file__)))),
                "dupez.py",
            )
            args = [entry] + sys.argv[1:]

        try:
            if sys.platform == "win32":
                # On Windows, spawn a detached successor through
                # safe_subprocess so argv validation, CREATE_NO_WINDOW,
                # and audit logging all apply. ``exe`` here is an absolute,
                # existing ``sys.executable`` or the frozen binary itself.
                from app.core import safe_subprocess as _safe_sp
                _safe_sp.spawn_detached(
                    [exe] + list(args),
                    trusted_executable=False,
                    intent="settings_dialog.restart_self",
                )
            else:
                # Unix — os.execv replaces the current process
                os.execv(exe, [exe] + args)
        except Exception as exc:
            log_error(f"Restart failed: {exc}")
            # Non-fatal — the user can restart manually
            return

        # Exit the current instance
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance()
        if app:
            app.quit()
        sys.exit(0)

    def reset_to_defaults(self) -> None:
        """Reset all controls to AppSettings() defaults."""
        try:
            reply = QMessageBox.question(
                self, "Reset Settings", "Reset all settings to factory defaults?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._apply_settings_to_widgets(AppSettings())
            self.whitelist_edit.clear()
            log_info("Settings reset to defaults")
        except Exception as e:
            log_error(f"Error resetting settings: {e}")
            QMessageBox.critical(self, "Error", f"Failed to reset:\n{e}")

    def get_new_settings(self) -> AppSettings:
        return self.new_settings

    # Theme controls

    @staticmethod
    def _tm():
        """Lazy-import the theme manager singleton."""
        from app.themes.theme_manager import get_theme_manager
        return get_theme_manager()

    def _appearance(self) -> tuple[str, float, bool]:
        theme = self._tm()
        return theme.get_current_theme(), theme.get_rainbow_speed(), theme.is_rainbow_active()

    def done(self, result: int) -> None:
        if result != QDialog.DialogCode.Accepted and self._appearance() != self._opening_appearance:
            name, speed, animated = self._opening_appearance
            theme = self._tm()
            theme.set_rainbow_speed(speed)
            theme.apply_theme(name)
            if name == "rainbow" and not animated:
                theme.stop_rainbow_mode()
        super().done(result)

    def apply_theme(self, theme_name: str) -> None:
        try:
            tm = self._tm()
            if theme_name == "rainbow":
                self.on_rainbow_speed_changed(self.rainbow_speed_slider.value())
            tm.apply_theme(theme_name)
            current = tm.get_current_theme()
            if current != "rainbow":
                self._theme_before_rainbow = current
            with QSignalBlocker(self.theme_combo):
                self.theme_combo.setCurrentText(current)
            self.update_theme_info()
        except Exception as e:
            log_error(f"Error applying theme {theme_name}: {e}")

    def _update_rainbow_speed_label(self, speed: float) -> None:
        display_speed = f"{speed:.1f}"
        self.speed_label.setText(display_speed)
        self.rainbow_speed_slider.setAccessibleDescription(f"Current speed {display_speed}")

    def on_rainbow_speed_changed(self, value: int) -> None:
        try:
            speed = value / 10.0
            self._update_rainbow_speed_label(speed)
            theme = self._tm()
            if theme.get_rainbow_speed() != speed:
                theme.set_rainbow_speed(speed)
        except Exception as e:
            log_error(f"Error changing rainbow speed: {e}")

    def start_rainbow_mode(self) -> None:
        self.apply_theme("rainbow")

    def stop_rainbow_mode(self) -> None:
        self.apply_theme(self._theme_before_rainbow)

    def update_theme_info(self) -> None:
        try:
            tm = self._tm()
            current = tm.get_current_theme()
            rainbow = tm.is_rainbow_active()

            # Opening Settings loads the preference without applying it.
            selected = self.theme_combo.currentText()
            for name, button in self._theme_buttons.items():
                if name == selected:
                    button.setChecked(True)
                button.setText(("✓  " if name == selected else "") + name.title())
            self.theme_info_label.setText(f"Current theme: {current.title()}")
            self.start_rainbow_btn.setEnabled(not rainbow)
            self.stop_rainbow_btn.setEnabled(rainbow)
        except Exception as e:
            log_error(f"Error updating theme info: {e}")
