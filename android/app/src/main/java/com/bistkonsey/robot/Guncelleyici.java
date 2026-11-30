package com.bistkonsey.robot;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.ProgressDialog;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * GitHub'daki son sürümü (Releases) denetler; daha yenisi varsa "Güncelle" der, APK'yı indirip kurulumu açar.
 */
public class Guncelleyici {
    static final String SON_SURUM = "https://api.github.com/repos/klnfrvr3/Bist-robot/releases/latest";
    static final String APK_ADI = "BIST-Konsey-Robotu.apk";

    private final Activity a;
    private final Runnable degisti;
    private volatile int yeniNo = 0;
    private volatile String yeniAd = "";
    private volatile String apkUrl = null;
    private long sonDenetim = 0;
    private boolean soruldu = false;

    Guncelleyici(Activity a, Runnable degisti) {
        this.a = a;
        this.degisti = degisti;
    }

    static int kendiSurum(Activity a) {
        try {
            PackageInfo pi = a.getPackageManager().getPackageInfo(a.getPackageName(), 0);
            return pi.versionCode;
        } catch (Exception e) {
            return 0;
        }
    }

    boolean yeniVar() { return apkUrl != null && yeniNo > kendiSurum(a); }
    String yeniAd() { return yeniAd; }

    /** sor=true: yeni sürüm bulunursa kullanıcıya bir kez sor. */
    void denetle(boolean sor) {
        long simdi = System.currentTimeMillis();
        if (simdi - sonDenetim < 30 * 60 * 1000L) return;
        sonDenetim = simdi;
        new Thread(() -> {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(SON_SURUM).openConnection();
                c.setRequestProperty("Accept", "application/vnd.github+json");
                c.setConnectTimeout(15000);
                c.setReadTimeout(15000);
                if (c.getResponseCode() != 200) return;
                JSONObject j = new JSONObject(oku(c.getInputStream()));
                String etiket = j.optString("tag_name", "");
                int no = Integer.parseInt(etiket.substring(etiket.lastIndexOf('.') + 1));
                JSONArray dosyalar = j.optJSONArray("assets");
                String url = null;
                for (int i = 0; dosyalar != null && i < dosyalar.length(); i++) {
                    JSONObject d = dosyalar.getJSONObject(i);
                    if (APK_ADI.equals(d.optString("name"))) url = d.optString("browser_download_url");
                }
                if (url == null) return;
                yeniNo = no;
                yeniAd = etiket.startsWith("v") ? etiket.substring(1) : etiket;
                apkUrl = url;
                a.runOnUiThread(() -> {
                    degisti.run();
                    if (yeniVar() && !soruldu) {
                        soruldu = true;
                        new AlertDialog.Builder(a)
                                .setTitle("Yeni sürüm hazır")
                                .setMessage("BIST Konsey " + yeniAd + " yayımlandı. Şimdi güncellensin mi?")
                                .setPositiveButton("Güncelle", (x, y) -> indirKur())
                                .setNegativeButton("Sonra", null)
                                .show();
                    }
                });
            } catch (Exception ignored) {
            }
        }).start();
    }

    void indirKur() {
        if (!yeniVar()) {
            Toast.makeText(a, "Uygulama güncel.", Toast.LENGTH_SHORT).show();
            return;
        }
        if (Build.VERSION.SDK_INT >= 26 && !a.getPackageManager().canRequestPackageInstalls()) {
            new AlertDialog.Builder(a)
                    .setTitle("Kurulum izni")
                    .setMessage("Güncellemeyi kurabilmek için açılacak ekranda \"Bu kaynaktan izin ver\" seçeneğini açın, sonra geri gelip yeniden \"Güncelle\"ye basın.")
                    .setPositiveButton("Ayarları aç", (x, y) -> {
                        try {
                            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:" + a.getPackageName())));
                        } catch (Exception ignored) {
                        }
                    })
                    .setNegativeButton("Vazgeç", null)
                    .show();
            return;
        }
        ProgressDialog pd = new ProgressDialog(a);
        pd.setMessage("Yeni sürüm indiriliyor…");
        pd.setCancelable(false);
        pd.show();
        final String url = apkUrl;
        new Thread(() -> {
            File f = new File(a.getCacheDir(), "guncelleme.apk");
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setInstanceFollowRedirects(true);
                c.setConnectTimeout(20000);
                c.setReadTimeout(60000);
                // GitHub indirme adresi başka bir alana yönlendirir; HttpURLConnection alanlar arası yönlendirmeyi izler
                int kod = c.getResponseCode();
                if (kod == 301 || kod == 302 || kod == 307 || kod == 308) {
                    c = (HttpURLConnection) new URL(c.getHeaderField("Location")).openConnection();
                }
                try (InputStream in = c.getInputStream(); FileOutputStream out = new FileOutputStream(f)) {
                    byte[] b = new byte[65536];
                    int n;
                    while ((n = in.read(b)) > 0) out.write(b, 0, n);
                }
                a.runOnUiThread(() -> {
                    pd.dismiss();
                    Intent i = new Intent(Intent.ACTION_VIEW);
                    i.setDataAndType(Uri.parse("content://" + a.getPackageName() + ".guncelleme/guncelleme.apk"),
                            "application/vnd.android.package-archive");
                    i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                    try {
                        a.startActivity(i);
                    } catch (Exception e) {
                        Toast.makeText(a, "Kurulum açılamadı: " + e.getMessage(), Toast.LENGTH_LONG).show();
                    }
                });
            } catch (Exception e) {
                a.runOnUiThread(() -> {
                    pd.dismiss();
                    Toast.makeText(a, "İndirilemedi, internet bağlantısını kontrol edin.", Toast.LENGTH_LONG).show();
                });
            }
        }).start();
    }

    private static String oku(InputStream in) throws Exception {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        byte[] b = new byte[8192];
        int n;
        while ((n = in.read(b)) > 0) o.write(b, 0, n);
        return o.toString("UTF-8");
    }
}
