"""Keyboard and wheel behavior shared by scrollable settings forms."""

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QTimer
from PyQt6.QtWidgets import QApplication, QCheckBox, QScrollArea, QStyle, QStyleOptionButton, QWidget


class CheckBoxCaption(QObject):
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


class ScrollControlGuard(QObject):
    """Keep focused editors in view and scroll past unfocused controls."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._reflow = QTimer(self)
        self._reflow.setSingleShot(True)
        self._reflow.timeout.connect(self._reveal_focus)

    def eventFilter(self, target, event) -> bool:  # noqa: N802
        scroll = self.parent()
        if isinstance(scroll, QScrollArea) and target is scroll.viewport():
            # Reflow can resize the viewport several times. Follow the editor
            # only if it was visible before the user resized the window.
            if event.type() == QEvent.Type.Resize:
                field = QApplication.focusWidget()
                if field and target.isAncestorOf(field):
                    old_view = QRect(QPoint(), event.oldSize())
                    if old_view.intersects(field.rect().translated(field.mapTo(target, QPoint()))):
                        self._reflow.start(0)
            return False
        if event.type() == QEvent.Type.Wheel and not target.hasFocus():
            if isinstance(scroll, QScrollArea):
                QApplication.sendEvent(scroll.viewport(), event.clone())
            event.accept()
            return True
        return False

    def _reveal_focus(self) -> None:
        scroll = self.parent()
        field = QApplication.focusWidget()
        if field and scroll.viewport().isAncestorOf(field):
            # Allow for another row wrapping as nested layouts settle.
            center = field.mapTo(scroll.widget(), field.rect().center())
            scroll.ensureVisible(center.x(), center.y(), 0, scroll.viewport().height() // 2)
