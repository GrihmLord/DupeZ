"""Selectable, plain-text map instructions shared by the two map views."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFocusEvent
from PyQt6.QtWidgets import QLabel


class ManualMapNotice(QLabel):
    """Select only the displayed address on keyboard entry, leaving copying to the user."""

    addressFocused = pyqtSignal()
    _address = ""

    def show_address(self, reason: str, address: str, cleanup_note: str = "") -> None:
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setOpenExternalLinks(False)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWordWrap(True)
        # QLabel can retain the old selection until it lays out replacement text.
        if (cleanup_note or address != self._address) and self.hasSelectedText():
            self.setSelection(0, 0)
        if cleanup_note:
            self._address = ""
            self.setAccessibleName("Map cleanup required")
            self.setAccessibleDescription(cleanup_note)
            self.setText(f"Embedded map disabled for security. {reason}\n\n{cleanup_note}")
            return

        self._address = address
        self.setAccessibleName("Manual map address")
        self.setAccessibleDescription("Press Ctrl+C to copy the selected map address.")
        self.setText(
            f"Embedded map disabled for security. {reason}\n\n"
            "Press Tab to select the address and Ctrl+C to copy it. "
            "Paste it into your non-administrator browser.\n"
            f"{address}\n\n"
            "DupeZ will not launch a browser. "
            "Renderer settings do not enable embedded browsing in packaged builds."
        )

    def select_address(self) -> None:
        if not self._address or self.textFormat() != Qt.TextFormat.PlainText:
            return
        text = self.text()
        index = text.rfind(f"\n{self._address}\n")
        if index < 0:
            return
        # Qt uses UTF-16 cursor offsets. Policy messages may contain non-BMP text.
        start = len(text[:index + 1].encode("utf-16-le")) // 2
        self.setSelection(start, len(self._address.encode("utf-16-le")) // 2)

    def selected_address_y(self) -> int | None:
        """Locate the address line inside the vertically centered, wrapped notice."""
        if not self._address or self.selectedText() != self._address:
            return None
        text = self.text()
        area = self.contentsRect()
        metrics = self.fontMetrics()
        flags = Qt.TextFlag.TextWordWrap
        through_address = text[:text.rfind(self._address) + len(self._address)]
        content = metrics.boundingRect(area, flags, text)
        prefix = metrics.boundingRect(area, flags, through_address)
        offset = max(0, (area.height() - content.height()) // 2)
        return offset + prefix.bottom() - metrics.height() // 2

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusInEvent(event)
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self.select_address()
            if self._address:
                self.addressFocused.emit()
