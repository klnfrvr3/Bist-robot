# -*- coding: utf-8 -*-
"""Seçici strateji: model paketi, canlı puan ve kararların uçtan uca denemesi (yapay veri; ağ gerekmez).

Kontroller: eğitim ve canlı özellikleri aynı; bugünün verisi gelmeden puan verilmez; en çok 5 hisse; nakit eksiye düşmez;
alınan gün satılmaz; tavana kilitli hisse alınmaz, tabana kilitli hisse satılmaz; olumsuz KAP haberi alımı engeller."""
import os
import sys
import time

import numpy as np

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
from robot import ayarlar as A  # noqa: E402
from robot import secici as Z  # noqa: E402
from robot.konsey import Konsey  # noqa: E402
from robot.rapor import panel_verisi  # noqa: E402
from robot.veri import tarih_str  # noqa: E402

rng = np.random.default_rng(3)
N, D = 90, 700
son_gun = 20805                       # 18 Aralık 2026 Cuma + ... (gün numarası)
gunler = [g for g in range(son_gun - 1200, son_gun + 1) if (g + 3) % 7 < 5][-D:]
satir = {}
for i in range(N + 1):
    ad = "XU100" if i == N else "H%03d" % i
    f = 20.0 + i
    r = []
    vol = 0.01 if i == N else rng.uniform(0.012, 0.045)
    for g in gunler:
        a = f * (1 + np.clip(rng.normal(0, vol / 3), -0.03, 0.03))
        c = f * (1 + np.clip(rng.normal(0.0004, vol), -0.095, 0.095))
        h, l = max(a, c) * (1 + abs(rng.normal(0, vol / 4))), min(a, c) * (1 - abs(rng.normal(0, vol / 4)))
        r.append((g * 86400 - 10800 + 34200, a, min(h, f * 1.0999), max(l, f * 0.9001), c, rng.uniform(1e6, 4e6)))
        f = c
    satir[ad] = r

hata = []


def kontrol(kosul, ad):
    print(("tamam " if kosul else "HATA  ") + ad)
    if not kosul:
        hata.append(ad)


t0 = time.time()
paket = Z.paket_kur(satir, log=lambda *a: None, tohumlar=(0,))
print("paket %.1f sn, son veri günü %d" % (time.time() - t0, paket["veri_gun"]))
kontrol(paket["veri_gun"] == gunler[-1], "son veri günü doğru")
gp, _ = Z.gece_puani(paket)
kontrol(len(gp) >= 80, "gece puanı var (%d hisse)" % len(gp))
gp2, _ = Z.gece_puani(paket, izinli=set(list(satir)[:70]))
kontrol(set(gp2) <= set(list(satir)[:70]) and "H080" not in gp2, "izinli olmayan hisse puanlanmaz")

# hacim / hareket tercihi: ağırlık 0 iken sıralama aynı; verilince ilk sıradakiler daha hareketli ve daha hacimli
ort = lambda g, a: np.mean([x["oz"][a] if a in x["oz"] else x[a] for x in g.values() if x["neden"] is None and x["sira"] <= 15])
gh, _ = Z.gece_puani(paket, hareket=1.0)
gv, _ = Z.gece_puani(paket, hacim=1.0)
kontrol(ort(gh, "v20") > ort(gp, "v20"), "hareket ağırlığı oynak hisseleri öne alır")
kontrol(ort(gv, "adv") > ort(gp, "adv"), "hacim ağırlığı çok işlem gören hisseleri öne alır")
kontrol(Z.gece_puani(paket, hareket=0.0, hacim=0.0)[0] == gp, "ağırlık 0 iken puan değişmez")
kontrol(sorted(x["sira"] for x in gh.values() if x["neden"] is None)[0] == 1, "tercihli sıralama 1'den başlar")

# eğitim özellikleri = canlı özellikleri: son tam günü 'canlı' gibi ver
P = Z.panel_kur(satir)
z = Z.ozet(P)
X = Z.birlestir({k: v[-1:] for k, v in z.items()}, P.O[-1:], P.H[-1:], P.L[-1:], P.C[-1:], P.TL[-1:])[0]
P2 = Z.panel_kur({s: r[:-1] for s, r in satir.items()}, bugun=gunler[-1])
z2 = Z.ozet(P2)
X2 = Z.birlestir({k: v[-1:] for k, v in z2.items()}, P.O[-1:], P.H[-1:], P.L[-1:], P.C[-1:], P.TL[-1:])[0]
kontrol(np.allclose(np.nan_to_num(X), np.nan_to_num(X2), rtol=1e-5), "eğitim ve canlı özellikleri aynı")


def fiyatlar(g, kayit):
    out = {}
    for s in kayit:
        pc, o, h, l, c, tl = kayit[s]
        out[s] = {"fiyat": c, "acilis": o, "yuksek": h, "dusuk": l, "degisim": round((c / pc - 1) * 100, 2), "hacim_tl": tl}
    return out


son = {s: r[-1][4] for s, r in satir.items()}
T0 = (gunler[-1] + 3) * 86400 - 10800          # pazartesi 00:00 (TR)
dun = {s: {"fiyat": r[-1][4], "acilis": r[-1][1], "yuksek": r[-1][2], "dusuk": r[-1][3], "hacim_tl": 1e8,
           "degisim": round((r[-1][4] / r[-2][4] - 1) * 100, 2)} for s, r in satir.items()}
kontrol(not Z.gun_basladi(paket, dun, T0 + 10 * 3600 + 900), "dünün fiyatlarıyla gün başlamış sayılmaz")

# bugün henüz işlem görmemiş hisse dünün değerleriyle gelir: işlem görmüş ya da bölünmüş sayılmamalı
bug = {s: dict(fiyat=x["fiyat"] * 1.01, acilis=x["fiyat"], yuksek=x["fiyat"] * 1.02, dusuk=x["fiyat"] * 0.99, degisim=1.0, hacim_tl=5e7) for s, x in dun.items()}
bekleyen = next(s for s, x in dun.items() if abs(x["degisim"]) > 2.5 and s != "XU100")
bug[bekleyen] = dun[bekleyen]
pb, _ = Z.puanla(paket, bug, 700, xu=bug["XU100"]["fiyat"])
kontrol(Z.gun_basladi(paket, bug, T0 + 12 * 3600), "bugünün fiyatlarıyla gün başlamış sayılır")
kontrol(pb[bekleyen]["neden"] == "durgun" and abs(pb[bekleyen]["oz"]["ret"]) < 1e-6, "bugün işlem görmeyen hisse dünün hareketiyle puanlanmaz")

ayar = A.dogrula({"strateji": "secici", "secici_cikis_sira": 30, "secici_hedef_yuzde": 60, "secici_adet": 5,
                  "secici_pay_orta": 0.8, "secici_pay_dip": 0.5, "secici_cikis_ayni_gun": 0, "secici_sabir_dk": 10, "secici_kisa": False,
                  "secici_stop_yuzde": 15, "secici_iz_yuzde": 0, "secici_yon_kapisi": False, "secici_max_gun": 0, "secici_kisa_stop_yuzde": 8, "secici_kisa_cikis": 25})
k = Konsey(ayar)
p = k.portfoyler["konsey"]
p.likidite = {}
alis_gunu, en_cok, ayni_gun, eksi = {}, 0, 0, 0
kayit = {}
tarihler = []
for gun in range(12):                         # 12 işlem günü boyunca dakika dakika değil, 40 adımda oynat
    tb = T0 + (gun + 2 * (gun // 5)) * 86400
    tarihler.append(tb)
    kayit = {s: [son[s], son[s] * (1 + rng.normal(0, 0.005)), 0, 0, 0, 0.0] for s in son}
    for s, x in kayit.items():
        x[2] = x[3] = x[4] = x[1]
    for adim in range(40):
        dk = 602 + adim * 12
        T = tb + dk * 60
        for s, x in kayit.items():
            x[4] = float(np.clip(x[4] * (1 + rng.normal(0, 0.004)), x[0] * 0.9, x[0] * 1.1))
            x[2], x[3], x[5] = max(x[2], x[4]), min(x[3], x[4]), x[5] + 2e6
        f = fiyatlar(gun, kayit)
        kilitli_tavan = "H00%d" % (gun % 10)
        x = kayit[kilitli_tavan]
        f[kilitli_tavan] = dict(f[kilitli_tavan], fiyat=x[0] * 1.0995, yuksek=x[0] * 1.0995, degisim=9.95)
        kontrol(True, "") if False else None
        if not Z.gun_basladi(paket, f, T):
            hata.append("gün başlamadı sayıldı")
            break
        puan, piy = Z.puanla(paket, f, dk, xu=f["XU100"]["fiyat"])
        if puan[kilitli_tavan]["neden"] != "tavan":
            hata.append("tavandaki hisse işaretlenmedi")
        k.secici_puan, k.secici_piyasa, k.secici_T = puan, piy, T
        p.gun_kontrol(T)
        onceki = {s: ps["T"] for s, ps in p.poz.items()}
        Z.karar(p, puan, piy, T, ayar, tarih_str, satis=adim >= 5, alis=5 <= adim <= 38, kap={"H050": -1.0})
        if kilitli_tavan in p.bekleyen and p.bekleyen[kilitli_tavan]["yon"] == "AL":
            hata.append("tavandaki hisseye alış emri")
        if "H050" in p.bekleyen and p.bekleyen["H050"]["yon"] == "AL":
            hata.append("olumsuz KAP haberli hisseye alış emri")
        for s in sorted(p.bekleyen, key=lambda q: p.bekleyen[q]["yon"] != "SAT"):
            e = p.bekleyen.pop(s)
            if e["yon"] == "AL":
                p._al_gerceklestir(s, e, f[s]["fiyat"], T, None)
            else:
                if tarih_str(onceki.get(s, 0)) == tarih_str(T):
                    ayni_gun += 1
                p._sat_gerceklestir(s, f[s]["fiyat"], T, e["sebep"])
        for s in p.poz:
            p.son_fiyat[s] = f[s]["fiyat"]
        en_cok = max(en_cok, len(p.poz))
        eksi += p.nakit < -1e-6
        p.gun_guncelle()
        p.nokta(T)
    # gece: bugünün barını ekle, paketi (modeli yeniden eğitmeden) tazele
    g = int((tb + 10800) // 86400)
    for s, x in kayit.items():
        satir[s].append((g * 86400 - 10800 + 34200, x[1], x[2], x[3], x[4], x[5] / x[4]))
        son[s] = x[4]
    M = paket["M"]
    eg = Z.egit
    Z.egit = lambda *a, **q: M
    paket = Z.paket_kur(satir, log=lambda *a: None, tohumlar=(0,))
    Z.egit = eg

al = [t for t in p.islemler if t["yon"] == "AL"]
sat = [t for t in p.islemler if t["yon"] == "SAT"]
print("alış %d, satış %d, açık %d, özkaynak %.2f, nakit %.2f, piyasa %s" % (len(al), len(sat), len(p.poz), p.ozkaynak(), p.nakit, k.secici_piyasa))
kontrol(len(al) >= 5 and len(sat) >= 1, "alış ve satış yapıldı")
kontrol(1 <= en_cok <= 5, "en çok 5 hisse (görülen %d)" % en_cok)
kontrol(ayni_gun == 0, "alınan gün satış yok")
kontrol(eksi == 0, "nakit eksiye düşmedi")
top = p.sermaye + sum(t.get("kz", 0) for t in p.islemler) + sum(p.acik_kz(s) + p.komisyon(ps["adet"] * p.son_fiyat[s]) for s, ps in p.poz.items())
kontrol(abs(top - p.ozkaynak()) < 0.5, "muhasebe tutuyor (%.2f / %.2f)" % (top, p.ozkaynak()))
pv = panel_verisi(k, ayar, "canli")
kontrol(pv["secici"] and len(pv["sinyaller"]) >= 80 and all(x["gerekce"]["tur"] == "secici" for x in pv["pozisyonlar"]), "panel verisi")
k2 = Konsey.from_dict(__import__("json").loads(__import__("json").dumps(k.to_dict())), ayar)
kontrol(k2.secici_puan == k.secici_puan and k2.portfoyler["konsey"].ozkaynak() == p.ozkaynak(), "kaydet / geri yükle")

# 5 hisseden tek hisseye geçiş: en iyi aday eldeyse üstüne eklenir, değilse hepsi satılıp o alınır; paranın tamamı tek hissede
for durum in ("eldeki en iyi", "başka hisse en iyi", "biri tabanda kilitli"):
    kt = Konsey.from_dict(__import__("json").loads(__import__("json").dumps(k.to_dict())), A.dogrula(dict(ayar, secici_adet=1, secici_pay_orta=1.0, secici_pay_dip=1.0)))
    q = kt.portfoyler["konsey"]
    q.likidite = {}
    ay1, T1 = kt.ayar, tarihler[-1] + (12 * 60 + 5) * 60
    pu = {s: dict(x) for s, x in kt.secici_puan.items()}
    elde = sorted(q.poz)
    sirali = [s for s in sorted(pu, key=lambda s: pu[s]["sira"]) if pu[s]["neden"] is None and s not in elde]
    bir = elde[0] if durum != "başka hisse en iyi" else sirali[0]
    for s in pu:                                  # sıralamayı elle kur: bir -> 1, ötekiler 2..n
        pu[s]["neden"] = None if s in elde or s == bir else pu[s]["neden"]
    for i, s in enumerate([bir] + [s for s in sorted(pu, key=lambda s: pu[s]["sira"]) if s != bir and pu[s]["neden"] is None]):
        pu[s]["sira"] = i + 1
    oz0, kilit_s = q.ozkaynak(), elde[-1] if durum == "biri tabanda kilitli" else None
    for tur in range(3):
        Z.karar(q, pu, kt.secici_piyasa, T1 + 60 * tur, ay1, tarih_str, satis=False, alis=True)
        for s in sorted(q.bekleyen, key=lambda z: q.bekleyen[z]["yon"] != "SAT"):
            e = q.bekleyen[s]
            if s == kilit_s and tur < 2:
                continue
            q.bekleyen.pop(s)
            if e["yon"] == "AL":
                q._al_gerceklestir(s, e, pu[s]["fiyat"], T1 + 60 * tur, None)
            else:
                q._sat_gerceklestir(s, pu[s]["fiyat"], T1 + 60 * tur, e["sebep"])
    Z.karar(q, pu, kt.secici_piyasa, T1 + 300, ay1, tarih_str, satis=False, alis=True)      # kilit açıldıysa kalan para eklenir
    for s in list(q.bekleyen):
        e = q.bekleyen.pop(s)
        q._al_gerceklestir(s, e, pu[s]["fiyat"], T1 + 300, None)
    oran = q.poz[bir]["adet"] * pu[bir]["fiyat"] / q.ozkaynak() if bir in q.poz else 0
    top = q.sermaye + sum(t.get("kz", 0) for t in q.islemler) + sum(q.acik_kz(s) + q.komisyon(x["adet"] * q.son_fiyat.get(s, x["giris"])) for s, x in q.poz.items())
    kontrol(list(q.poz) == [bir] and oran > 0.95 and q.nakit >= 0, "tek hisseye geçiş (%s): %%%.0f yatırıldı" % (durum, oran * 100))
    kontrol(abs(top - q.ozkaynak()) < 0.6 and q.ozkaynak() > oz0 * 0.97, "geçişte muhasebe tutuyor (%.2f -> %.2f)" % (oz0, q.ozkaynak()))
    ps1 = q.poz[bir]
    kontrol(abs(ps1["stop"] - ps1["giris"] * 0.85) < 1e-6 and ps1["gerekce"]["tur"] == "secici", "stop yeni ortalama maliyetten")
    n1 = Z.karar(q, pu, kt.secici_piyasa, T1 + 600, ay1, tarih_str, satis=True, alis=True)
    kontrol(n1 == 0, "geçişten sonra yeni emir yok")
    for s in pu:
        pu[s]["sira"] = 1 + (pu[s]["sira"] + 40) % 80
    n2 = Z.karar(q, pu, kt.secici_piyasa, T1 + 86400, ay1, tarih_str)
    kontrol(n2 == 0, "sırası yeni düşen hisse hemen satılmaz")
    n2 = sum(Z.karar(q, pu, kt.secici_piyasa, T1 + 86400 + 60 * d, ay1, tarih_str) for d in range(1, 11))
    kontrol(n2 == 2 and q.bekleyen[bir]["yon"] == "SAT" and sum(e["yon"] == "AL" for e in q.bekleyen.values()) == 1, "ertesi gün sırası düşünce satıp yenisini alır")

# sürekli satış denetimi (dusuk_mu)
aS = A.dogrula(dict(ayar, secici_cikis_sira=30, secici_cikis_ayni_gun=60, secici_sabir_dk=10))
T1 = tarihler[-1] + 11 * 3600
X = lambda sira, neden=None: {"sira": sira, "neden": neden}
bak = lambda ps, sirala, dk0=0, **q: [Z.dusuk_mu(ps, X(r), T1 + 60 * (dk0 + i), aS, tarih_str, **q) for i, r in enumerate(sirala)]
eski_ = {"T": T1 - 3 * 86400}
kontrol(bak(dict(eski_), [31] * 12) == [False] * 10 + [True] * 2, "sıra 10 dakika eşiğin altında kalınca satılır")
kontrol(not any(bak(dict(eski_), [31, 40, 35, 50, 29] * 6)), "eşiğin üstüne dönen hisse satılmaz (süre baştan)")
kontrol(bak(dict(eski_), [31], sabah=True) == [True] and bak(dict(eski_), [30], sabah=True) == [False], "sabah akşam puanıyla beklemeden")
ps_ = dict(eski_)
bak(ps_, [31] * 5)
kontrol(not any(bak(ps_, [31] * 9, dk0=40)), "denetim kesilirse süre yeniden başlar")
kontrol(not any(Z.dusuk_mu(dict(eski_, dusuk_T=T1 - 9e4, dusuk_son=T1 - 60), X(99, n), T1, aS, tarih_str) for n in ("tavan", "durgun")), "tavandaki ve işlem görmeyen hisse satılmaz")
yeni_ = {"T": T1 - 1800}
kontrol(not any(bak(dict(yeni_), [99] * 30)) and any(bak(dict(yeni_), [99] * 45)), "alındığı gün ilk bir saat satılmaz")
kontrol(not any(bak(dict(yeni_), [59] * 90)) and not any(bak(dict(yeni_), [99] * 90, sabah=True)), "alındığı gün eşik daha gevşek")
# sabah puanı: akşamın sırası + bugünün fiyatı ve engeli
ge = {"A": dict(p=0.9, sira=3, n=50, neden=None, b=1.0, oz={}, fiyat=10.0, adv=1e8), "B": dict(p=0.5, sira=25, n=50, neden="tavan", b=0.1, oz={}, fiyat=5.0, adv=1e8)}
ca = {"A": dict(ge["A"], sira=40, p=0.2, fiyat=10.9, neden="tavan"), "B": dict(ge["B"], sira=1, p=1.0, neden=None, fiyat=5.2), "C": dict(ge["A"], sira=2)}
sp = Z.sabah_puani(ge, ca)
kontrol(sp["A"]["sira"] == 3 and sp["A"]["fiyat"] == 10.9 and sp["A"]["neden"] == "tavan", "sabah: akşam sırası, bugünün fiyatı ve engeli")
kontrol(sp["B"]["neden"] == "tavan" and sp["B"]["fiyat"] == 5.2 and sp["C"]["neden"] == "durgun", "sabah: akşam tavanda olan ya da akşam puanı olmayan alınmaz")

# tek hisse tabana kilitlenirse: satış emri bekler, parası gelmeden yerine hisse alınmaz; kilit açılınca aynı dakikada döner
kt = Konsey.from_dict(__import__("json").loads(__import__("json").dumps(k.to_dict())), A.dogrula(dict(aS, secici_adet=1, secici_pay_orta=1.0, secici_pay_dip=1.0)))
q = kt.portfoyler["konsey"]
q.likidite = {}
pu = {s: dict(x) for s, x in kt.secici_puan.items()}
tek = sorted(q.poz)[0]
for s in list(q.poz):
    if s != tek:
        q._sat_gerceklestir(s, pu[s]["fiyat"], T1, "deneme")
pu[tek].update(sira=80, neden="taban")
T2 = T1 + 86400
for d in range(12):
    Z.karar(q, pu, kt.secici_piyasa, T2 + 60 * d, kt.ayar, tarih_str)
kontrol(q.bekleyen.get(tek, {}).get("yon") == "SAT" and len(q.bekleyen) == 1, "taban kilidinde yalnız satış emri bekler")
pu[tek]["neden"] = None
Z.karar(q, pu, kt.secici_piyasa, T2 + 780, kt.ayar, tarih_str)
kontrol(sorted(e["yon"] for e in q.bekleyen.values()) == ["AL", "SAT"], "kilit açılınca yenisi için alış emri verilir")

# BIST düşüşte: alım satılır, en likitlerden en zayıfı açığa satılır; düşüş bitince geri alınıp alıma dönülür
def kisa_kur():
    kt = Konsey.from_dict(__import__("json").loads(__import__("json").dumps(k.to_dict())), A.dogrula(dict(aS, secici_adet=1, secici_kisa=True, secici_pay_orta=1.0, secici_pay_dip=1.0)))
    q = kt.portfoyler["konsey"]
    q.likidite = {}
    pu = {s: dict(x, neden=None if x["neden"] == "tavan" else x["neden"]) for s, x in kt.secici_puan.items()}
    for s in sorted(q.poz)[1:]:
        q._sat_gerceklestir(s, pu[s]["fiyat"], T1, "deneme")
    return kt, q, pu


def doldur_(q, pu, T):
    for s in sorted(q.bekleyen, key=lambda z: q.bekleyen[z]["yon"] != "SAT"):
        e = q.bekleyen.pop(s)
        {"AL": q._al_gerceklestir, "AC": q._ac_gerceklestir}[e["yon"]](s, e, pu[s]["fiyat"], T, None) if e["yon"] != "SAT" else q._sat_gerceklestir(s, pu[s]["fiyat"], T, e["sebep"])


ks = sorted((x["ksira"], s) for s, x in gp.items() if x["ksira"])
kontrol([i for i, _ in ks] == list(range(1, len(ks) + 1)) and len(ks) == 50, "açığa satış sırası: 50 hisse, 1'den başlar")
kontrol(np.mean([gp[s]["b"] for _, s in ks[:10]]) < np.mean([gp[s]["b"] for _, s in ks[-10:]]), "ilk sıradakiler modelin en zayıf bulduğu")
gl, _ = Z.gece_puani(paket, kisa_liste=set(list(satir)[:20]))
kontrol({s for s, x in gl.items() if x["ksira"]} <= set(list(satir)[:20]) and any(x["ksira"] == 1 for x in gl.values()), "yalnız listedeki hisseler açığa satılır")
kt, q, pu = kisa_kur()
T3, dp = T1 + 86400, {"gen50": 0.2, "dusus": True}
oz0 = q.ozkaynak()
Z.karar(q, pu, dp, T3, kt.ayar, tarih_str)
kontrol(sorted(e["yon"] for e in q.bekleyen.values()) == ["AC", "SAT"], "BIST düşüşte: alım satılır, açığa satış emri verilir")
doldur_(q, pu, T3)
kz_, pk = next(iter(q.poz.items()))
kontrol(len(q.poz) == 1 and pk.get("kisa") and pu[kz_]["ksira"] <= 10 and q.nakit >= -1e-6 and pk["adet"] * pk["giris"] > oz0 * 0.9, "paranın tamamıyla tek açığa satış")
kontrol(abs(pk["stop"] / pk["giris"] - 1.08) < 1e-9 and q.hedef_fiyat(pk) < pk["giris"], "açığa satışta stop yukarıda, hedef aşağıda")
q.son_fiyat[kz_] = pk["giris"] * 0.95
kontrol(q.ozkaynak() > oz0 * 1.03, "fiyat düşünce kazanır")
q.son_fiyat[kz_] = pk["giris"]
kontrol(Z.karar(q, pu, dp, T3 + 60, kt.ayar, tarih_str) == 0, "zayıf kaldıkça beklenir")
kontrol(Z.karar(q, pu, {"dusus": None}, T3 + 120, kt.ayar, tarih_str) == 0 and kz_ in q.poz, "endeksin hali bilinmiyorsa pozisyon korunur")
q3 = __import__("copy").deepcopy(q)
pu2 = {s: dict(x) for s, x in pu.items()}
pu2[kz_]["ksira"] = None
n_ = [Z.karar(q3, pu2, dp, T3 + 86400 + 60 * i, kt.ayar, tarih_str) for i in range(11)]
kontrol(sum(n_[:10]) == 0 and n_[10] == 2, "zayıflığı geçen hisse 10 dakika sonra geri alınır, sıradaki açığa satılır")
q3 = __import__("copy").deepcopy(q)
Z.karar(q3, pu, dp, T3 + 60, dict(kt.ayar), tarih_str, kisa_serbest=False)
kontrol(q3.bekleyen[kz_]["yon"] == "SAT", "açığa satış yasağı gelirse geri alınır")
for i in range(3):
    Z.karar(q, pu, {"gen50": 0.6, "dusus": False}, T3 + 86400 + 60 * i, kt.ayar, tarih_str)
    doldur_(q, pu, T3 + 86400 + 60 * i)
kontrol(len(q.poz) == 1 and not next(iter(q.poz.values())).get("kisa"), "düşüş bitince geri alınıp alıma dönülür")
kz_top = q.sermaye + sum(t.get("kz", 0) for t in q.islemler) + sum(q.acik_kz(s) + q.komisyon(x["adet"] * q.son_fiyat.get(s, x["giris"])) for s, x in q.poz.items())
kontrol(abs(kz_top - q.ozkaynak()) < 0.6, "açığa satışta muhasebe tutuyor (%.2f / %.2f)" % (kz_top, q.ozkaynak()))
kt.secici_piyasa = dict(dp, sabah=False)
kontrol(any("AÇIĞA SATIŞ adayı" in x["karar"] for x in panel_verisi(kt, kt.ayar, "canli")["sinyaller"]) == kt.kisa_serbest(time.time()), "panelde açığa satış adayları")

# önce BIST'in yönü, sonra alım; stop olan gün yeniden alım yok; kâr koruma
kt, q, pu = kisa_kur()
ay = dict(kt.ayar, secici_kisa=False, secici_yon_kapisi=True, secici_stop_yuzde=7.0, secici_iz_yuzde=10.0, secici_iz_bas_yuzde=15.0, secici_hedef_yuzde=0.0)
q.ayar = ay
for s in list(q.poz):
    q._sat_gerceklestir(s, pu[s]["fiyat"], T1, "deneme")
T4 = T1 + 86400
kontrol(Z.karar(q, pu, {"xr1": -0.004}, T4, ay, tarih_str) == 0 and Z.karar(q, pu, {}, T4, ay, tarih_str) == 0, "BIST ekside ya da okunamıyorsa alım yok")
kontrol(Z.karar(q, pu, {"xr1": 0.004}, T4 + 60, ay, tarih_str) == 1, "BIST artıdayken tek hisse alınır")
doldur_(q, pu, T4 + 60)
al_, pa = next(iter(q.poz.items()))
g_ = pa["giris"]
kontrol(abs(pa["stop"] / g_ - 0.93) < 1e-9 and q.hedef_fiyat(pa) is None, "stop %7, sabit hedef yok")
q.iz_guncelle(pa, g_ * 1.14)
kontrol(abs(pa["stop"] / g_ - 0.93) < 1e-9, "kâr %15'i geçmeden stop kaymaz")
q.iz_guncelle(pa, g_ * 1.30)
q.iz_guncelle(pa, g_ * 1.20)
kontrol(abs(pa["stop"] / g_ - 1.17) < 1e-9, "zirveden %10 aşağıda kâr koruma, geri inmez")
q.bar_isle(al_, g_ * 1.18, g_ * 1.18, g_ * 1.15, g_ * 1.16, T4 + 900, None, T4 + 600, 0)
kontrol(al_ not in q.poz and q.islemler[-1]["sebep"].startswith("İz") and q.islemler[-1]["kz"] > 0, "yükseliş dönünce kârla satılır")
kontrol(Z.karar(q, pu, {"xr1": 0.01}, T4 + 1000, ay, tarih_str) == 0, "stop / kâr koruma çalışan gün yeniden alım yok")
kontrol(Z.karar(q, pu, {"xr1": 0.01}, T4 + 86400, ay, tarih_str) == 1, "ertesi gün yeniden alınır")

# kısa vade: BIST artıda -> alım, belirgin ekside -> açığa satış; en çok 2 işlem günü; 2 günde en az bir işlem
cuma = next(g for g in range(20800, 20808) if (g + 3) % 7 == 4) * 86400
kontrol(Z.is_gunu_farki(cuma, cuma + 3600) == 0 and Z.is_gunu_farki(cuma, cuma + 3 * 86400) == 1, "cuma -> pazartesi 1 işlem günü")
ay = dict(kt.ayar, secici_max_gun=2, secici_ters=False, secici_kisa=True, secici_kisa_yon=0.5, secici_stop_yuzde=7.0, secici_kisa_stop_yuzde=7.0, secici_iz_yuzde=4.0, secici_iz_bas_yuzde=5.0, secici_cikis_sira=300, secici_cikis_ayni_gun=300, secici_her_gun=False, secici_gecis_sira=0, secici_kisa_gecis_sira=0, secici_sabir_dk=20)
kontrol([Z.yon_sec({"xr1": x}, ay) for x in (0.003, -0.002, -0.006, None)] == [1, 0, -1, 0], "yön: artı alım, az eksi bekle, çok eksi açığa sat")
kontrol(Z.yon_sec({"xr1": -0.002}, ay, zorunlu=True) == -1 and Z.yon_sec({"xr1": -0.02}, ay, kisa_serbest=False) == 0, "zorunlu işlem ve açığa satış yasağı")
ay2 = dict(ay, secici_yon_tahmin=True, secici_yon_esik=0.5)
kontrol([Z.yon_sec({"xr1": x, "yon2": e}, ay2) for x, e in ((0.003, 0.8), (-0.003, 0.8), (0.003, -0.9), (-0.02, 0.8), (-0.002, -0.2), (None, 0.8))] == [1, 0, -1, -1, 0, 0], "2 günlük tahmin + BIST'in şu anı yönü belirler")
kontrol([Z.yon_sec({"xr1": x, "yon2": e}, ay2, zorunlu=True) for x, e in ((-0.003, 0.8), (0.003, -0.2), (0.0, 0.8))] == [-1, -1, 1], "zorunlu işlem: BIST ya da tahmin kötüyse açığa satış")
kontrol([Z.yon_sec({"xr1": x, "yon2": 0.8}, ay2, kisa_serbest=False, zorunlu=True) for x in (-0.01, 0.01)] == [0, 1], "açığa satış yasakken BIST eksideyse alım da yok")
t0_, t1_ = Z.yon_tahmini(paket), Z.yon_tahmini(paket, paket["z"]["PC"][paket["adlar"].index("XU100")] * 1.01)
kontrol(t0_ is not None and t1_ is not None and Z.yon_tahmini(dict(paket, yon=None)) is None, "yön modeli pakette (%s / %s)" % (t0_, t1_))
pzt = next(g for g in range(int(T1 // 86400) + 3, int(T1 // 86400) + 12) if (g + 3) % 7 == 0) * 86400 - 10800
an = lambda gun, s, d=0: pzt + gun * 86400 + s * 3600 + d * 60


def bos_kur():
    _, q, pu = kisa_kur()
    q.ayar = ay
    for s in list(q.poz):
        q._sat_gerceklestir(s, pu[s]["fiyat"], an(-3, 12), "deneme")
    return q, pu


for x1_, yon_ in ((0.004, "AL"), (-0.01, "AC")):
    q, pu = bos_kur()
    Z.karar(q, pu, {"xr1": x1_}, an(0, 11), ay, tarih_str)
    kontrol([e["yon"] for e in q.bekleyen.values()] == [yon_], "BIST %+.1f%%: %s" % (x1_ * 100, yon_))
    doldur_(q, pu, an(0, 11))
    s_, w_ = next(iter(q.poz.items()))
    yk = -1 if yon_ == "AC" else 1
    kontrol(bool(w_.get("kisa")) == (yk < 0) and abs(w_["stop"] / w_["giris"] - (1 - yk * 0.07)) < 1e-9, "stop %7")
    pu[s_] = dict(pu[s_], neden=None)
    ters = {"xr1": -x1_}
    kontrol(all(Z.karar(q, pu, ters, an(g, s), ay, tarih_str) == 0 for g, s in ((0, 15), (0, 17.5), (1, 11), (1, 17))), "yön dönse de 2. gün kapanışa kadar elde tutulur")
    q9 = __import__("copy").deepcopy(q)
    kontrol(Z.karar(q, pu, ters, an(1, 17, 16), ay, tarih_str) == 1 and "Süre doldu" in q.bekleyen[s_]["sebep"], "2. gün 17:30'da kapatılır")
    doldur_(q, pu, an(1, 17, 16))
    kontrol(not q.poz and Z.karar(q, pu, {"xr1": 0.01}, an(1, 17, 20), ay, tarih_str) == 0 and Z.karar(q, pu, {"xr1": 0.01}, an(2, 10, 5), ay, tarih_str) == 1, "kapanıştan sonra girmez, ertesi sabah girer")
    kontrol(Z.karar(q9, pu, ters, an(2, 10, 5), ay, tarih_str) == 1, "kapanamamışsa (kilit) ertesi gün ilk fırsatta kapatılır")
    q9.iz_guncelle(q9.poz[s_], w_["giris"] * (1 + yk * 0.08))
    kontrol(abs(q9.poz[s_]["stop"] / w_["giris"] - (1 + yk * 0.08) * (1 - yk * 0.04)) < 1e-9, "kâr koruma iki yönde de çalışır")
q, pu = bos_kur()
hafif = {"xr1": -0.002}
kontrol(Z.karar(q, pu, hafif, an(-3, 13), ay, tarih_str) == 0 and Z.karar(q, pu, hafif, an(1, 10, 30), ay, tarih_str) == 0 and Z.karar(q, pu, hafif, an(1, 11, 5), ay, tarih_str) == 1, "bir gün boş geçtiyse ertesi gün mutlaka işlem")

# boş gün yok + daha iyi hisseye geçiş (alımda ilk 100, açığa satışta en zayıf 10 dışı; 20 dakika kesintisiz)
ay3 = dict(ay2, secici_her_gun=True, secici_gecis_sira=100, secici_kisa_gecis_sira=10)
for x_, e_, yon_, alan, kotu in ((0.0, 0.8, "AL", "sira", 150), (-0.002, 0.8, "AC", "ksira", 20)):
    q, pu = bos_kur()
    q.ayar = ay3
    pi_ = {"xr1": x_, "yon2": e_}
    kontrol(Z.karar(q, pu, pi_, an(0, 10, 30), ay3, tarih_str) == 0 and Z.karar(q, pu, pi_, an(0, 11, 1), ay3, tarih_str) == 1
            and [e["yon"] for e in q.bekleyen.values()] == [yon_], "boş gün yok: 11:15'te girer (%s)" % yon_)
    doldur_(q, pu, an(0, 11, 1))
    eski = next(iter(q.poz))
    pu[eski] = dict(pu[eski], neden=None, **{alan: kotu})
    kontrol(all(Z.karar(q, pu, pi_, an(1, 10, m), ay3, tarih_str) == 0 for m in (1, 10)), "geçiş için 20 dakika beklenir")
    kontrol(Z.karar(q, pu, pi_, an(1, 10, 22), ay3, tarih_str) == 1 and "geçiş" in q.bekleyen[eski]["sebep"], "sırası düşen hisse satılır")
    doldur_(q, pu, an(1, 10, 22))
    kontrol(Z.karar(q, pu, pi_, an(1, 10, 23), ay3, tarih_str) == 1, "beklemeden yenisine geçilir")
    doldur_(q, pu, an(1, 10, 23))
    yeni = next(iter(q.poz))
    kontrol(yeni != eski and bool(q.poz[yeni].get("kisa")) == (yon_ == "AC"), "yeni hisse elde: %s -> %s" % (eski, yeni))
    kontrol(Z.karar(q, pu, pi_, an(1, 17, 16), ay3, tarih_str) == 0 and Z.karar(q, pu, pi_, an(2, 17, 16), ay3, tarih_str) == 1, "2 günlük süre yeni hisseyle yeniden başlar")

# ters kural: alacağını açığa satar, açığa satacağını alır
ay4 = dict(ay3, secici_ters=True)
kontrol([Z.yon_karar({"xr1": x, "yon2": 0.8}, ay4) for x in (0.003, -0.01)] == [-1, 1] and Z.yon_karar({"xr1": 0.003, "yon2": 0.8}, ay4, kisa_serbest=False) == 0, "ters: yön çevrilir, yasakta beklenir")
for x_, yon_ in ((0.004, "AC"), (-0.01, "AL")):
    q, pu = bos_kur()
    q.ayar = ay4
    pi_ = {"xr1": x_, "yon2": 0.8}
    Z.karar(q, pu, pi_, an(0, 10, 5), ay4, tarih_str)
    (s_, e_), = q.bekleyen.items()
    aday = [s for s, x in pu.items() if x.get("ksira") and x["neden"] is None]
    beklenen = min(aday, key=lambda s: pu[s]["sira" if yon_ == "AC" else "ksira"])
    kontrol(e_["yon"] == yon_ and s_ == beklenen and "TERS" in e_["sebep"], "ters: BIST %+.1f%% -> %s %s" % (x_ * 100, yon_, s_))
    doldur_(q, pu, an(0, 10, 5))
    kontrol(all(Z.karar(q, pu, pi_, an(1, 10, m), ay4, tarih_str) == 0 for m in (1, 12, 24)), "ters: aynı hisse elde kalır")
    kontrol(Z.karar(q, pu, pi_, an(1, 17, 16), ay4, tarih_str) == 1, "ters: 2. gün kapanır")

# BIST 50 hariç: listedekiler ne alınır ne açığa satılır; liste okunamazsa yedek
import json as J_, tempfile as TF_, time as TM_  # noqa: E402
from robot import evren as EV, ayarlar as AY_  # noqa: E402
q, pu = bos_kur()
hepsi = sorted(s for s, x in pu.items() if x.get("ksira"))
en = {min(hepsi, key=lambda s: pu[s]["sira"]), min(hepsi, key=lambda s: pu[s]["ksira"])}
pu = {s: dict(x, neden="haric", ksira=None) if s in en else x for s, x in pu.items()}
for x_ in (0.004, -0.01):
    q, _ = bos_kur()
    q.ayar = ay4
    Z.karar(q, pu, {"xr1": x_, "yon2": 0.8}, an(0, 10, 5), ay4, tarih_str)
    kontrol(len(q.bekleyen) == 1 and not en & set(q.bekleyen), "BIST 50 hissesi seçilmez, sıradaki seçilir")
kl, gg = TF_.mkdtemp(), EV._get
EV._get = lambda *a: (_ for _ in ()).throw(OSError("ağ yok"))
b_ = EV.endeks_hisseleri(kl, 50, lambda m: None)
kontrol(not b_["canli"] and set(b_["hisseler"]) == set(AY_.BIST50_YEDEK), "BIST 50 okunamazsa yedek liste")
EV._get = lambda *a: J_.dumps({"data": [{"d": [s]} for s in ["THYAO", "GARAN", "AKBNK"] + ["X%02d" % i for i in range(47)]]})
kontrol(EV.endeks_hisseleri(kl, 50, lambda m: None)["canli"] and len(EV.endeks_hisseleri(kl, 50, lambda m: None)["hisseler"]) == 50, "BIST 50 canlı okunur")
EV._get = lambda *a: (_ for _ in ()).throw(OSError("ağ yok"))
kontrol(set(EV.endeks_hisseleri(kl, 30, lambda m: None)["hisseler"]) == set(AY_.BIST30_YEDEK), "BIST 30 listesi ayrı tutulur")
EV._get = gg

# stop: sabit, yukarı kaymaz; tabana kilitliyken satılmaz
s0 = next(iter(p.poz))
ps = p.poz[s0]
stop0, g0 = ps["stop"], ps["giris"]
T = tarihler[-1] + 3 * 86400
p.bar_isle(s0, g0 * 1.3, g0 * 1.31, g0 * 1.29, g0 * 1.3, T, g0 * 0.02, T - 300, 0)
kontrol(p.poz[s0]["stop"] == stop0, "stop fiyatla yukarı kaymıyor")
p.bar_isle(s0, g0 * 0.7, g0 * 0.7, g0 * 0.7, g0 * 0.7, T + 300, None, T, -1)
kontrol(s0 in p.poz, "tabana kilitliyken satış yok")
p.bar_isle(s0, g0 * 0.7, g0 * 0.72, g0 * 0.69, g0 * 0.7, T + 600, None, T + 300, 0)
kontrol(s0 not in p.poz, "kilit açılınca stop çalıştı")
print("HATALAR:", sorted(set(hata)) if hata else "yok")
print("TAMAM: seçici testi geçti" if not hata else "BAŞARISIZ")
sys.exit(1 if hata else 0)
