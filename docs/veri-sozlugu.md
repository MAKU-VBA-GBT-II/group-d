# Veri Sözlüğü — Sürüm 2: Portföy Poliçeleri ve Bölgesel Afet Simülasyonu

> **Dosyalar:** `data/policeler.csv` (genel portföy) · `data/policeler-tr61.csv` (43 ilçe TR61 portföyü)  
> **Kodlama:** UTF-8 (BOM'suz)  
> **Ayırıcı:** Virgül (`,`)  
> **Satır sayısı:** 250 (başlık hariç, varsayılan simülasyon)  
> **Üretici betik:** `src/simulasyon.py` (tohum: `42`)  
> **Hazırlayanlar:** Mehmet Emin EMEK (BE) & Ayşe AYDIN (DQ)  
> **İlgili Görev / Senaryo:** Görev 3 — Çok Ajanlı Şirket Programı (Açık Verilerle Bölgesel Deprem Risk Analizi ve Göreli Katsayı Değerlendirmesi — #112 güncel)

> **Güncelleme (#112):** Sentetik ve rastgele üretilen `prim_tutari` sütunu `data/policeler.csv`, `data/policeler-tr61.csv` ve `src/simulasyon.py` içerisinden kaldırılmıştır. Program artık TL cinsinden poliçe fiyatı üretmez; yalnızca 43 TR61 ilçesi üzerinden ortalaması **1,00** olan göreli risk katsayısı hesaplar. Kullanıcı özel CSV yüklediğinde `prim_tutari` sütunu zorunlu değildir ve bulunsa dahi hesapta kullanılmaz.

---

## 1. Alan Tanımları (10 Sütun)

| # | Alan Adı | Veri Tipi | Açıklama | Örnek Değer | Boş Olabilir? |
|---|----------|-----------|----------|-------------|----------------|
| 1 | `police_id` | `string` | Benzersiz poliçe kimliği. `POL-XXXXX` formatında. | `POL-00001` | Hayır |
| 2 | `il` | `string (categorical)` | Poliçenin ait olduğu il adı (Resmi Türkçe yazım). | `Burdur` | Hayır |
| 3 | `ilce` | `string (categorical)` | Poliçenin ait olduğu ilçe adı. | `Merkez` | Hayır |
| 4 | `il_anahtari` | `string (categorical)` | AFAD ve Kandilli verileriyle güvenli eşleme için standartlaştırılmış ortak il anahtarı. | `BURDUR` | Hayır |
| 5 | `police_turu` | `string (categorical)` | Sigorta branşı / poliçe tipi. | `Konut` | Hayır |
| 6 | `teminat_tutari` | `float` | Poliçe azami teminat bedeli (TL — teminat düzeyi kıyaslaması için kullanılır, poliçe fiyatı değildir). | `3836977.25` | Hayır |
| 7 | `baslangic_tarihi` | `date (YYYY-MM-DD)` | Poliçe yürürlük başlangıç tarihi (2024-01-01 — 2026-11-25). | `2024-10-12` | Hayır |
| 8 | `bitis_tarihi` | `date (YYYY-MM-DD)` | Poliçe yürürlük bitiş tarihi (Başlangıçtan tam 1 yıl / 365 gün sonra). | `2025-10-12` | Hayır |
| 9 | `bina_yasi` | `integer` | Gayrimenkulün yaşı (1–40 yıl). Yalnızca Konut, İş Yeri ve DASK poliçelerinde doldurulur. | `7` | Evet* |
| 10 | `deprem_teminati` | `string (categorical)` | Poliçenin deprem riskini kapsayıp kapsamadığı (`Evet` veya `Hayır`). | `Evet` | Hayır |

> **\*** `bina_yasi` alanı yalnızca gayrimenkul branşlarında (`Konut`, `İş Yeri`, `DASK`) doldurulur; motorlu araç branşlarında (`Kasko`, `Trafik`) boş bırakılır.

---

## 2. AFAD ve MGM Kayıtlarıyla Eşleşme Standardı (`il_anahtari`)

AFAD (Afet ve Acil Durum Yönetimi Başkanlığı), Kandilli Rasathanesi ve MGM (Meteoroloji Genel Müdürlüğü) veri kaynaklarında il adları farklı büyük/küçük harf biçimlerinde veya Türkçe karakter sorunlarıyla (`İ` vs `I`, `ı` vs `i`, `Diyarbakır` vs `DIYARBAKIR`) gelebilmektedir.

Ajan 2'nin (Veri İşleme ve Eşleme) veri tablolarını `left_join` ile hatasız bağlayabilmesi için aşağıdaki normalizasyon kuralı uygulanmıştır:

1. **`İ` ve `ı` Harf Eşitlemesi:** `İ`, `i`, `ı`, `I` varyasyonları ASCII `I` karakterine dönüştürülür.
2. **Karakter Sadeleştirme:** `ç/Ç -> C`, `ğ/Ğ -> G`, `ö/Ö -> O`, `ş/Ş -> S`, `ü/Ü -> U`.
3. **Büyük Harfe Çevirme ve Boşluk Temizleme:** Tüm karakterler büyük harfe çekilir; boşluklar ve tireler alt çizgiye (`_`) çevrilir.

### Örnek Eşleşme Tablosu

| Kaynak Yazımı (AFAD / MGM / Kullanıcı) | Ortak `il_anahtari` Değeri |
|---|---|
| `İstanbul` / `İSTANBUL` / `istanbul` / `ISTANBUL` | `ISTANBUL` |
| `İzmir` / `İZMİR` / `izmir` / `IZMIR` | `IZMIR` |
| `Kahramanmaraş` / `KAHRAMANMARAŞ` / `kahramanmaras` | `KAHRAMANMARAS` |
| `Diyarbakır` / `DİYARBAKIR` / `diyarbakir` | `DIYARBAKIR` |
| `Çanakkale` / `ÇANAKKALE` | `CANAKKALE` |
| `Tekirdağ` / `TEKİRDAĞ` | `TEKIRDAG` |
| `Şanlıurfa` / `ŞANLIURFA` | `SANLIURFA` |

---

## 3. Kategorik Değerler ve Limitler

### 3.1. `police_turu` (5 Değer)

| Poliçe Türü | Kapsam | Teminat Aralığı (TL) | Deprem Teminatı Dağılımı |
|---|---|---|---|
| `Konut` | Bina ve ev eşyası teminatı | 500.000 — 5.000.000 | %85 Evet / %15 Hayır |
| `İş Yeri` | Ticari bina ve demirbaş teminatı | 1.000.000 — 15.000.000 | %85 Evet / %15 Hayır |
| `DASK` | Zorunlu deprem sigortası | 300.000 — 1.500.000 | %100 Evet |
| `Kasko` | Motorlu araç genişletilmiş kasko | 250.000 — 2.500.000 | %70 Evet / %30 Hayır |
| `Trafik` | Karayolları zorunlu mali sorumluluk | 100.000 — 500.000 | %100 Hayır |

### 3.2. `deprem_teminati` (2 Değer)
- `Evet`: Deprem sarsıntı ve yangın/infilak klozu dahil.
- `Hayır`: Deprem teminatı kapsam dışı.

---

## 4. Parametrik Simülasyon Kullanımı (`src/simulasyon.py`)

Simülasyon motoru hem komut satırından (CLI) hem de Python modülü olarak dışarıdan parametre alabilir:

### 4.1. Komut Satırından Çalıştırma

```bash
# 1. Varsayılan üretim (250 satır, SEED=42 -> data/policeler.csv):
python src/simulasyon.py

# 2. 43 TR61 ilçesini kapsayan portföy üretimi (SEED=42 -> data/policeler-tr61.csv):
python src/simulasyon.py --tr61 --cikti data/policeler-tr61.csv

# 3. Belirli iller için satır sayısı belirterek üretim:
python src/simulasyon.py --iller "Kahramanmaraş,Hatay,Kocaeli,İzmir" --adet 500

# 4. Özel çıktı yolu ve özel tohum:
python src/simulasyon.py --cikti data/ozel-policeler.csv --tohum 123
```

### 4.2. Python İçinden Çağırma

```python
from src.simulasyon import police_uret, csv_yaz, il_anahtari_uret

# Belirli iller ile veri üret (#112: prim_tutari üretilmez)
veriler = police_uret(
    satir_sayisi=100,
    secili_iller=["İstanbul", "İzmir", "Kahramanmaraş"],
    seed=42
)

# Dosyaya kaydet
csv_yaz(veriler, "data/policeler.csv")
```

---

## 5. İdempotentlik ve Doğrulama Notları

- **Sabit Tohum:** Varsayılan tohum (`SEED=42`) kullanıldığında her çalıştırma birebir aynı `data/policeler.csv` dosyasını üretir.
- **Sürüm Bağımsızlığı:** Bu doküman ve üretilen veriler Sürüm 2 (Görev 3) kapsamındadır. Görev 1'e ait `docs/veri-sozlugu-g1.md` ve `data/talepler-odemeler.csv` dosyalarına dokunulmamıştır.
