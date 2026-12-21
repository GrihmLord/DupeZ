# app/gui/lazy_dayz_map.py — Deferred QtWebEngine map construction
"""A lightweight map placeholder that creates Chromium only when shown.

QtWebEngine has a comparatively large process and memory footprint. The normal
startup path can prewarm the map for fast tab switching, but constrained
systems should not pay that cost before the user asks for the map. This wrapper
preserves the QWidget contract expected by the dashboard while deferring the
real :class:`DayZMapGUI` import and construction until first visibility.
"""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.gui.manual_map_notice import ManualMapNotice
from app.logs.logger import log_error, log_info
from app.gui.map_host.security_policy import assess_webengine_security

__all__ = ["LazyDayZMapGUI"]

MapFactory = Callable[[], QWidget]


class LazyDayZMapGUI(QWidget):
    """Load the real map widget on first show without blocking app startup."""

    webengineReadyChanged = pyqtSignal(bool)
    webengineStatusChanged = pyqtSignal(str)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        map_factory: Optional[MapFactory] = None,
    ) -> None:
        super().__init__(parent)
        self._map_factory = map_factory
        self._map_widget: Optional[QWidget] = None
        self._loading = False
        self._attempted = False
        self._load_failed = False
        self._security_blocked_reason = ""

        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(12)

        self._status = ManualMapNotice(
            "The interactive DayZ map is deferred to reduce startup memory.\n"
            "It will initialize when this tab becomes visible."
        )
        self._status.setWordWrap(True)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self._notice_scroll: Optional[QScrollArea] = None
        self._compact_notice: Optional[bool] = None
        self._style_notice()
        self._layout.addStretch(1)
        self._layout.addWidget(self._status)

        self._retry = QPushButton("Retry map initialization")
        self._retry.setVisible(False)
        self._retry.clicked.connect(self.retry)
        self._layout.addWidget(self._retry)
        self._layout.addStretch(1)
        self.webengineStatusChanged.connect(self._wrap_manual_notice)

    def _wrap_manual_notice(self, status: str) -> None:
        """Scroll only the static fallback, leaving a mounted map untouched."""
        if status != "unavailable" or self._notice_scroll is not None or self.is_loaded:
            return
        # Keep both parents in the original window so reparenting preserves tab order.
        scroll = QScrollArea(self)
        details = QWidget(scroll)
        details.setLayout(self._layout)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidgetResizable(True)
        scroll.setWidget(details)
        scroll.viewport().setAutoFillBackground(False)
        details.setAutoFillBackground(False)
        self._notice_scroll = scroll
        self._status.addressFocused.connect(self._reveal_address, Qt.ConnectionType.QueuedConnection)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self._style_notice()
        scroll.show()
        outer.activate()
        self._layout.activate()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._notice_scroll is not None:
            self._style_notice()
            if self._status.hasFocus() and self._status.hasSelectedText():
                QTimer.singleShot(0, self._reveal_address)

    def _reveal_address(self) -> None:
        """Reveal the selected line after layout, without moving focus or copying it."""
        scroll = self._notice_scroll
        if scroll is None or not self._status.hasFocus():
            return
        y = self._status.selected_address_y()
        if y is not None:
            margin = min(self._status.fontMetrics().height() * 2, scroll.viewport().height() // 2)
            scroll.ensureVisible(0, self._status.y() + y, 0, margin)

    def _style_notice(self) -> None:
        compact = self.width() < 440 or self.height() < 300
        if self._compact_notice == compact:
            return
        self._compact_notice = compact
        margin, padding, font = (6, 6, 13) if compact else (24, 18, 14)
        self._layout.setContentsMargins(margin, margin, margin, margin)
        self._status.setStyleSheet(
            f"font-size: {font}px; padding: {padding}px; border: 1px solid #75816a; border-radius: 6px;"
        )

    @property
    def is_loaded(self) -> bool:
        return self._map_widget is not None

    @property
    def webengine_ready(self) -> bool:
        """Whether the mounted map reports a secured WebEngine boundary."""

        return bool(
            self._map_widget is not None
            and getattr(self._map_widget, "webengine_ready", False)
        )

    @property
    def manual_url_ready(self) -> bool:
        """Prove the mounted fallback contains the fixed approved URL."""
        if self._map_widget is not None:
            return getattr(self._map_widget, "manual_url_ready", False) is True
        return bool(
            self._security_blocked_reason
            and self._attempted
            and not self._loading
            and not self._load_failed
            and self._layout.indexOf(self._status) >= 0
            and self._status.isVisibleTo(self)
            and self._status.textFormat() == Qt.TextFormat.PlainText
            and "https://izurvive.com/chernarusplussatmap" in self._status.text().splitlines()
        )

    @property
    def webengine_status(self) -> str:
        if self._map_widget is not None:
            fallback = (
                "ready"
                if getattr(self._map_widget, "webengine_ready", False)
                else "unavailable"
            )
            return str(
                getattr(self._map_widget, "webengine_status", fallback)
            )
        if self._security_blocked_reason:
            return "unavailable"
        # The dashboard reads this property while the failure signal is delivered,
        # before load_now() releases its reentrancy guard.
        if self._load_failed:
            return "failed"
        if self._loading:
            return "initializing"
        return "deferred"

    def showEvent(self, event) -> None:  # noqa: N802 — Qt override
        super().showEvent(event)
        if not self.is_loaded and not self._loading and not self._attempted:
            # Let QStackedWidget complete the tab switch and paint the
            # placeholder before constructing QtWebEngine on the GUI thread.
            QTimer.singleShot(0, self.load_now)

    def _resolve_factory(self) -> MapFactory:
        if self._map_factory is not None:
            return self._map_factory
        from app.gui.dayz_map_gui_new import DayZMapGUI

        return DayZMapGUI

    def load_now(self) -> bool:
        """Construct and mount the real map once. Return whether it loaded."""
        if self.is_loaded:
            return True
        if self._loading:
            return False

        # A retry can mount the manual fallback without running the factory again.
        self._load_failed = False
        if not self._security_blocked_reason:
            try:
                decision = assess_webengine_security()
                if not decision.allowed:
                    self._security_blocked_reason = decision.reason or "Browser security requirements were not met."
            except Exception as exc:
                self._security_blocked_reason = "The browser security policy could not be verified."
                log_error(f"Lazy map security verification failed ({type(exc).__name__})")
        if self._security_blocked_reason:
            self._attempted = True
            self._retry.setVisible(False)
            self._status.show_address(
                self._security_blocked_reason, "https://izurvive.com/chernarusplussatmap"
            )
            # The dashboard can paint synchronously from the notification. Give the
            # longer message its full height before reporting the address as ready.
            self._layout.activate()
            self.webengineStatusChanged.emit("unavailable")
            self.webengineReadyChanged.emit(False)
            return False

        self._loading = True
        self._attempted = True
        self._retry.setVisible(False)
        self._status.setText("Initializing the interactive DayZ map…")

        try:
            widget = self._resolve_factory()()
            if not isinstance(widget, QWidget):
                raise TypeError("map factory did not return a QWidget")

            self._layout.removeWidget(self._status)
            self._status.deleteLater()
            self._layout.removeWidget(self._retry)
            self._retry.deleteLater()
            while self._layout.count():
                item = self._layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().setParent(None)
            self._layout.setContentsMargins(0, 0, 0, 0)
            self._layout.setSpacing(0)
            self._layout.addWidget(widget)
            self._map_widget = widget
            ready_signal = getattr(widget, "webengineReadyChanged", None)
            if ready_signal is not None and hasattr(ready_signal, "connect"):
                ready_signal.connect(self.webengineReadyChanged.emit)
            status_signal = getattr(widget, "webengineStatusChanged", None)
            if status_signal is not None and hasattr(status_signal, "connect"):
                status_signal.connect(self.webengineStatusChanged.emit)
            widget.show()
            log_info("Map: lazy DayZMapGUI initialized on first tab open")
            if self.webengine_ready:
                log_info("Map: dashboard view active with WebEngine ready")
            elif self.webengine_status in {"initializing", "loading"}:
                log_info("Map: WebEngine navigation is still initializing")
            else:
                log_error("Map: dashboard view active without WebEngine")
            self.webengineStatusChanged.emit(self.webengine_status)
            self.webengineReadyChanged.emit(self.webengine_ready)
            return True
        except Exception as exc:
            self._load_failed = True
            self._status.setText(
                "The embedded map could not initialize.\n\n"
                f"{type(exc).__name__}: {exc}\n\n"
                "You can retry without restarting DupeZ."
            )
            self._retry.setVisible(True)
            log_error(f"Lazy map initialization failed: {exc}")
            self.webengineStatusChanged.emit("failed")
            self.webengineReadyChanged.emit(False)
            return False
        finally:
            self._loading = False

    def retry(self) -> None:
        """Allow an explicit retry after a recoverable initialization error."""
        if self.is_loaded or self._loading:
            return
        self._attempted = False
        self.load_now()
