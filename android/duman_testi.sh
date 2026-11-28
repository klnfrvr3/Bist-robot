#!/usr/bin/env bash
# Emülatörde: izleyici APK'yı kur, aç, bulut panelinin yüklendiğini ve uygulamanın çökmediğini kontrol et.
set -u
APK="$1"
PKG=com.bistkonsey.robot
mkdir -p test_sonuc
adb install -r "$APK" > test_sonuc/kurulum.txt 2>&1
cat test_sonuc/kurulum.txt
adb logcat -c || true
adb shell am start -n $PKG/.MainActivity
sleep 25
adb exec-out screencap -p > test_sonuc/ekran.png
calisiyor=0
adb shell pidof $PKG >/dev/null 2>&1 && calisiyor=1
adb logcat -d > test_sonuc/logcat_tam.txt 2>/dev/null
grep -iE "AndroidRuntime|FATAL|chromium.*(error|ERR_)" test_sonuc/logcat_tam.txt | tail -100 > test_sonuc/logcat.txt
cokme=0
grep -q "FATAL EXCEPTION" test_sonuc/logcat_tam.txt && cokme=1
rm -f test_sonuc/logcat_tam.txt
echo "uygulama_calisiyor=$calisiyor cokme=$cokme" | tee test_sonuc/ozet.txt
[ "$calisiyor" = "1" ] && [ "$cokme" = "0" ]
