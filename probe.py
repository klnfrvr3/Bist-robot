import json, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
TZ = timezone(timedelta(hours=3))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())
def yahoo(sym, interval, rng):
    try:
        j = get("https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=%s&range=%s&includePrePost=false" % (urllib.parse.quote(sym + ".IS"), interval, rng))
    except Exception as e:
        return {"hata": str(e)[:120]}
    r = j["chart"]["result"][0]
    ts = r.get("timestamp") or []
    q = r["indicators"]["quote"][0]
    rows = [(t, q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]) for i, t in enumerate(ts) if q["close"][i] is not None]
    return {"rows": rows}
out = {}
for s in ["ZTLRF", "ZTLRK", "NPTLR", "OPTLR", "GLDTR", "ZGOLD", "APGLD", "ISGLK", "GOLDP", "GMSTR", "FBIST", "XU100"]:
    R = {}
    for iv, rng in (("1d", "5y"), ("1h", "730d"), ("5m", "60d")):
        d = yahoo(s, iv, rng)
        if "hata" in d:
            R[iv] = d; continue
        rows = d["rows"]
        if not rows:
            R[iv] = {"n": 0}; continue
        f = lambda t: datetime.fromtimestamp(t, TZ).strftime("%Y-%m-%d %H:%M")
        info = {"n": len(rows), "ilk": f(rows[0][0]), "son": f(rows[-1][0]), "ilk_fiyat": rows[0][4], "son_fiyat": rows[-1][4]}
        if iv == "1d":
            son20 = rows[-21:-1]
            info["ort_hacim_tl_20g"] = round(sum((r[4] or 0) * (r[5] or 0) for r in son20) / max(1, len(son20)))
            info["sifir_hacim_gun_20g"] = sum(1 for r in son20 if not r[5])
            # yıllık getiriler
            yil = {}
            for r in rows:
                y = f(r[0])[:4]
                yil.setdefault(y, [r[4], r[4]]); yil[y][1] = r[4]
            info["yil"] = {y: round((b / a - 1) * 100, 1) for y, (a, b) in yil.items()}
            # 8 Eyl - 25 Kas 2026
            def fiyat_at(tarih):
                c = [r[4] for r in rows if f(r[0])[:10] <= tarih]
                return c[-1] if c else None
            a, b = fiyat_at("2026-09-07"), fiyat_at("2026-11-25")
            info["eyl_kas_2026"] = round((b / a - 1) * 100, 2) if a and b else None
        if iv == "5m":
            gunluk = {}
            for r in rows:
                gunluk.setdefault(f(r[0])[:10], 0); gunluk[f(r[0])[:10]] += 1
            info["5dk_bar_gunde_ort"] = round(sum(gunluk.values()) / len(gunluk), 1)
        R[iv] = info
        time.sleep(0.3)
    out[s] = R
try:
    body = json.dumps({"filter": [{"left": "name", "operation": "in_range", "right": ["ZTLRF", "ZTLRK", "NPTLR", "OPTLR", "GLDTR", "ZGOLD", "APGLD", "ISGLK", "GMSTR"]}],
                       "markets": ["turkey"], "columns": ["name", "type", "subtype", "close", "Value.Traded", "average_volume_30d_calc"], "range": [0, 50]}).encode()
    out["tradingview"] = get("https://scanner.tradingview.com/turkey/scan", body)
except Exception as e:
    out["tradingview"] = str(e)
import os; os.makedirs("sonuc", exist_ok=True)
json.dump(out, open("sonuc/probe.json", "w"), indent=1, ensure_ascii=False)
print(json.dumps(out, ensure_ascii=False)[:3000])
