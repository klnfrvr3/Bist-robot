import json, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
TZ = timezone(timedelta(hours=3))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())
def yahoo(sym, interval, rng=None, p1=None, p2=None):
    s = urllib.parse.quote(sym + ".IS")
    q = "interval=%s&includePrePost=false&events=div%%7Csplit" % interval
    q += ("&range=%s" % rng) if rng else ("&period1=%d&period2=%d" % (p1, p2))
    try:
        j = get("https://query1.finance.yahoo.com/v8/finance/chart/%s?%s" % (s, q))
    except Exception as e:
        return {"hata": str(e)}
    r = j["chart"]["result"][0]
    ts = r.get("timestamp") or []
    qq = r["indicators"]["quote"][0]
    rows = [(t, qq["open"][i], qq["high"][i], qq["low"][i], qq["close"][i], qq["volume"][i]) for i, t in enumerate(ts)]
    return {"rows": rows, "meta": {k: r["meta"].get(k) for k in ("exchangeTimezoneName", "gmtoffset", "dataGranularity", "range", "validRanges", "currentTradingPeriod", "regularMarketTime")}}
def loc(t): return datetime.fromtimestamp(t, TZ)
def ozet(rows):
    gun = {}
    for r in rows:
        d = loc(r[0]).strftime("%Y-%m-%d")
        gun.setdefault(d, []).append(r)
    out = {}
    for d, rs in gun.items():
        out[d] = {"n": len(rs), "ilk": loc(rs[0][0]).strftime("%H:%M"), "son": loc(rs[-1][0]).strftime("%H:%M"),
                  "none": sum(1 for r in rs if r[4] is None), "v0": sum(1 for r in rs if (r[5] or 0) == 0)}
    return out
rapor = {}
now = int(time.time())
for sym in ["THYAO", "ASELS", "XU100", "KONTR", "AKBNK"]:
    R = {}
    for key, args in [("5m_60d", ("5m", "60d")), ("5m_1mo", ("5m", "1mo")), ("5m_5d", ("5m", "5d")), ("5m_1d", ("5m", "1d")),
                      ("1m_7d", ("1m", "7d")), ("1m_1d", ("1m", "1d")), ("15m_5d", ("15m", "5d")), ("1h_5d", ("1h", "5d")), ("1h_730d", ("1h", "730d")), ("1d_5y", ("1d", "5y"))]:
        d = yahoo(sym, *args)
        if "hata" in d:
            R[key] = d; continue
        rows = d["rows"]
        oz = ozet(rows)
        R[key] = {"n": len(rows), "gun_sayisi": len(oz), "ilk_gun": min(oz) if oz else None, "son_gun": max(oz) if oz else None,
                  "gunler_son5": {k: oz[k] for k in sorted(oz)[-5:]}, "meta": d["meta"],
                  "son_satirlar": [[loc(r[0]).strftime("%m-%d %H:%M")] + list(r[1:]) for r in rows[-14:]],
                  "ilk_satirlar_songun": [[loc(r[0]).strftime("%m-%d %H:%M")] + list(r[1:]) for r in rows if loc(r[0]).strftime("%Y-%m-%d") == (max(oz) if oz else "")][:8]}
        time.sleep(0.3)
    # 1m chunks older than 7 days
    for k, (a, b) in {"1m_chunk_8_15": (now - 15*86400, now - 8*86400), "1m_chunk_22_29": (now - 29*86400, now - 22*86400), "1m_chunk_31_38": (now - 38*86400, now - 31*86400),
                      "5m_chunk_50_57": (now - 57*86400, now - 50*86400), "5m_chunk_59_66": (now - 66*86400, now - 59*86400)}.items():
        d = yahoo(sym, k.split("_")[0], p1=a, p2=b)
        R[k] = d if "hata" in d else {"n": len(d["rows"]), "gunler": ozet(d["rows"])}
        time.sleep(0.3)
    # compare 1h vs aggregated 5m for last full day
    try:
        h = yahoo(sym, "1h", "5d")["rows"]; m5 = yahoo(sym, "5m", "5d")["rows"]
        gun = sorted({loc(r[0]).strftime("%Y-%m-%d") for r in h})
        cmp = []
        for g in gun[-3:]:
            hh = [r for r in h if loc(r[0]).strftime("%Y-%m-%d") == g]
            mm = [r for r in m5 if loc(r[0]).strftime("%Y-%m-%d") == g and r[4] is not None]
            for r in hh:
                t0 = r[0]; t1 = t0 + 3600
                grp = [x for x in mm if t0 <= x[0] < t1]
                if not grp: cmp.append([loc(t0).strftime("%m-%d %H:%M"), "5m yok", r[1:]]); continue
                ag = [grp[0][1], max(x[2] for x in grp), min(x[3] for x in grp), grp[-1][4], sum(x[5] or 0 for x in grp)]
                cmp.append([loc(t0).strftime("%m-%d %H:%M"), list(r[1:]), ag, len(grp), loc(grp[0][0]).strftime("%H:%M"), loc(grp[-1][0]).strftime("%H:%M")])
            # bars after 18:00 in 5m
        R["karsilastir_1h_5m"] = cmp
    except Exception as e:
        R["karsilastir_1h_5m"] = str(e)
    rapor[sym] = R
# TradingView scanner
try:
    body = json.dumps({"filter": [{"left": "type", "operation": "in_range", "right": ["stock", "dr", "fund"]}],
                       "options": {"lang": "tr"}, "markets": ["turkey"], "symbols": {"query": {"types": []}, "tickers": []},
                       "columns": ["name", "close", "change", "volume", "high", "low", "open", "Value.Traded", "average_volume_30d_calc", "update_mode", "description"],
                       "sort": {"sortBy": "Value.Traded", "sortOrder": "desc"}, "range": [0, 1000]}).encode()
    j = get("https://scanner.tradingview.com/turkey/scan", body)
    rapor["tradingview"] = {"toplam": j.get("totalCount"), "ilk10": j["data"][:10], "son3": j["data"][-3:]}
except Exception as e:
    rapor["tradingview"] = {"hata": str(e)}
with open("sonuc/probe.json", "w") as f:
    json.dump(rapor, f, indent=1, ensure_ascii=False, default=str)
print("ok")
