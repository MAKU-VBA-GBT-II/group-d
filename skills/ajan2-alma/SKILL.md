---
name: ajan2-alma
description: Ajan 1 çıktısını veya ara veriyi teslim alma, girdi doğrulama ve eksik/hatalı veride red zarfı üretme kural seti.
version: 1.2
---

# Ajan 2: Veri Alma ve Doğrulama Becerisi (Skill)

**Sorumlu:** Gülbahar VAROL (Ajan 2 — Veri İşleme ve Eşleme)  
**Araç / Çalışma Ortamı:** Python / ACP uyumlu ajanlarla kullanılabilir  

## Amaç
Bu beceri, Ajan 1'den (Web Veri Toplayıcı) veya ara dosya deposundan gelen afet risk verilerinin `docs/mesaj-bicimi.md` İçerik Sözleşmesi'ne uygunluğunu denetler.

## Doğrulama Kuralları
1. **Zarf Denetimi (Envelope):**
   * `msg_id` UUID formatında olmalıdır.
   * `source_agent` 'ajan1' ve `target_agent` 'ajan2' (veya 'cekirdek') olmalıdır.
   * `schema_version` "1.0" ile uyuşmalıdır.
2. **Yük Denetimi (Payload):**
   * `payload.output.kayitlar` dizisi boş olmamalıdır.
   * `payload.output.kayit_sayisi` dizi uzunluğuna eşit olmalıdır. Her kayıtta `kayit_id`, `olay_zamani`, `enlem`, `boylam`, `derinlik_km`, `buyukluk`, `il`, `ilce`, `il_anahtari`, `kaynak`, `uretim_zamani` zorunludur. Eski örnekteki `payload.data`, `deprem_id`, `tarih_saat` ve `records` alanları yalnızca geriye uyumluluk için okunur.
3. **Zaman Damgası Kontrolü:**
   * Üretim ve kaynak çekim zamanı 14 günden eski olmamalı, ISO 8601 UTC standardında olmalıdır.

## Hata / Red Durumu (Geri Gönderme Zarfı)
Doğrulama kurallarından herhangi biri ihlal edilirse işlem durdurulur ve Ajan 1'e standart red zarfı iletilir:
* `durum`: "red"
* `hedef_ajan`: "ajan1"
* `gerekce`: Sözleşmeye aykırılık gerekçesi
* `sorunlu_alanlar`: Hatalı veya eksik alanların listesi
* Kayıt dosyası: `logs/ajan2-red-kaydi.json`

## Kaynak bağımsız giriş
`tarih_saat` ve `konum` kanonik alanlarını kabul et; eski `olay_zamani` biçimini koru. Yeni biçimde kaynak adı boş olmayan metindir. Coğrafi alanların null olması `eksik_alanlar` ile bildirilirse red nedeni değildir; kaynak, kimlik, büyüklük ve üretim zamanı zorunlu kalır.

## Hafta 2 — Çekirdek üzerinden gerçek girdi
Çekirdek tarafından verilen oturum/tur dosyasını `--input` ile al; örnek dosyaya kendiliğinden dönme. `--red-output` ile verilen göreceli dosyaya gerekçeli red yaz; geçersiz girdide çıkış kodu 1, geçerli girdide analiz devam eder. Red hedefi ajan1; yeniden çalıştırma ve en fazla iki tur sınırı Çekirdek sorumluluğundadır. Kaynak çekim ve üretim zamanını, kayıt kimliğini ve sayısal alanları doğrula.

## Hafta 3 - Capraz OS uyumlulugu
- Windows, macOS ve Linux icin proje kokune gore goreli dosya yollari kullan.
- Dosya yollarini pathlib ile isle; sabit makine yolu kullanma.
- JSON girdilerini ve red zarflarini BOM icermeyen UTF-8 biciminde isle.
- ACP calismalarinda Cekirdek tarafindan hazirlanan sanal ortam ve PYTHONUTF8=1 ayarini kullan.
- Oturum kayitlarina kisisel klasor yollarini veya gizli bilgileri yazma.
- Girdi dogrulama ve red kurallarini isletim sistemine gore degistirme.


## TR61 — entegrasyon taslağı
TR61 tarihsel olay tarihlerini güncel olay filtresiyle eleme. Kaynak ve üretim zamanlarının güncelliğini kontrol et; 43 ilçe tehlike katmanını ve gerçek kaynak referanslarını iste.

## TR61 V3 — Fiyatsız portföy (#112)
`--tr61-v3` verildiğinde poliçe CSV'sinde `prim_tutari` isteme. Sütun varsa kullanma. Zorunlu sütunlar için [TR61 V3 katsayı ve çıktı sözleşmesi](../../docs/tr61-katsayi-sozlesmesi.md) belgesine uy.
