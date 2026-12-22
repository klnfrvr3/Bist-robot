# -*- coding: utf-8 -*-
"""Araştırma: bugün YİP'te olan ve borsa listesinde olup evrene girmeyen payların 1 saatlik verisi (hayatta kalma yanlılığını ölçmek için)."""
import json
import os
import sys

import numpy as np

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
from robot import evren as E  # noqa: E402
from robot.veri import VeriYoneticisi  # noqa: E402

CIKTI = os.path.join(KOK, "arastirma_cikti")
os.makedirs(CIKTI, exist_ok=True)
kl = "/tmp/yip"
os.makedirs(kl, exist_ok=True)
ev = E.evren_olustur(kl, 2000, 0, log=print)
print({k: (len(v) if hasattr(v, "__len__") else v) for k, v in ev.items()})
yip = sorted(set(ev.get("yip_liste") or []))
if not yip:
    tv = E.tv_fiyatlar()
    izin = set(ev["izinli"]) | set(ev["hisseler"])
    yip = sorted(k for k in tv if k not in izin and "." not in k)
print("evren dışı pay:", len(yip), yip)
vy = VeriYoneticisi(os.path.join(kl, "onbellek"), "yahoo", log=lambda *a: None, isci=4)
kotu = vy.guncelle(yip, tam=True, araliklar=("1h",))
out = {}
for s in yip:
    sr = (vy.ham.get(s) or {}).get("1h")
    if sr is not None and len(sr):
        out[s] = [list(sr.ts), [round(x, 4) for x in sr.o], [round(x, 4) for x in sr.h], [round(x, 4) for x in sr.l], [round(x, 4) for x in sr.c], list(sr.v)]
json.dump(out, open(os.path.join(CIKTI, "yip_1h.json"), "w"))
print("alınan", len(out), "başarısız", len(kotu))
