package com.bistkonsey.robot;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Bulut robotunun panelini gösteren izleyici. Robot GitHub'ın sunucusunda kendi kendine çalışır;
 * telefonda hiçbir şey çalıştırılmaz, pil ve internet kotası harcanmaz. Bilgisayardaki tarayıcıyla aynı
 * adres açıldığı için iki cihazda da aynı veri görünür.
 */
public class MainActivity extends Activity {
    static final String PANEL = "https://klnfrvr3.github.io/Bist-robot/";
    static final String ALAN = "klnfrvr3.github.io";
    private WebView web;
    private boolean hatada = false;
    private Guncelleyici guncelleyici;

    /** Panel bu köprüyle "Güncelle" düğmesini gösterir ve güncellemeyi başlatır. */
    public class Kopru {
        @JavascriptInterface public int surum() { return Guncelleyici.kendiSurum(MainActivity.this); }
        @JavascriptInterface public boolean guncellemeVar() { return guncelleyici != null && guncelleyici.yeniVar(); }
        @JavascriptInterface public String yeniSurum() { return guncelleyici == null ? "" : guncelleyici.yeniAd(); }
        @JavascriptInterface public void guncelle() { runOnUiThread(() -> { if (guncelleyici != null) guncelleyici.indirKur(); }); }
    }

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(Color.parseColor("#F4F3EF"));
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);

        web = new WebView(this);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);          // takip listesi bu cihazda saklanır
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);
        ws.setTextZoom(100);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (ALAN.equalsIgnoreCase(u.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));   // ör. sermaye/sıfırlama sayfası (GitHub)
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    hatada = true;
                    baglantiYok();
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (url != null && url.startsWith(PANEL)) hatada = false;
            }
        });
        web.addJavascriptInterface(new Kopru(), "Uygulama");
        setContentView(web);
        web.loadUrl(PANEL);
        guncelleyici = new Guncelleyici(this, () -> web.evaluateJavascript(
                "window.guncellemeDurumu&&window.guncellemeDurumu()", null));
        guncelleyici.denetle(true);
    }

    private void baglantiYok() {
        String html = "<html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                + "<body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
                + "background:#f4f3ef;font-family:sans-serif;color:#0b0b0b;text-align:center'><div style='padding:0 28px'>"
                + "<div style='font-size:18px;font-weight:600'>İnternet bağlantısı yok</div>"
                + "<div style='color:#52514e;margin-top:8px;font-size:14px'>Robot bulutta çalışmaya devam ediyor; "
                + "bağlantı gelince durumunu burada göreceksiniz.</div>"
                + "<a href='" + PANEL + "' style='display:inline-block;margin-top:18px;padding:10px 18px;border-radius:10px;"
                + "background:#0b0b0b;color:#fff;text-decoration:none'>Yeniden dene</a></div></body></html>";
        web.loadDataWithBaseURL(PANEL, html, "text/html", "utf-8", null);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (hatada && web != null) web.loadUrl(PANEL);
        if (guncelleyici != null) guncelleyici.denetle(false);
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
