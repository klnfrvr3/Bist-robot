#!/bin/bash
# Uygulama -> robot istek kanallarının (ntfy sunucuları) gönderip okuyabildiğini sına
K="bistkonsey-yokla-$RANDOM"
for S in https://ntfy.hostux.net https://ntfy.mzte.de https://ntfy.sh; do
  P=$(curl -s -m 15 -o /dev/null -w "%{http_code}" -H "Origin: https://klnfrvr3.github.io" -d '{"tip":"deneme"}' "$S/$K")
  G=$(curl -s -m 15 "$S/$K/json?poll=1" | grep -c deneme)
  echo "$S gönder=$P oku=$G"
done
# uçtan uca: robota Güncelle isteği gönder (yetki gerektirmez, yalnız veriyi tazeler) ve test hata bildirimi
if [ "$UCTAN" = "1" ]; then
  for S in https://ntfy.hostux.net https://ntfy.mzte.de; do
    curl -s -m 15 -o /dev/null -w "guncelle $S %{http_code}\n" -d "{\"tip\":\"guncelle\",\"t\":$(date +%s)000}" "$S/bistkonsey-d298c564c91fa7dc"
  done
  curl -s -m 15 -o /dev/null -w "hata %{http_code}\n" -d '{"tur":"deneme","detay":"kanal testi (robot)","uygulama":"yoklama","ua":"curl"}' "https://ntfy.hostux.net/bistkonsey-d298c564c91fa7dc-hata"
fi
