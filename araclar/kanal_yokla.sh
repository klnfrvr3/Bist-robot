#!/bin/bash
# Uygulama -> robot istek kanalı adaylarını yokla (yayımla + oku + CORS başlığı)
K="bistkonsey-yokla-$RANDOM"
for S in https://ntfy.sh https://ntfy.envs.net https://ntfy.adminforge.de https://ntfy.hostux.net https://ntfy.mzte.de https://push.tcit.fr https://ntfy.tedomum.net; do
  echo "== $S"
  curl -s -m 15 -o /dev/null -w "POST %{http_code} %{time_total}s\n" -H "Origin: https://klnfrvr3.github.io" -d '{"tip":"deneme"}' "$S/$K"
  curl -s -m 15 -D - -o /tmp/g.txt -H "Origin: https://klnfrvr3.github.io" "$S/$K/json?poll=1" | grep -i "^HTTP\|access-control-allow-origin"
  head -c 200 /tmp/g.txt; echo
done
for U in "https://jsonblob.com/api/jsonBlob" "https://extendsclass.com/api/json-storage/bin"; do
  echo "== $U"; curl -s -m 15 -D - -o /tmp/g.txt -X POST -H "Origin: https://klnfrvr3.github.io" -H "Content-Type: application/json" -d '{"a":1}' "$U" | grep -i "^HTTP\|access-control-allow-origin\|^location"; head -c 200 /tmp/g.txt; echo
done
