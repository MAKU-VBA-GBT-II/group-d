# Çok Ajanlı Sistem — Ortak Mesaj Biçimi Belgesi

**Şirket:** EMİN SİGORTA (Grup D)  
**Ders:** VBA II  
**Yazar(lar):** Ayşe AYDIN (Çekirdek ve Arayüz) · Fatma Nisa ARSLAN (Junior Destek / Veri Sözlüğü)  
**Tarih:** 2026-11-26  
**Durum:** Taslak — İnceleme bekleniyor

---

## Amaç

Bu belge, EMİN SİGORTA'nın çok ajanlı sisteminde Çekirdek ve Arayüz bileşeninin ajanlar arasında taşıdığı mesajların **ortak yapısını ve alanlarını** tanımlar.  
Her ajan (Ajan 1, Ajan 2, Ajan 3), giriş ve çıkışlarını bu biçimde formatlar.  
Çekirdek bu biçimin doğruluğunu doğrular; uyumsuz mesajlar reddedilir.

---

## 1. Üst Veri (Envelope) — Her Mesajda Zorunlu

```json
{
  "envelope": {
    "msg_id": "string (UUID4)",
    "created_at": "string (ISO 8601, örn. '2026-11-26T10:00:00Z')",
    "source_agent": "string ('cekirdek' | 'ajan1' | 'ajan2' | 'ajan3')",
    "target_agent": "string ('cekirdek' | 'ajan1' | 'ajan2' | 'ajan3')",
    "run_id": "string (UUID4, tüm oturum boyunca sabit)",
    "seq": "integer (1'den başlar, her mesajda 1 artar)",
    "msg_type": "string (aşağıdaki türlerden biri)",
    "schema_version": "string (şu an '1.0')"
  }
}
```

### 1.1 Mesaj Türleri (`msg_type`)

| Tür | Açıklama |
|---|---|
| `task_request` | Çekirdek → Ajan: iş talebi |
| `task_result` | Ajan → Çekirdek: iş sonucu |
| `permission_request` | Ajan → Çekirdek: kullanıcı onayı isteniyor |
| `permission_response` | Çekirdek → Ajan: kullanıcı kararı iletiliyor |
| `progress_update` | Ajan → Çekirdek: ara durum bildirimi |
| `error` | Herhangi → Çekirdek: hata bildirimi |
| `retry_request` | Çekirdek → Ajan: işi geri al ve yeniden yap |

---

## 2. Yük (Payload) — `msg_type`'a Göre

### 2.1 `task_request`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "task_id": "string (UUID4)",
    "task_name": "string (örn. 'deprem-veri-topla')",
    "description": "string",
    "inputs": {
      "data_sources": ["string"],
      "parameters": {}
    },
    "deadline_sec": "integer (opsiyonel, saniye cinsinden zaman aşımı)"
  }
}
```

### 2.2 `task_result`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "task_id": "string (referans — hangi task_request'e yanıt)",
    "status": "string ('success' | 'partial' | 'failed')",
    "output": {
      "records": "integer (üretilen / işlenen kayıt sayısı)",
      "data_ref": "string (dosya yolu veya veri özeti)",
      "summary": "string (1-2 cümle açıklama)"
    },
    "tool_trace": [
      {
        "tool": "string (kullanılan araç adı, örn. 'playwright', 'pandas')",
        "command": "string",
        "started_at": "string (ISO 8601)",
        "finished_at": "string (ISO 8601)",
        "exit_code": "integer"
      }
    ],
    "source_ref": {
      "url": "string (veri çekilen kaynak URL, varsa)",
      "fetched_at": "string (ISO 8601)"
    }
  }
}
```

> **Not:** `tool_trace` dizisi boş bırakılamaz — Duyuru 10 kuralı gereği her araç kullanımının izi burada tutulur. İzsiz iş yapılmamış sayılır.

### 2.3 `permission_request`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "permission_id": "string (UUID4)",
    "task_id": "string",
    "action": "string (kullanıcıya gösterilecek eylem açıklaması)",
    "risk_level": "string ('low' | 'medium' | 'high')",
    "details": "string (opsiyonel ek bilgi)"
  }
}
```

### 2.4 `permission_response`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "permission_id": "string (referans)",
    "decision": "string ('approved' | 'rejected')",
    "decided_at": "string (ISO 8601)"
  }
}
```

### 2.5 `progress_update`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "task_id": "string",
    "step": "string (kısa açıklama, örn. 'AFAD sayfası yüklendi')",
    "percent": "integer (0–100, bilinmiyorsa -1)",
    "timestamp": "string (ISO 8601)"
  }
}
```

### 2.6 `error`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "task_id": "string",
    "error_code": "string",
    "error_message": "string",
    "recoverable": "boolean",
    "timestamp": "string (ISO 8601)"
  }
}
```

### 2.7 `retry_request`
```json
{
  "envelope": { "...": "..." },
  "payload": {
    "original_task_id": "string",
    "reason": "string",
    "adjustments": "object (opsiyonel, değişen parametreler)"
  }
}
```

---

## 3. İçerik Sözleşmesi (Ajanlar Arası Çıktılar)

> Her kayıtta `kaynak` ve `uretim_zamani` zorunludur. Bu iki alan olmadan kayıt geçersiz sayılır ve kırmızı zarf (red) ile geri gönderilir.

### 3.1 Ajan 1 → Ajan 2: `output.kayitlar[]`

| Alan | Tip | Zorunlu | Açıklama |
|---|---|---|---|
| `kayit_id` | string | Evet | Kayıt kimliği (örn. `"EQ-20261129-001"`) |
| `olay_zamani` | string (ISO 8601 UTC) | Evet | Depremin gerçekleştiği zaman |
| `enlem` | number | Evet | Coğrafi enlem koordinatı |
| `boylam` | number | Evet | Coğrafi boylam koordinatı |
| `derinlik_km` | number | Evet | Derinlik (kilometre) |
| `buyukluk` | number | Evet | Büyüklük değeri (ML, Mw vb.) |
| `il` | string | Evet | İl adı (Türkçe, orijinal yazım) |
| `ilce` | string | Evet | İlçe adı |
| `il_anahtari` | string | Evet | Normalize il adı — ASCII, büyük harf (örn. `"KAHRAMANMARAS"`). Poliçe tablosuyla eşleşmede kullanılır. |
| `kaynak` | string (`'afad'` \| `'kandilli'` \| `'mgm'`) | Evet | Verinin çekildiği kaynak |
| `uretim_zamani` | string (ISO 8601 UTC) | Evet | Verinin çekildiği/işlendiği an |

> **Not:** `ornek-ajan1.json`'da `deprem_id` alanı `kayit_id` karşılığıdır; `tarih_saat` alanı `olay_zamani` karşılığıdır. Skill yazarken bu eşleştirmeye dikkat et.

### 3.2 Ajan 2 → Ajan 3: `output.bolge_riskleri[]`

| Alan | Tip | Zorunlu | Açıklama |
|---|---|---|---|
| `il_anahtari` | string | Evet | Normalize il adı (3.1 ile aynı biçim) |
| `ilce` | string | Evet | İlçe adı |
| `police_turu` | string | Evet | Poliçe türü (örn. `"DASK"`, `"Konut Sigortası"`) |
| `risk_skoru` | number (0–100) | Evet | Hesaplanan risk skoru |
| `prim_katsayisi` | number | Evet | Önerilen prim katsayısı |
| `kaynak` | string | Evet | Hesapta kullanılan Ajan 1 `kayit_id`'leri (virgülle ayrılmış) |
| `uretim_zamani` | string (ISO 8601 UTC) | Evet | Hesabın yapıldığı zaman |

> **TR61 V3 (#112):** `payload.output.model` değeri `tr61-v3-taslak` ise `prim_katsayisi`, ilçe riskinin 43 ilçenin ortalama riskine oranıdır. Mesajda TL cinsinden prim alanı bulunmaz, `katsayi_referansi`, `teminat_kararlari`, `teminat_ozeti` ve `oneri_durumu` zorunludur. Ayrıntılar: [katsayı ve çıktı sözleşmesi](tr61-katsayi-sozlesmesi.md), [teminat kararı kuralı](tr61-teminat-karari.md), [öneri cümleleri](tr61-oneri-sozlesmesi.md).

### 3.3 Red Zarfı (Ajan 2 veya Ajan 3 döner)

Bir ajan gelen veriyi geçersiz bulursa aşağıdaki zarfı döndürür. Çekirdek bu zarfı alır, `gerekce`'yi taşıyarak hedef ajana yeniden iş verir.

```json
{
  "durum": "red",
  "hedef_ajan": "ajan1",
  "gerekce": "kayitlar[3].uretim_zamani 14 günden eski",
  "sorunlu_alanlar": ["kayitlar[3].uretim_zamani"]
}
```

| Alan | Tip | Zorunlu | Açıklama |
|---|---|---|---|
| `durum` | string (`'onay'` \| `'red'`) | Evet | İşlem kararı |
| `hedef_ajan` | string \| null | Evet | Redde kimin düzeltmesi gerektiği; onayda `null` |
| `gerekce` | string | Evet | İnsan okunabilir açıklama |
| `sorunlu_alanlar` | string[] | Evet | Sorunlu alan yolları (onayda boş dizi `[]`) |

**Onay örneği:**
```json
{
  "durum": "onay",
  "hedef_ajan": null,
  "gerekce": "Tüm zorunlu alanlar ve kaynak/uretim_zamani bilgileri eksiksiz.",
  "sorunlu_alanlar": []
}
```

**TR61 V3 onayı (#113):** Ajan 3 onay zarfına iki alan daha ekler. İkisi de denetlenen veriden hesaplanır, red zarfında bulunmaz.

| Alan | Tip | Açıklama |
|---|---|---|
| `yonetici_ozeti` | string | Raporun ilk sayfası için en fazla dört cümle. TL fiyat ve poliçe kimliği içermez |
| `one_cikan_sayilar` | object | `ilce_sayisi`, `police_sayisi`, `ortalama_risk`, `en_yuksek_katsayi`, `en_dusuk_katsayi` (`ilce`, `katsayi`), `birin_altinda`, `bire_esit`, `birin_ustunde`, `artir`, `koru`, `azalt` |

---

## 4. Doğrulama Kuralları

| # | Kural | Uygulayan |
|---|---|---|
| V1 | `msg_id` UUID4 biçiminde olmalı | Çekirdek |
| V2 | `created_at` ve tüm tarih alanları ISO 8601 UTC biçiminde olmalı | Çekirdek |
| V3 | `source_agent` ve `target_agent` izin verilen değerlerden biri olmalı | Çekirdek |
| V4 | `seq` önceki değerden tam 1 fazla olmalı (sıra kontrolü) | Çekirdek |
| V5 | `task_result`'ta `tool_trace` dizisi en az 1 girdi içermeli | Çekirdek |
| V6 | `payload` alanı `msg_type`'a uygun zorunlu anahtarları içermeli | Çekirdek |
| V7 | `schema_version` bu belgenin versiyonuyla eşleşmeli | Çekirdek |

Doğrulama başarısız olursa Çekirdek `error` mesajı gönderir ve iş kaydedilmez.

---

## 5. Tam Örnek: Ajan 1 → Çekirdek Veri Teslimi

```json
{
  "envelope": {
    "msg_id": "b3d2a1f0-1234-4abc-8def-000000000001",
    "created_at": "2026-11-26T10:05:00Z",
    "source_agent": "ajan1",
    "target_agent": "cekirdek",
    "run_id": "a0b1c2d3-0000-4000-8000-000000000000",
    "seq": 3,
    "msg_type": "task_result",
    "schema_version": "1.0"
  },
  "payload": {
    "task_id": "task-ajan1-001",
    "status": "success",
    "output": {
      "records": 47,
      "data_ref": "data/deprem-son-24s.json",
      "summary": "AFAD portalından son 24 saatin 47 deprem kaydı toplandı; en büyük ML=4.1 (Kahramanmaraş, 2026-11-26T08:12:00Z)."
    },
    "tool_trace": [
      {
        "tool": "playwright",
        "command": "page.goto('https://deprem.afad.gov.tr/last-earthquakes.html')",
        "started_at": "2026-11-26T10:03:10Z",
        "finished_at": "2026-11-26T10:03:18Z",
        "exit_code": 0
      },
      {
        "tool": "playwright",
        "command": "page.locator('table#earthquakeTable').inner_html()",
        "started_at": "2026-11-26T10:03:18Z",
        "finished_at": "2026-11-26T10:03:19Z",
        "exit_code": 0
      }
    ],
    "source_ref": {
      "url": "https://deprem.afad.gov.tr/last-earthquakes.html",
      "fetched_at": "2026-11-26T10:03:20Z"
    }
  }
}
```

---

## 6. Veri Sözlüğü — Ortak ve İçerik Alanları

> Bu bolum Fatma Nisa ARSLAN (Junior Destek / Veri Sozlugu) tarafindan tamamlanmistir. Zarf alanlarina ek olarak Bolum 3.1 ve 3.2'deki icerik sozlesmesi alanlari da eklenmistir.

### 6.1 Zarf (Envelope) Ortak Alanlari

| Alan Adi | Tip | Zorunlu | Aciklama | Ornek |
|---|---|---|---|---|
| `msg_id` | string (UUID4) | Evet | Mesaji benzersiz tanimlayan kimlik | `"b3d2a1f0-..."` |
| `created_at` | string (ISO 8601) | Evet | Mesajin olusturulma zamani (UTC) | `"2026-11-26T10:00:00Z"` |
| `source_agent` | enum | Evet | Gonderen ajan | `"ajan1"` |
| `target_agent` | enum | Evet | Alici ajan | `"cekirdek"` |
| `run_id` | string (UUID4) | Evet | Oturum kimligi (tum mesajlarda ayni) | `"a0b1c2d3-..."` |
| `seq` | integer | Evet | Sira numarasi (1'den baslar) | `3` |
| `msg_type` | enum | Evet | Mesaj turu | `"task_result"` |
| `schema_version` | string | Evet | Sema versiyonu | `"1.0"` |
| `task_id` | string (UUID4) | Evet (payload) | Is birimi kimligi | `"task-ajan1-001"` |
| `tool_trace[].tool` | string | Evet | Kullanilan arac adi | `"playwright"` |
| `tool_trace[].command` | string | Evet | Calistirilan komut | `"page.goto(..."` |
| `tool_trace[].exit_code` | integer | Evet | Arac cikis kodu (0=basari) | `0` |
| `source_ref.url` | string | **Evet** | Veri kaynagi URL'si veya dosya yolu | `"https://afad..."` |
| `source_ref.fetched_at` | string (ISO 8601) | **Evet** | Veri cekilme zamani (Duyuru 11 geregince zorunlu) | `"2026-11-26T10:03:20Z"` |

> **Guncelleme (Nisa, 2026-11-30):** `source_ref.url` ve `source_ref.fetched_at` alanlari Duyuru 11 geregince **Zorunlu** olarak guncellendi (eski: Hayir). Kayit basina `kaynak` ve `uretim_zamani` da zorunludur; bkz. 6.2 ve 6.3.

### 6.2 Ajan 1 -> Ajan 2: `kayitlar[]` Alanlari (Bolum 3.1)

| Alan Adi | Tip | Zorunlu | Aciklama | Ornek |
|---|---|---|---|---|
| `kayit_id` | string | Evet | Kayit kimligi | `"EQ-20261129-001"` |
| `olay_zamani` | string (ISO 8601 UTC) | Evet | Depremin gerceklestigi zaman | `"2026-11-29T20:45:12Z"` |
| `enlem` | number | Evet | Cografi enlem koordinati | `37.4812` |
| `boylam` | number | Evet | Cografi boylam koordinati | `36.9245` |
| `derinlik_km` | number | Evet | Derinlik (kilometre) | `7.4` |
| `buyukluk` | number | Evet | Buyukluk degeri | `4.4` |
| `il` | string | Evet | Il adi (Turkce, orijinal yazim) | `"Kahramanmaras"` |
| `ilce` | string | Evet | Ilce adi | `"Pazarcik"` |
| `il_anahtari` | string | Evet | Normalize il adi (ASCII buyuk harf, police eslesmesinde kullanilir) | `"KAHRAMANMARAS"` |
| `kaynak` | string ('afad' veya 'kandilli' veya 'mgm') | Evet | Verinin cekildigi kaynak | `"afad"` |
| `uretim_zamani` | string (ISO 8601 UTC) | Evet | Verinin cekilip islendigi an | `"2026-11-29T21:20:00Z"` |

> **Not:** `ornek-ajan1.json`'da `deprem_id` -> `kayit_id`, `tarih_saat` -> `olay_zamani` eslesmesine dikkat et.

### 6.3 Ajan 2 -> Ajan 3: `bolge_riskleri[]` Alanlari (Bolum 3.2)

| Alan Adi | Tip | Zorunlu | Aciklama | Ornek |
|---|---|---|---|---|
| `il_anahtari` | string | Evet | Normalize il adi (6.2 ile ayni bicim) | `"KAHRAMANMARAS"` |
| `ilce` | string | Evet | Ilce adi | `"Pazarcik"` |
| `police_turu` | string | Evet | Police turu | `"DASK"` |
| `risk_skoru` | number (0-100) | Evet | Hesaplanan risk skoru | `87.4` |
| `prim_katsayisi` | number | Evet | Onerilen prim katsayisi | `1.74` |
| `kaynak` | string | Evet | Hesapta kullanilan Ajan 1 kayit_id'leri (virgülle ayrilmis) | `"EQ-20261129-001,EQ-20261129-014"` |
| `uretim_zamani` | string (ISO 8601 UTC) | Evet | Hesabin yapildigi zaman | `"2026-11-29T21:55:00Z"` |

### 6.4 Red Zarfi Alanlari (Bolum 3.3)

| Alan Adi | Tip | Zorunlu | Aciklama | Ornek |
|---|---|---|---|---|
| `durum` | string ('onay' veya 'red') | Evet | Islem karari | `"red"` |
| `hedef_ajan` | string veya null | Evet | Redde kimin duzeltmesi gerektigi; onayda null | `"ajan1"` |
| `gerekce` | string | Evet | Insan okunabilir aciklama | `"kayitlar[3].uretim_zamani 14 gunden eski"` |
| `sorunlu_alanlar` | string[] | Evet | Sorunlu alan yollari (onayda bos dizi) | `["kayitlar[3].uretim_zamani"]` |

---

## 7. Değişiklik Geçmişi

| Versiyon | Tarih | Yazar | Değişiklik |
|---|---|---|---|
| 1.0 | 2026-11-26 | Ayşe AYDIN | İlk taslak oluşturuldu |
| 1.1 | 2026-11-30 | Fatma Nisa ARSLAN · Ayşe AYDIN | Bölüm 3 İçerik Sözleşmesi + Red Zarfı ve Bölüm 6 Veri Sözlüğü tamamlandı (PR #45) |