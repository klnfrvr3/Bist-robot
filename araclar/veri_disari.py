# -*- coding: utf-8 -*-
"""Araştırma verisi: YİP dışı bütün hisselerin 1 dk (~30 gün), 5 dk (60 iş günü) ve 1 saatlik (730 gün)
barlarını Yahoo'dan bir kez çekip sıkıştırılmış dizi olarak yazar (yerelde hızlı strateji denemesi için)."""
import os
import sys
import time

import numpy as np

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from robot.evren import evren_olustur  # noqa: E402
from robot.veri import VeriYoneticisi  # noqa: E402

CIKTI = os.path.join(KOK, "arastirma_cikti")
os.makedirs(CIKTI, exist_ok=True)
kl = "/tmp/arastirma_veri"
os.makedirs(kl, exist_ok=True)
ev = evren_olustur(kl, 2000, 0, log=print)
syms = sorted(ev["hisseler"]) + ["XU100", "XU050", "XU030"]
vy = VeriYoneticisi(os.path.join(kl, "onbellek"), "yahoo", log=lambda *a: None, isci=8)
for aralik in ("5m", "1h", "1m"):
    t0 = time.time()
    kotu = vy.guncelle(syms, tam=True, araliklar=(aralik,))
    parca = {k: [] for k in ("sid", "ts", "o", "h", "l", "c", "v")}
    adlar = []
    for s in syms:
        sr = (vy.ham.get(s) or {}).get(aralik)
        if sr is None or not len(sr):
            continue
        i = len(adlar)
        adlar.append(s)
        n = len(sr)
        parca["sid"].append(np.full(n, i, dtype=np.int16))
        parca["ts"].append(np.asarray(sr.ts, dtype=np.int64))
        for k in "ohlc":
            parca[k].append(np.asarray(getattr(sr, k), dtype=np.float32))
        parca["v"].append(np.asarray(sr.v, dtype=np.float32))
    yol = os.path.join(CIKTI, "bar_%s.npz" % aralik)
    np.savez_compressed(yol, adlar=np.array(adlar), **{k: np.concatenate(v) for k, v in parca.items()})
    print("%s: %d hisse, %d satır, %d başarısız, %.0f sn, %.1f MB" % (
        aralik, len(adlar), sum(len(x) for x in parca["ts"]), len(kotu), time.time() - t0, os.path.getsize(yol) / 1e6), flush=True)

# KAP bildirim geçmişi (konu + özet; metinler okunmaz): gün gün tek sorgu
import json  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from robot.kap import gun_listesi  # noqa: E402
from robot.veri import TZ  # noqa: E402
kap, hata = [], 0
g = datetime(2026, 9, 21, tzinfo=TZ)
bugun = datetime.now(TZ)
while g <= bugun:
    a = g.strftime("%Y-%m-%d")
    try:
        for d in gun_listesi(a, a):
            kap.append([d.get("publishDate"), d.get("stockCodes"), d.get("disclosureClass"), d.get("subject"), d.get("summary"), d.get("disclosureIndex")])
    except Exception as e:
        hata += 1
        print("KAP", a, "HATA", str(e)[:120])
    time.sleep(1.0)
    g += timedelta(days=1)
with open(os.path.join(CIKTI, "kap_gecmis.json"), "w", encoding="utf-8") as f:
    json.dump(kap, f, ensure_ascii=False)
print("KAP geçmişi: %d bildirim, %d gün hatalı" % (len(kap), hata), flush=True)
