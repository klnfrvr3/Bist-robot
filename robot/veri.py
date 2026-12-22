# -*- coding: utf-8 -*-
"""BIST veri katmanı.

Kaynaklar:
  * yahoo   : Yahoo Finance grafik servisi (ek kütüphane gerekmez, ~15 dk gecikmeli)
  * borsapy : saidsurucu/borsapy (Borsa MCP'nin kullandığı kütüphane; TradingView kaynaklı)
  * otomatik: önce yahoo, olmazsa borsapy

5 dakikalık (son 60 iş günü) ve 1 saatlik (son 2 yıl) barlar Yahoo'dan çekilir.
15 dk, 1 saat, 2 saat, 4 saat ve günlük barlar 5 dakikalıklardan (5 dk verisi
olmayan eski günlerde 1 saatlik barlardan) BIST seansına hizalı olarak üretilir:
canlıda her döngüde yalnız 5 dakikalık barlar indirilir. 1 dakikalık veri (son
~30 gün) yalnız analiz için isteğe bağlıdır. Gün içi veri 09:55 açılış eşleşmesiyle
başlar ve 17:55-18:00 barıyla biter (18:00-18:10 kapanış seansı ayrı bar değildir).
"""
from __future__ import annotations

import json
import os
import threading
from array import array
import time
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=3))          # Türkiye: kalıcı UTC+3
TABAN_DK = 9 * 60 + 30                      # 2s/4s kovaları için gün tabanı (09:30)
SEANS_SONU_DK = 18 * 60 + 10                # 18:10 kapanış seansı sonu
GUN_BITTI_DK = 18 * 60 + 15                 # bu saatten sonra günün son barı kesinleşmiş sayılır

VERI_SONU_DK = 18 * 60                      # gün içi barlar 18:00'de biter

ARALIK_SN = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "1d": 86400}
TF_DK = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "1d": 1440}
TAM_ARALIK = {"1m": "7d", "5m": "60d", "15m": "60d", "1h": "730d"}   # Yahoo sınırları
KISA_ARALIK = {"1m": "1d", "5m": "5d", "15m": "5d", "1h": "1mo"}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# ----------------------------------------------------------------- zaman

def yerel(t):
    return datetime.fromtimestamp(t, TZ)


def gun_no(t):
    """Yerel takvim günü (sıra numarası)."""
    return yerel(t).date().toordinal()


def dakika(t):
    d = yerel(t)
    return d.hour * 60 + d.minute


def gun_epoch(t, dk):
    """t'nin yerel gününde, gece yarısından dk dakika sonrasının epoch'u."""
    d = yerel(t)
    gece = datetime(d.year, d.month, d.day, tzinfo=TZ)
    return int(gece.timestamp()) + dk * 60


def gun_bitti_mi(t, simdi):
    """t'nin ait olduğu işlem günü, simdi itibarıyla kapanmış mı?"""
    if gun_no(simdi) > gun_no(t):
        return True
    return dakika(simdi) >= GUN_BITTI_DK


def tarih_str(t):
    return yerel(t).strftime("%Y-%m-%d")


# ----------------------------------------------------------------- seri

HIZA_SN = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 1800}   # mum başlangıcının uyması gereken adım
VERI_GECIKME_SN = 900


class Seri:
    """Bir sembol/zaman dilimi için OHLCV barları (bellek için sayı dizileri).

    ts: bar başlangıcı (epoch sn), te: barın kapandığı an (karar anı).
    """

    __slots__ = ("aralik", "ts", "te", "o", "h", "l", "c", "v")

    def __init__(self, aralik, ts, o, h, l, c, v, te=None):
        self.aralik = aralik
        self.ts = ts if isinstance(ts, array) else array("q", ts)
        self.o = o if isinstance(o, array) else array("d", o)
        self.h = h if isinstance(h, array) else array("d", h)
        self.l = l if isinstance(l, array) else array("d", l)
        self.c = c if isinstance(c, array) else array("d", c)
        self.v = v if isinstance(v, array) else array("d", v)
        if te is None:
            sn = ARALIK_SN.get(aralik, 3600)
            te = [min(t + sn, gun_epoch(t, SEANS_SONU_DK)) for t in self.ts]
        self.te = te if isinstance(te, array) else array("q", te)

    def __len__(self):
        return len(self.ts)

    @classmethod
    def satirlardan(cls, aralik, rows):
        # Yahoo canlıda her çekimin sonuna o anki fiyatı (ör. 11:40:32 damgalı, O=H=L=C) ekler; bu bir mum değildir.
        # Önbellekte birikip mumları çiftliyor, oluşmakta olan mumu da kapanmış gösteriyordu: hizasız satırlar atılır.
        adim = HIZA_SN.get(aralik)
        if adim and rows:
            rows = [r for r in rows if int(r[0]) % adim == 0]
        if not rows:
            return cls(aralik, [], [], [], [], [], [])
        ts, o, h, l, c, v = (list(x) for x in zip(*rows))
        return cls(aralik, [int(t) for t in ts], o, h, l, c, v)

    def satirlar(self):
        return list(zip(self.ts, self.o, self.h, self.l, self.c, self.v))

    def dilim(self, a, b=None):
        return Seri(self.aralik, self.ts[a:b], self.o[a:b], self.h[a:b], self.l[a:b], self.c[a:b],
                    self.v[a:b], self.te[a:b])

    def ilk_n(self, n):
        return self.dilim(0, n)


def temizle(rows):
    """None değerleri at, sırala, tekrarları sil, son 'anlık görüntü' barını at."""
    temiz = {}
    for r in rows:
        if r is None or len(r) < 5:
            continue
        t, o, h, l, c = r[:5]
        v = r[5] if len(r) > 5 else 0
        if t is None or o is None or h is None or l is None or c is None:
            continue
        try:
            t = int(t)
            o, h, l, c = float(o), float(h), float(l), float(c)
            v = float(v or 0)
        except (TypeError, ValueError):
            continue
        if c <= 0 or o <= 0:
            continue
        hi = max(o, h, l, c)
        lo = min(o, h, l, c)
        temiz[t] = (t, o, hi, lo, c, v)
    out = [temiz[k] for k in sorted(temiz)]
    # Yahoo, seans sonunda 18:00 damgalı, hacmi 0 ve tek fiyatlı bir 'anlık görüntü' barı ekler.
    while out:
        t, o, h, l, c, v = out[-1]
        if dakika(t) >= 18 * 60 and v == 0 and h == l:
            out.pop()
        else:
            break
    return out


def kapali_barlar(seri, simdi):
    """Canlı modda henüz oluşmakta olan son barı çıkar (bakış-ileri hatasını önler). Seri ya da satır listesi alır."""
    satir = not isinstance(seri, Seri)
    if satir:
        seri = Seri.satirlardan("5m", seri) if seri else Seri("5m", [], [], [], [], [], [])
    n = len(seri)
    while n and seri.ts[n - 1] > simdi:
        n -= 1
    # son mum: veri ~15 dk gecikmeli geldiği için ancak kapanışından 15 dk sonra tamamlanmış sayılır
    if n and not gun_bitti_mi(seri.ts[n - 1], simdi) and seri.te[n - 1] + VERI_GECIKME_SN + 5 > simdi:
        n -= 1
    out = seri if n == len(seri) else seri.dilim(0, n)
    return out.satirlar() if satir else out


def _kova_say(dk):
    """Gün içi kova sayısı (09:30 tabanlı, veri 18:00'de biter). Artık süre kovanın yarısından
    kısaysa son kovaya katılır: 1s -> 9 kova (17:30 ayrı, Yahoo ile aynı), 2s -> 4, 4s -> 2."""
    span = VERI_SONU_DK - TABAN_DK
    if dk >= span:
        return 1
    q, r = divmod(span, dk)
    return q + (1 if r * 2 >= dk else 0)


def topla(seri, dk, simdi, ad=None):
    """Kısa barlı seriden dk dakikalık (dk >= 1440: günlük) seri üret. Yalnız tamamlanmış kovalar."""
    gunluk = dk >= 1440
    kova_say = 1 if gunluk else _kova_say(dk)
    gruplar = []          # [(gun, kova, ilk, son)]
    ts_ = seri.ts
    for i in range(len(ts_)):
        t = ts_[i]
        g = gun_no(t)
        if gunluk:
            k = 0
        else:
            k = (dakika(t) - TABAN_DK) // dk
            k = 0 if k < 0 else (kova_say - 1 if k > kova_say - 1 else k)
        if gruplar and gruplar[-1][0] == g and gruplar[-1][1] == k:
            gruplar[-1][3] = i
        else:
            gruplar.append([g, k, i, i])
    ts, te, o, h, l, c, v = [], [], [], [], [], [], []
    S_te, S_o, S_h, S_l, S_c, S_v = seri.te, seri.o, seri.h, seri.l, seri.c, seri.v
    son_n = len(gruplar) - 1
    for n, (g, k, a, b) in enumerate(gruplar):
        son_te = max(S_te[a:b + 1])
        t0 = ts_[a]
        if gunluk or k == kova_say - 1:
            nominal = gun_epoch(t0, VERI_SONU_DK)
        else:
            nominal = gun_epoch(t0, TABAN_DK + (k + 1) * dk)
        if not ((son_te >= nominal) or (n < son_n) or gun_bitti_mi(t0, simdi)):
            continue
        ts.append(gun_epoch(t0, TABAN_DK + (0 if gunluk else k * dk)))   # kovanın başlangıcı (Yahoo gibi)
        te.append(son_te)
        o.append(S_o[a])
        h.append(max(S_h[a:b + 1]))
        l.append(min(S_l[a:b + 1]))
        c.append(S_c[b])
        v.append(sum(S_v[a:b + 1]))
    if ad is None:
        ad = {5: "5m", 15: "15m", 30: "30m", 60: "1h", 120: "2h", 240: "4h"}.get(dk, "1d" if gunluk else "%dm" % dk)
    return Seri(ad, ts, o, h, l, c, v, te)


def ust_zaman_dilimi(s1h, dk, simdi):
    """Geriye uyumluluk: 1 saatlik seriden 2s/4s üret."""
    return topla(s1h, dk, simdi)


def birlestir(a, b):
    """Aynı aralıklı iki seriyi uç uca ekle (a, b'nin ilk barından önce bitmeli)."""
    if not len(a):
        return b
    if not len(b):
        return a
    return Seri(b.aralik, a.ts + b.ts, a.o + b.o, a.h + b.h, a.l + b.l, a.c + b.c, a.v + b.v, a.te + b.te)


# ----------------------------------------------------------------- kaynaklar

class VeriHatasi(Exception):
    pass


_SSL = None


def _ssl_baglam():
    """Sistem sertifikalarıyla HTTPS bağlamı. Android'de (Chaquopy) sistem CA dizinini de yükler."""
    global _SSL
    if _SSL is not None:
        return _SSL
    import re
    import ssl
    ctx = ssl.create_default_context()
    try:
        import certifi  # varsa
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    pem = []
    for d in ("/apex/com.android.conscrypt/cacerts", "/system/etc/security/cacerts"):
        if os.path.isdir(d):
            for ad in os.listdir(d):
                try:
                    with open(os.path.join(d, ad), "r", encoding="ascii", errors="ignore") as f:
                        pem += re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", f.read(), re.S)
                except Exception:
                    pass
    if pem:
        try:
            ctx.load_verify_locations(cadata="\n".join(pem))
        except Exception:
            pass
    _SSL = ctx
    return ctx


def _http_json(url, zaman_asimi=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=zaman_asimi, context=_ssl_baglam()) as r:
        return json.loads(r.read().decode("utf-8"))


def yahoo_cek(sembol, aralik, rng, p1=None, p2=None):
    """(satırlar, bölünmeler) döndürür. Satır: (ts, o, h, l, c, v). p1/p2 verilirse tarih aralığıyla çeker."""
    ysem = urllib.parse.quote(sembol + ".IS")
    son_hata = None
    zaman = ("range=%s" % rng) if p1 is None else ("period1=%d&period2=%d" % (int(p1), int(p2)))
    for deneme in range(4):
        host = "query1.finance.yahoo.com" if deneme % 2 == 0 else "query2.finance.yahoo.com"
        url = ("https://%s/v8/finance/chart/%s?interval=%s&%s"
               "&includePrePost=false&events=div%%7Csplit" % (host, ysem, aralik, zaman))
        try:
            j = _http_json(url)
            ch = j.get("chart") or {}
            if not ch.get("result"):
                hata = ch.get("error") or {}
                raise VeriHatasi("%s %s: %s" % (sembol, aralik, hata.get("description") or hata))
            res = ch["result"][0]
            ts = res.get("timestamp") or []
            q = (res.get("indicators") or {}).get("quote") or [{}]
            q = q[0]
            n = len(ts)

            def kol(ad):
                x = q.get(ad) or []
                return list(x) + [None] * (n - len(x))

            rows = list(zip(ts, kol("open"), kol("high"), kol("low"), kol("close"), kol("volume")))
            bol = []
            for s in ((res.get("events") or {}).get("splits") or {}).values():
                try:
                    oran = float(s["numerator"]) / float(s["denominator"])
                    if oran > 0 and abs(oran - 1) > 1e-9:
                        bol.append((int(s["date"]), oran))
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    pass
            return rows, bol
        except VeriHatasi:
            raise
        except urllib.error.HTTPError as e:
            son_hata = e
            if e.code in (400, 404, 422):
                raise VeriHatasi("%s %s: HTTP %s" % (sembol, aralik, e.code))
        except Exception as e:  # ağ hatası, zaman aşımı, bozuk JSON
            son_hata = e
        time.sleep(1.5 * (deneme + 1))
    raise VeriHatasi("%s %s: Yahoo'ya ulaşılamadı (%s)" % (sembol, aralik, son_hata))


_BP_PERIYOT = {"1m": ["5d", "1d"], "5m": ["1mo", "5d"], "15m": ["3mo", "1mo", "5d"], "1h": ["2y", "1y", "6mo", "3mo"]}
_BP_KISA = {"1m": ["1d", "5d"], "5m": ["5d", "1mo"], "15m": ["5d", "1mo"], "1h": ["1mo", "3mo"]}


def borsapy_var_mi():
    try:
        import borsapy  # noqa: F401
        return True
    except Exception:
        return False


def borsapy_cek(sembol, aralik, kisa=False):
    try:
        import borsapy as bp
    except Exception:
        raise VeriHatasi("borsapy kurulu değil (pip install borsapy)")
    nesne = bp.Index(sembol) if sembol.upper().startswith("XU") else bp.Ticker(sembol)
    son_hata = None
    for per in (_BP_KISA if kisa else _BP_PERIYOT)[aralik]:
        try:
            df = nesne.history(period=per, interval=aralik)
            if df is None or len(df) == 0:
                continue
            kolon = {k.lower(): k for k in df.columns}
            rows = []
            for idx, r in df.iterrows():
                if getattr(idx, "tzinfo", None) is not None:
                    t = int(idx.timestamp())
                else:  # saat dilimi yoksa İstanbul saati kabul et
                    t = int(idx.timestamp()) - 3 * 3600
                rows.append((t, r[kolon["open"]], r[kolon["high"]], r[kolon["low"]],
                             r[kolon["close"]], r[kolon["volume"]] if "volume" in kolon else 0))
            return rows, []
        except Exception as e:
            son_hata = e
    raise VeriHatasi("%s %s: borsapy veri döndürmedi (%s)" % (sembol, aralik, son_hata))


# ----------------------------------------------------------------- yönetici

_hiz_kilit = threading.Lock()
_son_istek = [0.0]


def _hiz_siniri(aralik_sn=0.12):
    """Sunuculara saniyede ~8 istekten fazla gitme."""
    with _hiz_kilit:
        bekle = _son_istek[0] + aralik_sn - time.time()
        if bekle > 0:
            time.sleep(bekle)
        _son_istek[0] = time.time()


# Yahoo: 1 dk ~30 gün, 5 dk ~60 işlem günü (~85 takvim günü), 1 saat ~730 işlem günü (~3 yıl)
SAKLA_GUN = {"1m": 40, "5m": 110, "15m": 110, "1h": 1150}


def _aralik_sec(aralik, son_ts, simdi):
    """Önbellekteki son bara göre ne kadar geriye gidileceğini seç (gereksiz indirmeyi önler)."""
    if son_ts is None:
        return TAM_ARALIK[aralik], True
    bosluk = simdi - son_ts
    if tarih_str(son_ts) == tarih_str(simdi):
        return "1d", False
    if bosluk <= 4 * 86400:
        return "5d", False
    if bosluk <= 25 * 86400 and aralik != "1m":
        return "1mo", False
    return TAM_ARALIK[aralik], True


VARSAYILAN_ARALIKLAR = ("5m", "1h")


def _bos(aralik):
    return Seri(aralik, [], [], [], [], [], [])


def seriler_uret(d, simdi):
    """Ham 5dk/1s(/1dk) barlardan tüm zaman dilimlerini üret (yalnız kapanmış barlar).

    1 saatlik seri: 5 dk verisinin ilk tam gününden önce Yahoo'nun 1 saatlik barları, sonrası 5 dk'lık
    barların toplamı (canlıda yalnız 5 dk çekilir; geçmiş ve canlı aynı yoldan üretilir)."""
    s1y = kapali_barlar(d["1h"], simdi) if d.get("1h") is not None else _bos("1h")
    s5 = kapali_barlar(d["5m"], simdi) if d.get("5m") is not None else None
    out = {}
    if s5 is not None and len(s5):
        t0 = s5.ts[0]
        sinir = gun_epoch(t0, 0)
        if dakika(t0) > 10 * 60 + 30:          # ilk gün yarımsa ertesi günden başla
            sinir += 86400
        j = bisect_left(s5.ts, sinir)
        if j:
            s5 = s5.dilim(j)
        k = bisect_left(s1y.ts, sinir)
        s1 = birlestir(s1y.dilim(0, k), topla(s5, 60, simdi, "1h"))
        out["5m"] = s5
        out["15m"] = topla(s5, 15, simdi, "15m")
    else:
        s1 = s1y
        out["5m"] = _bos("5m")
        out["15m"] = _bos("15m")
    out["1h"] = s1
    out["2h"] = topla(s1, 120, simdi, "2h")
    out["4h"] = topla(s1, 240, simdi, "4h")
    out["1d"] = topla(s1, 1440, simdi, "1d")
    if d.get("1m") is not None:
        out["1m"] = kapali_barlar(d["1m"], simdi)
    return out


class VeriYoneticisi:
    """Önbellekli, artımlı veri çekici. Yalnız eksik kısmı indirir; bölünme görülürse hisseyi baştan çeker."""

    def __init__(self, klasor, kaynak="otomatik", log=print, isci=6, araliklar=VARSAYILAN_ARALIKLAR):
        self.klasor = klasor
        self.kaynak = kaynak
        self.log = log
        self.isci = isci
        self.araliklar = tuple(araliklar)
        os.makedirs(klasor, exist_ok=True)
        self.ham = {}          # sym -> {"5m": Seri, "1h": Seri, ("1m": Seri), "bol": [...], "kaynak": str}
        self.kilit = threading.Lock()
        self.son_kaynak = None

    def ham_ata(self, sym, satirlar, bol=None, kaynak="?"):
        """satirlar: {"5m": [...], "1h": [...], ("1m": [...])} Yahoo biçiminde satırlar."""
        d = {"bol": [tuple(b) for b in (bol or [])], "kaynak": kaynak}
        for ar, rows in satirlar.items():
            d[ar] = Seri.satirlardan(ar, temizle(rows))
        self.ham[sym] = d

    # -- önbellek
    def _yol(self, sym, aralik):
        return os.path.join(self.klasor, "%s_%s.json" % (sym, aralik))

    def _oku(self, sym, aralik):
        try:
            with open(self._yol(sym, aralik), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _yaz(self, sym, aralik, rows, bol, kaynak):
        d = {"zaman": time.time(), "kaynak": kaynak, "rows": rows, "bol": bol}
        tmp = self._yol(sym, aralik) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, separators=(",", ":"))
        os.replace(tmp, self._yol(sym, aralik))

    # -- tek çekim
    def _cek(self, sym, aralik, rng, tam):
        sira = {"yahoo": ["yahoo"], "borsapy": ["borsapy"]}.get(self.kaynak, ["yahoo", "borsapy"])
        hatalar = []
        for k in sira:
            try:
                if k == "yahoo":
                    if aralik == "1m" and tam:
                        rows, bol = self._bir_dakika_parcali(sym)
                    else:
                        _hiz_siniri()
                        rows, bol = yahoo_cek(sym, aralik, rng)
                else:
                    if not borsapy_var_mi():
                        hatalar.append("borsapy kurulu değil")
                        continue
                    _hiz_siniri()
                    rows, bol = borsapy_cek(sym, aralik, kisa=not tam)
                return rows, bol, k
            except Exception as e:
                hatalar.append(str(e))
        raise VeriHatasi("; ".join(hatalar))

    def _bir_dakika_parcali(self, sym, gun=29):
        """Yahoo 1 dk veriyi istek başına en fazla 7 gün verir; son ~30 günü 7'şer günlük parçalarla çek."""
        simdi = int(time.time())
        rows, bol = [], []
        bas = simdi - gun * 86400
        while bas < simdi:
            son = min(simdi, bas + 7 * 86400)
            _hiz_siniri()
            try:
                r, b = yahoo_cek(sym, "1m", None, bas, son)
                rows += [x for x in r if bas <= x[0] < son]
                bol += b
            except VeriHatasi:
                pass
            bas = son
        if not rows:
            raise VeriHatasi("%s 1m: veri yok" % sym)
        return rows, bol

    def _sembol_guncelle(self, sym, tam, araliklar):
        sonuc = {"bol": []}
        simdi = time.time()
        for aralik in araliklar:
            on = None if tam else self._oku(sym, aralik)
            eski = (on or {}).get("rows") or []
            son_ts = eski[-1][0] if eski else None
            rng, tam_mi = _aralik_sec(aralik, son_ts, simdi)
            try:
                rows, bol, kaynak = self._cek(sym, aralik, rng, tam_mi)
            except VeriHatasi as e:
                # yeni halka arzlarda Yahoo uzun aralığı reddeder (HTTP 422): daha kısa aralıkları dene
                if "422" not in str(e) or not tam_mi:
                    raise
                rows = None
                for kisa in {"1h": ["1y", "6mo", "3mo", "1mo"], "5m": ["1mo", "5d"], "15m": ["1mo", "5d"]}.get(aralik, ["5d", "1d"]):
                    try:
                        rows, bol, kaynak = self._cek(sym, aralik, kisa, False)
                        break
                    except VeriHatasi:
                        continue
                if rows is None:
                    raise
            eski_bol = set(tuple(b) for b in ((on or {}).get("bol") or []))
            yeni_bol = set(tuple(b) for b in bol) - eski_bol
            if not tam_mi and yeni_bol and eski:
                # bölünme/bedelsiz: geçmiş fiyatlar değişti, baştan çek
                rows, bol, kaynak = self._cek(sym, aralik, TAM_ARALIK[aralik], True)
                tam_mi = True
            if not tam_mi and eski:
                birlesik = {r[0]: r for r in eski}
                for r in rows:
                    birlesik[r[0]] = r
                rows = [birlesik[k] for k in sorted(birlesik)]
            sinir = simdi - SAKLA_GUN[aralik] * 86400
            rows = [r for r in temizle(rows) if r[0] >= sinir]
            bol_tum = sorted(eski_bol | set(tuple(b) for b in bol))
            self._yaz(sym, aralik, rows, [list(b) for b in bol_tum], kaynak)
            sonuc[aralik] = Seri.satirlardan(aralik, rows)
            sonuc["bol"] = sorted(set(sonuc["bol"]) | set(bol_tum))
            sonuc["kaynak"] = kaynak
        return sonuc

    def _onbellekten(self, sym, araliklar):
        d = {"bol": [], "kaynak": "?"}
        for ar in araliklar:
            on = self._oku(sym, ar)
            if not on or not on.get("rows"):
                return None
            d[ar] = Seri.satirlardan(ar, temizle(on["rows"]))
            d["bol"] = sorted(set(d["bol"]) | set(tuple(b) for b in (on.get("bol") or [])))
            d["kaynak"] = (on.get("kaynak") or "?") + " (önbellek)"
        return d

    def onbellek_yukle(self, semboller, araliklar=None):
        """İnternete çıkmadan önbellekteki veriyi belleğe al (eksik olanların listesini döndürür)."""
        araliklar = tuple(araliklar or self.araliklar)
        eksik = []
        for sym in semboller:
            d = self._onbellekten(sym, araliklar)
            if d:
                self.ham[sym] = d
            else:
                eksik.append(sym)
        return eksik

    def guncelle(self, semboller, tam=False, ilerleme=None, araliklar=None):
        """Sembolleri çek/güncelle. araliklar verilmezse yöneticinin varsayılanları. Başarısızları döndürür."""
        araliklar = tuple(araliklar or self.araliklar)
        basarisiz = []
        tamam = [0]

        def is_(sym):
            try:
                r = self._sembol_guncelle(sym, tam, araliklar)
                with self.kilit:
                    eski = self.ham.get(sym) or {}
                    for ar, v in eski.items():           # bu turda çekilmeyen aralıkları koru
                        if ar not in r and ar not in ("bol", "kaynak"):
                            r[ar] = v
                    self.ham[sym] = r
                    self.son_kaynak = r.get("kaynak")
            except Exception as e:
                d = self._onbellekten(sym, araliklar)
                if d:
                    with self.kilit:
                        eski = self.ham.get(sym) or {}
                        for ar, v in eski.items():
                            if ar not in d and ar not in ("bol", "kaynak"):
                                d[ar] = v
                        self.ham[sym] = d
                    self.log("UYARI %s güncellenemedi, önbellek kullanılıyor: %s" % (sym, e))
                else:
                    basarisiz.append(sym)
                    self.log("HATA %s verisi alınamadı: %s" % (sym, e))
            finally:
                with self.kilit:
                    tamam[0] += 1
                    if ilerleme:
                        ilerleme(tamam[0], len(semboller))

        with ThreadPoolExecutor(max_workers=self.isci) as ex:
            list(ex.map(is_, semboller))
        return basarisiz

    def birak(self, tut):
        tut = set(tut)
        for s in list(self.ham):
            if s not in tut:
                self.ham.pop(s, None)

    def seriler(self, sym, simdi=None):
        """{"5m","15m","1h","2h","4h","1d"(,"1m")} -> Seri (yalnızca kapanmış barlar)."""
        d = self.ham.get(sym)
        if not d:
            return None
        return seriler_uret(d, simdi or time.time())

    def bolunmeler(self, sym):
        d = self.ham.get(sym) or {}
        return [tuple(b) for b in d.get("bol") or []]

    def son_bar(self, sym):
        """En kısa aralıklı ham serinin son barı (fiyat ekranı için)."""
        d = self.ham.get(sym) or {}
        for ar in ("1m", "5m", "15m", "1h"):
            s = d.get(ar)
            if s is not None and len(s):
                return s
        return None
