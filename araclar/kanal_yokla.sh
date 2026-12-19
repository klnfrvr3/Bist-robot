#!/bin/bash
for K in bistkonsey-d298c564c91fa7dc bistkonsey-yokla-$RANDOM; do
  echo "== ntfy.sh $K"
  curl -s -m 15 -D - -H "Origin: https://klnfrvr3.github.io" -d '{"tip":"deneme"}' "https://ntfy.sh/$K"; echo
  curl -s -m 15 -D - -H "Origin: https://klnfrvr3.github.io" -H "Content-Type: text/plain" -d 'x' "https://ntfy.sh/$K"; echo
done
curl -s -m 15 "https://ntfy.sh/bistkonsey-d298c564c91fa7dc/json?poll=1&since=24h" | tail -3
