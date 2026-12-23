# -*- coding: utf-8 -*-
"""Seçicinin geçmiş testi: ileriye dönük (her yılın modeli yalnız o yıldan önceki veriyle eğitilir).

  1) puan : python testler/secici_gecmis.py puan bar_1d.npz klasor 2019 [2020 ...]   (yıl başına ~1 dk)
  2) sına : python testler/secici_gecmis.py sina bar_1d.npz klasor

bar_1d.npz: arastirma-sonuc dalındaki günlük geçmiş. Karar günün kapanışındaki puanla verilir, emir ERTESİ GÜN açılışta
gerçekleşir; komisyon binde 2 + hacme bağlı kayma. Tavanda açılan hisse alınamaz, tabanda açılan satılamaz.
Borsadan tamamen çıkmış paylar veride yoktur: sonuçlar gerçekte olacağından biraz iyidir."""
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robot import secici as Z  # noqa: E402

KOM = 0.002


def panel(yol):
    d = np.load(yol)
    adlar, sid = [str(a) for a in d["adlar"]], d["sid"]
    A = np.column_stack([d[k].astype(np.float64) for k in ("ts", "o", "h", "l", "c", "v")])
    sat = {a: A[sid == i] for i, a in enumerate(adlar) if (sid == i).sum() > 5}
    return Z.panel_kur(sat)


def puan(yol, klasor, yillar):
    P = panel(yol)
    z = Z.ozet(P)
    gec = P.gecerli()
    PY = Z.piyasa(z, P.CF, gec, P.xu).astype(np.float32)
    ad = {a: i for i, a in enumerate(Z.OZ_AD)}
    for yil in yillar:
        t0 = time.time()
        gunler = np.where(np.floor(P.yil + 1e-6) == yil)[0]
        M = Z.egit(P, z, son_gun=int(gunler[0]), ufuklar=Z.UFUKLAR_CANLI, tohumlar=(0,))
        comb = np.full((len(gunler), P.S), np.nan, np.float32)
        oz = np.full((len(gunler), P.S, len(Z.OZ_AD)), np.nan, np.float32)
        for q, g in enumerate(gunler):
            zg = {k: v[g] for k, v in z.items()}
            X = Z.birlestir(zg, P.O[g], P.H[g], P.L[g], P.C[g], P.TL[g])
            oz[q] = X
            with np.errstate(invalid="ignore"):
                uy = gec[g] & ~Z.pompa_mi(X[:, ad["r60"]], X[:, ad["r120"]], X[:, ad["v20"]]) & ~(X[:, ad["hi250"]] < Z.COKME)
            j = np.where(uy)[0]
            if len(j) < 30:
                continue
            T = Z.tahmin(M, np.concatenate([X[j], np.repeat(PY[g][None], len(j), 0)], 1).astype(np.float32))
            comb[q, j] = sum(np.argsort(np.argsort(t)) + 1 for t in T.values()) / len(j) / len(T)
        np.savez(os.path.join(klasor, "p%d.npz" % yil), g=gunler, comb=comb, oz=oz)
        print("%d: %d gün, %.0f sn" % (yil, len(gunler), time.time() - t0), flush=True)


def yuzdelik(X):
    """Satır içinde 0-1 sıra (NaN dışarıda)."""
    m = ~np.isnan(X)
    r = np.argsort(np.argsort(np.where(m, X, np.inf), 1), 1) + 1.0
    return np.where(m, r / np.maximum(m.sum(1, keepdims=True), 1), np.nan)


class Sinama:
    def __init__(self, yol, klasor):
        self.P = P = panel(yol)
        d = [np.load(os.path.join(klasor, f)) for f in sorted(os.listdir(klasor)) if f[0] == "p" and f.endswith(".npz")]
        self.g = np.concatenate([x["g"] for x in d])
        self.comb = np.concatenate([x["comb"] for x in d]).astype(float)
        oz = np.concatenate([x["oz"] for x in d])
        self.oz = {a: np.where(np.isnan(self.comb), np.nan, oz[:, :, i]) for i, a in enumerate(Z.OZ_AD)}
        self.yil = np.floor(P.yil[self.g] + 1e-6)
        self.O = np.where(np.isnan(P.O), P.CF, P.O)
        self.kayma = 0.0005 + np.minimum(0.005, 0.001 * np.sqrt(5e7 / np.maximum(np.nan_to_num(P.ADV), 1e6)))
        with np.errstate(invalid="ignore"):
            b = P.O / P.PC - 1
            islem = ~np.isnan(P.O) & (np.nan_to_num(P.V) > 0)
            self.alinir = islem & (b < P.sinir - 0.005)
            self.satilir = islem & (b > -P.sinir + 0.005)

    def ileri(self, puan_, n, k=1):
        """Her gün ilk k hissenin, ertesi açılıştan n gün sonraki açılışa net getirisi (alınamayan gün NaN)."""
        out = np.full(len(self.g), np.nan)
        for q, g in enumerate(self.g):
            if g + 1 + n >= self.P.D:
                break
            s = np.argsort(-np.nan_to_num(puan_[q], nan=-9))[:k]
            s = [j for j in s if puan_[q, j] == puan_[q, j] and self.alinir[g + 1, j]]
            if s:
                r = [self.O[g + 1 + n, j] / self.O[g + 1, j] - 1 - 2 * KOM - 2 * self.kayma[g, j] for j in s]
                out[q] = np.mean(r)
        return out

    def yol(self, puan_, cikis=150, stop=0.15, hedef=0.30, kac=1, asgari=0, bas=None):
        """Tek hisselik portföy. kac: sıradaki kaçıncı aday alınsın (şansın payını görmek için). Günlük getiri dizisi, işlem sayısı."""
        P, O = self.P, self.O
        nak, adet, sym, giris, gt, n, eq = 1.0, 0.0, None, 0.0, 0, 0, []
        sat = False
        sira = np.argsort(np.argsort(-np.nan_to_num(puan_, nan=-9), 1), 1)
        for q, g in enumerate(self.g[:-1]):
            if bas is not None and self.yil[q] < bas:
                continue
            d = g + 1
            if sym is not None and sat and self.satilir[d, sym]:
                nak, sym, n = adet * O[d, sym] * (1 - self.kayma[g, sym]) * (1 - KOM), None, n + 1
            if sym is None:
                s = np.where(sira[q] == kac - 1)[0][0]
                if puan_[q, s] == puan_[q, s] and self.alinir[d, s]:
                    sym, giris, gt = s, O[d, s] * (1 + self.kayma[g, s]), d
                    adet, sat = nak / (giris * (1 + KOM)), False
            if sym is not None:
                lo, hi, o = P.L[d, sym], P.H[d, sym], O[d, sym]
                f = None
                if stop and lo <= giris * (1 - stop) and not (P.H[d, sym] - lo < 1e-6 * o):
                    f = min(o, giris * (1 - stop))
                elif hedef and hi >= giris * (1 + hedef):
                    f = max(o, giris * (1 + hedef))
                if f is not None:
                    nak, sym, n = adet * f * (1 - self.kayma[g, sym]) * (1 - KOM), None, n + 1
                else:
                    r = sira[q + 1, sym] + 1 if puan_[q + 1, sym] == puan_[q + 1, sym] else 9999
                    ret = P.CF[d, sym] / P.PC[d, sym] - 1
                    sat = r > cikis and d - gt >= asgari and not ret > P.sinir[d, 0] - 0.015
            eq.append(nak if sym is None else adet * P.CF[d, sym])
        e = np.array([1.0] + eq)
        return e[1:] / e[:-1] - 1, n


def ozetle(r):
    e = np.cumprod(1 + r)
    return {"gun": (e[-1] ** (1 / len(e)) - 1) * 100, "dd": (1 - e / np.maximum.accumulate(np.maximum(e, 1))).max() * 100,
            "ust3": (r >= .03).mean() * 100, "alt3": (r <= -.03).mean() * 100, "top": (e[-1] - 1) * 100}


def egik(S, hareket=0.0, hacim=0.0, asgari=0.0):
    """Model puanı + hareketlilik (20 günlük oynaklık) ve hacim (TL ciro) eğimi; asgari: günlük ciro eşiği (TL)."""
    p = S.comb + hareket * yuzdelik(S.oz["v20"]) + hacim * yuzdelik(S.oz["ladv"])
    return np.where(10 ** np.nan_to_num(S.oz["ladv"]) >= asgari, p, np.nan)


def sina(yol, klasor):
    S = Sinama(yol, klasor)
    esk = S.yil <= 2023
    print("%-34s | %-31s | %-31s" % ("ilk 5 adayın net getirisi (%)", "2019-2023: 3g  t   5g  10g", "2024-2026: 3g  t   5g  10g"))
    V = {"yalnız model": egik(S)}
    for m in (3e7, 1e8, 3e8):
        V["ciro >= %d mn" % (m / 1e6)] = egik(S, asgari=m)
    for h in (0.1, 0.25, 0.5, 1.0):
        V["hareket %.2f" % h] = egik(S, h)
        V["hacim %.2f" % h] = egik(S, 0, h)
        V["hareket+hacim %.2f" % h] = egik(S, h, h)
    V["hareket .25, ciro >= 100 mn"] = egik(S, .25, 0, 1e8)
    V["hareket .50, ciro >= 100 mn"] = egik(S, .5, 0, 1e8)
    V["yalnız hareket+hacim (modelsiz)"] = egik(S, 100, 100)
    for ad, p in V.items():
        s = ""
        i = {n: S.ileri(p, n, 5) for n in (3, 5, 10)}
        for m in (esk, ~esk):
            x = i[3][m]
            x = x[~np.isnan(x)]
            s += " | %+.2f %5.1f %+.2f %+.2f         " % (x.mean() * 100, x.mean() / (x.std() / math.sqrt(len(x) / 3)),
                                                      np.nanmean(i[5][m]) * 100, np.nanmean(i[10][m]) * 100)
        print("%-34s%s" % (ad, s))
    print("\nTek hisselik portföy: 1.-12. adayla kurulan 12 ayrı portföyün ortalaması [en kötü .. en iyi], günlük bileşik %")
    for ad, p, c in (("eski: yalnız model, çıkış 150", V["yalnız model"], 150), ("yalnız model, çıkış 300", V["yalnız model"], 300),
                     ("hareket+hacim .25, çıkış 150", V["hareket+hacim 0.25"], 150), ("yeni: hareket+hacim .25, çıkış 300", V["hareket+hacim 0.25"], 300)):
        R = [S.yol(p, cikis=c, kac=k) for k in range(1, 13)]
        y = S.yil[:-1]
        s = "%-36s işlem %3.0f" % (ad, np.mean([n for _, n in R]))
        for m, et in ((y <= 2023, "2019-23"), (y > 2023, "2024-26"), (np.arange(len(y)) >= len(y) - 125, "son 6 ay")):
            q = [ozetle(r[m]) for r, _ in R]
            g = [x["gun"] for x in q]
            s += " | %s %+.2f [%+.2f..%+.2f] düşüş %2.0f +3%%: %2.0f -3%%: %2.0f" % (et, np.mean(g), min(g), max(g), *[np.mean([x[z] for x in q]) for z in ("dd", "ust3", "alt3")])
        print(s)
    return S, V


if __name__ == "__main__":
    if sys.argv[1] == "puan":
        puan(sys.argv[2], sys.argv[3], [int(y) for y in sys.argv[4:]])
    else:
        sina(sys.argv[2], sys.argv[3])
