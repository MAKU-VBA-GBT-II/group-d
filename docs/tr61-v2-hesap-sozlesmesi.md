# TR61 v2 hesap sözleşmesi — uygulama taslağı (#89, #110, #112)

Model: `tr61-v2-taslak`. Eğitim amaçlı göreli maruziyet/risk endeksi ve ortalaması 1 olan katsayı modelidir; gerçek TL poliçe fiyatı veya aktüeryal fiyat teklifi değildir.

## Formül Neden Değişti? (#110, #112)

Önceki V2 taslağında iki yapısal sorun tespit edildi:

1. **Tek yönlü artış (katsayı her zaman > 1):** Eski formül (`katsayı = 1 + 0,0085 × risk`) en düşük risk 20 olduğu için hiçbir zaman `1,17`'nin altına inemiyordu. 24 Aralık 2026 koşusunda 43 ilçenin 43'ünde de artış çıkıyor, en düşük riskli Gazipaşa bile `%28` zam (`1,28`) alıyordu. Her ilçeye artış öneren bir formül güvenli bölge ile riskli bölgeyi ayırmıyordu.
2. **Sentetik TL poliçe fiyatları:** `data/policeler.csv` ve `data/policeler-tr61.csv` içindeki `prim_tutari` sütunu rastgele üretildiği için bundan türetilen mevcut/önerilen TL prim tutarları gerçek bir anlam taşımıyordu.

Bu nedenle `#112` ile `prim_tutari` ve TL fiyat alanları kaldırıldı; `#110` ve `#112` ile katsayı ortalaması **1,00** olan göreli oran biçimine geçirildi ve teminat önerileri **`artır` / `koru` / `azalt`** şeklinde üç yönlü hale getirildi.

## Nüfus ve Göreli Katsayı (#89, #110, #112)
TÜİK ADNKS 2025, 31.12.2025, toplam ilçe nüfusu (merkez ve belde/köy dahil).
Kaynak: https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1
Hedef dosya: `data/tr61-nufus-2025.csv`; `il_anahtari, ilce_anahtari, deger, referans_yili, kaynak_url`.
Dosya depoda yer alıyor. Tam 43 benzersiz ilçe, pozitif tam sayı nüfus, 2025 yılı ve kaynak zorunlu; eksik/tekrarlı/yanlış kayıt red. Alt kapsamda da normalizasyon tam 43 ilçe üzerinden sabitlenir.
- `N = log1p(ilçe nüfusu) / log1p(43 ilçenin maksimum nüfusu)`.
- Eski 10 bileşenin ağırlıkları `0,9` ile çarpılır; nüfus ağırlığı `10` puandır.
- `Risk = round(max(20, min(95, 0,9 * eski_ağırlıklı_HAM_toplam + 10 * N)), 1)`. Eski yuvarlanmış veya kırpılmış risk kullanılmaz.
- **Yeni Katsayı ve Risk Puanı Formülü (#112 — 25 Aralık Güncellemesi):**
  - **Sentetik portföy alanları risk puanından çıkarıldı:** Bina yaşı (eski ağırlık `10`) ve poliçe türü (eski ağırlık `5`) sentetik portföyden geldiği için V3 risk puanından çıkarılmıştır. Kalan **8 gerçek deprem ve diri fay bileşeninin** ağırlık toplamı (`85`) orantılı olarak `100`'e ölçeklenir; nüfus katkısı (`10` puan) aynı kalır. Böylece ilçe risk puanı ve katsayısı yalnızca gerçek deprem, fay ve TÜİK 2025 nüfus verisine dayanır (poliçe dosyası değişse bile ilçe katsayıları aynı kalır). Bina yaşı poliçenin kendi üç yönlü teminat kararında (`#110`) kullanılmaya devam eder.
  $$\text{Katsayı} = \text{round}\!\left(\frac{\text{ilçenin risk puanı}}{\text{43 ilçenin ortalama risk puanı}},\; 2\right)$$
  - Ortalama her zaman **43 TR61 ilçesinin tamamından** hesaplanır; kullanıcı yalnız bir ili ya da tek bir ilçeyi seçtiğinde o ilçenin katsayısı değişmez (tek ilçe seçilince sonuç yapay olarak `1,00` olmaz).
  - Yuvarlama öncesinde 43 ilçenin katsayı ortalaması tam `1,00` çıkar; iki ondalığa yuvarlandığında sapma en fazla `0,01` olur.
  - Güncel 8-bileşenli V3 formülü ve depodaki verilerle (43 ilçe ortalama risk `48,77`): en düşük katsayı **Gazipaşa `0,73`** (ortalamanın %27 altında), **Alanya `0,86`**, **Isparta Merkez `1,02`**, **Gölhisar `1,22`**, en yüksek **Burdur Merkez `1,30`** (ortalamanın %30 üstünde); toplam **19 ilçe 1'in altında** ve **24 ilçe 1'in üstünde** kalır. Ayrıntılı V3 sözleşmesi [docs/tr61-katsayi-sozlesmesi.md](tr61-katsayi-sozlesmesi.md) ve [docs/tr61-teminat-karari.md](tr61-teminat-karari.md) dosyalarındadır.
- `nufus`: `deger`, `referans_yili`, `kaynak_url`, `normalize_deger` (yuvarlanmamış), `agirlik` (`10`), `risk_katkisi` (`10*N`, yuvarlanmamış). Nüfus tehlike değil maruziyet göstergesidir; ağırlık uzman kalibrasyonu değildir.

## Branşlar ve Üç Yönlü Teminat Kararı (#110, #111, #112)

- **TL Poliçe Fiyatı Yok (#112):** `prim_tutari` iki portföy CSV'sinden (`data/policeler.csv`, `data/policeler-tr61.csv`) ve `src/simulasyon.py` dosyasından kaldırılmıştır. Kullanıcı kendi CSV'sini yüklediğinde `prim_tutari` zorunlu değildir; bulunsa dahi hesapta kullanılmaz. Ajan 2 çıktısında, arayüzde ve PDF raporunda TL cinsinden poliçe fiyatı yer almaz.
- **Kapsam (Hangi Poliçelere Deprem Kararı Verilir?):**
  - Deprem teminat ve katsayı kararı **yalnızca depremle ilgili poliçelere** (`DASK`, `Konut`, `İş Yeri`) uygulanır.
  - **`Trafik` poliçeleri dışarıda bırakılır:** Deprem riski zorunlu trafik sigortasını etkilemez ve trafik poliçesine deprem teminat kararı verilmez.
  - **`Kasko` poliçelerinde** deprem teminatı olup olmadığı (`deprem_teminati`) kontrol edilir; deprem teminatı taşımayan kasko kayıtları deprem kararı dışında tutulur.
- **Üç Yönlü Karar (`artır` / `koru` / `azalt`):**
  - Her uygun poliçe için `artır`, `koru` veya `azalt` kararı verilir.
  - Kararda ilçenin riski/katsayısı, bina yaşı, deprem teminatının bulunup bulunmadığı, teminat tutarının aynı türdeki poliçelere göre düzeyi ve poliçe bitiş tarihi birlikte değerlendirilir.
  - Katsayı ile teminat kararının aynı yönde olması zorunlu değildir: katsayısı `1,00`'in altında olan düşük riskli bir ilçedeki konutta bile eksik deprem teminatının eklenmesi (`artır`) önerilebilir; süresi dolmuş poliçelerde önce yenileme önerilir.
- **DASK Zorunlu Sigorta Kuralı (#110):**
  > **DASK zorunlu sigorta olduğu için `azalt` kararı hiçbir zaman DASK poliçesinin iptali veya yasal zorunlu teminat tutarının altına inilmesi anlamına gelmez.** DASK'ın yerine konut poliçesi önerilmez; gerçek fiyat veya ödeme garantisi verilmez.
- **İlçeye ve Poliçeye Özel Öneri Metinleri (#111):** Sabit üç hazır kalıp kaldırılır; öneri cümleleri `skills/ajan2-teminat-onerisi/SKILL.md` kurallarına göre Python'un hazırladığı sayılar (fay uzaklığı `km`, deprem sayısı `adet`, en büyük deprem büyüklüğü/ölçeği, bina yaşı, bitiş tarihi, katsayı) ve `artır`/`koru`/`azalt` kararına dayanarak üretilir. Ajan 3 cümledeki sayıları, kararın yönünü, tüm önerilerin tek yönlü olmamasını ve 43 ilçe katsayı ortalamasının `1,00` olduğunu bağımsız olarak denetler.

### Arşivlenmiş Eski V2 Kayıtları (#105 öncesi ve #112 öncesi)

`runs/` altındaki eski oturum kayıtlarına ve önceki görevlerin dosyalarına dokunulmaz (#112). #112 öncesinde üretilmiş V2 arşiv kayıtları eski `prim_toplama_kurali` (`csv-sirali` / `telafili`) kurallarıyla tarihsel kanıt olarak korunur.

## Örnek ve doğrulama

[43 ilçelik örnek Ajan 2 zarfı](ornek-tr61-v2.json) önceki V2 sürümünün arşivlenmiş referans çıktısıdır (2025 nüfus tablosu 3.500.206 kişi ve 250 sentetik poliçeden üretildi). Yeni `#110`/`#112` çıktılarında TL prim alanları kaldırılır; `payload.output.model` değeri `tr61-v2-taslak`, `nufus_data_ref` değeri `data/tr61-nufus-2025.csv` olarak korunur ve her ilçe için 43 ilçe ortalamasına göreli katsayı (`ortalama = 1,00`) ile üç yönlü (`artır` / `koru` / `azalt`) teminat kararları üretilir.

Depo kökünde örneği yeniden üretmek ve duyarlılığı hesaplamak için şu komutları kullanın.

```sh
python src/ajan2_analiz.py --input data/ajan1/tr61/tr61-deprem-arsivi-task-result.json --policeler data/policeler-tr61.csv --output analiz-v2.json --tr61-v2
python -m src.ajan2_tr61_v2 analiz-v2.json
```

Ajan 3 ham olayları, nüfus dosyasını ve poliçeleri bağımsız okur. Streamlit `tr61-arsiv` kaynağı ve V2 kutusu seçili açılır. Onaylı koşuda tabloda nüfus ve iki branş, PDF ekinde aynı değerler görünür. Eksik branşlar “Veri yok” olarak gösterilir. Varsayılan akış V2'dir (`config.json` içinde `chain.default_source` ve `chain.tr61_v2`). V1 için kutu kapatılır veya `--no-tr61-v2` verilir. AFAD ve Kandilli kaynakları seçilebilir. Canlı zincir komutu `python src/acp_zincir.py`. Birleştirme sonrası temiz ana dal doğrulaması ve gerçek oturum kanıtı #94 kapsamında bekliyor.

## V2 duyarlılığı

Her seferinde bir ağırlık %20 azaltıldı veya artırıldı. Ağırlıklar yeniden 100 puana ölçeklendi. Aynı 43 ilçede sınırlandırılmış ve bir ondalığa yuvarlanmış senaryo skoru temel V2 skoruyla karşılaştırıldı. 22 senaryo toplam 946 karşılaştırma verdi. Aşağıdaki farklar risk puanıdır.

Bileşen | Çarpan | En büyük mutlak fark | Ortalama mutlak fark
---|---:|---:|---:
pga | 0.8 | 1.7 | 1.186
pga | 1.2 | 1.6 | 1.072
fault | 0.8 | 1.0 | 0.577
fault | 1.2 | 0.9 | 0.54
density | 0.8 | 0.4 | 0.174
density | 1.2 | 0.4 | 0.188
frequency | 0.8 | 0.8 | 0.263
frequency | 1.2 | 0.7 | 0.249
maximum | 0.8 | 0.5 | 0.209
maximum | 1.2 | 0.5 | 0.195
mean | 0.8 | 0.3 | 0.16
mean | 1.2 | 0.3 | 0.172
depth | 0.8 | 0.5 | 0.286
depth | 1.2 | 0.4 | 0.279
energy | 0.8 | 0.5 | 0.144
energy | 1.2 | 0.5 | 0.147
age | 0.8 | 0.6 | 0.298
age | 1.2 | 0.6 | 0.293
branch | 0.8 | 0.5 | 0.163
branch | 1.2 | 0.4 | 0.142
nufus | 0.8 | 1.1 | 0.577
nufus | 1.2 | 1.1 | 0.535

En yüksek tekil fark PGA ağırlığı azaltıldığında 1,7 puandır. Nüfusun iki yönünde de en yüksek fark 1,1 puandır. Bu çalışma ağırlıkların ortak değişimini, sıralama kararlılığını veya gerçek hasar tahminini sınamaz.
