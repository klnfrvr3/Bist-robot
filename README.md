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

## Strateji (22 Aralık 2026'dan beri)

- **Puan:** robot her gece Yahoo'nun günlük geçmişiyle (2007'den bugüne, 620 pay) kendini yeniden eğitir ve her hisse
  için "önümüzdeki 2-3 günde diğer hisselerden ne kadar iyi gider?" sorusunu cevaplar (`robot/secici.py`). Seans içinde
  dakikada bir, TradingView'in 15 dk gecikmeli fiyat, yüksek-düşük ve hacmiyle bütün hisseler yeniden puanlanır.
- **Alış:** sıradaki en iyi hisse, paranın tamamıyla (22 Aralık 2026 öğleden sonra kullanıcı isteğiyle; önce 5 hisseydi). İlk saat (veri saatiyle 11:00'e kadar) alış yapılmaz. Tavana / tabana yakın, günlük
  hacmi 10 milyon TL altında, 60 günden yeni, düşük oynaklıkla aralıksız tırmanan, yıllık zirvesinden
  %80'den fazla düşmüş ve olumsuz KAP bildirimi olan hisse alınmaz.
- **Satış:** her saat bakılır; ilk 100 sıradan çıkan hisse (alındığı gün hariç) satılır. Alıştan %15 aşağıda stop, %30
  yukarıda kâr al.
- **Sermaye:** tamamı tek hissede. (5 hisseli ayarda 5 eşit parçaydı ve zayıf piyasada paranın %80'i, çok zayıfta %50'si yatırılırdı.)
- **Gerçekleşme:** tavana kilitli hisse alınmış, tabana kilitli hisse satılmış sayılmaz. Komisyon binde 2, ayrıca hacme
  göre %0,07-0,55 fiyat kayması. Açığa satış yok (18 yıllık testte para kaybettirdi).
- Eski yöntem (`strateji: "konsey"`, gösterge oylaması) kodda durur, kullanılmaz.

## Gerçek veriyle test

Model her dönemde yalnız o tarihten önceki veriyle eğitildi; bugün Yakın İzleme Pazarı'na düşmüş paylar da testte vardır.
Borsadan tamamen çıkmış paylar yoktur, bu sonuçları olduğundan biraz iyi gösterir.

**Tek hisse ile 5 hisse (Şubat 2024 – Aralık 2026, 704 işlem günü):**

| | Tek hisse, paranın tamamı (şimdiki) | 5 hisse, zayıf piyasada %80 |
|---|---|---|
| Toplam | +%410 | +%706 |
| Günlük ortalama | +%0,32 | +%0,32 |
| +%3 ve üstü günler | %22 | %8 |
| −%3 ve altı günler | %17 | %4 |
| En büyük düşüş | %65 | %45 |
| Son 6 ay | −%44 | −%20 |

**5 hisseli ayarın dönemleri:**

| Dönem (saatlik veri, gerçekçi emir) | Robot | BIST100 | Günlük ortalama |
|---|---|---|---|
| Şubat 2024 – Aralık 2026 | +%706 | +%18 | +%0,32 |
| 2025 başı – Aralık 2026 | +%296 | +%12 | +%0,30 |
| 2026 başı – Aralık 2026 | +%56 | −%2 | +%0,21 |
| Temmuz 2026 – Aralık 2026 | **−%21** | −%21 | −%0,17 |

En büyük ara düşüş %45 (Eylül-Ekim 2026). Günlerin %57'si kârlı, %18'i +%2'nin üstünde, %10'u −%2'nin altında.
"Zirvesinden %80'den fazla düşmüş hisseyi alma" kuralı bu sonuçlar görüldükten sonra eklendi; o kural olmadan aynı test
Şubat 2024'ten beri +%534, son altı ayda −%31 veriyor. Fiyat kayması iki katına çıkarsa toplam +%253'e iniyor.
2008-2026 günlük veri testinde yön aynı (19 yılın 18'i artıda, 2008 −%25).

**Düzeltme:** bu sayfada daha önce yazan eski strateji sonuçları (ör. "+%131") yanlıştı; tavana kilitli hisse alınmış,
tabana kilitli hisse satılmış sayılıyordu. Gerçekçi emirle eski strateji aynı dönemde **−%69** yapıyor.

Denenip bırakılanlar (2008-2026): en çok yükselen 5 hisseyi alıp ertesi gün satmak yılda −%88, en oynak 5 hisseyi tutmak
yılda −%27, aynı modelle her gün al-sat yapmak yılda −%27. Geçmiş sonuçlar geleceği garanti etmez.

## Klasördeki dosyalar

| Dosya | Ne işe yarar |
|---|---|
| BASLAT.bat | Paneli tarayıcıda açar |
| bulut/calistir.py | Bulut robotu (GitHub Actions'ta çalışır) |
| robot/secici.py | Puan modeli: eğitim, canlı puan, alım-satım kararı |
| robot/ | Veri, portföy, eski motor ve panel kodu |
| testler/ | Birim testleri, canlı = tek sefer eşitlik testi, gerçek veri analizi |
| YEREL_ROBOT.bat | (İsteğe bağlı) robotu bilgisayarda yerel olarak çalıştıran eski program |
