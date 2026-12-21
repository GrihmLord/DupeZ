"""Show DupeZ startup progress while initialization runs in the background."""

from __future__ import annotations

import os
import time
import threading
from typing import Callable, List, Optional, Tuple

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QSplashScreen, QVBoxLayout,
)

from app.core.updater import CURRENT_VERSION
from app.gui.app_icon import load_app_icon

_SPLASH_STYLE = """
QFrame#startup_card { background: #151813; border: 1px solid #535b48; }
QLabel { background: transparent; color: #f4f1e5; font-family: 'Segoe UI', Arial, sans-serif; }
QLabel#startup_title { font-size: 32px; font-weight: 700; }
QFrame[compact="true"] QLabel#startup_title { font-size: 24px; }
QLabel#startup_version { color: #bbbdaf; font-size: 13px; }
QLabel#startup_status { font-size: 14px; }
QLabel#startup_percent { color: #cbd3a0; font-size: 14px; font-weight: 600; }
QProgressBar#startup_progress { background: #343b2d; border: none; border-radius: 3px; }
QProgressBar#startup_progress::chunk { background: #cbd3a0; border-radius: 3px; }
"""

__all__ = ["DupeZSplash"]


class DupeZSplash(QSplashScreen):
    """Display the desktop identity, current startup stage, and progress."""

    # Signals for thread-safe GUI updates
    _status_signal = pyqtSignal(str)
    _progress_signal = pyqtSignal(float)   # 0.0 → 1.0
    _error_signal = pyqtSignal(str)
    _done_signal = pyqtSignal()

    def __init__(self) -> None:
        super().__init__(flags=Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("DupeZ Startup")
        self.setAccessibleName("DupeZ startup")
        self._startup_failed = False

        # Init results (set by pipeline)
        self.controller = None
        self.init_error: Optional[str] = None
        self._cancel_event = threading.Event()
        self._init_thread: Optional[threading.Thread] = None
        self._fit_to_screen()
        self._build_layout()

        # Signals → slots
        self._status_signal.connect(self._set_status)
        self._progress_signal.connect(self._set_progress)
        self._error_signal.connect(self._set_error)
        self._done_signal.connect(self._on_done)

    def _fit_to_screen(self) -> None:
        work_area = self.screen().availableGeometry()
        available = (work_area.size() - QSize(24, 24)).expandedTo(QSize(1, 1))
        self._compact = available.width() < 440 or available.height() < 210
        preferred = QSize(520, 192 if self._compact else 230)
        self.setFixedSize(preferred.boundedTo(available))
        self.move(work_area.center() - self.rect().center())

    def _build_layout(self) -> None:
        # Keep the brand on one line when wrapped status text needs more room.
        compact = self._compact
        if self.height() < 160:
            x, y, icon_size = 12, 8, 32
        elif compact:
            x, y, icon_size = 16, 14, 44
        else:
            x, y, icon_size = 28, 24, 64

        card = QFrame()
        card.setObjectName("startup_card")
        card.setProperty("compact", compact)
        card.setStyleSheet(_SPLASH_STYLE)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(x, y, x, y)
        card_layout.setSpacing(0)

        brand = QHBoxLayout()
        brand.setSpacing(10 if compact else 16)
        icon = load_app_icon()
        if not icon.isNull():
            logo = QLabel()
            logo.setObjectName("startup_icon")
            logo.setFixedSize(icon_size, icon_size)
            logo.setPixmap(icon.pixmap(logo.size(), self.devicePixelRatioF()))
            brand.addWidget(logo)

        name_and_version = QHBoxLayout() if compact else QVBoxLayout()
        name_and_version.setSpacing(8 if compact else 2)
        title = QLabel("DupeZ")
        title.setObjectName("startup_title")
        version = QLabel(f"v{CURRENT_VERSION}")
        version.setObjectName("startup_version")
        name_and_version.addWidget(title)
        name_and_version.addWidget(version)
        if compact:
            name_and_version.addStretch()
        brand.addLayout(name_and_version, 1)
        card_layout.addLayout(brand)
        card_layout.addStretch(1)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8 if compact else 14)
        self._status_label = QLabel("Starting DupeZ…")
        self._status_label.setObjectName("startup_status")
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setWordWrap(True)
        self._status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        progress_row.addWidget(self._status_label, 1)

        self._percent_label = QLabel("0%")
        self._percent_label.setObjectName("startup_percent")
        self._percent_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self._percent_label.setMinimumWidth(38)
        progress_row.addWidget(self._percent_label)
        card_layout.addLayout(progress_row)
        card_layout.addSpacing(6 if compact else 10)

        self._progress_bar = QProgressBar()
        self._progress_bar.setObjectName("startup_progress")
        self._progress_bar.setAccessibleName("Startup progress")
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(6)
        card_layout.addWidget(self._progress_bar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(card)

    # ── Public API ────────────────────────────────────────────────

    def run_init_pipeline(self, on_complete: Callable[[], None]) -> None:
        """Start the background initialization worker."""
        self._on_complete = on_complete
        self._cancel_event.clear()
        self._init_thread = threading.Thread(
            target=self._pipeline,
            daemon=True,
            name="SplashInit",
        )
        self._init_thread.start()

    def cancel_init_pipeline(self) -> None:
        """Request cancellation between initialization phases."""
        self._cancel_event.set()

    def wait_for_init_pipeline(self, timeout_seconds: float = 1.0) -> bool:
        """Wait briefly for cooperative cancellation.

        Native calls already in progress cannot be interrupted safely. The
        worker remains daemonized so a terminal startup failure cannot keep the
        process alive.
        """
        thread = self._init_thread
        if thread is None:
            return True
        thread.join(max(0.0, float(timeout_seconds)))
        return not thread.is_alive()

    # ── Pipeline (runs on background thread) ─────────────────────

    def _pipeline(self) -> None:
        """Sequential init steps.  Each step: emit status → do work → emit progress."""
        # Some focused tests call this method with a lightweight object rather
        # than a fully constructed DupeZSplash. Treat a missing cancellation
        # event as "not cancelled" so startup error handling remains testable
        # and partially initialized splash objects fail predictably.
        cancel_event = getattr(self, "_cancel_event", None)

        def _cancel_requested() -> bool:
            return bool(
                cancel_event is not None
                and cancel_event.is_set()
            )

        steps: List[Tuple[str, float, Callable[[], None]]] = [
            ("Starting logging system...",       0.08, self._init_logging),
            ("Checking admin privileges...",      0.15, self._init_admin_check),
            ("Setting app identity...",           0.20, self._init_app_identity),
            ("Loading game profiles...",          0.30, self._init_game_profiles),
            ("Initializing WinDivert engine...",  0.45, self._init_windivert),
            ("Loading disruption modules...",     0.55, self._init_modules),
            ("Starting controller...",            0.65, self._init_controller),
            ("Loading plugins...",                0.75, self._init_plugins),
            ("Initializing theme engine...",      0.82, self._init_theme),
            ("Loading network scanner...",        0.90, self._init_scanner),
            ("Finalizing...",                     0.97, self._init_finalize),
        ]
        try:
            for msg, target_progress, fn in steps:
                if _cancel_requested():
                    self.init_error = (
                        self.init_error or "Initialization cancelled"
                    )
                    self._done_signal.emit()
                    return

                self._status_signal.emit(msg)
                try:
                    fn()
                except Exception as exc:
                    # Log but don't abort — most steps are non-fatal
                    err = f"{msg.rstrip('.')} FAILED: {exc}"
                    self._try_log_error(err)
                    # Most preflight steps are optional. The controller is
                    # not: later steps depend on it or create workers/widgets
                    # that would immediately need teardown.
                    if fn.__name__ == "_init_controller":
                        if not self.init_error:
                            self.init_error = err
                        self._error_signal.emit(self.init_error)
                        self._done_signal.emit()
                        return

                if _cancel_requested():
                    self.init_error = (
                        self.init_error or "Initialization cancelled"
                    )
                    self._done_signal.emit()
                    return

                # Smooth progress without manufacturing a long startup delay.
                current = getattr(self, '_last_progress', 0.0)
                increments = 4
                step = (target_progress - current) / increments
                for i in range(increments):
                    current += step
                    self._progress_signal.emit(min(current, target_progress))
                    time.sleep(0.02)
                self._progress_signal.emit(target_progress)
                self._last_progress = target_progress
                time.sleep(0.04)

            if _cancel_requested():
                self.init_error = self.init_error or "Initialization cancelled"
                self._done_signal.emit()
                return

            # Hold at 100% so the user sees the finished state
            self._progress_signal.emit(1.0)
            self._status_signal.emit("Ready.")
            time.sleep(0.35)
            self._done_signal.emit()

        except Exception as exc:
            self._error_signal.emit(str(exc))
            self._done_signal.emit()

    # ── Init steps ────────────────────────────────────────────────

    def _init_logging(self) -> None:
        from app.logs.logger import log_startup, log_info
        log_startup()
        log_info(f"DupeZ v{CURRENT_VERSION} splash init starting")

    def _init_admin_check(self) -> None:
        from app.utils.helpers import is_admin
        self._is_admin = is_admin()
        status = "ADMIN" if self._is_admin else "standard user"
        self._try_log_info(f"Privileges: {status}")
        if not self._is_admin:
            self._status_signal.emit("Checking admin privileges... (not admin)")

    def _init_app_identity(self) -> None:
        import ctypes
        if os.name == "nt":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    f"com.dupez.app.{CURRENT_VERSION}")
            except Exception:
                pass

    def _init_game_profiles(self) -> None:
        try:
            from app.config.game_profiles import load_profile
            load_profile("dayz")
        except Exception:
            pass  # Optional — profile may not exist yet

    def _init_windivert(self) -> None:
        """Verify WinDivert DLL + SYS are present.

        In split mode, the GUI runs at Medium IL and MUST NOT try to
        initialize the in-process disruption_manager — doing so will fail
        because WinDivert requires admin, and failing here pollutes the
        splash log with scary red "WinDivert engine: unavailable" lines
        even though the helper (spawned by controller startup) will actually
        own the engine. Just report "deferred" and move on.
        """
        try:
            from app.firewall_helper.feature_flag import is_split_mode
            if is_split_mode():
                self._try_log_info(
                    "WinDivert engine: deferred (split mode — helper owns engine)"
                )
                return
        except Exception:
            pass

        from app.firewall.clumsy_network_disruptor import disruption_manager
        if not disruption_manager._initialized:
            disruption_manager.initialize()
        status = "ready" if disruption_manager._initialized else "unavailable"
        self._try_log_info(f"WinDivert engine: {status}")

    def _init_modules(self) -> None:
        """Pre-import disruption modules so first use is instant."""
        try:
            from app.firewall.modules import MODULE_MAP  # noqa: F401
            self._try_log_info(f"Modules loaded: {list(MODULE_MAP.keys())}")
        except Exception:
            pass

    def _init_controller(self) -> None:
        from app.core.controller import AppController
        try:
            self.controller = AppController()
        except Exception as exc:
            # The pipeline intentionally continues after non-critical steps,
            # so preserve the controller's real exception here. Previously
            # _init_finalize replaced it with a generic message.
            self.init_error = f"Controller failed to initialize: {exc}"
            raise
        self._try_log_info("AppController initialized")

    def _init_plugins(self) -> None:
        # Plugins are loaded by AppController.__init__ already
        if self.controller and hasattr(self.controller, 'plugin_loader'):
            count = len(self.controller.plugin_loader.loaded_plugins
                        if hasattr(self.controller.plugin_loader, 'loaded_plugins')
                        else [])
            self._try_log_info(f"Plugins loaded: {count}")

    def _init_theme(self) -> None:
        try:
            from app.themes.theme_manager import get_theme_manager
            get_theme_manager()
        except Exception:
            pass

    def _init_scanner(self) -> None:
        try:
            from app.network.enhanced_scanner import EnhancedNetworkScanner  # noqa: F401
            self._try_log_info("Network scanner loaded")
        except Exception:
            pass

    def _init_finalize(self) -> None:
        """Last step — verify critical components."""
        if self.controller is None and not self.init_error:
            self.init_error = "Controller failed to initialize"
            self._error_signal.emit(self.init_error)

    # ── Logging helpers (safe even if logger not yet ready) ───────

    @staticmethod
    def _try_log_info(msg: str) -> None:
        try:
            from app.logs.logger import log_info
            log_info(f"[Splash] {msg}")
        except Exception:
            pass

    @staticmethod
    def _try_log_error(msg: str) -> None:
        try:
            from app.logs.logger import log_error
            log_error(f"[Splash] {msg}")
        except Exception:
            pass

    # ── Slots (main thread) ──────────────────────────────────────

    def _set_status(self, text: str) -> None:
        if not self._startup_failed:
            self._status_label.setText(text)

    def _set_progress(self, value: float) -> None:
        percent = round(max(0.0, min(1.0, value)) * 100)
        self._progress_bar.setValue(percent)
        self._percent_label.setText(f"{percent}%")

    def _set_error(self, text: str) -> None:
        self._startup_failed = True
        self.init_error = text
        self._status_label.setText("Startup failed")
        self._status_label.setStyleSheet("color: #ffb5a5;")
        self._percent_label.hide()
        self._progress_bar.hide()

    def _on_done(self) -> None:
        if hasattr(self, "_on_complete") and self._on_complete:
            self._on_complete()
