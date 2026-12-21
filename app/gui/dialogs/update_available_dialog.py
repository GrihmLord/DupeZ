"""Display release information and collect an explicit choice."""

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QTextOption
from PyQt6.QtWidgets import QDialog, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from app.gui.responsive_grid import ResponsiveGrid
from app.gui.window_placement import fit_dialog_to_screen


class UpdateAvailableDialog(QDialog):
    """Keep release notes scrollable and the three actions visible."""

    # Reserve Qt's standard Accepted and Rejected results for dismissal.
    INSTALL = 2
    BROWSER = 3

    def __init__(self, parent: QWidget, latest: str, current: str, notes: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Update Available")
        self.resize(520, 300 if notes else 180)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.summary = QPlainTextEdit()
        self.summary.setAccessibleName("Versions and release notes")
        self.summary.setReadOnly(True)
        self.summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.summary.setTabChangesFocus(True)
        self.summary.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.summary.setMinimumSize(1, 1)
        text = f"DupeZ v{latest} is available.\nYou're running v{current}."
        if notes:
            excerpt = notes[:400] + ("…" if len(notes) > 400 else "")
            text += f"\n\nRelease notes\n{excerpt}"
        self.summary.setPlainText(text)
        layout.addWidget(self.summary, 1)

        self.install_button = QPushButton("Download && Install")
        self.browser_button = QPushButton("Open in Browser")
        self.cancel_button = QPushButton("Cancel")
        buttons = [self.install_button, self.browser_button, self.cancel_button]
        for button in buttons:
            button.setAutoDefault(False)
        self.install_button.clicked.connect(self._choose_install)
        self.browser_button.clicked.connect(self._choose_browser)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(ResponsiveGrid(buttons, (3, 2)))
        self.summary.setFocus(Qt.FocusReason.OtherFocusReason)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        fit_dialog_to_screen(self, QSize(320, 180))

    def _choose_install(self) -> None:
        self.done(self.INSTALL)

    def _choose_browser(self) -> None:
        self.done(self.BROWSER)
