# -*- coding: utf-8 -*-
"""KAP bildirim analizi.

Gün sonunda (ve akşam / sabah tekrar) KAP'tan o günün bütün şirket bildirimleri tek sorguda alınır.
Robotun izlediği hisselerin özel durum açıklamalarının metni de okunur. Her bildirim konu, özet ve metindeki
ifadelere göre OLUMLU / OLUMSUZ / NÖTR sınıflanır ve -1..+1 arası bir etki puanı alır.
Etki, hissenin konsey puanına sınırlı ağırlıkla (varsayılan en fazla ±20 puan) eklenir ve 3 iş günü içinde
sönerek sıfırlanır.

Sınıflama anahtar kelime kurallarıyla yapılır (yapay zekâ değil); geçmiş KAP verisiyle geriye dönük
test edilmemiştir, bu yüzden ağırlığı küçük tutulur.
"""
from __future__ import annotations

import html
import json
import re
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .veri import TZ

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
LISTE_URL = "https://www.kap.org.tr/tr/api/disclosure/members/byCriteria"
DETAY_URL = "https://www.kap.org.tr/tr/Bildirim/%d"


def _istek(url, veri=None, zaman_asimi=30):
    hd = {"User-Agent": UA, "Accept-Language": "tr", "Accept": "application/json, text/plain, */*",
          "Referer": "https://www.kap.org.tr/tr/bildirim-sorgu"}
    if veri is not None:
        hd["Content-Type"] = "application/json"
        veri = json.dumps(veri).encode()
    req = urllib.request.Request(url, data=veri, headers=hd)
    with urllib.request.urlopen(req, timeout=zaman_asimi, context=ssl.create_default_context()) as r:
        return r.read().decode("utf-8", "replace")


def gun_listesi(bas: str, bit: str):
    """bas/bit: 'YYYY-MM-DD'. KAP'taki bütün şirket (IGS) bildirimleri."""
    sorgu = {"fromDate": bas, "toDate": bit, "memberType": "IGS", "mkkMemberOidList": [], "inactiveMkkMemberOidList": [],
             "disclosureClass": "", "subjectList": [], "isLate": "", "mainSector": "", "sector": "", "subSector": "",
             "marketOidList": [], "index": "", "bdkReview": "", "bdkMemberOidList": [], "year": "", "term": "",
             "ruleType": "", "period": "", "fromSrc": False, "srcCategory": "", "discIndex": []}
    return json.loads(_istek(LISTE_URL, sorgu))


def detay_metni(idx: int) -> str:
    """Bildirimin Türkçe açıklama metni (yaklaşık; HTML'den ayıklanır)."""
    try:
        t = _istek(DETAY_URL % idx, zaman_asimi=25)
    except Exception:
        return ""
    son = t.rfind("Yukarıdaki açıklamalarımızın")
    if son < 0:
        son = len(t)
    # düz HTML bölümü sayfanın sonundadır; açıklama tablosundan dipnota kadar olan kısmı al
    bas = t.rfind("Açıklamalar</div>", 0, son)
    if bas < 0 or son - bas > 30000:
        bas = t.rfind("notification-body", 0, son)
    parca = t[max(bas, son - 20000):son]
    parca = re.sub(r"<div[^>]*content-en[^>]*>.*?</div>", " ", parca, flags=re.S)
    parca = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", parca, flags=re.S)
    parca = re.sub(r"<[^>]+>", " ", parca)
    parca = html.unescape(parca)
    for isaret in ("oda_ExplanationTextBlock|", "Açıklamalar"):
        k = parca.rfind(isaret)
        if k >= 0:
            parca = parca[k + len(isaret):]
            break
    parca = re.sub(r"\boda_\w+\|", " ", parca)
    cumleler = []
    for c in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", parca)):
        c = c.strip()
        if len(c) < 15:
            continue
        kucuk = c.lower()
        if sum(kucuk.count(w) for w in (" the ", " of ", " and ", " our ", " has been ")) >= 2:
            continue      # İngilizce çeviri
        if not re.search(r"[çğıöşüÇĞİÖŞÜ]", c) and len(c) > 60:
            continue
        cumleler.append(c)
    return " ".join(cumleler)[:3000]


def _kucuk(s: str) -> str:
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


# (desen, etki, açıklama, kapsam) — kapsam 'b': yalnız konu + özet, 't': konu + özet + açıklama metni
KURALLAR = [
    # olumsuzlar
    (r"konkordato|iflas|şirketimizin tasfiye|iflasın ertelen", -0.9, "konkordato / iflas", "t"),
    (r"faaliyet(ler)?in(in)? durdurul|üretime ara ver|üretim(in)? durdurul|tesis(imiz)?de yangın|yangın çık|patlama meydana", -0.6, "üretim / faaliyet durması, yangın", "t"),
    (r"bedelli", -0.4, "bedelli sermaye artırımı (sulandırma)", "b"),
    (r"idari para cezası|vergi cezası|ceza(sı)? (tebliğ|verilmiş|kesil)|ihbarname", -0.4, "para / vergi cezası", "t"),
    (r"soruşturma|haciz|icra takibi|tedbir kararı|el kon|kayyım", -0.4, "soruşturma / haciz / tedbir / kayyım", "t"),
    (r"aleyhine (açılan|açılmış)|dava açıl|tazminat davası", -0.3, "aleyhte dava", "t"),
    (r"sözleşme(si|nin)? fesh|feshedil|ihale(nin)? iptal|siparişin iptal", -0.4, "sözleşme feshi / ihale iptali", "t"),
    (r"kar payı dağıtılmama|kâr payı dağıtılmama|dağıtılmamasına|da[ğg]ıtımı yapılmama|ertelen", -0.3, "kâr payı dağıtılmayacak / ertelendi", "t"),
    (r"(not|görünüm)\w* (negatif|düşür)|notunu düşür", -0.3, "kredi notu / görünüm düşüşü", "t"),
    (r"geri çekil|vazgeç", -0.2, "işlemden vazgeçme / geri çekme", "b"),
    # olumlular
    (r"bedelsiz", 0.5, "bedelsiz sermaye artırımı", "b"),
    (r"yeni iş ilişkisi|sözleşme(si)? imzala|anlaşma(sı)? imzala|sipariş al|siparişi al|ihale(yi)? kazan|en avantajlı teklif|ihale(si)? üzerimizde|yeni sözleşme", 0.5, "yeni iş / sözleşme / ihale", "t"),
    (r"geri alım program\w* (başlat|karar)|geri alım(ına)? (karar|başla)", 0.3, "yeni pay geri alım programı", "b"),
    (r"geri alım|geri alın", 0.1, "pay geri alımı (rutin günlük bildirim)", "b"),
    (r"kar payı|kâr payı|temettü", 0.3, "kâr payı dağıtımı", "b"),
    (r"yatırım teşvik|kapasite artış|yatırımının tamamlan|yeni tesis|üretim kapasitesi", 0.3, "yatırım / kapasite artışı", "t"),
    (r"(not|görünüm)\w* (pozitif|yükselt)|notunu yükselt", 0.3, "kredi notu / görünüm artışı", "t"),
    (r"lehine sonuçlan|lehine karar|davanın reddi", 0.3, "lehte mahkeme kararı", "t"),
]
NOTR_KONULAR = ("devre kesici", "işlem yasağı nedeniyle pay duyurusu", "genel kurul", "yönetim kurulu üye",
                "bağımsız denetim kuruluşu", "kurumsal yönetim", "sürdürülebilirlik", "faaliyet raporu",
                "esas sözleşme tadil", "borsada işlem gören tipe dönüş", "ihraç tavanı", "borçlanma aracı",
                "kupon", "itfa", "sorumluluk beyanı", "finansal rapor", "pay dışında sermaye piyasası aracı",
                "finansman bonosu", "tahvil", "sukuk", "kira sertifika")


def sinifla(konu: str, ozet: str, metin: str = ""):
    """(etki -1..1, yön 'OLUMLU'/'OLUMSUZ'/'NÖTR', nedenler listesi)."""
    kb = _kucuk((konu or "") + " " + (ozet or ""))
    tum = kb + " " + _kucuk(metin)
    if any(n in _kucuk(konu) for n in NOTR_KONULAR) and not any(w in kb for w in ("bedelsiz", "bedelli", "kar payı", "kâr payı", "temettü")):
        return 0.0, "NÖTR", ["konu fiyatı doğrudan etkilemez: " + (konu or "")]
    etki, nedenler, gorulen = 0.0, [], set()
    if "pay alım satım" in kb:      # ortak / yönetici işlemi: yön özetten
        if re.search(r"satış|satım bildirimi hk|sattı", _kucuk(ozet)) and "alım" not in _kucuk(ozet):
            etki, nedenler = -0.15, ["− ortak / yönetici pay satışı"]
        elif "alım" in _kucuk(ozet) or "alış" in _kucuk(ozet):
            etki, nedenler = 0.15, ["+ ortak / yönetici pay alımı"]
    for desen, e, aciklama, kapsam in KURALLAR:
        if re.search(desen, kb if kapsam == "b" else tum):
            if aciklama == "kâr payı dağıtımı" and "kâr payı dağıtılmayacak / ertelendi" in gorulen:
                continue
            if aciklama.startswith("pay geri alımı") and "yeni pay geri alım programı" in gorulen:
                continue
            etki += e
            nedenler.append(("+" if e > 0 else "−") + " " + aciklama)
            gorulen.add(aciklama)
    etki = max(-1.0, min(1.0, etki))
    yon = "OLUMLU" if etki >= 0.1 else ("OLUMSUZ" if etki <= -0.1 else "NÖTR")
    if not nedenler:
        nedenler = ["belirgin olumlu / olumsuz ifade bulunmadı"]
    return round(etki, 2), yon, nedenler


def _ts(s: str) -> float:
    return datetime.strptime(s, "%d.%m.%Y %H:%M:%S").replace(tzinfo=TZ).timestamp()


def analiz_et(semboller, onceki=None, gun_geri=1, detay_isci=6, log=print):
    """Son günlerin bildirimlerini çek, izlenen hisseler için sınıfla. onceki: daha önce analiz edilmiş kayıtlar
    (disclosureIndex ile tekrar okunmaz). Döndürür: kayıt listesi (yeniden eskiye)."""
    semboller = set(semboller)
    eski = {"%s-%s" % (r["idx"], r["sembol"]): r for r in (onceki or [])}
    gorulen = {r["idx"] for r in (onceki or [])}
    simdi = datetime.now(TZ)
    bas = (simdi - timedelta(days=gun_geri)).strftime("%Y-%m-%d")
    bit = simdi.strftime("%Y-%m-%d")
    liste = gun_listesi(bas, bit)
    yeni = []
    for d in liste:
        kodlar = [c.strip() for c in (d.get("stockCodes") or "").split(",") if c.strip()]
        ilgili = [c for c in kodlar if c in semboller]
        idx = d.get("disclosureIndex")
        if not ilgili or not idx or idx in gorulen:
            continue
        yeni.append((d, ilgili))
    # özel durum açıklamalarının metnini oku (finansal rapor tabloları okunmaz)
    okunacak = [d["disclosureIndex"] for d, _ in yeni if d.get("disclosureClass") == "ODA"]
    metinler = {}
    if okunacak:
        with ThreadPoolExecutor(detay_isci) as ex:
            for idx, m in zip(okunacak, ex.map(detay_metni, okunacak)):
                metinler[idx] = m
    for d, ilgili in yeni:
        idx = d["disclosureIndex"]
        metin = metinler.get(idx, "")
        etki, yon, nedenler = sinifla(d.get("subject") or "", d.get("summary") or "", metin)
        try:
            T = _ts(d["publishDate"])
        except Exception:
            T = time.time()
        for sym in ilgili:
            eski["%s-%s" % (idx, sym)] = {
                "idx": idx, "sembol": sym, "T": T, "zaman": d.get("publishDate"), "konu": d.get("subject"),
                "ozet": d.get("summary"), "sinif": d.get("disclosureClass"), "metin": metin[:600],
                "etki": etki, "yon": yon, "neden": nedenler, "url": DETAY_URL % idx}
    kayitlar = sorted(eski.values(), key=lambda r: -r["T"])
    sinir = time.time() - 10 * 86400
    kayitlar = [r for r in kayitlar if r["T"] >= sinir]
    log("KAP: %d bildirim tarandı, %d yeni ilgili bildirim analiz edildi (%d metni okundu)." % (len(liste), len(yeni), len(metinler)))
    return kayitlar


def etkiler(kayitlar, T, sure_gun=3):
    """T anında her hisse için toplam KAP etkisi (-1..1). Bildirim yayın anından sonra sure_gun içinde doğrusal söner.
    Seans dışında (akşam) yayınlanan bildirim ertesi sabahtan itibaren tam etkiyle başlar."""
    out = {}
    for r in kayitlar or []:
        if not r.get("etki"):
            continue
        yas = (T - r["T"]) / 86400.0
        if yas < 0:
            continue
        # hafta sonu günleri sayılmaz: cuma akşamı gelen haber pazartesi de tam etkili
        g = datetime.fromtimestamp(r["T"], TZ).date()
        son = datetime.fromtimestamp(T, TZ).date()
        while g < son:
            g += timedelta(days=1)
            if g.weekday() >= 5:
                yas -= 1.0
        yas = max(0.0, yas)
        if yas > sure_gun:
            continue
        k = max(0.0, 1.0 - yas / sure_gun) if yas > 1 else 1.0
        out[r["sembol"]] = max(-1.0, min(1.0, out.get(r["sembol"], 0.0) + r["etki"] * k))
    return out
