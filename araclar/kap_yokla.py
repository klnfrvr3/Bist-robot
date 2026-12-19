"""KAP erişim yoklaması 2: bildirim detay sayfası ve toplu sorgu uçları."""
import json
import re
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def al(url, veri=None, tip=None):
    hd = {"User-Agent": UA, "Accept-Language": "tr", "Referer": "https://www.kap.org.tr/tr/bildirim-sorgu", "Accept": "application/json, text/plain, */*"}
    if veri is not None:
        hd["Content-Type"] = tip or "application/json"
    req = urllib.request.Request(url, data=veri, headers=hd)
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.status, r.read().decode("utf-8", "replace")


def dene(ad, url, veri=None):
    try:
        st, t = al(url, None if veri is None else json.dumps(veri).encode())
        print("==", ad, st, len(t))
        print(t[:1500])
    except Exception as e:
        print("==", ad, "HATA", e)


dene("detay", "https://www.kap.org.tr/tr/Bildirim/1712064")
st, t = al("https://www.kap.org.tr/tr/Bildirim/1712064")
metin = re.sub(r"<[^>]+>", " ", t)
i = metin.find("Pay Alım Satım")
print("METIN:", re.sub(r"\s+", " ", metin[i:i + 3000]))
gun = {"fromDate": "2026-12-18", "toDate": "2026-12-18"}
dene("byCriteria", "https://www.kap.org.tr/tr/api/disclosure/members/byCriteria", dict(gun, memberType="IGS", mkkMemberOidList=[], inactiveMkkMemberOidList=[], disclosureClass="", subjectList=[], isLate="", mainSector="", sector="", subSector="", marketOidList=[], index="", bdkReview="", bdkMemberOidList=[], year="", term="", ruleType="", period="", fromSrc=False, srcCategory="", discIndex=[]))
dene("memberDisclosureQuery", "https://www.kap.org.tr/tr/api/memberDisclosureQuery", dict(gun, memberType="IGS"))
dene("disclosure/list/main", "https://www.kap.org.tr/tr/api/disclosure/list/main")
dene("son", "https://www.kap.org.tr/tr/api/disclosures?type=FR&ts=0")
dene("sorgu-sonuc", "https://www.kap.org.tr/tr/bildirim-sorgu-sonuc?srcbar=Y&cmp=Y&cat=4&dt=1&slf=ALL")
