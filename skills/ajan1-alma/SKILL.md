---
name: ajan1-alma
description: docs/oneri.md'de tanımlı AFAD (Playwright), Kandilli (HTTP GET) ve MGM açık kaynaklarından kurallara uyarak güncel afet verilerini toplar; her kaydın kaynak ve üretim zamanını korur.
---

# Ajan 1 — Web Verisi Alma

Bu skill, EMİN SİGORTA (Grup D) için `docs/oneri.md` Bölüm 2'de tanımlanan kamuya açık afet kaynaklarından güncel verileri toplar:

1. **AFAD Son Depremler Portalı** (`https://deprem.afad.gov.tr/last-earthquakes.html`) — **Playwright Chromium** (dinamik JavaScript tablosu).
2. **Kandilli Rasathanesi Sismik Arşiv** (`http://www.koeri.boun.edu.tr/scripts/lst0.asp`) — **HTTP GET (`requests`)**, *Boğaziçi Üniversitesi KRDAE-BDTİM* akademik kaynak atfıyla.
3. **MGM MeteoUYARI** (`https://www.mgm.gov.tr/Meteouyari/turkiye.aspx`) — **Playwright Chromium** (`robots.txt` `Allow: /`; meteorolojik uyarılar deprem kayıt şemasına karıştırılmaz).

## Kaynak ve erişim kuralları

- Yalnız herkese açık veri toplanır; giriş (login), parola veya captcha isteyen siteler seçilmez.
- Kişisel veri (yorum, isim, profil vb.) kesinlikle toplanmaz.
- Her kaynak için `robots.txt` ve kullanım şartları kontrol edilir; istekler arasına bekleme (`--wait-sec`) konur.
- Erişim başarısız olursa veya sayfa zaman aşımına uğrarsa (ör. MGM timeout) uydurma/sentetik veri üretilmez; `status: "failed"` ve araç izi (`tool_trace`) ile açıkça bildirilir.

## Çalıştırma adımları (`src/ajan1_toplayici.py`)

```bash
# 1. AFAD (Playwright Chromium — JS tablosu canlı veri)
python src/ajan1_toplayici.py --source afad --output data/ajan1/afad/afad-canli-task-result.json

# 2. Kandilli (HTTP GET — B.Ü. KRDAE-BDTİM akademik atıflı canlı veri)
python src/ajan1_toplayici.py --source kandilli --output data/ajan1/kandilli/kandilli-canli-task-result.json

# 3. Çevrimdışı ayrıştırma ve şema doğrulama (self-test)
python src/ajan1_toplayici.py --self-test
```

## Araç izi (`tool_trace`)

`payload.tool_trace` dizisi boş bırakılamaz. Playwright ve HTTP GET dâhil her araç adımı için `tool`, `command`, `started_at`, `finished_at` (ISO 8601 UTC) ve `exit_code` kaydedilir.

## Çıktı

Ham veriler `ajan1-isleme` skill'i ile doğrulanır ve `ajan1-teslim` skill'i ile `docs/mesaj-bicimi.md` sözleşmesine uygun `task_result` zarfıyla Çekirdeğe teslim edilir.
