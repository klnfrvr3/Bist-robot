"""Robotun kendi kendine yetmesi: uzun işler sırasında dakikalık denetim, kendini onarma, yeniden başlama, nöbetçi, yedek."""
import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
import time as _t
import types

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
sys.path.insert(0, os.path.join(KOK, "bulut"))
import calistir as C  # noqa: E402

hata = []


def kontrol(kosul, ad):
    print("tamam" if kosul else "HATA", ad)
    if not kosul:
        hata.append(ad)


tmp = tempfile.mkdtemp()
yeni = lambda: C.Bulut(os.path.join(tmp, "site"), os.path.join(tmp, "onb"), 3600)
T = lambda gun, h, m: dt.datetime(2026, 12, gun, h, m, tzinfo=C.TZ).timestamp()

# uzun iş sırasında denetim sürer
b = yeni()
say = []
b.anlik_kontrol = lambda: (say.append(1), b.dakikalik())       # iç içe çağrı yeni denetim başlatmamalı
b._son_anlik = 0
kontrol(b.arka_planda(lambda x, y=0: (_t.sleep(5), x + y)[1], 40, y=2) == 42 and len(say) == 1, "uzun iş sırasında denetim yapıldı (dakikada bir)")
try:
    b.arka_planda(lambda: 1 / 0)
    kontrol(False, "arka plandaki hata üst işe ulaşır")
except ZeroDivisionError:
    kontrol(True, "arka plandaki hata üst işe ulaşır")
b._son_anlik = 0
b.anlik_kontrol = lambda: 1 / 0
b.dakikalik()
kontrol(any("anlık kontrol" in x for x in b.loglar) and not b._icerde, "denetim hatası robotu durdurmaz")

# saat elle ilerletilir
SIM = [T(23, 11, 0)]
shim = types.SimpleNamespace(**{k: getattr(_t, k) for k in dir(_t) if not k.startswith("__")})
shim.time = lambda: SIM[0]
shim.sleep = lambda s: None
C.time = shim
C.simdi_tr = lambda: dt.datetime.fromtimestamp(SIM[0], C.TZ)

b = yeni()
b.basla = T(23, 8, 0)
b.k = types.SimpleNamespace(secici_mi=lambda: True, son_T=T(23, 10, 45))
for i in range(5):
    SIM[0] += 60
    b.denetim_say()
SIM[0] += 200
b.denetim_say()
d = b._denetim()
kontrol(d["sayi"] == 6 and d["en_uzun_sn"] == 200, "denetim sayacı (%s)" % d)
b.oz_denetim()
kontrol(getattr(b, "_onarim_t", None) is None and not getattr(b, "_egit_zorla", False), "puanlar tazeyken onarım yok")
SIM[0] += 13 * 60
b.oz_denetim()
kontrol(b._egit_zorla and any("kendini onarıyor" in x for x in b.loglar), "puanlar durunca model yeniden kurulur")
SIM[0] += 5 * 60
b.oz_denetim()
SIM[0] += 8 * 60
try:
    b.oz_denetim()
    kontrol(False, "düzelmezse kendini yeniden başlatır")
except C.YenidenBaslat:
    kontrol(True, "düzelmezse kendini yeniden başlatır")
try:
    SIM[0] += 20 * 60
    b.oz_denetim()
    kontrol(True, "saatte bir kereden çok yeniden başlamaz")
except C.YenidenBaslat:
    kontrol(False, "saatte bir kereden çok yeniden başlamaz")
b.denetim_say()
b.oz_denetim()
kontrol(b._onarim_t is None, "düzelince onarım kapanır")
kontrol(b._denetim(C.simdi_tr() + dt.timedelta(days=1))["sayi"] == 0, "ertesi gün sayaç sıfırdan")
for ad, son_T, bekle in (("tatilde (yeni bar yok) onarım yok", T(23, 17, 55), False), ("seans açık ama puan yoksa onarım", T(24, 10, 45), True)):
    b = yeni()
    b.basla, SIM[0] = T(24, 8, 0), T(24, 11, 0)
    b.k = types.SimpleNamespace(secici_mi=lambda: True, son_T=son_T)
    b.oz_denetim()
    kontrol(bool(getattr(b, "_egit_zorla", False)) == bekle, ad)
b._nabiz = 0
SIM[0] = T(26, 12, 0)
b._egit_zorla = False
b.oz_denetim()
kontrol(not b._egit_zorla, "hafta sonu onarım yok")

# devir zamanı seansın açılışına / kapanışına denk gelmez
bas = T(24, 4, 30)
kontrol(C.bitis_ayarla(T(24, 10, 14), bas) == T(24, 9, 40) and C.bitis_ayarla(T(24, 18, 0), bas) == T(24, 17, 10), "devir açılış ve kapanıştan önceye alınır")
kontrol(C.bitis_ayarla(T(24, 13, 34), bas) == T(24, 13, 34) and C.bitis_ayarla(T(26, 10, 14), bas) == T(26, 10, 14), "başka saatlerde değişmez")
kontrol(C.bitis_ayarla(T(24, 10, 14), T(24, 9, 30)) == T(24, 10, 14), "kalan süre çok kısaysa değişmez")

# çökme: durum yayımlanır, yedek yoksa sıraya alınır, bekleme giderek uzar
cag = []
C.Bulut.bekci_baslat = lambda self: None
C.Bulut.sonrakini_baslat = lambda self: cag.append("yeni")
sys.argv = ["x", "--site", os.path.join(tmp, "site"), "--onbellek", os.path.join(tmp, "onb")]
for ad, ex, sirada, kod, n in (("çökmede yedek yoksa sıraya alınır", ValueError("deneme"), False, 1, 1), ("yedek varsa yenisi alınmaz", ValueError("deneme"), True, 1, 0),
                               ("kendini yeniden başlatma", C.YenidenBaslat("deneme"), False, 0, 1)):
    def patla(self, ex=ex):
        raise ex
    cag.clear()
    C.Bulut.calistir = patla
    C.Bulut.sirada_var = lambda self, s=sirada: s
    kontrol(C.main() == kod and len(cag) == n, ad)
onb = tempfile.mkdtemp()
kontrol([C.cokme_bekle(onb) for _ in range(7)] == [30, 60, 120, 240, 480, 900, 900], "art arda çökmede bekleme uzar")
SIM[0] += 7200
kontrol(C.cokme_bekle(onb) == 30, "iki saat sonra baştan")

# nöbetçi: donan robot kapanır (ayrı süreçte)
kod = """
import sys, time
sys.path[:0] = [%r, %r]
import calistir as C
b = C.Bulut(%r, %r, 3600)
b.bekci_baslat(2, 2, adim=1)
for i in range(4):
    time.sleep(1); b.dakikalik() if False else setattr(b, '_nabiz', time.time())
print('canlı', flush=True)
time.sleep(20)
""" % (KOK, os.path.join(KOK, "bulut"), os.path.join(tmp, "s2"), os.path.join(tmp, "o2"))
t0 = _t.time()
r = subprocess.run([sys.executable, "-c", kod], capture_output=True, timeout=60, env=dict(os.environ, BULUT_YAYIN="0"))
kontrol(r.returncode == 3 and b"canl" in r.stdout and _t.time() - t0 < 16, "nöbetçi donan robotu kapatır (kod %d)" % r.returncode)

shutil.rmtree(tmp, ignore_errors=True)
print("HATALAR:", hata or "yok")
print("TAMAM: dayanıklılık testi geçti" if not hata else "BAŞARISIZ")
sys.exit(1 if hata else 0)
