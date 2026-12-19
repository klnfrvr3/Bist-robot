#!/bin/bash
python3 - <<'PY'
import urllib.request, time
for sv in ("https://ntfy.hostux.net","https://ntfy.mzte.de","https://ntfy.sh"):
    for ua in (None, "Mozilla/5.0 BIST-Konsey-Robotu"):
        try:
            req = urllib.request.Request("%s/bistkonsey-d298c564c91fa7dc/json?poll=1&since=%d" % (sv, int(time.time())-1800), headers={"User-Agent": ua} if ua else {})
            t = urllib.request.urlopen(req, timeout=10).read().decode()
            print(sv, ua, "OK", len(t.splitlines()), t[:150].replace("\n"," | "))
        except Exception as e:
            print(sv, ua, "HATA", e)
PY
