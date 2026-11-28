# -*- coding: utf-8 -*-
"""Gerçek Yahoo yanıt örneğiyle ayrıştırma, temizleme, kapanmış bar ve 2s/4s kova testleri."""
import json, os, sys
from datetime import datetime
KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
from robot import veri as V

ornek = json.load(open(os.path.join(os.path.dirname(__file__), "ornek_yahoo_thyao_1h.json")))
V._http_json = lambda url, zaman_asimi=25: ornek
rows, bol = V.yahoo_cek("THYAO", "1h", "2d")
assert len(rows) == 19, len(rows)
t = V.temizle(rows)
assert len(t) == 18, "18:00 anlık görüntü barı atılmalı: %d" % len(t)
f = lambda x: datetime.fromtimestamp(x, V.TZ).strftime("%d %H:%M")
print("ilk", f(t[0][0]), "son", f(t[-1][0]))

def tz(gun, sa, dk):
    return datetime(2026, 11, gun, sa, dk, tzinfo=V.TZ).timestamp()

# Seans içinde (24 Kasım 12:50): 12:30 barı oluşmakta -> kesilmeli
kesik = [r for r in t if r[0] <= tz(24, 12, 30)]
k = V.kapali_barlar(kesik, tz(24, 12, 50))
assert f(k[-1][0]) == "24 11:30", f(k[-1][0])
s1 = V.Seri.satirlardan("1h", k)
s2 = V.ust_zaman_dilimi(s1, 120, tz(24, 12, 50))
s4 = V.ust_zaman_dilimi(s1, 240, tz(24, 12, 50))
print("2s kovalar:", [(f(a), f(b)) for a, b in zip(s2.ts, s2.te)])
print("4s kovalar:", [(f(a), f(b)) for a, b in zip(s4.ts, s4.te)])
assert f(s2.te[-1]) == "24 11:30"          # 09:30+10:30 kovası tamam, 11:30 kovası eksik -> yok
assert f(s4.te[-1]) == "23 18:10"          # bugünün 4s kovası henüz bitmedi
# Seans sonrası: hepsi tamam
s1b = V.Seri.satirlardan("1h", V.kapali_barlar(t, tz(24, 21, 0)))
s2b = V.ust_zaman_dilimi(s1b, 120, tz(24, 21, 0))
s4b = V.ust_zaman_dilimi(s1b, 240, tz(24, 21, 0))
assert len(s2b) == 8 and len(s4b) == 4, (len(s2b), len(s4b))
assert f(s1b.te[-1]) == "24 18:10"
assert abs(s4b.c[-1] - 320.25) < 1e-9 and abs(s4b.o[2] - 321.5) < 1e-9
print("4s barları (açılış, yüksek, düşük, kapanış):", list(zip(s4b.o, s4b.h, s4b.l, s4b.c)))
print("TAMAM: veri testleri geçti")

# ---------------------------------------------------------------- 5 dk'dan zaman dilimi üretimi
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datetime import date
import sentetik
r5, r1 = sentetik.uret("AAA", date(2025, 6, 2), date(2026, 11, 24), tohum=3, son5_gun=60)
d = {"5m": V.Seri.satirlardan("5m", V.temizle(r5)), "1h": V.Seri.satirlardan("1h", V.temizle(r1))}
assert all(r[0] for r in V.temizle(r5)), "boş barlar atılmalı"
gece = tz(24, 21, 0)
S = V.seriler_uret(d, gece)
gun = lambda s, g: [i for i in range(len(s)) if datetime.fromtimestamp(s.ts[i], V.TZ).date() == g]
g0 = date(2026, 11, 20)
for tf, beklenen in (("15m", 33), ("1h", 9), ("2h", 4), ("4h", 2), ("1d", 1)):
    n = len(gun(S[tf], g0))
    assert n == beklenen, (tf, n)
# 5 dk'dan üretilen 1 saatlik barlar Yahoo'nun 1 saatlik barlarıyla aynı olmalı (09:30 kovasının hacmi hariç)
y1 = V.Seri.satirlardan("1h", V.temizle(r1))
iy = {y1.ts[i]: i for i in range(len(y1))}
esit = 0
for i in gun(S["1h"], g0):
    j = iy[S["1h"].ts[i]]
    assert all(abs(a - b) < 1e-9 for a, b in ((S["1h"].o[i], y1.o[j]), (S["1h"].h[i], y1.h[j]), (S["1h"].l[i], y1.l[j]), (S["1h"].c[i], y1.c[j]))), i
    esit += 1
assert esit == 9
# 5 dk verisinden önceki günler Yahoo'nun 1 saatlik barlarından gelir
ilk5 = S["5m"].ts[0]
assert S["1h"].ts[0] < ilk5 - 30 * 86400 and len(S["1d"]) > 300, (len(S["1d"]),)
# seans içinde (24 Kasım 12:50, veri 15 dk gecikmeli -> 12:35'e kadar): oluşan bar kesilir
d2 = {"5m": V.Seri.satirlardan("5m", V.temizle([r for r in r5 if r[0] <= tz(24, 12, 35)])),
      "1h": V.Seri.satirlardan("1h", V.temizle([r for r in r1 if r[0] <= tz(24, 12, 35)]))}
S2 = V.seriler_uret(d2, tz(24, 12, 50))
assert f(S2["5m"].ts[-1]) == "24 12:30", f(S2["5m"].ts[-1])   # 12:35 barı oluşmakta -> atılır
assert f(S2["1h"].ts[-1]) == "24 11:30" and f(S2["1h"].te[-1]) == "24 12:30", (f(S2["1h"].ts[-1]), f(S2["1h"].te[-1]))
assert f(S2["15m"].ts[-1]) == "24 12:15", f(S2["15m"].ts[-1])
assert f(S2["2h"].te[-1]) == "24 11:30", f(S2["2h"].te[-1])
assert f(S2["1d"].ts[-1]) == "23 09:30", f(S2["1d"].ts[-1])   # bugünün günlük barı henüz yok
print("5 dk -> 15dk/1s/2s/4s/günlük üretimi doğru; son barlar:", {k: f(v.ts[-1]) for k, v in S2.items()})
print("TAMAM: 5 dk veri testleri geçti")
