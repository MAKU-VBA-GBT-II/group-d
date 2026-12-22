# TR61 raporlama ve arayüz teslim sözleşmesi — öneri

Ajan 2 kod referansı: 748977319428fd0665ce04c6b6a5191629a50126 (8/8 CI, Ubuntu 3.11 142 test). Bu belge yeni bir çalışan PDF özelliği veya Ajan 3 onayı değildir.

## Veri akışı

Ajan 1 ham arşiv ve ilçe tehlike katmanı → Ajan 2 analiz zarfı → Ajan 3 bağımsız denetim ve yönetici raporu → Streamlit/PDF. Nihai rapor yalnızca ilgili koşunun Ajan 3 onayından sonra nihai olarak sunulmalıdır. Red durumunda gerekçe gösterilmeli, önceki koşunun raporu yeni koşuya aitmiş gibi sunulmamalıdır.

Ajan 2 zarfında payload.output.model = tr61-v1-taslak; payload.output.bolge_riskleri ilçe satırlarıdır. records satır sayısıdır. kapsam tam-tr61 (43) veya csv-ilceleri (açık alt kapsam) olabilir. İlçe anahtarı il_anahtari + ilce_anahtari birleşimidir.

| Alan | Anlam |
|---|---|
| il_anahtari, ilce_anahtari, ilce | İl ve ilçe kimliği |
| police_sayisi | İlçe portföy büyüklüğü |
| risk_skoru | 20–95 eğitim amaçlı endeks |
| prim_katsayisi | round(1 + 0.0085 × risk, 2) |
| ortalama_mevcut_prim_tl | CSV prim_tutari aritmetik ortalaması |
| ortalama_onerilen_prim_tl | Yuvarlanmamış ortalama × katsayı, iki ondalık |
| police_onerisi | Risk eşiğine göre teminat inceleme önerisi |
| bilesenler | On normalize risk bileşeni |
| kaynak, police_idleri | Denetim izleri; genel PDF'de kimlikleri yayınlamayın |

PGA, fay mesafesi ve tarihsel deprem özeti Ajan 1 ilce_tehlike_ozeti ile birleşik anahtar üzerinden eşleştirilmelidir; normalize bileşenlerden ham değer türetilmemelidir. Kaynaklar, üretim zamanı, run_id ve veri kapsamı korunmalıdır. Portföy ortalaması gerekiyorsa ham poliçe primleri üzerinden hesaplanmalı; ilçelerin basit ortalaması portföy ortalaması olarak sunulmamalıdır.

## PDF / GUI kabul ölçütleri (Ayşe ve Eylül ile onaylanacak)

- Onaylı koşuya ait ilçe tablosu, risk, katsayı, mevcut/önerilen TL prim, poliçe sayısı ve öneri.
- İl/ilçe filtresi ve raporda seçilen kapsam; alt kapsam tam TR61 olarak etiketlenmemeli.
- Kaynak ve tarih, model sürümü, denetim durumu; sentetik örnek portföy ve kalibre edilmemiş eğitim modeli uyarısı. Kullanıcı CSV'sinin sentetik olduğu varsayılmamalı.
- Türkçe karakterler, çok sayfalı tablo, tekrarlanan başlıklar; indirilen PDF'nin açılması ve rapor satırlarının onaylı JSON ile karşılaştırılması.
- Kullanıcı CSV'sindeki kişisel bilgiler ve poliçe kimlikleri genel raporda gösterilmemeli.
- Red veya iptal durumunda nihai PDF olarak sunulmamalı.

## Kapsam kontrolü

#89: 43 ilçe örnek portföyü, on risk bileşeni, ilçe katsayısı ve tarihsel arşiv uzlaştırması kodda mevcut. TL prim ve öneri kodu mevcut. #90: CSV doğrulama ve açık alt kapsam Ajan 2 CLI'da mevcut; GUI bağlantısı bekliyor. #93: bağımsız hesap ve red testi bekliyor. #94: gerçek ACP, temiz klon, final release bekliyor. PDF üretimi ve indirme henüz uygulanmadı. Tarihsel arşiv çekim tazeliği ile olay tarihi ayrıdır; sabit arşiv 14 günlük tazelik sınırını aştığında güncel çekim veya açıkça tanımlanmış çevrimdışı tekrar oynatma politikası gerekir. Model eşikleri ve ağırlıkları uzman kalibrasyonu değildir.
