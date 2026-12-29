# -*- coding: utf-8 -*-
"""Hisse seçici: bütün payların 2000'den bugüne günlük geçmişiyle eğitilen sıralama modeli.

Soru: "Bu hisse önümüzdeki 2 / 3 / 5 / 10 günde diğer hisselere göre ne kadar iyi gider?"
Dört ufuk için ayrı model eğitilir, tahminler hisseler arasında sıraya çevrilip ortalanır.

Özellikler iki parçadan kurulur; eğitimde ve seans içinde AYNI kod çalışır:
  ozet(P)            : her gün için, bir önceki güne kadarki geçmişin özeti
  birlestir(z, ...)  : o özet + bugünün (tam ya da yarım) açılış / yüksek / düşük / son / ciro değerleri
Seans içinde bugünün değerleri TradingView taramasından gelir; ciro, günün o saatine kadarki olağan payına bölünür.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pickle
import time
import warnings

import numpy as np

UFUKLAR = (2, 3, 5, 10)
OZ_AD = ("ret", "gap", "gunici", "konum", "hi", "lo", "r1d", "r3", "r5", "r20", "r60", "r120", "r250", "clp", "v20", "v60",
         "rv", "rv5", "ladv", "hi20", "lo20", "hi60", "hi250", "sm20", "sm50", "sm200", "maxr")
PIYASA_AD = ("p_gen50", "p_gen1", "p_xr1", "p_xr5", "p_xr20", "p_xsm50")   # o günkü piyasa hali (bütün hisselerde aynı)
MIN_HACIM = 1e7              # son 20 gün ortalama ciro (TL, bugünün piyasa büyüklüğüyle)
COKME = -0.80                 # bir yıllık zirvesinden bu orandan fazla düşmüş hisse alınmaz (testte getiriyi azaltmadı)
EPS = 1e-9
PAKET_SURUM = 7              # gece paketinin biçimi; değişirse model yeniden eğitilir


# ---------------------------------------------------------------- günlük panel
class Panel:
    """Gün x hisse dizileri (kurumsal işlemler düzeltilmiş). Son satır bugün olabilir (henüz boş)."""

    def __init__(self, gunler, adlar, O, H, L, C, V, endeks="XU100"):
        self.G = np.asarray(gunler)
        self.adlar = [str(a) for a in adlar]
        self.D, self.S = O.shape
        self.O, self.H, self.L, self.C, self.V = [np.array(x, dtype=np.float64) for x in (O, H, L, C, V)]
        self.xu = self.adlar.index(endeks) if endeks in self.adlar else None
        self.hisse = np.array([not a.startswith("XU") for a in self.adlar])
        self._temizle()

    def _temizle(self):
        O, H, L, C, V = self.O, self.H, self.L, self.C, self.V
        kotu = ~(C > 0) | ~(O > 0)
        for X in (O, H, L, C, V):
            X[kotu] = np.nan
        self.H = H = np.fmax(H, np.fmax(O, C))
        self.L = L = np.fmin(np.where(L > 0, L, np.nan), np.fmin(O, C))
        self.yil = np.array([yil_(g) for g in self.G])
        # günlük fiyat sınırı: Mart 2020'ye kadar ±%20, sonrası ±%10. Bunu aşan boşluk = bölünme / bedelsiz / hak kullanımı
        self.sinir = np.where(self.yil >= 2020.17, 0.10, 0.20)[:, None]
        CF = doldur(C)
        PC = kay(CF, 1)
        lim = self.sinir + np.where(self.sinir > 0.15, 0.025, 0.015)
        r, rc = O / PC - 1, C / PC - 1
        self.olay = ((np.abs(r) > lim) | (np.abs(rc) > lim)) & ~np.isnan(PC)
        if self.xu is not None:
            self.olay[:, self.xu] = False
        kat = np.where(self.olay, np.where(np.abs(r) > lim, 1 + np.nan_to_num(r), 1 + np.nan_to_num(rc)), 1.0)
        F = np.ones((self.D, self.S))
        if self.D > 1:
            F[:-1] = np.cumprod(kat[:0:-1], axis=0)[::-1]
        self.TL = np.nan_to_num(C * V)
        for ad in "OHLC":
            setattr(self, ad, getattr(self, ad) * F)
        self.CF = doldur(self.C)
        self.PC = kay(self.CF, 1)
        self.adv = kay(kayan_ort(self.TL, 20), 1)
        top = np.nansum(np.where(self.hisse[None], self.adv, np.nan), axis=1)
        self.top = np.where(top > 0, top, np.nan)
        self.top_bugun = float(np.nanmedian(self.top[-60:])) if np.isfinite(self.top[-60:]).any() else 1.0
        self.ADV = self.adv * (self.top_bugun / self.top)[:, None]

    def gecerli(self):
        """Model için kullanılabilir (gün, hisse): likit, o gün işlem görmüş, sınıra yapışmamış, en az 60 günlük geçmiş."""
        C, H, L = self.C, self.H, self.L
        islem = ~np.isnan(C) & (np.nan_to_num(self.V) > 0) & (H - L > 1e-6 * C)
        with np.errstate(invalid="ignore"):
            return (self.hisse[None] & (self.ADV > MIN_HACIM) & islem & ~self.olay
                    & (np.cumsum(~np.isnan(C), 0) > 60) & (np.abs(C / self.PC - 1) < self.sinir - 0.015))


def sklearn_surum():
    import sklearn
    return sklearn.__version__


def yil_(g):
    t = dt.date(1970, 1, 1) + dt.timedelta(days=int(g))
    return t.year + (t.month - 1) / 12.0


def doldur(X):
    m = ~np.isnan(X)
    i = np.where(m, np.arange(X.shape[0])[:, None], 0)
    np.maximum.accumulate(i, axis=0, out=i)
    return X[i, np.arange(X.shape[1])[None]]


def kay(X, n):
    y = np.full_like(X, np.nan)
    if n < X.shape[0]:
        y[n:] = X[:-n] if n else X
    return y


def kayan_ort(X, n):
    c = np.cumsum(np.vstack([np.zeros((1, X.shape[1])), np.nan_to_num(X)]), 0)
    y = np.full(X.shape, np.nan)
    if X.shape[0] >= n:
        y[n - 1:] = (c[n:] - c[:-n]) / n
    return y


def _kayan(X, n, ne):
    """NaN'ları atlayarak kayan toplam / kareler / sayı (ne='t','k','s')."""
    m = ~np.isnan(X)
    Z = np.where(m, X, 0.0)
    if ne == "k":
        Z = Z * Z
    elif ne == "s":
        Z = m.astype(float)
    c = np.cumsum(np.vstack([np.zeros((1, X.shape[1])), Z]), 0)
    y = np.empty(X.shape)
    d = X.shape[0]
    a = np.maximum(np.arange(1, d + 1) - n, 0)
    y[:] = c[1:] - c[a]
    return y


def _kayan_uc(X, n, en=np.fmax):
    """Kayan en büyük / en küçük (NaN atlar); ikili katlama ile O(D log n)."""
    y = X.copy()
    k = 1
    while k < n:
        s = min(k, n - k)
        z = np.full_like(y, np.nan)
        z[s:] = y[:-s]
        y = en(y, z)
        k += s
    return y


def ozet(P, son=False):
    """Her gün d için d-1'e kadarki geçmişin özeti. son=True: yalnız son satır (seans içi kullanım)."""
    C, H, L, O, CF, PC, TL = P.C, P.H, P.L, P.O, P.CF, P.PC, P.TL
    with np.errstate(invalid="ignore", divide="ignore"):
        dr = np.where(np.isnan(C), np.nan, C / PC - 1)
        HF, LF = np.fmax(H, CF), np.fmin(L, CF)
        konum = (C - L) / np.maximum(H - L, EPS)
        z = {"PC": PC, "ADV": P.ADV, "adv": P.adv}
        for n in (3, 5, 20, 60, 120, 250):
            z["c%d" % n] = kay(CF, n)
        z["r1d"], z["clp"] = kay(dr, 1), kay(konum, 1)
        for n in (20, 60):
            for ne in "tks":
                z["d%s%d" % (ne, n)] = kay(_kayan(dr, n - 1, ne), 1)
        z["tl4"] = kay(_kayan(TL, 4, "t"), 1)
        z["tl60"] = kay(kayan_ort(TL, 60), 1)
        for n in (20, 60, 250):
            z["h%d" % n] = kay(np.where(_kayan(HF, n, "s") >= max(3, n // 2), _kayan_uc(HF, n), np.nan), 1)
        z["l20"] = kay(np.where(_kayan(LF, 20, "s") >= 10, _kayan_uc(LF, 20, np.fmin), np.nan), 1)
        for n in (20, 50, 200):
            z["ct%d" % n] = kay(_kayan(CF, n - 1, "t"), 1)
            z["cs%d" % n] = kay(_kayan(CF, n - 1, "s"), 1)
        z["mx19"] = kay(_kayan_uc(dr, 19), 1)
    if son:
        z = {k: v[-1:] for k, v in z.items()}
    return z


def birlestir(z, o, h, l, c, tl):
    """Geçmiş özeti + bugünün değerleri -> özellikler (son eksen OZ_AD sırasında, float32)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        PC = z["PC"]
        r = c / PC - 1
        F = {"ret": r, "gap": o / PC - 1, "gunici": c / o - 1, "konum": (c - l) / np.maximum(h - l, EPS),
             "hi": h / PC - 1, "lo": l / PC - 1, "r1d": z["r1d"], "clp": z["clp"]}
        for n in (3, 5, 20, 60, 120, 250):
            F["r%d" % n] = c / z["c%d" % n] - 1
        for n in (20, 60):
            t, k, s = z["dt%d" % n] + r, z["dk%d" % n] + r * r, z["ds%d" % n] + 1
            v = np.sqrt(np.maximum(k - t * t / s, 0) / np.maximum(s - 1, 1))
            F["v%d" % n] = np.where(s >= max(3, n // 2), v, np.nan)
        F["rv"] = tl / np.maximum(z["adv"], 1)
        F["rv5"] = (z["tl4"] + tl) / 5 / np.maximum(z["tl60"], 1)
        F["ladv"] = np.log10(np.maximum(np.nan_to_num(z["ADV"], nan=1.0), 1))
        F["hi20"], F["hi60"], F["hi250"], F["lo20"] = c / z["h20"] - 1, c / z["h60"] - 1, c / z["h250"] - 1, c / z["l20"] - 1
        for n in (20, 50, 200):
            s = z["cs%d" % n] + 1
            F["sm%d" % n] = np.where(s >= n // 2, c / ((z["ct%d" % n] + c) / s) - 1, np.nan)
        F["maxr"] = np.fmax(z["mx19"], r)
        return np.stack([np.broadcast_to(np.asarray(F[k], np.float32), r.shape) for k in OZ_AD], -1)


def _sm50_ust(z, c):
    with np.errstate(invalid="ignore", divide="ignore"):
        s = z["cs50"] + 1
        return np.where(s >= 25, c / ((z["ct50"] + c) / s) > 1, np.nan)


def piyasa(z, c, gec, xu, xc=None):
    """Piyasanın o günkü hali: (..., 6). z/c/gec: (gün, hisse) dizileri; xu: endeks sütunu; xc: endeksin son değeri (seans içi)."""
    xc = c[:, xu] if xc is None else np.asarray([xc], float)
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        g50 = np.nanmean(np.where(gec, _sm50_ust(z, c), np.nan), axis=1)
        r = c / z["PC"] - 1
        g1 = np.nanmean(np.where(gec & ~np.isnan(r), r > 0, np.nan), axis=1)
        s = z["cs50"][:, xu] + 1
        sm = np.where(s >= 45, xc / ((z["ct50"][:, xu] + xc) / s) - 1, np.nan)
        return np.stack([g50, g1, xc / z["PC"][:, xu] - 1, xc / z["c5"][:, xu] - 1, xc / z["c20"][:, xu] - 1, sm], -1)


# ---------------------------------------------------------------- eğitim
def hedefler(P, n):
    """Ertesi gün açılışta alıp n gün sonra açılışta satmanın getirisi (tavana kilitli açılışta alınamaz)."""
    O = np.where(np.isnan(P.O), P.CF, P.O)
    y = np.full((P.D, P.S), np.nan)
    if P.D > n + 1:
        y[:-(n + 1)] = O[n + 1:] / O[1:-n] - 1
        with np.errstate(invalid="ignore"):
            alinir = ~np.isnan(P.O[1:]) & (np.nan_to_num(P.V[1:]) > 0) & (P.O[1:] / P.CF[:-1] - 1 < P.sinir[1:] - 0.005)
        y[:-1][~alinir] = np.nan
    return y


def egit(P, z=None, son_gun=None, ufuklar=UFUKLAR, bas_yil=2007.0, adim=3, tohumlar=(0,), it=150, kirp=0.15,
         aileler=(0, 1), log=lambda *a: None):
    """son_gun: yalnız bu gün indeksine kadarki veriyle eğit (ileriye dönük sınama için).
    aileler: 0 = yalnız hisse özellikleri, 1 = hisse + piyasa özellikleri. İkisinin ortalaması zayıf piyasada tek başlarına
    olduklarından dengeli çıktı. {(ufuk, aile): [model, ...]} döndürür."""
    from sklearn.ensemble import HistGradientBoostingRegressor as HG
    son_gun = P.D if son_gun is None else son_gun
    z = ozet(P) if z is None else z
    gec = P.gecerli()
    PY = piyasa(z, P.CF, gec, P.xu).astype(np.float32)
    M = {}
    for n in ufuklar:
        t0 = time.time()
        y = hedefler(P, n)
        m = gec & ~np.isnan(y)
        ort = np.nansum(np.where(m, y, 0), 1) / np.maximum(m.sum(1), 1)
        rel = np.clip(y - ort[:, None], -kirp, kirp)
        m[max(0, son_gun - n - 3):] = False
        m[:max(260, int(np.searchsorted(P.yil, bas_yil)))] = False
        m[np.arange(P.D) % adim != 0] = False
        d, s = np.where(m)
        X = birlestir({k: v[d, s] for k, v in z.items()}, P.O[d, s], P.H[d, s], P.L[d, s], P.C[d, s], P.TL[d, s])
        X = np.concatenate([X, PY[d]], 1)
        for a in aileler:
            Xa = X if a else X[:, :len(OZ_AD)]
            M[n, a] = [HG(max_iter=it, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=800, l2_regularization=20,
                          random_state=t).fit(Xa, rel[d, s]) for t in tohumlar]
        log("model %d gün: %d örnek, %.0f sn" % (n, len(d), time.time() - t0))
    return M


def tahmin(M, X):
    """X: (n, hisse + piyasa özellikleri). {(ufuk, aile): tahmin} (beklenen göreli getiri)."""
    return {k: np.mean([m.predict(X if k[1] else X[:, :len(OZ_AD)]) for m in ml], 0) for k, ml in M.items()}


# ---------------------------------------------------------------- veri
def panel_kur(satirlar, bugun=None):
    """satirlar: {sembol: [(ts,o,h,l,c,v),...]} (günlük). bugun: gün numarası; verilirse o gün için boş satır eklenir."""
    adlar = sorted(satirlar)
    gun = {}
    for s in adlar:
        gun[s] = np.array([(int(r[0]) + 10800) // 86400 for r in satirlar[s]], dtype=np.int64)
    u, n = np.unique(np.concatenate([gun[s] for s in adlar]), return_counts=True)
    med = np.array([np.median(n[max(0, i - 40):i + 40]) for i in range(len(n))])
    G = u[(n >= 0.5 * med) & ((u + 3) % 7 < 5)]
    if bugun is not None:
        G = G[G < bugun]
        G = np.append(G, bugun)
    D, S = len(G), len(adlar)
    A = [np.full((D, S), np.nan) for _ in range(5)]
    for j, s in enumerate(adlar):
        r = np.array([[np.nan if x is None else x for x in q[1:6]] for q in satirlar[s]], dtype=np.float64)
        i = np.searchsorted(G, gun[s])
        k = (i < D) & (G[np.minimum(i, D - 1)] == gun[s])
        if bugun is not None:
            k &= gun[s] < bugun
        for q in range(5):
            A[q][i[k], j] = r[k, q]
    return Panel(G, adlar, *A)


def kaydet(yol, d):
    with open(yol + ".tmp", "wb") as f:
        pickle.dump(d, f, protocol=4)
    os.replace(yol + ".tmp", yol)


def yukle(yol):
    with open(yol, "rb") as f:
        return pickle.load(f)


# ---------------------------------------------------------------- canlı puan
# Günün o dakikasına kadar gerçekleşen cironun günlük ciroya oranı (medyan; 28 Eyl - 21 Ara 2026, 19.202 hisse-gün)
CIRO_EGRI = ((600, 0.03), (625, 0.150), (655, 0.241), (685, 0.318), (715, 0.381), (745, 0.434), (775, 0.483), (805, 0.529),
             (835, 0.574), (865, 0.618), (895, 0.666), (925, 0.716), (955, 0.767), (985, 0.816), (1015, 0.867),
             (1045, 0.919), (1075, 0.984), (1090, 1.0))
UFUKLAR_CANLI = (2, 3)


def ciro_payi(dk):
    return float(np.interp(dk, [x[0] for x in CIRO_EGRI], [x[1] for x in CIRO_EGRI]))


def pompa_mi(r60, r120, v20):
    """Düşük oynaklıkla sürekli tırmanan hisse: geçmişte ortalaması sıfıra yakın, çöküşü ise tabana kilitli günlerle geliyor."""
    with np.errstate(invalid="ignore"):
        return ((r120 > 1.0) & (v20 < 0.022)) | ((r60 > 0.5) & (v20 < 0.025))


def yuzde_sira(x, uy):
    """x'in, uy hisseleri içindeki sırası (0-1; 1 = en yüksek)."""
    return np.searchsorted(np.sort(x[uy]), x, side="right") / max(int(uy.sum()), 1)


def egim(v20, ladv, uy, hareket=0.0, hacim=0.0):
    """Model puanına (0-1) eklenen tercih: son 20 günde çok oynayan (hareket) ve çok işlem gören (hacim, TL ciro) hisse öne geçer.
    Yalnız modelin beğendikleri arasında tercih yapar; tek başına hacim / hareket sıralaması testte kaybettirdi (testler/secici_gecmis.py)."""
    return hareket * yuzde_sira(np.nan_to_num(v20), uy) + hacim * yuzde_sira(np.nan_to_num(ladv), uy)


def gun_basladi(sec, fiyat, T):
    """TradingView değerleri bugüne mi ait ve modelin geçmişi düne kadar tam mı? (Önceki kapanışlar tutuyorsa evet.)
    Tatilde, seans başlamadan ya da model eskiyse False döner; yanlış günün verisiyle puan verilmez."""
    if (int(T) + 10800) // 86400 <= sec["veri_gun"]:
        return False
    n = uyan = 0
    for a, pc in zip(sec["adlar"], sec["z"]["PC"]):
        f = fiyat.get(a)
        if not f or not f.get("fiyat") or f.get("degisim") is None or not pc == pc:
            continue
        n += 1
        uyan += abs(f["fiyat"] / (1 + f["degisim"] / 100.0) / pc - 1) < 0.004
    return n >= min(200, 0.5 * len(sec["adlar"])) and uyan > 0.7 * n


def puanla(sec, fiyat, dk, xu=None, izinli=None, hareket=0.0, hacim=0.0, kisa_evren=50, kisa_liste=None, haric=None):
    """sec: gece eğitilen model paketi; fiyat: tv_fiyatlar() çıktısı; dk: verinin ait olduğu dakika (gün başından);
    xu: BIST100'ün son değeri; izinli: yalnız bu hisseler puanlanır (YİP dışı). ({kod: {...}}, piyasa) döndürür.
    hareket, hacim: hareketli / çok işlem gören hisseye verilen ek ağırlık (bkz. egim).
    sira: alınabilir hisseler içindeki sırası (1 = en iyi)."""
    adlar, S = sec["adlar"], len(sec["adlar"])
    z = {k: np.array(v, dtype=np.float64)[None] for k, v in sec["z"].items()}
    o, h, l, c, tl, pc = [np.full(S, np.nan) for _ in range(6)]
    for j, a in enumerate(adlar):
        f = fiyat.get(a)
        if not f or not f.get("fiyat") or (izinli and a not in izinli and a != "XU100"):
            continue
        c[j] = f["fiyat"]
        o[j], h[j], l[j] = [float(f[k]) if f.get(k) else np.nan for k in ("acilis", "yuksek", "dusuk")]
        tl[j] = f.get("hacim_tl") or 0.0
        if f.get("degisim") is not None:
            pc[j] = c[j] / (1 + f["degisim"] / 100.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        islem = np.isfinite(c) & np.isfinite(o) & (np.nan_to_num(tl) > 0)
        # bugün henüz işlem görmemiş hissede tarama dünün değerlerini gösterir (fiyat = dünkü kapanış, değişim = dünkü değişim)
        dun = (np.abs(c / z["PC"][0] - 1) < 5e-4) & (np.abs(pc / z["PC"][0] - 1) > 0.002)
        islem &= ~dun
        for x in (c, o, h, l):
            x[dun] = z["PC"][0][dun]
        pc[dun], tl[dun] = z["PC"][0][dun], 0.0
        # bugün hiç işlem görmeyen hisse: puanı son kapanışla hesaplanır (yalnız gösterilir, alınmaz)
        var = np.array([bool(not izinli or a in izinli) for a in adlar])
        c = np.where(np.isfinite(c) | ~var, c, z["PC"][0])
        o, tl = np.where(np.isfinite(o), o, c), np.nan_to_num(tl)
        h, l = np.fmax(h, c), np.fmin(l, c)
        oran = pc / z["PC"][0]                     # bedelsiz / bölünme / hak kullanımı günü: geçmişi yeni fiyata ölçekle
        kat = np.where(np.isfinite(oran) & (np.abs(oran - 1) > 0.02), oran, 1.0)
        for k in z:
            if k == "PC" or (k[0] in "chl" and k[1:].isdigit()) or k.startswith("ct"):
                z[k] = z[k] * kat
        r = c / z["PC"][0] - 1
        acik = islem & np.isfinite(z["PC"][0])
        likit = np.nan_to_num(z["ADV"][0]) > MIN_HACIM
        yeni = np.asarray(sec["gecen"]) <= 60
        sinirda = np.abs(r) >= sec["sinir"] - 0.015
        kipirdamadi = h - l <= 1e-6 * c
        gec = acik & likit & ~yeni & ~sinirda & ~kipirdamadi
    xj = adlar.index("XU100")
    gec[xj] = False                                # endeks hisse değildir: sıralamaya girmez
    if xu is not None:
        c_ = c.copy()
        c_[xj] = xu
    else:
        c_ = c
        xu = z["PC"][0][xj]
    PY = piyasa(z, c_[None], gec[None], xj, xu)
    X = birlestir(z, o[None], h[None], l[None], c[None], (tl / max(ciro_payi(dk), 0.02))[None])[0]
    k = np.where(np.isfinite(r) & np.isfinite(o))[0]
    if len(k) < 50 or gec.sum() < 30:
        return {}, None
    T = tahmin(sec["M"], np.concatenate([X[k], np.repeat(PY, len(k), 0)], 1).astype(np.float32))
    ad = {a: i for i, a in enumerate(OZ_AD)}
    ps = pompa_mi(X[:, ad["r60"]], X[:, ad["r120"]], X[:, ad["v20"]])
    with np.errstate(invalid="ignore"):
        ck = X[:, ad["hi250"]] < COKME              # zirvesinden %80'den fazla düşmüş: tabana kilitlenme / YİP riski
    uy = (gec & ~ps & ~ck)[k]                      # sıralamaya giren hisseler
    comb = np.zeros(len(k))
    for t in T.values():
        comb += yuzde_sira(t, uy) / len(T)
    # açığa satış sırası: en likit hisseler içinde modelin (hacim / hareket tercihi olmadan) en zayıf bulduğu = 1
    adv_k = np.where(uy, np.nan_to_num(z["ADV"][0][k]), -1.0)
    if kisa_liste:                                 # yalnız açığa satışa gerçekten açık hisseler
        adv_k = np.where([adlar[j] in kisa_liste for j in k], adv_k, -1.0)
    if haric:
        adv_k = np.where([adlar[j] in haric for j in k], -1.0, adv_k)
    lik = np.argsort(-adv_k, kind="stable")[:min(kisa_evren, int((adv_k >= 0).sum()))]
    ksira = {int(q): i + 1 for i, q in enumerate(lik[np.argsort(comb[lik], kind="stable")])}
    comb += egim(X[k, ad["v20"]], X[k, ad["ladv"]], uy, hareket, hacim)
    taban = np.sort(comb[uy])
    p = np.searchsorted(taban, comb, side="right") / float(uy.sum())
    n_ = int(uy.sum())
    out = {}
    for q, j in enumerate(k):
        neden = None
        if yeni[j]:
            neden = "yeni"
        elif sinirda[j]:
            neden = "tavan" if r[j] > 0 else "taban"
        elif not likit[j]:
            neden = "hacim"
        elif ck[j]:
            neden = "cokmus"
        elif ps[j]:
            neden = "pompa"
        elif not gec[j]:
            neden = "durgun"
        if haric and adlar[j] in haric:
            neden = "bist50"
        out[adlar[j]] = {"p": round(float(p[q]), 4), "sira": int(n_ - np.searchsorted(taban, comb[q], side="left")) if uy[q] else int(max(1, round((1 - p[q]) * n_))),
                         "n": n_, "ksira": ksira.get(q), "neden": neden, "fiyat": float(c[j]), "adv": float(np.nan_to_num(z["adv"][0, j])) or None,
                         "b": round(float(np.mean([t[q] for n, t in T.items() if n[0] == 3])) * 100, 2),
                         "oz": {a: (None if not np.isfinite(X[j, ad[a]]) else round(float(X[j, ad[a]]), 4))
                                for a in ("ret", "r5", "r20", "r60", "hi250", "v20", "rv", "rv5")}}
    out.pop("XU100", None)
    o20, o50 = [(z["ct%d" % n][0, xj] + xu) / (z["cs%d" % n][0, xj] + 1) for n in (20, 50)]
    return out, {"dusus": bool(xu < o50 and o20 < o50), "xr1": round(float(PY[0, 2]), 5), "gen50": round(float(PY[0, 0]), 3), "gen1": round(float(PY[0, 1]), 3), "xsm50": round(float(PY[0, 5]), 4)}


def sabah_puani(gece, canli):
    """Seansın ilk saatinde kullanılan puan: dün akşamın sıralaması + bugünün fiyatı ve engelleri (tavan, taban, işlem yok...).
    İlk dakikaların fiyat ve hacmi puanı bozuyor: testte ilk saati kendi puanıyla yönetmek getiriyi düşürdü, akşam puanıyla düşmedi."""
    out = {}
    for s, y in canli.items():
        x = gece.get(s)
        if x is None:
            out[s] = dict(y, neden=y["neden"] or "durgun")
            continue
        oz = dict(x.get("oz") or {}, **{k: v for k, v in (y.get("oz") or {}).items() if k in ("ret", "rv")})      # bugünün değişimi ve hacmi
        out[s] = dict(x, fiyat=y["fiyat"], adv=y.get("adv") or x.get("adv"), neden=y["neden"] or x["neden"], oz=oz)
    return out


# ---------------------------------------------------------------- karar
def kisa_karar(p, puan, T, a, gun_f, dusus, kap=None):
    """BIST düşüş trendinde: eldeki alımı sat, en likit hisselerden modelin en zayıf bulduğunu açığa sat; zayıflığı geçince geri al.
    dusus None (endeksin hali bilinmiyor): yalnız açık olanı yönetir, yeni açığa satış yapmaz. Emir sayısı döner."""
    n0, bugun, gelen, bekle = 0, gun_f(T), 0.0, False
    cik = int(a.get("secici_kisa_cikis", 25))
    for sym in [s for s, e in p.bekleyen.items() if e["yon"] == "AL"]:
        p.iptal(sym, T, "BIST düşüş trendinde")
    for sym, ps in list(p.poz.items()):
        x, e = puan.get(sym), p.bekleyen.get(sym)
        if x is None:
            bekle = True
            continue
        kisa = bool(ps.get("kisa"))
        kilitli = x["neden"] == ("tavan" if kisa else "taban")
        if not e:
            if kisa:
                if x["neden"] == "durgun" or (x.get("ksira") and x["ksira"] <= cik):
                    ps.pop("dusuk_T", None)
                    bekle = True
                    continue
                d = ps.get("dusuk_T")
                if d is None or gun_f(d) != bugun or not 0 <= T - ps.get("dusuk_son", 0) <= 900:
                    ps["dusuk_T"] = d = T
                ps["dusuk_son"] = T
                if T - d < float(a.get("secici_sabir_dk", 0) or 0) * 60:
                    bekle = True
                    continue
                sebep = "Geri al: hisse artık en zayıflardan değil"
            else:
                if x["neden"] == "durgun":
                    bekle = True
                    continue
                sebep = "BIST düşüş trendinde: açığa satışa geçiş"
            if not p.emir(sym, "SAT", ps["adet"], sebep, T, 2 * x["p"] - 1, x["fiyat"]):
                bekle = True
                continue
            n0 += 1
        if kilitli:
            bekle = True                          # kilitli hisse kapanmadan parası gelmez
        elif kisa:
            gelen += ps["adet"] * (2 * ps["giris"] - x["fiyat"])
        else:
            gelen += ps["adet"] * x["fiyat"]
    if bekle or not dusus or any(e["yon"] == "AC" for e in p.bekleyen.values()):
        return n0
    para = p.nakit + gelen * (1 - 2 * p.kom_orani())
    for sira, sym in sorted((x["ksira"], s) for s, x in puan.items() if x.get("ksira") and x["neden"] is None and x["ksira"] <= 10):
        if (kap and kap.get(sym, 0) >= 0.3) or sym in p.poz or p.bekleme.get(sym) == bugun:
            continue
        if any(t["sembol"] == sym and "kz" in t and gun_f(t["T"]) == bugun for t in p.islemler[-40:]):
            continue
        x = puan[sym]
        adet = int(para / (x["fiyat"] * (1 + p.kom_orani() + 2 * p.kayma(sym))))
        if adet <= 0 or adet * x["fiyat"] < para * 0.55:
            continue
        if p.emir(sym, "AC", adet, ("TERS: alınacaktı, açığa satıldı (en iyi %d.)" if x.get("ters") else "BIST aşağı: açığa satış (en zayıf %d.)") % sira, T, 2 * x["p"] - 1, x["fiyat"]):
            p.bekleyen[sym].update(secici=True, yukari_adim=True, gerekce=dict(_gerekce(x, sira, 1.0, None), kisa=True))
            return n0 + 1
    return n0


def pay_orani(gen50, a):
    """Yatırılacak pay: hisselerin ne kadarı 50 günlük ortalamasının üstünde? Zayıf piyasada küçül."""
    if gen50 is None or gen50 != gen50:
        return float(a.get("secici_pay_orta", 0.8))
    if gen50 < float(a.get("secici_gen_dip", 0.10)):
        return float(a.get("secici_pay_dip", 0.5))
    if gen50 < float(a.get("secici_gen_zayif", 0.35)):
        return float(a.get("secici_pay_orta", 0.8))
    return 1.0


def _adaylar(puan, K, kap=None):
    """Alınabilir hisseler, en iyiden başlayarak: [(sıra, sembol)]."""
    return [(x["sira"], s) for x, s in sorted(((x, s) for s, x in puan.items() if x["neden"] is None and x["sira"] <= max(K * 4, 20)),
                                              key=lambda q: (q[0]["sira"], -q[0]["b"], q[1]))
            if not (kap and kap.get(s, 0) <= -0.3)]


def _gerekce(x, sira, pay, piyasa_):
    return {"tur": "secici", "sira": sira, "n": x["n"], "p": x["p"], "b": x["b"], "oz": x["oz"], "pay": round(pay, 2),
            "gen50": (piyasa_ or {}).get("gen50"), "toplam": round(2 * x["p"] - 1, 3)}


def dusuk_mu(ps, x, T, a, gun_f, sabah=False):
    """Elde tutulan hisse satılmalı mı? Sırası eşiğin altında kesintisiz `secici_sabir_dk` dakika kalırsa evet.
    Alındığı gün eşik daha gevşektir ve ilk bir saat satılmaz. sabah: puan akşamdan geldiği için gün içinde oynamaz, bekleme gerekmez."""
    bugun = gun_f(T)
    ayni = gun_f(ps["T"]) == bugun
    cik, cik0 = int(a.get("secici_cikis_sira", 50)), int(a.get("secici_cikis_ayni_gun", 0) or 0)
    if ayni and (sabah or not cik0 or T - ps["T"] < 3600):
        return False
    if x["neden"] == "durgun":
        return False                              # bugün henüz işlem görmedi: satılacak fiyat yok
    if x["sira"] <= (max(cik, cik0) if ayni else cik) or x["neden"] == "tavan":
        ps.pop("dusuk_T", None)
        ps.pop("dusuk_son", None)
        return False
    sabir = float(a.get("secici_sabir_dk", 0) or 0) * 60
    if sabah or sabir <= 0:
        return True
    d = ps.get("dusuk_T")
    if d is None or gun_f(d) != bugun or not 0 <= T - ps.get("dusuk_son", 0) <= 900:
        ps["dusuk_T"] = d = T                     # süre yeniden başlar (ilk kez düştü, gün değişti ya da denetim kesildi)
    ps["dusuk_son"] = T
    return T - d >= sabir


def yon_acik(piyasa_, a):
    """BIST100 bugün artıda mı? (Endeks okunamadıysa hayır.) Alımdan önce bakılır; satışları etkilemez."""
    return not a.get("secici_yon_kapisi") or float((piyasa_ or {}).get("xr1") or 0) > 0


KAPAT_DK, SON_GIRIS_DK, ZORUNLU_DK = 17 * 60 + 15, 16 * 60 + 45, 11 * 60      # veri saatiyle (gerçek saat 15 dk ileride)


def is_gunu_farki(T0, T1):
    """İki an arasındaki hafta içi gün sayısı (aynı gün 0; cuma -> pazartesi 1)."""
    a, b = (int(T0) + 10800) // 86400, (int(T1) + 10800) // 86400
    return sum(1 for g in range(a + 1, b + 1) if (g + 3) % 7 < 5)


def yon_sec(piyasa_, a, kisa_serbest=True, zorunlu=False):
    """BIST100'ün bugünkü değişimine göre: +1 alım, -1 açığa satış, 0 bekle (yön belirsiz ya da endeks okunamadı).
    zorunlu: dün hiç işlem yapılmadıysa belirsiz yönde de işlem seçilir (2 günde en az bir işlem)."""
    x, e = (piyasa_ or {}).get("xr1"), (piyasa_ or {}).get("yon2")
    if x is None:
        return 0
    if a.get("secici_yon_tahmin") and e is not None and e == e:      # BIST100'ün 2 günlük tahmini (robot/yon.py)
        kisa = a.get("secici_kisa") and kisa_serbest
        if e > 0 and x >= 0:
            return 1 if x > 0 or zorunlu else 0   # tahmin yukarı ve BIST ekside değil: al
        if not kisa:                              # açığa satış yasak: BIST eksideyken alım da yok
            return 1 if zorunlu and x > 0 else 0
        kotu = x * 100 <= -float(a.get("secici_kisa_yon", 0.5) or 0)
        return -1 if zorunlu or kotu or e < -float(a.get("secici_yon_esik", 0.5) or 0) else 0      # BIST ya da tahmin kötü: açığa sat
    if x == 0:
        return 0
    if x > 0:
        return 1
    kisa = a.get("secici_kisa") and kisa_serbest
    if kisa and (zorunlu or x * 100 <= -float(a.get("secici_kisa_yon", 0.5) or 0)):
        return -1
    return 1 if zorunlu and not kisa else 0


def yon_karar(piyasa_, a, kisa_serbest=True, zorunlu=False):
    """yon_sec; `secici_ters` açıksa sonucun tersi (açığa satış yasaksa ters yönde beklenir)."""
    if not a.get("secici_ters"):
        return yon_sec(piyasa_, a, kisa_serbest, zorunlu)
    y = -yon_sec(piyasa_, a, True, zorunlu)
    return y if y >= 0 or (a.get("secici_kisa") and kisa_serbest) else 0


def ters_puan(puan):
    """Sıralamayı ters çevir: alım sırası = en zayıflık sırası, açığa satış sırası = aynı listenin en iyileri."""
    uygun = {s: x for s, x in puan.items() if x.get("ksira") and x["neden"] in (None, "tavan", "taban", "durgun")}
    iyi = {s: i + 1 for i, (_, s) in enumerate(sorted((x["sira"], s) for s, x in uygun.items()))}
    kotu = {s: i + 1 for i, (_, s) in enumerate(sorted((x["ksira"], s) for s, x in uygun.items()))}
    return {s: dict(x, sira=kotu.get(s, max(999, x["n"])), ksira=iyi.get(s), ters=True) for s, x in puan.items()}


def yon_tahmini(sec, acilis=None):
    """BIST100'ün 2 günlük yön tahmini. acilis: endeksin bugünkü açılışı (yoksa boşluk 0 sayılır: akşamdan ön tahmin)."""
    y = sec.get("yon")
    if not y:
        return None
    from . import yon
    pc = float(sec["z"]["PC"][sec["adlar"].index("XU100")])
    b = acilis / pc - 1 if acilis and pc > 0 else 0.0
    t = float(yon.tahmin(y, y["x"], b)[0])
    return round(t, 3) if t == t and abs(b) < 0.08 else None


def kisa_vade_yonet(p, puan, T, a, gun_f, sabah=False):
    """Açık işlemleri süre ve puanla denetle. (emir sayısı, yeni işlem açılabilir mi)"""
    N, n0, dk = int(a["secici_max_gun"]), 0, ((int(T) + 10800) % 86400) // 60
    for sym, ps in list(p.poz.items()):
        x = puan.get(sym)
        if sym in p.bekleyen:
            continue
        gecen = is_gunu_farki(ps["T"], T)
        fiyat = x["fiyat"] if x else p.son_fiyat.get(sym, ps["giris"])
        sebep = None
        if gecen >= N or (gecen == N - 1 and dk >= KAPAT_DK):
            sebep = "Süre doldu (en çok %d gün)" % N
        elif x and dk <= SON_GIRIS_DK:            # geç saatte geçiş yok: yerine yenisi alınamaz
            if ps.get("kisa"):
                ks, sinir = x.get("ksira"), int(a.get("secici_kisa_gecis_sira", 0) or 0)
                b = dict(a, secici_cikis_sira=sinir, secici_cikis_ayni_gun=0)
                y = dict(x, sira=ks or 9999, neden="tavan" if x["neden"] == "taban" else None if x["neden"] == "tavan" else x["neden"])
                if sinir and dusuk_mu(ps, y, T, b, gun_f, sabah):
                    sebep = "Başka hisseye geçiş" if x.get("ters") else "Daha zayıf hisseye geçiş"
            else:
                sinir = int(a.get("secici_gecis_sira", 0) or 0)
                b = dict(a, secici_cikis_sira=sinir) if sinir else a
                if dusuk_mu(ps, x, T, b, gun_f, sabah):
                    sebep = "Ters kural: başka hisseye geçiş" if x.get("ters") else "Daha iyi hisseye geçiş (sıra %d/%d)" % (x["sira"], x["n"])
        if sebep and p.emir(sym, "SAT", ps["adet"], sebep, T, None, fiyat):
            n0 += 1
    bugun = gun_f(T)
    serbest = not p.poz and not p.bekleyen and bugun not in p.bekleme.values() and dk <= SON_GIRIS_DK
    return n0, serbest


def dun_islemsiz(p, T):
    """Son işlemden (hiç yoksa robotun ilk gününden) bu yana en az bir tam işlem günü boş geçti mi?"""
    son = p.islemler[-1]["T"] if p.islemler else None
    if son is None:
        return len([g for g in p.gunler if g != p.gun]) >= 1
    return is_gunu_farki(son, T) >= 2


def karar(p, puan, piyasa_, T, a, gun_f, satis=True, alis=True, kap=None, log=lambda *x: None, sabah=False, kisa_serbest=True):
    """Portföy p için satış ve alış emirlerini üret. gun_f(T): gün anahtarı. kap: {sembol: etki (-1..1)}. Emir sayısı döner.
    satis: puanı düşenleri sat (her çağrıda denetlenir, bkz. dusuk_mu); alis: boş yerleri sıradaki en iyi hisselerle doldur.
    sabah: puanlar akşamdan (sabah_puani). Açık hisse sayısı ayardakinden fazlaysa (ör. 5 hisseden tek hisseye geçiş)
    en iyi K aday dışındakiler hemen satılır."""
    K = int(a.get("secici_adet", 5))
    if len(puan) < 50:
        return 0
    if int(a.get("secici_max_gun", 0) or 0) > 0:
        if a.get("secici_ters"):
            puan, a = ters_puan(puan), dict(a, secici_gecis_sira=a.get("secici_kisa_gecis_sira", 10))
            kap = {s: -v for s, v in kap.items()} if kap else kap
        n0, serbest = kisa_vade_yonet(p, puan, T, a, gun_f, sabah)
        if not serbest or not alis:
            return n0
        # boş gün yok: belli saatten sonra yön zayıf olsa da girilir; bugün geçiş için satıldıysa hemen
        gecis = any("kz" in t and gun_f(t["T"]) == gun_f(T) for t in p.islemler[-5:])
        zor = (a.get("secici_her_gun") or dun_islemsiz(p, T)) and (gecis or ((int(T) + 10800) % 86400) // 60 >= ZORUNLU_DK)
        yon = yon_karar(piyasa_, a, kisa_serbest, zor)
        if yon < 0:
            return n0 + kisa_karar(p, puan, T, a, gun_f, True, kap)
        if yon == 0:
            return n0
        satis, a = False, dict(a, secici_yon_kapisi=False)       # yön yukarı: aşağıda sıradaki en iyi hisse alınır
    elif a.get("secici_kisa") and kisa_serbest:
        dus = (piyasa_ or {}).get("dusus")
        if dus or (dus is None and any(ps.get("kisa") for ps in p.poz.values())):
            return kisa_karar(p, puan, T, a, gun_f, dus, kap)
    n0 = 0
    bugun = gun_f(T)
    if not yon_acik(piyasa_, a) or (K == 1 and bugun in p.bekleme.values()):
        alis = False                              # BIST ekside ya da bugün stop çalıştı: bugün / şimdi yeni alım yok
    satilacak = 0.0
    # tabandaki hisse satılamayabilir: parası gelene kadar yerine hisse alınmaz
    kilitli = {s for s in p.poz if (puan.get(s) or {}).get("neden") == "taban"}
    for sym, ps in list(p.poz.items()):
        e = p.bekleyen.get(sym)
        if e:
            if e["yon"] == "SAT" and sym not in kilitli:
                satilacak += ps["adet"] * p.son_fiyat.get(sym, ps["giris"])
            continue
        x = puan.get(sym)
        if x is None:
            continue                              # puanı yoksa bekle
        if ps.get("kisa"):
            p.emir(sym, "SAT", ps["adet"], "Geri al: BIST düşüş trendinden çıktı", T, None, x["fiyat"])
            n0 += 1
            continue
        if satis and dusuk_mu(ps, x, T, a, gun_f, sabah):
            if p.emir(sym, "SAT", ps["adet"], "%s (sıra %d/%d)" % ("Akşam puanı düştü" if sabah else "Puanı düştü", x["sira"], x["n"]), T, 2 * x["p"] - 1, x["fiyat"]):
                satilacak += 0.0 if sym in kilitli else ps["adet"] * x["fiyat"]
                n0 += 1
    for sym in [s for s, e in p.bekleyen.items() if e["yon"] == "AC"]:
        p.iptal(sym, T, "BIST düşüş trendinden çıktı")
    acik = [s for s in p.poz if s not in p.bekleyen]
    if alis and len(acik) > K:
        en_iyi = [s for _, s in _adaylar(puan, K, kap)[:K]]
        for sym in acik:
            x = puan.get(sym)
            if sym in en_iyi or x is None:
                continue
            ps = p.poz[sym]
            if p.emir(sym, "SAT", ps["adet"], "Tek hisseye geçiş" if K == 1 else "Hisse sayısı azaltıldı", T, 2 * x["p"] - 1, x["fiyat"]):
                satilacak += 0.0 if sym in kilitli else ps["adet"] * x["fiyat"]
                n0 += 1
    kalan = sum(1 for s in p.poz if s in kilitli or not (p.bekleyen.get(s) or {}).get("yon") == "SAT")
    bos = K - kalan - sum(1 for e in p.bekleyen.values() if e["yon"] == "AL")
    if not alis or (bos <= 0 and K > 1):
        return n0
    oz = p.ozkaynak()
    pay = pay_orani((piyasa_ or {}).get("gen50"), a)
    dilim = oz * pay / K
    # nakit payı: zayıf piyasada kasada kalması gereken para
    para = p.nakit + satilacak * (1 - p.kom_orani()) - p.rezerv() - oz * (1 - pay)
    adaylar = _adaylar(puan, K, kap)
    if K == 1 and bos <= 0:
        # tek hisse tutulurken parası eksik kaldıysa (geçiş günü ya da tabana kilitli hissenin geç satılması) kalanını ekle
        elde = [s for s in p.poz if s not in p.bekleyen]
        if len(elde) != 1 or elde[0] not in [s for _, s in adaylar]:
            return n0
        sym = elde[0]
        x, ps = puan[sym], p.poz[sym]
        birim = x["fiyat"] * (1 + p.kom_orani() + 2 * p.kayma(sym))
        eksik = min(para, dilim - ps["adet"] * x["fiyat"])
        if ps.get("kisa") or eksik < dilim * 0.1 or int(eksik / birim) <= 0:
            return n0
        if p.emir(sym, "AL", int(eksik / birim), "Ekleme: paranın tamamı tek hissede (AL %d, sıra %d/%d)" % (
                round(max(0, 2 * x["p"] - 1) * 100), x["sira"], x["n"]), T, 2 * x["p"] - 1, x["fiyat"]):
            p.bekleyen[sym].update(secici=True, ekle=True, gerekce=_gerekce(x, x["sira"], pay, piyasa_))
            n0 += 1
        return n0
    for sira, sym in adaylar:
        if bos <= 0 or para < dilim * 0.5:
            break
        if sym in p.poz or sym in p.bekleyen or p.bekleme.get(sym) == bugun:
            continue
        if any(t["sembol"] == sym and "kz" in t and gun_f(t["T"]) == bugun for t in p.islemler[-40:]):
            continue                              # bugün satılan hisse aynı gün geri alınmaz
        x = puan[sym]
        birim = x["fiyat"] * (1 + p.kom_orani() + 2 * p.kayma(sym))
        adet = int(min(dilim, para) / birim)
        if adet <= 0 or adet * x["fiyat"] < dilim * 0.55:
            continue                              # payı bu tutara sığmayacak kadar pahalı hisse
        if p.emir(sym, "AL", adet, "TERS: açığa satılacaktı, alındı (en zayıf %d.)" % sira if x.get("ters") else "Puan AL %d (sıra %d/%d)" % (round(max(0, 2 * x["p"] - 1) * 100), sira, x["n"]), T, 2 * x["p"] - 1, x["fiyat"]):
            p.bekleyen[sym].update(secici=True, gerekce=_gerekce(x, sira, pay, piyasa_))
            para -= adet * birim
            bos -= 1
            n0 += 1
    return n0


# ---------------------------------------------------------------- gece işi: günlük veriyi indir, eğit, kaydet
BAS_T = 1104537600           # 01.01.2005


def paket_kur(satirlar, log=print, tohumlar=(0, 1)):
    """Günlük satırlardan modeli ve bir sonraki işlem gününün geçmiş özetini hazırla."""
    bugun = max(max((int(r[0]) + 10800) // 86400 for r in satirlar[s][-3:]) for s in satirlar if satirlar[s]) + 1
    P = panel_kur(satirlar, bugun=bugun)
    z = ozet(P)
    M = egit(P, z, ufuklar=UFUKLAR_CANLI, tohumlar=tohumlar, log=log)
    gecen = np.cumsum(~np.isnan(P.C), 0)
    d = {"surum": PAKET_SURUM, "sklearn": sklearn_surum(), "T": time.time(), "veri_gun": int(P.G[-2]), "adlar": P.adlar,
         "z": {k: v[-1].astype(np.float64) for k, v in z.items()}, "gecen": gecen[-1], "sinir": float(P.sinir[-1, 0]),
         "M": M, "gun_sayisi": int(P.D - 1)}
    # son tam günün puanları: gece ve hafta sonu panelde görünen, ertesi günün başlangıç sırası
    g = P.D - 2
    with np.errstate(invalid="ignore", divide="ignore"):
        dg = (P.C[g] / z["PC"][g] - 1) * 100
    f = {a: {"fiyat": float(P.C[g, j]), "acilis": float(P.O[g, j]), "yuksek": float(P.H[g, j]), "dusuk": float(P.L[g, j]),
             "hacim_tl": float(P.TL[g, j]), "degisim": float(dg[j]) if np.isfinite(dg[j]) else None}
         for j, a in enumerate(P.adlar) if np.isfinite(P.C[g, j])}
    try:
        from . import yon
        xy = yon.ozellik(P, z)
        d["yon"] = dict(yon.egit(P, xy), x=xy[g])     # BIST100'ün 2 günlük yön tahmini
    except Exception as e:
        log("yön modeli kurulamadı: %s" % e)
    d["gece"] = {"z": {k: v[g] for k, v in z.items()}, "gecen": gecen[g], "fiyat": f, "xu": float(P.CF[g, P.xu])}
    return d


def gece_puani(sec, izinli=None, **egim_):
    """Son tam işlem gününün kapanışına göre puanlar (seans dışında gösterilir)."""
    g = sec["gece"]
    return puanla(dict(sec, z=g["z"], gecen=g["gecen"]), g["fiyat"], 1090, xu=g["xu"], izinli=izinli, **egim_)


def indir(semboller, log=print, isci=8, bas=BAS_T):
    from concurrent.futures import ThreadPoolExecutor
    from .veri import _hiz_siniri, temizle, yahoo_cek
    t0 = time.time()

    def is_(s):
        for d in range(3):
            try:
                _hiz_siniri()
                return s, temizle(yahoo_cek(s, "1d", None, bas, int(time.time()))[0])
            except Exception as e:
                if "404" in str(e) or "422" in str(e):
                    return s, None
                time.sleep(3 * (d + 1))
        return s, None
    out = {}
    with ThreadPoolExecutor(isci) as ex:
        for s, rows in ex.map(is_, semboller):
            if rows and len(rows) > 5:
                out[s] = rows
    log("günlük veri: %d / %d hisse, %.0f sn" % (len(out), len(semboller), time.time() - t0))
    return out


def beklenen_gun(t=None):
    """Verisi tamamlanmış olması gereken son işlem günü (hafta içi; bayramlar bilinmez). Gün, 18:40'ta tamamlanmış sayılır."""
    t = time.time() if t is None else t
    g, sn = divmod(int(t) + 10800, 86400)
    if sn < (18 * 60 + 40) * 60:
        g -= 1
    while (g + 3) % 7 >= 5:
        g -= 1
    return g


def son_gunu_tamamla(satirlar, tv, beklenen, log=print):
    """Yahoo son seansın günlük barını çoğu gece geç yayımlıyor. TradingView'deki açılış / yüksek / düşük / kapanış o seansa
    aitse (önceki kapanışları Yahoo'nun son günüyle tutuyorsa) eksik günü oradan ekler. Eklediyse True."""
    son = {}
    for s, r in satirlar.items():
        if r:
            son[s] = ((int(r[-1][0]) + 10800) // 86400, r[-1][4])
    gunler = sorted(g for g, _ in son.values())
    if not gunler:
        return False
    son_g = gunler[len(gunler) // 2]              # hisselerin çoğunun son günü
    if son_g >= beklenen:
        return False
    n = uyan = ayni = 0
    for s, (g, c) in son.items():
        f = tv.get(s)
        if g != son_g or not f or not f.get("fiyat") or f.get("degisim") is None:
            continue
        n += 1
        uyan += abs(f["fiyat"] / (1 + f["degisim"] / 100.0) / c - 1) < 0.004
        ayni += abs(f["fiyat"] / c - 1) < 1e-4
    log("son gün denetimi: Yahoo %s, beklenen %s; TradingView önceki kapanışı tutan %d / %d, kapanışı aynı olan %d" % (
        dt.date(1970, 1, 1) + dt.timedelta(days=son_g), dt.date(1970, 1, 1) + dt.timedelta(days=beklenen), uyan, n, ayni))
    if n < 200 or uyan < 0.7 * n or ayni > 0.7 * n:
        return False
    ts = beklenen * 86400 - 10800 + 34200
    for s, r in satirlar.items():
        f = tv.get(s)
        if not f or not f.get("fiyat") or not r:
            continue
        while r and (int(r[-1][0]) + 10800) // 86400 >= beklenen:
            r.pop()
        c = float(f["fiyat"])
        o, h, l = [float(f[k]) if f.get(k) else c for k in ("acilis", "yuksek", "dusuk")]
        r.append((ts, o, h, l, c, float(f.get("hacim_tl") or 0) / c))
    log("eksik gün TradingView'den eklendi")
    return True


def egit_ve_kaydet(klasor, log=print):
    from .evren import tv_endeks, tv_fiyatlar
    os.makedirs(klasor, exist_ok=True)
    tv = tv_fiyatlar()
    semboller = {k for k, x in tv.items() if k.isalnum() and x.get("tur") != "fund"}
    try:
        with open(os.path.join(klasor, "semboller.json")) as f:
            semboller |= set(json.load(f))        # robotun işlem listesi (Yıldız, Ana, Alt Pazar)
    except (OSError, ValueError):
        pass
    semboller = sorted(semboller) + ["XU100"]
    satirlar = {s: list(r) for s, r in indir(semboller, log).items()}
    if "XU100" not in satirlar or len(satirlar) < 400:
        raise RuntimeError("günlük veri eksik (%d hisse)" % len(satirlar))
    g, sn = divmod(int(time.time()) + 10800, 86400)
    if (g + 3) % 7 >= 5 or not 10 * 3600 <= sn < (18 * 60 + 40) * 60:
        # seans dışı: TradingView değerleri son tamamlanan seansa ait
        try:
            tv["XU100"] = tv_endeks("XU100")
        except Exception as e:
            log("endeks alınamadı: %s" % e)
        son_gunu_tamamla(satirlar, tv, beklenen_gun(), log)
    d = paket_kur(satirlar, log)
    kaydet(os.path.join(klasor, "secici.pkl"), d)
    log("seçici hazır: son veri günü %s, %d hisse, %d gün" % (dt.date(1970, 1, 1) + dt.timedelta(days=d["veri_gun"]), len(d["adlar"]), d["gun_sayisi"]))
    return d


if __name__ == "__main__":
    import sys
    egit_ve_kaydet(sys.argv[1] if len(sys.argv) > 1 else "onbellek/secici", log=lambda m: print(m, flush=True))
