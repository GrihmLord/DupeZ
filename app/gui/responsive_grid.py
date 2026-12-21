"""Reflow existing Qt controls according to their measured widths."""

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QGridLayout, QSizePolicy, QWidget


class ResponsiveGrid(QWidget):
    """Try the preferred column counts in order, keeping widget and tab order."""

    def __init__(self, items: list[QWidget], columns: tuple[int, ...], spacing: int = 6) -> None:
        super().__init__()
        self._items = items
        self._choices = [n for n in columns if 1 < n <= len(items)]
        self._columns = 1
        self._visible_items = items
        # A scroll page must be able to shrink below the old row's minimum.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        # Parent in tab order before checking visibility. Newly constructed
        # widgets are hidden until Qt adds them to their first layout.
        for index, item in enumerate(items):
            self._grid.addWidget(item, index, 0)
        self._reflow()

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._reflow()
            # A style refresh can change row heights without changing the column
            # count. Don't let the scroll page compress the last row mid-layout.
            self.setMinimumHeight(self._grid.minimumSize().height())
        return super().event(event)

    def _reflow(self) -> None:
        visible, hidden = [], []
        for item in self._items:
            if item.isHidden() and not item.sizePolicy().retainSizeWhenHidden():
                hidden.append(item)
            else:
                visible.append(item)
        widths = [max(item.minimumWidth(), item.minimumSizeHint().width()) for item in visible]
        columns = 1
        for choice in self._choices:
            count = min(choice, len(widths))
            if count < 2:
                break
            required = sum(max(widths[i::count]) for i in range(count))
            if required + (count - 1) * self._grid.spacing() <= self.width():
                columns = count
                break
        if columns == self._columns and visible == self._visible_items:
            return
        self._columns = columns
        self._visible_items = visible
        # Keep hidden controls in the layout so showing them requests a reflow.
        for index, item in enumerate(visible + hidden):
            self._grid.removeWidget(item)
            self._grid.addWidget(item, *divmod(index, columns))
