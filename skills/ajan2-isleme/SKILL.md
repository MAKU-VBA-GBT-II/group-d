---
name: ajan2-isleme
description: Ajan 1 afet verilerini şirket portföyü (data/policeler.csv) ile normalize edilmiş il_anahtari üzerinden birleştirme, bölgesel afet risk skoru ve dinamik prim katsayılarını hesaplama becerisi.
version: 1.0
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
