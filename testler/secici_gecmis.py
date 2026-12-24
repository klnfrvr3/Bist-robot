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
from robot import yon as Y  # noqa: E402

KOM = 0.002


def panel(yol):
    d = np.load(yol)
    adlar, sid = [str(a) for a in d["adlar"]], d["sid"]
    A = np.column_stack([d[k].astype(np.float64) for k in ("ts", "o", "h", "l", "c", "v")])
    sat = {a: A[sid == i] for i, a in enumerate(adlar) if (sid == i).sum() > 5}
    return Z.panel_kur(sat)


def puan(yol, klasor, yillar, ufuklar=Z.UFUKLAR_CANLI):
    P = panel(yol)
    z = Z.ozet(P)
    gec = P.gecerli()
    PY = Z.piyasa(z, P.CF, gec, P.xu).astype(np.float32)
    ad = {a: i for i, a in enumerate(Z.OZ_AD)}
    for yil in yillar:
        t0 = time.time()
        gunler = np.where(np.floor(P.yil + 1e-6) == yil)[0]
        M = Z.egit(P, z, son_gun=int(gunler[0]), ufuklar=ufuklar, tohumlar=(0,))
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

    def dusus(self):
        """BIST100 düşüş trendinde mi? (S.g günlerinin kapanışında: endeks < 50 günlük ort. ve 20 günlük ort. < 50 günlük ort.)"""
        x = self.P.CF[:, self.P.xu][:, None]
        s20, s50 = Z.kayan_ort(x, 20)[:, 0], Z.kayan_ort(x, 50)[:, 0]
        with np.errstate(invalid="ignore"):
            return ((x[:, 0] < s50) & (s20 < s50))[self.g]

    def kisa_puani(self, n=50):
        """Açığa satış sıralaması: en likit n hisse içinde modelin en zayıf buldukları (BIST 50'nin yaklaşığı)."""
        adv = np.where(np.isnan(self.comb), np.nan, self.P.ADV[self.g])
        lik = np.argsort(np.argsort(-np.nan_to_num(adv), 1), 1) < n
        return np.where(lik, -self.comb, np.nan)

    def yol2(self, puan_, kpuan, dus, mod="kisa", cikis=300, kcikis=25, stop=0.15, kstop=0.15, hedef=0.30, kac=1, kkac=1, odunc=0.06):
        """Yükselişte tek hisse alım; BIST düşerken mod: 'kisa' açığa satış, 'nakit' bekle, 'al' alıma devam. Günlük getiri, kısa K/Z listesi."""
        P, O = self.P, self.O
        nak, ps, kk, eq = 1.0, None, [], []
        sira = np.argsort(np.argsort(-np.nan_to_num(puan_, nan=-9), 1), 1)
        ksira = np.argsort(np.argsort(-np.nan_to_num(kpuan, nan=-9), 1), 1)
        say = (~np.isnan(kpuan)).sum(1)

        def kapat(f, g):
            nonlocal nak, ps
            j, k = ps["j"], self.kayma[g, ps["j"]]
            if ps["y"] > 0:
                nak += ps["n"] * f * (1 - k) * (1 - KOM)
            else:
                iade = ps["n"] * (2 * ps["f"] - f * (1 + k) * (1 + KOM)) - ps["n"] * ps["f"] * odunc * (P.G[g + 1] - ps["G"]) / 365
                kk.append((g, iade / (ps["n"] * ps["f"]) - 1 - KOM))
                nak += iade
            ps = None
        for q, g in enumerate(self.g[:-1]):
            d = g + 1
            yon = 1 if not dus[q] or mod == "al" else (-1 if mod == "kisa" else 0)
            if ps and (ps["sat"] or ps["y"] != yon):
                if (self.satilir if ps["y"] > 0 else self.alinir)[d, ps["j"]]:
                    kapat(O[d, ps["j"]], g)
            if ps is None and yon:
                T, kc = (sira, kac) if yon > 0 else (ksira, kkac)
                s = np.where(T[q] == kc - 1)[0][0]
                X = puan_ if yon > 0 else kpuan
                if X[q, s] == X[q, s] and (self.alinir if yon > 0 else self.satilir)[d, s]:
                    f = O[d, s] * (1 + yon * self.kayma[g, s])
                    ps = {"j": s, "y": yon, "f": f, "n": nak / (f * (1 + KOM)), "sat": False, "G": P.G[d]}
                    nak = 0.0
            if ps:
                j, y, f, o = ps["j"], ps["y"], ps["f"], O[d, ps["j"]]
                hi, lo = P.H[d, j], P.L[d, j]
                kil = not hi - lo > 1e-6 * o
                st = f * (1 - stop) if y > 0 else f * (1 + kstop)
                if y > 0 and lo <= st and not kil:
                    kapat(min(o, st), g)
                elif y < 0 and hi >= st and not (kil and o > P.PC[d, j]):
                    kapat(max(o, st), g)
                elif y > 0 and hi >= f * (1 + hedef):
                    kapat(max(o, f * (1 + hedef)), g)
                elif y < 0 and lo <= f * (1 - hedef):
                    kapat(min(o, f * (1 - hedef)), g)
                else:
                    r = sira[q + 1, j] + 1 if y > 0 else ksira[q + 1, j] + 1
                    X = puan_ if y > 0 else kpuan
                    ps["sat"] = X[q + 1, j] != X[q + 1, j] or r > (cikis if y > 0 else min(kcikis, say[q + 1]))
            c = P.CF[d, ps["j"]] if ps else 0
            eq.append(nak + (ps["n"] * (c if ps["y"] > 0 else 2 * ps["f"] - c) if ps else 0))
            if eq[-1] <= 0.001:                   # açığa satışta batma
                eq[-1], nak, ps = 0.001, 0.001, None
        e = np.array([1.0] + eq)
        return e[1:] / e[:-1] - 1, kk

    def yol3(self, puan_, kapi=None, cikis=300, stop=0.15, hedef=0.30, iz_bas=0.0, iz=0.0, karda_sira=0, kac=1):
        """Tek hisse, yalnız alım. kapi[q]: q günü kapanışındaki bilgiyle ertesi açılışta alım serbest mi. iz_bas / iz: kâr iz_bas'ı
        geçtikten sonra zirveden iz kadar düşünce sat (zirve bir önceki güne kadarki en yüksek). karda_sira: kârdayken sıra bunun
        altına düşerse sat. Günlük getiri, işlem K/Z listesi."""
        P, O = self.P, self.O
        nak, ps, kz, eq = 1.0, None, [], []
        sira = np.argsort(np.argsort(-np.nan_to_num(puan_, nan=-9), 1), 1)

        def kapat(f, g):
            nonlocal nak, ps
            nak = ps["n"] * f * (1 - self.kayma[g, ps["j"]]) * (1 - KOM)
            kz.append((g, nak / ps["m"] - 1))
            ps = None
        for q, g in enumerate(self.g[:-1]):
            d = g + 1
            if ps and ps["sat"] and self.satilir[d, ps["j"]]:
                kapat(O[d, ps["j"]], g)
            if ps is None and (kapi is None or kapi[q]):
                s = np.where(sira[q] == kac - 1)[0][0]
                if puan_[q, s] == puan_[q, s] and self.alinir[d, s]:
                    f = O[d, s] * (1 + self.kayma[g, s])
                    ps, nak = {"j": s, "f": f, "n": nak / (f * (1 + KOM)), "m": nak, "sat": False, "z": f}, 0.0
            if ps:
                j, f, o, lo, hi = ps["j"], ps["f"], O[d, ps["j"]], P.L[d, ps["j"]], P.H[d, ps["j"]]
                st = f * (1 - stop) if stop else 0.0
                if iz and ps["z"] >= f * (1 + iz_bas):
                    st = max(st, ps["z"] * (1 - iz))
                if lo <= st and hi - lo > 1e-6 * o:
                    kapat(min(o, st), g)
                elif hedef and hi >= f * (1 + hedef):
                    kapat(max(o, f * (1 + hedef)), g)
                else:
                    ps["z"] = np.fmax(ps["z"], hi)
                    c, var = P.CF[d, j], puan_[q + 1, j] == puan_[q + 1, j]
                    r = sira[q + 1, j] + 1 if var else 9999
                    ps["sat"] = r > cikis or bool(karda_sira and c > f * 1.01 and r > karda_sira)
            eq.append(ps["n"] * P.CF[d, ps["j"]] if ps else nak)
        e = np.array([1.0] + eq)
        return e[1:] / e[:-1] - 1, kz

    def yon2(self):
        """BIST100'ün 2 günlük yön tahmini, ileriye dönük: her yılın modeli yalnız önceki yıllarla eğitilir (S.g günleri için)."""
        P, xu = self.P, self.P.xu
        X, out = Y.ozellik(P), np.full(len(self.g), np.nan)
        bos = np.r_[P.O[1:, xu] / P.CF[:-1, xu] - 1, 0.0]
        for yil in np.unique(self.yil):
            m = self.yil == yil
            out[m] = Y.tahmin(Y.egit(P, X, son_gun=int(self.g[m][0])), X[self.g[m]], bos[self.g[m]])
        return out

    def kisa_vade(self, puan_, kpuan, yon, gun=2, stop=0.07, hedef=0.0, iz_bas=0.0, iz=0.0, kac=1, kkac=1, odunc=0.06, kapanis=True, gecis=0, kgecis=0):
        """En çok `gun` işlem günü tutulan tek pozisyon. yon[q]: ertesi açılışta +1 alım, -1 açığa satış, 0 işlem yok.
        Süre dolunca son günün kapanışında (kapanis=False: izleyen açılışta) kapanır. İz: bir önceki güne kadarki en iyi fiyattan.
        gecis / kgecis: eldeki hissenin sırası (açığa satışta en zayıflık sırası) bundan kötüyse ertesi açılışta en iyiye geçilir.
        Günlük getiri, [(gün, yön, net K/Z)] döndürür."""
        P, O = self.P, self.O
        nak, ps, kz, eq = 1.0, None, [], []
        T = {1: (puan_, np.argsort(-np.nan_to_num(puan_, nan=-9), 1), kac), -1: (kpuan, np.argsort(-np.nan_to_num(kpuan, nan=-9), 1), kkac)}

        S = {y: np.argsort(T[y][1], 1) for y in T}

        def kapat(f, g):
            nonlocal nak, ps
            j, k, n, a = ps["j"], self.kayma[g, ps["j"]], ps["n"], ps["f"]
            if ps["y"] > 0:
                nak = n * f * (1 - k) * (1 - KOM)
            else:
                nak = max(1e-6, n * (2 * a - f * (1 + k) * (1 + KOM)) - n * a * odunc * (P.G[g + 1] - ps["G"] + 1) / 365)
            kz.append((g, ps["y"], nak / ps["m"] - 1))
            ps = None
        for q, g in enumerate(self.g[:-1]):
            d = g + 1
            gc = ps and (gecis if ps["y"] > 0 else kgecis)
            if ps and (d - ps["d"] >= gun or (gc and S[ps["y"]][q, ps["j"]] >= gc)) and (self.satilir if ps["y"] > 0 else self.alinir)[d, ps["j"]]:
                kapat(O[d, ps["j"]], g)
            if ps is None and yon[q]:
                y = int(yon[q])
                X, sr, kc = T[y]
                s = sr[q, kc - 1]
                if X[q, s] == X[q, s] and (self.alinir if y > 0 else self.satilir)[d, s]:
                    f = O[d, s] * (1 + y * self.kayma[g, s])
                    ps = {"j": s, "y": y, "f": f, "n": nak / (f * (1 + KOM)), "m": nak, "d": d, "G": P.G[d], "z": f}
            if ps:
                j, y, f, o, lo, hi = ps["j"], ps["y"], ps["f"], O[d, ps["j"]], P.L[d, ps["j"]], P.H[d, ps["j"]]
                acik = hi - lo > 1e-6 * o
                st = f * (1 - y * stop) if stop else (0.0 if y > 0 else np.inf)
                if iz and y * (ps["z"] / f - 1) >= iz_bas:
                    st = max(st, ps["z"] * (1 - iz)) if y > 0 else min(st, ps["z"] * (1 + iz))
                c = P.CF[d, j]
                r = c / P.PC[d, j] - 1
                if acik and (lo <= st if y > 0 else hi >= st):
                    kapat(min(o, st) if y > 0 else max(o, st), g)
                elif hedef and (hi >= f * (1 + hedef) if y > 0 else lo <= f * (1 - hedef)):
                    kapat(max(o, f * (1 + hedef)) if y > 0 else min(o, f * (1 - hedef)), g)
                elif kapanis and d - ps["d"] >= gun - 1 and acik and abs(r) < P.sinir[d, 0] - 0.005:
                    kapat(c, g)
                else:
                    ps["z"] = np.fmax(ps["z"], hi) if y > 0 else np.fmin(ps["z"], lo)
            eq.append(ps["n"] * (P.CF[d, ps["j"]] if ps["y"] > 0 else max(0, 2 * ps["f"] - P.CF[d, ps["j"]])) if ps else nak)
        e = np.maximum(np.array([1.0] + eq), 1e-6)
        return e[1:] / e[:-1] - 1, kz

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
    print("\nBIST düşüş trendindeyken ne yapılsın? (hareket+hacim .25; 12 portföyün ortalaması, günlük bileşik %)")
    dus, K = S.dusus(), S.kisa_puani()
    for ad, mod in (("alıma devam", "al"), ("nakitte bekle", "nakit"), ("açığa sat, stop %8 (şimdiki)", "kisa")):
        R = [S.yol2(V["hareket+hacim 0.25"], K, dus, mod, kstop=0.08, kac=k, kkac=(k - 1) % 6 + 1) for k in range(1, 13)]
        s = "%-30s" % ad
        for m, et in ((y <= 2023, "2019-23"), (y > 2023, "2024-26"), (np.arange(len(y)) >= len(y) - 125, "son 6 ay")):
            s += " | %s %+.2f" % (et, np.mean([ozetle(r[m])["gun"] for r, _ in R]))
        kk = [x for _, k in R for _, x in k]
        print(s + (" | açığa satış başına %+.2f%%, kazanan %%%.0f" % (np.mean(kk) * 100, np.mean(np.array(kk) > 0) * 100) if kk else ""))
    print("\nYön kapısı (BIST ertesi gün artıda açılırsa al), stop ve kâr koruma; 12 portföyün ortalaması, günlük bileşik %")
    xu = S.P.xu
    kapi = np.array([d + 1 < S.P.D and S.O[d + 1, xu] > S.P.CF[d, xu] for d in S.g])
    for ad, q in (("stop %15, hedef %30", {}), ("yön kapısı", {"kapi": kapi}),
                  ("yön kapısı, stop %7, iz 15/10 (şimdiki)", {"kapi": kapi, "stop": .07, "hedef": 0, "iz_bas": .15, "iz": .10})):
        R = [S.yol3(V["hareket+hacim 0.25"], kac=k, **q)[0] for k in range(1, 13)]
        s = "%-42s" % ad
        for m, et in ((y <= 2023, "2019-23"), (y > 2023, "2024-26"), (np.arange(len(y)) >= len(y) - 125, "son 6 ay")):
            z = [ozetle(r[m]) for r in R]
            s += " | %s %+.2f düşüş %2.0f" % (et, np.mean([x["gun"] for x in z]), np.mean([x["dd"] for x in z]))
        print(s + " | artıda gün %%%.0f" % (np.mean([(r > 0).mean() for r in R]) * 100))
    from robot.ayarlar import BIST30
    k30 = np.where([a in BIST30 for a in S.P.adlar], -S.comb, np.nan)
    ac = np.array([S.O[d + 1, xu] / S.P.CF[d, xu] - 1 if d + 1 < S.P.D else 0 for d in S.g])
    print("\nEn çok 2 gün tutma (stop %7, iz 5/4); 12 portföyün ortalaması, günlük bileşik %")
    e = S.yon2()
    c2 = np.array([S.P.CF[d + 2, xu] / S.P.O[d + 1, xu] - 1 if d + 2 < S.P.D else np.nan for d in S.g])
    for et, m in (("2019-23", S.yil <= 2023), ("2024-26", S.yil > 2023)):
        m = m & ~np.isnan(c2)
        print("yön tahmini %s: yukarı %d gün, %%%.0f tuttu, ort %+.2f%% | belirgin aşağı %d gün, %%%.0f tuttu, ort %+.2f%%" % (
            et, (m & (e > 0)).sum(), (c2[m & (e > 0)] > 0).mean() * 100, c2[m & (e > 0)].mean() * 100,
            (m & (e < -.5)).sum(), (c2[m & (e < -.5)] < 0).mean() * 100, c2[m & (e < -.5)].mean() * 100))
    for ad, yn in (("tahmin + BIST artı al, tahmin aşağı aç.sat", np.where((e > 0) & (ac > 0), 1, np.where(e < -.5, -1, 0))),
                   ("her gün işlemde, geçişsiz", np.where(e > 0, 1, -1)),
                   ("aynısı + geçiş 100/10", np.where(e > 0, 1, -1)),
                   ("ŞİMDİKİ: BIST ya da tahmin eksi açığa + geçiş 100/10", np.where((e > 0) & (ac >= 0), 1, -1)),
                   ("boş gün olur, açığa satış yok", np.where((e > 0) & (ac > 0), 1, 0)),
                   ("BIST + al, <= -0.5 açığa sat (tahminsiz)", np.where(ac > 0, 1, np.where(ac < -.005, -1, 0))), ("yalnız al", np.where(ac > 0, 1, 0))):
        R = [S.kisa_vade(V["hareket+hacim 0.25"], k30, yn, iz_bas=.05, iz=.04, kac=k, kkac=(k - 1) % 6 + 1,
                         **(dict(gecis=100, kgecis=10) if "geçiş 100" in ad else {})) for k in range(1, 13)]
        s = "%-42s" % ad
        for m, et in ((y <= 2023, "2019-23"), (y > 2023, "2024-26"), (np.arange(len(y)) >= len(y) - 125, "son 6 ay")):
            s += " | %s %+.2f" % (et, np.mean([ozetle(r[m])["gun"] for r, _ in R]))
        for yy, et in ((1, "alım"), (-1, "açığa")):
            v = [x for _, k in R for _, b, x in k if b == yy]
            if v:
                s += " | %s başına %+.2f%%" % (et, np.mean(v) * 100)
        print(s)
    return S, V


if __name__ == "__main__":
    if sys.argv[1] == "puan":
        u = os.environ.get("UFUK")
        puan(sys.argv[2], sys.argv[3], [int(y) for y in sys.argv[4:]], tuple(int(x) for x in u.split(",")) if u else Z.UFUKLAR_CANLI)
    else:
        sina(sys.argv[2], sys.argv[3])
