# -*- coding: utf-8 -*-
"""Panelin "Grafik" menüsü için mum verisi, destek / direnç seviyeleri ve robotun işlemleri."""


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def destek_direnc(s, fiyat, son=180, k=3, tolerans=0.015, adet=3):
    """Günlük barlardan destek ve direnç: son `son` gündeki tepe/dip noktaları (iki yanındaki k barın
    en yükseği/en düşüğü) birbirine %1,5'ten yakınsa tek seviyede toplanır; seviyenin gücü = kaç kez
    test edildiği. Fiyatın altındaki en güçlü 3 seviye destek, üstündekiler direnç."""
    n = len(s)
    if n < 2 * k + 5 or not fiyat:
        return [], []
    bas = max(k, n - son)
    noktalar = []
    for i in range(bas, n - k):
        if all(s.h[i] >= s.h[j] for j in range(i - k, i + k + 1)):
            noktalar.append(s.h[i])
        if all(s.l[i] <= s.l[j] for j in range(i - k, i + k + 1)):
            noktalar.append(s.l[i])
    noktalar.sort()
    kumeler = []
    for p in noktalar:
        if kumeler and p <= kumeler[-1]["ort"] * (1 + tolerans):
            c = kumeler[-1]
            c["n"] += 1
            c["top"] += p
            c["ort"] = c["top"] / c["n"]
        else:
            kumeler.append({"n": 1, "top": p, "ort": p})
    alt = [c for c in kumeler if c["ort"] < fiyat * 0.997]
    ust = [c for c in kumeler if c["ort"] > fiyat * 1.003]
    # en güçlüler; eşitlikte fiyata yakın olan
    alt.sort(key=lambda c: (-c["n"], fiyat - c["ort"]))
    ust.sort(key=lambda c: (-c["n"], c["ort"] - fiyat))
    d = sorted(({"fiyat": _r(c["ort"]), "guc": c["n"]} for c in alt[:adet]), key=lambda x: -x["fiyat"])
    r = sorted(({"fiyat": _r(c["ort"]), "guc": c["n"]} for c in ust[:adet]), key=lambda x: x["fiyat"])
    return d, r


def _barlar(s, n):
    a = max(0, len(s) - n)
    return [[int(s.ts[i]), _r(s.o[i]), _r(s.h[i]), _r(s.l[i]), _r(s.c[i])] for i in range(a, len(s))]


GRAFIK_TF = ("5m", "15m", "1h", "2h", "4h", "1d")
BAR = {"5m": 150, "15m": 150, "1h": 150, "2h": 150, "4h": 150, "1d": 200}


def grafik_verisi_seri(d, sym, fiyat=None, p=None, skor=None):
    """d: {tf: Seri}. Her zaman dilimi için mumlar ve o zaman diliminin destek/dirençleri."""
    if not d or "1d" not in d:
        return None
    if fiyat is None:
        for tf in GRAFIK_TF:
            if tf in d and len(d[tf]):
                fiyat = d[tf].c[-1]
                break
    out = {"sembol": sym, "fiyat": _r(fiyat), "tf": {}}
    for tf in GRAFIK_TF:
        s = d.get(tf)
        if s is None or len(s) < 20:
            continue
        dd, rr = destek_direnc(s, fiyat, son=180 if tf == "1d" else 150)
        out["tf"][tf] = {"bar": _barlar(s, BAR[tf]), "destek": dd, "direnc": rr}
    g = out["tf"].get("1d") or {}
    out["destek"], out["direnc"] = g.get("destek", []), g.get("direnc", [])
    if p is not None:
        out["islemler"] = [{"T": int(x["T"]), "yon": x["yon"], "fiyat": x["fiyat"], "sebep": x["sebep"], "kz": x.get("kz")}
                           for x in p.islemler if x["sembol"] == sym][-40:]
        ps = p.poz.get(sym)
        if ps:
            out["pozisyon"] = {"giris": _r(ps["giris"]), "stop": _r(ps["stop"]), "kisa": bool(ps.get("kisa")),
                               "hedef": _r(ps["giris"] + (-1 if ps.get("kisa") else 1) * 2 * abs(ps["giris"] - ps.get("ilk_stop", ps["stop"])))}
    out["skor"] = skor
    return out


def grafik_verisi(k, sym):
    p = k.portfoyler["konsey"]
    fiyat = p.son_fiyat.get(sym)
    sk = (k.son_skorlar or {}).get(sym) or {}
    return grafik_verisi_seri(k.veri.get(sym) or {}, sym, fiyat, p, sk.get("konsey"))


def grafik_sembolleri(k, ek=()):
    p = k.portfoyler["konsey"]
    S = list(p.poz) + list(p.bekleyen)
    S += [x["sembol"] for x in reversed(p.islemler[-80:])]
    sk = sorted(((v.get("konsey") or 0, s) for s, v in (k.son_skorlar or {}).items()), reverse=True)
    S += [s for _, s in sk[:25]] + [s for _, s in sk[-10:]]
    S += list(ek)
    out = []
    for s in S:
        if s not in out and s in k.veri:
            out.append(s)
    return out[:70]
