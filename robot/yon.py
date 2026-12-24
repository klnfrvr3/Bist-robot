# -*- coding: utf-8 -*-
"""BIST100'ün 2 günlük yön tahmini: ertesi açılıştan ikinci günün kapanışına endeks ne yapar?

Üç küçük model (doğrusal, lojistik, ağaç) endeksin ve bütün hisselerin günlük geçmişiyle her gece yeniden eğitilir; tahminleri
kendi olağan büyüklüklerine bölünüp ortalanır. Sonuç > 0 yukarı, < 0 aşağı; 1 civarı olağan güçte bir tahmindir.
İleriye dönük testte yönü ancak %50-57 tutturdu: tek başına kazandırmaz, belirgin "aşağı" dediği günler biraz işe yarar."""
from __future__ import annotations

import warnings

import numpy as np

from . import secici as Z


def ozellik(P, z=None):
    """Her günün kapanışında bilinen endeks ve piyasa özellikleri: (gün, özellik)."""
    z = Z.ozet(P) if z is None else z
    xu = P.xu
    C, O = P.CF[:, xu], P.O[:, xu]
    H, L = np.fmax(P.H[:, xu], C), np.fmin(P.L[:, xu], C)
    ort = lambda x, n: Z.kayan_ort(np.nan_to_num(x)[:, None], n)[:, 0]
    once = lambda n: Z.kay(C[:, None], n)[:, 0]
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        gec = P.gecerli()
        py = Z.piyasa(z, P.CF, gec, xu)
        r = C / once(1) - 1
        med = np.nanmedian(np.where(gec, P.CF / P.PC - 1, np.nan), 1)
        gun = (P.G.astype(int) + 3) % 7
        F = [C / once(n) - 1 for n in (1, 2, 3, 5, 10, 20, 60)] + [C / ort(C, n) - 1 for n in (10, 20, 50, 200)]
        F += [np.sqrt(ort(r ** 2, 20)), np.sqrt(ort(r ** 2, 5)), (C - L) / np.maximum(H - L, 1e-9), C / O - 1, py[:, 0], py[:, 1],
              Z.kayan_ort(np.nan_to_num(py[:, 1], nan=0.5)[:, None], 5)[:, 0], med, ort(med, 5), (gun == 0) * 1.0, (gun == 4) * 1.0]
    return np.column_stack(F)


def _ham(M, X):
    return [m.predict_proba(X)[:, 1] - 0.5 if hasattr(m, "predict_proba") else m.predict(X) for m in M]


def egit(P, X, son_gun=None):
    """son_gun: yalnız bu gün indeksinden önce sonucu belli olan günlerle eğit."""
    from sklearn.ensemble import HistGradientBoostingRegressor as HG
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    C, O = P.CF[:, P.xu], P.O[:, P.xu]
    n = P.D if son_gun is None else son_gun
    bos, y = np.full(P.D, np.nan), np.full(P.D, np.nan)
    bos[:-1] = O[1:] / C[:-1] - 1                 # ertesi açılışın boşluğu: karar anında bilinir
    y[:-2] = C[2:] / O[1:-1] - 1
    X = np.column_stack([X, bos])
    m = ~np.isnan(X).any(1) & ~np.isnan(y) & (np.arange(P.D) > 260) & (np.abs(bos) < 0.08)
    m[max(0, n - 3):] = False
    A, b = X[m], y[m]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)        # yeni sklearn'de C'nin adı değişiyor, anlamı aynı
        lj = make_pipeline(StandardScaler(), LogisticRegression(C=0.01)).fit(A, b > 0)
    M = [make_pipeline(StandardScaler(), Ridge(300)).fit(A, np.clip(b, -0.06, 0.06)),
         lj,
         HG(max_iter=80, learning_rate=0.03, max_leaf_nodes=6, min_samples_leaf=150, l2_regularization=50).fit(A, np.clip(b, -0.06, 0.06))]
    return {"M": M, "olcek": [float(np.std(t)) or 1.0 for t in _ham(M, A)], "n": int(m.sum())}


def tahmin(d, x, bosluk):
    """x: son tam günün özellikleri (tek satır ya da çok satır); bosluk: endeksin bugünkü açılış boşluğu."""
    X = np.column_stack([np.atleast_2d(x), np.atleast_1d(bosluk)])
    out = np.full(len(X), np.nan)
    m = ~np.isnan(X).any(1)
    if m.any():
        out[m] = np.mean([t / s for t, s in zip(_ham(d["M"], X[m]), d["olcek"])], 0)
    return out
