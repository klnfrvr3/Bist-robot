# -*- coding: utf-8 -*-
"""Bulut robotu: GitHub Actions'ta seans boyunca kendi kendine çalışır.

Her döngüde (5 dakikada bir) tüm hisselerin yeni 5 dk barlarını indirir, kapanmış barları sırayla işler
(alım-satım kararları, stoplar, korumalar) ve durumu GitHub Pages sitesine (gh-pages dalı) yazar.
Telefondan ve bilgisayardan aynı adres açılır; herkes aynı veriyi görür.

Durum dosyası  : <site>/veri/durum_tam.json.gz  (tek doğru kaynak; robot buradan devam eder)
Panel verisi   : <site>/veri/panel.json, durum.json, fiyatlar.json, ayarlar.json
Komut          : 'komut' dalındaki komut.json (sermaye belirleme / sıfırlama). Robot her döngüde bakar.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from collections import deque
from datetime import datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from robot import ayarlar as A  # noqa: E402
from robot.evren import evren_olustur, tv_fiyatlar  # noqa: E402
from robot.konsey import Konsey, TF_AD  # noqa: E402
from robot.rapor import panel_verisi  # noqa: E402
from robot.veri import TZ, VeriYoneticisi, yerel  # noqa: E402

SURUM = "2.0"
REPO = os.environ.get("GITHUB_REPOSITORY", "klnfrvr3/Bist-robot")
NTFY = ("https://ntfy.hostux.net", "https://ntfy.mzte.de", "https://ntfy.sh")   # ntfy.sh anonim gönderimi engelliyor (Ara 2026)
KOMUT_KONU = "bistkonsey-d298c564c91fa7dc"      # uygulamadaki "Güncelle" düğmesi buraya {"tip":"guncelle"} yazar
SEANS_BAS = 9 * 60 + 30                           # robot 09:30'da uyanır (borsa 10:00'da açılır, veri 15 dk gecikmeli)
SIFIRLA_URL = "https://github.com/%s/actions/workflows/sifirla.yml" % REPO
EVREN_HISSE = 150            # indirilen en likit hisse sayısı (YİP hariç)
DINAMIK = 120                # robotun o gün işlem yapabildiği en likit hisse sayısı
BULUT_AYAR = {"evren": "liste", "dinamik_evren": DINAMIK}
ISINMA_GUN = 45              # gölge portföyler başlangıçtan bu kadar gün önceden ısınır
YAYIN_ARALIK = 540           # sn: GitHub Pages saatte ~10 yayın sınırı için
DONGU = 300                  # sn: 5 dk


def simdi_tr():
    return datetime.now(TZ)


class Bulut:
    def __init__(self, site, onbellek, sure_sn):
        self.site = site
        self.veri_dir = os.path.join(site, "veri")
        os.makedirs(self.veri_dir, exist_ok=True)
        self.onbellek = onbellek
        os.makedirs(onbellek, exist_ok=True)
        self.bitis = time.time() + sure_sn
        self.basla = time.time()
        self.loglar = deque(maxlen=400)
        self.k = None
        self.ayar = None
        self.durum = {}
        self.son_yayin = 0.0
        self.yeni_islem = False
        self.onbellek = onbellek
        self.vy = VeriYoneticisi(os.path.join(onbellek, "veri"), "yahoo", log=self.log, isci=8)
        self.evren = None
        self.fiyat = {}
        self.fiyat_zaman = None
        self.ilk_guncelleme = True
        self.son_bar_T = None
        self.son_bar_degisim = time.time()
        self.hata_say = 0

    # ------------------------------------------------------------ yardımcılar
    def log(self, m):
        satir = "%s  %s" % (simdi_tr().strftime("%d.%m %H:%M:%S"), m)
        self.loglar.append(satir)
        print(satir, flush=True)

    def _yaz(self, ad, veri):
        yol = os.path.join(self.veri_dir, ad)
        with open(yol + ".tmp", "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(yol + ".tmp", yol)

    # ------------------------------------------------------------ durum
    def durum_oku(self):
        yol = os.path.join(self.veri_dir, "durum_tam.json.gz")
        if not os.path.exists(yol):
            return False
        with gzip.open(yol, "rt", encoding="utf-8") as f:
            d = json.load(f)
        self.durum = d.get("meta") or {}
        # strateji ayarları her zaman programın güncel varsayılanlarıdır; kullanıcıdan gelen tek girdi sermayedir
        sermaye = float((d.get("ayar") or {}).get("baslangic_sermayesi") or 5000.0)
        self.ayar = A.dogrula(dict(A.VARSAYILAN, baslangic_sermayesi=sermaye, **BULUT_AYAR))
        self.k = Konsey.from_dict(d["konsey"], self.ayar)
        for x in (d.get("loglar") or [])[-300:]:
            self.loglar.append(x)
        self.log("Durum yüklendi: sermaye %.2f TL, başlangıç %s, son bar %s." % (
            self.k.portfoyler["konsey"].sermaye, self._t(self.k.islem_bas_T), self._t(self.k.son_T)))
        return True

    def _budama(self):
        """Gölge portföylerin geçmişini sınırla (gerçek portföyün kayıtlarına dokunulmaz)."""
        sinir = time.time() - 400 * 86400
        for ad, p in self.k.portfoyler.items():
            if ad == "konsey":
                continue
            if len(p.islemler) > 4000:
                p.islemler = p.islemler[-4000:]
            p.noktalar = [x for x in p.noktalar if x[0] >= sinir]

    def durum_yaz(self):
        self._budama()
        d = {"surum": SURUM, "meta": self.durum, "ayar": self.ayar, "konsey": self.k.to_dict(),
             "loglar": list(self.loglar)[-300:]}
        yol = os.path.join(self.veri_dir, "durum_tam.json.gz")
        with gzip.open(yol + ".tmp", "wt", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(yol + ".tmp", yol)

    @staticmethod
    def _t(T):
        return yerel(T).strftime("%d.%m.%Y %H:%M") if T else "-"

    # ------------------------------------------------------------ komut
    def komut_oku(self):
        try:
            subprocess.run(["git", "-C", KOK, "fetch", "-q", "--depth=1", "origin",
                            "+refs/heads/komut:refs/remotes/origin/komut"], check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            out = subprocess.run(["git", "-C", KOK, "show", "origin/komut:komut.json"], check=True, timeout=30,
                                 capture_output=True).stdout.decode("utf-8")
            return json.loads(out)
        except Exception:
            return None

    def komut_uygula(self):
        km = self.komut_oku()
        if not km or str(km.get("id")) == str(self.durum.get("komut_id")):
            return False
        try:
            sermaye = float(str(km.get("sermaye")).replace(",", "."))
        except (TypeError, ValueError):
            self.log("UYARI geçersiz sermaye komutu: %s" % km)
            self.durum["komut_id"] = km.get("id")
            return False
        bas = km.get("baslangic") or ""
        try:
            bas_T = datetime.fromisoformat(bas).replace(tzinfo=TZ).timestamp() if bas else float(km.get("zaman") or time.time())
        except ValueError:
            bas_T = time.time()
        self.log("KOMUT: sermaye %.2f TL ile sıfırdan başlatılıyor (başlangıç %s)." % (sermaye, self._t(bas_T)))
        self.sifirla(sermaye, bas_T)
        self.durum["komut_id"] = km.get("id")
        return True

    # ------------------------------------------------------------ veri
    def semboller(self):
        if self.evren is None or self.evren.get("tarih") != simdi_tr().strftime("%Y-%m-%d"):
            try:
                self.evren = evren_olustur(self.onbellek, EVREN_HISSE, float(self.ayar["min_gunluk_hacim_tl"]),
                                           log=self.log)
            except Exception as e:
                self.log("UYARI hisse evreni: %s" % e)
        liste = list((self.evren or {}).get("hisseler") or self.ayar["hisseler"])
        for s in Konsey.savunma_varliklari(self.ayar):      # altın / faiz fonu (düşüş piyasası savunması)
            if s not in liste:
                liste.append(s)
        if self.k is not None:
            for p in self.k.portfoyler.values():
                for s in list(p.poz) + list(p.bekleyen):
                    if s not in liste:
                        liste.append(s)
        return liste

    def veri_guncelle(self, tam_araliklar=False):
        syms = self.semboller()
        hepsi = syms + [self.ayar["endeks"]]
        self.vy.birak(hepsi)
        t0 = time.time()
        if self.ilk_guncelleme:
            eksik = self.vy.onbellek_yukle(hepsi)
            self.log("Önbellekten %d hisse yüklendi, %d eksik; Yahoo'dan güncelleniyor." % (len(hepsi) - len(eksik), len(eksik)))
            basarisiz = self.vy.guncelle(hepsi, araliklar=("5m", "1h"))
            self.ilk_guncelleme = False
        else:
            basarisiz = self.vy.guncelle(hepsi, araliklar=("5m",))
        self.durum["basarisiz"] = basarisiz
        self.durum["veri_sure_sn"] = round(time.time() - t0, 1)
        simdi = time.time()
        seriler = {}
        for s in syms:
            if s in self.vy.ham:
                sr = self.vy.seriler(s, simdi)
                if sr and len(sr["1h"]) > 0:
                    seriler[s] = sr
        endeks = self.vy.seriler(self.ayar["endeks"], simdi) if self.ayar["endeks"] in self.vy.ham else None
        return seriler, endeks

    def fiyat_guncelle(self):
        try:
            self.fiyat = tv_fiyatlar()
            self.fiyat_zaman = time.time()
        except Exception as e:
            self.log("UYARI fiyat taraması: %s" % e)

    # ------------------------------------------------------------ robot
    def sifirla(self, sermaye, bas_T):
        self.ayar = A.dogrula(dict(A.VARSAYILAN, baslangic_sermayesi=sermaye, **BULUT_AYAR))
        seriler, endeks = self.veri_guncelle()
        k = Konsey(self.ayar)
        k.hazirla(seriler, endeks)
        k.son_T = bas_T - ISINMA_GUN * 86400
        k.islem_bas_T = bas_T
        t0 = time.time()
        k.calistir(T_son=k.ortak_son_T(tolerans=600))
        k.skorlari_tazele()
        k.ek_skorlar = getattr(getattr(self, "k", None), "ek_skorlar", None) or {}
        self.k = k
        p = k.portfoyler["konsey"]
        self.log("Robot hazır (%.0f sn): gölgeler %d gün önceden ısındı; başlangıçtan beri %d işlem, varlık %.2f TL." % (
            time.time() - t0, ISINMA_GUN, len(p.islemler), p.ozkaynak()))
        for x in p.islemler:
            self._islem_log(x)
        self.durum.update({"baslangic": self._t(bas_T), "sifirlama": self._t(time.time())})
        self.yeni_islem = True

    def _islem_log(self, x):
        self.log("İŞLEM %s %s %d adet @ %.2f (%s)%s" % (
            x["yon"], x["sembol"], x["adet"], x["fiyat"], x["sebep"],
            ("  K/Z %+.2f TL" % x["kz"]) if "kz" in x else ""))

    def adim(self):
        seriler, endeks = self.veri_guncelle()
        if not seriler:
            self.log("UYARI veri alınamadı.")
            return 0
        k = self.k
        k.ayar = self.ayar
        k.hazirla(seriler, endeks, son_bar=900)
        k.bolunmeleri_uygula({s: self.vy.bolunmeler(s) for s in seriler})
        onceki = len(k.portfoyler["konsey"].islemler)
        n = k.calistir(T_son=k.ortak_son_T(tolerans=600))
        k.skorlari_tazele()
        yeni = k.portfoyler["konsey"].islemler[onceki:]
        for x in yeni:
            self._islem_log(x)
        if yeni:
            self.yeni_islem = True
        if k.son_T != self.son_bar_T:
            self.son_bar_T = k.son_T
            self.son_bar_degisim = time.time()
        self.durum["son_guncelleme"] = simdi_tr().strftime("%d.%m.%Y %H:%M:%S")
        self.durum["mesaj"] = "%d yeni bar adımı işlendi · son bar %s" % (n, self._t(k.son_T))
        return n

    # ------------------------------------------------------------ yayın
    def _fiyat_listesi(self):
        k = self.k
        p = k.portfoyler["konsey"]
        izlenen = set(self.semboller())
        out = []
        for kod, f in self.fiyat.items():
            sk = k.son_skorlar.get(kod) or {}
            out.append({"kod": kod, "fiyat": f["fiyat"], "degisim": f["degisim"], "dusuk": f["dusuk"],
                        "yuksek": f["yuksek"], "hacim_tl": f["hacim_tl"], "ad": f["ad"],
                        "robot_izliyor": kod in izlenen, "robot_pozisyon": kod in p.poz,
                        "skor": None if sk.get("konsey") is None else round(sk["konsey"], 3)})
        out.sort(key=lambda r: -(r["hacim_tl"] or 0))
        e = self.evren or {}
        return {"hepsi": out, "endeks": self._endeks_fiyat(),
                "yip": e.get("yip") or [], "saat": yerel(self.fiyat_zaman).strftime("%d.%m %H:%M") if self.fiyat_zaman else None,
                "kaynak": "TradingView (15 dk gecikmeli)"}

    def _endeks_fiyat(self):
        """BIST100 son değeri ve günlük değişimi (Yahoo 5 dk barlarından; TradingView taraması endeks vermiyor)."""
        s = self.vy.son_bar(self.ayar["endeks"])
        if s is None or not len(s):
            return None
        from robot.veri import gun_no
        n = len(s)
        son_gun = gun_no(s.ts[n - 1])
        i = n - 1
        while i >= 0 and gun_no(s.ts[i]) == son_gun:
            i -= 1
        onceki = s.c[i] if i >= 0 else None
        return {"fiyat": round(s.c[n - 1], 2),
                "degisim": round((s.c[n - 1] / onceki - 1) * 100, 2) if onceki else None}

    def yayinla(self, zorla=False, son=False):
        if not zorla and not son:
            gecen = time.time() - self.son_yayin
            if gecen < (300 if self.yeni_islem else YAYIN_ARALIK):
                return False
        k = self.k
        if k is None:
            return False
        self.durum_yaz()
        sur = int(self.durum.get("surum") or 0) + 1
        self.durum["surum"] = sur
        pv = panel_verisi(k, self.ayar, "canli")
        pv["aktif"] = True
        self._yaz("panel.json", pv)
        self._yaz("fiyatlar.json", self._fiyat_listesi())
        try:
            self.grafik_yaz()
        except Exception as e:
            self.log("UYARI grafik verisi: %s" % e)
        self._yaz("ayarlar.json", {"ayar": self.ayar, "sabit": A.SABIT, "sifirla_url": SIFIRLA_URL,
                                   "tf_ad": TF_AD, "program_surum": SURUM})
        e = self.evren or {}
        tr = simdi_tr()
        seans = tr.weekday() < 5 and SEANS_BAS <= tr.hour * 60 + tr.minute <= 18 * 60 + 30
        self._yaz("durum.json", {
            "surum": sur, "saat": tr.strftime("%d.%m.%Y %H:%M:%S"), "zaman": time.time(),
            "son_guncelleme": self.durum.get("son_guncelleme"), "mesaj": self.durum.get("mesaj"),
            "seans": seans, "calisiyor": not son, "basarisiz": self.durum.get("basarisiz") or [],
            "baslangic": self.durum.get("baslangic"), "program_surum": SURUM, "bulut": True,
            "sonraki": None if not son else "Sonraki seansta 09:30'da otomatik başlar",
            "evren": {"mod": "tum", "sayi": len(e.get("hisseler") or []), "dinamik": DINAMIK, "izinli": e.get("izinli_sayi"),
                      "yip": e.get("yip_sayi"), "uygun": e.get("uygun_sayi"), "tarih": e.get("tarih"),
                      "kaynak": e.get("kaynak")},
            "loglar": list(self.loglar)[-120:], "sifirla_url": SIFIRLA_URL,
        })
        self.durum_yaz()
        panel = os.path.join(KOK, "robot", "panel.html")
        shutil.copyfile(panel, os.path.join(self.site, "index.html"))
        for ek in ("lwc.js", "lwc.LICENSE"):
            if os.path.exists(os.path.join(KOK, "robot", ek)):
                shutil.copyfile(os.path.join(KOK, "robot", ek), os.path.join(self.site, ek))
        with open(os.path.join(self.site, ".nojekyll"), "w") as f:
            f.write("")
        ok = self._git_gonder("Robot durumu %s" % tr.strftime("%d.%m.%Y %H:%M"))
        if ok:
            self.son_yayin = time.time()
            self.yeni_islem = False
        return ok

    def grafik_yaz(self, hepsi=False):
        """Panelin Grafik menüsü. Robotla ilgili (pozisyon, emir, son işlem, en güçlü puan) hisseler her
        yayında; robotun evrenindeki diğerleri saatte bir; YİP dışı tüm hisseler günde bir (ek_grafik)."""
        from robot.grafik import grafik_verisi, grafik_sembolleri
        klasor = os.path.join(self.veri_dir, "grafik")
        os.makedirs(klasor, exist_ok=True)
        sicak = grafik_sembolleri(self.k)
        if hepsi or time.time() - getattr(self, "_grafik_tam", 0) > 3600:
            self._grafik_tam = time.time()
            yaz = list(dict.fromkeys(sicak + list(self.k.veri)))
        else:
            yaz = sicak
        for sym in yaz:
            if sym in ("XU100",):
                continue
            g = grafik_verisi(self.k, sym)
            if g:
                self._yaz(os.path.join("grafik", sym + ".json"), g)
        izinli = set((self.evren or {}).get("izinli") or []) | set(self.k.veri)
        mevcut = []
        for f in os.listdir(klasor):
            if f.endswith(".json") and f != "liste.json":
                if f[:-5] in izinli:
                    mevcut.append(f[:-5])
                else:
                    os.remove(os.path.join(klasor, f))
        # liste: önce robotla ilgili olanlar, sonra alfabetik
        liste = [s for s in sicak if s in mevcut] + sorted(s for s in mevcut if s not in sicak)
        self._yaz(os.path.join("grafik", "liste.json"), liste)

    KAP_SAATLERI = ((9, 0), (18, 40), (22, 30))

    def kap_yukle(self):
        try:
            with open(os.path.join(self.veri_dir, "kap.json"), encoding="utf-8") as f:
                d = json.load(f)
            self.k.kap_kayit = d.get("kayitlar") or []
            self._kap_son = float(d.get("T") or 0)
        except Exception:
            self.k.kap_kayit, self._kap_son = [], 0.0
        self.k._kap_anah = None

    def kap_kontrol(self, zorla=False):
        """KAP bildirimlerini gün sonunda (18:40), akşam (22:30) ve sabah (09:00) analiz et; puanlara uygula."""
        if not self.ayar.get("kap_analizi", True):
            return False
        if not hasattr(self, "_kap_son") or not hasattr(self.k, "kap_kayit"):
            self.kap_yukle()
        tr = simdi_tr()
        son_slot = None
        for h, m in self.KAP_SAATLERI:
            t = tr.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            if t <= time.time():
                son_slot = t
        if son_slot is None:
            son_slot = tr.replace(hour=0, minute=0, second=0).timestamp() - 1.5 * 3600   # dünün 22:30'u
        if not zorla and self._kap_son >= son_slot:
            return False
        from robot.kap import analiz_et
        semboller = set(self.k.veri) | set((self.evren or {}).get("izinli") or [])
        onceki = getattr(self.k, "kap_kayit", None) or []
        kayit = analiz_et(semboller, onceki, gun_geri=1 if onceki else 3, log=self.log)
        self._kap_son = time.time()
        w = float(self.ayar.get("kap_agirlik", 0.2))
        self.k.kap_kayit = kayit
        self.k._kap_anah = None
        # yayımlanan puanları hemen güncelle (bir sonraki seansı beklemeden)
        for tablo in (self.k.son_skorlar, getattr(self.k, "ek_skorlar", None) or {}):
            for sym, sk in tablo.items():
                if sk.get("konsey") is None:
                    continue
                yeni = self.k._kap(sym, time.time())
                eski = float(sk.get("kap") or 0)
                if abs(yeni - eski) > 1e-9:
                    sk["konsey"] = max(-1.0, min(1.0, sk["konsey"] + w * (yeni - eski)))
                    sk["kap"] = yeni
        self._yaz("kap.json", {"T": self._kap_son, "guncelleme": simdi_tr().strftime("%d.%m.%Y %H:%M"),
                               "agirlik": w, "sure_gun": int(self.ayar.get("kap_sure_gun", 3)), "kayitlar": kayit})
        return True

    def ek_puan(self, zorla=False):
        """Robot evreni dışındaki YİP dışı hisseler: veriyi tazele (seansta ~30 dk'da bir), puanlarını
        robotla aynı motorlarla hesapla ve grafik dosyalarını puanla yaz. Bu hisselerde işlem yapılmaz."""
        if not zorla and time.time() - getattr(self, "_ek_puan_t", 0) < 30 * 60:
            return
        self._ek_puan_t = time.time()
        from robot.grafik import grafik_verisi_seri
        izinli = sorted(set((self.evren or {}).get("izinli") or []) - set(self.k.veri))
        if not izinli:
            return
        t0 = time.time()
        vy = getattr(self, "_ek_vy", None)
        if vy is None:
            vy = self._ek_vy = VeriYoneticisi(os.path.join(self.onbellek, "ek_grafik"), "yahoo", log=lambda *a: None, isci=8)
            try:
                vy.onbellek_yukle(izinli)
            except Exception:
                pass
        if zorla:
            import threading
            th = threading.Thread(target=vy.guncelle, args=(izinli,), kwargs={"tam": not all(s in vy.ham for s in izinli)}, daemon=True)
            th.start()
            while th.is_alive():          # uzun veri çekimi sırasında da sıfırlama / Güncelle isteklerine bak
                th.join(6)
                self._istek_bak()
        else:
            # seans içinde veri çekme arka planda: işlem döngüsü 3-4 dk bekletilmesin
            th = getattr(self, "_ek_is", None)
            if th is None:
                import threading
                self._ek_is = threading.Thread(target=vy.guncelle, args=(izinli,), kwargs={"tam": not all(s in vy.ham for s in izinli)}, daemon=True)
                self._ek_is.start()
                self._ek_puan_t = time.time() - 30 * 60 + 60      # bir dakika sonra yeniden bak
                return
            if th.is_alive():
                self._ek_puan_t = time.time() - 30 * 60 + 60
                return
            self._ek_is = None
        simdi = time.time()
        ek = {}
        for sym in izinli:
            self._istek_bak()
            try:
                d = vy.seriler(sym, simdi)
                if not d:
                    continue
                sk = self.k.dis_skor(sym, d)
                if sk:
                    ek[sym] = sk
                g = grafik_verisi_seri(d, sym, skor=(sk or {}).get("konsey"))
                if g:
                    self._yaz(os.path.join("grafik", sym + ".json"), g)
            except Exception:
                continue
        self.k.ek_skorlar = ek
        try:
            self._yaz("ek_puan.json", {"T": time.time(), "skorlar": ek})
        except Exception:
            pass
        self.log("Puan: işlem listesi dışındaki %d hissenin puanı güncellendi (%.0f sn)." % (len(ek), time.time() - t0))

    def ek_grafik(self):
        """YİP dışı tüm hisselerin grafiği (günde bir, seans dışında): robotun evreni dışındakiler için
        5 dk + 1 saatlik veri ayrı bir önbellekte tutulur."""
        if time.time() - float(self.durum.get("ek_grafik_t") or 0) < 20 * 3600:
            if not getattr(self.k, "ek_skorlar", None):
                self.ek_puan(zorla=True)  # yeniden başlamada kayıtlı puan yoksa yalnız puanları hesapla
                self.yayinla(zorla=True)
            return                       # günde bir (robot yeniden başlasa da tekrarlamaz)
        self.durum["ek_grafik_t"] = time.time()
        izinli = sorted(set((self.evren or {}).get("izinli") or []) - set(self.k.veri))
        if not izinli:
            return
        self.ek_puan(zorla=True)
        self.uzun_guncelle()
        self.grafik_yaz()
        self.yayinla(zorla=True)

    def uzun_guncelle(self):
        """Haftalık / aylık / yıllık / tüm zamanlar mumları ve puanları (YİP dışı tüm hisseler, günde bir)."""
        from robot.uzun import uzun_veri
        from concurrent.futures import ThreadPoolExecutor
        semboller = sorted(set((self.evren or {}).get("izinli") or []) | set(s for s in self.k.veri if s != "XU100"))
        aktif = set(self.ayar.get("aktif_motorlar") or [])
        agirlik = dict(self.k.agirlik)
        os.makedirs(os.path.join(self.veri_dir, "grafik", "uzun"), exist_ok=True)
        puanlar = {}

        def is_(sym):
            try:
                return sym, uzun_veri(sym, agirlik, aktif)
            except Exception:
                return sym, (None, None)
        with ThreadPoolExecutor(6) as ex:
            for sym, (g, p) in ex.map(is_, semboller):
                self._istek_bak()
                if g:
                    self._yaz(os.path.join("grafik", "uzun", sym + ".json"), g)
                    puanlar[sym] = p
        self._yaz("uzun_puan.json", {"tarih": simdi_tr().strftime("%d.%m.%Y %H:%M"), "puan": puanlar})
        self.log("Uzun vadeli görünüm: %d hisse (haftalık, aylık, yıllık, tüm zamanlar)." % len(puanlar))

    def _git_gonder(self, mesaj):
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if os.environ.get("BULUT_YAYIN") != "1" or not token:
            self.log("(yerel deneme: yayın atlandı)")
            return True
        url = "https://x-access-token:%s@github.com/%s.git" % (token, REPO)
        g = os.path.join(self.site, ".git")
        if os.path.isdir(g):
            shutil.rmtree(g)
        komutlar = [["git", "init", "-q", "-b", "gh-pages"], ["git", "config", "user.name", "BIST Konsey Robotu"],
                    ["git", "config", "user.email", "actions@github.com"], ["git", "add", "-A"],
                    ["git", "commit", "-q", "-m", mesaj], ["git", "push", "-q", "-f", url, "gh-pages"]]
        for deneme in range(3):
            try:
                for c in komutlar if deneme == 0 else komutlar[-1:]:
                    subprocess.run(c, cwd=self.site, check=True, timeout=120, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE)
                return True
            except subprocess.CalledProcessError as e:
                hata = (e.stderr or b"").decode("utf-8", "ignore").replace(token, "***")
                self.log("UYARI yayın başarısız (%d): %s" % (deneme + 1, hata[:200]))
                time.sleep(10)
            except Exception as e:
                self.log("UYARI yayın başarısız (%d): %s" % (deneme + 1, e))
                time.sleep(10)
        return False

    # ------------------------------------------------------------ ana döngü
    def calistir(self):
        tr = simdi_tr()
        self.log("Bulut robotu başladı (sürüm %s, çalışma süresi en fazla %d dk)." % (
            SURUM, (self.bitis - time.time()) / 60))
        var = self.durum_oku()
        if var:
            self.kap_yukle()
            try:
                with open(os.path.join(self.veri_dir, "ek_puan.json"), encoding="utf-8") as f:
                    e = json.load(f)
                if time.time() - float(e.get("T") or 0) < 4 * 86400:
                    self.k.ek_skorlar = e.get("skorlar") or {}
            except Exception:
                pass
        if not self.komut_uygula() and not var:
            self.log("Durum yok, komut yok: 5.000 TL ile şimdi başlatılıyor.")
            self.sifirla(5000.0, time.time())
        self.fiyat_guncelle()
        if var:
            self.adim()
        self.yayinla(zorla=True)
        tatil_gunu = None
        dinlenme_log = None
        while True:
            self.dinleyiciyi_tetikle()
            tr = simdi_tr()
            dk = tr.hour * 60 + tr.minute
            kalan = self.bitis - time.time()
            if kalan < DONGU + 120:
                # GitHub'ın zamanlanmış çalıştırmaları gecikip atlanabildiği için robot kendini hiç bırakmaz:
                # her çalışma süresi dolmadan bir sonrakini başlatır (seans dışında da).
                self.log("Bu çalışmanın süresi doldu; bir sonraki çalışma devralacak.")
                self.sonrakini_baslat()
                break
            seans_disi = tr.weekday() >= 5 or dk >= 18 * 60 + 35 or dk < SEANS_BAS or tatil_gunu == tr.date()
            if seans_disi:
                if dinlenme_log != tr.date() and (dk >= 18 * 60 + 35 or tr.weekday() >= 5 or tatil_gunu == tr.date()):
                    dinlenme_log = tr.date()
                    self.log("Seans dışı: son durum yayımlandı, robot bir sonraki seansı bekliyor.")
                    self.yayinla(son=True)
                try:
                    self.ek_grafik()
                except Exception as e:
                    self.log("UYARI ek grafik: %s" % e)
                try:
                    if self.kap_kontrol():
                        self.yayinla(zorla=True)
                except Exception as e:
                    self.log("UYARI KAP: %s" % e)
                self.uyu(max(5, min(240, kalan - DONGU - 150)))
                try:
                    if self.komut_uygula():          # uygulamadan gelen sıfırlama seans dışında da uygulanır
                        self.yayinla(zorla=True)
                except Exception as e:
                    self.log("HATA komut: %s" % e)
                continue
            # günün ilk barı yoksa ve öğleden sonra olduysa (bayram/tatil): bugünü seans dışı say
            if dk >= 12 * 60 and time.time() - self.son_bar_degisim > 150 * 60:
                self.log("Uzun süredir yeni bar yok (tatil olabilir); robot yarını bekliyor.")
                tatil_gunu = tr.date()
                continue
            bekle = DONGU - (time.time() % DONGU) + 25     # 5 dk sınırının 25 sn sonrası
            if dk < 10 * 60 + 15:                          # ilk 5 dk barı ~10:15'te yayımlanır (15 dk gecikme)
                bekle = max(bekle, (10 * 60 + 15 - dk) * 60)
            self.uyu(min(bekle, max(5, kalan - DONGU - 150)))
            try:
                self.komut_uygula()
                self.adim()
                if time.time() - (self.fiyat_zaman or 0) > 240:
                    self.fiyat_guncelle()
                self.yayinla()
                self.hata_say = 0
                try:
                    if time.time() - getattr(self, "_ek_puan_t", 0) >= 30 * 60:
                        self.ek_puan()       # bir sonraki yayında panele girer
                except Exception as e:
                    self.log("UYARI ek puan: %s" % e)
            except Exception as e:
                self.hata_say += 1
                self.log("HATA döngü: %s\n%s" % (e, traceback.format_exc()[-800:]))
                if self.hata_say >= 6:
                    self.sonrakini_baslat()
                    break
        try:
            self.adim()
        except Exception as e:
            self.log("HATA son adım: %s" % e)
        self.fiyat_guncelle()
        self.yayinla(son=True)

    def _ntfy_oku(self, konu, son):
        """Bütün ntfy sunucularından konudaki yeni iletiler. son: {sunucu: zaman}. (sunucu, ileti) listesi."""
        import urllib.request
        out = []
        for sv in NTFY:
            try:
                url = "%s/%s/json?poll=1&since=%d" % (sv, konu, son.get(sv, int(time.time()) - 900))
                satirlar = urllib.request.urlopen(url, timeout=6).read().decode("utf-8").splitlines()
            except Exception:
                continue
            for sat in satirlar:
                try:
                    m = json.loads(sat)
                except Exception:
                    continue
                if m.get("event") != "message":
                    continue
                son[sv] = max(son.get(sv, 0), int(m["time"]) + 1)
                out.append((sv, m))
        return out

    def hata_bildirimleri(self):
        """Uygulamadan gelen hata bildirimlerini (ntfy, <konu>-hata) robot kayıtlarına yaz."""
        if time.time() - getattr(self, "_hata_bak_t", 0) < 60:
            return
        self._hata_bak_t = time.time()
        if not hasattr(self, "_hata_son"):
            self._hata_son = {sv: int(time.time()) - 3600 for sv in NTFY}
        gorulen = set()
        for sv, m in self._ntfy_oku(KOMUT_KONU + "-hata", self._hata_son)[-30:]:
            try:
                i = json.loads(m.get("message") or "{}")
                anah = (i.get("tur"), i.get("detay"), i.get("zaman"))
                if anah in gorulen:
                    continue
                gorulen.add(anah)
                self.log("UYGULAMA HATASI [%s] %s · %s · %s" % (str(i.get("tur"))[:20], str(i.get("detay"))[:200],
                                                              str(i.get("uygulama"))[:20], str(i.get("ua"))[:80]))
            except Exception:
                continue

    def _istek_bak(self):
        """Uzun süren işlerin arasında ~6 sn'de bir uygulamadan gelen sıfırlama isteğine bak (Güncelle sonra işlenir)."""
        if time.time() - getattr(self, "_istek_bak_t", 0) < 6:
            return
        self._istek_bak_t = time.time()
        try:
            if self.guncelle_istegi():
                self._guncelle_bekliyor = True
        except Exception:
            pass

    def guncelle_istegi(self):
        """Uygulamadaki "Güncelle" düğmesine basıldı mı? (ntfy sunucuları üzerinden; yetki gerekmez, yalnız veriyi tazeler)"""
        if not hasattr(self, "_guncelle_son"):
            self._guncelle_son = {sv: int(time.time()) - 900 for sv in NTFY}   # yeniden başlarken gelenler kaçmasın
        var = False
        for sv, m in self._ntfy_oku(KOMUT_KONU, self._guncelle_son):
            try:
                i = json.loads(m.get("message") or "{}")
            except Exception:
                continue
            if i.get("tip") == "guncelle":
                var = True
            elif i.get("tip", "sifirla") == "sifirla" and "x" in i:
                self.hizli_sifirla(m, i)       # aynı istek başka sunucudan da gelirse zincir tutmaz, yok sayılır
        return var

    def _dal_yaz(self, dal, dosya, veri, mesaj):
        """Tek dosyalık bir dalı (zincir / komut) zorla yeniden yaz."""
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if os.environ.get("BULUT_YAYIN") != "1" or not token:
            return True
        import tempfile
        d = tempfile.mkdtemp()
        with open(os.path.join(d, dosya), "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False)
        url = "https://x-access-token:%s@github.com/%s.git" % (token, REPO)
        for c in (["git", "init", "-q", "-b", dal], ["git", "config", "user.name", "BIST Konsey Robotu"],
                  ["git", "config", "user.email", "actions@github.com"], ["git", "add", "-A"],
                  ["git", "commit", "-q", "-m", mesaj], ["git", "push", "-q", "-f", url, dal]):
            subprocess.run(c, cwd=d, check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(d, ignore_errors=True)
        return True

    def hizli_sifirla(self, m, i):
        """Uygulamadan gelen sıfırlama isteğini robot doğrudan uygular (dinleyici iş akışını beklemeden).
        Yetki: yönetici şifresinden türeyen tek kullanımlık karma zinciri (zincir dalı)."""
        import hashlib
        try:
            x, n, sermaye = str(i["x"]), int(i["n"]), float(i["s"])
        except Exception:
            return False
        if not 1000 <= sermaye <= 1e9:
            return False
        try:
            subprocess.run(["git", "-C", KOK, "fetch", "-q", "--depth=1", "origin", "+refs/heads/zincir:refs/remotes/origin/zincir"],
                           check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            z = json.loads(subprocess.run(["git", "-C", KOK, "show", "origin/zincir:zincir.json"], check=True, timeout=30,
                                          capture_output=True).stdout.decode("utf-8"))
        except Exception as e:
            self.log("UYARI sıfırlama: onay zinciri okunamadı (%s)" % e)
            return False
        if n != z["n"] - 1 or hashlib.sha256(x.encode()).hexdigest() != z["v"]:
            return False      # eski / geçersiz istek (ya da dinleyici zaten işledi)
        self.log("Sıfırlama isteği alındı (uygulamadan): %.0f TL ile hemen başlatılıyor." % sermaye)
        try:
            self._dal_yaz("zincir", "zincir.json", {"n": n, "v": x, "konu": z.get("konu")}, "Zincir ilerledi (robot)")
            self._dal_yaz("komut", "komut.json", {"id": m["id"], "sermaye": sermaye, "baslangic": "", "zaman": float(m["time"])},
                          "Sıfırla: %d TL (uygulamadan, robot)" % sermaye)
        except Exception as e:
            self.log("UYARI sıfırlama: dal yazılamadı (%s)" % e)
            return False
        self.durum["mesaj"] = "Sıfırlanıyor…"
        self.sifirla(sermaye, time.time())
        self.durum["komut_id"] = m["id"]
        try:
            self.kap_yukle()
        except Exception:
            pass
        self.yayinla(zorla=True)
        return True

    def elle_guncelle(self):
        """Tüm veriyi baştan çek, analiz et, yayımla (uygulamadaki Güncelle düğmesi)."""
        self.log("Güncelle isteği alındı: tüm veriler çekiliyor ve analiz ediliyor.")
        self.durum["mesaj"] = "Güncelleniyor…"
        try:
            # artımlı güncelleme (yalnız yeni mumlar): tam yeniden çekme Yahoo'da 10+ dk sürüp robotu kilitliyordu
            self.komut_uygula()
            self.adim()
            self.fiyat_guncelle()
            self.yayinla(zorla=True)
            self._ek_puan_t = 0                 # düşük hacimli hisselerin puanı bir sonraki döngüde arka planda
            self.log("Güncelleme tamamlandı.")
        except Exception as e:
            self.log("HATA güncelleme: %s" % e)

    def uyu(self, sn):
        """sn saniye bekle; bu arada ~20 saniyede bir Güncelle isteğine, seans içinde dakikada bir
        anlık fiyatlara (TradingView, 15 dk gecikmeli akış) bak."""
        bitis = time.time() + sn
        while True:
            kalan = bitis - time.time()
            if kalan <= 0:
                return
            time.sleep(min(6, kalan))
            self.hata_bildirimleri()
            if self.guncelle_istegi() or getattr(self, "_guncelle_bekliyor", False):
                self._guncelle_bekliyor = False
                self.elle_guncelle()
            if time.time() - getattr(self, "_son_anlik", 0) >= 60:
                self._son_anlik = time.time()
                try:
                    self.anlik_kontrol()
                except Exception as e:
                    self.log("UYARI anlık kontrol: %s" % e)

    def akis(self):
        """borsapy (Borsa MCP'nin kullandığı kütüphane) ile TradingView canlı fiyat akışı (websocket).
        Varsayılan ~15 dk gecikmeli; depo gizlerinde TV_SESSION / TV_SESSION_SIGN varsa (TradingView
        Essential + BIST gerçek zamanlı veri aboneliği) gecikmesiz olur."""
        if getattr(self, "_akis_hata", 0) >= 3:
            return None
        st = getattr(self, "_akis", None)
        try:
            if st is None:
                import borsapy as bp
                if os.environ.get("TV_SESSION"):
                    bp.set_tradingview_auth(session=os.environ["TV_SESSION"], session_sign=os.environ.get("TV_SESSION_SIGN", ""))
                    self.log("Fiyat akışı: TradingView hesabıyla (gerçek zamanlı abonelik varsa gecikmesiz).")
                st = bp.TradingViewStream()
                st.connect(timeout=15)
                self._akis = st
                self._akis_abone = set()
                self.log("Fiyat akışı (borsapy / TradingView websocket) bağlandı.")
            elif not st.is_connected:
                st.connect(timeout=15)
            k = getattr(self, "k", None)
            if k is not None:
                p = k.portfoyler["konsey"]
                iste = set(p.poz) | set(p.bekleyen)
                sk = sorted(((v.get("konsey") or 0, s) for s, v in (k.son_skorlar or {}).items()), reverse=True)
                iste |= {s for _, s in sk[:25]} | {s for _, s in sk[-15:]}
                for sym in iste - self._akis_abone:
                    st.subscribe(sym)
                    self._akis_abone.add(sym)
            return st
        except Exception as e:
            self._akis_hata = getattr(self, "_akis_hata", 0) + 1
            self._akis = None
            self.log("UYARI fiyat akışı: %s (TradingView taramasıyla devam)" % e)
            return None

    def anlik_fiyat(self, sym):
        st = getattr(self, "_akis", None)
        if st is not None:
            try:
                q = st.get_quote(sym)
                if q and q.get("last"):
                    return float(q["last"])
            except Exception:
                pass
        x = (self.fiyat or {}).get(sym)
        return float(x["fiyat"]) if x and x.get("fiyat") else None

    def anlik_kontrol(self):
        """Dakikada bir anlık fiyat: bekleyen emirleri hemen o fiyattan gerçekleştir, stopa değen
        pozisyonu 5 dk barını beklemeden kapat. Fiyat zamanı = şimdi - 15 dk (kaynağın gecikmesi)."""
        k = getattr(self, "k", None)
        tr = simdi_tr()
        dk = tr.hour * 60 + tr.minute
        if k is None or tr.weekday() >= 5 or not (10 * 60 + 15 <= dk <= 18 * 60 + 10):
            return
        self.fiyat_guncelle()
        self.akis()
        p = k.portfoyler["konsey"]
        T = time.time() - (0 if os.environ.get("TV_SESSION") else 900)
        if T <= (k.son_T or 0):
            return
        oldu = []
        for sym in list(p.bekleyen):
            f = self.anlik_fiyat(sym)
            e = p.bekleyen.get(sym)
            if not f or not e:
                continue
            f0 = e.get("fiyat")
            if f0 and e["yon"] in ("AL", "AC") and not e.get("savunma"):
                kac = (f / f0 - 1) if e["yon"] == "AL" else (1 - f / f0)
                if kac > 0.02:
                    p.iptal(sym, T, "fiyat emirden %%%.1f %s kaçtı" % (kac * 100, "yukarı" if e["yon"] == "AL" else "aşağı"))
                    oldu.append("%s emri iptal" % sym)
                    continue
            if e["yon"] == "AL" and sym not in p.poz:
                p.bekleyen.pop(sym)
                p._al_gerceklestir(sym, e, f, T, e.get("atr"))
                oldu.append("%s alındı %.2f" % (sym, f))
            elif e["yon"] == "AC" and sym not in p.poz:
                p.bekleyen.pop(sym)
                p._ac_gerceklestir(sym, e, f, T, e.get("atr"))
                oldu.append("%s açığa satıldı %.2f" % (sym, f))
            elif e["yon"] == "SAT" and sym in p.poz:
                p.bekleyen.pop(sym)
                p._sat_gerceklestir(sym, f, T, e["sebep"])
                oldu.append("%s kapatıldı %.2f" % (sym, f))
        for sym, ps in list(p.poz.items()):
            f = self.anlik_fiyat(sym)
            if not f or ps.get("savunma") or sym in p.bekleyen:
                continue
            p.son_fiyat[sym] = f
            vur = (f >= ps["stop"]) if ps.get("kisa") else (f <= ps["stop"])
            hd = p.hedef_fiyat(ps)
            if not vur and hd is not None and ((f <= hd) if ps.get("kisa") else (f >= hd)):
                p._sat_gerceklestir(sym, f, T, "Kâr al (hedef, anlık)")
                oldu.append("%s kâr alındı %.2f" % (sym, f))
                continue
            if vur:
                iz = (ps["stop"] < ps["ilk_stop"] - 1e-9) if ps.get("kisa") else (ps["stop"] > ps["ilk_stop"] + 1e-9)
                p._sat_gerceklestir(sym, f, T, ("İz süren stop" if iz else "Stop-loss") + " (anlık)")
                oldu.append("%s stop %.2f" % (sym, f))
        if oldu:
            self.yeni_islem = True
            self.log("Anlık fiyatla: " + ", ".join(oldu))
            self.yayinla()

    def dinleyiciyi_tetikle(self):
        """Uygulamadan gelen istekleri (sıfırlama, kullanıcı) okuyan işi ~10 dakikada bir başlat:
        GitHub'ın kendi zamanlayıcısı bunu çoğu zaman saatte bire düşürüyor."""
        if os.environ.get("BULUT_YAYIN") != "1" or time.time() - getattr(self, "_son_dinle", 0) < 230:
            return
        self._son_dinle = time.time()
        try:
            subprocess.run(["gh", "workflow", "run", "komut_dinle.yml", "-R", REPO], timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def sonrakini_baslat(self):
        if os.environ.get("BULUT_YAYIN") != "1":
            return
        try:
            subprocess.run(["gh", "workflow", "run", "robot.yml", "-R", REPO], check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            self.log("Devam çalışması sıraya alındı.")
        except Exception as e:
            self.log("UYARI devam çalışması başlatılamadı: %s" % e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=os.path.join(KOK, "site"))
    ap.add_argument("--onbellek", default=os.path.join(KOK, "onbellek"))
    ap.add_argument("--sure", type=float, default=340, help="dakika")
    a = ap.parse_args()
    b = Bulut(a.site, a.onbellek, a.sure * 60)
    b.calistir()


if __name__ == "__main__":
    main()
