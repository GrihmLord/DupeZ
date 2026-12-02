"""Map status follows readiness; a configured GPU tier is not availability."""

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6 import sip
from PyQt6.QtWidgets import QApplication, QMainWindow, QStackedWidget

from app.gui.dashboard import DupeZDashboard


@pytest.fixture
def window(monkeypatch):
    application = QApplication.instance() or QApplication([])
    monkeypatch.setenv("DUPEZ_MAP_RENDERER_TIER", "tier1_hw")
    dashboard = DupeZDashboard.__new__(DupeZDashboard)
    QMainWindow.__init__(dashboard)
    dashboard.map_view = SimpleNamespace(webengine_status="unavailable", webengine_ready=False,
                                         manual_url_ready=True)
    dashboard.view_stack = QStackedWidget(dashboard)
    dashboard.nav_buttons = []
    dashboard._setup_status_bar()
    yield dashboard
    sip.delete(dashboard)
    application.processEvents()


def test_manual_fallback_overrides_configured_gpu_at_startup(window):
    assert window._gpu_tier_label.text().strip() == "Map: Manual URL"
    assert "manually" in window._gpu_tier_label.toolTip()
    assert window._gpu_tier_label.accessibleDescription() == window._gpu_tier_label.toolTip()


@pytest.mark.parametrize("state,ready,expected", [
    ("deferred", False, "Not loaded"), ("initializing", False, "Starting"),
    ("loading", False, "Loading"), ("ready", True, "GPU"),
    ("ready", False, "Unavailable"), ("failed", False, "Failed"),
    ("crashed", False, "Crashed"), ("unavailable", False, "Unavailable"),
])
def test_navigation_updates_status_without_claiming_false_readiness(window, state, ready, expected):
    window.map_view.manual_url_ready = False
    window.map_view.webengine_status = state
    window.map_view.webengine_ready = ready
    window._on_map_webengine_status(state)
    assert window._gpu_tier_label.text().strip() == "Map: " + expected


def test_periodic_refresh_catches_fallback_mounted_after_unavailable_signal(window):
    window.map_view.manual_url_ready = False
    window._on_map_webengine_status("unavailable")
    assert window._gpu_tier_label.text().strip() == "Map: Unavailable"
    window.map_view.manual_url_ready = True
    window.controller = None
    window._update_status_bar()
    assert window._gpu_tier_label.text().strip() == "Map: Manual URL"


def test_renderer_label_only_applies_to_ready_browser_and_clears_after_failure(window, monkeypatch):
    window.map_view.webengine_status = "ready"
    window.map_view.webengine_ready = True
    monkeypatch.setenv("DUPEZ_MAP_RENDERER_TIER", "tier3_cpu")
    window._on_map_webengine_status("ready")
    assert window._gpu_tier_label.text().strip() == "Map: CPU"
    monkeypatch.setenv("DUPEZ_MAP_RENDERER_TIER", "unknown")
    window._on_map_webengine_status("ready")
    assert window._gpu_tier_label.text().strip() == "Map: Ready"
    window.map_view.webengine_status = "crashed"
    window.map_view.webengine_ready = False
    window._on_map_webengine_status("crashed")
    assert window._gpu_tier_label.text().strip() == "Map: Crashed"


def test_view_switch_rechecks_fallback_and_early_refresh_is_inert(window):
    window.map_view.manual_url_ready = False
    window.switch_view(1)
    assert window._gpu_tier_label.text().strip() == "Map: Unavailable"
    label = window._gpu_tier_label
    del window._gpu_tier_label
    window._refresh_map_status()
    window._gpu_tier_label = label
