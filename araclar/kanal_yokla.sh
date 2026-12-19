#!/bin/bash
# Uygulama -> robot istek kanalları: ntfy sunucularına gönder/oku; UCTAN=1 ise robota Güncelle isteği ve deneme hata bildirimi yollar
K="bistkonsey-yokla-$RANDOM"
for S in https://ntfy.hostux.net https://ntfy.mzte.de https://ntfy.sh; do
  P=$(curl -s -m 15 -o /dev/null -w "%{http_code}" -d '{"tip":"deneme"}' "$S/$K")
  G=$(curl -s -m 15 "$S/$K/json?poll=1" | grep -c deneme)
  echo "$S gönder=$P oku=$G"
done
if [ "$UCTAN" = "1" ]; then
  curl -s -m 15 -o /dev/null -w "hata %{http_code}\n" -d '{"tur":"deneme","detay":"kanal testi (yoklama)","uygulama":"yoklama","ua":"curl"}' "https://ntfy.hostux.net/bistkonsey-d298c564c91fa7dc-hata"
  curl -s -m 15 -o /dev/null -w "guncelle %{http_code}\n" -d "{\"tip\":\"guncelle\",\"t\":$(date +%s)000}" "https://ntfy.hostux.net/bistkonsey-d298c564c91fa7dc"
fi
