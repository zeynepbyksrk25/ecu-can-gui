"""Bağlantı koptuğunda kayıt güvenliği ve çökme sonrası kurtarma bildirimi (sahte kopma; gerçek PCAN çıkarmasıyla doğrulanmadı)."""
import json
import os
import time

import pytest

from tests.qt_helpers import dispose


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENECU_VERI_KLASORU", str(tmp_path))
    import app.paths as paths
    monkeypatch.setattr(paths, "_cached", None)
    from app.ui.main_window import MainWindow
    w = MainWindow()
    yield w, tmp_path
    dispose(w)


def test_loss_keeps_recording_requests_sync_and_marks_events(win):
    w, tmp = win
    w.session_tab._on_start()
    rec = w.session_recorder
    assert rec.is_active
    rec._last_sync = time.monotonic()                       # yakın zamanda fsync yapılmış gibi
    w._handle_connection_lost("adaptör yanıt vermiyor", 3.0)
    assert rec.is_active                                    # kayıt kopmayla BİTMEZ
    assert rec._last_sync == 0.0                            # bir sonraki turda fsync istendi
    st = w._seans_state()
    assert st.lost and st.recording and not st.connected
    w.seans_tab.refresh()
    assert not w.seans_tab.loss_banner.isHidden() and "SÜRÜYOR" in w.seans_tab.loss_banner.text()
    assert not w.seans_tab.buttons["rec_start"].isEnabled() and w.seans_tab.buttons["rec_stop"].isEnabled()
    w.session_tab._on_stop()
    path = os.path.join(tmp, "oturum_kayitlari")
    events = [f for f in os.listdir(path) if f.endswith(".events.csv")]
    text = open(os.path.join(path, events[0]), encoding="utf-8").read()
    assert "CAN BAĞLANTISI KOPTU" in text and "kayıt sürüyor" in text
    meta = json.load(open(os.path.join(path, [f for f in os.listdir(path) if f.endswith(".meta.json")][0]), encoding="utf-8"))
    assert meta["status"] == "complete"


def test_recovered_sessions_are_reported_once(win):
    w, tmp = win
    d = os.path.join(tmp, "oturum_kayitlari")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "cokmus.csv"), "w", encoding="utf-8") as f:
        f.write("time,signal,value\n0.0,x,1\n")
    with open(os.path.join(d, "cokmus.meta.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "Çöken test", "status": "recording", "start_unix": time.time() - 3600}, f)
    n0 = len(w.event_log.entries)
    w._seans_check_recovered()
    texts = [e.message if hasattr(e, "message") else str(e) for e in w.event_log.entries[n0:]]
    assert any("Çöken test" in t and "kurtarıldı" in t for t in texts)
    assert os.path.exists(os.path.join(tmp, "kurtarilan_oturumlar.json"))
    n1 = len(w.event_log.entries)
    w._seans_check_recovered()
    assert len(w.event_log.entries) == n1                  # ikinci açılışta tekrar bildirilmez
