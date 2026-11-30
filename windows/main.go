// BIST Konsey Robotu - Windows izleyici. Bulutta çalışan robotun panelini uygulama penceresinde açar.
// Açılışta GitHub'daki son sürümü denetler; daha yenisi varsa "Güncellensin mi?" diye sorar ve kendini yeniler.
package main

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const (
	adres    = "https://klnfrvr3.github.io/Bist-robot/"
	sonSurum = "https://api.github.com/repos/klnfrvr3/Bist-robot/releases/latest"
	exeAdi   = "BIST-Konsey-Robotu.exe"
	mbYesNo  = 0x04
	mbIcon   = 0x40
	mbOK     = 0x00
	idYes    = 6
)

// Derlemede -ldflags "-X main.surum=N" ile verilir (GitHub sürüm numarası).
var surum = "0"

var mesajKutusu = syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")

func sor(baslik, metin string, tip uintptr) int {
	b, _ := syscall.UTF16PtrFromString(baslik)
	m, _ := syscall.UTF16PtrFromString(metin)
	r, _, _ := mesajKutusu.Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(b)), tip)
	return int(r)
}

func calistir(yol string, arg ...string) bool {
	if _, err := os.Stat(yol); err != nil {
		return false
	}
	c := exec.Command(yol, arg...)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	return c.Start() == nil
}

func paneliAc() {
	kokler := []string{os.Getenv("ProgramFiles(x86)"), os.Getenv("ProgramFiles"), os.Getenv("LocalAppData")}
	for _, t := range []string{`Microsoft\Edge\Application\msedge.exe`, `Google\Chrome\Application\chrome.exe`} {
		for _, k := range kokler {
			if k != "" && calistir(filepath.Join(k, t), "--app="+adres, "--window-size=1280,860") {
				return
			}
		}
	}
	c := exec.Command("rundll32", "url.dll,FileProtocolHandler", adres)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	_ = c.Start()
}

type surumBilgi struct {
	Etiket   string `json:"tag_name"`
	Dosyalar []struct {
		Ad  string `json:"name"`
		Url string `json:"browser_download_url"`
	} `json:"assets"`
}

// guncelle: yeni sürüm indirildi ve başlatıldıysa true döner (bu süreç kapanmalı).
func guncelle() bool {
	ben, err := os.Executable()
	if err != nil {
		return false
	}
	os.Remove(ben + ".eski") // önceki güncellemeden kalan
	istemci := &http.Client{Timeout: 15 * time.Second}
	r, err := istemci.Get(sonSurum)
	if err != nil {
		return false
	}
	defer r.Body.Close()
	var s surumBilgi
	if r.StatusCode != 200 || json.NewDecoder(r.Body).Decode(&s) != nil {
		return false
	}
	no, err1 := strconv.Atoi(s.Etiket[strings.LastIndex(s.Etiket, ".")+1:])
	kendi, err2 := strconv.Atoi(surum)
	if err1 != nil || err2 != nil || no <= kendi {
		return false
	}
	url := ""
	for _, d := range s.Dosyalar {
		if d.Ad == exeAdi {
			url = d.Url
		}
	}
	if url == "" {
		return false
	}
	ad := strings.TrimPrefix(s.Etiket, "v")
	if sor("BIST Konsey", "Yeni sürüm hazır: "+ad+"\n\nŞimdi güncellensin mi?", mbYesNo|mbIcon) != idYes {
		return false
	}
	uzun := &http.Client{Timeout: 5 * time.Minute}
	d, err := uzun.Get(url)
	if err != nil || d.StatusCode != 200 {
		sor("BIST Konsey", "Güncelleme indirilemedi. İnternet bağlantısını kontrol edin.", mbOK)
		return false
	}
	defer d.Body.Close()
	yeni := ben + ".yeni"
	f, err := os.Create(yeni)
	if err != nil {
		return false
	}
	_, err = io.Copy(f, d.Body)
	f.Close()
	if err != nil {
		os.Remove(yeni)
		return false
	}
	if os.Rename(ben, ben+".eski") != nil {
		os.Remove(yeni)
		return false
	}
	if os.Rename(yeni, ben) != nil {
		os.Rename(ben+".eski", ben)
		return false
	}
	return calistir(ben)
}

func main() {
	if guncelle() {
		return
	}
	paneliAc()
}
