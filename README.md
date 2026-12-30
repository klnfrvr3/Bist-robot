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

Gece gündüz açıktır; kimsenin başlatması ya da kontrol etmesi gerekmez.

- **Seansta (10:15–18:10):** her dakika bütün hisseleri yeniden puanlar, elindekini denetler, gerekirse satıp yenisini alır.
- **Akşam ve gece:** KAP bildirimlerini okur, grafikleri yeniler, modelini günün kapanışıyla yeniden eğitir.
- **Kendi kendine onarım:** GitHub bir çalışmayı en çok 6 saat yaşatır; sırada hep bir yedek bekler ve çalışma bittiği ya da
  çöktüğü an devralır (~2 dakika). Seansta puanlar 12 dakika yenilenemezse robot modelini yeniden kurar, düzelmezse kendini
  yeniden başlatır; ana döngü donarsa ayrı bir nöbetçi kapatıp yedeğe devreder. Panelde o gün kaç kez denetlediği yazar.

Veri ücretsiz kaynaklardan (Yahoo, TradingView) ~15 dakika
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
- **Ters kural (`secici_ters`) kapalı:** 25-30 Aralık 2026 arasında denendi, kullanıcı isteğiyle kapatıldı.
- **BIST 30 hariç (`secici_haric_endeks`: 30, 50 ya da 0; 29 Aralık 2026'dan beri):** BIST 30 hisseleri ne alınır ne açığa satılır;
  BIST 50'nin kalan 20 hissesi ve diğer hisseler serbest. Liste her gün TradingView'den okunur, okunamazsa yedek liste kullanılır.
  Gerçek borsada açığa satış yalnız BIST 50'de serbest: diğerlerinde açığa satış yalnız sanal parada mümkündür.
- **Önce BIST100'ün 2 günlük yön tahmini (`robot/yon.py`, 25 Aralık 2026'dan beri):** endeksin ve bütün hisselerin geçmişiyle her
  gece eğitilen üç küçük model, bugünkü açılışla birlikte önümüzdeki 2 günü tahmin eder. Tahmin yukarı ve BIST artıdaysa en
  iyi puanlı hisse alınır. **BIST kötüyse açığa satılır:** BIST %0,5 ve daha çok eksideyse (tahmin yukarı olsa da) ya da tahmin
  belirgin aşağıysa hemen, hafif eksideyse 11:15'te; hisse, BIST 30 dışında modelin en zayıf bulduğudur. Açığa satış yasaksa ve
  BIST eksideyse beklenir. Açık işlem BIST dönünce ters çevrilmez; stop, kâr koruma, geçiş ve süre kurallarıyla kapanır.
  Tahmin kurulamazsa BIST'in o anki değişimine bakılır (artıda al, %0,5 ve daha çok ekside açığa sat).
- **Boş gün yok (`secici_her_gun`):** 11:15'te BIST ya da tahmin eksideyse açığa satılır, değilse alınır.
  Stop / kâr koruma çalışan gün yeniden girilmez; yeni işlem ertesi sabah.
- **Daha iyi hisseye geçiş:** eldeki hisse 20 dakika boyunca ilk 100'ün (açığa satışta en zayıf 100'ün) dışında kalırsa satılır,
  hemen en iyisine geçilir ve 2 gün yeniden başlar. Alındığı gün sınır 300, 17:00'den sonra geçiş yok.
- **En çok 2 işlem günü:** her işlem giriş günü + ertesi gün 17:30'da kapatılır (`secici_max_gun`). Kilitli hisse açılınca kapatılır.
- **Hacim ve hareket tercihi:** model puanına, son 20 günün TL cirosuna ve oynaklığına göre sıralamadan 0,25'er ağırlık
  eklenir (`secici_hacim`, `secici_hareket`; 0 = kapalı). Modelin beğendikleri arasında tercih yapar, modelin yerine geçmez.
- **Alış:** sıradaki en iyi hisse, paranın tamamıyla (22 Aralık 2026 öğleden sonra kullanıcı isteğiyle; önce 5 hisseydi). Yer boşaldığı
  anda, 10:15-17:55 arası her dakika alınabilir. Tavana / tabana yakın, günlük
  hacmi 10 milyon TL altında, 60 günden yeni, düşük oynaklıkla aralıksız tırmanan, yıllık zirvesinden
  %80'den fazla düşmüş ve olumsuz KAP bildirimi olan hisse alınmaz.
- **Satış:** 24 Aralık 2026'dan beri seans boyunca her dakika bakılır (önce saatte birdi). Sırası 20 dakika boyunca ilk
  300'ün dışında kalan hisse satılır (önce 150'ydi; "al ve bekle" isteğiyle gevşetildi); alındığı gün ilk bir saat satılmaz. Alıştan %7 aşağıda stop (o gün yeniden
  alınmaz). Sabit kâr hedefi yok: kâr %5'i geçince zirve izlenir, zirveden %4 gerileyince satılır (açığa satışta tersi).
- **Sabah:** 10:15-11:15 arası kararlar dün akşamın puanıyla verilir. İlk dakikaların fiyat ve hacmi puanı bozuyor: ilk
  saati kendi puanıyla yönetmek testte günlük ortalamayı %0,29'dan %0,24'e indirdi, akşam puanıyla düşüş olmadı.
- **Sermaye:** tamamı tek hissede. (5 hisseli ayarda 5 eşit parçaydı ve zayıf piyasada paranın %80'i, çok zayıfta %50'si yatırılırdı.)
- **Gerçekleşme:** tavana kilitli hisse alınmış, tabana kilitli hisse satılmış sayılmaz. Komisyon binde 2, ayrıca hacme
  göre %0,07-0,55 fiyat kayması. Açığa satışta yıllık %6 ödünç ücreti sayılır.
- Eski yöntem (`strateji: "konsey"`, gösterge oylaması) kodda durur, kullanılmaz.

## Gerçek veriyle test

Model her dönemde yalnız o tarihten önceki veriyle eğitildi; bugün Yakın İzleme Pazarı'na düşmüş paylar da testte vardır.
Borsadan tamamen çıkmış paylar yoktur, bu sonuçları olduğundan biraz iyi gösterir.

**Tek hisse ile 5 hisse (Şubat 2024 – Aralık 2026, 704 işlem günü):**

| | Tek hisse, sürekli denetim (şimdiki) | Tek hisse, saatlik denetim (22-23 Aralık) | 5 hisse, zayıf piyasada %80 |
|---|---|---|---|
| Toplam | +%1.991 | +%410 | +%706 |
| Günlük ortalama | +%0,52 | +%0,32 | +%0,32 |
| +%3 ve üstü günler | %23 | %22 | %8 |
| −%3 ve altı günler | %15 | %17 | %4 |
| En büyük düşüş | %65 | %65 | %45 |
| Son 6 ay | −%42 | −%44 | −%20 |

Tek hissede sonuç birkaç işleme bağlıdır. Aynı sürekli denetim 2-8 hisseyle denenince saatlik denetimle aynı çıkıyor
(1, 2, 3, 4, 5, 6 ve 8 hissenin ortalaması günde %0,29'a karşı %0,29). Yani yukarıdaki +%1.991 büyük ölçüde şanstır,
beklenti olarak alınmamalı. Test saatlik adımlıdır; 20 dakikalık bekleme ayrıca son 59 günün 10 dakikalık verisinde denendi.

**Hacim / hareket tercihi ve bekleme (`testler/secici_gecmis.py`, 2019 – Aralık 2026, günlük veri):**
Yukarıdaki tablodan ayrı ve daha temkinli bir testtir: emir ertesi gün açılışta gerçekleşir. Şansın payını azaltmak için
1.-12. sıradaki adayla kurulan 12 ayrı tek hisselik portföyün ortalamasıdır (günlük bileşik getiri).

| Ayar | İşlem | 2019-2023 | 2024-2026 | Son 6 ay | Ort. en büyük düşüş 2024-26 |
|---|---|---|---|---|---|
| Önceki: yalnız model, çıkış 150 | 368 | +%0,40 | +%0,08 | −%0,55 | %67 |
| Yalnız model, çıkış 300 | 203 | +%0,36 | +%0,17 | −%0,44 | %64 |
| Hacim + hareket 0,25, çıkış 300 | 203 | +%0,23 | +%0,13 | −%0,90 | %73 |

Hacim ve hareket tercihi kullanıcı isteğidir; getiriyi artırmadı, dalgalanmayı büyüttü. Yalnız hacim ve harekete bakmak
(modelsiz) iki dönemde de kaybettirdi. 12 portföyden biri son 6 ayda üst üste tabana kilitlenen hisselerde **−%99** yaptı:
kilitli hisse satılamadığı için %15 stop buna karşı korumaz.

**Yön kapısı, stop ve kâr koruma (aynı test, hacim + hareket açık):**

| Ayar | 2019-2023 | 2024-2026 | Son 6 ay | Ort. en büyük düşüş 2024-26 |
|---|---|---|---|---|
| Stop %15, hedef %30 | +%0,18 | +%0,12 | −%0,78 | %74 |
| BIST artıdayken al | +%0,21 | +%0,24 | −%0,11 | %57 |
| BIST artıdayken al, stop %7, kâr koruma 15/10 (süre sınırı yok) | +%0,26 | +%0,27 | −%0,08 | %53 |

Günlerin %47'si artıda biter. Yirmiye yakın ayar denenip aralarından seçildi; gerçek sonuç bundan düşük beklenmeli. Testte yön
yalnız açılışta bakılır, canlıda gün boyu (15 dk gecikmeli). 2026'da ortalama yaklaşık sıfırdır (+%0,01).

**En çok 2 gün tutma ve iki yönlü işlem (kullanıcı isteği; aynı test):**

| Ayar | 2019-2023 | 2024-2026 | Son 6 ay |
|---|---|---|---|
| **Şimdiki: normal yön, BIST 30 dışı (açığa satışların çoğu gerçekte yasak)** | +%0,18 | +%0,15 | +%0,44 |
| Aynısı, açığa satış yalnız BIST 50'nin BIST 30 dışındaki 20 hissesi (gerçekte mümkün) | −%0,15 | −%0,01 | −%0,11 |
| Aynısı, açığa satış yerine nakit (gerçekte mümkün) | +%0,05 | +%0,04 | −%0,14 |
| TERS kural, BIST 30 dışı | −%1,09 | %0,00 | −%0,03 |
| TERS kural, yalnız BIST 50'nin BIST 30 dışındaki 20 hissesi | −%0,51 | −%0,65 | −%0,73 |
| TERS kural, BIST 50 dışı | −%1,09 | %0,00 | −%0,02 |
| Normal yön, BIST 50 dışı (açığa satışı gerçekte yasak) | +%0,20 | +%0,15 | +%0,49 |
| TERS kural, yalnız BIST 30 | −%0,54 | −%0,46 | −%0,41 |
| Normal yön: her gün işlemde, BIST ya da tahmin eksideyse açığa satış + geçiş | −%0,10 | −%0,08 | −%0,17 |
| Her gün işlemde, yön yalnız tahminden + geçiş | −%0,02 | −%0,01 | −%0,58 |
| Her gün işlemde, geçiş yok | −%0,01 | −%0,01 | −%0,69 |
| Boş gün olabilir: tahmin yukarı + BIST artıda al, tahmin belirgin aşağı açığa sat | +%0,05 | +%0,04 | −%0,06 |
| Boş gün olabilir, açığa satış yok | +%0,07 | +%0,02 | −%0,12 |
| Tahminsiz: BIST artıda al, %0,5+ ekside açığa sat | +%0,01 | −%0,06 | −%0,16 |
| Tahminsiz, açığa satış yok | +%0,03 | +%0,01 | −%0,14 |

Tahminle alım başına ortalama +%0,34, açığa satış başına −%0,03; tahminsiz +%0,24 ve −%0,87. Yön tahmini ileriye dönük testte
"yukarı" dediği günlerin %57'sinde (2019-23) ve %50'sinde (2024-26), "belirgin aşağı" dediklerinin %52 ve %59'unda tuttu (yalnız
120 ve 44 gün). Kural yaklaşık 18 seçenek arasından bu test üzerinde seçildi: gerçek sonuç daha düşük çıkabilir. Boş gün
bırakmamak son 6 ayı belirgin kötüleştirdi. Geçiş eşiği (2024-26, günlük): ilk 3 −%0,18, ilk 10 −%0,10, ilk 30 −%0,06, ilk 100 −%0,02,
geçişsiz −%0,03 (bu denemede yalnız belirgin aşağı tahminde açığa satıldı). Günlük test gün içindeki 11:15 beklemesini ölçemez. 2 günde bir al-sat maliyeti kazancın
çoğunu alıyor. 1-2 günlük ufukla ayrı eğitilen model daha iyi çıkmadı; 27 tekil fiyat / hacim davranışının hiçbiri BIST 30'da
açığa satışı kârlı yapmadı. (Bugünkü BIST 30 listesinin geçmişe uygulanması açığa satışı biraz kötü gösterir.)

**BIST düşüş trendindeyken (aynı test, hacim + hareket açık):**

| Ne yapılsın | 2019-2023 | 2024-2026 | Son 6 ay |
|---|---|---|---|
| Alıma devam | +%0,18 | +%0,12 | −%0,78 |
| Nakitte bekle | +%0,17 | +%0,05 | −%0,71 |
| Açığa sat, %8 stop (kapatıldı) | +%0,15 | +%0,07 | −%0,58 |

**Düzeltme (24 Aralık 2026):** bu tablo "en likit 50 hisse" ile hesaplandı; içinde KARCL gibi yeni halka arzlar da vardı ve
bunlar gerçekte açığa satılamayabilir. Yalnız bugünkü BIST 30 listesiyle sonuç daha kötü: +%0,08 / −%0,04 / −%0,70, açığa satış
başına ortalama yaklaşık −%0,8. (Bugünkü listeyi geçmişe uygulamak açığa satışı olduğundan biraz kötü gösterir.)
BIST 30 listesi `robot/ayarlar.py` içindedir ve üç ayda bir elle güncellenmelidir.

Açığa satış kullanıcı isteğidir. Uzun dönemde getiriyi biraz düşürdü, BIST'in çoğunlukla düştüğü son 6 ayda kaybı azalttı ama
kâra çevirmedi. Testte yasak dönemleri de açık sayılmıştır. ("Alıma devam" satırı üstteki tablodan biraz farklıdır: stop
günü yeniden alım kuralı ayrıdır.)

**Hacmi artan hisseler (2019 – 2026, her gün 1 alış, 3 gün tutma, maliyet dahil):**

| Seçim | İşlem başına ortalama | Kazanan |
|---|---|---|
| Robotun ilk sıradaki hissesi | +%1,52 | %55 |
| Rastgele hisse | −%0,21 | %43 |
| Hacmi olağanın en az 2 katı olanların en iyi puanlısı | −%0,37 | %45 |
| Hacmi olağanına göre en çok artan hisse | −%1,89 | %35 |

En çok artanı almak sekiz yılın sekizinde de kaybettirdi; ilk 5-30 dakikada girmek, gün içinde satmak ya da yalnız bu
hisselerle ayrı model eğitmek sonucu değiştirmedi. Bu yüzden robot hacim patlamasını alış nedeni saymaz (panelde
"Hacmi artan" sıralamasıyla izlenebilir).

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
