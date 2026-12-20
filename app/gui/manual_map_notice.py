"""Selectable, plain-text map instructions shared by the two map views."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFocusEvent
from PyQt6.QtWidgets import QLabel


class ManualMapNotice(QLabel):
    """Select only the displayed address on keyboard entry, leaving copying to the user."""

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
        self.setSelection(start, len(self._address))

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusInEvent(event)
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self.select_address()
