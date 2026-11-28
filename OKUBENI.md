# BIST Konsey Robotu (bulut sürümü)

Borsa İstanbul hisselerinde **sanal parayla** kendi kendine al-sat yapan robot. Robot GitHub'ın
sunucusunda çalışır: bilgisayarınızın ya da telefonunuzun açık olması gerekmez.

> Gerçek emir göndermez, aracı kurumunuza bağlanmaz. Yatırım tavsiyesi değildir.

## Panel (telefon ve bilgisayar aynı adres)

**https://klnfrvr3.github.io/Bist-robot/**

- Bilgisayarda: bu adresi tarayıcıda açın (ya da **BASLAT.bat**'a çift tıklayın).
- Telefonda: aynı adresi açın ya da **BIST Konsey** uygulamasını kurun (GitHub'daki son sürüm,
  `BIST-Konsey-Robotu.apk`). Uygulama yalnız bu paneli gösterir; pil ve internet harcamaz.

Panel her dakika kendini yeniler. En üstte anlık durum (açık pozisyonlar, son işlemler), altında
günlük / haftalık / aylık / yıllık kâr tabloları, işlemler, sinyaller, motorlar ve zaman dilimi yarışı,
fiyatlar ve kişisel takip listesi (yalnız bilgi amaçlı; robotun portföyüne girmez) vardır.

## Robot ne zaman çalışır

Her iş günü 09:40–18:40 arası, kendiliğinden. Her 5 dakikada bir tüm hisselerin yeni barlarını indirir,
kararlarını verir ve paneli günceller. Veri ücretsiz kaynaklardan (Yahoo, TradingView) ~15 dakika
gecikmeli gelir; robot her barı sırayla işlediği için gecikme kararları değiştirmez, yalnız panel
gerçek saatin ~15–25 dakika gerisindedir.

## Sermaye (tek girdiniz)

Robot, verdiğiniz sermayeyle siz sıfırlayana kadar işlem yapar; kâr ederse büyür, zarar ederse küçülür.
Sermayeyi belirlemek / sıfırdan başlatmak için panelde **Sermayeyi belirle / sıfırla** düğmesine basın:
açılan GitHub sayfasında **Run workflow** → sermayeyi yazın → onay kutusuna **EVET** yazın → **Run workflow**.
Birkaç dakika içinde robot o sermayeyle sıfırdan başlar. Bunu Claude'a yazarak da yaptırabilirsiniz.

Komisyon sabittir: her alışta ve her satışta işlem tutarının **binde 2**'si.

## Strateji

- **Hisseler:** Yakın İzleme Pazarı hariç tüm BIST payları; en likit 150 tanesi izlenir, her gün o günkü
  (geçmiş 20 gün hacmine göre) en likit 120 tanesinde işlem yapılabilir.
- **Zaman dilimleri:** emirler 5 dakikalık barların açılışında gerçekleşir, stoplar 5 dakikada bir izlenir.
  Al-sat kararı 15 dk, 1 saat, 2 saat ve 4 saatlik oyların ağırlıklı toplamıdır; ağırlıkların %25'i son
  60 günde en çok kazandıran zaman dilimine kayar. 5 dk ve günlük dahil her zaman dilimi ayrıca kendi
  gölge portföyünde tek başına işlem yapar (Motorlar → Zaman dilimi yarışı).
- **Motorlar:** trend (EMA+ADX), Supertrend, kırılım (Turtle), momentum (MACD+ROC); ortalamaya dönüş
  motoru gölgede izlenir. Son 20 günde kazandıran motorun oyu artar.
- **Risk:** işlem başına özkaynağın %1'i, tek hissede en fazla %20, en fazla 5 hisse; ATR stop, iz süren
  stop, başabaş; günlük %3 zarar freni; yalnız 4 saatlik trend yukarıyken, hisse BIST100'den güçlüyken ve
  endeks uygunken alım.
- **Korumalar** (Freqtrade'den): 24 saatte 3 zararlı stop → 4 saat mola; son 10 günün zirvesinden %8 düşüş
  → o gün alım yok; çıkılan hisseye 2 saat girmeme; 10 günde %4 zarar ettiren hisseyi 5 gün kilitleme;
  8 işlem günü kıpırdamayan pozisyonu satma.

## Gerçek veriyle test (binde 2 komisyon, 5.000 TL, her gün o günkü en likit 120 hisse)

Değerlendirme 25.11.2026 kapanışında biter; robot o tarihten sonrasını görmeden ayarlandı.

| Dönem | Robot | BIST100 al-tut |
|---|---|---|
| 15 Şubat 2024 – 25 Kasım 2026 | **+%70,2** (en büyük düşüş −%27,7) | +%16,5 |
| 2024 (Şubat–Aralık) | −%15,5 | +%7,9 |
| 2025 | +%83,8 | +%13,8 |
| 2026 (Ocak – 25 Kasım) | +%9,6 | −%5,9 |
| 8 Eylül – 25 Kasım 2026 (düşüş dönemi) | −%19,2 | −%24,6 |

Aynı kurallarla tek bir zaman diliminde işlem yapınca: 1 dk (30 Ekim–25 Kasım) −%4,3 · 5 dk (8 Eylül–25 Kasım)
−%21,6, 556 işlemde 890 TL komisyon · 1 saat −%44 · 4 saat −%34 · günlük −%23 (2024–2026). Kısa zaman
dilimlerinde kazanç komisyona gidiyor; birden çok zaman diliminin aynı yönü göstermesini beklemek
gürültüyü süzüyor. En büyük iyileştirmeyi "8 gün kıpırdamayan pozisyondan çık" kuralı getirdi (her yıl).
Geçmiş sonuçlar geleceği garanti etmez.

## Klasördeki dosyalar

| Dosya | Ne işe yarar |
|---|---|
| BASLAT.bat | Paneli tarayıcıda açar |
| bulut/calistir.py | Bulut robotu (GitHub Actions'ta çalışır) |
| robot/ | Motor, veri, portföy ve panel kodu |
| testler/ | Birim testleri, canlı = tek sefer eşitlik testi, gerçek veri analizi |
| YEREL_ROBOT.bat | (İsteğe bağlı) robotu bilgisayarda yerel olarak çalıştıran eski program |
