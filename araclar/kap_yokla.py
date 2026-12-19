"""KAP erişim yoklaması 3: bildirim detay metni nerede."""
import re
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def al(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "tr"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")


for idx in (1713960, 1713969, 1713967):
    t = al("https://www.kap.org.tr/tr/Bildirim/%d" % idx)
    print("== ", idx, len(t))
    for anahtar in ("notificationDetailMessage", "Açıklamalar", "aciklama", "htmlMessage", "message"):
        for m in list(re.finditer(anahtar, t))[:3]:
            print("--", anahtar, m.start(), repr(t[m.start(): m.start() + 600]))
    # büyük metin blokları
    for m in re.finditer(r'"(?:[^"\\]|\\.){400,}"', t):
        s = m.group(0)
        if "className" in s[:200] or "_next" in s[:200]:
            continue
        print("BLOK", m.start(), repr(s[:900]))
