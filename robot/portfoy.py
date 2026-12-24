# -*- coding: utf-8 -*-
"""Sanal aracı kurum: nakit, pozisyonlar, emirler, komisyon, stoplar ve günlük kayıtlar."""
from __future__ import annotations

import time

import math
from datetime import timedelta

from .veri import gun_epoch, tarih_str, yerel


def _r(x, n=2):
    return round(float(x), n)


class Portfoy:
    def __init__(self, ad, ayar, sermaye=None):
        self.ad = ad
        self.ayar = ayar
        self.sermaye = float(sermaye if sermaye is not None else ayar["baslangic_sermayesi"])
        self.nakit = self.sermaye
        self.poz = {}            # sym -> pozisyon sözlüğü
        self.bekleyen = {}       # sym -> emir sözlüğü (bir sonraki barın açılışında gerçekleşir)
        self.iptaller = []       # robotun uygun görmeyip iptal ettiği emirler
        self.islemler = []       # gerçekleşen emirler
        self.gunler = {}         # "YYYY-AA-GG" -> günlük kayıt
        self.gun = None
        self.gun_bas = self.sermaye
        self.donmus = False      # günlük zarar freni
        self.bekleme = {}        # sym -> tarih (stop olan hisseye aynı gün tekrar girilmez)
        self.son_fiyat = {}
        self.noktalar = []       # [[T, özkaynak], ...]
        self.bolunme_islenen = []
        self.atr_tf = ayar.get("atr_zaman_dilimi", "4h")   # stop ve lot hesabında kullanılan ATR
        self.koruma_bitis = 0    # bu ana kadar yeni alım yok (korumalar)
        self.koruma_sebep = ""
        self.kilit = {}          # sym -> bu ana kadar o hisseye girme (bekleme / düşük kâr)
        self.gun_sira = 0        # Konsey'in işlem günü sayacı (durgun pozisyon için)

    # ------------------------------------------------------------ maliyetler
    def kom_orani(self):
        oran = float(self.ayar["komisyon_binde"]) / 1000.0
        if self.ayar.get("bsmv_dahil", True):
            oran *= 1.05
        return oran

    def komisyon(self, deger):
        if deger <= 0:
            return 0.0
        return max(deger * self.kom_orani(), float(self.ayar.get("min_komisyon_tl", 0) or 0))

    def kayma(self, sym=None):
        """Temel kayma + likiditeye bağlı ek kayma (sığ hissede alış-satış makası ve fiyat etkisi büyür):
        günlük 50 milyon TL hacimde +%0,10; 10 milyonda ~+%0,22; 500 milyonda ~+%0,03; en fazla +%0,50."""
        k = float(self.ayar.get("kayma_yuzde", 0.05)) / 100.0
        if sym and self.ayar.get("likidite_kaymasi", True):
            h = getattr(self, "likidite", {}).get(sym)
            if h:
                k += min(0.005, 0.001 * math.sqrt(5e7 / max(h, 1e6)))
        return k

    # ------------------------------------------------------------ değerleme
    def poz_degeri(self):
        top = 0.0
        for s, p in self.poz.items():
            f = self.son_fiyat.get(s, p["giris"])
            # açığa satış: yatırılan teminat (giriş değeri) + (giriş - son fiyat) × adet
            top += p["adet"] * (2 * p["giris"] - f) if p.get("kisa") else p["adet"] * f
        return top

    def ozkaynak(self):
        return self.nakit + self.poz_degeri()

    def rezerv(self):
        return sum(e.get("rezerv", 0.0) for e in self.bekleyen.values() if e["yon"] in ("AL", "AC"))

    def hisse_sayisi(self):
        """Savunma varlıkları (altın / faiz fonu) hariç açık pozisyon + bekleyen alım sayısı."""
        n = sum(1 for ps in self.poz.values() if not ps.get("savunma") and not ps.get("kisa"))
        n += sum(1 for e in self.bekleyen.values() if e["yon"] == "AL" and not e.get("savunma"))
        return n

    def kisa_sayisi(self):
        """Açığa satış pozisyonu + bekleyen açığa satış emri sayısı."""
        return sum(1 for ps in self.poz.values() if ps.get("kisa")) + \
            sum(1 for e in self.bekleyen.values() if e["yon"] == "AC")

    def bekleyen_al(self):
        return sum(1 for e in self.bekleyen.values() if e["yon"] == "AL")

    # ------------------------------------------------------------ gün yönetimi
    def gun_kontrol(self, T):
        d = tarih_str(T)
        if d == self.gun:
            return False
        if self.gun is not None and self.gun in self.gunler:
            self.gunler[self.gun]["son"] = _r(self.ozkaynak())
        self.gun = d
        eq = self.ozkaynak()
        self.gun_bas = eq
        self.donmus = False
        self._dusus_freni(T, eq)
        self.gunler[d] = {"tarih": d, "bas": _r(eq), "son": _r(eq), "islem": 0, "al": 0, "sat": 0,
                          "komisyon": 0.0, "gerceklesen": 0.0, "kazanan": 0, "kaybeden": 0}
        return True

    # ------------------------------------------------------------ korumalar
    def _dusus_freni(self, T, eq):
        """MaxDrawdown: son N günün en yüksek gün sonu varlığından X% aşağıdaysa bugün yeni alım yok."""
        a = self.ayar
        if not a.get("korumalar"):
            return
        lim = float(a.get("koruma_dd_yuzde", 0) or 0)
        n = int(a.get("koruma_dd_gun", 10) or 10)
        if lim <= 0 or not self.gunler:
            return
        son_gunler = sorted(self.gunler)[-n:]
        zirve = max(self.gunler[g]["son"] for g in son_gunler)
        if zirve > 0 and (eq / zirve - 1) * 100.0 <= -lim:
            self.koruma_bitis = max(self.koruma_bitis, gun_epoch(T, 23 * 60 + 59))
            self.koruma_sebep = "düşüş freni (%d günde -%%%.1f)" % (n, (1 - eq / zirve) * 100)

    def koruma_engel(self, T):
        """Yeni alım engelli mi? Engelliyse sebebi döndürür."""
        if self.ayar.get("korumalar") and T < self.koruma_bitis:
            return self.koruma_sebep or "koruma"
        return None

    def kilitli(self, sym, T):
        return self.ayar.get("korumalar") and T < self.kilit.get(sym, 0)

    def _koruma_satis(self, sym, T, kz, kz_yuzde, sebep):
        a = self.ayar
        if not a.get("korumalar"):
            return
        bh = float(a.get("koruma_bekleme_saat", 0) or 0)
        if bh > 0:                                                    # CooldownPeriod
            self.kilit[sym] = max(self.kilit.get(sym, 0), T + bh * 3600)
        if kz < 0 and (sebep.startswith("Stop") or sebep.startswith("İz")):   # StoplossGuard
            n = 0
            for t in reversed(self.islemler):
                if t["T"] < T - 86400:
                    break
                if "kz" in t and t["kz"] < 0 and (t["sebep"].startswith("Stop") or t["sebep"].startswith("İz")):
                    n += 1
            if n >= int(a.get("koruma_stop_sayi", 3) or 3):
                self.koruma_bitis = max(self.koruma_bitis, T + float(a.get("koruma_stop_bekle_saat", 4)) * 3600)
                self.koruma_sebep = "%d stop / 24 saat" % n
        lim = float(a.get("koruma_dusuk_kar_yuzde", 0) or 0)
        if lim < 0:                                                   # LowProfitPairs
            top = 0.0
            for t in reversed(self.islemler):
                if t["T"] < T - 10 * 86400:
                    break
                if "kz" in t and t["sembol"] == sym:
                    top += t.get("kz_yuzde", 0.0)
            if top <= lim:
                self.kilit[sym] = max(self.kilit.get(sym, 0), T + 5 * 86400)

    def gun_guncelle(self):
        if self.gun in self.gunler:
            self.gunler[self.gun]["son"] = _r(self.ozkaynak())

    def zarar_freni(self):
        limit = float(self.ayar.get("gunluk_zarar_limiti_yuzde", 3.0) or 0)
        if limit > 0 and self.gun_bas > 0 and not self.donmus:
            if (self.ozkaynak() - self.gun_bas) / self.gun_bas * 100.0 <= -limit:
                self.donmus = True
        return self.donmus

    def nokta(self, T):
        eq = _r(self.ozkaynak())
        if self.noktalar and self.noktalar[-1][0] // 3600 == T // 3600:
            self.noktalar[-1] = [T, eq]
        else:
            self.noktalar.append([T, eq])

    # ------------------------------------------------------------ emir
    def boyut(self, fiyat, atr, sym=None):
        if not fiyat or not atr or atr <= 0:
            return 0
        a = self.ayar
        ozk = self.ozkaynak()
        risk_tl = ozk * float(a["islem_basina_risk_yuzde"]) / 100.0
        mesafe = float(a["stop_atr_kat"]) * atr
        a1 = math.floor(risk_tl / mesafe) if mesafe > 0 else 0
        a2 = math.floor(ozk * float(a["max_pozisyon_yuzde"]) / 100.0 / fiyat)
        kullanilabilir = self.nakit - self.rezerv()
        a3 = math.floor(kullanilabilir / (fiyat * (1 + self.kom_orani() + 2 * self.kayma(sym))))
        adet = max(0, min(a1, a2, a3))
        # asgari işlem tutarı küçük sermayede alımı tamamen engellemesin: en fazla özkaynağın %5'i
        if adet * fiyat < min(float(a.get("min_islem_tl", 1000)), ozk * 0.05):
            return 0
        return adet

    def emir(self, sym, yon, adet, sebep, T, skor=None, fiyat=None, atr=None, savunma=False):
        if adet <= 0 or sym in self.bekleyen:
            return False
        e = {"yon": yon, "adet": int(adet), "sebep": sebep, "T": T, "skor": skor, "atr": atr, "fiyat": fiyat}
        if savunma:
            e["savunma"] = True
        if yon in ("AL", "AC") and fiyat:
            e["rezerv"] = adet * fiyat * (1 + self.kom_orani() + 2 * self.kayma(sym))
        self.bekleyen[sym] = e
        return True

    def iptal(self, sym, T, neden):
        """Bekleyen emri iptal et (gerçekleşmeden önce koşullar bozulduysa)."""
        e = self.bekleyen.pop(sym, None)
        if not e:
            return False
        self.iptaller.append({"T": T, "sembol": sym, "yon": e["yon"], "adet": e["adet"], "emir_sebep": e["sebep"],
                              "emir_T": e["T"], "neden": neden})
        self.iptaller = self.iptaller[-100:]
        return True

    def _kayit(self, T):
        d = tarih_str(T)
        if d not in self.gunler:
            self.gun_kontrol(T)
        return self.gunler[d]

    def _al_gerceklestir(self, sym, e, o, T, atr):
        p = o * (1 + self.kayma(sym))
        adet = e["adet"]
        k = self.komisyon(adet * p)
        if adet * p + k > self.nakit:
            adet = math.floor(self.nakit / (p * (1 + self.kom_orani())))
            k = self.komisyon(adet * p)
            while adet > 0 and adet * p + k > self.nakit:
                adet -= 1
                k = self.komisyon(adet * p)
        if adet <= 0:
            return
        maliyet = adet * p + k
        self.nakit -= maliyet
        alinan, alis_f = adet, p
        eski = self.poz.get(sym) if e.get("ekle") else None
        if eski and not eski.get("kisa"):
            # açık pozisyona ekleme: adet ve maliyet toplanır, giriş fiyatı ortalanır; stop ve hedef yeni ortalamadan kurulur
            p = (eski["giris"] * eski["adet"] + p * adet) / (eski["adet"] + adet)
            adet, maliyet = eski["adet"] + adet, eski["maliyet"] + maliyet
        atr0 = e.get("atr") or atr or p * 0.02
        stop = 0.0 if e.get("savunma") else p - float(self.ayar["stop_atr_kat"]) * atr0
        self.poz[sym] = {"adet": adet, "giris": p, "maliyet": maliyet, "T": T, "stop": stop,
                         "ilk_stop": stop, "en_yuksek": p, "atr_giris": atr0, "skor": e.get("skor"),
                         "gi": self.gun_sira}
        if e.get("gerekce"):
            self.poz[sym]["gerekce"] = e["gerekce"]
            self.poz[sym]["emir_T"] = e["T"]
        if e.get("secici"):
            # seçici pozisyonu: çıkışı puan sırası belirler; stop yalnız felaket sigortasıdır, fiyatla yukarı kaymaz
            st = float(self.ayar.get("secici_stop_yuzde", 15) or 0) / 100.0
            stop = p * (1 - st) if st > 0 else 0.0
            hy = float(self.ayar.get("secici_hedef_yuzde", 0) or 0) / 100.0
            self.poz[sym].update({"stop": stop, "ilk_stop": stop, "sabit": True, "hedef_oran": hy or None})
        if e.get("savunma"):
            self.poz[sym]["savunma"] = True       # altın / faiz fonu: stop yok, kararını savunma kuralı verir
        g = self._kayit(T)
        g["islem"] += 1
        g["al"] += 1
        g["komisyon"] = _r(g["komisyon"] + k)
        self.islemler.append({"T": T, "sembol": sym, "yon": "AL", "adet": alinan, "fiyat": _r(alis_f, 4),
                              "tutar": _r(alinan * alis_f), "komisyon": _r(k), "sebep": e["sebep"],
                              "skor": None if e.get("skor") is None else _r(e["skor"], 3)})
        if e.get("savunma"):
            self.islemler[-1]["savunma"] = True

    def _ac_gerceklestir(self, sym, e, o, T, atr):
        """Açığa satış: payı ödünç alıp sat. Giriş değeri kadar nakit teminatta bekler."""
        p = o * (1 - self.kayma(sym))
        adet = e["adet"]
        k = self.komisyon(adet * p)
        if adet * p + k > self.nakit:
            adet = math.floor(self.nakit / (p * (1 + self.kom_orani())))
            k = self.komisyon(adet * p)
            while adet > 0 and adet * p + k > self.nakit:
                adet -= 1
                k = self.komisyon(adet * p)
        if adet <= 0:
            return
        self.nakit -= adet * p + k
        atr0 = e.get("atr") or atr or p * 0.02
        stop = p + float(self.ayar["stop_atr_kat"]) * atr0
        self.poz[sym] = {"adet": adet, "giris": p, "maliyet": adet * p + k, "T": T, "stop": stop,
                         "ilk_stop": stop, "en_yuksek": p, "en_dusuk": p, "atr_giris": atr0,
                         "skor": e.get("skor"), "gi": self.gun_sira, "kisa": True}
        if e.get("gerekce"):
            self.poz[sym]["gerekce"] = e["gerekce"]
            self.poz[sym]["emir_T"] = e["T"]
        if e.get("secici"):
            stop = p * (1 + float(self.ayar.get("secici_kisa_stop_yuzde", 8) or 8) / 100.0)
            hy = float(self.ayar.get("secici_hedef_yuzde", 0) or 0) / 100.0
            self.poz[sym].update({"stop": stop, "ilk_stop": stop, "sabit": True, "hedef_oran": hy or None})
        g = self._kayit(T)
        g["islem"] += 1
        g["sat"] += 1
        g["komisyon"] = _r(g["komisyon"] + k)
        self.islemler.append({"T": T, "sembol": sym, "yon": "AÇIĞA SAT", "adet": adet, "fiyat": _r(p, 4),
                              "tutar": _r(adet * p), "komisyon": _r(k), "sebep": e["sebep"],
                              "skor": None if e.get("skor") is None else _r(e["skor"], 3), "kisa": True})

    def odunc_ucreti(self, ps, T):
        """Ödünç pay ücreti: giriş değeri × yıllık oran × gün / 365."""
        oran = float(self.ayar.get("odunc_yillik_yuzde", 0) or 0) / 100.0
        return ps["adet"] * ps["giris"] * oran * max(0.0, T - ps["T"]) / (365 * 86400.0)

    def _kap_gerceklestir(self, sym, ps, fiyat, T, sebep):
        """Açığa satışı kapat: payı geri al, teminatı ve kârı/zararı nakde ekle, ödünç ücretini öde."""
        q = fiyat * (1 + self.kayma(sym))
        deger = ps["adet"] * q
        k = self.komisyon(deger)
        ucret = self.odunc_ucreti(ps, T)
        iade = ps["adet"] * 2 * ps["giris"] - deger - k - ucret
        self.nakit += iade
        kz = iade - ps["maliyet"]
        g = self._kayit(T)
        g["islem"] += 1
        g["al"] += 1
        g["komisyon"] = _r(g["komisyon"] + k)
        g["gerceklesen"] = _r(g["gerceklesen"] + kz)
        if kz > 0:
            g["kazanan"] += 1
        else:
            g["kaybeden"] += 1
        self.islemler.append({"T": T, "sembol": sym, "yon": "GERİ AL", "adet": ps["adet"], "fiyat": _r(q, 4),
                              "tutar": _r(deger), "komisyon": _r(k), "odunc": _r(ucret), "sebep": sebep,
                              "kz": _r(kz), "kz_yuzde": _r(kz / ps["maliyet"] * 100.0, 2),
                              "giris_fiyat": _r(ps["giris"], 4), "giris_T": ps["T"], "iade": _r(iade),
                              "sure_saat": _r((T - ps["T"]) / 3600.0, 1), "kisa": True})
        if sebep.startswith("Stop") or sebep.startswith("İz"):
            self.bekleme[sym] = tarih_str(T)
        self._koruma_satis(sym, T, kz, kz / ps["maliyet"] * 100.0 if ps["maliyet"] else 0.0, sebep)

    def _sat_gerceklestir(self, sym, fiyat, T, sebep):
        ps = self.poz.pop(sym, None)
        if not ps:
            return
        if ps.get("kisa"):
            return self._kap_gerceklestir(sym, ps, fiyat, T, sebep)
        p = fiyat * (1 - self.kayma(sym))
        deger = ps["adet"] * p
        k = self.komisyon(deger)
        self.nakit += deger - k
        kz = deger - k - ps["maliyet"]
        g = self._kayit(T)
        g["islem"] += 1
        g["sat"] += 1
        g["komisyon"] = _r(g["komisyon"] + k)
        g["gerceklesen"] = _r(g["gerceklesen"] + kz)
        if kz > 0:
            g["kazanan"] += 1
        else:
            g["kaybeden"] += 1
        self.islemler.append({"T": T, "sembol": sym, "yon": "SAT", "adet": ps["adet"], "fiyat": _r(p, 4),
                              "tutar": _r(deger), "komisyon": _r(k), "sebep": sebep,
                              "kz": _r(kz), "kz_yuzde": _r(kz / ps["maliyet"] * 100.0, 2),
                              "giris_fiyat": _r(ps["giris"], 4), "giris_T": ps["T"],
                              "sure_saat": _r((T - ps["T"]) / 3600.0, 1)})
        if ps.get("savunma"):
            self.islemler[-1]["savunma"] = True
            return
        if sebep.startswith("Stop") or sebep.startswith("İz"):
            self.bekleme[sym] = tarih_str(T)
        self._koruma_satis(sym, T, kz, kz / ps["maliyet"] * 100.0 if ps["maliyet"] else 0.0, sebep)

    def acik_kz(self, sym):
        """Açık pozisyonu şimdi kapatırsak net K/Z (komisyonlar dahil, kayma hariç)."""
        ps = self.poz[sym]
        f = self.son_fiyat.get(sym, ps["giris"])
        deger = ps["adet"] * f
        if ps.get("kisa"):
            return ps["adet"] * (ps["giris"] - f) - (ps["maliyet"] - ps["adet"] * ps["giris"]) - self.komisyon(deger)
        return deger - self.komisyon(deger) - ps["maliyet"]

    def iz_guncelle(self, ps, fiyat):
        """Seçici alımında kâr koruma: kâr eşiği geçince stop, görülen en yüksek fiyatın altından takip eder (yalnız yukarı gider)."""
        iz = float(self.ayar.get("secici_iz_yuzde", 0) or 0) / 100.0
        if not ps.get("sabit") or not fiyat:
            return
        if ps.get("kisa"):                        # açığa satışta tersi: en düşük fiyatın üstünden takip
            ps["en_dusuk"] = min(ps.get("en_dusuk", ps["giris"]), fiyat)
            if iz > 0 and ps["en_dusuk"] <= ps["giris"] * (1 - float(self.ayar.get("secici_iz_bas_yuzde", 15) or 0) / 100.0):
                ps["stop"] = min(ps["stop"], ps["en_dusuk"] * (1 + iz))
            return
        ps["en_yuksek"] = max(ps.get("en_yuksek", ps["giris"]), fiyat)
        if iz > 0 and ps["en_yuksek"] >= ps["giris"] * (1 + float(self.ayar.get("secici_iz_bas_yuzde", 15) or 0) / 100.0):
            ps["stop"] = max(ps["stop"], ps["en_yuksek"] * (1 - iz))

    def hedef_fiyat(self, ps):
        """Kâr al hedefi: giriş ± kar_al_r × R (R = giriş ile ilk stop arası). Kapalıysa None."""
        if ps.get("sabit"):
            return ps["giris"] * (1 + (-1 if ps.get("kisa") else 1) * ps["hedef_oran"]) if ps.get("hedef_oran") else None
        kr = float(self.ayar.get("kar_al_r", 0) or 0)
        if kr <= 0 or ps.get("savunma"):
            return None
        R = abs(ps["giris"] - ps.get("ilk_stop", ps["stop"]))
        if R <= 0:
            return None
        return ps["giris"] - kr * R if ps.get("kisa") else ps["giris"] + kr * R

    def bar_isle(self, sym, o, h, l, c, T, atr, ts=None, kilit=0):
        """Bir sembolün yeni kapanan barı: bekleyen emirler açılışta (ts), stoplar bar içinde.
        kilit: +1 tavana kilitli (alış gerçekleşmez), -1 tabana kilitli (satış gerçekleşmez)."""
        acilis = ts if ts is not None else T
        if kilit:
            e = self.bekleyen.get(sym)
            ps = self.poz.get(sym)
            if e and ((kilit > 0 and e["yon"] == "AL") or (kilit < 0 and e["yon"] == "AC")):
                self.iptal(sym, T, "hisse tavana kilitli, satıcı yok" if kilit > 0 else "hisse tabana kilitli, alıcı yok")
            elif ps and ((kilit > 0 and ps.get("kisa")) or (kilit < 0 and not ps.get("kisa"))):
                self.son_fiyat[sym] = c          # çıkış emri / stop bu barda gerçekleşemez; emir bekler
                return
        e = self.bekleyen.pop(sym, None)
        if e:
            if e["yon"] == "AC" and sym not in self.poz:
                onceki = self.son_fiyat.get(sym)
                if e.get("yukari_adim") and onceki is not None and o < onceki - 1e-9:
                    # yukarı adım kuralı: açığa satış son fiyatın altından yapılamaz; 1 saat bekle, sonra vazgeç
                    e["deneme"] = e.get("deneme", 0) + 1
                    if e["deneme"] < 12:
                        self.bekleyen[sym] = e
                else:
                    self._ac_gerceklestir(sym, e, o, acilis, atr)
            elif e["yon"] == "AL" and sym not in self.poz:
                self._al_gerceklestir(sym, e, o, acilis, atr)
            elif e["yon"] == "SAT" and sym in self.poz:
                self._sat_gerceklestir(sym, o, acilis, e["sebep"])
        ps = self.poz.get(sym)
        hd = self.hedef_fiyat(ps) if ps else None
        if hd is not None and sym not in self.bekleyen:
            if ps.get("kisa") and l <= hd and h < ps["stop"]:
                self._sat_gerceklestir(sym, min(o, hd), T, "Kâr al (hedef)")
                ps = None
            elif not ps.get("kisa") and h >= hd and l > ps["stop"]:
                self._sat_gerceklestir(sym, max(o, hd), T, "Kâr al (hedef)")
                ps = None
        if ps and ps.get("kisa"):
            if h >= ps["stop"]:
                fiyat = max(o, ps["stop"])
                sebep = "İz süren stop" if ps["stop"] < ps["ilk_stop"] - 1e-9 else "Stop-loss"
                self._sat_gerceklestir(sym, fiyat, T, sebep)
            else:
                ps["en_dusuk"] = min(ps.get("en_dusuk", ps["giris"]), c)
                self.iz_guncelle(ps, c)
                a = self.ayar
                if atr and atr > 0:
                    yeni = ps["en_dusuk"] + float(a["iz_suren_atr_kat"]) * atr
                    if c <= ps["giris"] - float(a["basabas_atr_kat"]) * ps["atr_giris"]:
                        basabas = ps["giris"] * (1 - 2 * self.kom_orani() - 2 * self.kayma(sym))
                        yeni = min(yeni, basabas)
                    if yeni < ps["stop"]:
                        ps["stop"] = yeni
        elif ps and not ps.get("savunma"):
            if l <= ps["stop"]:
                fiyat = min(o, ps["stop"])
                sebep = "İz süren stop" if ps["stop"] > ps["ilk_stop"] + 1e-9 else "Stop-loss"
                self._sat_gerceklestir(sym, fiyat, T, sebep)
            else:
                ps["en_yuksek"] = max(ps["en_yuksek"], c)
                self.iz_guncelle(ps, c)
                a = self.ayar
                if atr and atr > 0 and not ps.get("sabit"):
                    yeni = ps["en_yuksek"] - float(a["iz_suren_atr_kat"]) * atr
                    if c >= ps["giris"] + float(a["basabas_atr_kat"]) * ps["atr_giris"]:
                        basabas = ps["giris"] * (1 + 2 * self.kom_orani() + 2 * self.kayma(sym))
                        yeni = max(yeni, basabas)
                    if yeni > ps["stop"]:
                        ps["stop"] = yeni
        self.son_fiyat[sym] = c

    def bolunme_uygula(self, sym, t_bol, oran):
        """Canlı modda bedelsiz/bölünme sonrası adet ve fiyatları düzelt."""
        anahtar = "%s@%s" % (sym, t_bol)
        if anahtar in self.bolunme_islenen or oran <= 0:
            return False
        ps = self.poz.get(sym)
        degisti = False
        if ps and ps["T"] < t_bol:
            ps["adet"] = int(math.floor(ps["adet"] * oran + 1e-9))
            for k in ("giris", "stop", "ilk_stop", "en_yuksek", "en_dusuk", "atr_giris"):
                if k in ps:
                    ps[k] = ps[k] / oran
            if sym in self.son_fiyat:
                self.son_fiyat[sym] /= oran
            degisti = True
        e = self.bekleyen.get(sym)
        if e and e["T"] < t_bol:
            e["adet"] = int(math.floor(e["adet"] * oran + 1e-9))
            degisti = True
        self.bolunme_islenen.append(anahtar)
        return degisti

    # ------------------------------------------------------------ kalıcılık
    def to_dict(self):
        return {k: getattr(self, k) for k in (
            "ad", "sermaye", "nakit", "poz", "bekleyen", "islemler", "gunler", "gun", "gun_bas",
            "donmus", "bekleme", "son_fiyat", "noktalar", "bolunme_islenen", "atr_tf", "koruma_bitis",
            "koruma_sebep", "kilit", "gun_sira", "iptaller")}

    @classmethod
    def from_dict(cls, d, ayar):
        p = cls(d["ad"], ayar, d["sermaye"])
        for k, v in d.items():
            setattr(p, k, v)
        if p.ad == "konsey" or not p.ad.startswith("tf_"):
            p.atr_tf = ayar.get("atr_zaman_dilimi", p.atr_tf)     # ayar değişince stop ATR'si de güncellensin
        return p

    def pozisyon_listesi(self):
        out = []
        for s, ps in sorted(self.poz.items()):
            f = self.son_fiyat.get(s, ps["giris"])
            deger = ps["adet"] * f
            if ps.get("kisa"):
                kz = ps["adet"] * (ps["giris"] - f) - (ps["maliyet"] - ps["adet"] * ps["giris"]) - self.komisyon(deger)
            else:
                kz = deger - self.komisyon(deger) - ps["maliyet"]
            # Beklenti: hedef = giriş ± 2R (R = giriş ile ilk stop arası); en geç = durgun kuralı (N iş günü)
            R = abs(ps["giris"] - ps.get("ilk_stop", ps["stop"])) if not ps.get("savunma") else 0.0
            yon = -1 if ps.get("kisa") else 1
            kr = float(self.ayar.get("kar_al_r", 0) or 0) or 2.0
            hedef = ps["giris"] + yon * kr * R if R > 0 else None
            if ps.get("sabit"):
                hedef = self.hedef_fiyat(ps)
            kom = ps["maliyet"] - ps["adet"] * ps["giris"] if not ps.get("kisa") else ps["maliyet"] - ps["adet"] * ps["giris"]
            hedef_kz = (ps["adet"] * abs(hedef - ps["giris"]) - kom - self.komisyon(ps["adet"] * hedef)) if hedef else None
            stop_kz = yon * ps["adet"] * (ps["stop"] - ps["giris"]) - kom - self.komisyon(ps["adet"] * ps["stop"]) if R > 0 else None
            gun, en_gec = int(self.ayar.get("durgun_gun", 0) or 0), None
            if gun > 0 and R > 0 and not ps.get("sabit"):
                t = yerel(ps["T"])
                while gun > 0:
                    t = t + timedelta(days=1)
                    if t.weekday() < 5:
                        gun -= 1
                en_gec = t.strftime("%d.%m.%Y") + " 18:00"
            if self.ayar.get("gun_ici") and R > 0 and not ps.get("sabit"):
                kd = int(self.ayar.get("gun_ici_kapat", 1065))
                en_gec = yerel(max(ps["T"], time.time())).strftime("%d.%m.%Y") + " %02d:%02d" % (kd // 60, kd % 60)
                if self.ayar.get("gun_ici_kosul") == "kar":
                    en_gec += " (kârdaysa)"
            beklenti = {"hedef": _r(hedef, 4) if hedef else None, "hedef_kz": _r(hedef_kz) if hedef_kz is not None else None,
                        "hedef_yuzde": _r(hedef_kz / ps["maliyet"] * 100, 2) if hedef_kz is not None else None,
                        "stop_kz": _r(stop_kz) if stop_kz is not None else None, "en_gec": en_gec}
            out.append(dict(beklenti, **{"sembol": s, "adet": ps["adet"], "giris": _r(ps["giris"], 4), "fiyat": _r(f, 4),
                        "deger": _r(deger), "kz": _r(kz), "kz_yuzde": _r(kz / ps["maliyet"] * 100, 2),
                        "stop": _r(ps["stop"], 4), "giris_zamani": yerel(ps["T"]).strftime("%d.%m.%Y %H:%M"),
                        "skor": ps.get("skor"), "savunma": bool(ps.get("savunma")), "kisa": bool(ps.get("kisa")),
                        "gerekce": ps.get("gerekce"), "emir_T": ps.get("emir_T")}))
        return out
