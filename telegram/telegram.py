"""Vahid'le Telegram üzerinden konuşma: soru gönder, düğmeli cevapları al.

Gerekenler (depoya ASLA yazılmaz):
  TELEGRAM_BOT_TOKEN  : @BotFather'ın verdiği anahtar (Claude ortam değişkeni)
  TELEGRAM_CHAT_ID    : isteğe bağlı; yoksa bota /start yazan ilk sohbet kullanılır ve
                        docs/ajanlar/telegram.json'a kaydedilir (yalnızca sohbet numarası, gizli değil)

Kullanım:
  python3 tools/telegram.py mesaj "Tur bitti: ..."
  python3 tools/telegram.py soru A-005 "Menü rengi ne olsun?" "Mavi" "Sarı" "Sen seç"
  python3 tools/telegram.py cevaplar      # yeni cevapları okur, docs/ajanlar/cevaplar.json'a ekler, yazdırır
  python3 tools/telegram.py foto yol.png "açıklama"

Sorular sırayla gelir: biri cevaplanınca (düğme ya da yazı) sıradaki gönderilir. Erişim yoksa komut hata vermeden
"telegram kapalı" yazar; turlar işine devam eder.
"""
import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request

import subprocess
import time

KOK = pathlib.Path(__file__).resolve().parent.parent
# Soru sırası ve cevaplar, herkese açık dolmus-office deposunda tutulur: orada GitHub Actions her
# 5 dakikada bir botu dinler (telegram/telegram.py dinle), cevabı kaydeder ve sıradaki soruyu yollar.
OFIS = pathlib.Path(os.environ.get("OFIS_DIZIN", KOK.parent / "dolmus-office"))
if (OFIS / ".git").exists():
    AYAR = OFIS / "telegram" / "durum.json"
    CEVAPLAR = OFIS / "telegram" / "cevaplar.json"
else:
    AYAR = KOK / "docs" / "ajanlar" / "telegram.json"
    CEVAPLAR = KOK / "docs" / "ajanlar" / "cevaplar.json"


def _yayinla(not_: str) -> None:
    """Ofis deposundaki durum değiştiyse gönder (Actions ve turlar aynı dosyaları kullanır)."""
    if not (OFIS / ".git").exists():
        return
    git = ["git", "-C", str(OFIS)]
    try:
        subprocess.run(git + ["add", "telegram"], check=True, capture_output=True, timeout=30)
        if subprocess.run(git + ["diff", "--cached", "--quiet"], timeout=30).returncode == 0:
            return
        subprocess.run(git + ["commit", "-q", "-m", f"telegram: {not_}"], check=True, capture_output=True, timeout=30)
        subprocess.run(git + ["pull", "-q", "--rebase", "-X", "theirs"], capture_output=True, timeout=60)
        subprocess.run(git + ["-c", "push.negotiate=true", "push", "-q"], check=True, capture_output=True, timeout=60)
    except Exception as e:
        print(f"(telegram durumu gönderilemedi: {e})")


def _ayar() -> dict:
    return json.loads(AYAR.read_text(encoding="utf-8")) if AYAR.exists() else {}


def _kaydet(yol: pathlib.Path, veri) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")


def _api(metot: str, _sure: int = 20, **param):
    anahtar = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not anahtar:
        raise RuntimeError("TELEGRAM_BOT_TOKEN tanımlı değil")
    veri = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in param.items()}).encode()
    istek = urllib.request.Request(f"https://api.telegram.org/bot{anahtar}/{metot}", data=veri)
    with urllib.request.urlopen(istek, timeout=_sure) as yanit:
        sonuc = json.loads(yanit.read().decode())
    if not sonuc.get("ok"):
        raise RuntimeError(sonuc.get("description", "Telegram hatası"))
    return sonuc["result"]


def _guncellemeler(bekle: int = 0) -> list:
    ayar = _ayar()
    sonuc = _api("getUpdates", _sure=bekle + 20, offset=ayar.get("offset", 0), timeout=bekle)
    if sonuc:
        ayar["offset"] = sonuc[-1]["update_id"] + 1
    for g in sonuc:   # sohbet numarasını ilk mesajdan öğren
        m = g.get("message") or (g.get("callback_query") or {}).get("message")
        if m and not ayar.get("chat_id"):
            ayar["chat_id"] = m["chat"]["id"]
    _kaydet(AYAR, ayar)
    return sonuc


def _sohbet() -> int:
    cid = os.environ.get("TELEGRAM_CHAT_ID") or _ayar().get("chat_id")
    if not cid:
        _guncellemeler()
        cid = _ayar().get("chat_id")
    if not cid:
        raise RuntimeError("sohbet bulunamadı: Vahid bota /start yazmalı")
    return int(cid)


def mesaj(metin: str) -> None:
    _api("sendMessage", chat_id=_sohbet(), text=metin[:4000])


def _gonder_siradaki(ayar: dict) -> None:
    """Kuyruktaki ilk soruyu düğmeleriyle gönderir; aynı anda yalnız bir soru sorulur."""
    kuyruk = ayar.setdefault("kuyruk", [])
    if ayar.get("aktif") or not kuyruk:
        return
    s = kuyruk.pop(0)
    kalan = f"\n\n(Sırada {len(kuyruk)} soru daha var.)" if kuyruk else ""
    klavye = {"keyboard": [[{"text": x}] for x in s["secenekler"]], "resize_keyboard": True,
              "one_time_keyboard": True}
    m = _api("sendMessage", chat_id=_sohbet(), text=f"❓ {s['no']}\n{s['metin']}{kalan}",
             reply_markup=klavye if s["secenekler"] else {"remove_keyboard": True})
    ayar["aktif"] = {"no": s["no"], "secenekler": s["secenekler"], "mesaj": m["message_id"]}


def soru(no: str, metin: str, secenekler: list) -> None:
    ayar = _ayar()
    kuyruk = ayar.setdefault("kuyruk", [])
    if all(q["no"] != no for q in kuyruk) and (ayar.get("aktif") or {}).get("no") != no:
        kuyruk.append({"no": no, "metin": metin, "secenekler": secenekler})
    _gonder_siradaki(ayar)
    _kaydet(AYAR, ayar)


def foto(yol: str, aciklama: str = "") -> None:
    import uuid
    anahtar = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not anahtar:
        raise RuntimeError("TELEGRAM_BOT_TOKEN tanımlı değil")
    sinir = uuid.uuid4().hex
    govde = b""
    for ad, deger in (("chat_id", str(_sohbet())), ("caption", aciklama[:1000])):
        govde += f"--{sinir}\r\nContent-Disposition: form-data; name=\"{ad}\"\r\n\r\n{deger}\r\n".encode()
    govde += (f"--{sinir}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{pathlib.Path(yol).name}\"\r\n"
              "Content-Type: image/png\r\n\r\n").encode() + pathlib.Path(yol).read_bytes() + f"\r\n--{sinir}--\r\n".encode()
    istek = urllib.request.Request(f"https://api.telegram.org/bot{anahtar}/sendPhoto", data=govde,
                                   headers={"Content-Type": f"multipart/form-data; boundary={sinir}"})
    with urllib.request.urlopen(istek, timeout=60) as yanit:
        if not json.loads(yanit.read().decode()).get("ok"):
            raise RuntimeError("foto gönderilemedi")


def cevaplar(bekle: int = 0) -> list:
    """Yeni mesajları okur. Açık sorunun cevabıysa kaydeder ve sıradaki soruyu gönderir."""
    yeni = []
    for g in _guncellemeler(bekle):
        m = g.get("message") or {}
        metin = m.get("text", "")
        if not metin or metin == "/start":
            continue
        ayar = _ayar()
        aktif = ayar.get("aktif")
        no = aktif["no"] if aktif else "genel"
        if not aktif:   # aynı düğmeye art arda basmaları yok say
            onceki = (json.loads(CEVAPLAR.read_text(encoding="utf-8")) if CEVAPLAR.exists() else []) + yeni
            if onceki and onceki[-1]["cevap"] == metin and m["date"] - onceki[-1]["zaman"] < 600:
                continue
        yeni.append({"no": no, "cevap": metin, "zaman": m["date"], "islendi": False})
        if aktif:
            ayar["aktif"] = None
            try:
                sira = ayar.get("kuyruk", [])
                _api("sendMessage", chat_id=_sohbet(), reply_markup={"remove_keyboard": True},
                     text=f"✅ {no}: {metin}" + ("" if sira else "\nBekleyen soru kalmadı."))
                _gonder_siradaki(ayar)
            except Exception:
                pass
        _kaydet(AYAR, ayar)
    if yeni:
        eski = json.loads(CEVAPLAR.read_text(encoding="utf-8")) if CEVAPLAR.exists() else []
        _kaydet(CEVAPLAR, eski + yeni)
    return yeni


def surekli(saniye: int) -> None:
    """GitHub Actions: belirtilen süre boyunca botu canlı dinler; cevap anında kaydedilir,
    turların kuyruğa eklediği sorular en geç bir dakikada gönderilir."""
    bitis = time.time() + saniye
    while time.time() < bitis:
        if (OFIS / ".git").exists():
            subprocess.run(["git", "-C", str(OFIS), "pull", "-q", "--rebase", "--autostash"],
                           capture_output=True, timeout=60)
        try:
            ayar = _ayar()
            if not ayar.get("aktif") and ayar.get("kuyruk"):
                _gonder_siradaki(ayar)
                _kaydet(AYAR, ayar)
            cevaplar(bekle=50)
        except Exception as e:
            print(f"(telegram hatası: {e})")
            time.sleep(30)
        _yayinla("dinle")


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    try:
        komut = sys.argv[1]
        if komut == "mesaj":
            mesaj(sys.argv[2])
        elif komut == "soru":
            soru(sys.argv[2], sys.argv[3], sys.argv[4:])
        elif komut == "foto":
            foto(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
        elif komut == "surekli":     # GitHub Actions: saatlerce canlı dinle
            surekli(int(sys.argv[2]) if len(sys.argv) > 2 else 3600)
        elif komut == "dinle":       # GitHub Actions: cevapları kaydet, sıradakini sor
            cevaplar()
        elif komut == "cevaplar":    # turlar: işlenmemiş bütün cevapları ver ve işlendi say
            cevaplar()
            tum = json.loads(CEVAPLAR.read_text(encoding="utf-8")) if CEVAPLAR.exists() else []
            for c in tum:
                if not c.get("islendi", True):
                    print(f"{c['no']}: {c['cevap']}")
                    c["islendi"] = True
            _kaydet(CEVAPLAR, tum)
        else:
            sys.exit(__doc__)
    except Exception as e:   # Telegram yardımcıdır; turu durdurmaz
        print(f"(telegram kapalı: {e})")
    _yayinla(" ".join(sys.argv[1:3]))


if __name__ == "__main__":
    main()
