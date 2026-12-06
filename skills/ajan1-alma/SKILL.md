---
name: ajan1-alma
description: docs/oneri.md'de tanımlı AFAD (Playwright), Kandilli (HTTP GET) ve MGM açık kaynaklarından fail-closed robots.txt kapısı, gecikme/zaman aşımı dayanıklılığı ve red zarfıyla yeniden toplama desteğiyle veri toplar.
---

# Ajan 1 — Web Verisi Alma (İnşa Haftası 2)

Bu skill, EMİN SİGORTA (Grup D) için `docs/oneri.md` Bölüm 2'de tanımlanan kamuya açık afet kaynaklarından güncel verileri Çekirdek (Zed ACP) üzerinden kesintisiz biçimde toplar:

1. **AFAD Son Depremler Portalı** (`https://deprem.afad.gov.tr/last-earthquakes.html`) — **Playwright Chromium** (dinamik JavaScript tablosu; Issue #57 `@eofdred` onayı: SPA HTML fallback `/robots.txt` geçerli `Disallow` değildir).
2. **Kandilli Rasathanesi Sismik Arşiv** (`http://www.koeri.boun.edu.tr/scripts/lst0.asp`) — **HTTP GET (`requests`)**, *Boğaziçi Üniversitesi KRDAE-BDTİM* akademik kaynak atfıyla (Issue #57 `@eofdred` onayı).
3. **MGM MeteoUYARI** — Issue #57 (`@eofdred`) yönlendirmesi gereği zaman aşımı ve şema ayrımı nedeniyle **İnşa Haftası 2 kapsamı dışında bırakılmıştır** (`docs/oneri.md`).

## Kaynak, erişim ve dayanıklılık kuralları

- **Fail-closed `robots.txt` kapısı:** Hedef sayfa ve Playwright başlatılmadan önce `evaluate_robots()` çalıştırılır. Açık `Disallow` (`DENIED`), ağ/timeout hatası veya bozuk yanıt durumunda hedef sayfa **hiç açılmaz**, retry yapılmaz ve `robots-check` iziyle `status: "failed"` dönülür. Yalnızca Issue #57'de öğretim elemanının onayladığı AFAD SPA HTML fallback ve Kandilli HTTP 404 durumlarında (düşük hız/bekleme kuralıyla) devam edilir (`--strict-robots` ile kapatılabilir).
- Yalnız herkese açık veri toplanır; giriş (login), parola veya captcha isteyen siteler seçilmez; kişisel veri toplanmaz.
- **Sayfa gecikmesi, zaman aşımı ve boş sonuç dayanıklılığı:** İzinli kaynakta geçici zaman aşımı veya boş tablo geldiğinde `--max-attempts` (varsayılan `2`) ve `--backoff-sec` (varsayılan `2.0`) ile kontrollü yeniden deneme yapılır; tüm denemeler ayrı `tool_trace` girdisiyle kaydedilir. Tüm denemeler başarısız olursa çökmeden `status: "failed"` dönülür.
- **Geri gönderme (red) döngüsü:** Ajan 2 veya Ajan 3'ten gelen red zarfı `--red-zarfi <yol>` ile okunur; `--tur` > `--max-tur` (varsayılan `2`) olduğunda sonsuz döngüyü önlemek için tarayıcı/ağ çağrısı yapılmadan kontrollü durulur.

## Çekirdek üzerinden çalıştırma komutları (`src/ajan1_toplayici.py`)

```bash
# 1. AFAD (Playwright Chromium — canlı veri)
python src/ajan1_toplayici.py --source afad --output data/ajan1/afad/afad-canli-task-result.json --run-id <UUID4> --seq 1 --max-attempts 2 --backoff-sec 2.0

# 2. Kandilli (HTTP GET — B.Ü. KRDAE-BDTİM akademik atıflı canlı veri)
python src/ajan1_toplayici.py --source kandilli --output data/ajan1/kandilli/kandilli-canli-task-result.json --run-id <UUID4> --seq 1

# 3. Ajan 2 veya Ajan 3 red zarfı sonrası yeniden toplama (en fazla 2 tur)
python src/ajan1_toplayici.py --source afad --red-zarfi logs/ajan2-red-kaydi.json --tur 1 --max-tur 2 --run-id <UUID4> --seq 3 --output data/ajan1/afad/afad-yeniden-task-result.json

# 4. Çevrimdışı self-test
python src/ajan1_toplayici.py --self-test
```

## Araç izi (`tool_trace`)

`payload.tool_trace` dizisi boş bırakılamaz. `red-zarfi-okuma`, `robots-check`, `playwright` ve `python-requests` adımlarının her biri zaman damgası (`started_at`, `finished_at` UTC) ve `exit_code` ile kaydedilir.
