# -*- coding: utf-8 -*-
"""Savunma modu testi: BIST100 düşüş trendindeyken boştaki para altın / faiz fonuna gidiyor mu,
toparlanınca satılıyor mu, muhasebe ve kalıcılık doğru mu?"""
import json
import os
import sys
from datetime import date, datetime

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from robot import ayarlar as A  # noqa: E402
from robot.konsey import Konsey  # noqa: E402
from robot.rapor import panel_verisi  # noqa: E402
from robot.veri import VeriYoneticisi, TZ  # noqa: E402
import sentetik  # noqa: E402
from test_motor import kontrol, SEMBOLLER  # noqa: E402


def main():
    simdi_tarih = date(2026, 11, 24)
    simdi = datetime(2026, 11, 24, 21, 0, tzinfo=TZ).timestamp()
    vy = VeriYoneticisi("/tmp/bist_test_cache_sv", log=lambda *a: None)
    for i, s in enumerate(SEMBOLLER + ["XU100", "GLDTR", "OPTLR"]):
        r5, r1 = sentetik.uret(s, date(2024, 6, 3), simdi_tarih, tohum=i + 7, endeks=(s == "XU100"),
                               fiyat0=50 + 20 * i)
        if s == "OPTLR":      # faiz fonu: her gün düzenli artan, dalgasız fiyat
            f0 = None
            for rows in (r5, r1):
                for j, r in enumerate(rows):
                    if r[1] is None:
                        continue
                    f0 = f0 or r[0]
                    v = 10.0 * (1 + 0.0015) ** ((r[0] - f0) / 86400.0)
                    rows[j] = (r[0], v, v * 1.0001, v * 0.9999, v, 1e6) + tuple(r[6:])
        vy.ham_ata(s, {"5m": r5, "1h": r1}, kaynak="sentetik")
    tum = SEMBOLLER + ["GLDTR", "OPTLR"]
    seriler = {s: vy.seriler(s, simdi) for s in tum}
    endeks = vy.seriler("XU100", simdi)
    hata = []
    sonuc = {}
    for ad, fark in (("kapali", {"savunma": False, "aciga_satis": False}),
                     ("acik", {"savunma": True, "aciga_satis": False, "savunma_altin": "GLDTR", "savunma_bant": 0.0}),
                     ("varsayilan", {"savunma": True, "aciga_satis": False}),
                     ("engel", {"savunma": True, "aciga_satis": False, "savunma_altin": "GLDTR", "savunma_kosul": "engel"}),
                     ("kisa", {"aciga_satis": True, "kisa_evren": 8, "giris_esigi": 0.2}),
                     ("kisa_kapali", {"aciga_satis": False, "kisa_evren": 8, "giris_esigi": 0.2})):
        ayar = A.dogrula(dict(dict(strateji="konsey", max_pozisyon_yuzde=20.0, max_acik_pozisyon=5, gunluk_min_islem=0), **fark,
                              hisseler=SEMBOLLER, evren="liste", simulasyon_gun=365))
        k = Konsey(ayar)
        if ad.startswith("kisa"):
            k.KISA_YASAK = []          # sentetik verinin düşüş dönemi yasak aylarına denk geliyor
        k.hazirla(seriler, endeks)
        k.son_T = simdi - 365 * 86400
        k.calistir()
        p = k.portfoyler["konsey"]
        sv = [x for x in p.islemler if x.get("savunma")]
        hisse_fon = [x for x in p.islemler if x["sembol"] in ("GLDTR", "OPTLR") and not x.get("savunma")]
        golge_fon = [x for g, gp in k.portfoyler.items() for x in gp.islemler if g != "konsey" and x["sembol"] in ("GLDTR", "OPTLR")]
        print("%-6s özk=%9.2f işlem=%4d savunma işlemi=%3d (altın %d, faiz %d) açık savunma=%s" % (
            ad, p.ozkaynak(), len(p.islemler), len(sv), sum(1 for x in sv if x["sembol"] == "GLDTR"),
            sum(1 for x in sv if x["sembol"] == "OPTLR"), [s for s, ps in p.poz.items() if ps.get("savunma")]))
        if hisse_fon or golge_fon:
            hata.append("%s: fonlar hisse gibi alındı (%d / gölge %d)" % (ad, len(hisse_fon), len(golge_fon)))
        if ad in ("kapali",) and sv:
            hata.append("kapalıyken savunma işlemi var")
        kisa = [x for x in p.islemler if x.get("kisa")]
        if ad == "kisa":
            ac = [x for x in kisa if x["yon"] == "AÇIĞA SAT"]
            kap = [x for x in kisa if x["yon"] == "GERİ AL"]
            print("   açığa satış: %d açılış, %d kapanış, K/Z %.2f, ödünç ücreti %.2f" % (
                len(ac), len(kap), sum(x["kz"] for x in kap), sum(x.get("odunc", 0) for x in kap)))
            for x in kisa[:4]:
                print("   ", datetime.fromtimestamp(x["T"], TZ).strftime("%d.%m.%Y %H:%M"), x["yon"], x["sembol"],
                      x["fiyat"], x["sebep"], x.get("kz", ""))
            if not ac:
                hata.append("açığa satış hiç yapılmadı")
            for x in kap:   # K/Z = adet × (giriş - çıkış) - iki komisyon - ödünç ücreti
                gir = next(y for y in ac if y["sembol"] == x["sembol"] and y["T"] == x["giris_T"])
                bek = x["adet"] * (x["giris_fiyat"] - x["fiyat"]) - x["komisyon"] - gir["komisyon"] - x["odunc"]
                if abs(bek - x["kz"]) > 0.05 + x["adet"] * 0.0001:   # fiyatlar 4 haneye yuvarlı
                    hata.append("açığa satış K/Z hatalı: %s beklenen %.2f" % (x, bek))
                    break
            if Konsey(ayar).kisa_serbest(datetime(2026, 4, 1, tzinfo=TZ).timestamp()):
                hata.append("SPK yasak dönemi tanımlı değil")
            if any(sym in p.poz and ps.get("kisa") for sym, ps in p.poz.items()) and not k._endeks_gunluk_ust(k.son_T) is False:
                pass
        elif kisa:
            hata.append("%s: açığa satış kapalıyken açığa satış var" % ad)
        if ad not in ("kapali", "kisa_kapali") and not ad.startswith("kisa") and not sv:
            hata.append("%s: hiç savunma işlemi yok" % ad)
        # savunma alımları yalnız koşul varken; satışlar sebepli
        for x in sv:
            if x["yon"] == "SAT" and not x["sebep"].startswith("Savunma"):
                hata.append("savunma pozisyonu stopla satıldı: %s" % x)
                break
        # aynı anda en fazla bir savunma varlığı
        acik = set()
        for x in sorted(p.islemler, key=lambda x: x["T"]):
            if not x.get("savunma"):
                continue
            if x["yon"] == "AL":
                acik.add(x["sembol"])
                if len(acik) > 1:
                    hata.append("aynı anda iki savunma varlığı")
                    break
            else:
                acik.discard(x["sembol"])
        h = kontrol(k, ayar)
        hata += ["%s: %s" % (ad, x) for x in h]
        # hisse sınırı savunma hariç sayılır
        if p.hisse_sayisi() > ayar["max_acik_pozisyon"]:
            hata.append("hisse sınırı aşıldı")
        # kalıcılık
        d = json.loads(json.dumps(k.to_dict()))
        k2 = Konsey.from_dict(d, ayar)
        k2.hazirla(seriler, endeks)
        k2.calistir()
        if abs(k2.portfoyler["konsey"].ozkaynak() - p.ozkaynak()) > 1e-6:
            hata.append("%s: geri yükleme sonrası özkaynak farklı" % ad)
        pv = panel_verisi(k, ayar, "simulasyon")
        json.dumps(pv, ensure_ascii=False)
        sonuc[ad] = p.ozkaynak()
        if ad == "acik":
            ornek = [x for x in sv][:4]
            for x in ornek:
                print("   ", datetime.fromtimestamp(x["T"], TZ).strftime("%d.%m.%Y %H:%M"), x["yon"], x["sembol"], x["sebep"])
    print("HATALAR:", hata if hata else "yok")
    if not hata:
        print("TAMAM: savunma testi geçti")
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(main())
