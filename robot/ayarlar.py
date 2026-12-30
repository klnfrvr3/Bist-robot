# -*- coding: utf-8 -*-
"""Ayarlar: varsayılanlar + ayarlar.json."""
from __future__ import annotations

import copy
import json
import os

# BIST 30 — 1 Ekim–31 Aralık 2026 dönemi (DSTKF çıktı, TRMET girdi)
BIST30 = ["AEFES", "AKBNK", "ASELS", "ASTOR", "BIMAS", "EKGYO", "ENKAI", "EREGL", "FROTO", "GARAN",
          "GUBRF", "ISCTR", "KCHOL", "KRDMD", "MGROS", "PETKM", "PGSUS", "SAHOL", "SASA", "SISE",
          "TAVHL", "TCELL", "THYAO", "TOASO", "TRALT", "TRMET", "TTKOM", "TUPRS", "VAKBN", "YKBNK"]

# BIST 50 canlı okunamazsa kullanılan yedek: 29.12.2026 listesi (TradingView) + 1 Ocak 2027'de girecekler (ENJSA, SARKY, SKBNK).
# Asıl kaynak robot/evren.py endeks_hisseleri(): her gün canlı okunur.
BIST30_YEDEK = BIST30 + ["HALKB"]      # HALKB 1 Ocak 2027'de giriyor (ASTOR çıkıyor)
BIST50_YEDEK = """AEFES AKBNK AKSEN ALARK ASELS ASTOR BIMAS BRSAN BTCIM CANTE CCOLA CIMSA CVKMD CWENE DOAS ECILC EKGYO ENERY ENKAI
    EREGL FROTO GARAN GLRMK GUBRF HALKB HEKTS ISCTR KCHOL KRDMD MAVI MGROS OYAKC PETKM PGSUS SAHOL SASA SISE TAVHL TCELL THYAO
    TOASO TRALT TRMET TSKB TTKOM TUPRS TURSG ULKER VAKBN YKBNK ENJSA SARKY SKBNK""".split()

TUM_TF = ["1m", "5m", "15m", "1h", "2h", "4h", "1d"]

# Kullanıcının belirlediği sabitler: komisyon her alış ve satışta binde 2'dir, değişmez.
SABIT = {"komisyon_binde": 2.0, "bsmv_dahil": False, "min_komisyon_tl": 0.0}

VARSAYILAN = {
    # Al-sat kararını veren yöntem. secici: bütün payların günlük geçmişiyle her gece yeniden eğitilen sıralama modeli
    # (robot/secici.py). konsey: eski gösterge oylaması (gerçekçi emir gerçekleşmesiyle uzun dönemde zarar ettiği için bırakıldı).
    "strateji": "secici",
    # 22.12.2026: kullanıcı isteğiyle 5 hisseden tek hisseye ve paranın tamamına geçildi. Testte ortalama kazanç değişmiyor
    # (günde ~+%0,32), dalgalanma büyüyor: +%3 ve üstü günler %8 -> %22, -%3 ve altı %4 -> %17, en büyük düşüş %45 -> %65.
    "secici_adet": 1,                  # aynı anda en fazla hisse
    "secici_hareket": 0.25,            # puana eklenen hareketlilik ağırlığı (20 günlük oynaklık sırası; 0 = kapalı)
    "secici_hacim": 0.25,              # puana eklenen hacim ağırlığı (TL ciro sırası; 0 = kapalı)
    # Kısa vade (25.12.2026, kullanıcı isteği): önce BIST100'ün o günkü yönü; artıdaysa alım, belirgin ekside ise açığa satış.
    # Her işlem en çok 2 işlem günü tutulur (giriş günü + ertesi gün 17:30). Testte 2 gün sınırı ve açığa satış getiriyi düşürdü.
    "secici_max_gun": 2,               # 0 = süre sınırı yok (yön kuralı yalnız alım için, bkz. secici_yon_kapisi)
    # TERS (25.12.2026, kullanıcı isteği): alacağı yerde açığa satar, açığa satacağı yerde alır. False = normal yön.
    # Testte açık ara kötü: günde -0,41 / -0,37 % (normal -0,12 / -0,09); masraf iki yönde de ödenir, tersi ayna gibi kazandırmaz.
    # 25-30.12.2026 arasında açıktı; kullanıcı kapattı.
    "secici_ters": False,
    # Bu endeksin hisseleriyle işlem yapılmaz (kullanıcı isteği, 29.12.2026): 30, 50 ya da 0 (kapalı). Gerçekte açığa satış yalnız
    # BIST 50'de serbest: BIST 50 dışındaki açığa satışlar yalnız sanal parada mümkündür.
    "secici_haric_endeks": 30,
    "secici_her_gun": True,            # boş gün yok: 11:15'te BIST ya da tahmin eksideyse açığa satılır, ikisi de değilse alınır
    # ertesi gün eldeki hisse (20 dk kesintisiz) bu sıranın dışındaysa hemen en iyi hisseye geçilir ve 2 gün yeniden başlar.
    # Daha sık geçiş testte masraf yüzünden zarar ettirdi (3: -0,18, 30: -0,06, 100: -0,02, geçişsiz: -0,03 %/gün). 0 = kapalı
    "secici_gecis_sira": 100,
    "secici_kisa_gecis_sira": 100,     # açığa satışta aynısı: hisse en zayıf 100'ün dışındaysa en zayıfa geç (liste BIST 30 iken 10'du)
    "secici_yon_tahmin": True,         # yön: BIST100'ün 2 günlük tahmini (robot/yon.py); yukarı + BIST artıda -> al
    "secici_yon_esik": 0.5,            # tahmin bunun altına (eksi) inerse açığa sat (1 = olağan güçte tahmin)
    "secici_kisa_yon": 0.5,            # BIST100 bu kadar % ve daha çok eksideyken hemen açığa sat (tahmin yukarı olsa da); daha az eksideyse 11:15'te
    # BIST 30 hisselerinden modelin en zayıf bulduğu açığa satılır (hacme göre ilk 50 yeni halka arzları da içeriyordu)
    "secici_kisa": True,
    "secici_kisa_evren": 50,           # BIST30 listesi içinden en likit en çok bu kadar hisse
    "secici_kisa_cikis": 30,           # hisse en zayıf bu kadar hissenin dışına çıkınca geri alınır
    "secici_kisa_stop_yuzde": 7.0,     # açığa satışta stop: girişten bu kadar % yukarıda
    "secici_cikis_sira": 300,          # hisse puan sırasında bu sıranın altına düşünce satılır (denetim seans boyunca, her dakika)
    "secici_cikis_ayni_gun": 300,      # alındığı gün satmak için sıra bunun altına düşmeli (0: alındığı gün satılmaz)
    "secici_sabir_dk": 20,             # sıra eşiğin altında bu kadar dakika kalırsa satılır (anlık oynama satış yaptırmasın)
    "secici_stop_yuzde": 7.0,          # alıştan bu kadar % aşağıda sat (BIST yön kuralıyla birlikte %15'ten iyi çıktı)
    # Kâr koruma: kâr iz_bas'ı geçince stop, görülen en yüksek fiyatın iz kadar altından takip eder
    "secici_iz_bas_yuzde": 5.0,
    "secici_iz_yuzde": 4.0,           # 0 = kapalı
    "secici_yon_kapisi": True,         # yalnız BIST100 o gün artıdayken al (testte iki dönemde de getiriyi artırdı, düşüşü azalttı)
    "secici_hedef_yuzde": 0.0,         # sabit kâr hedefi yok (0): yükseliş sürdükçe tutulur, dönünce kâr koruma satar
    "secici_gen_zayif": 0.35,          # hisselerin bu orandan azı 50 günlük ortalamasının üstündeyse piyasa zayıf
    "secici_gen_dip": 0.10,
    "secici_pay_orta": 1.0,            # zayıf piyasada sermayenin yatırılan kısmı (5 hisseyken 0.8)
    "secici_pay_dip": 1.0,             # çok zayıf piyasada (5 hisseyken 0.5)
    "baslangic_sermayesi": 5000.0,     # TL — kullanıcının tek girdisi
    "komisyon_binde": 2.0,             # her alış ve satışta işlem tutarının binde 2'si (sabit)
    "bsmv_dahil": False,
    "min_komisyon_tl": 0.0,
    "kayma_yuzde": 0.05,               # emir başına fiyat kayması (%)
    "evren": "tum",                    # tum: tüm BIST (YİP hariç, likiditeye göre) | liste: aşağıdaki liste
    "evren_max_hisse": 120,            # 'tum' modunda en likit kaç hisse
    "min_gunluk_hacim_tl": 10000000.0, # 'tum' modunda asgari günlük işlem hacmi (TL)
    "hisseler": BIST30,
    "endeks": "XU100",
    "veri_kaynagi": "otomatik",        # otomatik | yahoo | borsapy
    # Zaman dilimi ağırlıkları (başlangıç). Gerçek veriyle Şubat 2024 - Kasım 2026 testinde en iyi sonuç:
    # kararlar 15 dk / 1 s / 2 s / 4 s oylarından, emir ve stop takibi 5 dk barlarda, ağırlıkların %25'i son
    # 60 günde kazandıran zaman dilimine kayar. 5 dk ve günlük yalnız gölge portföyde yarışır (oy vermez);
    # tek başına 1 dk ve 5 dk işlem binde 2 komisyonla zarar ettirdi.
    "zaman_dilimleri": {"15m": 0.15, "1h": 0.25, "2h": 0.25, "4h": 0.35},
    "golge_tfler": ["5m", "1d"],       # oy vermeyip yalnız gölge portföyde yarışan zaman dilimleri
    "taban_tf": "5m",                  # emirler bu barın açılışında gerçekleşir, stoplar bu barda izlenir
    "tf_adaptif": True,
    "tf_pencere_gun": 60,
    "tf_adaptif_pay": 0.25,            # ağırlığın ne kadarı son performansa göre değişsin (0-1)
    # Gerçek veriyle 2024-2026 testinde Ortalamaya Dönüş motoru üç yılın üçünde zarar etti: Konsey'de oy kullanmaz,
    # gölge portföyde izlenmeye devam eder.
    "aktif_motorlar": ["trend", "supertrend", "kirilim", "momentum"],
    "adaptif_agirlik": True,
    "adaptif_pencere_gun": 20,
    "giris_esigi": 0.30,
    "cikis_esigi": -0.10,
    "islem_basina_risk_yuzde": 2.0,    # 12. tur: riski artırmak uzun dönemde getiriyi 2-4 kat artırdı (düşüşler de derinleşti)
    "max_pozisyon_yuzde": 35.0,
    "max_acik_pozisyon": 4,
    "atr_zaman_dilimi": "1h",          # stop ve lot hesabında kullanılan ATR
    "stop_atr_kat": 1.5,
    "iz_suren_atr_kat": 2.0,
    "basabas_atr_kat": 0.75,
    "gunluk_zarar_limiti_yuzde": 3.0,
    "endeks_filtresi": True,
    "kap_analizi": True,               # KAP bildirimlerini gün sonunda analiz edip puana ekle
    "kap_agirlik": 0.2,                # en güçlü olumlu/olumsuz bildirim puanı en fazla ±20 kaydırır
    "kap_sure_gun": 3,                 # bildirim etkisi 1 gün tam, 3. günün sonunda sıfır
    "serbest_esik": 0.0,               # >0: BIST100 engelliyken de puanı bu eşiği geçen hisselerde AL / açığa satış
    # Piyasa süzgeci (gerçek veri testi: dört farklı başlangıçta ortalama getiri +%70 -> +%82, ortalama en
    # büyük düşüş -%25 -> -%13, Eylül-Kasım 2026 düşüşünde kayıp -%13 -> -%2,5)
    "endeks_gunluk_filtre": False,     # BIST100 günlük EMA50 altındayken yeni alım yok
    "endeks_siki": True,               # BIST100 4s EMA50 üstü VE 1s Supertrend yukarı (10. tur: gevşetmek zararlı)
    "ayi_max_pozisyon": 2,             # BIST100 günlük EMA50 altındayken aynı anda en fazla 2 hisse
    "ayi_alim_yok": False,             # BIST100 günlük EMA50 altındayken hiç hisse alma
    # Savunma: düşüş piyasasında boştaki para altın fonuna (kendi trendi yukarıysa) ya da faiz fonuna
    "savunma": False,                  # kullanıcı isteği: borsa dışına (fonlara) çıkılmaz
    "savunma_altin": "",               # altın fonu (ör. GLDTR); testte tutarlı katkı vermediği için kapalı
    "savunma_nakit": "OPTLR",          # BIST TLREF (gecelik faiz) endeksi borsa yatırım fonu
    "savunma_kosul": "ayi",            # ayi: BIST100 günlük EMA50 altında; engel: ayrıca endeks süzgeci alımı engellerken
    "savunma_bant": 0.02,              # savunmadan çıkış için BIST100'ün EMA50'yi bu oran kadar aşması (0,01 = %1)
    "savunma_rezerv": 1.0,             # düşüşte izin verilen hisse alımları için ayrılan nakdin katı
    # Açığa satış (deneme): düşüş piyasasında BIST 50 hisselerinde ödünç alıp satma
    "aciga_satis": True,               # kullanıcı isteği: düşüş piyasasında açığa satış
    "kisa_max_pozisyon": 3,            # aynı anda en fazla açığa satış pozisyonu (testte 2den iyi)
    "kisa_derinlik": 0.0,              # >0: yalnız BIST100 günlük EMA50'nin bu oran kadar altındayken (0,05 = %5)
    "kisa_evren": 50,
    "kisa_genis": False,               # True: düşüşte 4s EMA50 altı YA DA 1s ST aşağı yeter (10. tur: zararlı)
    "gunluk_min_islem": 0,             # >0: günde en az N işlem (14. tur: zorlamak zarar yazdırdı, kapalı)
    "gunluk_min_saat": 620,            # dakika (10:20: seansın ilk verisi gelir gelmez)
    "odunc_yillik_yuzde": 6.0,         # ödünç pay ücreti (Takasbank'ta BIST 50 için çoğunlukla yıllık %3-5)
    "goreli_guc_filtresi": True,       # yalnız son dönemde BIST100'den güçlü hisseleri al
    "ana_evren": 0,                    # >0 ve dinamik_evren'den küçükse: en likit bu kadar hisse normal eşikle işlem görür,
    "dis_esik": 0.0,                   # geri kalanlarda yalnız puanı bu eşiği geçen (çok güçlü) sinyallerle alım yapılır
    "dinamik_evren": 0,                # >0: her gün o günkü (geçmiş 20 gün hacmine göre) en likit N hisse
    # Korumalar (Freqtrade'in StoplossGuard / MaxDrawdown / CooldownPeriod / LowProfitPairs fikirleri)
    "korumalar": True,
    "koruma_stop_sayi": 3,             # son 24 saatte bu kadar stop olursa
    "koruma_stop_bekle_saat": 4,       # ... bu kadar saat yeni alım yok
    "koruma_dd_yuzde": 8.0,            # son 10 günün zirvesinden bu kadar düşüş varsa o gün yeni alım yok
    "koruma_dd_gun": 10,
    "koruma_bekleme_saat": 2,          # bir hisseden çıkınca aynı hisseye bu kadar saat girme
    "koruma_dusuk_kar_yuzde": -4.0,    # bir hissede son 10 günde toplam bu kadar zarar ettiyse 5 gün o hisseye girme
    # Durgun pozisyon (Freqtrade ROI tablosu fikri): bu kadar işlem günü geçti ve kâr riskin yarısına
    # ulaşmadıysa çık, parayı daha iyi fırsata aktar
    "gun_ici": True,                   # kullanıcı isteği: gün içinde açılan her pozisyon aynı gün kapanır
    "acilis_bekle": 0,                 # dakika (ör. 630 = 10:30): bu saatten önce yeni pozisyon açılmaz
    "gun_ici_son_giris": 1020,         # dakika: 17:00'den sonra yeni pozisyon açılmaz
    "gun_ici_kapat": 1065,             # dakika: 17:45 mumunda gün sonu kapanışı
    "gun_ici_kosul": "kar",            # kar: gün sonunda kârdakiler kapanır, zarardakiler stop/sinyalle yönetilir (14. tur)
    "kar_al_r": 0.0,                   # >0: fiyat giriş ± bu kadar R'ye (R = giriş-stop arası) ulaşınca kârı al
    "durgun_gun": 8,
    "durgun_r": 0.5,
    "tavan_taban": True,               # tavana kilitli hisse alınmış, tabana kilitli hisse satılmış sayılmaz
    "likidite_kaymasi": True,          # sığ hissede ek fiyat kayması
    "rejim_filtresi": True,
    "min_islem_tl": 1000.0,
    "simulasyon_gun": 365,
    "port": 8765,
    "yenileme_sn": 300,
}

SAYISAL = {k for k, v in VARSAYILAN.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
MANTIKSAL = {k for k, v in VARSAYILAN.items() if isinstance(v, bool)}


def yol(kok):
    return os.path.join(kok, "ayarlar.json")


def yukle(kok):
    a = copy.deepcopy(VARSAYILAN)
    try:
        with open(yol(kok), "r", encoding="utf-8") as f:
            a.update(json.load(f))
    except FileNotFoundError:
        kaydet(kok, a)
    except Exception:
        pass
    return dogrula(a)


def kaydet(kok, a):
    tmp = yol(kok) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(a, f, ensure_ascii=False, indent=2)
    os.replace(tmp, yol(kok))


def dogrula(a):
    """Panelden gelen değerleri tür ve aralık olarak temizle."""
    out = copy.deepcopy(VARSAYILAN)
    for k, v in a.items():
        if k not in VARSAYILAN:
            continue
        if k in SAYISAL:
            try:
                v = float(str(v).replace(",", "."))
            except (TypeError, ValueError):
                continue
            if isinstance(VARSAYILAN[k], int):
                v = int(round(v))
        elif k in MANTIKSAL:
            v = v in (True, "true", "1", 1, "on", "evet")
        elif k == "hisseler":
            if isinstance(v, str):
                v = v.replace(",", " ").replace(";", " ").split()
            v = [s.strip().upper().replace(".IS", "") for s in v if s and s.strip()]
            v = list(dict.fromkeys(v))
            if not v:
                continue
        elif k == "zaman_dilimleri":
            try:
                v = {tf: max(0.0, float(x)) for tf, x in (v or {}).items() if tf in TUM_TF}
            except Exception:
                continue
            v = {tf: x for tf, x in v.items() if x > 0}
            if sum(v.values()) <= 0:
                continue
        elif k == "aktif_motorlar":
            from .motorlar import MOTORLAR as _M
            v = [m for m in (v or []) if m in _M] or list(_M)
        elif k == "atr_zaman_dilimi":
            v = v if v in TUM_TF else "4h"
        elif k == "golge_tfler":
            v = [tf for tf in (v or []) if tf in TUM_TF]
        elif k == "taban_tf":
            v = v if v in ("1m", "5m", "15m", "1h") else "5m"
        elif k == "evren":
            v = v if v in ("tum", "liste") else "tum"
        elif k in ("veri_kaynagi",):
            v = v if v in ("otomatik", "yahoo", "borsapy") else "otomatik"
        elif k in ("savunma_altin", "savunma_nakit"):
            v = str(v or "").strip().upper().replace(".IS", "")
        elif k == "savunma_kosul":
            v = v if v in ("ayi", "engel") else "ayi"
        elif k == "strateji":
            v = v if v in ("secici", "konsey") else "secici"
        elif k == "endeks":
            v = str(v).strip().upper() or "XU100"
        out[k] = v
    out.update(SABIT)
    # mantıklı sınırlar
    out["baslangic_sermayesi"] = max(1000.0, out["baslangic_sermayesi"])
    out["komisyon_binde"] = min(max(0.0, out["komisyon_binde"]), 50.0)
    out["kayma_yuzde"] = min(max(0.0, out["kayma_yuzde"]), 5.0)
    out["max_acik_pozisyon"] = min(max(1, out["max_acik_pozisyon"]), 30)
    out["max_pozisyon_yuzde"] = min(max(1.0, out["max_pozisyon_yuzde"]), 100.0)
    out["islem_basina_risk_yuzde"] = min(max(0.1, out["islem_basina_risk_yuzde"]), 10.0)
    out["simulasyon_gun"] = min(max(5, out["simulasyon_gun"]), 1100)
    out["yenileme_sn"] = min(max(60, out["yenileme_sn"]), 3600)
    for k in ("secici_hareket", "secici_hacim"):        # yüksek ağırlık modeli ezer; testte zarar ettirdi
        out[k] = min(max(0.0, out[k]), 1.0)
    out["evren_max_hisse"] = min(max(5, out["evren_max_hisse"]), 600)
    out["min_gunluk_hacim_tl"] = max(0.0, out["min_gunluk_hacim_tl"])
    out["giris_esigi"] = min(max(0.0, out["giris_esigi"]), 1.0)
    out["cikis_esigi"] = min(max(-1.0, out["cikis_esigi"]), out["giris_esigi"])
    return out
