# -*- coding: utf-8 -*-
"""Strateji laboratuvarı: farklı al-sat kombinasyonlarını gerçek BIST verisiyle yan yana dener.

Her strateji işlem listesi üretir (giriş zamanı/fiyatı, çıkış zamanı/fiyatı, yön). Portföy simülasyonu:
5.000 TL, aynı anda en fazla K pozisyon, her pozisyon özkaynağın 1/K'sı; her alış ve satışta binde 2
komisyon + likiditeye göre kayma. Açığa satış yalnız SPK'nın izin verdiği dönemlerde ve günün en likit
50 hissesinde. Geleceği bilerek hisse seçilmez: evren her gün geçmiş 20 günün TL hacmiyle belirlenir.

Çıktı: toplam getiri, kazançlı gün oranı, günlük ortalama, en büyük düşüş, günlük işlem sayısı.
"""
import json
import os
import sys
import time
from bisect import bisect_left, bisect_right
from datetime import datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from robot.evren import evren_olustur  # noqa: E402
from robot.veri import VeriYoneticisi, TZ, gun_no  # noqa: E402
from robot.konsey import Konsey  # noqa: E402

KOM = 0.002
SERMAYE = 5000.0
CIKTI = os.path.join(KOK, "analiz_sonuc")
EVREN_N = int(os.environ.get("LAB_EVREN", "100"))


def yasak(T):
    return any(a <= T < b for a, b in Konsey.KISA_YASAK)


def dk(T):
    t = datetime.fromtimestamp(T, TZ)
    return t.hour * 60 + t.minute


# ------------------------------------------------------------------ göstergeler
def rsi(c, n):
    out = [float("nan")] * len(c)
    if len(c) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g /= n
    l /= n
    out[n] = 100 - 100 / (1 + g / l) if l > 0 else 100.0
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l > 0 else 100.0
    return out


def sma(c, n):
    out = [float("nan")] * len(c)
    s = 0.0
    for i, x in enumerate(c):
        s += x
        if i >= n:
            s -= c[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(c, n):
    out = [float("nan")] * len(c)
    k = 2 / (n + 1)
    e = None
    for i, x in enumerate(c):
        e = x if e is None else e + k * (x - e)
        if i >= n - 1:
            out[i] = e
    return out


# ------------------------------------------------------------------ evren (günlük likidite sırası)
def likidite_sirasi(seriler):
    """gun_no -> en likitten aza sembol listesi (o günden ÖNCEKİ 20 günün ortalama TL hacmi)."""
    tablo = {}
    for sym, d in seriler.items():
        s = d["1d"]
        gunler = [gun_no(t) for t in s.ts]
        tl = [s.c[i] * s.v[i] for i in range(len(s))]
        P = [0.0]
        for x in tl:
            P.append(P[-1] + x)
        tablo[sym] = (gunler, P)
    tum = sorted({g for gl, _ in tablo.values() for g in gl})
    sira = {}
    for g in tum:
        L = []
        for sym, (gl, P) in tablo.items():
            k = bisect_left(gl, g)
            if k >= 10:
                a = max(0, k - 20)
                L.append(((P[k] - P[a]) / (k - a), sym))
        L.sort(reverse=True)
        sira[g] = [s for _, s in L]
    return sira


# ------------------------------------------------------------------ stratejiler (işlem üretir)
# işlem: (giris_T, giris_fiyat, cikis_T, cikis_fiyat, yon, sym, oncelik)

def g_rsi2(seriler, sira, endeks, uzun=True, kisa=False, esik=10, cikis_sma=5, maks_gun=5, trend=100):
    """Günlük RSI(2) dönüş: aşırı satılmış ama uzun trendi yukarı hisseyi ertesi açılışta al;
    kapanış 5 günlük ortalamanın üstüne çıkınca (ya da 5 gün dolunca) ertesi açılışta sat."""
    out = []
    for sym, d in seriler.items():
        s = d["1d"]
        c = list(s.c)
        r = rsi(c, 2)
        m5 = sma(c, cikis_sma)
        mt = sma(c, trend)
        i = trend
        while i < len(c) - 1:
            g = gun_no(s.ts[i])
            evr = sira.get(g, [])
            if r[i] != r[i] or mt[i] != mt[i]:
                i += 1
                continue
            yon = 0
            if uzun and r[i] < esik and c[i] > mt[i] and sym in evr[:EVREN_N]:
                yon = 1
            elif kisa and r[i] > 100 - esik and c[i] < mt[i] and sym in evr[:50] and not yasak(s.ts[i + 1]):
                yon = -1
            if not yon:
                i += 1
                continue
            j = i + 1
            gir_T, gir = s.ts[j], s.o[j]
            k = j
            while k < len(c) - 1 and k - j < maks_gun:
                if (yon == 1 and c[k] > m5[k]) or (yon == -1 and c[k] < m5[k]):
                    break
                k += 1
            if k + 1 >= len(c):
                break
            out.append((gir_T, gir, s.ts[k + 1], s.o[k + 1], yon, sym, -abs(r[i] - 50)))
            i = k + 1
    return out


def g_gece(seriler, sira, endeks, mod="kaybeden", n=5, alt=-0.095, ust=0.095):
    """Gece tutma: günün kapanışında (17:55 son 5 dk barı) al, ertesi gün açılışta sat.
    kaybeden: günün en çok düşen likit hisseleri; kazanan: en çok yükselenleri."""
    out = []
    gunler = {}
    for sym, d in seriler.items():
        s = d["1d"]
        for i in range(1, len(s) - 1):
            g = gun_no(s.ts[i])
            r = s.c[i] / s.c[i - 1] - 1
            # tavan/taban (±%10 sınır) yakınında kapananlar alınamaz/satılamaz: dışarıda bırak
            if alt < r < ust:
                gunler.setdefault(g, []).append((r, sym, s.ts[i], s.c[i], s.ts[i + 1], s.o[i + 1]))
    for g, L in gunler.items():
        evr = set(sira.get(g, [])[:EVREN_N])
        L = [x for x in L if x[1] in evr]
        L.sort(reverse=(mod == "kazanan"))
        for r, sym, t0, c0, t1, o1 in L[:n]:
            out.append((t0 + 8.5 * 3600 - 300, c0, t1, o1, 1, sym, 0))   # gün sonu (≈17:55) giriş
    return out


def g_orb(seriler5, sira, endeks5, aralik_dk=30, kisa=True, n_evren=40):
    """Açılış aralığı kırılımı: 10:00-10:30 aralığının üstüne kapanış → al (stop: aralık dibi),
    altına kapanış → açığa sat (yalnız BIST 50, izinli dönem). Gün sonu 17:50'de kapat."""
    out = []
    for sym, s in seriler5.items():
        n = len(s)
        i = 0
        while i < n:
            g = gun_no(s.ts[i])
            j = i
            while j < n and gun_no(s.ts[j]) == g:
                j += 1
            evr = sira.get(g, [])
            if sym in evr[:n_evren]:
                gun = range(i, j)
                ac = [k for k in gun if dk(s.ts[k]) < 600 + aralik_dk]
                if len(ac) >= 3:
                    hi = max(s.h[k] for k in ac)
                    lo = min(s.l[k] for k in ac)
                    poz = None
                    for k in gun:
                        m = dk(s.ts[k])
                        if m < 600 + aralik_dk or m >= 17 * 60 + 30 or k + 1 >= j:
                            continue
                        if s.c[k] > hi:
                            poz = (1, k)
                            break
                        if kisa and s.c[k] < lo and sym in evr[:50] and not yasak(s.ts[k]):
                            poz = (-1, k)
                            break
                    if poz:
                        yon, k = poz
                        gir = s.o[k + 1]
                        stop = lo if yon == 1 else hi
                        cik_T, cik = None, None
                        for q in range(k + 1, j):
                            if yon == 1 and s.l[q] <= stop:
                                cik_T, cik = s.ts[q], min(s.o[q], stop)
                                break
                            if yon == -1 and s.h[q] >= stop:
                                cik_T, cik = s.ts[q], max(s.o[q], stop)
                                break
                            if dk(s.ts[q]) >= 17 * 60 + 50:
                                cik_T, cik = s.ts[q], s.c[q]
                                break
                        if cik_T is None:
                            cik_T, cik = s.ts[j - 1], s.c[j - 1]
                        out.append((s.ts[k + 1], gir, cik_T, cik, yon, sym, -evr.index(sym)))
            i = j
    return out


def g_gun_ici_momentum(seriler5, sira, endeks5, saat=11 * 60, n=5, kisa=True):
    """Gün içi momentum: 11:00'de açılıştan beri en çok yükselen likit hisseleri al (BIST100 de
    yükseliyorsa); BIST100 düşüyorsa en zayıfları açığa sat. 17:50'de kapat."""
    out = []
    egun = {}
    for k in range(len(endeks5)):
        egun.setdefault(gun_no(endeks5.ts[k]), []).append(k)
    gunluk = {}
    for sym, s in seriler5.items():
        idx = {}
        for k in range(len(s)):
            idx.setdefault(gun_no(s.ts[k]), []).append(k)
        for g, K in idx.items():
            a = K[0]
            b = next((k for k in K if dk(s.ts[k]) >= saat), None)
            z = next((k for k in K if dk(s.ts[k]) >= 17 * 60 + 50), K[-1])
            if b is None or b + 1 > z:
                continue
            gunluk.setdefault(g, []).append((s.c[b] / s.o[a] - 1, sym, s.ts[b + 1], s.o[b + 1], s.ts[z], s.c[z]))
    for g, L in gunluk.items():
        E = egun.get(g)
        if not E:
            continue
        eb = next((k for k in E if dk(endeks5.ts[k]) >= saat), None)
        if eb is None:
            continue
        eyon = endeks5.c[eb] / endeks5.o[E[0]] - 1
        evr = sira.get(g, [])
        if eyon > 0:
            L2 = sorted([x for x in L if x[1] in evr[:EVREN_N]], reverse=True)[:n]
            out += [(t0, o0, t1, c1, 1, sym, r) for r, sym, t0, o0, t1, c1 in L2]
        elif kisa and not yasak(L[0][2]):
            L2 = sorted([x for x in L if x[1] in evr[:50]])[:n]
            out += [(t0, o0, t1, c1, -1, sym, -r) for r, sym, t0, o0, t1, c1 in L2]
    return out


def g_vwap(seriler5, sira, endeks5, sapma=0.015, n_evren=60):
    """Gün içi VWAP'a dönüş: fiyat günün VWAP'ının %1,5 altına inip 5 dk RSI(14) < 25 olunca al;
    VWAP'a dokununca, %2 stopta ya da 17:50'de sat."""
    out = []
    for sym, s in seriler5.items():
        r = rsi(list(s.c), 14)
        n = len(s)
        i = 0
        while i < n:
            g = gun_no(s.ts[i])
            j = i
            while j < n and gun_no(s.ts[j]) == g:
                j += 1
            if sym in sira.get(g, [])[:n_evren]:
                pv = vv = 0.0
                k = i
                while k < j - 1:
                    tp = (s.h[k] + s.l[k] + s.c[k]) / 3
                    pv += tp * s.v[k]
                    vv += s.v[k]
                    vw = pv / vv if vv > 0 else s.c[k]
                    m = dk(s.ts[k])
                    if 630 <= m < 17 * 60 and s.c[k] < vw * (1 - sapma) and r[k] == r[k] and r[k] < 25:
                        gir = s.o[k + 1]
                        stop = gir * 0.98
                        q = k + 1
                        cik_T = cik = None
                        while q < j:
                            if s.l[q] <= stop:
                                cik_T, cik = s.ts[q], min(s.o[q], stop)
                                break
                            if s.h[q] >= vw:
                                cik_T, cik = s.ts[q], max(s.o[q], vw)
                                break
                            if dk(s.ts[q]) >= 17 * 60 + 50:
                                cik_T, cik = s.ts[q], s.c[q]
                                break
                            q += 1
                        if cik_T is None:
                            cik_T, cik = s.ts[j - 1], s.c[j - 1]
                        out.append((s.ts[k + 1], gir, cik_T, cik, 1, sym, -r[k]))
                        k = q + 1
                        continue
                    k += 1
            i = j
    return out


def g_s_rsi2(seriler1h, sira, endeks, esik=10, maks_bar=27):
    """1 saatlik RSI(2) dönüş: 1 saatlik trendi (EMA50) yukarı hissede RSI(2) < 10 → al;
    RSI(2) > 70 olunca ya da 3 gün (27 bar) dolunca sat."""
    out = []
    for sym, s in seriler1h.items():
        c = list(s.c)
        r = rsi(c, 2)
        e = ema(c, 50)
        i = 50
        while i < len(c) - 1:
            if sym in sira.get(gun_no(s.ts[i]), [])[:EVREN_N] and r[i] < esik and c[i] > e[i]:
                j = i + 1
                k = j
                while k < len(c) - 1 and k - j < maks_bar and not r[k] > 70:
                    k += 1
                if k + 1 >= len(c):
                    break
                out.append((s.ts[j], s.o[j], s.ts[k + 1], s.o[k + 1], 1, sym, -r[i]))
                i = k + 1
            else:
                i += 1
    return out


# ------------------------------------------------------------------ portföy simülasyonu
def simule(islemler, K=5, bas=None, son=None, kayma_bp=5):
    islemler = [x for x in islemler if (bas is None or x[0] >= bas) and (son is None or x[0] <= son)]
    olay = []
    for n, x in enumerate(islemler):
        olay.append((x[0], 1, n))
        olay.append((x[2], 0, n))
    olay.sort()
    nakit = SERMAYE
    acik = {}
    sembol_acik = set()
    egri = {}
    adet = 0
    kayma = kayma_bp / 10000.0
    # aynı anda gelen girişlerde önceliği yüksek olan önce
    olay.sort(key=lambda o: (o[0], o[1], -islemler[o[2]][6]))
    son_fiyat_degeri = 0.0
    for T, tip, n in olay:
        gT, gf, cT, cf, yon, sym, _ = islemler[n]
        if tip == 1:
            if len(acik) >= K or sym in sembol_acik or gf <= 0:
                continue
            ozk = nakit + sum(v[0] for v in acik.values())
            tutar = min(nakit, ozk / K)
            if tutar < 100:
                continue
            nakit -= tutar
            acik[n] = (tutar, yon)
            sembol_acik.add(sym)
            adet += 1
        else:
            if n not in acik:
                continue
            tutar, yon = acik.pop(n)
            sembol_acik.discard(sym)
            g = (cf / gf - 1) * yon
            net = tutar * (1 + g) - tutar * (KOM * 2 + kayma * 2) - (tutar * 0.06 * max(0, cT - gT) / (365 * 86400) if yon < 0 else 0)
            nakit += net
        ozk = nakit + sum(v[0] for v in acik.values())
        egri[gun_no(T)] = ozk
    gunler = sorted(egri)
    if not gunler:
        return None
    vals = [egri[g] for g in gunler]
    getiriler = [vals[0] / SERMAYE - 1] + [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))]
    tepe, mdd = SERMAYE, 0.0
    for v in vals:
        tepe = max(tepe, v)
        mdd = min(mdd, v / tepe - 1)
    poz = sum(1 for r in getiriler if r > 1e-9)
    neg = sum(1 for r in getiriler if r < -1e-9)
    return {"toplam_yuzde": round((vals[-1] / SERMAYE - 1) * 100, 2), "gun": len(gunler),
            "kazancli_gun_yuzde": round(poz / max(1, poz + neg) * 100, 1),
            "gunluk_ort_yuzde": round(sum(getiriler) / len(getiriler) * 100, 3),
            "max_dusus": round(mdd * 100, 2), "islem": adet, "islem_gun": round(adet / len(gunler), 2)}


def main():
    os.makedirs(CIKTI, exist_ok=True)
    klasor = "/tmp/lab_veri"
    os.makedirs(klasor, exist_ok=True)
    ev = evren_olustur(klasor, 2000, 0, log=print)
    syms = ev["hisseler"]
    vy = VeriYoneticisi(os.path.join(klasor, "onbellek"), "yahoo", log=print, isci=8)
    t0 = time.time()
    vy.guncelle(syms + ["XU100"], tam=True)
    print("veri: %d hisse, %.0f sn" % (len(syms), time.time() - t0), flush=True)
    simdi = time.time()
    tum = {s: vy.seriler(s, simdi) for s in syms if s in vy.ham}
    tum = {s: d for s, d in tum.items() if d and "1d" in d and len(d["1d"]) > 60 and s not in Konsey.FONLAR}
    sira = likidite_sirasi(tum)
    endeks = vy.seriler("XU100", simdi)
    # 5 dk verisi yalnız son ~60 gün; o dönemin en likit 120 hissesiyle sınırla
    son5 = {s: d["5m"] for s, d in tum.items() if "5m" in d and len(d["5m"]) > 500}
    ilk5 = min(s.ts[0] for s in son5.values())
    bir_saat = {s: d["1h"] for s, d in tum.items()}
    print("5 dk verisi %s'den itibaren, %d hisse" % (datetime.fromtimestamp(ilk5, TZ).strftime("%d.%m.%Y"), len(son5)), flush=True)
    U = datetime(2024, 9, 2, tzinfo=TZ).timestamp()
    Y = datetime(2025, 9, 1, tzinfo=TZ).timestamp()
    K5 = ilk5 + 86400 * 3
    stratejiler = {
        "Günlük RSI2 dönüş (al)": lambda: g_rsi2(tum, sira, endeks),
        "Günlük RSI2 dönüş (al + açığa sat)": lambda: g_rsi2(tum, sira, endeks, kisa=True),
        "1 saatlik RSI2 dönüş (al)": lambda: g_s_rsi2(bir_saat, sira, endeks),
        "Gece tutma: günün kaybedenleri": lambda: g_gece(tum, sira, endeks, "kaybeden"),
        "Gece tutma: günün kazananları": lambda: g_gece(tum, sira, endeks, "kazanan"),
        "Gece tutma: kazananlar (+%2..+%7)": lambda: g_gece(tum, sira, endeks, "kazanan", alt=0.02, ust=0.07),
        "Açılış aralığı kırılımı (gün içi)": lambda: g_orb(son5, sira, endeks["5m"]),
        "Açılış aralığı kırılımı (yalnız al)": lambda: g_orb(son5, sira, endeks["5m"], kisa=False),
        "Gün içi momentum 11:00 (al/açığa sat)": lambda: g_gun_ici_momentum(son5, sira, endeks["5m"]),
        "Gün içi momentum 11:00 (yalnız al)": lambda: g_gun_ici_momentum(son5, sira, endeks["5m"], kisa=False),
        "Gün içi VWAP'a dönüş": lambda: g_vwap(son5, sira, endeks["5m"]),
    }
    for sym in ("THYAO", "GARAN"):
        d = tum.get(sym)
        if d:
            s1 = d["1d"]
            print("TANI", sym, "son 4 günlük bar:", [(datetime.fromtimestamp(s1.ts[i], TZ).strftime("%d.%m %H:%M"), s1.o[i], s1.h[i], s1.l[i], s1.c[i]) for i in range(len(s1) - 4, len(s1))])
            s5 = d.get("5m")
            if s5 is not None:
                print("TANI", sym, "son 5dk barları:", [(datetime.fromtimestamp(s5.ts[i], TZ).strftime("%d.%m %H:%M"), s5.o[i], s5.c[i]) for i in range(len(s5) - 3, len(s5))])
                print("TANI", sym, "ilk 5dk barları (son gün):", [(datetime.fromtimestamp(s5.ts[i], TZ).strftime("%d.%m %H:%M"), s5.o[i], s5.c[i]) for i in range(len(s5)) if gun_no(s5.ts[i]) == gun_no(s5.ts[-1])][:3])
    sonuc = []
    for ad, f in stratejiler.items():
        t = time.time()
        isl = f()
        r = {"ad": ad, "islem_sayisi": len(isl),
             "islem_ort_yuzde": round(sum((x[3] / x[1] - 1) * x[4] for x in isl) / max(1, len(isl)) * 100, 3),
             "islem_kazanan_yuzde": round(sum(1 for x in isl if (x[3] / x[1] - 1) * x[4] > 0.004) / max(1, len(isl)) * 100, 1)}
        gun_ici = ad.startswith("Gün içi") or ad.startswith("Açılış")
        for pad, bas in (("son_60_gun", K5), ("eylul_2025", Y), ("eylul_2024", U)):
            r[pad] = simule(isl, bas=bas) if (pad == "son_60_gun" or not gun_ici) else None
        sonuc.append(r)
        print(ad, "%.0f sn" % (time.time() - t), json.dumps(r, ensure_ascii=False), flush=True)
    # BIST100 karşılaştırma
    e1 = endeks["1d"]
    def bh(bas):
        i = bisect_left(list(e1.ts), bas)
        return round((e1.c[-1] / e1.o[i] - 1) * 100, 2) if i < len(e1) else None
    bist = {"son_60_gun": bh(K5), "eylul_2025": bh(Y), "eylul_2024": bh(U)}
    json.dump({"tarih": time.strftime("%Y-%m-%d %H:%M"), "bist100": bist, "sonuc": sonuc},
              open(os.path.join(CIKTI, "lab.json"), "w"), ensure_ascii=False, indent=1)
    sat = ["# Strateji laboratuvarı (%s)" % time.strftime("%Y-%m-%d %H:%M"), "",
           "5.000 TL, en fazla 5 pozisyon, binde 2 komisyon (alış+satış) + kayma. BIST100 al-tut: %s" % bist, ""]
    for pad, baslik in (("son_60_gun", "Son ~60 iş günü (5 dk verisi olan dönem)"), ("eylul_2025", "Eylül 2025'ten bugüne"),
                        ("eylul_2024", "Eylül 2024'ten bugüne")):
        sat += ["## " + baslik, "", "| Strateji | Toplam % | Kazançlı gün % | Günlük ort. % | Maks düşüş % | İşlem/gün | İşlem başı brüt % |", "|---|---|---|---|---|---|---|"]
        for r in sorted([r for r in sonuc if r[pad]], key=lambda r: -r[pad]["toplam_yuzde"]):
            x = r[pad]
            sat.append("| %s | %s | %s | %s | %s | %s | %s |" % (r["ad"], x["toplam_yuzde"], x["kazancli_gun_yuzde"],
                                                          x["gunluk_ort_yuzde"], x["max_dusus"], x["islem_gun"], r["islem_ort_yuzde"]))
        sat.append("")
    open(os.path.join(CIKTI, "lab.md"), "w").write("\n".join(sat))
    print("\n".join(sat))


if __name__ == "__main__":
    main()
