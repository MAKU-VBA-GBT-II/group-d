---
name: ajan1-teslim
description: Doğrulanmış Ajan 1 deprem kayıtlarını ortak mesaj sözleşmesine uygun task_result olarak Çekirdeğe teslim eder.
---

# Ajan 1 — Veri Teslimi

Bu skill, doğrulanmış deprem kayıtlarını `docs/mesaj-bicimi.md` sözleşmesine uygun bir `task_result` mesajı olarak Çekirdeğe teslim eder. Akış Ajan 1 → Çekirdek → Ajan 2 biçimindedir: Ajan 1 mesajı `target_agent: "cekirdek"` ile gönderir; Çekirdek doğruladıktan sonra Ajan 2'ye aktarır. Ajan 2'nin okuyacağı tek kayıt dizisi `payload.output.kayitlar[]`'dır.

## Task result yapısı

Her sonuç, başarılı, kısmi veya başarısız olmasından bağımsız olarak aynı üst düzey sözleşme yapısını taşır:

- `envelope`: mesaj kimliği ve yönlendirme üst verisi.
- `payload.task_id`: yanıtlanan işin UUID4 kimliği.
- `payload.status`: yalnızca `success`, `partial` veya `failed`.
- `payload.output.kayit_sayisi`: `payload.output.kayitlar` dizisinin uzunluğuna eşit tam sayı.
- `payload.output.kayitlar[]`: doğrulamadan geçen deprem kayıtlarının tek dizisi.
- `payload.output.data_ref`: üretilen veri dosyasının yolu veya veri özeti.
- `payload.output.summary`: kaynak, zaman/kapsam, kayıt sayısı ve varsa hata/kısmi durumu açıklayan kısa özet.
- `payload.source_ref`: tek bir `url` ve UTC `fetched_at` çifti.
- `payload.tool_trace`: boş olmayan, kullanılan araç adımlarının izi.

Kayıt dizisine `records` adlı alternatif bir alan ekleme. Sayaç `kayit_sayisi`, kayıt nesnelerinin dizisi `kayitlar` alanıdır; sayaç ile dizi uzunluğu her zaman eşleşmelidir.

## Envelope ve kimlikler

`envelope` alanında sözleşmedeki alanları koru: `msg_id`, `created_at`, `source_agent`, `target_agent`, `run_id`, `seq`, `msg_type` ve `schema_version`.

- Her mesaj için yeni UUID4 `msg_id` üret.
- `run_id` oturum boyunca sabit UUID4 olmalı; `seq` her mesajda bir artmalı.
- `source_agent` değeri `ajan1`, `target_agent` değeri `cekirdek`, `msg_type` değeri `task_result`, `schema_version` değeri `1.0` olmalı.
- `created_at`, `source_ref.fetched_at`, kayıt zamanları ve araç izi zamanları ISO 8601 UTC biçiminde, `Z` son ekiyle yazılmalı.
- `payload.task_id`, yanıtlanan görevin UUID4 kimliğidir.

## Deprem kayıtları

Her kayıt `payload.output.kayitlar[]` içinde bir JSON nesnesidir. Zorunlu alanlar `kayit_id`, `buyukluk`, UTC ISO 8601 `tarih_saat`, boş olmayan `konum`, `kaynak`, UTC `uretim_zamani` ve isteğe bağlı eksikleri belirten `eksik_alanlar` listesidir.

`derinlik_km`, `enlem`, `boylam`, `il`, `ilce`, `il_anahtari` ve `buyukluk_turu` kaynakta yoksa `null` olabilir; `eksik_alanlar` bu adları içermelidir. Değerleri 0 veya boş metinle doldurma, il/ilçeyi koordinattan türetme. `olay_zamani` (`tarih_saat`) ve `yer` (`konum`) eski tüketiciler için eş-alanlardır; mevcutsa kanonik alanla aynı değeri taşımalıdır. Kaynağın verdiği `kaynak` ve `uretim_zamani` kayıtta korunur. MGM meteorolojik uyarılarını deprem kayıt dizisine koyma.

## Kaynak ve araç izi

- `payload.source_ref.url` ve `payload.source_ref.fetched_at` zorunludur. Her mesaj tek bir kaynak URL'sini/dosya yolunu ve o kaynağa ait zamanı taşımalıdır. Farklı URL'lerden alınan verileri tek mesaja karıştırma; kaynak başına ayrı `task_result` gönder.
- Başarılı erişimde `fetched_at` gerçek veri çekim zamanıdır. Erişim başarısızsa zorunlu zaman alanını boş bırakma; deneme zamanını kullan ve başarısızlığı `summary` içinde açıkça belirt.
- `payload.tool_trace` en az bir nesne içermeli. Kullanılan her araç adımı için `tool`, `command`, `started_at`, `finished_at` ve tamsayı `exit_code` alanlarını kaydet. Başarısız araç adımı sıfır dışı `exit_code` almalı.
- `output.summary`, hata durumunda erişim/robots/kullanım koşulu hatasını açıkça belirtmeli; başarısız çalışmayı başarılı gibi sunma.

## Durumlara göre teslim

- **Tam başarı:** `status: "success"`; tüm sunulan kayıtlar doğrulanmıştır ve `kayit_sayisi` dizi uzunluğuna eşittir.
- **Kısmi sonuç:** `status: "partial"`; doğrulanan kayıtları teslim et, reddedilen satır sayısını ve red ayrıntılarının konumunu özette belirt. Geçersiz kaydı `kayitlar[]` içine koyma.
- **Başarısız çalışma:** `status: "failed"`; `kayit_sayisi: 0` ve `kayitlar: []` kullan. Yine de tam `envelope`, `task_id`, `source_ref`, boş olmayan `tool_trace`, `data_ref` ve hatayı açıklayan `summary` alanlarını üret.

Örnek başarısız `output`:

```json
{
  "kayit_sayisi": 0,
  "data_ref": "data/ajan1/afad/afad-run-....json",
  "summary": "AFAD veri erişimi başarısız: robots.txt yanıtı geçerli bir politika olarak doğrulanamadı.",
  "kayitlar": []
}
```

Bu parça tek başına mesaj değildir; başarısız `task_result` içinde `payload.output` olarak kullanılır ve mesajın zorunlu `envelope`, `source_ref` ve `tool_trace` alanları ayrıca bulunur.

## Red zarfı task_result değildir

Sözleşmenin red kararı ayrı bir zarf biçimidir; `task_result` yerine kullanılamaz ve `payload.status` değeri `red` yapılmaz. Red yanıtı gerektiğinde mevcut biçimi aynen kullan:

```json
{
  "durum": "red",
  "hedef_ajan": "ajan1",
  "gerekce": "kayitlar[0].enlem geçersiz",
  "sorunlu_alanlar": ["kayitlar[0].enlem"]
}
```

Red zarfında `durum`, `hedef_ajan`, `gerekce` ve `sorunlu_alanlar` alanlarını koru. Onay kararı için de sözleşmedeki mevcut `durum: "onay"`, `hedef_ajan: null`, `gerekce` ve boş `sorunlu_alanlar` biçimini kullan.

## Teslim öncesi kontrol

1. JSON'u `data/ornek-ajan1.json` ve `docs/mesaj-bicimi.md` ile karşılaştır.
2. `target_agent` değerinin `cekirdek` olduğunu doğrula.
3. `kayit_sayisi == len(kayitlar)` ve Ajan 2 yolunun `payload.output.kayitlar[]` olduğunu doğrula.
4. Zorunlu olay alanlarını, UTC zamanlarını, `eksik_alanlar` ile null kaynak alanlarının eşleşmesini ve kayıt başına kaynak/üretim zamanını doğrula.
5. `source_ref` ve boş olmayan `tool_trace` alanlarını, ayrıca bütün UUID4 kimliklerini doğrula.
6. `success`, `partial` veya `failed` durumunu kanıta göre seç; başarısızlıkta da ortak task_result yapısındaki hiçbir zorunlu alanı eksik bırakma.
7. Red zarfı gerekiyorsa onu task_result ile birleştirme; mevcut red biçimini ayrı tut.
