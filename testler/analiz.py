# -*- coding: utf-8 -*-
"""Gerçek BIST verisiyle zaman dilimi ve ayar karşılaştırması (GitHub Actions'ta çalışır).

Komisyon her alış ve satışta binde 2 (sabit), sermaye 5.000 TL. Her gün o günkü (geçmiş 20 gün hacmine
göre) en likit N hisse işlem görür: geleceği bilerek hisse seçme yanlılığı yoktur. Değerlendirme
25.11.2026 kapanışında biter; 26.11'den sonrası canlı robotun dönemi olduğu için teste girmez.

Pencereler:
  K: 5 dk verisinin olduğu son ~57 iş günü (8 Eylül - 25 Kasım 2026)
  U: Şubat 2024 - 25 Kasım 2026 (5 dk öncesi 1 saatlik barlarla)
  D: 1 dk verisinin olduğu son ~18 iş günü (30 Ekim - 25 Kasım 2026)
"""
import json
import multiprocessing as mp
import os
import sys
import time
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from robot import ayarlar as A  # noqa: E402
from robot.evren import evren_olustur  # noqa: E402
from robot.konsey import Konsey, TF_AD  # noqa: E402
from robot.motorlar import sinyal_hesapla  # noqa: E402
from robot.rapor import istatistik  # noqa: E402
from robot.veri import VeriYoneticisi, TZ, gun_no  # noqa: E402

CIKTI = os.path.join(KOK, "analiz_sonuc")
N = int(os.environ.get("ANALIZ_HISSE", "120"))
SERMAYE = 5000.0


def ts(y, m, d, sa=9, dk=0):
    return datetime(y, m, d, sa, dk, tzinfo=TZ).timestamp()


SON_T = ts(2026, 12, 18, 18, 10)   # canlı dönem dahil
PENCERE = {"H": ts(2026, 12, 14), "A": ts(2026, 12, 1), "K": ts(2026, 9, 8), "U": ts(2024, 2, 15), "D": ts(2026, 11, 10),
           "U2": ts(2024, 4, 15), "U3": ts(2024, 6, 17), "U4": ts(2024, 9, 16), "K2": ts(2026, 9, 22),
           "Y": ts(2025, 7, 1), "Y2": ts(2025, 9, 1)}
FONLAR = ["GLDTR", "OPTLR"]      # savunma varlıkları: altın katılım BYF, TLREF (gecelik faiz) BYF

ESKI_TF = {"15m": 0.15, "1h": 0.25, "2h": 0.25, "4h": 0.35}
ESKI_GUN = {"15m": 0.10, "1h": 0.20, "2h": 0.20, "4h": 0.30, "1d": 0.20}
SABIT = dict(tf_adaptif=False)
YAVAS = dict(tf_pencere_gun=60, tf_adaptif_pay=0.25)
KORUMASIZ = dict(korumalar=False, durgun_gun=0)
J = dict(zaman_dilimleri=ESKI_TF, **YAVAS)          # 2. turun en iyisi
SIKI = dict(J, endeks_siki=True)                  # 3. tur: sıkı endeks süzgeci
AYI = dict(SIKI, ayi_max_pozisyon=2)              # + düşüş piyasasında en fazla 2 hisse
SV = dict(AYI)                                    # canlı ayar: düşüşte boş nakit faiz fonuna (çıkışta %2 bant)
KS = dict(SV, aciga_satis=True)                   # + düşüşte BIST 50'de açığa satış (deneme)
CANLI = dict(AYI, savunma=False, aciga_satis=True, kisa_max_pozisyon=3, kisa_genis=False, gunluk_min_islem=1)
C3 = dict(CANLI, gunluk_min_saat=620, gunluk_min_islem=3)
GI = dict(C3, gun_ici=True)
S1 = dict(GI, atr_zaman_dilimi="1h", stop_atr_kat=1.5, iz_suren_atr_kat=2.0, basabas_atr_kat=0.75)
GK = dict(GI, gun_ici_kosul="kar")
YENI = dict(GK, atr_zaman_dilimi="1h", stop_atr_kat=1.5, iz_suren_atr_kat=2.0, basabas_atr_kat=0.75, gunluk_min_islem=0)
ESKI = dict(YENI, serbest_esik=0.0)
SETLER = {
    "Canli_S80": dict(YENI, serbest_esik=0.8),
    "S0": dict(ESKI),
    "S0_bekle1030": dict(ESKI, acilis_bekle=630),
    "S80_bekle1030": dict(YENI, serbest_esik=0.8, acilis_bekle=630),
    "S0_kisasiz": dict(ESKI, aciga_satis=False),
    "S0_4s_stop": dict(ESKI, atr_zaman_dilimi="4h", stop_atr_kat=2.0, iz_suren_atr_kat=3.0, basabas_atr_kat=1.5),
    "S0_4s_bekle": dict(ESKI, atr_zaman_dilimi="4h", stop_atr_kat=2.0, iz_suren_atr_kat=3.0, basabas_atr_kat=1.5, acilis_bekle=630),
    "S0_1s_genis_iz": dict(ESKI, iz_suren_atr_kat=3.0, basabas_atr_kat=1.5),
    "S0_genis_bekle": dict(ESKI, iz_suren_atr_kat=3.0, basabas_atr_kat=1.5, acilis_bekle=630),
    "S0_esik40_bekle": dict(ESKI, giris_esigi=0.4, acilis_bekle=630),
    "Coklu_gun": dict(ESKI, gun_ici=False, atr_zaman_dilimi="4h", stop_atr_kat=2.0, iz_suren_atr_kat=3.0, basabas_atr_kat=1.5),
}
ANA = list(SETLER)
ISLER = [(p, ad) for p in ("K", "D", "A", "H") for ad in ANA]

SERILER = None
ENDEKS = None
SIG = None
ENDEKS_SIG = None


def _yillik(p):
    yil = {}
    for k in sorted(p.gunler):
        g = p.gunler[k]
        y = k[:4]
        if y not in yil:
            yil[y] = {"bas": g["bas"], "son": g["son"], "zirve": g["bas"], "mdd": 0.0, "islem": 0, "komisyon": 0.0}
        r = yil[y]
        r["son"] = g["son"]
        r["zirve"] = max(r["zirve"], g["son"])
        r["mdd"] = min(r["mdd"], g["son"] / r["zirve"] - 1)
        r["islem"] += g["islem"]
        r["komisyon"] += g["komisyon"]
    return {y: {"getiri": round((r["son"] / r["bas"] - 1) * 100, 2), "mdd": round(r["mdd"] * 100, 2),
                "islem": r["islem"], "komisyon": round(r["komisyon"])} for y, r in yil.items()}


def _endeks(k):
    if not k.endeks_noktalar:
        return None, {}
    yil = {}
    for T, v in k.endeks_noktalar:
        y = time.strftime("%Y", time.gmtime(T + 10800))
        yil.setdefault(y, [v, v])
        yil[y][1] = v
    top = round((k.endeks_noktalar[-1][1] / SERMAYE - 1) * 100, 2)
    return top, {y: round((b / a - 1) * 100, 2) for y, (a, b) in yil.items()}


def _golge_ozet(p, bas):
    """Gölge portföyün yalnız [bas, SON] dönemindeki getirisi (ısınma dönemi hariç)."""
    g = {k: v for k, v in p.gunler.items() if ts(*map(int, k.split("-")), 9) >= bas}
    if not g:
        return None
    gunler = sorted(g)
    b, s = g[gunler[0]]["bas"], g[gunler[-1]]["son"]
    isl = [t for t in p.islemler if t["T"] >= bas]
    sat = [t for t in isl if "kz" in t]
    kaz = [t for t in sat if t["kz"] > 0]
    return {"getiri": round((s / b - 1) * 100, 2) if b else None, "islem": len(isl),
            "isabet": round(len(kaz) / len(sat) * 100, 1) if sat else None,
            "komisyon": round(sum(t["komisyon"] for t in isl))}


def _ayi_gunleri():
    """Robotun kuralıyla düşüş piyasası günleri: önceki günlük kapanış BIST100 günlük EMA50'nin altında."""
    s, e = ENDEKS["1d"], ENDEKS_SIG["1d"]["ema50"]
    gunler = [datetime.fromtimestamp(s.ts[i], TZ).strftime("%Y-%m-%d") for i in range(len(s))]
    out = set()
    for i in range(len(s) - 1):
        if e[i] == e[i] and s.c[i] < e[i]:
            out.add(gunler[i + 1])
    return out, {gunler[i]: s.c[i] for i in range(len(s))}


def _ayi_getiri(p, bas):
    """Yalnız düşüş piyasası günlerinde portföy ve BIST100 bileşik getirisi (gün sonu / önceki gün sonu)."""
    ayi, kap = _ayi_gunleri()
    gl = sorted(k for k in p.gunler if ts(*map(int, k.split("-")), 9) >= bas)
    r_p, r_e, n = 1.0, 1.0, 0
    for a, b in zip(gl, gl[1:]):
        if b not in ayi:
            continue
        pa, pb = p.gunler[a]["son"], p.gunler[b]["son"]
        if pa:
            r_p *= pb / pa
        if a in kap and b in kap and kap[a]:
            r_e *= kap[b] / kap[a]
        n += 1
    return {"gun": n, "getiri": round((r_p - 1) * 100, 2), "endeks": round((r_e - 1) * 100, 2)}


def calistir(is_):
    pencere, ad = is_
    bas = PENCERE[pencere]
    t0 = time.time()
    ayar = A.dogrula(dict(SETLER[ad], evren="liste", dinamik_evren=N, baslangic_sermayesi=SERMAYE))
    k = Konsey(ayar)
    k.hazirla(SERILER, ENDEKS, sinyaller=SIG, endeks_sinyal=ENDEKS_SIG)
    k.son_T = bas - 45 * 86400          # gölgeler 45 gün önceden ısınır
    k.islem_bas_T = bas
    k.calistir(T_son=SON_T)
    p = k.portfoyler["konsey"]
    st = istatistik(p)
    out = {"pencere": pencere, "ad": ad, "fark": SETLER[ad], "sure": round(time.time() - t0),
           "ist": {x: st[x] for x in ("toplam_yuzde", "yillik_getiri", "max_dusus", "sharpe", "isabet", "kar_faktoru",
                                      "islem", "komisyon", "gun_sayisi")},
           "yillik": _yillik(p), "tf_agirlik": {tf: round(w, 3) for tf, w in k.tf_agirlik.items()},
           "golge": {}}
    for gad, gp in k.portfoyler.items():
        if gad != "konsey":
            out["golge"][gad] = _golge_ozet(gp, bas)
    sebep = {}
    for x in p.islemler:
        if "kz" in x:
            s = x["sebep"].split(" (")[0]
            sebep[s] = sebep.get(s, 0) + 1
    out["sebep"] = sebep
    gg = [g for k2, g in p.gunler.items() if ts(*map(int, k2.split("-")), 9) >= bas and g["islem"] > 0]
    out["gunler"] = {"islemli": len(gg), "kazanc": sum(1 for g in gg if g["son"] > g["bas"] + 0.01),
                     "zarar": sum(1 for g in gg if g["son"] < g["bas"] - 0.01),
                     "en_kotu": round(min([(g["son"] / g["bas"] - 1) * 100 for g in gg] or [0]), 2)}
    out["ayi"] = _ayi_getiri(p, bas)
    sv = [x for x in p.islemler if x.get("savunma")]
    out["savunma"] = {"islem": len(sv), "kz": round(sum(x.get("kz", 0) for x in sv if x["yon"] == "SAT")),
                      "komisyon": round(sum(x["komisyon"] for x in sv))}
    ks = [x for x in p.islemler if x.get("kisa")]
    kk = [x for x in ks if "kz" in x]
    out["kisa"] = {"islem": len(ks), "kz": round(sum(x["kz"] for x in kk)), "kazanan": sum(1 for x in kk if x["kz"] > 0),
                   "kapanan": len(kk), "odunc": round(sum(x.get("odunc", 0) for x in kk)),
                   "komisyon": round(sum(x["komisyon"] for x in ks))}
    out["endeks_toplam"], out["endeks_yillik"] = _endeks(k)
    print("bitti %s/%s %.0f sn: %+.2f%%" % (pencere, ad, time.time() - t0, st["toplam_yuzde"]), flush=True)
    return out


def _evren_birlesimi(seriler, bas, son, n):
    """[bas, son] içindeki her gün için (geçmiş 20 işlem günü TL hacmine göre) ilk n'e giren hisselerin
    birleşimi. Konsey'in kendi seçimiyle küçük farklar olabileceği için n'den biraz geniş tutulur."""
    tablo = {}
    for sym, d in seriler.items():
        s1 = d["1h"]
        g = {}
        for j in range(len(s1)):
            gg = gun_no(s1.ts[j])
            g[gg] = g.get(gg, 0.0) + s1.c[j] * s1.v[j]
        gunler = sorted(g)
        P = [0.0]
        for x in gunler:
            P.append(P[-1] + g[x])
        tablo[sym] = (gunler, P)
    tum_gunler = sorted({x for gl, _ in tablo.values() for x in gl if gun_no(bas) - 3 <= x <= gun_no(son)})
    birlesim = set()
    for gg in tum_gunler:
        sira = []
        for sym, (gl, P) in tablo.items():
            k = bisect_left(gl, gg)
            if k >= 5:
                a = max(0, k - 20)
                sira.append(((P[k] - P[a]) / (k - a), sym))
        sira.sort(reverse=True)
        birlesim.update(s for _, s in sira[:n + 40])
    return birlesim


def main():
    global SERILER, ENDEKS, SIG, ENDEKS_SIG
    os.makedirs(CIKTI, exist_ok=True)
    klasor = "/tmp/analiz_veri"
    os.makedirs(klasor, exist_ok=True)
    ev = evren_olustur(klasor, 2000, 0, log=print)
    syms = ev["hisseler"]
    vy = VeriYoneticisi(os.path.join(klasor, "onbellek"), "yahoo", log=print, isci=8)
    t0 = time.time()
    basarisiz = vy.guncelle(syms + ["XU100"], tam=True)
    print("veri (5dk+1s): %d hisse, %d başarısız, %.0f sn" % (len(syms), len(basarisiz), time.time() - t0), flush=True)
    simdi = time.time()
    tum = {s: vy.seriler(s, simdi) for s in syms if s in vy.ham}
    tum = {s: d for s, d in tum.items() if d and len(d["1h"]) > 50}
    birlesim = _evren_birlesimi(tum, PENCERE["U"], SON_T, N)
    print("dinamik evrene en az bir gün giren hisse: %d" % len(birlesim), flush=True)
    # 1 dk veri: son ~30 gün, yalnız D penceresinde evrene girebilecek hisseler
    bir_dk = sorted(_evren_birlesimi({s: tum[s] for s in birlesim}, PENCERE["D"], SON_T, N))
    t1 = time.time()
    if any(SETLER[a].get("taban_tf") == "1m" for _, a in ISLER):
        vy.guncelle(bir_dk, tam=True, araliklar=("1m",))
    print("veri (1dk): %d hisse, %.0f sn" % (len(bir_dk), time.time() - t1), flush=True)
    vy.guncelle(FONLAR, tam=True)
    SERILER = {s: vy.seriler(s, simdi) for s in birlesim if s not in FONLAR}
    for f in FONLAR:
        if f in vy.ham:
            d = vy.seriler(f, simdi)
            if d and "1h" in d and len(d["1h"]):
                SERILER[f] = d
                print("fon %s: 1s %d bar, ilk %s" % (f, len(d["1h"]), datetime.fromtimestamp(d["1h"].ts[0], TZ).strftime("%d.%m.%Y")), flush=True)
    ENDEKS = vy.seriler("XU100", simdi)
    t2 = time.time()
    SIG = {s: {tf: sinyal_hesapla(sr) for tf, sr in d.items()} for s, d in SERILER.items()}
    ENDEKS_SIG = {tf: sinyal_hesapla(ENDEKS[tf]) for tf in ("1h", "4h", "1d")}
    print("sinyaller: %.0f sn" % (time.time() - t2), flush=True)
    ornek = SERILER.get("THYAO") or next(iter(SERILER.values()))
    veri_ozet = {tf: [len(sr), datetime.fromtimestamp(sr.ts[0], TZ).strftime("%d.%m.%Y") if len(sr) else None]
                 for tf, sr in ornek.items()}
    print("THYAO veri:", veri_ozet, flush=True)

    isci = int(os.environ.get("ANALIZ_ISCI", "4"))
    with ProcessPoolExecutor(max_workers=isci, mp_context=mp.get_context("fork")) as ex:
        sonuclar = list(ex.map(calistir, ISLER))
    rapor = {"tarih": time.strftime("%Y-%m-%d %H:%M"), "hisse": len(SERILER), "bir_dk_hisse": len(bir_dk),
             "dinamik_evren": N, "sermaye": SERMAYE, "komisyon": "binde 2 (alış ve satış ayrı ayrı)",
             "son": "25.11.2026 18:10", "veri": veri_ozet, "basarisiz": basarisiz, "sonuclar": sonuclar}
    with open(os.path.join(CIKTI, "analiz.json"), "w", encoding="utf-8") as f:
        json.dump(rapor, f, ensure_ascii=False, indent=1)

    sat = ["# Gerçek BIST verisiyle zaman dilimi ve ayar karşılaştırması", "",
           "%s · %d hisse (her gün o günkü en likit %d) · sermaye %s TL · komisyon binde 2 · son gün 25.11.2026" % (
               rapor["tarih"], len(SERILER), N, int(SERMAYE)), ""]
    adlar = {"K": "5 dk verili dönem (8 Eyl - 25 Kas 2026)", "U": "Uzun dönem (15 Şub 2024 - 25 Kas 2026)",
             "D": "1 dk verili dönem (30 Eki - 25 Kas 2026)", "U2": "15 Nis 2024 - 25 Kas 2026",
             "U3": "17 Haz 2024 - 25 Kas 2026", "U4": "16 Eyl 2024 - 25 Kas 2026", "K2": "22 Eyl - 25 Kas 2026",
             "Y": "1 Tem 2025 - 25 Kas 2026 (faiz fonu verisi var)", "Y2": "1 Eyl 2025 - 25 Kas 2026"}
    import statistics as _st
    sat += ["## Ayar başına ortalama (farklı başlangıç tarihleri)", "",
            "| Ayar | Uzun: ort. getiri % | Uzun: en kötü % | Uzun: ort. maks. düşüş % | Uzun: ort. Sharpe | "
            "Y (2025-26): ort. % | K (Eyl-Kas 2026): ort. % | Uzun: düşüş günlerinde % | Y: düşüş günlerinde % |",
            "|---|---|---|---|---|---|---|---|---|"]
    for ad in dict.fromkeys(r["ad"] for r in sonuclar):
        u = [r for r in sonuclar if r["ad"] == ad and r["pencere"].startswith("U")]
        y_ = [r for r in sonuclar if r["ad"] == ad and r["pencere"].startswith("Y")]
        k_ = [r for r in sonuclar if r["ad"] == ad and r["pencere"].startswith("K")]
        if not u:
            continue
        ort = lambda rs, f: ("%.1f" % _st.mean(f(r) for r in rs)) if rs else "-"  # noqa: E731
        sat.append("| %s | %.1f | %.1f | %.1f | %.2f | %s | %s | %s | %s |" % (
            ad, _st.mean(r["ist"]["toplam_yuzde"] for r in u), min(r["ist"]["toplam_yuzde"] for r in u),
            _st.mean(r["ist"]["max_dusus"] for r in u), _st.mean((r["ist"]["sharpe"] or 0) for r in u),
            ort(y_, lambda r: r["ist"]["toplam_yuzde"]), ort(k_, lambda r: r["ist"]["toplam_yuzde"]),
            ort(u, lambda r: r["ayi"]["getiri"]), ort(y_, lambda r: r["ayi"]["getiri"])))
    r0 = next((r for r in sonuclar if r["pencere"] == "U"), None)
    if r0:
        sat.append("")
        sat.append("BIST100 düşüş günlerinde (U penceresi, %d gün): %s%%" % (r0["ayi"]["gun"], r0["ayi"]["endeks"]))
    sat.append("")
    for pen in ("U", "U2", "U3", "U4", "Y", "Y2", "K", "K2", "D"):
        rs = [r for r in sonuclar if r["pencere"] == pen]
        if not rs:
            continue
        sat += ["## " + adlar[pen], ""]
        yillar = sorted({y for r in rs for y in r["yillik"]}) if pen.startswith("U") else []
        sat.append("| Ayar | Toplam % | " + "".join("%s | " % y for y in yillar) +
                   "MaksDüş % | Sharpe | İsabet % | İşlem | Komisyon TL | Düşüş günlerinde % | Savunma işlem / K-Z TL | Açığa satış kapanan / kazanan / K-Z TL / ödünç TL |")
        sat.append("|---|---|" + "---|" * len(yillar) + "---|---|---|---|---|---|---|---|")
        e = rs[0]
        sat.append("| BIST100 al-tut | %s | " % e.get("endeks_toplam") + "".join("%s | " % e["endeks_yillik"].get(y, "") for y in yillar) +
                   " | | | | | %s (%d gün) | | |" % (e["ayi"]["endeks"], e["ayi"]["gun"]))
        for r in sorted(rs, key=lambda r: -(r["ist"]["toplam_yuzde"] or -999)):
            c = r["ist"]
            kz = r.get("kisa") or {}
            sat.append("| %s | %s | %s%s | %s | %s | %s | %s | %s | %s / %s | %s / %s / %s / %s |" % (
                r["ad"], c["toplam_yuzde"], "".join("%s | " % r["yillik"].get(y, {}).get("getiri", "") for y in yillar),
                c["max_dusus"], c["sharpe"], c["isabet"], c["islem"], c["komisyon"], r["ayi"]["getiri"],
                r["savunma"]["islem"], r["savunma"]["kz"], kz.get("kapanan", 0), kz.get("kazanan", 0), kz.get("kz", 0),
                kz.get("odunc", 0)))
        y = next((r for r in rs if r["ad"] == "S_canli"), None) if pen == "U" else None
        if y:
            sat += ["", "Tüm zaman dilimli ayardaki zaman dilimi gölge portföyleri (her biri tek başına, kendi ATR'siyle):", "",
                    "| Zaman dilimi | Getiri % | İşlem | İsabet % | Komisyon TL | Son ağırlık |", "|---|---|---|---|---|---|"]
            for tf, w in y["tf_agirlik"].items():
                g = y["golge"].get("tf_" + tf) or {}
                sat.append("| %s | %s | %s | %s | %s | %%%s |" % (TF_AD.get(tf, tf), g.get("getiri"), g.get("islem"),
                                                                  g.get("isabet"), g.get("komisyon"), round(w * 100, 1)))
            sat.append("")
            sat.append("Satış sebepleri: " + ", ".join("%s %d" % kv for kv in y["sebep"].items()))
        sat.append("")
    with open(os.path.join(CIKTI, "ozet.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(sat) + "\n")
    print("\n".join(sat))


if __name__ == "__main__":
    main()
