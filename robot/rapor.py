# -*- coding: utf-8 -*-
"""Kâr/zarar tabloları (günlük, haftalık, aylık, yıllık) ve performans istatistikleri."""
from __future__ import annotations

import math
import time
from datetime import date

from .motorlar import MOTORLAR, MOTOR_BILGI
from .veri import tarih_str, yerel

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim",
         "Kasım", "Aralık"]
GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def _r(x, n=2):
    return round(float(x), n)


def _tarih(s):
    y, m, d = (int(p) for p in s.split("-"))
    return date(y, m, d)


def gun_satirlari(p):
    out = []
    for k in sorted(p.gunler):
        g = dict(p.gunler[k])
        dt = _tarih(k)
        g["kz"] = _r(g["son"] - g["bas"])
        g["kz_yuzde"] = _r((g["son"] / g["bas"] - 1) * 100, 3) if g["bas"] else 0.0
        g["gun_adi"] = GUNLER[dt.weekday()]
        iy, iw, _ = dt.isocalendar()
        g["hafta"] = "%04d-H%02d" % (iy, iw)
        g["ay"] = "%04d-%02d" % (dt.year, dt.month)
        g["yil"] = "%04d" % dt.year
        out.append(g)
    return out


def _topla(satirlar, anahtar, etiket_f):
    gruplar = {}
    sira = []
    for g in satirlar:
        k = g[anahtar]
        if k not in gruplar:
            gruplar[k] = []
            sira.append(k)
        gruplar[k].append(g)
    out = []
    for k in sira:
        gs = gruplar[k]
        bas, son = gs[0]["bas"], gs[-1]["son"]
        out.append({
            "anahtar": k, "etiket": etiket_f(k, gs), "bas": bas, "son": son,
            "kz": _r(son - bas), "kz_yuzde": _r((son / bas - 1) * 100, 3) if bas else 0.0,
            "komisyon": _r(sum(g["komisyon"] for g in gs)),
            "gerceklesen": _r(sum(g["gerceklesen"] for g in gs)),
            "islem": sum(g["islem"] for g in gs), "kazanan": sum(g["kazanan"] for g in gs),
            "kaybeden": sum(g["kaybeden"] for g in gs), "gun_sayisi": len(gs),
            "ilk": gs[0]["tarih"], "son_gun": gs[-1]["tarih"],
        })
    return out


def _hafta_etiket(k, gs):
    a, b = _tarih(gs[0]["tarih"]), _tarih(gs[-1]["tarih"])
    yil, h = k.split("-H")
    if a.month == b.month:
        aralik = "%d–%d %s" % (a.day, b.day, AYLAR[a.month - 1])
    else:
        aralik = "%d %s – %d %s" % (a.day, AYLAR[a.month - 1][:3], b.day, AYLAR[b.month - 1][:3])
    return "%s. hafta (%s %s)" % (int(h), aralik, yil)


def _ay_etiket(k, gs):
    y, m = k.split("-")
    return "%s %s" % (AYLAR[int(m) - 1], y)


def tablolar(p):
    gunler = gun_satirlari(p)
    return {
        "gunler": gunler,
        "haftalar": _topla(gunler, "hafta", _hafta_etiket),
        "aylar": _topla(gunler, "ay", _ay_etiket),
        "yillar": _topla(gunler, "yil", lambda k, gs: k),
    }


def istatistik(p):
    satislar = [t for t in p.islemler if "kz" in t]          # kapanan işlemler (satış / açığa satışı geri alma)
    kazanc = [t["kz"] for t in satislar if t["kz"] > 0]
    kayip = [t["kz"] for t in satislar if t["kz"] <= 0]
    gunler = [p.gunler[k] for k in sorted(p.gunler)]
    zirve = p.sermaye
    mdd = 0.0
    getiriler = []
    onceki = p.sermaye
    for g in gunler:
        zirve = max(zirve, g["son"])
        if zirve > 0:
            mdd = min(mdd, g["son"] / zirve - 1)
        if onceki > 0:
            getiriler.append(g["son"] / onceki - 1)
        onceki = g["son"]
    sharpe = None
    if len(getiriler) >= 10:
        ort = sum(getiriler) / len(getiriler)
        sd = math.sqrt(sum((x - ort) ** 2 for x in getiriler) / (len(getiriler) - 1))
        if sd > 0:
            sharpe = ort / sd * math.sqrt(252)
    ozk = p.ozkaynak()
    yillik = None
    if len(gunler) >= 20 and ozk > 0:
        yillik = ((ozk / p.sermaye) ** (252.0 / len(gunler)) - 1) * 100
    return {
        "ozkaynak": _r(ozk), "toplam_kz": _r(ozk - p.sermaye),
        "toplam_yuzde": _r((ozk / p.sermaye - 1) * 100, 2),
        "islem": len(p.islemler), "kapanan": len(satislar),
        "isabet": _r(len(kazanc) / len(satislar) * 100, 1) if satislar else None,
        "kar_faktoru": _r(sum(kazanc) / abs(sum(kayip)), 2) if kayip and sum(kayip) != 0 else None,
        "ort_kazanc": _r(sum(kazanc) / len(kazanc)) if kazanc else None,
        "ort_kayip": _r(sum(kayip) / len(kayip)) if kayip else None,
        "max_dusus": _r(mdd * 100, 2), "sharpe": None if sharpe is None else _r(sharpe, 2),
        "yillik_getiri": None if yillik is None else _r(yillik, 2),
        "komisyon": _r(sum(t["komisyon"] for t in p.islemler)),
        "gun_sayisi": len(gunler),
    }


class _Donem:
    """Gölge portföyün yalnız gerçek portföy başladıktan sonraki kısmı (istatistik için)."""

    def __init__(self, p, bas_T):
        d0 = tarih_str(bas_T)
        self.gunler = {k: v for k, v in p.gunler.items() if k >= d0}
        self.islemler = [t for t in p.islemler if t["T"] >= bas_T]
        ilk = min(self.gunler) if self.gunler else None
        self.sermaye = self.gunler[ilk]["bas"] if ilk else p.sermaye
        self._ozk = p.ozkaynak()

    def ozkaynak(self):
        return self._ozk


def istatistik_donem(p, bas_T):
    return istatistik(p if not bas_T else _Donem(p, bas_T))


def _egri_donem(noktalar, bas_T, sermaye):
    if not bas_T:
        return noktalar
    n = [x for x in noktalar if x[0] >= bas_T]
    if not n or not n[0][1]:
        return n
    f = sermaye / n[0][1]
    return [[t, round(v * f, 2)] for t, v in n]


def _seyrek(noktalar, maks=700):
    if len(noktalar) <= maks:
        return noktalar
    adim = len(noktalar) / float(maks)
    out = [noktalar[int(i * adim)] for i in range(maks)]
    out[-1] = noktalar[-1]
    return out


def _karar(sk, p, sym, ayar, endeks_ok=True):
    s = sk.get("konsey")
    if s is None:
        return "VERİ YOK"
    if sym in p.bekleyen:
        return "EMİR: " + {"AC": "AÇIĞA SAT"}.get(p.bekleyen[sym]["yon"], p.bekleyen[sym]["yon"])
    if sym in p.poz:
        return "SAT" if s <= ayar["cikis_esigi"] else "TUT"
    if s >= ayar["giris_esigi"]:
        if not sk.get("rejim"):
            return "AL sinyali · rejim engeli"
        if not endeks_ok:
            return "AL sinyali · BIST100 engeli"
        if p.donmus:
            return "AL sinyali · zarar freni"
        if p.bekleme.get(sym) == p.gun:
            return "AL sinyali · bugün stop oldu"
        T = sk.get("T") or 0
        kor = p.koruma_engel(T) if hasattr(p, "koruma_engel") else None
        if kor:
            return "AL sinyali · " + kor
        if hasattr(p, "kilitli") and p.kilitli(sym, T):
            return "AL sinyali · hisse beklemede"
        n = p.hisse_sayisi() if hasattr(p, "hisse_sayisi") else len(p.poz) + p.bekleyen_al()
        if n >= int(ayar["max_acik_pozisyon"]):
            return "AL sinyali · pozisyon sınırı"
        if p.boyut(sk.get("fiyat"), (sk.get("atrs") or {}).get(p.atr_tf) or sk.get("atr"), sym) <= 0:
            return "AL sinyali · nakit yetersiz"
        return "AL"
    return "BEKLE"


PUAN_NEDEN = {"tavan": "Tavana yakın: alınmaz", "taban": "Tabana yakın: alınmaz", "hacim": "Hacmi düşük: alınmaz",
              "yeni": "Yeni halka arz: geçmişi kısa, alınmaz", "durgun": "Bugün işlem görmedi: alınmaz",
              "cokmus": "Yıllık zirvesinden %80'den fazla düştü: riskli, alınmaz",
              "haric": "BIST 30 / 50 hissesi: işlem yapılmaz",
              "pompa": "Aralıksız tırmanış: ani çöküş riski, alınmaz"}


def _cikis(ayar):
    """Eldeki hissenin satılacağı sıra: kısa vadede geçiş sırası, değilse çıkış sırası."""
    g = int(ayar.get("secici_gecis_sira", 0) or 0) if int(ayar.get("secici_max_gun", 0) or 0) else 0
    return g or int(ayar.get("secici_cikis_sira", 50))


def _karar_ters(x, p, sym, dusus, yon):
    """Ters kural: x, secici.ters_puan'dan geçmiş satır (sira: en zayıflık, ksira: en iyilik sırası)."""
    if sym in p.bekleyen:
        return "EMİR: " + {"AC": "AÇIĞA SAT"}.get(p.bekleyen[sym]["yon"], p.bekleyen[sym]["yon"])
    if sym in p.poz:
        return "AÇIĞA SATILDI: tut" if p.poz[sym].get("kisa") else "ELDE"
    if x["neden"]:
        return PUAN_NEDEN.get(x["neden"], "Alınmaz")
    if dusus and (x.get("ksira") or 99) <= 10:
        return "TERS: AÇIĞA SATIŞ adayı (en iyi %d.)" % x["ksira"]
    if yon and x["sira"] <= 10:
        return "TERS: AL adayı (en zayıf %d.)" % x["sira"]
    return "Aday değil"


def _karar_secici(x, p, sym, ayar, dusus=False, yon=True):
    if ayar.get("secici_ters") and int(ayar.get("secici_max_gun", 0) or 0):
        k = x.get("_ters")
        return _karar_ters(k, p, sym, dusus, yon) if k else "—"
    K, cik = int(ayar.get("secici_adet", 5)), _cikis(ayar)
    if sym in p.bekleyen:
        return "EMİR: " + {"AC": "AÇIĞA SAT"}.get(p.bekleyen[sym]["yon"], p.bekleyen[sym]["yon"])
    if sym in p.poz and p.poz[sym].get("kisa"):
        return "AÇIĞA SATILDI: tut" + (" (en zayıf %d.)" % x["ksira"] if x.get("ksira") else "")
    if sym in p.poz:
        return "TUT (sıra %d)" % x["sira"] if x["sira"] <= cik or x["neden"] == "tavan" else "SAT (sıra %d)" % x["sira"]
    if x["neden"]:
        return PUAN_NEDEN.get(x["neden"], "Alınmaz")
    if dusus:                                     # düşüş trendinde alım yok, en zayıflar açığa satılır
        return "AÇIĞA SATIŞ adayı (en zayıf %d.)" % x["ksira"] if (x.get("ksira") or 99) <= 10 else "BIST düşüşte: alım yok"
    if x["sira"] <= max(K * 4, 20):
        return "AL adayı (sıra %d)" % x["sira"] + ("" if yon else " · BIST artıya geçince")
    return "Sıra %d / %d" % (x["sira"], x["n"])


def _gerekceli(k, p):
    """Pozisyon listesi; gerekçesi kaydedilmemiş (eski) pozisyonlarda giriş anındaki puanlar yeniden hesaplanır."""
    L = p.pozisyon_listesi()
    for x in L:
        if x.get("gerekce") or x.get("savunma") or (hasattr(k, "secici_mi") and k.secici_mi()):
            continue
        ps = p.poz.get(x["sembol"])
        sebep = next((t["sebep"] for t in reversed(p.islemler) if t["sembol"] == x["sembol"] and t["yon"] in ("AL", "AÇIĞA SAT")), "")
        tur = ("gunun_kisa" if x.get("kisa") else "gunun") if sebep.startswith("Günün") else ("kisa" if x.get("kisa") else "sinyal")
        try:
            T0 = ps["T"]
            sk = k._skor(x["sembol"], T0, ps["giris"]) if x["sembol"] in k.veri else None
            if sk:
                g = k.gerekce(sk, tur, T0)
                g["yeniden"] = True
                x["gerekce"] = g
        except Exception:
            pass
    return L


def _ort_tutma(p):
    """Kapanan işlemlerin ortalama tutma süresi (saat) ve kazananların ortalama kârı (%)."""
    k = [t for t in p.islemler if "kz" in t and t.get("sure_saat") is not None]
    if not k:
        return None
    kaz = [t["kz_yuzde"] for t in k if t["kz"] > 0]
    return {"adet": len(k), "saat": round(sum(t["sure_saat"] for t in k) / len(k), 1),
            "kazanan_yuzde": round(sum(kaz) / len(kaz), 2) if kaz else None}


def _secici_ozet(k, ayar):
    from .secici import pay_orani, yon_acik, yon_karar
    pi = getattr(k, "secici_piyasa", None) or {}
    T = getattr(k, "secici_T", None)
    mg = int(ayar.get("secici_max_gun", 0) or 0)
    if mg:                                        # kısa vade: yön o günkü BIST100 değişiminden
        y = yon_karar(pi, ayar, k.kisa_serbest(time.time()))
        pi = dict(pi, dusus=y < 0)
        yon = y > 0
    else:
        yon = yon_acik(pi, ayar)
    return {"haric": int(ayar.get("secici_haric_endeks", 0) or 0), "ters": bool(mg and ayar.get("secici_ters")), "max_gun": mg, "kisa_yon": float(ayar.get("secici_kisa_yon", 0.5) or 0), "T": T, "zaman": yerel(T).strftime("%d.%m.%Y %H:%M") if T else None, "gen50": pi.get("gen50"), "gen1": pi.get("gen1"),
            "pay": pay_orani(pi.get("gen50"), ayar), "adet": int(ayar.get("secici_adet", 5)), "cikis": _cikis(ayar), "her_gun": bool(ayar.get("secici_her_gun")),
            "kisa_gecis": int(ayar.get("secici_kisa_gecis_sira", 0) or 0),
            "stop": float(ayar.get("secici_stop_yuzde", 15) or 0), "hedef": float(ayar.get("secici_hedef_yuzde", 0) or 0),
            "ayni_gun": int(ayar.get("secici_cikis_ayni_gun", 0) or 0), "sabir": int(ayar.get("secici_sabir_dk", 0) or 0),
            "dusus": bool(ayar.get("secici_kisa") and pi.get("dusus") and k.kisa_serbest(time.time())), "kisa": bool(ayar.get("secici_kisa")),
            "yon": yon, "kapi": bool(ayar.get("secici_yon_kapisi")), "xr1": pi.get("xr1"), "yon2": pi.get("yon2") if ayar.get("secici_yon_tahmin") else None,
            "yon_esik": float(ayar.get("secici_yon_esik", 0.5) or 0),
            "iz_bas": float(ayar.get("secici_iz_bas_yuzde", 0) or 0), "iz": float(ayar.get("secici_iz_yuzde", 0) or 0),
            "kisa_stop": float(ayar.get("secici_kisa_stop_yuzde", 8)), "kisa_cikis": int(ayar.get("secici_kisa_cikis", 25)),
            "hareket": float(ayar.get("secici_hareket", 0) or 0), "hacim": float(ayar.get("secici_hacim", 0) or 0),
            "sabah": bool(pi.get("sabah")), "hisse": len(getattr(k, "secici_puan", None) or {})}


def panel_verisi(k, ayar, mod, durum=None):
    p = k.portfoyler["konsey"]
    t = tablolar(p)
    st = istatistik(p)
    gunler = t["gunler"]
    bugun = gunler[-1] if gunler else None
    hafta = t["haftalar"][-1] if t["haftalar"] else None
    ay = t["aylar"][-1] if t["aylar"] else None
    yil = t["yillar"][-1] if t["yillar"] else None
    ozet = dict(st)
    ozet.update({
        "nakit": _r(p.nakit), "poz_degeri": _r(p.poz_degeri()), "acik_poz": len(p.poz),
        "sermaye": p.sermaye,
        "bugun_tarih": bugun["tarih"] if bugun else None,
        "bugun_kz": bugun["kz"] if bugun else 0.0, "bugun_yuzde": bugun["kz_yuzde"] if bugun else 0.0,
        "hafta_kz": hafta["kz"] if hafta else 0.0, "hafta_yuzde": hafta["kz_yuzde"] if hafta else 0.0,
        "ay_kz": ay["kz"] if ay else 0.0, "ay_yuzde": ay["kz_yuzde"] if ay else 0.0,
        "yil_kz": yil["kz"] if yil else 0.0, "yil_yuzde": yil["kz_yuzde"] if yil else 0.0,
        "zarar_freni": p.donmus,
        "baslangic": yerel(getattr(k, "islem_bas_T", None) or k.baslangic_T).strftime("%d.%m.%Y %H:%M") if (getattr(k, "islem_bas_T", None) or k.baslangic_T) else None,
        "son_bar": yerel(k.son_T).strftime("%d.%m.%Y %H:%M") if k.son_T else None,
    })
    if k.endeks_noktalar:
        ozet["endeks_yuzde"] = _r((k.endeks_noktalar[-1][1] / p.sermaye - 1) * 100, 2)

    islemler = []
    for x in reversed(p.islemler[-1500:]):
        y = dict(x)
        y["zaman"] = yerel(x["T"]).strftime("%d.%m.%Y %H:%M")
        y["tarih"] = yerel(x["T"]).strftime("%Y-%m-%d")
        islemler.append(y)

    sinyaller = []
    fonlar = getattr(k, "savunma_set", set())
    for sym in sorted(k.son_skorlar):
        if sym in fonlar:
            continue
        sk = k.son_skorlar[sym]
        sinyaller.append({
            "sembol": sym, "fiyat": sk.get("fiyat"), "konsey": None if sk.get("konsey") is None else _r(sk["konsey"], 3),
            "tf": {tf: (None if v is None else _r(v, 3)) for tf, v in (sk.get("tf") or {}).items()},
            "motor": {m: (None if v is None else _r(v, 3)) for m, v in (sk.get("motor") or {}).items()},
            "rejim": sk.get("rejim"), "karar": _karar(sk, p, sym, ayar, getattr(k, "son_endeks_ok", True)),
            "kap": round(float(sk.get("kap") or 0), 2) or None,
            "zaman": yerel(sk["T"]).strftime("%d.%m %H:%M") if sk.get("T") else None,
        })
    for sym, sk in sorted((getattr(k, "ek_skorlar", None) or {}).items()):
        if sym in k.son_skorlar or sym in fonlar:
            continue
        sinyaller.append({
            "sembol": sym, "fiyat": sk.get("fiyat"), "konsey": None if sk.get("konsey") is None else _r(sk["konsey"], 3),
            "tf": {tf: (None if v is None else _r(v, 3)) for tf, v in (sk.get("tf") or {}).items()},
            "motor": {m: (None if v is None else _r(v, 3)) for m, v in (sk.get("motor") or {}).items()},
            "rejim": sk.get("rejim"), "karar": "Robotun işlem listesi dışında (düşük hacim) · yalnız puan",
            "kap": round(float(sk.get("kap") or 0), 2) or None,
            "zaman": yerel(sk["T"]).strftime("%d.%m %H:%M") if sk.get("T") else None, "dis": True,
        })
    if hasattr(k, "secici_mi") and k.secici_mi():
        # seçici: gösterilen puan, robotun gerçekten kullandığı sıralama puanıdır; gösterge skorları yalnız bilgi sütunu
        var = {r["sembol"]: r for r in sinyaller}
        puan = getattr(k, "secici_puan", None) or {}
        if ayar.get("secici_ters") and int(ayar.get("secici_max_gun", 0) or 0):
            from .secici import ters_puan
            t_ = ters_puan(puan)
            puan = {s: dict(x, _ters=t_[s]) for s, x in puan.items()}
        pz = yerel(k.secici_T).strftime("%d.%m %H:%M") if getattr(k, "secici_T", None) else None
        dusus, yon = [_secici_ozet(k, ayar)[x] for x in ("dusus", "yon")]
        yeni = []
        for sym in sorted(set(var) | set(puan)):
            r, x = var.get(sym) or {"sembol": sym, "tf": {}, "motor": {}, "rejim": None, "kap": round(float(k._kap(sym, time.time())), 2) or None}, puan.get(sym)
            r = dict(r, konsey=k.robot_puani(sym), dis=False)
            if x:
                r.update(fiyat=x["fiyat"], sira=x["sira"], n=x["n"], beklenti=x["b"], neden=x["neden"], oz=x["oz"], zaman=pz,
                         karar=_karar_secici(x, p, sym, ayar, dusus, yon))
            else:
                r["karar"] = "Puan bekleniyor"
            yeni.append(r)
        sinyaller = yeni
    sinyaller.sort(key=lambda r: -(r["konsey"] if r["konsey"] is not None else -9))

    aktif = set(ayar.get("aktif_motorlar") or MOTORLAR)
    top = sum(w for m, w in k.agirlik.items() if m in aktif) or 1.0
    agirlik_n = {m: (w / top if m in aktif else 0.0) for m, w in k.agirlik.items()}
    bas_T = getattr(k, "islem_bas_T", None)
    motorlar = []
    for ad in ["konsey"] + MOTORLAR:
        pp = k.portfoyler[ad]
        bilgi = MOTOR_BILGI.get(ad, {"ad": "Konsey (motor oyları x zaman dilimleri)", "aile": "Birleşik",
                                     "nasil": "", "kar": ""})
        motorlar.append({"kod": ad, "bilgi": bilgi, "ist": istatistik(pp) if ad == "konsey" else istatistik_donem(pp, bas_T),
                         "agirlik": None if ad == "konsey" else _r(agirlik_n.get(ad, 0) * 100, 1)})

    sermaye = p.sermaye
    egri = {ad: _seyrek(pp.noktalar if ad == "konsey" else _egri_donem(pp.noktalar, bas_T, sermaye))
            for ad, pp in k.portfoyler.items()}
    egri["endeks"] = _seyrek(k.endeks_noktalar)

    from .konsey import TF_AD
    tf_liste = []
    onsel = k._tf_onsel() if hasattr(k, "_tf_onsel") else {}
    for tf in getattr(k, "oy_tfler", []):
        gp = k.portfoyler.get("tf_" + tf)
        tf_liste.append({"kod": tf, "ad": TF_AD.get(tf, tf), "agirlik": _r(k.tf_agirlik.get(tf, 0) * 100, 1),
                         "onsel": _r(onsel.get(tf, 0) * 100, 1),
                         "ist": istatistik_donem(gp, bas_T) if gp is not None else None,
                         "acik": len(gp.poz) if gp is not None else 0})

    bekleyen = [{"sembol": s, "yon": e["yon"], "adet": e["adet"], "sebep": e["sebep"],
                 "zaman": yerel(e["T"]).strftime("%d.%m %H:%M"), "skor": e.get("skor"), "gerekce": e.get("gerekce")}
                for s, e in p.bekleyen.items()]

    ozet["endeks_ok"] = getattr(k, "son_endeks_ok", True)
    return {"mod": mod, "ozet": ozet, "gunler": gunler, "haftalar": t["haftalar"], "aylar": t["aylar"],
            "yillar": t["yillar"], "pozisyonlar": _gerekceli(k, p), "bekleyen": bekleyen,
        "iptaller": [dict(x, zaman=yerel(x["T"]).strftime("%d.%m.%Y %H:%M"), emir_zaman=yerel(x["emir_T"]).strftime("%d.%m.%Y %H:%M"))
                     for x in reversed(getattr(p, "iptaller", [])[-30:])], "ort_tutma": _ort_tutma(p),
            "islemler": islemler, "sinyaller": sinyaller, "motorlar": motorlar, "egri": egri,
            "agirlik": {m: _r(w * 100, 1) for m, w in agirlik_n.items()},
            "zaman_dilimleri": tf_liste,
            "tf_gecmis": (getattr(k, "tf_agirlik_gecmis", None) or [])[-120:],
            "koruma": {"engel": p.koruma_engel(k.son_T or 0) if hasattr(p, "koruma_engel") else None,
                       "kilitli": sorted(s for s, t in getattr(p, "kilit", {}).items() if t > (k.son_T or 0))},
            "savunma": k.savunma_durumu() if hasattr(k, "savunma_durumu") else None,
            "secici": _secici_ozet(k, ayar) if hasattr(k, "secici_mi") and k.secici_mi() else None,
            "durum": durum or {}}
