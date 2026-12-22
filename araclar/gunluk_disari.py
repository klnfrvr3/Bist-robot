# -*- coding: utf-8 -*-
"""Araştırma: bütün payların (YİP dahil) Yahoo'daki tüm günlük geçmişi; uzun dönem strateji sınaması için."""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
from robot import evren as E  # noqa: E402
from robot.veri import _hiz_siniri, temizle, yahoo_cek  # noqa: E402

CIKTI = os.path.join(KOK, "arastirma_cikti")
os.makedirs(CIKTI, exist_ok=True)
tv = E.tv_fiyatlar()
syms = sorted(k for k in tv if k.isalnum()) + ["XU100"]
print("pay sayısı", len(syms), flush=True)
t0 = time.time()


def is_(s):
    try:
        _hiz_siniri()
        rows, bol = yahoo_cek(s, "1d", None, 946684800, int(time.time()))
        return s, temizle(rows), bol
    except Exception as e:
        return s, None, str(e)[:80]


sid, ts, o, h, l, c, v, adlar, kotu, bolunme = [], [], [], [], [], [], [], [], [], []
with ThreadPoolExecutor(8) as ex:
    for s, rows, bol in ex.map(is_, syms):
        if not rows:
            kotu.append((s, bol))
            continue
        i = len(adlar)
        adlar.append(s)
        a = np.array(rows, dtype=float)
        sid.append(np.full(len(a), i, dtype=np.int16))
        ts.append(a[:, 0].astype(np.int64))
        for k, x in zip((o, h, l, c, v), range(1, 6)):
            k.append(a[:, x].astype(np.float32))
        for t, oran in bol:
            bolunme.append((i, t, oran))
np.savez_compressed(os.path.join(CIKTI, "bar_1d.npz"), adlar=np.array(adlar), sid=np.concatenate(sid), ts=np.concatenate(ts),
                    o=np.concatenate(o), h=np.concatenate(h), l=np.concatenate(l), c=np.concatenate(c), v=np.concatenate(v),
                    bol=np.array(bolunme, dtype=float))
print("alınan %d, satır %d, bölünme %d, başarısız %d %s, %.0f sn" % (len(adlar), sum(map(len, ts)), len(bolunme), len(kotu), kotu[:8], time.time() - t0))
