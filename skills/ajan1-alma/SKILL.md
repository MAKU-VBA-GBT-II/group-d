---
name: ajan1-alma
description: docs/oneri.md'de tanımlı AFAD (Playwright), Kandilli (HTTP GET) ve MGM açık kaynaklarından fail-closed robots.txt kapısı, gecikme/zaman aşımı dayanıklılığı ve red zarfıyla yeniden toplama desteğiyle veri toplar.
---

# Ajan 1 — Web Verisi Alma (İnşa Haftası 2)

Bu skill, EMİN SİGORTA (Grup D) için `docs/oneri.md` Bölüm 2'de tanımlanan kamuya açık afet kaynaklarından güncel verileri Çekirdek (Zed ACP) üzerinden kesintisiz biçimde toplar:

1. **AFAD Son Depremler Portalı** (`https://deprem.afad.gov.tr/last-earthquakes.html`) — **Playwright Chromium** (dinamik JavaScript tablosu).
2. **Kandilli Rasathanesi Sismik Arşiv** (`http://www.koeri.boun.edu.tr/scripts/lst0.asp`) — **HTTP GET (`requests`)**, *Boğaziçi Üniversitesi KRDAE-BDTİM* akademik kaynak atfıyla.
3. **MGM MeteoUYARI** (`https://www.mgm.gov.tr/Meteouyari/turkiye.aspx`) — **Playwright Chromium** (`robots.txt` `Allow: /`; meteorolojik uyarılar deprem kayıt şemasına karıştırılmaz).

## Kaynak, erişim ve dayanıklılık kuralları

- **Fail-closed `robots.txt` kapısı:** Hedef sayfa ve Playwright başlatılmadan önce `evaluate_robots()` çalıştırılır. Karar `ALLOWED` değilse (`DENIED` veya `UNKNOWN`) hedef sayfa **hiç açılmaz**, retry yapılmaz ve `robots-check` iziyle `status: "failed"` dönülür.
- Yalnız herkese açık veri toplanır; giriş (login), parola veya captcha isteyen siteler seçilmez; kişisel veri toplanmaz.
- **Sayfa gecikmesi, zaman aşımı ve boş sonuç dayanıklılığı:** İzinli kaynakta geçici zaman aşımı veya boş tablo geldiğinde `--max-attempts` (varsayılan `2`) ve `--backoff-sec` (varsayılan `2.0`) ile kontrollü yeniden deneme yapılır; tüm denemeler ayrı `tool_trace` girdisiyle kaydedilir. Tüm denemeler başarısız olursa çökmeden `status: "failed"` dönülür.
- **Geri gönderme (red) döngüsü:** Ajan 2 veya Ajan 3'ten gelen red zarfı `--red-zarfi <yol>` ile okunur; `--tur` > `--max-tur` (varsayılan `2`) olduğunda sonsuz döngüyü önlemek için tarayıcı/ağ çağrısı yapılmadan kontrollü durulur.

## Çekirdek üzerinden çalıştırma komutları (`src/ajan1_toplayici.py`)

```bash
# Normal canlı toplama (Çekirdek run_id ve seq koruyarak, göreceli yollarla)
python src/ajan1_toplayici.py --source afad --output data/ajan1/afad/afad-canli-task-result.json --run-id <UUID4> --seq 1 --max-attempts 2 --backoff-sec 2.0

# Kandilli (akademik atıf belgesi kapsamında 404 opt-in ile)
python src/ajan1_toplayici.py --source kandilli --allow-kandilli-academic-404 --output data/ajan1/kandilli/kandilli-canli-task-result.json --run-id <UUID4> --seq 1

# Ajan 2 veya Ajan 3 red zarfı sonrası yeniden toplama (en fazla 2 tur)
python src/ajan1_toplayici.py --source kandilli --allow-kandilli-academic-404 --red-zarfi logs/ajan2-red-kaydi.json --tur 1 --max-tur 2 --run-id <UUID4> --seq 3 --output data/ajan1/kandilli/kandilli-yeniden-task-result.json

# Çevrimdışı self-test
python src/ajan1_toplayici.py --self-test
```

## Araç izi (`tool_trace`)

`payload.tool_trace` dizisi boş bırakılamaz. `red-zarfi-okuma`, `robots-check`, `playwright` ve `python-requests` adımlarının her biri zaman damgası (`started_at`, `finished_at` UTC) ve `exit_code` ile kaydedilir.
