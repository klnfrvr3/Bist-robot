"""Veri kaynağı yoklaması: hangi kaynak BIST fiyatını kaç dakika gecikmeyle veriyor?"""
import json, urllib.request
from datetime import datetime, timezone, timedelta
TR = timezone(timedelta(hours=3))
def al(url, veri=None, bas=None):
    r = urllib.request.Request(url, data=veri, headers=dict({"User-Agent": "Mozilla/5.0"}, **(bas or {})))
    return urllib.request.urlopen(r, timeout=20).read().decode("utf-8", "replace")
print("Şimdi:", datetime.now(TR))
try:
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from robot.evren import tv_endeks_hisseleri
    for n in (30, 50):
        b = tv_endeks_hisseleri(n)
        print("BIST %d:" % n, len(b), " ".join(b))
except Exception as e:
    print("BIST 50 HATA", repr(e))
try:
    q = {"filter": [{"left": "name", "operation": "in_range", "right": ["THYAO", "GARAN", "ASELS"]}],
         "markets": ["turkey"], "columns": ["name", "close", "update_mode", "update_time" if False else "change"], "range": [0, 5]}
    print("TradingView:", al("https://scanner.tradingview.com/turkey/scan", json.dumps(q).encode(), {"Content-Type": "application/json"})[:600])
except Exception as e: print("TV hata", e)
for u in ["http://bigpara.hurriyet.com.tr/api/v1/borsa/hisseyuzeysel/THYAO",
          "https://web-paragaranti-pubsub.foreks.com/web-services/securities/exchanges/BIST/groups/E",
          "https://query1.finance.yahoo.com/v8/finance/chart/THYAO.IS?interval=1m&range=1d",
          "https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/OneEndeks?endeks=THYAO",
          "https://api.matriksdata.com/",
          "https://www.hisse.net/borsa/canli-borsa"]:
    try:
        t = al(u)
        if "yahoo" in u:
            j = json.loads(t)["chart"]["result"][0]; ts = j["timestamp"][-1]; m = j["meta"]
            print("Yahoo son 1dk bar:", datetime.fromtimestamp(ts, TR), "regularMarketTime", datetime.fromtimestamp(m["regularMarketTime"], TR), m.get("regularMarketPrice"))
        else:
            print(u, "->", t[:500].replace("\n", " "))
    except Exception as e:
        print(u, "HATA", e)
