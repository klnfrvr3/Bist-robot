# -*- coding: utf-8 -*-
"""Canlı modu gün içinde adım adım (15 dk gecikmeli 5 dk veriyle) çalıştırıp tek seferlik çalıştırmayla karşılaştırır.

Bulut robotu her döngüde yalnız o ana kadar yayımlanmış barları görür, durumunu JSON'a yazıp okur ve kaldığı
yerden devam eder. Sonuç, aynı veriyi tek seferde işlemekle aynı olmalı (geleceği görmeme + kalıcılık testi).
"""
import json
import os
import sys
from bisect import bisect_right
from datetime import date, datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sentetik  # noqa: E402
from robot import ayarlar as A  # noqa: E402
from robot.konsey import Konsey  # noqa: E402
from robot.veri import VeriYoneticisi, temizle, TZ  # noqa: E402

SEM = ["AAA", "BBB", "CCC", "DDD", "EEE"]
ayar = A.dogrula({"strateji": "konsey", "likidite_kaymasi": os.environ.get("LK", "1") == "1", "giris_esigi": 0.2,
                  "endeks_filtresi": False, "goreli_guc_filtresi": False})
ayar["hisseler"] = SEM
ham = {}
for i, s in enumerate(SEM + ["XU100"]):
    r5, r1 = sentetik.uret(s, date(2025, 3, 3), date(2026, 11, 24), tohum=40 + i, endeks=(s == "XU100"),
                           fiyat0=60 + 9 * i, drift_olcek=0.6)
    r5, r1 = temizle(r5), temizle(r1)
    ham[s] = {"5m": (r5, [r[0] for r in r5]), "1h": (r1, [r[0] for r in r1])}


def vy_an(simdi, gecikme=900):
    vy = VeriYoneticisi("/tmp/bist_canli_test", log=lambda *a: None)
    for s, d in ham.items():
        sat = {}
        for ar, (rows, ts) in d.items():
            sat[ar] = rows[:bisect_right(ts, simdi - gecikme)]
        vy.ham_ata(s, sat)
    return vy


def seriler_al(vy, simdi):
    return {s: vy.seriler(s, simdi) for s in SEM}, vy.seriler("XU100", simdi)


bas = datetime(2026, 11, 18, 9, 0, tzinfo=TZ).timestamp()
son = datetime(2026, 11, 24, 21, 0, tzinfo=TZ).timestamp()

# A: tek sefer (gölgeler 60 gün önceden ısınır, gerçek portföy 'bas' anında başlar)
vy = vy_an(son, 0)
sr, en = seriler_al(vy, son)
kA = Konsey(ayar)
kA.hazirla(sr, en)
kA.son_T = bas - 60 * 86400
kA.islem_bas_T = bas
kA.calistir(T_son=bas)
d_bas = json.loads(json.dumps(kA.to_dict()))     # B aynı ısınmış durumdan başlasın
kA.calistir()

# B: seans içinde her 5 dakikada bir canlı adım; her adımda durum JSON'a yazılıp okunur
kB = Konsey.from_dict(d_bas, ayar)
t = bas
adim = ihlal = 0
while t <= son:
    d = datetime.fromtimestamp(t, TZ)
    dk = d.hour * 60 + d.minute
    if (d.weekday() < 5 and 9 * 60 + 40 <= dk <= 18 * 60 + 40) or (d.hour == 20 and d.minute == 0):
        vy = vy_an(t)
        sr, en = seriler_al(vy, t)
        kB = Konsey.from_dict(json.loads(json.dumps(kB.to_dict())), ayar)
        kB.hazirla(sr, en, son_bar=900)
        onceki = len(kB.portfoyler["konsey"].islemler)
        kB.calistir(T_son=kB.ortak_son_T())
        for x in kB.portfoyler["konsey"].islemler[onceki:]:
            if x["T"] > t - 900 + 1:   # veri gecikmesi nedeniyle işlem zamanı 'şimdi - 15 dk'dan sonra olamaz
                ihlal += 1
        adim += 1
    t += int(os.environ.get("ADIM_SN", "600"))

pA, pB = kA.portfoyler["konsey"], kB.portfoyler["konsey"]
fA, fB = pA.ozkaynak(), pB.ozkaynak()
print("tek sefer özk %.2f | canlı adım adım özk %.2f | adım %d | işlem A %d B %d | zaman ihlali %d" % (
    fA, fB, adim, len(pA.islemler), len(pB.islemler), ihlal))
farkli = []
for ad in kA.portfoyler:
    a, b = kA.portfoyler[ad], kB.portfoyler[ad]
    if abs(a.ozkaynak() - b.ozkaynak()) > 0.01 or len(a.islemler) != len(b.islemler):
        farkli.append("%s: %.2f/%d vs %.2f/%d" % (ad, a.ozkaynak(), len(a.islemler), b.ozkaynak(), len(b.islemler)))
print("gölge portföyler:", "hepsi eşit" if not farkli else farkli,
      {ad: len(p.islemler) for ad, p in kA.portfoyler.items()})
print("zaman dilimi ağırlıkları A:", {k: round(v, 3) for k, v in kA.tf_agirlik.items()})
print("zaman dilimi ağırlıkları B:", {k: round(v, 3) for k, v in kB.tf_agirlik.items()})
for x in pA.islemler[-6:]:
    print("  ", datetime.fromtimestamp(x["T"], TZ).strftime("%d.%m %H:%M"), x["yon"], x["sembol"], x["adet"], x["fiyat"], x["sebep"])
esit = abs(fA - fB) < 0.01 and len(pA.islemler) == len(pB.islemler) and not farkli
print("EŞİT" if esit else "FARKLI")
sys.exit(0 if esit and ihlal == 0 and len(pA.islemler) > 0 else 1)
