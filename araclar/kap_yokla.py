"""KAP analizinin uçtan uca denemesi: son 3 günün bildirimlerini YİP dışı bütün hisseler için analiz eder."""
import json
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from robot.evren import evren_olustur  # noqa: E402
from robot.kap import analiz_et, etkiler  # noqa: E402

try:
    os.makedirs("/tmp/ev", exist_ok=True); ev = evren_olustur("/tmp/ev")
    sem = set(ev.get("izinli") or [])
except Exception as e:
    print("evren alınamadı:", e)
    sem = set()
print("hisse sayısı", len(sem))
t0 = time.time()
k = analiz_et(sem, None, gun_geri=3)
print("süre %.0f sn, kayıt %d" % (time.time() - t0, len(k)))
from collections import Counter
print(Counter(r["yon"] for r in k))
for r in k:
    if r["yon"] != "NÖTR":
        print(r["zaman"], r["sembol"], r["yon"], r["etki"], "|", r["konu"], "|", r["ozet"], "|", r["neden"], "|", r["metin"][:200])
print("--- nötr örnekleri")
for r in [r for r in k if r["yon"] == "NÖTR"][:40]:
    print(r["sembol"], "|", r["konu"], "|", r["ozet"], "|", r["metin"][:150])
print(sorted(etkiler(k, time.time()).items(), key=lambda x: x[1])[:10])
