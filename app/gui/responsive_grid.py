"""Reflow existing Qt controls according to their measured widths."""

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QGridLayout, QSizePolicy, QWidget


class ResponsiveGrid(QWidget):
    """Try the preferred column counts in order, keeping widget and tab order."""

    def __init__(self, items: list[QWidget], columns: tuple[int, ...], spacing: int = 6) -> None:
        super().__init__()
        self._items = items
        self._choices = [n for n in columns if 1 < n <= len(items)]
        self._columns = 0
        # A scroll page must be able to shrink below the old row's minimum.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        self._reflow()

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._reflow()
            # A style refresh can change row heights without changing the column
            # count. Don't let the scroll page compress the last row mid-layout.
            self.setMinimumHeight(self._grid.minimumSize().height())
        return super().event(event)

    def _reflow(self) -> None:
        widths = [max(item.minimumWidth(), item.minimumSizeHint().width()) for item in self._items]
        columns = 1
        for count in self._choices:
            required = sum(max(widths[i::count]) for i in range(count))
            if required + (count - 1) * self._grid.spacing() <= self.width():
                columns = count
                break
        if columns == self._columns:
            return
        self._columns = columns
        for index, item in enumerate(self._items):
            self._grid.removeWidget(item)
            self._grid.addWidget(item, *divmod(index, columns))
