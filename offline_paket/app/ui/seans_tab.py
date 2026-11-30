"""Test Seansı: gerçek donanım testinin TEK ekranı (adım çubuğu + göstergeler + trend + kontrol girişleri + kalibrasyon).

Akış (kullanıcının sırası): ① Bağlan → ② Kaydı başlat → ③ Motoru çalıştır → ④ Kalibrasyon → ⑤ Motoru durdur → ⑥ Kaydı bitir.
Bu sayfa İŞ MANTIĞI İÇERMEZ: adım düğmeleri mevcut işlemleri (bağlan, oturum/kayıt, motor anahtarları) çağıran
geri çağrılardır; durumları (bağlı mı, kayıt var mı, motor açık mı) dışarıdan ``state`` sağlayıcısıyla okunur.
Göstergeler/Kontrol Paneli/Kalibrasyon sayfaları mevcut widget'lardır (ikinci bir kopya YOK), burada yeniden konumlanır.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from app import theme  # noqa: E402

STEPS = [
    ("connect", "① Bağlan"),
    ("rec_start", "② Kaydı Başlat"),
    ("motor_start", "③ Motoru Çalıştır"),
    ("calibrate", "④ Kalibrasyon"),
    ("motor_stop", "⑤ Motoru Durdur"),
    ("rec_stop", "⑥ Kaydı Bitir"),
]


@dataclass
class SeansState:
    connected: bool = False
    lost: bool = False
    recording: bool = False
    motor_on: bool = False
    motor_ran: bool = False             # bu kayıtta motor çalıştırıldı (durdurulduysa sıradaki adım: kaydı bitir)
    calibration_ready: bool = False      # CCP çevrimiçi (ya da MIL kalibrasyon kanalı hazır)
    motor_mapped: bool = True            # Motor komut sinyalleri eşlenmiş mi
    rec_text: str = ""


def step_status(s: SeansState) -> dict:
    """Her adım için (etkin mi, neden etkin değil, sıradaki adım mı). Saf işlev: testlenir."""
    out = {}
    out["connect"] = (True, "", not s.connected)
    out["rec_start"] = (s.connected and not s.recording,
                        "" if s.connected else "Önce bağlanın" if not s.recording else "Kayıt zaten açık",
                        s.connected and not s.recording)
    out["motor_start"] = (s.connected and not s.motor_on and s.motor_mapped,
                          "" if s.motor_on else "Önce bağlanın" if not s.connected
                          else "Motor komutları Eşleşmeler'de tanımlı değil" if not s.motor_mapped else "",
                          s.connected and s.recording and not s.motor_on and not s.motor_ran)
    out["calibrate"] = (s.connected and s.calibration_ready,
                        "" if s.connected and s.calibration_ready else "Önce bağlanın" if not s.connected
                        else "CCP bağlı değil", s.motor_on)
    out["motor_stop"] = (s.motor_on, "" if s.motor_on else "Motor çalışmıyor", False)
    out["rec_stop"] = (s.recording, "" if s.recording else "Kayıt açık değil", s.recording and s.motor_ran and not s.motor_on and s.connected)
    return out


class SeansTab(QWidget):
    """Gövde: üstte adım çubuğu, ortada [göstergeler | trend], altta [kontrol girişleri | kalibrasyon]."""

    def __init__(self, gauges: QWidget, trend: QWidget, controls: QWidget, calibration: QWidget):
        super().__init__()
        self.setObjectName("seansTab")
        self._handlers: dict = {}
        self._provider = lambda: SeansState()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)

        self.setStyleSheet(
            "QPushButton#seansStep { font-weight:600; padding:4px 12px; }"
            f"QPushButton#seansStep[done=\"true\"] {{ background:{theme.OK_WEAK}; border:1px solid {theme.OK}; color:{theme.OK}; }}"
            f"QPushButton#seansStep[next=\"true\"] {{ background:{theme.MODAS_ORANGE}; border:1px solid {theme.MODAS_ORANGE_LINE};"
            f" color:{theme.INK}; }}"
            f"QPushButton#seansStep:disabled {{ color:{theme.INK_3}; }}"
            "QLabel#seansStatus { font-weight:700; }")
        bar = QFrame()
        bar.setObjectName("seansBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(6)
        self.buttons: dict[str, QPushButton] = {}
        for i, (key, text) in enumerate(STEPS):
            b = QPushButton(text)
            b.setObjectName("seansStep")
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _c=False, k=key: self._run(k))
            self.buttons[key] = b
            bl.addWidget(b)
            if i < len(STEPS) - 1:
                arrow = QLabel("›")
                arrow.setObjectName("mutedSmall")
                bl.addWidget(arrow)
        bl.addStretch(1)
        self.status_label = QLabel("")
        self.status_label.setObjectName("seansStatus")
        bl.addWidget(self.status_label)
        lay.addWidget(bar)

        self.loss_banner = QLabel("")
        self.loss_banner.setObjectName("seansLoss")
        self.loss_banner.setWordWrap(True)
        self.loss_banner.setStyleSheet(
            f"QLabel#seansLoss {{ background:{theme.DANGER_BG}; color:{theme.DANGER}; border:1px solid {theme.DANGER_LINE};"
            " border-radius:6px; padding:6px 10px; font-weight:600; }")
        self.loss_banner.hide()
        lay.addWidget(self.loss_banner)

        # Sol sütun: üstte göstergeler, altta [Kontrol girişleri | Kalibrasyon] sekmeleri; sağ sütun: tam boy trend.
        self.work_tabs = QTabWidget()
        self.work_tabs.addTab(controls, "Kontrol Girişleri")
        self.work_tabs.addTab(calibration, "Kalibrasyon")
        left = QSplitter(Qt.Vertical)
        left.addWidget(gauges)
        left.addWidget(self.work_tabs)
        left.setStretchFactor(0, 4)
        left.setStretchFactor(1, 5)
        main = QSplitter(Qt.Horizontal)
        main.addWidget(left)
        main.addWidget(trend)
        main.setStretchFactor(0, 6)
        main.setStretchFactor(1, 5)
        main.setSizes([1000, 560])
        left.setSizes([380, 480])
        self.calibration_pane = calibration
        self.controls_pane = controls
        self.left_split, self.main_split = left, main
        lay.addWidget(main, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    # ---- bağlantı --------------------------------------------------------------------------
    def set_handlers(self, handlers: dict):
        self._handlers = dict(handlers)

    def set_state_provider(self, fn):
        self._provider = fn
        self.refresh()

    def _run(self, key: str):
        fn = self._handlers.get(key)
        if fn is not None:
            fn()
        self.refresh()

    def refresh(self):
        s = self._provider()
        st = step_status(s)
        for key, (enabled, why, nxt) in st.items():
            b = self.buttons[key]
            b.setEnabled(enabled)
            b.setToolTip(why)
            b.setProperty("next", bool(nxt and enabled))
            b.setProperty("done", self._done(key, s))
            b.style().unpolish(b)
            b.style().polish(b)
        self.buttons["connect"].setText("① Bağlantıyı Kes" if s.connected else "① Bağlan")
        parts = ["● Bağlı" if s.connected else ("● BAĞLANTI KOPTU" if s.lost else "○ Bağlı değil")]
        parts.append(s.rec_text or ("● REC" if s.recording else "REC yok"))
        parts.append("Motor: ÇALIŞIYOR" if s.motor_on else "Motor: durdu")
        self.status_label.setText("   │   ".join(parts))
        if s.lost:
            self.loss_banner.setText("Bağlantı koptu — kayıt " + ("SÜRÜYOR, veri diske yazılıyor; bağlantı gelince otomatik "
                                     "yeniden bağlanılacak." if s.recording else "açık değil."))
            self.loss_banner.show()
        else:
            self.loss_banner.hide()

    @staticmethod
    def _done(key: str, s: SeansState) -> bool:
        return {"connect": s.connected, "rec_start": s.recording, "motor_start": s.motor_on}.get(key, False)

    def focus_calibration(self):
        self.work_tabs.setCurrentWidget(self.calibration_pane)

    def focus_controls(self):
        self.work_tabs.setCurrentWidget(self.controls_pane)


def make_tabs(*pairs) -> QTabWidget:
    tabs = QTabWidget()
    for w, title in pairs:
        tabs.addTab(w, title)
    return tabs
