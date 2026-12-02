---
name: ajan1-isleme
description: Ajan 1'in ham AFAD, Kandilli, GeoNet ve MGM gözlemlerini kaynak bağımsız kayıt şemasına dönüştürür ve eksik/eski veriyi ayıklar.
---

# Ajan 1 — Veriyi İşleme

Bu skill, `ajan1-alma` ile toplanan ham deprem gözlemlerini doğrular ve `docs/mesaj-bicimi.md` Bölüm 3.1'deki Ajan 1 → Ajan 2 kayıt yapısına eşler. Meteorolojik uyarılar ayrı veri türüdür; Bölüm 3.1 bunlar için alan tanımlamadığından deprem kaydı gibi eşleme, alan uydurma veya Ajan 2'ye bu şemayla teslim etme. Kaynağın verdiği olguyu değiştirme; eksik bilgiyi tahmin ederek doldurma.

## İşleme ve doğrulama

1. Deprem kaydında `kaynak` değerini onaylı küçük harfli kaynak kimliğiyle koru (`afad`, `kandilli`, `geonet`). MGM meteorolojik uyarılarını deprem havuzundan ayır.
2. Kaynak alanlarını anlamına göre eşle: `deprem_id` → `kayit_id`; olay zamanı → `tarih_saat`; ham yer adı → `konum`. `olay_zamani` ve `yer` yalnızca geriye dönük eş-alanlardır ve varsa kanonik alanla aynı olmalıdır.
3. Zorunlu olay alanları `kayit_id`, `buyukluk`, `tarih_saat`, `konum`, `kaynak`, `uretim_zamani` ve `eksik_alanlar`'dır. Kaynakta bulunmayan isteğe bağlı `derinlik_km`, `enlem`, `boylam`, `il`, `ilce`, `il_anahtari`, `buyukluk_turu` alanlarını `null` bırak ve adlarını `eksik_alanlar`'a ekle.
4. `tarih_saat`, `uretim_zamani` ve `fetched_at` ISO 8601 UTC (`...Z`) olmalı. Olay zamanı gelecekte olamaz; görevde istenen aralığa uymalıdır. `uretim_zamani` çekim/işleme anıdır. Görev aralığı belirtilmemişse 14 günden eski olayları reddet.
5. `il_anahtari` yalnızca kaynak `il` verdiyse bu il adından normalize edilir; il/ilçe ya da anahtar koordinattan tahmin edilmez. Kaynakta olmayan sayısal alanı 0 yapma.
6. Mevcut sayısal alanları sonlu JSON number olarak doğrula: enlem -90..90, boylam -180..180, derinlik 0..700 km, büyüklük 0..10. İsteğe bağlı kaynak alanı null olabilir. Büyüklük ölçeğini kendiliğinden dönüştürme.
7. Yinelenen kayıtları kaynak kimliği ve olay zamanı üzerinden belirle; birleştirme ancak aynı olaya ait oldukları açıkça doğrulanırsa yapılır. Kaynaklar arasındaki farklı ölçümleri sessizce tek değere indirme.

## Reddetme ölçütleri

- `kayit_id`, `buyukluk`, `tarih_saat`, `konum`, `kaynak`, `uretim_zamani` veya `eksik_alanlar` eksik/geçersiz kaydı reddet.
- Görev zaman aralığı dışındaki veya güncelliği doğrulanamayan kaydı reddet. Aralık belirtilmemişse 14 günden eski gözlemi teslim etme.
- Gelecek olay zamanını, gelecekteki `uretim_zamani`/`fetched_at` değerini, geçersiz ISO 8601 UTC zamanını ve görev aralığı dışındaki olayı reddet.
- Boş zorunlu metni, geçersiz/sonlu olmayan sayısal değeri, sınır dışı kaynak koordinatını ve negatif kaynak derinliğini reddet. Null isteğe bağlı sayısal alanı hata sayma.
- Reddedilen kayıtları sessizce atma: `durum: red`, `hedef_ajan: "ajan1"`, açık `gerekce` ve ilgili alan yollarını içeren red zarfı oluştur. Düzeltilebilir bir sorun için çekirdeğin yeniden görev vermesini bekle.
- Veri kümesinin bir bölümü geçerliyse geçerli kayıtları ve kapsamı özetle; sonucu `partial` olarak bildir.

## Son kayıt biçimi

Her kayıt `output.kayitlar[]` içinde aşağıdaki alanları kullanır:

```json
{
  "kayit_id": "EQ-20261129-001",
  "tarih_saat": "2026-11-29T20:45:12Z",
  "olay_zamani": "2026-11-29T20:45:12Z",
  "enlem": 37.4812,
  "boylam": 36.9245,
  "derinlik_km": 7.4,
  "buyukluk": 4.4,
  "il": "Kahramanmaraş",
  "ilce": "Pazarcık",
  "il_anahtari": "KAHRAMANMARAS",
  "konum": "Pazarcık (Kahramanmaraş)",
  "yer": "Pazarcık (Kahramanmaraş)",
  "kaynak": "afad",
  "uretim_zamani": "2026-11-29T21:20:00Z",
  "buyukluk_turu": "ML",
  "eksik_alanlar": []
}
```

Örnek kayıt yalnızca şema örneğidir; gerçek teslimatta değerleri kaynağın verisiyle değiştir. Kaynağın teknik ayrıntılarını ve tüm araç çağrılarını `ajan1-teslim` skill'indeki zarf ve `tool_trace` içinde koru.
