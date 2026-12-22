# -*- coding: utf-8 -*-
"""Konsey motoru: 5 motor x 6 zaman dilimi oylarını birleştirip sanal portföyü yönetir.

Kâr odaklı uyum (adaptif ağırlık) iki katmanlıdır ve aynı veriyle çalışan 'gölge' portföylere dayanır:
  * Motorlar  : her motor kendi gölge portföyünde tek başına işlem yapar; son N günde kazandıranın
                Konsey'deki oyu artar.
  * Zaman dilimleri: 5 dk, 15 dk, 1 saat, 2 saat, 4 saat ve günlük oylarla ayrı ayrı (kendi ATR'leriyle)
                işlem yapan gölge portföyler; son N günde kazandıran zaman diliminin ağırlığı artar.
Emirler taban zaman diliminin (5 dk) bir sonraki barının açılışında gerçekleşir, stoplar 5 dk barlarda izlenir.
Gerçek (sanal) portföy yalnız islem_bas_T anından sonra işlem yapar; gölgeler öncesinden ısınır.
"""
from __future__ import annotations

import math
import time
from bisect import bisect_left, bisect_right
from datetime import datetime

from .motorlar import MOTORLAR, sinyal_hesapla
from .portfoy import Portfoy
from .veri import tarih_str, gun_no, TZ

ZAMAN_DILIMLERI = ["1m", "5m", "15m", "1h", "2h", "4h", "1d"]
TF_SIRA = {tf: i for i, tf in enumerate(ZAMAN_DILIMLERI)}
TF_AD = {"1m": "1 dk", "5m": "5 dk", "15m": "15 dk", "1h": "1 saat", "2h": "2 saat", "4h": "4 saat", "1d": "Günlük"}
ISINMA_GUN = {"1d": 130}   # gösterge ısınması için başlangıçtan önce tutulacak takvim günü (varsayılan 70)


def _son(seri, n=None, t0=None):
    """Seriyi son n bara ve/veya t0 anından sonrasına kırp (bellek ve hız)."""
    k = 0
    if t0 is not None:
        k = bisect_left(seri.ts, t0)
    if n is not None and len(seri) - k > n:
        k = len(seri) - n
    return seri if k == 0 else seri.dilim(k)


def _nan(x):
    return x is None or x != x


class Konsey:
    def __init__(self, ayar):
        self.ayar = ayar
        W = ayar.get("zaman_dilimleri") or {"1h": 1.0}
        oy = [tf for tf, w in W.items() if float(w) > 0 and tf in TF_SIRA]
        # oy vermeyip yalnız gölge portföyde yarışan zaman dilimleri (ör. 5 dk ve günlük): kazandırırsa
        # uyumlu ağırlık açıkken oy hakkı kazanır, kapalıyken panelde karşılaştırma için izlenir
        golge = [tf for tf in (ayar.get("golge_tfler") or []) if tf in TF_SIRA and tf not in oy]
        self.oy_tfler = sorted(oy + golge, key=TF_SIRA.get)
        atr_tf = ayar.get("atr_zaman_dilimi", "4h")
        taban = ayar.get("taban_tf", "5m")
        oy_sirali = sorted(oy, key=TF_SIRA.get)
        if oy_sirali and TF_SIRA[oy_sirali[0]] < TF_SIRA.get(taban, 1):
            taban = oy_sirali[0]      # oy veren en kısa zaman dilimi tabandan kısaysa taban odur
        self.taban = taban if TF_SIRA.get(taban, 3) <= TF_SIRA["1h"] else "1h"
        # taban (emir/stop) zaman dilimi her zaman veride tutulur
        self.tfler = sorted(set(self.oy_tfler) | {"1h", "2h", "4h", atr_tf, self.taban}, key=TF_SIRA.get)
        self.portfoyler = {"konsey": Portfoy("konsey", ayar)}
        for m in MOTORLAR:
            self.portfoyler[m] = Portfoy(m, ayar)
        self.tf_golge = len(self.oy_tfler) > 1
        if self.tf_golge:
            for tf in self.oy_tfler:
                p = Portfoy("tf_" + tf, ayar)
                p.atr_tf = tf
                self.portfoyler["tf_" + tf] = p
        self.savunma_set = set(self.savunma_varliklari(ayar)) | self.FONLAR
        self.agirlik = {m: 1.0 / len(MOTORLAR) for m in MOTORLAR}
        self.agirlik_gecmis = []
        self.tf_agirlik = self._tf_onsel()
        self.tf_agirlik_gecmis = []
        self.tf_ilk = {}            # zaman diliminin ilk oy verdiği an (verisi olmayan dilim yarışa girmez)
        self.son_T = None
        self.baslangic_T = None
        self.islem_bas_T = None     # gerçek portföyün ilk işlem anı (None: baştan)
        self.gun = None
        self.gun_sira = 0
        self.endeks_bas = None
        self.endeks_noktalar = []
        self.son_skorlar = {}
        self.son_endeks_ok = True
        self.secici_puan = {}       # sembol -> {p, sira, neden, ...} (robot/secici.py)
        self.secici_piyasa = {}
        self.secici_T = None
        self.veri = {}
        self.sig = {}
        self.endeks = None
        self.endeks_sig = None
        self.olaylar = []

    # Borsa yatırım fonları (altın, gümüş, faiz): hisse sinyaliyle alınmaz, yalnız savunma kuralıyla
    FONLAR = {"GLDTR", "ZGOLD", "APGLD", "ISGLK", "GMSTR", "OPTLR", "ZTLRF", "ZTLRK", "NPTLR"}
    # SPK açığa satış yasakları: 6 Şubat 2023 depremlerinden 2 Ocak 2025'e (sonra yalnız BIST 50 serbest),
    # 24 Mart - 29 Ağustos 2025, 2 Mart - 26 Haziran 2026
    KISA_YASAK = [(0.0, datetime(2025, 1, 2, tzinfo=TZ).timestamp()),
                  (datetime(2025, 3, 24, tzinfo=TZ).timestamp(), datetime(2025, 9, 1, tzinfo=TZ).timestamp()),
                  (datetime(2026, 3, 2, tzinfo=TZ).timestamp(), datetime(2026, 6, 29, tzinfo=TZ).timestamp())]

    @staticmethod
    def savunma_varliklari(ayar):
        """Düşüş piyasasında boştaki paranın gittiği borsa yatırım fonları (hisse gibi alınıp satılır).
        Savunma kapalıyken de hisse adayı sayılmazlar."""
        return [s for s in (ayar.get("savunma_altin"), ayar.get("savunma_nakit")) if s]

    def _tf_onsel(self):
        W = self.ayar.get("zaman_dilimleri") or {}
        top = sum(float(W.get(tf, 0)) for tf in self.oy_tfler) or 1.0
        return {tf: float(W.get(tf, 0)) / top for tf in self.oy_tfler}

    # ------------------------------------------------------------ hazırlık
    def hazirla(self, seriler, endeks=None, son_bar=None, bas_T=None, sinyaller=None, endeks_sinyal=None):
        """seriler: sym -> {tf: Seri}. son_bar: canlı modda her seriden son N bar.
        bas_T: simülasyon başlangıcı; bundan önceki ısınma payı dışındaki veri atılır.
        sinyaller: (analiz) önceden hesaplanmış sym -> tf -> sinyal; yalnız kırpma yapılmıyorsa kullanılır."""
        def t0(tf):
            return None if bas_T is None else bas_T - ISINMA_GUN.get(tf, 70) * 86400

        self.veri = {}
        self.sig = {}
        for sym, d in seriler.items():
            if not d or len(d.get("1h") or []) == 0:
                continue
            dd = {}
            for tf in self.tfler:
                s = d.get(tf)
                if s is None:
                    continue
                dd[tf] = _son(s, son_bar, t0(tf))
            if len(dd.get("1h") or []) == 0:
                continue
            self.veri[sym] = dd
            hazir = (sinyaller or {}).get(sym) if son_bar is None and bas_T is None else None
            self.sig[sym] = {tf: (hazir[tf] if hazir and tf in hazir else sinyal_hesapla(s)) for tf, s in dd.items()}
        self.endeks = None
        self.endeks_sig = None
        if endeks and len(endeks.get("1h") or []) > 0:
            self.endeks = {tf: _son(endeks[tf], son_bar, t0(tf)) for tf in ("1h", "4h", "1d", self.taban) if endeks.get(tf) is not None}
            if endeks_sinyal and son_bar is None and bas_T is None and "1d" in endeks_sinyal:
                self.endeks_sig = endeks_sinyal
            else:
                self.endeks_sig = {tf: sinyal_hesapla(self.endeks[tf]) for tf in ("1h", "4h", "1d") if tf in self.endeks}
        # likidite: o günden ÖNCEKİ 20 işlem gününün ortalama günlük TL hacmi (kayma maliyeti ve dinamik evren
        # için; geleceği kullanmaz, canlı ve simülasyon aynı sonucu verir)
        self.lik_gun = {}
        for sym, d in self.veri.items():
            s1 = d["1h"]
            gunluk = {}
            for j in range(len(s1)):
                g = gun_no(s1.ts[j])
                gunluk[g] = gunluk.get(g, 0.0) + s1.c[j] * s1.v[j]
            gunler = sorted(gunluk)
            degerler = []
            for k in range(len(gunler)):
                onceki = [gunluk[x] for x in gunler[max(0, k - 20):k]]
                degerler.append(sum(onceki) / len(onceki) if len(onceki) >= 5 else 0.0)
            self.lik_gun[sym] = (gunler, degerler)
        for p in self.portfoyler.values():
            p.likidite = {}
        olaylar = []
        tb = self.taban
        for sym, d in self.veri.items():
            s1 = d["1h"]
            st = d.get(tb) if tb != "1h" else None
            ilk = st.ts[0] if st is not None and len(st) else None
            for i in range(len(s1)):
                if ilk is None or s1.te[i] <= ilk:
                    olaylar.append((s1.te[i], sym, "1h", i))
            if st is not None:
                for i in range(len(st)):
                    olaylar.append((st.te[i], sym, tb, i))
        olaylar.sort()
        self.olaylar = olaylar

    def _olay_serisi(self, d):
        s = d.get(self.taban) if self.taban != "1h" else None
        return s if s is not None and len(s) else d["1h"]

    def ortak_son_T(self, tolerans=3600):
        """Canlı mod: tüm hisselerin kapanmış barlarının ulaştığı ortak an (veri çekim zamanlaması
        farklı olduğunda bir hissenin barı atlanmasın diye). 1 saatten fazla geride kalan hisse
        (işlem durdurma, sığ hisse vb.) beklenmez."""
        sonlar = []
        for d in self.veri.values():
            s = self._olay_serisi(d)
            if len(s):
                sonlar.append(s.te[-1])
        if not sonlar:
            return None
        mx = max(sonlar)
        return min(t for t in sonlar if t >= mx - tolerans)

    def ilk_T(self):
        return self.olaylar[0][0] if self.olaylar else None

    def son_veri_T(self):
        return self.olaylar[-1][0] if self.olaylar else None

    # ------------------------------------------------------------ yardımcılar
    def _idx(self, seri, T):
        return bisect_right(seri.te, T) - 1

    def _deger(self, sym, tf, ad, T):
        s = self.veri[sym].get(tf)
        if s is None:
            return None
        i = self._idx(s, T)
        if i < 0:
            return None
        v = self.sig[sym][tf][ad][i]
        return None if v != v else v

    def _atr(self, sym, tf, T):
        return self._deger(sym, tf, "atr", T) or self._deger(sym, "1h", "atr", T)

    def _skor(self, sym, T, fiyat):
        W = self.tf_agirlik
        d, sg = self.veri[sym], self.sig[sym]
        aktif = self._aktif()
        motor_top = {m: 0.0 for m in MOTORLAR}
        motor_w = {m: 0.0 for m in MOTORLAR}
        tf_skor = {}
        for tf in self.oy_tfler:
            w = W.get(tf, 0.0)
            s = d.get(tf)
            i = self._idx(s, T) if s is not None else -1
            if i < 0:
                tf_skor[tf] = None
                continue
            ust, alt = 0.0, 0.0
            sgt = sg[tf]
            for m in MOTORLAR:
                v = sgt[m][i]
                if v != v:
                    continue
                if w > 0:
                    motor_top[m] += w * v
                    motor_w[m] += w
                if m in aktif:
                    ust += self.agirlik[m] * v
                    alt += self.agirlik[m]
            tf_skor[tf] = (ust / alt) if alt > 0 else None
            if tf not in self.tf_ilk and alt > 0:
                self.tf_ilk[tf] = T
        motor_skor = {m: (motor_top[m] / motor_w[m] if motor_w[m] > 0 else None) for m in MOTORLAR}
        ust = sum(self.agirlik[m] * s for m, s in motor_skor.items() if s is not None and m in aktif)
        alt = sum(self.agirlik[m] for m, s in motor_skor.items() if s is not None and m in aktif)
        konsey = ust / alt if alt > 0 else None

        rejim = True
        if self.ayar.get("rejim_filtresi", True):
            for tf in ("4h", "2h"):
                s = d.get(tf)
                i = self._idx(s, T) if s is not None else -1
                if i >= 0 and not _nan(sg[tf]["ema50"][i]):
                    rejim = s.c[i] > sg[tf]["ema50"][i]
                    break
        atrs = {}
        for tf in set(self.oy_tfler) | {self.ayar.get("atr_zaman_dilimi", "4h")}:
            atrs[tf] = self._atr(sym, tf, T)
        atr = atrs.get(self.ayar.get("atr_zaman_dilimi", "4h"))
        asagi = False
        if self.ayar.get("aciga_satis"):
            for tf in ("4h", "2h"):
                s = d.get(tf)
                i = self._idx(s, T) if s is not None else -1
                if i >= 0 and not _nan(sg[tf]["ema50"][i]):
                    asagi = s.c[i] < sg[tf]["ema50"][i]
                    break
            if asagi and self.ayar.get("goreli_guc_filtresi", False) and self.endeks:
                asagi = self._goreli_guc(sym, T) is False      # BIST100'den zayıf
        if self.ayar.get("goreli_guc_filtresi", False) and rejim and self.endeks:
            rejim = self._goreli_guc(sym, T) is not False
        kap = self._kap(sym, T)
        if kap and konsey is not None:
            konsey = max(-1.0, min(1.0, konsey + float(self.ayar.get("kap_agirlik", 0.2)) * kap))
        return {"konsey": konsey, "motor": motor_skor, "tf": tf_skor, "rejim": rejim, "asagi": asagi,
                "atr": atr, "atrs": atrs, "fiyat": fiyat, "T": T, "kap": kap}

    def _kap(self, sym, T):
        """KAP bildirim etkisi (-1..1); kayıt yoksa 0. Saat başına bir kez hesaplanır."""
        kayit = getattr(self, "kap_kayit", None)
        if not kayit or not self.ayar.get("kap_analizi", True):
            return 0.0
        anah = int(T // 3600)
        if getattr(self, "_kap_anah", None) != anah:
            from .kap import etkiler
            self._kap_tablo = etkiler(kayit, T, int(self.ayar.get("kap_sure_gun", 3)))
            self._kap_anah = anah
        return self._kap_tablo.get(sym, 0.0)

    def _aktif(self):
        """Konsey'de oy kullanan motorlar (kapalı motorlar gölge portföyde çalışmaya devam eder)."""
        a = self.ayar.get("aktif_motorlar") or MOTORLAR
        return set(a)

    def _goreli_guc(self, sym, T, n=20):
        """Hisse son n adet 4 saatlik barda BIST100'den iyi mi? Veri yoksa None."""
        s, e = self.veri[sym].get("4h"), (self.endeks or {}).get("4h")
        if s is None or e is None:
            return None
        i, j = self._idx(s, T), self._idx(e, T)
        if i < n or j < n or not s.c[i - n] or not e.c[j - n]:
            return None
        return s.c[i] / s.c[i - n] > e.c[j] / e.c[j - n]

    def _endeks_gunluk_ust(self, T):
        """BIST100 son kapanmış günlük barı günlük EMA50'nin üstünde mi? Veri yoksa None."""
        if not self.endeks or "1d" not in self.endeks or "1d" not in (self.endeks_sig or {}):
            return None
        s = self.endeks["1d"]
        i = self._idx(s, T)
        if i < 0 or _nan(self.endeks_sig["1d"]["ema50"][i]):
            return None
        return s.c[i] > self.endeks_sig["1d"]["ema50"][i]

    def _endeks_gunluk_oran(self, T):
        """BIST100 son kapanmış günlük kapanışı / günlük EMA50."""
        if not self.endeks or "1d" not in self.endeks or "1d" not in (self.endeks_sig or {}):
            return None
        s = self.endeks["1d"]
        i = self._idx(s, T)
        if i < 0 or _nan(self.endeks_sig["1d"]["ema50"][i]) or not self.endeks_sig["1d"]["ema50"][i]:
            return None
        return s.c[i] / self.endeks_sig["1d"]["ema50"][i]

    def _endeks_kisa_ok(self, T):
        """Açığa satış için BIST100 süzgeci: 4 saatlik EMA50 altında VE 1 saatlik Supertrend aşağı."""
        if not self.endeks or "4h" not in self.endeks or "1h" not in self.endeks:
            return False
        s4 = self.endeks["4h"]
        i = self._idx(s4, T)
        if i < 0 or _nan(self.endeks_sig["4h"]["ema50"][i]):
            return False
        j = self._idx(self.endeks["1h"], T)
        alt4 = s4.c[i] < self.endeks_sig["4h"]["ema50"][i]
        st_asagi = j >= 0 and self.endeks_sig["1h"]["st_yon"][j] == -1
        if self.ayar.get("kisa_genis"):
            # düşüş piyasasında biri yeter; yükseliş piyasasında ikisi birden gerekir
            return (alt4 or st_asagi) if self._endeks_gunluk_ust(T) is False else (alt4 and st_asagi)
        return alt4 and st_asagi

    def _endeks_tam_yukari(self, T):
        """BIST100 4 saatlik EMA50 üstünde VE 1 saatlik Supertrend yukarı."""
        if not self.endeks or "4h" not in self.endeks or "1h" not in self.endeks:
            return False
        s4 = self.endeks["4h"]
        i = self._idx(s4, T)
        if i < 0 or _nan(self.endeks_sig["4h"]["ema50"][i]):
            return False
        j = self._idx(self.endeks["1h"], T)
        return s4.c[i] > self.endeks_sig["4h"]["ema50"][i] and j >= 0 and self.endeks_sig["1h"]["st_yon"][j] == 1

    def _endeks_1s_yukari(self, T):
        if not self.endeks or "1h" not in self.endeks:
            return True
        j = self._idx(self.endeks["1h"], T)
        return j < 0 or self.endeks_sig["1h"]["st_yon"][j] == 1

    def kisa_serbest(self, T):
        return not any(a <= T < b for a, b in self.KISA_YASAK)

    def _endeks_ok(self, T):
        a = self.ayar
        if not a.get("endeks_filtresi", True) or not self.endeks or "4h" not in self.endeks:
            return True
        if a.get("endeks_gunluk_filtre") and self._endeks_gunluk_ust(T) is False:
            return False
        s4 = self.endeks["4h"]
        i = self._idx(s4, T)
        if i >= 0 and not _nan(self.endeks_sig["4h"]["ema50"][i]):
            ust4 = s4.c[i] > self.endeks_sig["4h"]["ema50"][i]
            s1 = self.endeks["1h"]
            j = self._idx(s1, T)
            st1 = j >= 0 and self.endeks_sig["1h"]["st_yon"][j] == 1
            return (ust4 and st1) if a.get("endeks_siki") else (ust4 or st1)
        return True

    def _endeks_kapanis(self, T):
        if not self.endeks:
            return None
        best = None
        for tf in (self.taban, "1h"):
            s = self.endeks.get(tf)
            if s is None:
                continue
            i = self._idx(s, T)
            if i >= 0 and (best is None or s.te[i] > best[0]):
                best = (s.te[i], s.c[i])
        return best[1] if best else None

    @staticmethod
    def _pencere_getiri(p, L):
        g = p.gunler
        gunler = sorted(g)
        if len(gunler) < 5:
            return None
        pencere = gunler[-L:]
        bas = g[pencere[0]]["bas"]
        son = g[pencere[-1]]["son"]
        return (son / bas - 1.0) if bas > 0 else 0.0

    def _agirlik_guncelle(self):
        if not self.ayar.get("adaptif_agirlik", True):
            self.agirlik = {m: 1.0 / len(MOTORLAR) for m in MOTORLAR}
            return
        L = int(self.ayar.get("adaptif_pencere_gun", 20))
        perf = {}
        for m in MOTORLAR:
            r = self._pencere_getiri(self.portfoyler[m], L)
            if r is None:
                return
            perf[m] = r
        tau = 0.02
        mx = max(perf.values())
        ex = {m: math.exp((p - mx) / tau) for m, p in perf.items()}
        top = sum(ex.values())
        E = len(MOTORLAR)
        self.agirlik = {m: 0.5 / E + 0.5 * ex[m] / top for m in MOTORLAR}
        self.agirlik_gecmis.append([self.gun, {m: round(w, 4) for m, w in self.agirlik.items()}])
        if len(self.agirlik_gecmis) > 800:
            self.agirlik_gecmis = self.agirlik_gecmis[-800:]

    def _tf_agirlik_guncelle(self, T):
        """Zaman dilimi ağırlıkları: (1-pay) başlangıç ağırlığı, pay kadarı son N günde kazandırana göre.
        Yarışa yalnız en az N işlem günüdür verisi olan zaman dilimleri girer."""
        onsel = self._tf_onsel()
        if not self.ayar.get("tf_adaptif", True) or not self.tf_golge:
            self.tf_agirlik = onsel
            return
        L = int(self.ayar.get("tf_pencere_gun", 20))
        uygun = [tf for tf in self.oy_tfler if onsel.get(tf, 0) > 0 and tf in self.tf_ilk
                 and T - self.tf_ilk[tf] >= L * 1.4 * 86400]     # yalnız oy veren dilimler yarışır
        if len(uygun) < 2:
            self.tf_agirlik = onsel
            return
        perf = {}
        for tf in uygun:
            r = self._pencere_getiri(self.portfoyler["tf_" + tf], L)
            if r is None:
                return
            perf[tf] = r
        tau = 0.02
        mx = max(perf.values())
        ex = {tf: math.exp((p - mx) / tau) for tf, p in perf.items()}
        top = sum(ex.values())
        havuz = sum(onsel[tf] for tf in uygun)
        pay = min(max(float(self.ayar.get("tf_adaptif_pay", 0.5)), 0.0), 1.0)
        self.tf_agirlik = {tf: ((1 - pay) * onsel[tf] + pay * havuz * ex[tf] / top) if tf in perf else onsel[tf]
                           for tf in self.oy_tfler}
        self.tf_agirlik_gecmis.append([self.gun, {tf: round(w, 4) for tf, w in self.tf_agirlik.items()}])
        if len(self.tf_agirlik_gecmis) > 800:
            self.tf_agirlik_gecmis = self.tf_agirlik_gecmis[-800:]

    # ------------------------------------------------------------ çalıştırma
    def calistir(self, T_son=None, ilerleme=None):
        if not self.olaylar:
            return 0
        bas_i = 0
        if self.son_T is not None:
            bas_i = bisect_right(self.olaylar, (self.son_T, "￿", "", 1 << 60))
        son_i = len(self.olaylar)
        if T_son is not None:
            son_i = bisect_right(self.olaylar, (T_son, "￿", "", 1 << 60))
        if self.baslangic_T is None:
            self.baslangic_T = self.olaylar[bas_i][0] if bas_i < son_i else self.son_T
        adim = 0
        i = bas_i
        toplam = max(1, son_i - bas_i)
        son_bildirim = time.time()
        while i < son_i:
            T = self.olaylar[i][0]
            j = i
            while j < son_i and self.olaylar[j][0] == T:
                j += 1
            self._adim(T, self.olaylar[i:j])
            self.son_T = T
            adim += 1
            i = j
            if ilerleme and time.time() - son_bildirim > 0.5:
                son_bildirim = time.time()
                ilerleme((i - bas_i) / toplam)
        for p in self.portfoyler.values():
            p.gun_guncelle()
        return adim

    def gercek_aktif(self, T):
        return self.islem_bas_T is None or T >= self.islem_bas_T

    def _tavan_taban(self, sym, s, i):
        """Bar tavana (+1) ya da tabana (-1) kilitli mi? Kilitli: bar boyunca fiyat hiç kıpırdamadı ve önceki güne
        göre değişim günlük %10 sınırına dayandı. Tavanda satıcı, tabanda alıcı yoktur: emir gerçekleşmez.
        (Borsanın resmî kapanışı verideki son fiyattan biraz farklı olabildiği için sınır %8,5 alınır.)"""
        if not self.ayar.get("tavan_taban", True):
            return 0
        if not hasattr(self, "_dun"):
            self._dun = {}
        g = gun_no(s.ts[i])
        k = self._dun.get(sym)
        if k is None or k[0] != g:
            j = i - 1
            while j >= 0 and gun_no(s.ts[j]) == g:
                j -= 1
            dun = s.c[j] if j >= 0 else (k[2] if k else 0.0)
            k = self._dun[sym] = [g, dun, s.c[i]]
        k[2] = s.c[i]
        dun = k[1]
        if not dun or s.h[i] - s.l[i] > 1e-6 * s.h[i]:
            return 0
        o = s.o[i] / dun - 1
        return 1 if 0.085 <= o < 0.13 else (-1 if -0.13 < o <= -0.085 else 0)

    def secici_mi(self):
        return self.ayar.get("strateji") == "secici"

    def robot_puani(self, sym):
        """Robotun al-sat kararında kullandığı puan (-1..1): seçicide sıralama modelinin puanı, yoksa gösterge skoru."""
        x = (getattr(self, "secici_puan", None) or {}).get(sym) if self.secici_mi() else None
        if x:
            return round(2 * x["p"] - 1, 3)
        if self.secici_mi():
            return None
        return ((self.son_skorlar or {}).get(sym) or {}).get("konsey")

    def _endeks_nokta(self, T):
        """Karşılaştırma: BIST100 al-tut (gerçek portföyün başladığı andan itibaren)."""
        ek = self._endeks_kapanis(T)
        if ek:
            if self.endeks_bas is None:
                self.endeks_bas = ek
            deger = round(self.portfoyler["konsey"].sermaye * ek / self.endeks_bas, 2)
            if self.endeks_noktalar and self.endeks_noktalar[-1][0] // 3600 == T // 3600:
                self.endeks_noktalar[-1] = [T, deger]
            else:
                self.endeks_noktalar.append([T, deger])

    def _likidite_yaz(self, T, grup, portfoyler):
        lik = {}
        g0 = gun_no(T)
        for (_, sym, _tf, _i) in grup:
            gl = self.lik_gun.get(sym)
            if gl:
                k = bisect_right(gl[0], g0) - 1
                if k >= 0 and gl[1][k] > 0:
                    lik[sym] = gl[1][k]
        for p in portfoyler:
            if not hasattr(p, "likidite"):
                p.likidite = {}
            p.likidite.update(lik)

    def _adim_secici(self, T, grup):
        """Seçici stratejide 5 dk barları yalnız emirleri gerçekleştirir, stopları izler ve varlık eğrisini yazar;
        al-sat kararı burada değil, robot/secici.py karar() içinde puan sırasına göre verilir."""
        d = tarih_str(T)
        if d != self.gun:
            self.gun = d
            self.gun_sira += 1
        if not self.gercek_aktif(T):
            return
        p = self.portfoyler["konsey"]
        p.gun_sira = self.gun_sira
        p.gun_kontrol(T)
        self._likidite_yaz(T, grup, [p])
        for (_, sym, tf, i) in grup:
            e, ps = p.bekleyen.get(sym), p.poz.get(sym)
            if not e and not ps:
                continue
            s = self.veri[sym][tf]
            # emirden önce açılmış bar emri gerçekleştiremez; alıştan önceki bar stopu tetikleyemez
            if e and e["T"] > s.ts[i]:
                if not ps or ps["T"] > s.ts[i]:
                    continue
                p.bekleyen.pop(sym)
                p.bar_isle(sym, s.o[i], s.h[i], s.l[i], s.c[i], T, None, s.ts[i], self._tavan_taban(sym, s, i))
                if sym in p.poz:
                    p.bekleyen[sym] = e
            elif e or ps["T"] <= s.ts[i]:
                p.bar_isle(sym, s.o[i], s.h[i], s.l[i], s.c[i], T, None, s.ts[i], self._tavan_taban(sym, s, i))
        p.gun_guncelle()
        p.nokta(T)
        self._endeks_nokta(T)

    def _adim(self, T, grup):
        if self.secici_mi():
            return self._adim_secici(T, grup)
        a = self.ayar
        d = tarih_str(T)
        if d != self.gun:
            if self.gun is not None:
                self._agirlik_guncelle()
                self._tf_agirlik_guncelle(T)
            self.gun = d
            self.gun_sira += 1
        gercek = self.gercek_aktif(T)
        aktif_p = [(ad, p) for ad, p in self.portfoyler.items() if ad != "konsey" or gercek]
        for _, p in aktif_p:
            p.gun_sira = self.gun_sira
            p.gun_kontrol(T)
        lik = {}
        g0 = gun_no(T)
        for (_, sym, _tf, _i) in grup:
            gl = self.lik_gun.get(sym)
            if gl:
                k = bisect_right(gl[0], g0) - 1
                if k >= 0 and gl[1][k] > 0:
                    lik[sym] = gl[1][k]
        for p in self.portfoyler.values():
            if not hasattr(p, "likidite"):
                p.likidite = {}
            p.likidite.update(lik)
        # dinamik evren: o gün itibarıyla (geçmiş 20 gün hacmine göre) en likit N hisse
        dn = int(a.get("dinamik_evren", 0) or 0)
        if dn > 0 and getattr(self, "_evren_gun", None) != g0:
            self._evren_gun = g0
            sira = []
            for sym2, gl in self.lik_gun.items():
                if sym2 in self.savunma_set:
                    continue
                k = bisect_right(gl[0], g0) - 1
                if k >= 0 and gl[1][k] >= float(a.get("min_gunluk_hacim_tl", 0)):
                    sira.append((gl[1][k], sym2))
            sira.sort(reverse=True)
            self._evren_set = {x for _, x in sira[:dn]}
            # iki katmanlı evren: en likit 'ana_evren' hisse normal eşikle, geri kalanı yalnız çok güçlü sinyalle (dis_esik)
            na = int(a.get("ana_evren", 0) or 0)
            self._ana_set = {x for _, x in sira[:na]} if 0 < na < dn else None
            # açığa satış yalnız BIST 50 paylarında serbest: o günün en likit 50 hissesi yaklaşık karşılığı
            self._kisa_set = {x for _, x in sira[:int(a.get("kisa_evren", 50) or 50)]}

        # evren dışındaki, hiçbir portföyde pozisyonu/emri olmayan hisseyi işleme (sonucu değiştirmez, hızlandırır)
        if dn > 0:
            tut = set(self._evren_set) | self.savunma_set
            for _, p in aktif_p:
                tut.update(p.poz)
                tut.update(p.bekleyen)
            grup = [g for g in grup if g[1] in tut]

        # 1) yeni barlar: emirler açılışta gerçekleşir, stoplar kontrol edilir
        skorlar = {}
        for (_, sym, tf, i) in grup:
            s = self.veri[sym][tf]
            sk = self._skor(sym, T, s.c[i])
            atrs = sk["atrs"]
            kilit = self._tavan_taban(sym, s, i)
            for _, p in aktif_p:
                p.bar_isle(sym, s.o[i], s.h[i], s.l[i], s.c[i], T, atrs.get(p.atr_tf) or sk["atr"], s.ts[i], kilit)
            skorlar[sym] = sk

        # 2) kararlar
        endeks_ok = self._endeks_ok(T)
        self.son_endeks_ok = endeks_ok
        giris = float(a["giris_esigi"])
        cikis = float(a["cikis_esigi"])
        maks = int(a["max_acik_pozisyon"])
        ayi_maks = int(a.get("ayi_max_pozisyon", 0) or 0)
        ayi = self._endeks_gunluk_ust(T) is False
        if ayi_maks > 0 and ayi:
            maks = min(maks, ayi_maks)          # düşüş piyasasında daha az hisse
        if ayi and a.get("ayi_alim_yok"):
            maks = 0
        durgun_gun = int(a.get("durgun_gun", 0) or 0)
        durgun_r = float(a.get("durgun_r", 0.5))
        evren = self._evren_set if dn > 0 else None
        dis_esik = float(a.get("dis_esik", 0) or 0)
        ana = getattr(self, "_ana_set", None) if (dn > 0 and dis_esik > 0) else None
        if gercek:
            self._emir_gozden_gecir(T, skorlar, cikis, endeks_ok)
        # gün içi işlem: 17:45'te elde ne varsa kapat, 17:00'den sonra yeni pozisyon açma
        gun_ici = bool(a.get("gun_ici"))
        yt = datetime.fromtimestamp(T, TZ)
        dk = yt.hour * 60 + yt.minute
        giris_kapali = gun_ici and dk >= int(a.get("gun_ici_son_giris", 1020))
        if dk < int(a.get("acilis_bekle", 0) or 0):
            giris_kapali = True          # açılış dalgalanması: ilk dakikalarda yeni pozisyon yok
        kosul = a.get("gun_ici_kosul", "hepsi")
        if gun_ici and dk >= int(a.get("gun_ici_kapat", 1065)):
            for _, p in aktif_p:
                for sym, ps in list(p.poz.items()):
                    if ps.get("savunma"):
                        continue
                    if kosul == "kar" and p.acik_kz(sym) <= 0:
                        continue      # zarardaki pozisyon gün sonunda zararına satılmaz; stop / sinyal kuralları sürer
                    e = p.bekleyen.get(sym)
                    if e and e["yon"] == "SAT":
                        continue
                    if e:
                        p.bekleyen.pop(sym)
                    p.emir(sym, "SAT", ps["adet"], "Gün sonu kapanış" if not ps.get("kisa") else "Geri al: gün sonu kapanış", T)
                for sym in [x for x, e in p.bekleyen.items() if e["yon"] in ("AL", "AC")]:
                    p.bekleyen.pop(sym)
        for ad, p in aktif_p:
            if ad == "konsey":
                def S(sk):
                    return sk["konsey"]
            elif ad.startswith("tf_"):
                tfk = ad[3:]

                def S(sk, tfk=tfk):
                    return sk["tf"].get(tfk)
            else:
                def S(sk, ad=ad):
                    return sk["motor"].get(ad)

            for sym, sk in skorlar.items():
                ps = p.poz.get(sym)
                if ps is None or sym in p.bekleyen or sym in self.savunma_set:
                    continue
                s = S(sk)
                if ps.get("kisa"):
                    # açığa satış: skor yukarı dönünce ya da BIST100 düşüş trendinden çıkınca geri al
                    if s is not None and s >= -cikis:
                        p.emir(sym, "SAT", ps["adet"], "Geri al: sinyal (skor %.2f)" % s, T, s)
                    elif (self._endeks_tam_yukari(T) if a.get("kisa_genis") else not ayi):
                        p.emir(sym, "SAT", ps["adet"], "Geri al: BIST100 toparlandı", T, s)
                    elif durgun_gun > 0 and self.gun_sira - ps.get("gi", self.gun_sira) >= durgun_gun:
                        risk = ps["ilk_stop"] - ps["giris"]
                        if risk > 0 and ps["giris"] - sk["fiyat"] < durgun_r * risk:
                            p.emir(sym, "SAT", ps["adet"], "Geri al: durgun (%d gün)" % (self.gun_sira - ps["gi"]), T, s)
                    continue
                if s is not None and s <= cikis:
                    p.emir(sym, "SAT", ps["adet"], "Sinyal (skor %.2f)" % s, T, s)
                elif durgun_gun > 0 and self.gun_sira - ps.get("gi", self.gun_sira) >= durgun_gun:
                    risk = ps["giris"] - ps["ilk_stop"]
                    if risk > 0 and sk["fiyat"] - ps["giris"] < durgun_r * risk:
                        p.emir(sym, "SAT", ps["adet"], "Durgun pozisyon (%d gün)" % (self.gun_sira - ps["gi"]), T, s)
            serbest = float(a.get("serbest_esik", 0) or 0) if ad == "konsey" else 0.0
            if giris_kapali or p.zarar_freni() or p.koruma_engel(T) or (not endeks_ok and serbest <= 0):
                continue
            esik = giris if endeks_ok else max(giris, serbest)   # endeks engelliyken yalnız çok güçlü hisseler
            adaylar = []
            for sym, sk in skorlar.items():
                s = S(sk)
                if s is None or s < esik or not sk["rejim"] or sym in self.savunma_set:
                    continue
                if sym in p.poz or sym in p.bekleyen or p.bekleme.get(sym) == d or p.kilitli(sym, T):
                    continue
                if evren is not None and sym not in evren:
                    continue
                if ana is not None and sym not in ana and s < dis_esik:
                    continue          # düşük hacimli hisse: yalnız çok güçlü sinyalle
                if not sk["atrs"].get(p.atr_tf):
                    continue
                adaylar.append((s, sym))
            adaylar.sort(reverse=True)
            for s, sym in adaylar:
                if p.hisse_sayisi() >= maks:
                    break
                sk = skorlar[sym]
                atr = sk["atrs"][p.atr_tf]
                adet = p.boyut(sk["fiyat"], atr, sym)
                if adet > 0:
                    neden = ("Sinyal (skor %.2f)" if endeks_ok else "Güçlü sinyal, endekse rağmen (skor %.2f)") % s
                    if p.emir(sym, "AL", adet, neden, T, s, sk["fiyat"], atr) and ad == "konsey":
                        p.bekleyen[sym]["gerekce"] = self.gerekce(sk, "sinyal" if endeks_ok else "guclu", T)

        if gercek and not giris_kapali and a.get("aciga_satis") and (ayi or a.get("kisa_genis") or float(a.get("serbest_esik", 0) or 0) > 0):
            self._kisa_gir(T, skorlar, giris)
        if gercek and not giris_kapali and int(a.get("gunluk_min_islem", 0) or 0) > 0:
            self._gunluk_islem(T, skorlar, evren)

        if gercek and a.get("savunma") and self.savunma_set:
            self._savunma(T, skorlar, ayi, endeks_ok)
        elif gercek:      # savunma kapatıldıysa elde kalan fonu sat
            p = self.portfoyler["konsey"]
            for sym in list(p.poz):
                if p.poz[sym].get("savunma") and sym in skorlar and sym not in p.bekleyen:
                    p.emir(sym, "SAT", p.poz[sym]["adet"], "Savunma kapatıldı", T)

        for _, p in aktif_p:
            p.gun_guncelle()
            p.nokta(T)

        # 3) karşılaştırma: BIST100 al-tut (gerçek portföyün başladığı andan itibaren)
        if gercek:
            ek = self._endeks_kapanis(T)
            if ek:
                if self.endeks_bas is None:
                    self.endeks_bas = ek
                deger = round(self.portfoyler["konsey"].sermaye * ek / self.endeks_bas, 2)
                if self.endeks_noktalar and self.endeks_noktalar[-1][0] // 3600 == T // 3600:
                    self.endeks_noktalar[-1] = [T, deger]
                else:
                    self.endeks_noktalar.append([T, deger])

        for sym, sk in skorlar.items():
            self.son_skorlar[sym] = sk

    def gerekce(self, sk, tur, T):
        """Emrin nedeni: hangi zaman dilimlerinin puanı ve ağırlığı, hangi yöntemler, piyasa durumu."""
        r = lambda x: None if x is None or x != x else round(float(x), 3)
        return {"tur": tur, "kap": round(float(sk.get("kap") or 0), 2), "toplam": r(sk.get("konsey")),
                "tf": {t: r(v) for t, v in (sk.get("tf") or {}).items()},
                "agirlik": {t: round(float(w) * 100) for t, w in self.tf_agirlik.items() if w > 0},
                "motor": {m: r(v) for m, v in (sk.get("motor") or {}).items() if m in self._aktif()},
                "taban": self.taban, "endeks_ok": bool(getattr(self, "son_endeks_ok", True)),
                "ayi": self._endeks_gunluk_ust(T) is False}

    def _emir_gozden_gecir(self, T, skorlar, cikis, endeks_ok, kacma=0.02):
        """Henüz gerçekleşmemiş alım / açığa satış emirlerini yeniden değerlendir; koşul bozulduysa iptal et."""
        p = self.portfoyler["konsey"]
        for sym, e in list(p.bekleyen.items()):
            if e.get("savunma") or e["yon"] not in ("AL", "AC"):
                continue
            sk = skorlar.get(sym)
            if not sk:
                continue
            sc, f, f0 = sk["konsey"], sk["fiyat"], e.get("fiyat")
            neden = None
            if e["yon"] == "AL":
                if sc is None or sc < cikis:
                    neden = "puan düştü (AL %d)" % round(max(0, sc or 0) * 100) if sc is not None and sc >= 0 else "sinyal SAT'a döndü"
                elif f0 and f > f0 * (1 + kacma):
                    neden = "fiyat emirden %%%.1f yukarı kaçtı" % ((f / f0 - 1) * 100)
                elif not endeks_ok and not e["sebep"].startswith(("Günün", "Güçlü")):
                    neden = "BIST100 süzgeci alımı kapattı"
            else:
                if sc is None or sc > -cikis:
                    neden = "satış sinyali zayıfladı" if sc is None or sc <= 0 else "sinyal AL'a döndü"
                elif f0 and f < f0 * (1 - kacma):
                    neden = "fiyat emirden %%%.1f aşağı kaçtı" % ((1 - f / f0) * 100)
            if neden:
                p.iptal(sym, T, neden)

    def _kisa_gir(self, T, skorlar, giris):
        """Düşüş piyasasında BIST 50 (en likit 50) hisselerinde açığa satış: konsey skoru -giriş eşiğinin altında,
        hissenin 4 saatlik trendi aşağı ve BIST100'den zayıf. Ödünç ücreti ve yukarı adım kuralı uygulanır."""
        a = self.ayar
        p = self.portfoyler["konsey"]
        if not self.kisa_serbest(T):
            return
        serbest = float(a.get("serbest_esik", 0) or 0)
        endeks_uygun = self._endeks_kisa_ok(T) and (self._endeks_gunluk_ust(T) is False or a.get("kisa_genis"))
        if not endeks_uygun:
            if serbest <= 0:
                return
            giris = max(giris, serbest)        # endeks düşmüyorken yalnız çok güçlü SAT puanlı hisseler
        derin = float(a.get("kisa_derinlik", 0) or 0)
        if derin > 0:
            o = self._endeks_gunluk_oran(T)
            if o is None or o > 1.0 - derin:      # yalnız BIST100 günlük EMA50'nin bu oran kadar altındayken
                return
        if p.zarar_freni() or p.koruma_engel(T):
            return
        maks = int(a.get("kisa_max_pozisyon", 2) or 0)
        if p.kisa_sayisi() >= maks:
            return
        d = tarih_str(T)
        kume = getattr(self, "_kisa_set", None)
        adaylar = []
        for sym, sk in skorlar.items():
            s = sk["konsey"]
            if s is None or s > -giris or not sk.get("asagi") or sym in self.savunma_set:
                continue
            if kume is not None and sym not in kume:
                continue
            if sym in p.poz or sym in p.bekleyen or p.bekleme.get(sym) == d or p.kilitli(sym, T):
                continue
            if not sk["atrs"].get(p.atr_tf):
                continue
            adaylar.append((s, sym))
        adaylar.sort()
        for s, sym in adaylar:
            if p.kisa_sayisi() >= maks:
                break
            sk = skorlar[sym]
            atr = sk["atrs"][p.atr_tf]
            adet = p.boyut(sk["fiyat"], atr, sym)
            if adet > 0 and p.emir(sym, "AC", adet, ("Açığa satış (skor %.2f)" if endeks_uygun else "Güçlü sinyal, açığa satış (skor %.2f)") % s, T, s, sk["fiyat"], atr):
                p.bekleyen[sym]["gerekce"] = self.gerekce(sk, "kisa" if endeks_uygun else "guclu_kisa", T)
                p.bekleyen[sym]["yukari_adim"] = True

    def _gunluk_islem(self, T, skorlar, evren):
        """Gün içinde hiç işlem olmadıysa saat 15:00'ten sonra en güçlü fırsatı aç: BIST100'ün 1 saatlik
        trendi yukarıysa en yüksek skorlu hisseyi al, aşağıysa (açığa satış serbestse) en zayıfı açığa sat."""
        a = self.ayar
        p = self.portfoyler["konsey"]
        yt = datetime.fromtimestamp(T, TZ)
        if yt.hour * 60 + yt.minute < int(a.get("gunluk_min_saat", 15 * 60)):
            return
        if p._kayit(T)["islem"] >= int(a["gunluk_min_islem"]) or p.bekleyen or p.zarar_freni():
            return
        if p.hisse_sayisi() + p.kisa_sayisi() >= int(a["max_acik_pozisyon"]) + int(a.get("kisa_max_pozisyon", 0) or 0):
            return
        d = tarih_str(T)
        yukari = self._endeks_1s_yukari(T)
        kume = getattr(self, "_kisa_set", None)
        en = None
        for sym, sk in skorlar.items():
            sc = sk["konsey"]
            if sc is None or sym in self.savunma_set or sym in p.poz or p.bekleme.get(sym) == d or p.kilitli(sym, T):
                continue
            if not sk["atrs"].get(p.atr_tf):
                continue
            if yukari:
                if evren is not None and sym not in evren:
                    continue
                if sc > 0 and (en is None or sc > en[0]):
                    en = (sc, sym)
            else:
                if kume is not None and sym not in kume:
                    continue
                if sc < 0 and (en is None or -sc > en[0]):
                    en = (-sc, sym)
        if not en:
            return
        sym = en[1]
        sk = skorlar[sym]
        atr = sk["atrs"][p.atr_tf]
        adet = p.boyut(sk["fiyat"], atr, sym)
        if adet <= 0:
            return
        if yukari:
            if p.emir(sym, "AL", adet, "Günün işlemi (skor %.2f)" % sk["konsey"], T, sk["konsey"], sk["fiyat"], atr):
                p.bekleyen[sym]["gerekce"] = self.gerekce(sk, "gunun", T)
        elif a.get("aciga_satis") and self.kisa_serbest(T):
            if p.emir(sym, "AC", adet, "Günün işlemi: açığa satış (skor %.2f)" % sk["konsey"], T, sk["konsey"], sk["fiyat"], atr):
                p.bekleyen[sym]["gerekce"] = self.gerekce(sk, "gunun_kisa", T)
                p.bekleyen[sym]["yukari_adim"] = True

    def _trend_yukari(self, sym, T, bant=0.0):
        """Savunma varlığının kendi trendi: son günlük kapanış günlük EMA50'nin üstünde mi?
        bant: elde tutulan varlık için EMA'nın bu oran kadar altına inene dek trend sürmüş sayılır."""
        d = self.veri.get(sym)
        tf = "1d" if d and "1d" in d else "4h"
        if not d or tf not in d:
            return False
        s = d[tf]
        i = self._idx(s, T)
        if i < 0:
            return False
        e = self.sig[sym][tf]["ema50"][i]
        return e == e and s.c[i] > e * (1.0 - bant)

    def _savunma(self, T, skorlar, ayi, endeks_ok):
        """Düşüş piyasasında (BIST100 günlük EMA50 altında) boştaki parayı altın fonuna (kendi trendi yukarıysa)
        ya da faiz (TLREF) fonuna koy; piyasa toparlanınca sat. Emirler hisse gibi, binde 2 komisyonla."""
        a = self.ayar
        p = self.portfoyler["konsey"]
        bant = float(a.get("savunma_bant", 0) or 0)
        elde = any(s in p.poz or s in p.bekleyen for s in self.savunma_set)
        if elde and bant > 0 and not ayi:
            # elde savunma varken BIST100 EMA50'nin %bant üstüne çıkana dek düşüş sürüyor say (gidip gelme maliyeti)
            ayi = self._endeks_gunluk_oran(T) is not None and self._endeks_gunluk_oran(T) < 1.0 + bant
        kosul = ayi or (a.get("savunma_kosul") == "engel" and not endeks_ok)
        altin, nakit = a.get("savunma_altin"), a.get("savunma_nakit")
        hedef = None
        if kosul:
            bant = 0.01 if altin in p.poz else 0.0      # altın EMA çevresinde gidip gelirse her gün değiştirme
            hedef = altin if (altin and self._trend_yukari(altin, T, bant)) else nakit
            if hedef == nakit and nakit not in self.veri:
                hedef = None
        for s in self.savunma_set:
            if s in p.poz and s != hedef and s not in p.bekleyen and s in skorlar:
                p.emir(s, "SAT", p.poz[s]["adet"], "Savunma: çıkış" if not kosul else "Savunma: varlık değişimi", T)
        if not hedef or hedef not in skorlar or hedef in p.bekleyen or hedef in p.poz:
            return
        eq = p.ozkaynak()
        yer = 0.0
        if ayi and not a.get("ayi_alim_yok"):
            # düşüş piyasasında izin verilen (en fazla ayi_max_pozisyon) hisse alımları için nakit ayır
            slot = int(a.get("ayi_max_pozisyon", 0) or a["max_acik_pozisyon"])
            bos = max(0, slot - p.hisse_sayisi())
            if a.get("aciga_satis") and self.kisa_serbest(T):
                bos += max(0, int(a.get("kisa_max_pozisyon", 2) or 0) - p.kisa_sayisi())
            yer = bos * eq * float(a["max_pozisyon_yuzde"]) / 100.0 * float(a.get("savunma_rezerv", 1.0))
        serbest = p.nakit - p.rezerv() - yer - 0.02 * eq
        if serbest < 0.10 * eq:
            return
        fiyat = skorlar[hedef]["fiyat"]
        adet = int(serbest / (fiyat * (1 + p.kom_orani() + 2 * p.kayma(hedef))))
        if adet > 0:
            ad = "altın" if hedef == altin else "faiz fonu"
            p.emir(hedef, "AL", adet, "Savunma: %s (%s)" % (ad, "BIST100 düşüşte" if ayi else "endeks süzgeci kapalı"),
                   T, None, fiyat, None, savunma=True)

    def savunma_durumu(self, T=None):
        """Panel için: düşüş piyasası savunmasının şu anki hali."""
        a = self.ayar
        T = T or self.son_T or 0
        p = self.portfoyler["konsey"]
        ust = self._endeks_gunluk_ust(T) if T else None
        altin, nakit = a.get("savunma_altin"), a.get("savunma_nakit")
        tr = self._trend_yukari(altin, T, 0.01 if altin in p.poz else 0.0) if altin and T else None
        eldeki = [s for s, ps in p.poz.items() if ps.get("savunma")]
        return {"acik": bool(a.get("savunma")), "ayi": ust is False, "altin": altin, "nakit": nakit,
                "altin_trend": tr, "hedef": (altin if tr else nakit) if ust is False else None,
                "eldeki": eldeki, "kosul": a.get("savunma_kosul", "ayi"),
                "bant": float(a.get("savunma_bant", 0) or 0), "oran": self._endeks_gunluk_oran(T) if T else None}

    def skorlari_tazele(self, T=None):
        """İşlem yapmadan, her hissenin en son kapanmış barına göre güncel skorunu hesapla (panel için)."""
        for sym, d in self.veri.items():
            adaylar = []
            for tf in (self.taban, "1h"):
                s = d.get(tf)
                if s is None:
                    continue
                i = len(s) - 1 if T is None else self._idx(s, T)
                if i >= 0:
                    adaylar.append((s.te[i], s.c[i]))
            if not adaylar:
                continue
            te, c = max(adaylar)
            self.son_skorlar[sym] = self._skor(sym, te, c)
            self.son_endeks_ok = self._endeks_ok(te)

    def dis_skor(self, sym, d):
        """Robotun işlem evreni dışındaki bir hisse için (yalnız panel puanı) aynı motorlarla güncel skor.
        Hisse geçici olarak veriye eklenir, skor hesaplanır, sonra çıkarılır: işlem yapılmaz."""
        dd = {tf: d[tf] for tf in self.tfler if d.get(tf) is not None and len(d[tf]) > 0}
        if len(dd.get("1h") or []) == 0 or sym in self.veri:
            return None
        self.veri[sym] = dd
        self.sig[sym] = {tf: sinyal_hesapla(sr) for tf, sr in dd.items()}
        try:
            adaylar = [(dd[tf].te[-1], dd[tf].c[-1]) for tf in (self.taban, "1h") if tf in dd]
            te, c = max(adaylar)
            sk = self._skor(sym, te, c)
            sk.pop("atrs", None)
            return sk
        finally:
            self.veri.pop(sym, None)
            self.sig.pop(sym, None)

    def bolunmeleri_uygula(self, bolunmeler):
        """bolunmeler: sym -> [(t, oran)] (yalnız canlı mod)."""
        for sym, liste in bolunmeler.items():
            for t, oran in liste:
                for p in self.portfoyler.values():
                    p.bolunme_uygula(sym, t, oran)

    # ------------------------------------------------------------ kalıcılık
    ALANLAR = ("agirlik", "agirlik_gecmis", "tf_agirlik", "tf_agirlik_gecmis", "tf_ilk", "son_T", "baslangic_T",
               "islem_bas_T", "gun", "gun_sira", "endeks_bas", "endeks_noktalar", "son_skorlar", "son_endeks_ok",
               "secici_puan", "secici_piyasa", "secici_T")

    def to_dict(self):
        d = {"portfoyler": {k: p.to_dict() for k, p in self.portfoyler.items()}}
        for k in self.ALANLAR:
            d[k] = getattr(self, k, None)
        d["son_skorlar"] = {s: {x: v for x, v in sk.items() if x != "atrs"} for s, sk in self.son_skorlar.items()}
        return d

    @classmethod
    def from_dict(cls, d, ayar):
        k = cls(ayar)
        for ad, pd in d["portfoyler"].items():
            k.portfoyler[ad] = Portfoy.from_dict(pd, ayar)
        for kk in cls.ALANLAR:
            if kk in d:
                setattr(k, kk, d[kk])
        # ayarda olmayan zaman dilimi ağırlıklarını at, yenileri başlangıç değeriyle ekle
        on = k._tf_onsel()
        k.tf_agirlik = {tf: float((k.tf_agirlik or {}).get(tf, on[tf])) for tf in k.oy_tfler}
        for sk in k.son_skorlar.values():
            sk.setdefault("atrs", {})
        return k
