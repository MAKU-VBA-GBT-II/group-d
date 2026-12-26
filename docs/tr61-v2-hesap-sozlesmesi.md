# TR61 v2 hesap sözleşmesi — uygulama taslağı (#89)

> **Arşiv notu:** Bu model (`tr61-v2-taslak`) arşivdir; yalnızca geçmiş V2 kayıtlarının yeniden denetimi (`src/ajan3_tr61.py`) için korunur. Güncel hesap V3 (`tr61-v3-taslak`) modelidir: [docs/tr61-katsayi-sozlesmesi.md](tr61-katsayi-sozlesmesi.md) ve [docs/tr61-teminat-karari.md](tr61-teminat-karari.md).

## Formül Neden Değişti? (#110, #112)

Aşağıdaki V2 formülü üç yapısal nedenle yerini V3 (`tr61-v3-taslak`) modeline bırakmıştır:

1. **Tek yönlü artış (katsayı her zaman > 1):** V2 formülü (`katsayı = 1 + 0,0085 × risk`) risk en az 20 olduğundan hiçbir zaman `1,17`'nin altına inmiyordu; 43 ilçenin 43'ünde de artış çıkıyor, en düşük riskli Gazipaşa bile `%28` artış (`1,28`) alıyordu.
2. **Sentetik TL poliçe fiyatları:** `data/policeler.csv` ve `data/policeler-tr61.csv` içindeki `prim_tutari` sütunu rastgele üretildiği için bundan türetilen mevcut/önerilen TL prim tutarları gerçek piyasa fiyatını yansıtmıyordu.
3. **Sentetik portföy bileşenleri:** Bina yaşı ve poliçe türü sentetik portföyden geldiği için V3 risk puanından çıkarılmış, kalan sekiz deprem/fay bileşeni 100'e ölçeklenerek katsayı yalnız gerçek deprem, fay ve TÜİK 2025 nüfus verisine dayandırılmıştır.

Bu nedenle `#110` ve `#112` ile `prim_tutari` ve TL prim alanları kaldırıldı; güncel V3 (`tr61-v3-taslak`) modelinde katsayı 43 ilçe ortalaması **1,00** olacak şekilde `ilçenin risk puanı ÷ 43 ilçenin ortalama risk puanı` olarak tanımlandı. Teminat kararları `Konut` ve `İş Yeri` için `artır` / `koru` / `azalt`, `DASK` için `artır` / `koru` (zorunlu sigorta olduğu için `azalt` hiçbir zaman verilmez; iptal veya yasal tutarın altı önerilmez) olarak güncellendi; `Kasko` için karar verilmez (`karar: null`), yalnızca deprem teminatı olup olmadığı bildirilir; `Trafik` kapsam dışıdır. Güncel V3 kuralları için [tr61-katsayi-sozlesmesi.md](tr61-katsayi-sozlesmesi.md) ve [tr61-teminat-karari.md](tr61-teminat-karari.md) belgelerine bakın.

---

Model: tr61-v2-taslak. Eğitim amaçlı göreli maruziyet/risk endeksi; aktüeryal fiyat teklifi değildir.

## Nüfus
TÜİK ADNKS 2025, 31.12.2025, toplam ilçe nüfusu (merkez ve belde/köy dahil).
Kaynak: https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1
Hedef dosya: data/tr61-nufus-2025.csv; il_anahtari, ilce_anahtari, deger, referans_yili, kaynak_url.
Dosya depoda yer alıyor. Tam 43 benzersiz ilçe, pozitif tam sayı nüfus, 2025 yılı ve kaynak zorunlu; eksik/tekrarlı/yanlış kayıt red. Alt kapsamda da normalizasyon tam 43 ilçe üzerinden sabitlenir.
N = log1p(ilçe nüfusu) / log1p(43 ilçenin maksimum nüfusu).
Eski 10 bileşenin ağırlıkları 0.9 ile çarpılır; nüfus ağırlığı 10 puan. Risk = round(max(20,min(95,0.9 * eski ağırlıklı HAM toplam + 10*N)),1). Eski yuvarlanmış veya kırpılmış risk kullanılmaz.
Katsayı = round(1 + risk * 0.0085,2).
nufus: deger, referans_yili, kaynak_url, normalize_deger (yuvarlanmamış), agirlik (10), risk_katkisi (10*N, yuvarlanmamış). Nüfus tehlike değil maruziyet göstergesidir; ağırlık uzman kalibrasyonu değildir.

## Branşlar
branslar.dask ve branslar.konut: police_sayisi, ortalama_mevcut_prim_tl, ortalama_onerilen_prim_tl, police_onerisi.
Tam eşleşen DASK/Konut türleri gruplanır. Ortalama = sum(prim_tutari)/sayı; mevcut round(ortalama,2), önerilen round(ortalama*katsayı,2). Boş grup: sayı 0, diğer üç alan null. Ekranda veri yok.
Öneriler ilçe riskine göre:
DASK <40: DASK poliçesinin geçerliliği ve beyan bilgileri kontrol edilsin.
DASK 40–64.9: DASK beyan bilgileri ve güncel teminat limiti gözden geçirilsin.
DASK >=65: DASK geçerliliği ve bina dayanımı öncelikli incelensin.
Konut <40: Konut poliçesinin mevcut teminatları düzenli gözden geçirilsin.
Konut 40–64.9: Konut poliçesinde deprem ek teminatı ve limitler gözden geçirilsin.
Konut >=65: Konut deprem ek teminatı, limitler ve bina dayanımı öncelikli incelensin.
DASK zorunlu sigortasının yerine konut poliçesi önerilmez; gerçek fiyat veya kapsam garantisi verilmez.
Eski karma alanlar korunur. Ajan 3 bağımsız CSV ve ham arşiv üzerinden hesaplar; sayısal risk/prim alanları yuvarlama sonrası eşit, bileşen ve nüfus katkısı abs_tol=1e-8, rel_tol=0. Eski v1 kayıtları ayrı okunur.

### Kuruş hassasiyeti ve rapor eşitliği

V2 karma ve branş ortalamalarında aynı ilçe ve grup için CSV sırasını koruyun. Toplamı 0.0 ile başlatıp her prim tutarını sırayla kayan noktalı sayı olarak ekleyin. Python 3.12 ile değişen yerleşik `sum` işlemi, yarım kuruş sınırında farklı sonuç verebilir. Bölümden önce veya katsayı uygulanmadan önce ara yuvarlama yapılmaz. Son TL tutarlarında bir kuruş fark bile red nedenidir. Bu sıralama kuralı V1’i değiştirmez.

### Eski V2 kayıtlarının yeniden denetimi

Yeni V2 çıktısı kullandığı kuralı `payload.output.prim_toplama_kurali` alanında `csv-sirali` olarak yazar. Ajan 3 bu durumda yalnızca yukarıdaki kuralı uygular. Alanda başka bir değer varsa mesaj reddedilir. Canlı zincir, alanı olmayan yeni V2 çıktısını Ajan 3'e geçirmez.

#105 öncesindeki V2 kayıtlarında bu alan yoktur ve sonuç, çalıştıkları Python sürümünün `sum` davranışına bağlıdır. Bu kayıtlar değiştirilmez. Ajan 3 onları iki bilinen kuralla ayrı ayrı hesaplar:

Kural | Hesap | Örnek canlı oturum
---|---|---
csv-sirali | 0.0'dan başlayan sıralı toplama. Python 3.11 `sum` ile aynıdır. | `f0d6485c`
telafili | Yuvarlama hatası giderilmiş toplama (`math.fsum`). Bu verideki tüm gruplarda Python 3.12+ `sum` ile aynı kuruşu verir. | `696738ff`

Kaydın bütün satırları ve branşları aynı kurala kuruşu kuruşuna uymalıdır. Kurallar satır bazında karıştırılamaz ve kuruş toleransı yoktur. İki kurala da tam uymayan kayıt reddedilir. Gerekçede en az sapma veren kuralın beklediği değerler yazar. İki kural yalnızca Isparta Merkez (önerilen 29.750,78 / 29.750,77 TL) ve Şarkikaraağaç'ta (mevcut 16.194,23 / 16.194,22 TL, önerilen 22.671,92 / 22.671,91 TL) ayrışır.

Onaylı yönetici raporunda karma tablonun altında ilçe başına iki branş satırı yer alır. Nüfus katkısı üç ondalık, TL tutarları iki ondalık ile gösterilir. Nüfus verisinin yılı ve bağlantısı tablo başındadır.

## Örnek ve doğrulama

[43 ilçelik örnek Ajan 2 zarfı](ornek-tr61-v2.json) depodaki Ajan 1 arşivi, 2025 nüfus tablosu (3.500.206 kişi) ve 250 sentetik poliçeden üretildi. Örnek üretim tarihini korur. Süre sınırı aşıldığında denetim için güncel arşivle yeni çıktı üretin. Örnek canlı ACP oturum kaydı değildir.

`payload.output.model` değeri `tr61-v2-taslak`, `nufus_data_ref` değeri `data/tr61-nufus-2025.csv`, `prim_toplama_kurali` değeri `csv-sirali` olmalıdır. `bolge_riskleri` satırlarında on bileşen `bilesenler` içinde, nüfus bilgileri ayrı `nufus` nesnesindedir. Anahtar il ve ilçe anahtarlarının birleşimidir. Karma ortalama tüm branşları kapsar. Örneğin Alanya'da 6 poliçe, 371.547 kişi, 43,1 risk puanı ve 1,37 katsayı vardır. DASK kaydı yoktur. Tek Konut poliçesinin mevcut ve önerilen tutarları 5.601,83 TL ve 7.674,51 TL'dir.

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
