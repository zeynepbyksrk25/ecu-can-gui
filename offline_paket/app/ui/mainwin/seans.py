"""Test Seansı ekranının MainWindow tarafı: mevcut sayfaları tek ekranda birleştirir, adım düğmelerini mevcut işlemlere bağlar.

İş mantığı YENİ DEĞİLDİR: bağlan/kes → ConnectionTab düğmeleri, kayıt → SessionTab (oturum = kayıt), motor → Dashboard
anahtarları (eşlenen sinyallere komut yazar), kalibrasyon → Kalibrasyon sayfası. Burada yalnızca yerleşim ve durum okuma var."""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from app.gauge_keys_compat import DEFAULT_TREND_SIGNALS
from app.ui.modas.scope import ScopeWindow
from app.ui.seans_tab import SeansState, SeansTab


class SeansMixin:

    def _build_seans(self):
        """Mevcut sayfa widget'larını (Test Tezgâhı göstergeleri, Kontrol Paneli, Kalibrasyon) ve bir trend panelini tek
        ekranda birleştirir. Widget'lar kopyalanmaz: aynı nesneler, yeni konumda."""
        hub = self.modas_tab.hub
        self._seans_scope = ScopeWindow("Seans Trendi", hub)
        sc = self._seans_scope
        sc.pick_requested.connect(lambda: self.modas_tab.pick_signals(sc))
        sc.math_requested.connect(lambda sid: self.modas_tab.edit_math(sc, sid or None))
        sc.math_delete_requested.connect(self.modas_tab.delete_math)
        sc.csv_open_requested.connect(lambda: self.modas_tab.open_csv(sc))
        sc.csv_export_requested.connect(self.modas_tab.export_csv)
        body = sc.widget()
        sc.setWidget(None)                         # gövde Seans içine taşınır; ScopeWindow (zamanlayıcı sahibi) gizli kalır
        sc.add_signals(DEFAULT_TREND_SIGNALS)
        self.modas_tab.extra_scopes = [sc]          # hub, Seans trendindeki sinyalleri de etkin sayar
        sc.changed.connect(self.modas_tab._sync_hub)
        self.modas_tab._sync_hub()
        sc._timer.timeout.disconnect()             # ScopeWindow gizli kaldığı için kendi zamanlayıcısı çizmez: gövde görünürken biz çizeriz
        sc._timer.timeout.connect(lambda: body.isVisible() and not sc._frozen and sc.panel.refresh(sc._span, False))
        trend = QFrame()
        trend.setObjectName("seansCard")
        tl = QVBoxLayout(trend)
        tl.setContentsMargins(0, 0, 0, 0)
        title = QLabel("CANLI TREND")
        title.setObjectName("rowName")
        tl.addWidget(title)
        tl.addWidget(body, 1)
        self._seans_trend_body = body
        self.seans_tab = SeansTab(self._make_scrollable_page(self.dashboard_tab), trend,
                                  self._make_scrollable_page(self.control_panel_tab),
                                  self._make_scrollable_page(self.kalibrasyon_tab))
        self.seans_tab.set_handlers({
            "connect": self._seans_connect, "rec_start": self._seans_rec_start, "motor_start": self._seans_motor_start,
            "calibrate": self.seans_tab.focus_calibration, "motor_stop": self._seans_motor_stop,
            "rec_stop": self._seans_rec_stop})
        self.seans_tab.set_state_provider(self._seans_state)
        QTimer.singleShot(1500, self._seans_check_recovered)

    # ---- durum -----------------------------------------------------------------------------
    def _seans_state(self) -> SeansState:
        dt, st = self.dashboard_tab, self.session_tab
        recording = st.stop_button.isEnabled()
        rec_text = ""
        if recording and getattr(st, "_started_at", None):
            e = int(time.time() - st._started_at)
            rec_text = f"● REC {e // 3600:02d}:{e % 3600 // 60:02d}:{e % 60:02d}"
        lost = bool(getattr(self, "_conn_lost", False))
        motor_on = bool(dt.start_button.isChecked())
        if not recording:
            self._seans_motor_ran = False
        elif motor_on:
            self._seans_motor_ran = True
        return SeansState(motor_ran=bool(getattr(self, "_seans_motor_ran", False)),
            connected=bool(self.connection.is_connected) and not lost, lost=lost, recording=recording,
            motor_on=motor_on,
            calibration_ready=self.ccp_client is not None,
            motor_mapped=bool(dt.config.motor_start.binding.is_set), rec_text=rec_text)

    # ---- adım işleyicileri (mevcut işlemleri çağırır) ------------------------------------------
    def _seans_connect(self):
        tab = self.connection_tab
        if self.connection.is_connected:
            tab.disconnect_button.click()
        else:
            tab.connect_button.click()

    def _seans_rec_start(self):
        st = self.session_tab
        if not st.name_edit.text().strip():
            st.name_edit.setText("Test_" + time.strftime("%Y%m%d_%H%M"))
        if st.start_button.isEnabled():
            st._on_start()

    def _seans_rec_stop(self):
        if self.session_tab.stop_button.isEnabled():
            self.session_tab._on_stop()

    def _seans_motor_start(self):
        if not self.dashboard_tab.start_button.isChecked():
            self.dashboard_tab.start_button.click()

    def _seans_motor_stop(self):
        if not self.dashboard_tab.stop_button.isChecked():
            self.dashboard_tab.stop_button.click()

    def _seans_check_recovered(self):
        """Açılışta: önceki çalışmada beklenmedik kapanan (çökme/güç kesilmesi) oturumları bir kez bildirir. Kayıt dosyaları
        zaten diske yazılmıştır (düzenli flush/fsync); oturum listesinde "kurtarıldı" olarak görünür ve analize açılabilir."""
        from app.paths import data_path
        from app.persist import atomic_write_json, load_json
        from app.session_export import list_sessions
        try:
            sessions = [s for s in list_sessions(data_path("oturum_kayitlari")) if s["status"] == "recovered"]
            ack_path = data_path("kurtarilan_oturumlar.json")
            ack = set(load_json(ack_path, {}, dict).get("ack", []))
            fresh = [s for s in sessions if s["path"] not in ack]
            if not fresh:
                return
            names = ", ".join(s["name"] for s in fresh[:3]) + (" …" if len(fresh) > 3 else "")
            self._log_event("OTURUM", f"Önceki çalışmada beklenmedik kapanan {len(fresh)} kayıt bulundu (kurtarıldı): {names}")
            self.statusBar().showMessage(f"{len(fresh)} kayıt önceki çalışmada beklenmedik kapanmış; Tanılama › Kayıtlı oturumlar'da "
                                         "'kurtarıldı' olarak açılabilir.", 15000)
            atomic_write_json(ack_path, {"ack": sorted(ack | {s["path"] for s in fresh})})
        except Exception:  # noqa: BLE001 - açılışı engellemesin
            import logging
            logging.getLogger(__name__).exception("Kurtarılan oturum denetimi başarısız")
