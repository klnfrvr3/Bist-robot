# -*- coding: utf-8 -*-
"""Uzun vadeli görünüm: haftalık, aylık, yıllık ve tüm zamanlar mumları ve puanları.

Veri: Yahoo günlük barları, hissenin borsadaki tüm geçmişi (günde bir çekilir).
Puan: haftalık ve aylık mumlarda robotun 5 motoru (gün içi zaman dilimleriyle aynı yöntem).
Yıllık ve tüm zamanlarda mum sayısı motorlar için yetmediğinden "trend puanı": dönemin getirisi,
aynı dönemin oynaklığına bölünür (getiri / oynaklık, -1..+1). Pozitif = AL yönlü, negatif = SAT yönlü.
"""
import math
from datetime import datetime

from .motorlar import MOTORLAR, sinyal_hesapla
from .veri import Seri, TZ, yahoo_cek


def gunluk_tum(sym):
    rows, _ = yahoo_cek(sym, "1d", "max")
    rows = [r for r in rows if r[4] is not None and r[1] is not None]
    if len(rows) < 30:
        return None
    return Seri("1d", [r[0] for r in rows], [r[1] for r in rows], [r[2] or r[4] for r in rows],
                [r[3] or r[4] for r in rows], [r[4] for r in rows], [r[5] or 0 for r in rows])


def donem(s, tur):
    """Günlük seriyi haftalık (w), aylık (M) ya da yıllık (y) mumlara topla."""
    ts, o, h, l, c, v = [], [], [], [], [], []
    anahtar = None
    for i in range(len(s)):
        t = datetime.fromtimestamp(s.ts[i], TZ)
        k = t.isocalendar()[:2] if tur == "w" else ((t.year, t.month) if tur == "M" else t.year)
        if k != anahtar:
            anahtar = k
            ts.append(s.ts[i]); o.append(s.o[i]); h.append(s.h[i]); l.append(s.l[i]); c.append(s.c[i]); v.append(s.v[i])
        else:
            h[-1] = max(h[-1], s.h[i]); l[-1] = min(l[-1], s.l[i]); c[-1] = s.c[i]; v[-1] += s.v[i]
    return Seri("1d", ts, o, h, l, c, v, te=ts)


def motor_puani(s, agirlik=None, aktif=None):
    if s is None or len(s) < 30:
        return None
    sg = sinyal_hesapla(s)
    i = len(s) - 1
    ust = alt = 0.0
    for m in MOTORLAR:
        if aktif and m not in aktif:
            continue
        x = sg[m][i]
        if x is None or x != x:
            continue
        w = (agirlik or {}).get(m, 1.0)
        ust += w * x
        alt += w
    return round(ust / alt, 3) if alt > 0 else None


def trend_puani(s, n=None):
    """Getiri / oynaklık: son n günün (n yoksa tüm geçmişin) log getirisi, aynı dönemin oynaklığına bölünür."""
    c = [x for x in s.c if x and x > 0]
    if len(c) < 30:
        return None
    if n:
        c = c[-n:]
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    m = sum(r) / len(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / max(1, len(r) - 1))
    if sd <= 0:
        return None
    z = math.log(c[-1] / c[0]) / (sd * math.sqrt(len(r)))
    return round(math.tanh(z), 3)


def _barlar(s, n=None):
    a = 0 if n is None else max(0, len(s) - n)
    return [[int(s.ts[i]), round(s.o[i], 4), round(s.h[i], 4), round(s.l[i], 4), round(s.c[i], 4)] for i in range(a, len(s))]


def uzun_veri(sym, agirlik=None, aktif=None):
    """(grafik verisi, puanlar) döndürür."""
    from .grafik import destek_direnc
    g = gunluk_tum(sym)
    if g is None:
        return None, None
    w, M, y = donem(g, "w"), donem(g, "M"), donem(g, "y")
    fiyat = g.c[-1]
    puan = {"1w": motor_puani(w, agirlik, aktif), "1M": motor_puani(M, agirlik, aktif),
            "1y": trend_puani(g, 252), "tum": trend_puani(g)}
    tf = {}
    for kod, s, n in (("1w", w, 156), ("1M", M, 120), ("1y", y, None), ("tum", M, None)):
        if len(s) < 3:
            continue
        dd, rr = destek_direnc(s, fiyat, son=len(s), k=2 if kod in ("1y", "tum") else 3)
        tf[kod] = {"bar": _barlar(s, n), "destek": dd, "direnc": rr}
    ilk = datetime.fromtimestamp(g.ts[0], TZ).strftime("%d.%m.%Y")
    return {"sembol": sym, "fiyat": round(fiyat, 4), "tf": tf, "ilk": ilk}, puan
