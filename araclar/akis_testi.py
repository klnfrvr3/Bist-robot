"""borsapy TradingView akışı GitHub Actions'ta çalışıyor mu?"""
import time, borsapy as bp
st = bp.TradingViewStream(); print("bağlandı:", st.connect(timeout=15))
for s in ("THYAO", "GARAN", "ASELS"): st.subscribe(s)
time.sleep(10)
for s in ("THYAO", "GARAN", "ASELS"):
    q = st.get_quote(s); print(s, q and {k: q.get(k) for k in ("last", "timestamp", "change_percent", "volume")})
st.disconnect()
