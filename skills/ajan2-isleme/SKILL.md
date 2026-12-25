---
name: ajan2-isleme
description: Ajan 1 afet verilerini şirket portföyü (data/policeler.csv) ile normalize edilmiş il_anahtari üzerinden birleştirme, bölgesel afet risk skoru ve dinamik prim katsayılarını hesaplama becerisi.
version: 1.2
---

# Ajan 2: Veri İşleme ve Eşleme Becerisi (Skill)

**Sorumlu:** Gülbahar VAROL (Ajan 2 — Veri İşleme ve Eşleme)  
**Araç / Çalışma Ortamı:** Python / Pandas  

## Amaç
Doğrulanan açık afet verileri ile Emin Sigorta'nın sentetik portföy poliçelerini birleştirerek bölgesel risk skorlarını ve revize prim katsayılarını hesaplamaktır.

## İş Akışı ve Eşleme Adımları
1. **Veri Yükleme:**
   * Doğrulanmış Ajan 1 çıktısı (`data/ornek-ajan1.json`) ve şirket poliçeleri (`data/policeler.csv`) Pandas DataFrame'lerine dönüştürülür.
2. **Normalizasyon ve Sol Birleştirme (Left Join):**
   * AFAD il adları ile poliçe il adları `il_anahtari` (büyük harf, Türkçe karaktersizleştirilmiş ASCII örn: `KAHRAMANMARAS`) üzerinden birleştirilir.
3. **Risk Skoru ve Prim Hesaplama Modeli:**
   * **Bölgesel Afet Risk Skoru:**
     $$\text{Risk Skoru} = (\text{Maksimum Deprem Büyüklüğü} \times 11.5) + (\text{Afet Sayısı} \times 1.2) + (\text{Bina Yaşı} \times 0.35)$$
   * Değerler [20.0, 95.0] aralığına sınırlandırılır.
   * **Dinamik Prim Katsayısı:**
     $$\text{Prim Katsayısı} = 1.0 + \left(\frac{\text{Risk Skoru}}{100.0} \times 0.85\right)$$
4. **Çıktı Formatı:**
   * Sonuçlar il/ilçe ve poliçe türü bazında gruplanarak `bolge_riskleri[]` dizisine aktarılır.

Eşleşmeyen iller için risk veya kaynak uydurulmaz; yalnızca gerçek kayıt kimliği bulunan eşleşmeler hesaplanır. İl bazındaki tüm kaynak kimlikleri korunur. En yüksek riskli beş grup teslim edilir. Bina yaşı boşsa mevcut modeldeki 10 yıl varsayımı kullanılır. Bu model eğitim amaçlıdır, gerçek aktüeryal fiyatlama değildir.

## Coğrafi filtre
GeoNet kayıtlarını ve il/ilçe/il anahtarı veya koordinatı eksik kayıtları Türkiye analizinden çıkar. Türkiye yaklaşık koordinat sınırları dışındaki kayıtları da çıkar; bu sınırlar kesin ülke poligonu değildir. Eşleşme yoksa risk uydurma: `partial`, `records: 0`, `bolge_riskleri: []` üret. Ajan 3 alanları değişmez.

## Hafta 2 — Gerçek veri akışı
Çekirdek tarafından sağlanan gerçek Ajan 1 çıktısını ve `data/policeler.csv` sentetik portföyünü kullan. `data/ornek-ajan1.json` yalnız bağımsız geliştirme/test içindir. Depo kökünden çalıştırma örneği (OTURUM ve N yerine Çekirdek tarafından verilen gerçek değerleri kullan):

```sh
python src/ajan2_analiz.py --input runs/OTURUM/tur_N_ajan1.json --policeler data/policeler.csv --output runs/OTURUM/tur_N_ajan2.json --red-output runs/OTURUM/tur_N_ajan2_red.json
```

Her risk ve prim çifti için gerçek Ajan 1 kayıt kimliklerini ve UTC üretim zamanını koru. Boş eşleşmede sayısal tip dönüşümü sonrası `partial` ve boş liste üret; uydurma risk üretme. PR #63 boş eşleşme düzeltmesini içerir.

## Hafta 3 - Capraz OS uyumlulugu
- Analizi depo kokunden ve Cekirdek tarafindan hazirlanan sanal ortamda calistir.
- ACP alt sureclerinde sanal ortam PATH ayarini ve PYTHONUTF8=1 degerini kullan.
- Dosya islemlerinde pathlib ve goreli yollar kullan.
- Police CSV dosyasini utf-8-sig kodlamasi ile oku.
- JSON ciktilarini BOM icermeyen UTF-8 biciminde yaz.
- JSON referanslarinda kisisel makine yollarini kullanma.
- Risk ve prim formullerini, cografi filtreyi ve mesaj sozlesmesini koru.
- Isletim sistemine ozel hesaplama veya sabit dosya yolu ekleme.


## TR61 — entegrasyon taslağı
TR61 bölge kodunda eski il bazlı ilk beş grup hesabını kullanma. `python src/simulasyon.py --tr61 --cikti data/policeler-tr61.csv` ile ayrı sentetik portföy oluştur; analiz komutunda `--policeler data/policeler-tr61.csv` kullan. Kullanıcı CSV sağladıysa onu kullan. 43 ilçe için docs/tr61-risk-modeli.md formülünü uygula; eksik veri uydurma.

## TR61 V3 — Ortalaması 1 olan katsayı (#112)
`--tr61-v3` verildiğinde yukarıdaki prim katsayısı formülünü kullanma. Katsayı, ilçe riskinin 43 ilçenin ortalama riskine oranıdır. Hesabı Python yapar, sen sayı hesaplama veya değiştirme. Tek il ya da ilçe seçildiğinde de ortalama 43 ilçeden alınır. Kullanıcı CSV'sine ilçe filtresi uygulandıysa süzülmemiş dosyayı `--referans-policeler` ile ver. TL cinsinden mevcut veya önerilen prim üretme. Ayrıntılar: [TR61 V3 katsayı ve çıktı sözleşmesi](../../docs/tr61-katsayi-sozlesmesi.md).

## TR61 V3 — Teminat kararı (#110)
DASK, Konut ve İş Yeri poliçelerinin `artır`, `koru`, `azalt` kararını Python verir. Kararı veya puanları değiştirme. DASK için azaltma ya da iptal önerme. Trafik poliçesine deprem kararı verme, Kasko'da yalnızca deprem teminatı olup olmadığını bildir. Kurallar: [TR61 V3 teminat kararı](../../docs/tr61-teminat-karari.md).

## TR61 V3 — Öneri cümleleri (#111)
Analiz bitince [ajan2-teminat-onerisi](../ajan2-teminat-onerisi/SKILL.md) skill'ini uygula. Sabit öneri kalıbı kullanma.
