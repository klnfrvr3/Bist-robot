# -*- coding: utf-8 -*-
"""Test için Yahoo biçiminde sentetik BIST verisi üretir (gerçek veri DEĞİLDİR).

Yahoo'daki gibi: 5 dk barlar 09:30'dan başlar ama 09:30-09:50 boştur (None), ilk işlem 09:55 açılış
eşleşmesidir, son bar 17:55'tir; 1 saatlik barlar 09:30 tabanlıdır (09:30 kovası 09:55-10:25'i, 17:30 kovası
17:30-17:55'i kapsar); en son günün sonuna hacmi 0 olan 18:00 'anlık görüntü' barı eklenir.
"""
import math
import random
from datetime import datetime, timedelta

from robot.veri import TZ


def is_gunleri(bas, son):
    d = bas
    while d <= son:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def uret(sembol, bas_tarih, son_tarih, tohum, endeks=False, son5_gun=60, fiyat0=100.0, drift_olcek=1.0,
         bir_dk_gun=0):
    """(rows5, rows1[, rows1m]) döndürür. bir_dk_gun > 0 ise son N günün 1 dk barları da üretilir."""
    rnd = random.Random(tohum)
    gunler = list(is_gunleri(bas_tarih, son_tarih))
    fiyat = fiyat0
    rejim_drift = 0.0
    rows5, rows1, rows1m = [], [], []
    sinir5 = len(gunler) - son5_gun
    sinir1 = len(gunler) - bir_dk_gun
    for gi, g in enumerate(gunler):
        if rnd.random() < 0.03:  # rejim değişimi
            rejim_drift = rnd.choice([-1, 0, 0, 1, 1]) * rnd.uniform(0.0002, 0.0012) * drift_olcek / 3.0
        fiyat *= math.exp(rnd.gauss(0, 0.008))
        gun0 = datetime(g.year, g.month, g.day, 9, 30, tzinfo=TZ)
        gun5 = []
        gun1m = []
        for k in range(97):  # 09:55 ... 17:55
            t = gun0 + timedelta(minutes=25 + 5 * k)
            o = fiyat
            if bir_dk_gun and gi >= sinir1:
                # 1 dk barlar: 5 dk barı beş parçaya böl
                c1 = o
                yol = []
                for m in range(5):
                    o1 = c1
                    c1 = o1 * math.exp(rejim_drift / 5 + rnd.gauss(0, 0.001))
                    h1 = max(o1, c1) * (1 + abs(rnd.gauss(0, 0.0005)))
                    l1 = min(o1, c1) * (1 - abs(rnd.gauss(0, 0.0005)))
                    v1 = 0 if endeks else int(rnd.uniform(2e4, 2e5))
                    yol.append((int((t + timedelta(minutes=m)).timestamp()), round(o1, 2), round(h1, 2), round(l1, 2),
                                round(c1, 2), v1))
                gun1m += yol
                c = yol[-1][4]
                h = max(x[2] for x in yol)
                l = min(x[3] for x in yol)
                v = sum(x[5] for x in yol)
            else:
                c = o * math.exp(rejim_drift + rnd.gauss(0, 0.0023))
                h = max(o, c) * (1 + abs(rnd.gauss(0, 0.0009)))
                l = min(o, c) * (1 - abs(rnd.gauss(0, 0.0009)))
                v = 0 if endeks else int(rnd.uniform(1e5, 1e6))
            gun5.append((int(t.timestamp()), round(o, 2), round(h, 2), round(l, 2), round(c, 2), v))
            fiyat = c
        # 1 saatlik (09:30 tabanlı, 9 kova)
        kova = {}
        for r in gun5:
            dt = datetime.fromtimestamp(r[0], TZ)
            b = min((dt.hour * 60 + dt.minute - 570) // 60, 8)
            kova.setdefault(b, []).append(r)
        for b in sorted(kova):
            rs = kova[b]
            t0 = gun0 + timedelta(hours=b)
            rows1.append((int(t0.timestamp()), rs[0][1], max(x[2] for x in rs), min(x[3] for x in rs), rs[-1][4],
                          0 if (endeks or b == 0) else sum(x[5] for x in rs)))
        if gi >= sinir5:
            for m in range(5):   # Yahoo'daki boş açılış öncesi barlar
                rows5.append((int((gun0 + timedelta(minutes=5 * m)).timestamp()), None, None, None, None, None))
            rows5 += gun5
        if bir_dk_gun and gi >= sinir1:
            rows1m += gun1m
    # birkaç None (Yahoo'daki boş barlar gibi)
    for _ in range(5):
        i = rnd.randrange(len(rows5) - 200)
        rows5[i] = (rows5[i][0], None, None, None, None, None)
    # son anlık görüntü barı (18:00, hacim 0)
    son = gunler[-1]
    t18 = int(datetime(son.year, son.month, son.day, 18, 0, tzinfo=TZ).timestamp())
    snap = (t18, fiyat, fiyat, fiyat, fiyat, 0)
    rows5.append(snap)
    rows1.append(snap)
    if bir_dk_gun:
        rows1m.append(snap)
        return rows5, rows1, rows1m
    return rows5, rows1
