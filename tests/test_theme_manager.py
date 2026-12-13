"""Theme resources must load and apply independently of the launch directory."""

from __future__ import annotations

import os
from pathlib import Path
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtGui import QColor, QPalette, QPixmap
from PyQt6.QtWidgets import QApplication

from app.themes.theme_manager import ThemeManager
from app.utils import helpers


_THEMES = Path(__file__).resolve().parents[1] / "app" / "themes"
_THEME_NAMES = ("dark", "light", "hacker", "rainbow")


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager_factory(qapp):
    original_style = qapp.styleSheet()
    managers = []

    def _create():
        manager = ThemeManager()
        managers.append(manager)
        return manager

    yield _create
    for manager in managers:
        manager.stop_rainbow_mode()
        manager.deleteLater()
    qapp.setStyleSheet(original_style)


@pytest.mark.parametrize("frozen", [False, True], ids=["source", "frozen"])
def test_themes_load_from_application_resources_outside_launch_directory(
    monkeypatch, tmp_path, manager_factory, qapp, frozen
) -> None:
    expected = {
        name: (_THEMES / f"{name}.qss").read_text(encoding="utf-8")
        for name in _THEME_NAMES
    }
    arrow_names = ("step-up.svg", "step-down.svg")
    theme_root = _THEMES
    if frozen:
        bundle = tmp_path / "_MEI-test"
        theme_root = bundle / "app" / "themes"
        theme_root.mkdir(parents=True)
        for name, stylesheet in expected.items():
            (theme_root / f"{name}.qss").write_text(stylesheet, encoding="utf-8")
        for name in arrow_names:
            (theme_root / name).write_bytes((_THEMES / name).read_bytes())
        # PyInstaller sets imported modules' __file__ under its bundle root.
        monkeypatch.setattr(helpers, "__file__", str(bundle / "app" / "utils" / "helpers.py"))
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)

    launch_dir = tmp_path / "exe-folder"
    decoy_dir = launch_dir / "app" / "themes"
    decoy_dir.mkdir(parents=True)
    (decoy_dir / "dark.qss").write_text("QWidget { color: magenta; }", encoding="utf-8")
    monkeypatch.chdir(launch_dir)
    qapp.setStyleSheet("")

    manager = manager_factory()

    assert Path(manager.themes_dir) == theme_root
    expected["dark"] = expected["dark"].replace("@theme_dir@", theme_root.as_posix())
    assert manager.theme_styles == expected
    assert manager.apply_theme("dark") is True
    assert qapp.styleSheet() == expected["dark"]
    for name in arrow_names:
        assert not QPixmap(str(theme_root / name)).isNull()


def test_initial_default_theme_is_applied_once_and_emits_change(
    manager_factory, qapp
) -> None:
    manager = manager_factory()
    qapp.setStyleSheet("")
    changed = []
    manager.theme_changed.connect(changed.append)

    assert manager.get_current_theme() == "dark"
    assert manager.apply_theme("dark") is True
    assert qapp.styleSheet() == manager.theme_styles["dark"]
    assert changed == ["dark"]

    assert manager.apply_theme("dark") is True
    assert changed == ["dark"]


def test_missing_packaged_themes_keep_dark_and_rainbow_available(
    monkeypatch, tmp_path, manager_factory, qapp
) -> None:
    monkeypatch.setattr(helpers, "__file__", str(tmp_path / "app" / "utils" / "helpers.py"))
    manager = manager_factory()

    assert set(manager.get_available_themes()) == {"dark", "rainbow"}
    assert manager.apply_theme("dark") is True
    assert qapp.styleSheet() == manager.theme_styles["dark"]
    assert "#151813" in qapp.styleSheet()
    assert "#f4f1e5" in qapp.styleSheet()
    assert manager.is_rainbow_active() is False

    assert manager.apply_theme("rainbow") is True
    assert manager.is_rainbow_active() is True
    assert manager.apply_theme("dark") is True
    assert manager.is_rainbow_active() is False
    assert qapp.styleSheet() == manager.theme_styles["dark"]


def _luminance(color: QColor) -> float:
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in (color.redF(), color.greenF(), color.blueF())
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def test_diagnostics_has_readable_text_and_selection_across_themes(manager_factory, qapp):
    from app.gui.diagnostics_dialog import DiagnosticsDialog

    manager = manager_factory()
    colors = QPalette.ColorRole
    original_palette = qapp.palette()
    # Reproduce Windows dark mode while switching the application to Light.
    system_palette = QPalette(original_palette)
    system_palette.setColor(colors.Text, QColor("#ffffff"))
    system_palette.setColor(colors.Base, QColor("#2d2d2d"))
    qapp.setPalette(system_palette)
    dialog = DiagnosticsDialog([])
    try:
        dialog.show()
        for name in _THEME_NAMES + ("animated rainbow",):
            if name == "animated rainbow":
                manager.rainbow_hue = 150
                manager.update_rainbow_colors()
            else:
                assert manager.apply_theme(name)
            qapp.processEvents()
            palette = dialog.report_view.palette()
            for text, background in (
                (colors.Text, colors.Base),
                (colors.HighlightedText, colors.Highlight),
            ):
                darker, lighter = sorted(
                    _luminance(palette.color(role)) for role in (text, background)
                )
                assert (lighter + 0.05) / (darker + 0.05) >= 4.5, name
            if name == "light":
                assert palette.color(colors.Text).lightness() < palette.color(colors.Base).lightness()
    finally:
        dialog.close()
        qapp.setPalette(original_palette)


def test_unreadable_dark_stylesheet_uses_usable_fallback(
    monkeypatch, tmp_path, manager_factory, qapp
) -> None:
    theme_root = tmp_path / "app" / "themes"
    theme_root.mkdir(parents=True)
    (theme_root / "dark.qss").write_bytes(b"\xff\xfe")
    monkeypatch.setattr(helpers, "__file__", str(tmp_path / "app" / "utils" / "helpers.py"))
    manager = manager_factory()

    assert manager.apply_theme("dark") is True
    assert qapp.styleSheet() == manager.theme_styles["dark"]
    assert "#151813" in qapp.styleSheet()
    assert manager.is_rainbow_active() is False
