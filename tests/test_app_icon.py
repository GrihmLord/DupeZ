"""Desktop branding is readable in Qt and resolves from the application bundle."""

import os
from pathlib import Path
from shutil import copyfile
import sys

import pytest
from PyQt6.QtWidgets import QApplication

from app.gui.app_icon import load_app_icon
from app.utils import helpers


ROOT = Path(__file__).resolve().parents[1]
CORE_SIZES = {(size, size) for size in (16, 24, 32, 48, 64, 128, 256)}


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("frozen", [False, True], ids=["source", "frozen"])
def test_icon_uses_the_application_bundle_from_another_directory(qapp, tmp_path, monkeypatch, frozen):
    if frozen:
        bundle_app = tmp_path / "bundle" / "app"
        icon_dir = bundle_app / "resources"
        icon_dir.mkdir(parents=True)
        copyfile(ROOT / "app/resources/dupez.ico", icon_dir / "dupez.ico")
        monkeypatch.setattr(helpers, "__file__", str(bundle_app / "utils" / "helpers.py"))
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(bundle_app.parent), raising=False)

    launch_dir = tmp_path / "launch"
    decoy = launch_dir / "app" / "resources"
    decoy.mkdir(parents=True)
    (decoy / "dupez.ico").write_bytes(b"not an icon")
    monkeypatch.chdir(launch_dir)

    icon = load_app_icon()
    assert CORE_SIZES <= {(size.width(), size.height()) for size in icon.availableSizes()}
    for width, height in CORE_SIZES:
        pixmap = icon.pixmap(width, height)
        assert (pixmap.width(), pixmap.height()) == (width, height)
        assert pixmap.hasAlphaChannel()


def test_icon_uses_packaged_fallbacks_when_primary_is_unreadable(qapp, tmp_path, monkeypatch):
    bundle_app = tmp_path / "bundle" / "app"
    icon_dir = bundle_app / "resources"
    assets = bundle_app / "assets"
    icon_dir.mkdir(parents=True)
    assets.mkdir()
    monkeypatch.setattr(helpers, "__file__", str(bundle_app / "utils" / "helpers.py"))

    (icon_dir / "dupez.ico").write_bytes(b"invalid ico")
    assert load_app_icon().isNull()

    copyfile(ROOT / "app/assets/icon.ico", assets / "icon.ico")
    assert len(load_app_icon().availableSizes()) > 1

    copyfile(ROOT / "app/resources/dupez.png", icon_dir / "dupez.png")
    assert [(size.width(), size.height()) for size in load_app_icon().availableSizes()] == [(256, 256)]
