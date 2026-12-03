#!/bin/sh
echo "== TradingView scan (preflight)"
curl -s -D - -o /dev/null -X OPTIONS "https://scanner.tradingview.com/turkey/scan" -H "Origin: https://klnfrvr3.github.io" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type" | grep -i "^HTTP\|access-control"
echo "== TradingView scan (POST text/plain)"
curl -s -D - -o /tmp/tv.json -X POST "https://scanner.tradingview.com/turkey/scan" -H "Origin: https://klnfrvr3.github.io" -H "Content-Type: text/plain" --data '{"columns":["name","close"],"range":[0,3],"markets":["turkey"]}' | grep -i "^HTTP\|access-control"; head -c 200 /tmp/tv.json; echo
echo "== Yahoo"
curl -s -D - -o /dev/null "https://query1.finance.yahoo.com/v8/finance/chart/THYAO.IS?interval=1m&range=1d" -H "Origin: https://klnfrvr3.github.io" | grep -i "^HTTP\|access-control"
echo "== Is Yatirim"
curl -s -D - -o /dev/null "https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/OneEndeks?endeks=THYAO" -H "Origin: https://klnfrvr3.github.io" | grep -i "^HTTP\|access-control"
