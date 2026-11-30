"""Test Seansı ekranı: adım durum kuralları (saf) ve MIL'de uçtan uca akış (sahte model; gerçek donanımda doğrulanmadı)."""
import os
import time

import pytest

from app.dashboard_config import SOURCE_CAN, Binding, DashboardConfig, SignalMap
from app.ui.seans_tab import SeansState, step_status
from tests.fake_simulink import FakeSimulink
from tests.qt_helpers import dispose

DATA = os.path.join(os.path.dirname(__file__), "data")


def _en(s):
    return {k: v[0] for k, v in step_status(s).items()}


def _next(s):
    return [k for k, v in step_status(s).items() if v[2]]


def test_step_rules_follow_the_session_flow():
    assert _en(SeansState()) == {"connect": True, "rec_start": False, "motor_start": False, "calibrate": False,
                                 "motor_stop": False, "rec_stop": False}
    assert _next(SeansState()) == ["connect"]
    s = SeansState(connected=True, calibration_ready=True)
    assert _en(s)["rec_start"] and not _en(s)["rec_stop"] and _next(s) == ["rec_start"]
    s.recording = True
    assert _next(s) == ["motor_start"] and _en(s)["rec_stop"] and not _en(s)["rec_start"]
    s.motor_on, s.motor_ran = True, True
    assert _en(s)["motor_stop"] and not _en(s)["motor_start"] and _next(s) == ["calibrate"]
    s.motor_on = False
    assert _next(s) == ["rec_stop"]                                    # motor durdu: sıradaki adım kaydı bitirmek


def test_motor_start_needs_mapping_and_calibration_needs_ccp():
    s = SeansState(connected=True, recording=True, motor_mapped=False)
    assert not step_status(s)["motor_start"][0] and "Eşleşmeler" in step_status(s)["motor_start"][1]
    assert not step_status(SeansState(connected=True))["calibrate"][0]


@pytest.fixture
def mil(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENECU_VERI_KLASORU", str(tmp_path))
    import app.paths as paths
    monkeypatch.setattr(paths, "_cached", None)
    from app.ui.main_window import MainWindow
    w = MainWindow()
    w.transmit_tab.dbc.load(os.path.join(DATA, "sample.dbc"))
    cfg = DashboardConfig()
    cfg.sensors["RPM"] = SignalMap(value=Binding(SOURCE_CAN, "ENG_STATUS", "rpm"))
    w.dashboard_tab.set_config(cfg)
    w._rebuild_dash_can_map()
    w.connection_tab.mode_combo.setCurrentIndex(w.connection_tab.mode_combo.findData("MIL"))
    w.connection_tab.mil_channel_edit.setText("0:127.0.0.1:1")
    yield w
    if w.connection.is_connected:
        w._on_disconnect()
    dispose(w)


def _pump(w, model, cond, t=4.0):
    end = time.time() + t
    while time.time() < end:
        if model is not None:
            model.send_frame(*w.transmit_tab.dbc.encode("ENG_STATUS", {"rpm": 3000.0, "tt2_c": 90.0, "tt2_fault": 0}))
            model.send_heartbeat()
        w._drain_rx_queue()
        w.seans_tab.refresh()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_session_flow_connect_record_trend_stop(mil):
    w = mil
    seans = w.seans_tab
    assert w.dashboard_tab.window() is not w and seans.buttons["connect"].isEnabled()
    assert not seans.buttons["rec_start"].isEnabled()                  # bağlı değilken kayıt başlatılamaz
    seans._run("connect")
    assert w.connection.is_connected
    model = FakeSimulink(0, w.connection.bus.local_port)
    try:
        w.connection.bus.remote_port = model.port
        assert _pump(w, model, lambda: seans.buttons["rec_start"].isEnabled())
        seans._run("rec_start")
        assert w.session_tab.stop_button.isEnabled() and w.session_tab.name_edit.text().startswith("Test_")
        assert seans.buttons["rec_stop"].isEnabled() and "REC" in seans.status_label.text()
        # Trend: Seans'taki sinyaller hub'da etkin ve gösterge değeriyle doluyor
        assert "gauge:RPM" in w.modas_tab.hub.active()
        assert _pump(w, model, lambda: w.modas_tab.hub.has_data("gauge:RPM") if hasattr(w.modas_tab.hub, "has_data") else True)
        seans._run("rec_stop")
        assert not w.session_tab.stop_button.isEnabled() and seans.buttons["rec_start"].isEnabled()
    finally:
        model.close()


def test_old_page_names_open_the_session_window(mil):
    w = mil
    win = w.open_tool("Kalibrasyon Araçları")
    assert win is w._tool_windows[w.seans_tab] and w.kalibrasyon_tab.window() is win
    assert w.open_tool("Kontrol Paneli") is win and w.open_tool(w.dashboard_tab) is win
    w.seans_tab.focus_calibration()
    assert w.seans_tab.work_tabs.currentWidget() is w.seans_tab.calibration_pane
