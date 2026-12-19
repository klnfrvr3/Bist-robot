"""KAP erişim yoklaması: şirket listesi ve bir hissenin bildirim sayfasının ham yapısını yazdırır."""
import re
import sys
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def al(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "tr", "Referer": "https://www.kap.org.tr/tr/bist-sirketler"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


s = al("https://www.kap.org.tr/tr/bist-sirketler")
pat = (r'\\"mkkMemberOid\\":\\"([^\\"]+)\\",\\"kapMemberTitle\\":\\"[^\\"]+\\",'
       r'\\"relatedMemberTitle\\":\\"[^\\"]*\\",\\"stockCode\\":\\"([^\\"]+)\\"')
m = re.findall(pat, s)
print("şirket sayısı", len(m))
oid = {c.strip(): o for o, cs in m for c in cs.split(",")}
for sym in (sys.argv[1:] or ["THYAO", "ASELS"]):
    o = oid.get(sym)
    print("==", sym, o)
    if not o:
        continue
    t = al("https://www.kap.org.tr/tr/bildirim-sorgu-sonuc?member=" + o)
    i = t.find("publishDate")
    print("uzunluk", len(t), "ilk publishDate", i)
    print(t[max(0, i - 1500): i + 2500])
# genel son bildirimler sayfası
for u in ("https://www.kap.org.tr/tr/", "https://www.kap.org.tr/tr/bildirim-sorgu"):
    try:
        t = al(u)
        i = t.find("publishDate")
        print("==", u, len(t), i)
        print(t[max(0, i - 600): i + 1800] if i >= 0 else t[:300])
    except Exception as e:
        print("==", u, "HATA", e)
