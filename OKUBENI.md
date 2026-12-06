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
**Uygulamalar ve güncelleme:** telefon (APK) ve Windows (EXE) uygulamaları GitHub'daki **Releases**
sayfasındadır: https://github.com/klnfrvr3/Bist-robot/releases/latest. Uygulamalar açılışta oradaki son
sürümü denetler; yenisi varsa "Güncelle" diye sorar, onaylayınca kendini günceller (telefonda üstte de
"Güncelle" düğmesi çıkar). Robotun kuralları bulutta güncellendiği için çoğu değişiklik uygulamaya kendiliğinden
yansır; yeni uygulama sürümü yalnız uygulamanın kendisi değiştiğinde çıkar.

**Giriş ve kullanıcılar:** panel kullanıcı adı ve şifreyle açılır. Yönetici (kullanıcı adı `yonetici`)
Ayarlar sekmesinden sermayeyi belirler ve başka kullanıcılara hesap açar/siler; açılan hesaplar aynı verileri
görür. Not: veriler herkese açık GitHub deposunda durduğu için giriş ekranı bir erişim kapısıdır, gizlilik sağlamaz.

Panelin **Ayarlar** sekmesinde tek bir düğme var: sermayeyi yazıp **Bu sermayeyle sıfırdan başlat**.
İlk kullanımda bir kez onay anahtarı istenir (cihaz hatırlar), böylece herkese açık sayfadan başkası robotu
sıfırlayamaz. İstek ntfy.sh üzerinden robota gider; robot en geç 10–15 dakika içinde o sermayeyle baştan başlar.
GitHub'da sizin bir şey yapmanız gerekmez. Geri kalan her şeyi robot kendisi seçer.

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
  stop, başabaş; günlük %3 zarar freni.
- **Piyasa süzgeci:** yeni alım için hissenin 4 saatlik trendi yukarı ve hisse son dönemde BIST100'den güçlü
  olmalı; BIST100 hem 4 saatlik EMA50 üstünde hem 1 saatlik Supertrend yukarı olmalı. BIST100 günlük EMA50
  altındayken (düşüş piyasası) aynı anda en fazla 2 hisse tutulur.
- **Açığa satış (açık):** BIST100 günlük EMA50 altındayken (düşüş piyasası), BIST100 4 saatlik EMA50 altında ve
  1 saatlik Supertrend aşağıyken, o günün en likit 50 hissesinde (BIST 50 karşılığı) trendi aşağı ve endeksten
  zayıf olanlar açığa satılır (aynı anda en fazla 3). Stop girişin üstünde, iz süren stop düşüşü takip eder.
  Yukarı adım kuralı, yıllık %6 ödünç ücreti ve SPK yasak dönemleri uygulanır. Borsa dışına (fon, altın) çıkılmaz.
- **Günde en az 3 işlem:** gün içinde 3 işlem olmadıysa robot seansın ilk verisinden (10:20) itibaren en güçlü
  fırsatları açar: BIST100'ün 1 saatlik trendi yukarıysa en yüksek skorlu hisseleri alır, aşağıysa en zayıf
  BIST 50 hisselerini açığa satar. Testte uzun dönem ortalaması +%92'den +%112'ye çıktı; ara düşüşler biraz derinleşti.
- **Daha yüksek risk:** işlem başına risk %2, bir hisseye en çok varlığın %35'i, aynı anda en çok 4 hisse.
  Testte (15 Şub 2024 başlangıcı) +%88 yerine +%226; en büyük ara düşüş %20 yerine %30.
- **Anlık fiyat:** seans içinde dakikada bir TradingView fiyatına bakılır (15 dk gecikmeli akış): bekleyen
  emirler hemen o fiyattan gerçekleşir, stopa değen pozisyon 5 dk barını beklemeden kapanır.
- **Saatler:** robot 09:30'da uyanır, veriyi 5 dakikada bir çeker (borsa verisi 15 dk gecikmeli, ilk bar ~10:15).
  Paneldeki **⟳ Güncelle** düğmesi tüm veriyi hemen yeniden çekip analiz ettirir.
  Testte (8 başlangıç tarihi) açığa satışsız sürüme göre 8 başlangıcın 7'sinde daha iyi: ör. 15 Şubat 2024
  başlangıcı +%131,8 (açığa satışsız +%123,7), 22 Eylül 2026 başlangıcı +%9,5 (açığa satışsız −%2,1; BIST100 −%19,4).
- **Korumalar** (Freqtrade'den): 24 saatte 3 zararlı stop → 4 saat mola; son 10 günün zirvesinden %8 düşüş
  → o gün alım yok; çıkılan hisseye 2 saat girmeme; 10 günde %4 zarar ettiren hisseyi 5 gün kilitleme;
  8 işlem günü kıpırdamayan pozisyonu satma.

## Gerçek veriyle test (binde 2 komisyon, 5.000 TL, her gün o günkü en likit 120 hisse)

Değerlendirme 25.11.2026 kapanışında biter; robot o tarihten sonrasını görmeden ayarlandı. Sonuçlar küçük
farklara duyarlı olduğu için her ayar farklı başlangıç tarihleriyle denendi.

| Başlangıç → 25.11.2026 | Robot (savunmalı) | Savunmasız | BIST100 al-tut |
|---|---|---|---|
| 15 Şubat 2024 | **+%131,4** | +%123,7 | +%16,5 |
| 15 Nisan 2024 | +%134,6 | +%121,1 | +%9,6 |
| 17 Haziran 2024 | +%49,4 | +%44,1 | +%0,7 |
| 16 Eylül 2024 | +%73,2 | +%67,8 | +%10,3 |
| 1 Temmuz 2025 | +%36,7 | +%29,2 | +%6,3 |
| 1 Eylül 2025 | +%15,0 | +%22,9 | −%5,7 |
| 8 Eylül 2026 (düşüş dönemi) | **+%0,1** | −%3,5 | −%24,6 |
| 22 Eylül 2026 (düşüş dönemi) | **+%1,3** | −%2,1 | −%19,4 |

Faiz fonunun Yahoo'da 1 saatlik verisi 23 Haziran 2025'te başlıyor; öncesinde savunma devreye giremediği için
2024 başlangıçlı satırlardaki fark 2025 ortasından sonra oluşuyor. Kapanan savunma işlemlerinin kendi kârı
(komisyon düşülmüş) her uzun dönem başlangıcında artıda: 331–574 TL. 1 Eylül 2025 başlangıcında toplam sonucun geride
kalması, fona ayrılan nakit yüzünden bazı hisse alımlarının değişmesinden.

15 Şubat 2024 başlangıcında yıllara göre: 2024 +%14,7 · 2025 +%35,6 · 2026 +%48,8 (BIST100: +%7,9 · +%13,8 · −%5,9).

Aynı kurallarla tek bir zaman diliminde işlem yapınca: 1 dk (30 Ekim–25 Kasım) −%4,3 · 5 dk (8 Eylül–25 Kasım)
−%21,6, 556 işlemde 890 TL komisyon · 1 saat −%44 · 4 saat −%34 · günlük −%23 (2024–2026). Kısa zaman
dilimlerinde kazanç komisyona gidiyor; birden çok zaman diliminin aynı yönü göstermesini beklemek gürültüyü
süzüyor. En büyük iyileştirmeleri "8 gün kıpırdamayan pozisyondan çık" kuralı ve sıkı BIST100 süzgeci getirdi.
Geçmiş sonuçlar geleceği garanti etmez.

## Klasördeki dosyalar

| Dosya | Ne işe yarar |
|---|---|
| BASLAT.bat | Paneli tarayıcıda açar |
| bulut/calistir.py | Bulut robotu (GitHub Actions'ta çalışır) |
| robot/ | Motor, veri, portföy ve panel kodu |
| testler/ | Birim testleri, canlı = tek sefer eşitlik testi, gerçek veri analizi |
| YEREL_ROBOT.bat | (İsteğe bağlı) robotu bilgisayarda yerel olarak çalıştıran eski program |
