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
import threading
import time
import traceback
from collections import deque
from datetime import datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from robot import ayarlar as A  # noqa: E402
from robot.evren import endeks_hisseleri, evren_olustur, tv_endeks, tv_fiyatlar  # noqa: E402
from robot.konsey import Konsey, TF_AD  # noqa: E402
from robot.rapor import panel_verisi  # noqa: E402
from robot.veri import TZ, VeriYoneticisi, tarih_str, yerel  # noqa: E402

SURUM = "3.0"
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
# Seçici: seansın ilk dakikasından kapanışa kadar her dakika hem satış hem alış denetlenir (veri 15 dk gecikmeli: 10:15'te 10:00 fiyatı).
SEANS_ARALIK = (10 * 60 + 15, 17 * 60 + 55)
# Bu saate kadar akşamın puanı kullanılır: ilk dakikaların fiyat ve hacmi puanı bozuyor (testte getiriyi düşürdü).
AKSAM_PUANI = 11 * 60 + 15


class YenidenBaslat(BaseException):
    """Robot kendinde giderilemeyen bir takılma gördü: çalışmayı kapatır, sırada bekleyen yedek hemen devralır."""


def bitis_ayarla(bitis, simdi=None):
    """GitHub bir çalışmayı en çok 6 saat yaşatır; devir ~2 dakika sürer. Devri seansın açılışına ve kapanışına denk getirme."""
    t = datetime.fromtimestamp(bitis, TZ)
    dk = t.hour * 60 + t.minute
    for a, b in ((9 * 60 + 45, 11 * 60 + 25), (17 * 60 + 15, 18 * 60 + 20)):
        if t.weekday() < 5 and a <= dk <= b:
            yeni = bitis - (dk - a + 5) * 60
            return yeni if yeni - (simdi or time.time()) > 1800 else bitis
    return bitis


def simdi_tr():
    return datetime.now(TZ)


class Bulut:
    def __init__(self, site, onbellek, sure_sn):
        self.site = site
        self.veri_dir = os.path.join(site, "veri")
        os.makedirs(self.veri_dir, exist_ok=True)
        self.onbellek = onbellek
        os.makedirs(onbellek, exist_ok=True)
        self.bitis = bitis_ayarla(time.time() + sure_sn)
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
        self._nabiz = time.time()
        self._icerde = False

    # ------------------------------------------------------------ yardımcılar
    def log(self, m):
        self._nabiz = time.time()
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
                self.evren = self.arka_planda(evren_olustur, self.onbellek, EVREN_HISSE,
                                              float(self.ayar["min_gunluk_hacim_tl"]), log=self.log)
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

    def arka_planda(self, is_, *a, **kw):
        """Ağdan indirme gibi uzun işi ayrı iş parçacığında yap; bu arada dakikalık fiyat ve satış denetimi sürsün."""
        kutu = {}

        def calis():
            try:
                kutu["sonuc"] = is_(*a, **kw)
            except Exception as e:
                kutu["hata"] = e
        th = threading.Thread(target=calis, daemon=True)
        th.start()
        bas = time.monotonic()
        while th.is_alive():
            th.join(2)
            self.dakikalik()
            if time.monotonic() - bas > 1200:
                raise TimeoutError("%s 20 dakikada bitmedi" % getattr(is_, "__name__", "indirme"))
        if "hata" in kutu:
            raise kutu["hata"]
        return kutu.get("sonuc")

    def veri_guncelle(self, tam_araliklar=False):
        syms = self.semboller()
        hepsi = syms + [self.ayar["endeks"]]
        self.vy.birak(hepsi)
        t0 = time.time()
        if self.ilk_guncelleme:
            eksik = self.vy.onbellek_yukle(hepsi)
            self.log("Önbellekten %d hisse yüklendi, %d eksik; Yahoo'dan güncelleniyor." % (len(hepsi) - len(eksik), len(eksik)))
            basarisiz = self.arka_planda(self.vy.guncelle, hepsi, araliklar=("5m", "1h"))
            self.ilk_guncelleme = False
        else:
            basarisiz = self.arka_planda(self.vy.guncelle, hepsi, araliklar=("5m",))
            yeni = [s for s in hepsi if "1h" not in (self.vy.ham.get(s) or {})]      # listeye yeni giren hisse (ör. az önce alınan)
            if yeni:
                self.arka_planda(self.vy.guncelle, yeni, araliklar=("5m", "1h"))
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

    # ------------------------------------------------------------ seçici (gece eğitilen model, seans içi puan ve karar)
    @property
    def secici_dosya(self):
        return os.path.join(self.onbellek, "secici", "secici.pkl")

    def secici_yukle(self):
        """Eğitilmiş paketi diskten al (yeni sürümü varsa). Başarıyla yüklüyse True."""
        try:
            m = os.path.getmtime(self.secici_dosya)
        except OSError:
            return getattr(self, "_sec", None) is not None
        if getattr(self, "_sec_m", None) == m:
            return True
        try:
            from robot import secici
            d = secici.yukle(self.secici_dosya)
            if d.get("surum") != secici.PAKET_SURUM or d.get("sklearn") != secici.sklearn_surum():
                return False
            self._sec, self._sec_m = d, m
            return True
        except Exception as e:
            self.log("UYARI puan modeli okunamadı: %s" % e)
            return False

    def secici_egitimi(self):
        """Gerekliyse gece işini (günlük veriyi indir, modeli eğit) ayrı süreçte başlat; bitince paketi yükle. Beklemez."""
        is_ = getattr(self, "_sec_is", None)
        if is_ is not None:
            if is_.poll() is None:
                if time.time() - self._sec_is_t > 1500:
                    is_.kill()
                return
            self._sec_is = None
            if is_.returncode == 0 and self.secici_yukle():
                self.log("Puan modeli hazır (%.0f sn): %d hisse, %d işlem günü." % (time.time() - self._sec_is_t, len(self._sec["adlar"]), self._sec["gun_sayisi"]))
                self.secici_gece_puani()
                try:
                    if not self.secici_puanla():
                        self.yayinla(zorla=True)       # seans dışı: yeni sıralama panele hemen yansısın
                except Exception as e:
                    self.log("UYARI yayın: %s" % e)
            else:
                self.log("UYARI puan modeli eğitilemedi (kod %s); eldeki model kullanılıyor." % is_.returncode)
        self.secici_yukle()
        sec = getattr(self, "_sec", None)
        tr = simdi_tr()
        dk = tr.hour * 60 + tr.minute
        sabah = tr.replace(hour=6, minute=0, second=0, microsecond=0).timestamp()
        zorla, self._egit_zorla = getattr(self, "_egit_zorla", False), False
        gerek = sec is None or zorla
        if sec is not None and not zorla:
            from robot.secici import beklenen_gun
            g = beklenen_gun()
            if sec["veri_gun"] < g:
                # o günün kapanışından önce eğitilmişse hemen; sonra eğitildiyse (veri gecikti ya da bayram) 3 saatte bir dene
                gerek = sec["T"] < g * 86400 - 10800 + (18 * 60 + 40) * 60 or time.time() - sec["T"] > 3 * 3600
        # sabah bir kez daha: akşam indirilen kapanışlar geceleyin kesinleşir
        if not gerek and tr.weekday() < 5 and 8 * 60 + 30 <= dk < 9 * 60 + 50 and sec["T"] < sabah:
            gerek = True
        if not gerek or not zorla and time.time() - getattr(self, "_sec_dene", 0) < (1800 if sec is not None else 300):
            return
        if sec is not None and not zorla and time.time() - float(self.durum.get("secici_dene") or 0) < 1800:
            return
        self._sec_dene = self._sec_is_t = time.time()
        self.durum["secici_dene"] = time.time()
        try:
            os.makedirs(os.path.dirname(self.secici_dosya), exist_ok=True)
            with open(os.path.join(os.path.dirname(self.secici_dosya), "semboller.json"), "w") as f:
                json.dump(sorted(self.izinli()), f)
        except Exception as e:
            self.log("UYARI hisse listesi yazılamadı: %s" % e)
        gunluk = open(os.path.join(self.onbellek, "secici.log"), "w")
        self._sec_is = subprocess.Popen([sys.executable, "-m", "robot.secici", os.path.dirname(self.secici_dosya)], cwd=KOK,
                                        stdout=gunluk, stderr=subprocess.STDOUT)
        self.log("Puan modeli yenileniyor: bütün hisselerin günlük geçmişi indiriliyor.")

    def izinli(self):
        """İşlem yapılabilir paylar: Yıldız, Ana, Alt Pazar (Yakın İzleme Pazarı hariç)."""
        if self.evren is None:
            self.semboller()
        return set((self.evren or {}).get("izinli") or [])

    def tercih(self):
        """Puana eklenen hareketlilik ve hacim ağırlığı (ayarlar)."""
        return {"hareket": float(self.ayar.get("secici_hareket", 0) or 0), "hacim": float(self.ayar.get("secici_hacim", 0) or 0),
                **self.kisa_evreni()}

    def kisa_evreni(self):
        n = int(self.ayar.get("secici_haric_endeks", 0) or 0)
        if n not in (30, 50):
            return {"kisa_liste": set(A.BIST30), "kisa_evren": int(self.ayar.get("secici_kisa_evren", 50))}
        b = getattr(self, "_haric", None)
        bugun = simdi_tr().strftime("%Y-%m-%d")
        # okunamadıysa 10 dakikada bir yeniden denenir
        if b is None or b["tarih"] != bugun or (not b["canli"] and time.time() - self._haric_T > 600):
            self._haric, self._haric_T = endeks_hisseleri(self.onbellek, n, self.log), time.time()
        return {"haric": set(self._haric["hisseler"]), "kisa_liste": None, "kisa_evren": 10 ** 6}

    def secici_gece_puani(self):
        """Seans dışında: modelin son tam güne göre verdiği puanlar (yarın için sıralama)."""
        sec = getattr(self, "_sec", None)
        if self.k is None or sec is None:
            return
        from robot import secici
        puan, piyasa = secici.gece_puani(sec, self.izinli(), **self.tercih())
        if len(puan) >= 100:
            self._gece, self._gece_dusus = (sec["veri_gun"], puan), piyasa.get("dusus")
            self.k.secici_puan, self.k.secici_piyasa = puan, dict(piyasa, yon2=secici.yon_tahmini(sec))
            self.k.secici_T = (sec["veri_gun"] * 86400 - 10800) + 18 * 3600 + 600

    def secici_puanla(self):
        """Seans içinde, dakikada bir: bütün hisseleri anlık değerlerle yeniden puanla. Bugünün verisi gelmediyse False."""
        sec = getattr(self, "_sec", None)
        if sec is None or self.k is None or not self.fiyat or time.time() - (self.fiyat_zaman or 0) > 180:
            return False
        from robot import secici
        T = self.fiyat_zaman - 900
        if not secici.gun_basladi(sec, self.fiyat, T):
            return False
        try:
            e = tv_endeks(self.ayar["endeks"])
            self.endeks_anlik = e
        except Exception:
            e = getattr(self, "endeks_anlik", None) or {}
        t = yerel(T)
        puan, piyasa = secici.puanla(sec, self.fiyat, t.hour * 60 + t.minute, xu=e.get("fiyat"), izinli=self.izinli(), **self.tercih())
        if len(puan) < 100:
            return False
        k = self.k
        tr = simdi_tr()
        g = getattr(self, "_gece", None)
        sabah = tr.hour * 60 + tr.minute < AKSAM_PUANI and g is not None and g[0] == sec["veri_gun"]
        if sabah:
            puan = secici.sabah_puani(g[1], puan)
        try:                                      # endeksin bugünkü açılışı bilinmeden tahmin kullanılmaz
            yon2 = secici.yon_tahmini(sec, e.get("acilis")) if e.get("acilis") else None
        except Exception as h:
            yon2 = None
            self.log("UYARI yön tahmini: %s" % h)
        # alım mı açığa satış mı: dün akşamın kapanışına göre, gün boyu değişmez (gün içinde ileri geri dönmesin)
        dusus = getattr(self, "_gece_dusus", None) if g is not None and g[0] == sec["veri_gun"] else None
        k.secici_puan, k.secici_piyasa, k.secici_T = puan, dict(piyasa or {}, sabah=sabah, dusus=dusus, yon2=yon2), T
        return True

    def likidite_tazele(self):
        """Kayma maliyeti için son 20 günün ortalama cirosu (bütün hisseler; veri tazelenince sıfırlanıyor)."""
        p = self.k.portfoyler["konsey"]
        if not hasattr(p, "likidite"):
            p.likidite = {}
        for sym, x in (self.k.secici_puan or {}).items():
            if x.get("adv"):
                p.likidite[sym] = x["adv"]

    def secici_karar(self):
        """Seans boyunca her dakika: puanı düşeni sat, boş yer varsa sıradaki en iyi hisseyi al. İlk saatte akşamın puanıyla."""
        from robot import secici
        k = self.k
        p = k.portfoyler["konsey"]
        tr = simdi_tr()
        dk = tr.hour * 60 + tr.minute
        T = k.secici_T
        if T < (k.islem_bas_T or 0) - 900 or not SEANS_ARALIK[0] <= dk <= SEANS_ARALIK[1]:
            return 0
        sabah = bool((k.secici_piyasa or {}).get("sabah"))
        if dk < AKSAM_PUANI and not sabah:
            return 0                              # akşam puanı yoksa (model yeni kuruldu) ilk saatte karar verilmez
        kap = {}
        try:
            from robot.kap import etkiler
            if self.ayar.get("kap_analizi", True) and getattr(k, "kap_kayit", None):
                kap = etkiler(k.kap_kayit, T, int(self.ayar.get("kap_sure_gun", 3)))
        except Exception:
            pass
        p.gun_kontrol(T)
        self.likidite_tazele()
        return secici.karar(p, k.secici_puan, k.secici_piyasa, T, self.ayar, tarih_str, kap=kap, log=self.log, sabah=sabah,
                            kisa_serbest=k.kisa_serbest(time.time()))

    # ------------------------------------------------------------ robot
    def sifirla(self, sermaye, bas_T):
        onceki, self._icerde = self._icerde, True         # sıfırlama bitene kadar dakikalık denetim eski portföyle işlem yapmasın
        try:
            self._sifirla(sermaye, bas_T)
        finally:
            self._icerde = onceki

    def _sifirla(self, sermaye, bas_T):
        self.ayar = A.dogrula(dict(A.VARSAYILAN, baslangic_sermayesi=sermaye, **BULUT_AYAR))
        seriler, endeks = self.veri_guncelle()
        k = Konsey(self.ayar)
        secici = k.secici_mi()
        k.hazirla(seriler, endeks, son_bar=900 if secici else None)
        k.son_T = bas_T - (0 if secici else ISINMA_GUN * 86400)
        k.islem_bas_T = bas_T
        t0 = time.time()
        k.calistir(T_son=k.ortak_son_T(tolerans=600))
        k.skorlari_tazele()
        eski = getattr(self, "k", None)
        for ad in ("ek_skorlar", "secici_puan", "secici_piyasa", "secici_T"):
            if getattr(eski, ad, None) is not None:
                setattr(k, ad, getattr(eski, ad))
        k.ek_skorlar = getattr(k, "ek_skorlar", None) or {}
        self.k = k
        p = k.portfoyler["konsey"]
        self.log("Robot hazır (%.0f sn): başlangıçtan beri %d işlem, varlık %.2f TL." % (time.time() - t0, len(p.islemler), p.ozkaynak()))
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
        self.durum["mesaj"] = "Son veri %s" % self._t(k.son_T)
        return n

    # ------------------------------------------------------------ yayın
    def _fiyat_listesi(self):
        k = self.k
        p = k.portfoyler["konsey"]
        izlenen = set(self.semboller()) | set(k.secici_puan or {})
        out = []
        izin = self.izinli()
        for kod, f in self.fiyat.items():
            if f.get("tur") == "fund" and kod not in izin:
                continue                          # borsa yatırım fonları listede gösterilmez
            sk = k.robot_puani(kod)
            out.append({"kod": kod, "fiyat": f["fiyat"], "degisim": f["degisim"], "dusuk": f["dusuk"],
                        "yuksek": f["yuksek"], "hacim_tl": f["hacim_tl"], "ad": f["ad"],
                        "robot_izliyor": kod in izlenen, "robot_pozisyon": kod in p.poz,
                        "skor": None if sk is None else round(sk, 3)})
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
            "seans": seans, "calisiyor": True, "basarisiz": self.durum.get("basarisiz") or [],
            "baslangic": self.durum.get("baslangic"), "program_surum": SURUM, "bulut": True,
            "sonraki": None if seans else "borsa kapalı, ilk seansta 10:15'te işleme başlar",
            "denetim": self._denetim(tr) if (self.durum.get("denetim") or {}).get("sayi") else None,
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
        kayit = self.arka_planda(analiz_et, semboller, onceki, gun_geri=1 if onceki else 3, log=self.log)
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
        aralik = (90 if self.k.secici_mi() else 30) * 60
        if not zorla and time.time() - getattr(self, "_ek_puan_t", 0) < aralik:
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
                self._ek_puan_t = time.time() - aralik + 60       # bir dakika sonra yeniden bak
                return
            if th.is_alive():
                self._ek_puan_t = time.time() - aralik + 60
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
                g = grafik_verisi_seri(d, sym, skor=self.k.robot_puani(sym) if self.k.secici_mi() else (sk or {}).get("konsey"))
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
        if self.secici_yukle():
            self.secici_gece_puani()
            self.secici_puanla()
        self.yayinla(zorla=True)
        self.yedek_hazirla()
        tatil_gunu = None
        dinlenme_log = None
        while True:
            self._nabiz = time.time()
            self.dinleyiciyi_tetikle()
            self.yedek_hazirla()
            if self.k.secici_mi():
                try:
                    self.secici_egitimi()
                except Exception as e:
                    self.log("UYARI puan modeli: %s" % e)
            tr = simdi_tr()
            dk = tr.hour * 60 + tr.minute
            kalan = self.bitis - time.time()
            if kalan < DONGU + 120:
                # GitHub bir çalışmayı en çok 6 saat yaşatır; sırada bekleyen yedek hemen devralır (gece gündüz kesintisiz).
                self.log("Bu çalışmanın süresi doldu; bir sonraki çalışma devralacak.")
                if not self.sirada_var():
                    self.sonrakini_baslat()
                break
            seans_disi = tr.weekday() >= 5 or dk >= 18 * 60 + 35 or dk < SEANS_BAS or tatil_gunu == tr.date()
            if seans_disi:
                if dinlenme_log != tr.date() and (dk >= 18 * 60 + 35 or tr.weekday() >= 5 or tatil_gunu == tr.date()):
                    dinlenme_log = tr.date()
                    self.log("Seans kapandı: son durum yayımlandı; robot açık, akşam çalışmasını yapıyor.")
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
                self.uyu(max(5, min(30 if getattr(self, "_sec_is", None) else 240, kalan - DONGU - 150)))
                try:
                    if self.komut_uygula():          # uygulamadan gelen sıfırlama seans dışında da uygulanır
                        self.yayinla(zorla=True)
                except Exception as e:
                    self.log("HATA komut: %s" % e)
                continue
            # günün ilk barı yoksa ve öğleden sonra olduysa (bayram/tatil): bugünü seans dışı say
            if dk >= 12 * 60 and time.time() - self.son_bar_degisim > 150 * 60 and not self._denetim(tr)["sayi"]:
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
                    if time.time() - getattr(self, "_ek_puan_t", 0) >= (90 if self.k.secici_mi() else 30) * 60:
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
        """Uzun süren işlerin arasında: dakikalık denetim ve ~6 sn'de bir uygulamadan gelen sıfırlama isteği (Güncelle sonra işlenir)."""
        self.dakikalik()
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
            if self.k.secici_mi():
                self.secici_puanla()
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
            if getattr(self, "_sec_is", None) is not None and self._sec_is.poll() is not None:
                try:
                    self.secici_egitimi()          # biten eğitimi beklemeden devreye al
                except Exception as e:
                    self.log("UYARI puan modeli: %s" % e)
            if self.guncelle_istegi() or getattr(self, "_guncelle_bekliyor", False):
                self._guncelle_bekliyor = False
                self.elle_guncelle()
            self.dakikalik()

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
                kaynak = k.secici_puan if k.secici_mi() else (k.son_skorlar or {})
                sk = sorted(((k.robot_puani(s) or 0, s) for s in kaynak), reverse=True)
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
        x = (self.fiyat or {}).get(sym)
        f = float(x["fiyat"]) if x and x.get("fiyat") else None
        st = getattr(self, "_akis", None)
        if st is not None:
            try:
                q = st.get_quote(sym)
                if q and q.get("last") and (f is None or abs(float(q["last"]) / f - 1) < 0.02):
                    return float(q["last"])       # akış taramadan kopuksa (ör. sabah dünün fiyatı kalmışsa) tarama geçerli
            except Exception:
                pass
        return f

    def kilit(self, sym, f=None):
        """Hisse şu an tavana (+1) / tabana (-1) kilitli mi? Fiyat günün en yükseğinde (en düşüğünde) ve sınırdaysa kilitli say."""
        x = (self.fiyat or {}).get(sym) or {}
        d = x.get("degisim")
        if d is None or not x.get("fiyat"):
            return 0
        if d >= 9.4 and x["fiyat"] >= (x.get("yuksek") or 0) * 0.9999:
            return 1
        if d <= -9.4 and x["fiyat"] <= (x.get("dusuk") or 1e12) * 1.0001:
            return -1
        return 0

    # ------------------------------------------------------------ kendi kendine yeten robot
    def dakikalik(self):
        """Dakikalık denetim. Uzun süren her işin arasından da çağrılır: robot seans içinde gözünü fiyatlardan ayırmaz."""
        self._nabiz = time.time()
        if self._icerde or time.time() - getattr(self, "_son_anlik", 0) < 60:
            return
        self._icerde = True
        try:
            self._son_anlik = time.time()
            try:
                self.anlik_kontrol()
            except Exception as e:
                self.log("UYARI anlık kontrol: %s" % e)
            self.oz_denetim()
        finally:
            self._icerde = False

    def _denetim(self, tr=None):
        """Bugünün denetim sayacı: kaç kez bakıldı, en son ne zaman, iki bakış arasındaki en uzun süre."""
        gun = (tr or simdi_tr()).strftime("%Y-%m-%d")
        d = self.durum.get("denetim") or {}
        return d if d.get("gun") == gun else {"gun": gun, "sayi": 0, "son": None, "en_uzun_sn": 0}

    def denetim_say(self, tr=None):
        d, simdi = dict(self._denetim(tr)), time.time()
        if d["son"]:
            d["en_uzun_sn"] = max(d["en_uzun_sn"], int(simdi - d["son"]))
        d["sayi"], d["son"] = d["sayi"] + 1, simdi
        self.durum["denetim"] = d

    def oz_denetim(self):
        """Robot kendini denetler: seans içinde puanlar 12 dakika yenilenemezse önce puan modelini yeniden kurar,
        12 dakika sonra hâlâ düzelmediyse kendini yeniden başlatır (saatte en çok bir kez)."""
        tr, simdi = simdi_tr(), time.time()
        dk = tr.hour * 60 + tr.minute
        if self.k is None or not self.k.secici_mi() or tr.weekday() >= 5 or not 10 * 60 + 40 <= dk <= 17 * 60 + 50:
            return
        d = self._denetim(tr)
        if d["son"]:
            sorun = simdi - max(d["son"], self.basla) > 720 and "puanlar %d dakikadır yenilenemiyor" % ((simdi - d["son"]) / 60)
        else:                                     # bugün hiç puan verilemedi: borsa açıksa (yeni bar geliyorsa) sorun bizde
            sorun = simdi - self.basla > 720 and tarih_str(self.k.son_T or 0) == tarih_str(simdi) and "bugün puan verilemedi"
        if not sorun:
            self._onarim_t = None
            return
        if getattr(self, "_onarim_t", None) is None:
            self._onarim_t = simdi
            self._egit_zorla = True
            self.log("UYARI %s; robot kendini onarıyor (puan modeli yeniden kuruluyor)." % sorun)
        elif simdi - self._onarim_t > 720 and simdi - float(self.durum.get("yeniden_T") or 0) > 3600:
            self.durum["yeniden_T"] = simdi
            raise YenidenBaslat(sorun)

    def bekci_baslat(self, seans_sn=600, disi_sn=1800, adim=20):
        """Ayrı nöbetçi: ana döngü donarsa (seansta 10, seans dışında 30 dakika hareketsizlik) çalışmayı kapatır, yedek devralır."""
        def nobet():
            while True:
                time.sleep(adim)
                tr = simdi_tr()
                seans = tr.weekday() < 5 and 10 * 60 <= tr.hour * 60 + tr.minute <= 18 * 60 + 20
                if time.time() - self._nabiz > (seans_sn if seans else disi_sn):
                    print("HATA robot dondu; nöbetçi kapatıyor, yedek devralacak.", flush=True)
                    if not self.sirada_var():
                        self.sonrakini_baslat()
                    os._exit(3)
        threading.Thread(target=nobet, daemon=True).start()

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
        if k.secici_mi():
            try:
                if self.secici_puanla():
                    self.denetim_say(tr)
                    onceki = set(p.bekleyen)
                    if self.secici_karar():
                        self.log("Karar: " + "; ".join("%s %s (%s)" % (e["yon"], x, e["sebep"]) for x, e in p.bekleyen.items() if x not in onceki))
            except Exception as e:
                self.log("UYARI puan / karar: %s\n%s" % (e, traceback.format_exc()[-600:]))
            self.likidite_tazele()
        elif self.fiyat_zaman is None:
            return
        for sym in sorted(p.bekleyen, key=lambda x: p.bekleyen[x]["yon"] != "SAT"):      # önce satışlar: alışın parası oradan
            f = self.anlik_fiyat(sym)
            e = p.bekleyen.get(sym)
            if not f or not e:
                continue
            kilit = self.kilit(sym, f)
            if kilit > 0 and e["yon"] == "AL":
                p.iptal(sym, T, "hisse tavana kilitli, satıcı yok")
                oldu.append("%s emri iptal (tavan)" % sym)
                continue
            ps = p.poz.get(sym)
            if e["yon"] == "SAT" and ps and (kilit < 0 if not ps.get("kisa") else kilit > 0):
                continue                          # tabanda alıcı yok: satış emri açılana kadar bekler
            f0 = e.get("fiyat")
            if f0 and e["yon"] in ("AL", "AC") and not e.get("savunma"):
                kac = (f / f0 - 1) if e["yon"] == "AL" else (1 - f / f0)
                if kac > 0.02:
                    p.iptal(sym, T, "fiyat emirden %%%.1f %s kaçtı" % (kac * 100, "yukarı" if e["yon"] == "AL" else "aşağı"))
                    oldu.append("%s emri iptal" % sym)
                    continue
            if e["yon"] == "AL" and (sym not in p.poz or e.get("ekle")):
                n = (p.poz.get(sym) or {}).get("adet", 0)
                p.bekleyen.pop(sym)
                p._al_gerceklestir(sym, e, f, T, e.get("atr"))
                if (p.poz.get(sym) or {}).get("adet", 0) > n:      # para yetmediyse alış gerçekleşmez
                    oldu.append("%s alındı %.2f" % (sym, f))
            elif e["yon"] == "AC" and sym not in p.poz:
                p.bekleyen.pop(sym)
                p._ac_gerceklestir(sym, e, f, T, e.get("atr"))
                if sym not in p.poz:
                    continue
                oldu.append("%s açığa satıldı %.2f" % (sym, f))
            elif e["yon"] == "SAT" and sym in p.poz:
                p.bekleyen.pop(sym)
                p._sat_gerceklestir(sym, f, T, e["sebep"])
                oldu.append("%s kapatıldı %.2f" % (sym, f))
        for sym in [x for x, e in p.bekleyen.items() if e.get("ekle")]:
            p.iptal(sym, T, "ekleme gerçekleşmedi, yeniden denenecek")   # açık pozisyonun stop denetimini engellemesin
        for sym, ps in list(p.poz.items()):
            f = self.anlik_fiyat(sym)
            if not f or ps.get("savunma"):
                continue
            p.son_fiyat[sym] = f
            if sym in p.bekleyen or (self.kilit(sym, f) > 0 if ps.get("kisa") else self.kilit(sym, f) < 0):
                continue
            p.iz_guncelle(ps, f)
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

    def sirada_var(self):
        """Bu çalışma biterse (ya da çökerse) hemen devralacak bir çalışma GitHub sırasında bekliyor mu?"""
        if os.environ.get("BULUT_YAYIN") != "1":
            return True
        try:
            out = subprocess.run(["gh", "run", "list", "-w", "robot.yml", "-R", REPO, "-L", "10", "--json", "databaseId,status"],
                                 check=True, timeout=60, capture_output=True).stdout
            return any(x["status"] != "completed" and str(x["databaseId"]) != os.environ.get("GITHUB_RUN_ID")
                       for x in json.loads(out))
        except Exception:
            return False

    def yedek_hazirla(self):
        """Sırada hep bir yedek beklesin: aynı anda tek robot çalışır, bu çalışma durduğu an yedek devralır."""
        if time.time() - getattr(self, "_yedek_bak", 0) < 900:
            return
        self._yedek_bak = time.time()
        if not self.sirada_var():
            self.sonrakini_baslat()

    def sonrakini_baslat(self):
        if os.environ.get("BULUT_YAYIN") != "1":
            return
        try:
            subprocess.run(["gh", "workflow", "run", "robot.yml", "-R", REPO], check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            self.log("Yedek çalışma sıraya alındı.")
        except Exception as e:
            self.log("UYARI yedek çalışma başlatılamadı: %s" % e)


def cokme_bekle(onbellek):
    """Art arda çökmede bekleme süresi (sn): 30, 60, 120 ... en çok 15 dakika."""
    yol = os.path.join(onbellek, "cokme.json")
    try:
        with open(yol) as f:
            d = json.load(f)
    except Exception:
        d = {}
    n = int(d.get("n", 0)) + 1 if time.time() - float(d.get("T", 0)) < 3600 else 1
    try:
        with open(yol, "w") as f:
            json.dump({"n": n, "T": time.time()}, f)
    except OSError:
        pass
    return min(30 * 2 ** (n - 1), 900)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=os.path.join(KOK, "site"))
    ap.add_argument("--onbellek", default=os.path.join(KOK, "onbellek"))
    ap.add_argument("--sure", type=float, default=340, help="dakika")
    a = ap.parse_args()
    b = Bulut(a.site, a.onbellek, a.sure * 60)
    b.bekci_baslat()
    try:
        b.calistir()
        return 0
    except YenidenBaslat as e:
        b.log("Robot kendini yeniden başlatıyor: %s." % e)
        bekle, kod = 0, 0
    except Exception as e:
        b.log("HATA robot durdu, kendini yeniden başlatacak: %s\n%s" % (e, traceback.format_exc()[-800:]))
        bekle, kod = cokme_bekle(a.onbellek), 1
    try:
        if b.k is not None:
            b.yayinla(zorla=True)
    except Exception as e:
        b.log("UYARI yayın: %s" % e)
    time.sleep(bekle)
    if not b.sirada_var():
        b.sonrakini_baslat()
    return kod


if __name__ == "__main__":
    sys.exit(main())
