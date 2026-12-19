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
    bas = t.rfind("notification-body", 0, son)
    parca = t[max(bas, son - 20000):son]
    parca = re.sub(r"<div[^>]*content-en[^>]*>.*?</div>", " ", parca, flags=re.S)
    parca = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", parca, flags=re.S)
    parca = re.sub(r"<[^>]+>", " ", parca)
    parca = html.unescape(parca)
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


# (desen, etki, açıklama) — konu + özet + metin üzerinde aranır; ilk eşleşen güçlü kural ve ek kurallar toplanır
KURALLAR = [
    # olumsuzlar
    (r"konkordato|iflas|tasfiye", -0.9, "konkordato / iflas / tasfiye"),
    (r"faaliyet(ler)?in(in)? durdurul|üretime ara|üretim(in)? durdurul|tesis(in)?de yangın|yangın çık|patlama", -0.6, "üretim / faaliyet durması, yangın"),
    (r"bedelli sermaye artırımı|sermaye artırımı - bedelli|bedelli olarak", -0.4, "bedelli sermaye artırımı (sulandırma)"),
    (r"idari para cezası|vergi cezası|ceza(sı)? (tebliğ|verilmiş|kesil)", -0.4, "para cezası"),
    (r"soruşturma|haciz|icra takibi|tedbir kararı|el koy", -0.4, "soruşturma / haciz / tedbir"),
    (r"aleyhine (açılan|açılmış)|dava açıl|tazminat davası", -0.3, "aleyhte dava"),
    (r"sözleşme(nin)? fesh|feshedil|ihale(nin)? iptal|siparişin iptal|iptal edilmiştir", -0.4, "sözleşme feshi / ihale iptali"),
    (r"kar payı dağıtılmama|kâr payı dağıtılmama|dağıtılmamasına", -0.3, "kâr payı dağıtılmayacak"),
    (r"kredi derecelendirme.*(düşür|negatif)|notu(nu)? düşür|görünüm(ü)? negatif", -0.3, "kredi notu düşüşü"),
    (r"zarar(ı)? artış|net dönem zararı|zarar açıkla", -0.3, "zarar açıklaması"),
    (r"pay satış(ı)?|paylarını sat|satış(ı)? gerçekleştir|satılmıştır", -0.15, "ortak / yönetici pay satışı"),
    # olumlular
    (r"bedelsiz sermaye artırımı|sermaye artırımı - bedelsiz|bedelsiz olarak", 0.5, "bedelsiz sermaye artırımı"),
    (r"yeni iş ilişkisi|sözleşme imzala|sözleşmesi imzala|anlaşma imzala|sipariş al|siparişi al|ihale(yi)? kazan|en avantajlı teklif|ihale(si)? üzerimizde", 0.5, "yeni iş / sözleşme / ihale"),
    (r"geri alım|geri alınmıştır|geri alınmasına", 0.3, "pay geri alımı"),
    (r"kar payı dağıt|kâr payı dağıt|nakit kar payı|temettü", 0.3, "kâr payı dağıtımı"),
    (r"yatırım teşvik|kapasite artış|yeni yatırım|yeni tesis|üretim kapasitesi", 0.3, "yatırım / kapasite artışı"),
    (r"kredi derecelendirme.*(yükselt|pozitif)|notu(nu)? yükselt|görünüm(ü)? pozitif", 0.3, "kredi notu artışı"),
    (r"ihracat|yurt dışı satış", 0.15, "ihracat"),
    (r"pay alım(ı)?|paylarını al|alım(ı)? gerçekleştir|satın alınmıştır|pay edinim", 0.15, "ortak / yönetici pay alımı"),
    (r"lehine sonuçlan|lehine karar|davanın reddi", 0.3, "lehte mahkeme kararı"),
]
NOTR_KONULAR = ("devre kesici", "işlem yasağı nedeniyle pay duyurusu", "genel kurul", "yönetim kurulu üye",
                "bağımsız denetim kuruluşu", "kurumsal yönetim", "sürdürülebilirlik", "faaliyet raporu",
                "esas sözleşme tadil", "borsada işlem gören tipe dönüş", "ihraç tavanı", "borçlanma aracı",
                "kupon ödemesi", "itfa", "sorumluluk beyanı", "finansal rapor")


def sinifla(konu: str, ozet: str, metin: str = ""):
    """(etki -1..1, yön 'OLUMLU'/'OLUMSUZ'/'NÖTR', nedenler listesi)."""
    k = _kucuk(konu)
    tum = _kucuk(" ".join([konu or "", ozet or "", metin or ""]))
    if any(n in k for n in NOTR_KONULAR) and not any(w in tum for w in ("bedelsiz", "bedelli", "kar payı", "kâr payı", "temettü")):
        return 0.0, "NÖTR", ["konu fiyatı doğrudan etkilemez: " + (konu or "")]
    etki, nedenler, gorulen = 0.0, [], set()
    for desen, e, aciklama in KURALLAR:
        if aciklama in gorulen:
            continue
        if re.search(desen, tum):
            # 'satış' kelimesi geri alım bildirimlerinde de geçer: geri alım varsa pay satışını sayma
            if aciklama.startswith("ortak / yönetici pay satışı") and "geri al" in tum:
                continue
            if aciklama.startswith("ortak / yönetici pay alımı") and ("geri al" in tum or "satış" in tum):
                continue
            if aciklama == "kâr payı dağıtımı" and "kâr payı dağıtılmayacak" in gorulen:
                continue
            if aciklama == "bedelli sermaye artırımı (sulandırma)" and "bedelsiz" in tum and "bedelli" not in _kucuk(konu):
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
        if yas < 0 or yas > sure_gun:
            continue
        k = max(0.0, 1.0 - yas / sure_gun) if yas > 1 else 1.0
        out[r["sembol"]] = max(-1.0, min(1.0, out.get(r["sembol"], 0.0) + r["etki"] * k))
    return out
