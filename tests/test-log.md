# Veri Kalitesi Test Günlüğü (Test Log) — G1 / Hafta 4

> **Test Eden:** Ayşe AYDIN (DQ — Veri Analisti ve Kalite Mühendisi)  
> **Tarih:** 2026-10-25 (İlk Koşum) / 2026-10-27 (Nihai Doğrulama)  
> **Test Edilen Dosya:** `data/talepler-odemeler.csv` (Commit: `c67da13`)  
> **Referans Şema:** `docs/veri-sozlugu-g1.md`  
> **Test Senaryoları Matrisi:** `tests/test-cases.md`  
> **İlgili Skill:** `skills/dq-test/SKILL.md`  

---

## TR61 V2 — 23 Aralık 2026, birleştirme sonrası ön kontrol (#89, #94)

Temiz `main` klonu `3fda8ab` üzerinde Linux ve Python 3.12.16 ile 171/171 test geçti. Yerel Playwright Chromium indirmesinde HTTP 403 görüldüğünden `python baslat.py --sadece-kur --playwright-atla` kullanıldı. [GitHub Actions tam kurulum ve testleri](https://github.com/MAKU-VBA-GBT-II/group-d/actions/runs/51421051927) Ubuntu, Windows ve macOS üzerinde Python 3.11 ve 3.13 ile geçti. [Veri kalitesi kontrolü](https://github.com/MAKU-VBA-GBT-II/group-d/actions/runs/51421051998) de başarılı.

[Windows V2 kaydını](../runs/oturum_codex_20261223T190535Z_f0d6485c/oturum_birlesik.json) Python 3.12'de yeniden denetlerken Isparta Merkez ve Şarkikaraağaç için üç prim alanında birer kuruş sapma görüldü. Düzeltme dalında CSV sırasıyla toplama uygulandı. Eski kayıtlar değiştirilmedi. Aynı girdi onaylandı, bir kuruşluk kasıtlı sapma reddedildi. Yönetici raporundaki 43 DASK ve 43 Konut satırı ekran ve PDF alanlarıyla karşılaştırıldı. Düzeltme dalında `python -m unittest discover -s tests -v` ile 173/173 test geçti.

Bu kontrol önceki kaydın yeniden denetimidir. #94 için son birleşimden sonra temiz ana dalda yeni canlı ACP oturumu, rapor, PDF ve sürüm doğrulaması bekliyor.

### İnceleme sonrası: `696738ff` kaydı ve prim toplama kuralı (#105)

#101'deki canlı V2 kaydı (`696738ff`) bu dalın ilk halinde üç karma prim alanından red aldı. Alanlar Isparta Merkez önerilen, Şarkikaraağaç mevcut ve önerilen tutarlarıdır. Kayıttaki değerler Python 3.12+ `sum` sonucuyla, `f0d6485c` kaydındakiler Python 3.11 `sum` sonucuyla aynıdır. Yeni çıktılar artık `prim_toplama_kurali: csv-sirali` alanını taşır ve yalnızca bu kuralla denetlenir. Alanı olmayan eski kayıtlar [sözleşmedeki](../docs/tr61-v2-hesap-sozlesmesi.md) iki kuraldan birine bütünüyle uymalıdır.

İki kaydın Ajan 1 ve Ajan 2 çıktıları regresyon testindedir ve ikisi de onaylanır. Sınırdaki iki ilçenin karma, DASK ve Konut tutarlarında tek tek denenen ±1 kuruşluk sapmaların hepsi reddedilir. Windows'ta Python 3.11.9 ve 3.13.7 ile 174/174 test geçti. Yeni canlı koşu yapılmadı.

## TR61 V2 — 24 Aralık 2026, güncel ana dalda temiz kurulum ve canlı koşu (#94)

#105 birleştikten sonra `main` (`7507fe2`) boş bir klasöre klonlandı. Windows'ta Python 3.11.9 ile `python baslat.py --sadece-kur` başarılı oldu (Playwright Chromium dahil). Kurulan `.venv` içinde 174/174 test geçti ve Streamlit arayüzü hatasız yüklendi. GitHub'da aynı commit için Ubuntu, Windows ve macOS üzerinde Python 3.11 ve 3.13 testleri ile veri kalitesi kontrolü geçti (7/7).

Aynı klonda Claude Code ACP ile gerçek üç ajanlı TR61 V2 koşusu yapıldı.

| Alan | Sonuç |
|---|---|
| Oturum | [`080b93d1`](../runs/oturum_claude-code_20261223T215621Z_080b93d1/oturum_birlesik.json), 23.12.2026 21:56:21–21:57:05 UTC |
| Zincir | Ajan 1 → Ajan 2 → Ajan 3, üçü de `end_turn`, ilk turda onay |
| Kapsam | 43 ilçe, `tr61-v2-taslak`, `prim_toplama_kurali: csv-sirali` |
| Deprem verisi | 8.883 kayıt. Yerel tarihsel arşiv canlı Kandilli ve AFAD kayıtlarıyla birleştirildi, arşiv baştan indirilmedi. |
| Yeniden denetim | Onay. Bir önerilen prime 1 kuruş eklenince red. |
| Raporlar | [Yönetici raporu](../runs/oturum_claude-code_20261223T215621Z_080b93d1/tur_0_nihai_rapor.md) (43 DASK, 43 Konut satırı) ve [10 sayfalık ilçe PDF'i](../runs/oturum_claude-code_20261223T215621Z_080b93d1/tr61_ilce_raporu_oturum_claude-code_20261223T215621Z_080b93d1.pdf) |

- **İzinler:** Zincir `run_chain` üzerinden, araç izinlerini soran `default` kipinde çalıştırıldı. İzinler tek tek elle verilmedi. Yalnızca her ajanın kendi betiğini çalıştırmasına ve beceri dosyalarını okumasına izin veren bir kural otomatik yanıtladı.
- **PDF:** Koşudan sonra bu oturum kaydından `src/tr61_rapor.py` işlevleriyle üretildi. Arayüzdeki indirme düğmesi kullanılmadı.
- **Önceki denemeler:** Codex denemesi hesap kullanım sınırı nedeniyle başlamadan durdu. Üç Claude Code denemesini izin kuralı, zararsız ama tanımadığı yazımlar nedeniyle iptal etti. Bu dört yarım oturum depoya eklenmedi.

`final` sürümü bu kayıt birleştirildikten sonra güncellenecek.

### Bağımsız Windows / Python 3.14.0 ve OpenCode V2 (`--tr61-v2`) Doğrulaması (Ayşe AYDIN, #94)

- **Ortam ve Tarih:** 2026-12-24 (TSİ) · Windows · PowerShell · Python 3.14.0 · ACP aracı: `opencode` (`opencode acp`) *(Not: `codex` ACP hesabı `usageLimitExceeded` sınırına ulaştığı için kurulu `opencode` ACP ile çalıştırıldı.)*
- **Temiz klon ve `baslat.py`:** Boş klasöre `7507fe2` temiz klonlandı (`git clone --branch main --depth 1`), `python baslat.py --sadece-kur` ile `.venv`, bağımlılıklar (`pandas 2.3.3`, `numpy 2.5.5`, `matplotlib 3.11.2`, `playwright 1.66.1`, `streamlit 1.69.0`, `requests 2.34.2`, `certifi 2026.11.20`) ve Playwright Chromium hatasız kuruldu.
- **Otomatik testler:** Temiz `.venv` üzerinde `python -m unittest discover -s tests` → **174/174 test geçti** (`35.902s`, `OK`).
- **Canlı 3 ajanlı TR61 V2 ACP oturumu (`tr61-arsiv`, `--tr61-v2`):**
  - **Oturum:** [`runs/oturum_opencode_20261223T220753Z_540a3db0`](../runs/oturum_opencode_20261223T220753Z_540a3db0/oturum_birlesik.json) · Run ID: `540a3db0-65c9-4800-b5ef-7bb72267ca0e` · UTC: `2026-12-23T22:07:53Z` – `2026-12-23T22:10:22Z` (`149 sn`).
  - **Akış ve Karar:** Ajan 1 (`8.883` kayıt: Antalya `4.361`, Burdur `2.730`, Isparta `1.792`, `end_turn`) → Ajan 2 (`tr61-v2-taslak`, 43 ilçe, TÜİK ADNKS 2025 `3.500.206` nüfus ve DASK/Konut branşları, `end_turn`) → Ajan 3 (`approved` / `onay`, Tur 0, 0 red; ortalama risk **48.45/100**, BURDUR/Merkez **61.2/100**, katsayı **1.52**).
  - **İzinler ve Çıktılar:** 3 adet `cekirdek_step_gate` (`allow_once`); [Nihai yönetici raporu](../runs/oturum_opencode_20261223T220753Z_540a3db0/tur_0_nihai_rapor.md) ve 43 ilçeli 10 sayfalık V2 PDF raporu ([tur_0_ilce_raporu.pdf](../runs/oturum_opencode_20261223T220753Z_540a3db0/tur_0_ilce_raporu.pdf), `56.287` bayt) eklendi.

### `c72a399` (#107 Sonrası `main`) Canlı TR61 V2 ACP Koşusu ve TÜİK Bağlantı Doğrulaması (Ayşe AYDIN, #82 / #94)

- **Ortam ve Tarih:** 2026-12-24 (TSİ) · Commit: `c72a399` · Windows · PowerShell · Python 3.14.0 · ACP aracı: `opencode` (`opencode acp`, `config.json` varsayılanları: `default_source: tr61-arsiv`, `tr61_v2: true`) *(Not: `codex` ACP hesabı `usageLimitExceeded` sınırına ulaştığı için `opencode` ACP ile çalıştırıldı.)*
- **Temel kontroller ve birim testleri:** `python src/acp_cekirdek.py --check` geçti; `python -m unittest discover -s tests` → **183/183 test geçti** (`88.496s`, `OK`).
- **Canlı 3 ajanlı TR61 V2 ACP oturumu (`tr61-arsiv`, `--tr61-v2`):**
  - **Oturum:** [`runs/oturum_opencode_20261224T083556Z_77f8ced2`](../runs/oturum_opencode_20261224T083556Z_77f8ced2/oturum_birlesik.json) · Run ID: `77f8ced2-c69e-40ac-853f-c17c2350a1a8` · UTC: `2026-12-24T08:35:56Z` – `2026-12-24T08:37:59Z` (`123 sn`).
  - **Akış ve Karar:** Ajan 1 (`8.885` tekil kayıt: Antalya `4.363`, Burdur `2.730`, Isparta `1.792`, `end_turn`) → Ajan 2 (`tr61-v2-taslak`, 43 ilçe, TÜİK ADNKS 2025 `3.500.206` nüfus ve DASK/Konut branşları, `end_turn`) → Ajan 3 (`approved` / `onay`, Tur 0, 0 red; ortalama risk **48.46/100**, BURDUR/Merkez **61.2/100**, katsayı **1.52**).
  - **Çıktılar ve TÜİK bağlantısı doğrulaması:** 3 adet `cekirdek_step_gate` (`allow_once`); [Nihai yönetici raporu](../runs/oturum_opencode_20261224T083556Z_77f8ced2/tur_0_nihai_rapor.md) ve 43 ilçeli 10 sayfalık V2 PDF raporu ([tur_0_ilce_raporu.pdf](../runs/oturum_opencode_20261224T083556Z_77f8ced2/tur_0_ilce_raporu.pdf), `56.286` bayt) eklendi. Rapordaki [TÜİK ADNKS 2025](https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1) bağlantısının tarayıcıda HTTP 200 ile açıldığı (`İl ve İlçelere Göre İl/İlçe Merkezi, Belde/Köy Nüfusu`, `Zaman: 2025` tablosu) doğrulandı.

## 1. Test Yürütme Özeti

Dönem planı (§GÖREV 1 → Hafta 4) gereğince, `tests/test-cases.md` dosyasında tanımlanan **7 veri kalitesi senaryosu**, şirketin gerçek sektör veri seti (`data/talepler-odemeler.csv`) üzerinde tek tek çalıştırılmış ve sonuçlar doğrulanmıştır.

| Toplam Senaryo | Başarılı (GEÇTİ) | Bulgulu / İyileştirme | Başarısız (KALDI) |
|:---:|:---:|:---:|:---:|
| **7** | **7** | **0** *(Tüm bulgular çözüldü)* | **0** |

---

## 2. Senaryo Bazlı Test Sonuçları (Ayrıntılı Günlük)

### 🔹 TC-01: Dosya Varlığı ve Erişilebilirlik
* **Test Adımları:** `data/talepler-odemeler.csv` dosyasının dosya sistemindeki varlığı, boyutu ve UTF-8 (BOM) formatı kontrol edildi.
* **Beklenen Sonuç:** Dosya mevcut, boş değil (>0 byte) ve UTF-8 BOM ile hatasız okunabilir olmalı.
* **Gerçekleşen Sonuç:** Dosya `data/talepler-odemeler.csv` konumunda mevcut (14.288 bayt). UTF-8 BOM kodlamasıyla Türkçe karakterler (`ş, ğ, ı, ö, ü, ç`) bozulmadan başarıyla okundu.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-02: Boyut ve Sütun Yapısı
* **Test Adımları:** Toplam satır sayısı ve sütun başlıkları sayıldı.
* **Beklenen Sonuç:** Tam 200 veri satırı + 1 başlık satırı; 9 alan tam sıralamayla mevcut olmalı.
* **Gerçekleşen Sonuç:** Başlık hariç tam 200 veri satırı tespit edildi. Sütun adları (`talep_id, talep_tarihi, talep_turu, sehir, talep_tutari, durum, odeme_tutari, odeme_tarihi, odeme_yontemi`) sözlükle %100 eşleşti.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-03: `talep_id` Benzersizliği ve Format Doğrulaması
* **Test Adımları:** `talep_id` alanındaki tekillik ve `^TLP-\d{5}$` regex formatı denetlendi.
* **Beklenen Sonuç:** 200 benzersiz ID; `TLP-00001` formatında düzenli sıra.
* **Gerçekleşen Sonuç:** Tekil ID sayısı: 200/200 (%100 benzersiz, mükerrer kayıt yok). Format regex kontrolünü 200 kaydın tamamı geçti.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-04: Kategorik Değerlerin Sözlük Uygunluğu
* **Test Adımları:** `talep_turu`, `durum`, `sehir` ve `odeme_yontemi` alanlarındaki benzersiz değerler sözlük kümeleriyle karşılaştırıldı.
* **Beklenen Sonuç:** Yalnızca sözlükte tanımlı değerler bulunmalı, yabancı/yazım hatalı değer olmamalı.
* **Gerçekleşen Sonuç:**
  * `talep_turu`: 6 geçerli branş (Kasko, Trafik, Sağlık, Konut, DASK, Hayat).
  * `durum`: 4 geçerli durum (Onaylandı, Reddedildi, Beklemede, İnceleniyor).
  * `sehir`: 15 geçerli il (İstanbul, Ankara, İzmir, Bursa, Antalya, Adana, Konya, Gaziantep, Mersin, Kayseri, Trabzon, Eskişehir, Diyarbakır, Samsun, Denizli).
  * `odeme_yontemi`: 4 geçerli yöntem (Havale/EFT, Kredi Kartı, Çek, Nakit). Tanım dışı değer bulunmadı.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-05: Onaylanmayan Taleplerde Boş Değer (Nullability) Kuralları
* **Test Adımları:** `durum != 'Onaylandı'` olan 150 dosya filtrelendi; `odeme_tutari`, `odeme_tarihi` ve `odeme_yontemi` alanları denetlendi.
* **Beklenen Sonuç:** Onaylanmayanlarda `odeme_tutari == 0.0` olmalı; ödeme tarihi ve yöntemi kesinlikle boş (null/NaN) olmalı.
* **Gerçekleşen Sonuç:** 150 kaydın tamamında `odeme_tutari = 0.0` TL olarak doğrulandı. Hiçbirinde ödeme tarihi ve yöntemi girilmediği (%100 null) teyit edildi.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-06: Onaylanan Taleplerde Ödeme Oranı ve Vade Uygunluğu
* **Test Adımları:** `durum == 'Onaylandı'` olan 50 dosya filtrelendi; ödeme oranı (`odeme_tutari / talep_tutari`) ve gün farkı (`odeme_tarihi - talep_tarihi`) incelendi.
* **Beklenen Sonuç:** Ödeme tutarı, talebin %60–100'ü aralığında olmalı; vade 5–90 gün arasında kalmalı.
* **Gerçekleşen Sonuç:** 50 kaydın tamamında ödeme oranı %60 ile %100 arasında (ortalama %79,65); vade 5–90 gün kuralına uygundur.
  * **Bulgu ve Çözüm (#23):** 2025 yılı sonundaki 2 kayıtta (`TLP-00074` ve `TLP-00123`) 90 günlük yasal vade nedeniyle ödeme tarihinin 2026 yılına sarkması konusu BE'ye bildirilmiş (#23); BE tarafından `docs/veri-sozlugu-g1.md` Sözlük Notlar bölümüne *"Aralık 2025'te açılan onaylanmış talepler için ödeme tarihi 2026 başına taşabilir"* kuralı işlenerek (Fixes #23) sözlük ile veri %100 uyumlu hale getirilmiştir. 2026'ya taşma artık sözlükte kural olarak yazılı olduğu için geçerlilik skoru 200/200 olarak güncellenmiş ve `test-cases.md` ile çelişki tamamen giderilmiştir.
* **Durum:** **GEÇTİ**

---

### 🔹 TC-07: Branş Bazlı Min–Maks Parasal Limitler
* **Test Adımları:** Her branş için `talep_tutari` minimum ve maksimum sözlük sınırlarıyla kıyaslandı.
* **Beklenen Sonuç:** Tüm talepler ilgili branşın tanımlı parasal sınırları içinde kalmalı.
* **Gerçekleşen Sonuç:** 200 kaydın tamamı ilgili branşın limitlerine tam uygundur (Kasko: 1K–150K, Trafik: 500–80K, Sağlık: 200–50K, Konut: 1K–200K, DASK: 5K–300K, Hayat: 10K–500K TL).
* **Durum:** **GEÇTİ**

---

## 3. Açılan Hata ve İyileştirme Kayıtları

Dönem planı gereğince test sonuçlarına istinaden depoda açılan ve takip edilen kayıtlar:
1. **BE için (Hata - `bug`):** [#23 - 2025 yılı sonundaki onaylı taleplerde ödeme tarihi 2026 yılına taşıyor](https://github.com/MAKU-VBA-GBT-II/group-d/issues/23) (`TLP-00074`, `TLP-00123`) — **Çözüldü (Fixes #23)**.
2. **BE için (Hata - `bug`):** [#27 - Sözlük alan 7: "bekleyen" ifadesi İnceleniyor durumunu açıkça kapsamıyor](https://github.com/MAKU-VBA-GBT-II/group-d/issues/27) — **Çözüldü (Fixes #27)**.
3. **FE için (İyileştirme - `enhancement`):** [#24 - Çeyreklik trend grafiğindeki tepe etiketlerine para birimi (TL) eklenmesi](https://github.com/MAKU-VBA-GBT-II/group-d/issues/24) — Açık.

---

## 4. DAMA-DMBOK Veri Kalitesi Boyutları Karnesi (Data Quality Scorecard)

Veri Analitiği ve Kalite (DQ) rolü kapsamında veri seti 6 temel DAMA-DMBOK kalite boyutu üzerinden değerlendirilmiştir:

| Kalite Boyutu | Hedef Kriter | Gerçekleşen Başarı | Durum |
|:---|:---|:---:|:---:|
| **1. Tamlık (Completeness)** | Zorunlu alanlarda eksik değer olmaması; koşullu boş değer kuralları | **%100.0** (150/150 onaylanmayanda ödeme tutarı 0.0 ve tarihler null) | 🟢 Mükemmel |
| **2. Tekillik (Uniqueness)** | `talep_id` alanında sıfır mükerrer kayıt | **%100.0** (200/200 tekil benzersiz anahtar) | 🟢 Mükemmel |
| **3. Geçerlilik (Validity)** | Tanımlı dönem ve sözlük kümelerine tam uygunluk | **%100.0 (200/200)** (Sözlük Notlar bölümü ile 2026 başı vade kuralına tam uyumlu) | 🟢 Mükemmel |
| **4. Tutarlılık (Consistency)** | Ödeme tutarı <= Talep tutarı; %60–%100 aralığı ve vade kuralları | **%100.0** (50 onaylı kaydın tamamında mantıksal kurallar sağlandı) | 🟢 Mükemmel |
| **5. Doğruluk (Accuracy)** | Branş bazlı parasal limitler ve agregasyon hesap doğruluğu | **%100.0** (Tüm tutarlar sözlük sınırlarında) | 🟢 Mükemmel |
| **6. Uygunluk (Conformance)** | `TLP-XXXXX` regex, `YYYY-MM-DD` tarih ve UTF-8 BOM standartları | **%100.0** (Sözlük şablonuna %100 uyum) | 🟢 Mükemmel |
| **GENEL KALİTE SKORU (DQI)** | **Ağırlıklı Veri Kalitesi İndeksi** | **%100.0 / 100** | 🏆 **A+ (Kusursuz)** |

---

## 5. Otomasyon ve Sürekli Entegrasyon (CI) Doğrulaması

Test senaryoları depoda mevcut olan `tests/test_veri_kalitesi.py` üzerinden programatik olarak yürütülmekte olup, `.github/workflows/data-quality-ci.yml` iş akışı aracılığıyla her commit ve pull request sürecinde GitHub Actions üzerinde otomatik olarak doğrulanmaktadır:

* **Otomatik Test Paketi:** [`tests/test_veri_kalitesi.py`](https://github.com/MAKU-VBA-GBT-II/group-d/blob/main/tests/test_veri_kalitesi.py) (repoda mevcut, 7/7 unittest testi)
* **Bulut CI Pipeline:** [`.github/workflows/data-quality-ci.yml`](https://github.com/MAKU-VBA-GBT-II/group-d/blob/main/.github/workflows/data-quality-ci.yml) (repoda mevcut ve çalışıyor)
* **Çalışma Süresi:** ~0.02 saniye
* **Başarı Oranı:** 7/7 (%100 Başarılı)

---

## 6. Bağımsız Doğrulamalar (Junior)

*Ebru ve Fatma Nisa kendi doğrulama satırını buraya ekleyecektir:*
- **Ebru Gönül (Junior):** TC-05 - 2026-10-27 - Kendi doğrulama sonucu: **GEÇTİ** - Ayşe'nin sonucu ile **aynı** - Commit: `0312db8` - Not: "150 kayıtta ödeme tutarı 0.0, diğerleri boş, kurallara uygun." (Issue #29)
- **Fatma Nisa Arslan (Junior):** TC-03 - 2026-10-27 - Kendi doğrulama sonucu: **GEÇTİ** - Ayşe'nin sonucu ile **aynı** - Commit: `338be0a` - Not: "Kendi kontrolümde senaryo başarılı geçti." (Issue #30)

---

## 7. Insa Haftasi 3 - Ajan 2 Yerel Test Dogrulamasi

- Test eden: Gulbahar VAROL (Ajan 2)
- Tarih: 2026-12-13 (TSI)
- Isletim sistemi: Windows
- Ortam: PowerShell, Python 3.13.7, Pandas
- Dal: feat/ajan2-hafta3-final
- Ilgili Issue: #75
- Kaynak kod commit: 69d1818
- Skill guncelleme commit: a2f7c27

### Test sonuclari

| Test | Sonuc | Sure |
|---|---|---|
| Ajan 2 birim testleri | 9/9 basarili | 0.309 s |
| Son kaynak kod degisikligi sonrasi tum testler | 99/99 basarili | 7.225 s |

Test komutlari:

- `python -m unittest discover -s tests -p "test_ajan2.py" -v`
- `python -m unittest discover -s tests -v`

### Dogrulanan islemler

- Pathlib ile dosya yolu islemleri.
- Mevcut risk ve prim hesaplama testleri.
- Hatali girdide gerekceli red.
- Bos eslesmede partial sonuc.
- GeoNet cografi filtreleme.
- Mock ACP zinciri ve sinirli red dongusu.
- PYTHONUTF8=1 ile Turkce terminal karakterleri.
- Ajan 2 kanit JSON dosyasinda BOM temizligi.

### Bekleyen dogrulamalar

- README uzerinden yeni klasorde temiz kurulum.
- Otomatik sanal ortam ve baslat.py kontrolu.
- Gercek ACP zinciri ve coklu arac testi.
- Windows, macOS ve Linux CI sonuclari.
- Ekip incelemesi ve PR onayi.

Bu kayit yerel otomatik test sonucudur. Gercek ACP
oturumu veya temiz kurulum kaniti yerine gecmez.

---

## 8. İnşa Haftası 3 — Ajan 2 final kurulum ve gerçek ACP doğrulaması (#75)

- Test eden: Gülbahar VAROL (Ajan 2, çekirdek dışı ekip üyesi).
- Ortam: Windows / PowerShell / Python 3.13.7; Codex ACP, AFAD.
- 15 Aralık 2026: Yeni klonda README ve `python baslat.py` ile .venv, bağımlılıklar ve Chromium kurulumu tamamlandı. İlk canlı koşu SSL doğrulama hatasıyla 2/2 kontrollü durdu; #72 düzeltmesi yerel entegrasyona alındıktan sonra gerçek koşu 15:28:38–15:30:42 UTC arasında onaylandı (0/2). Ayrıntılar [#75 test yorumu](https://github.com/MAKU-VBA-GBT-II/group-d/issues/75#issuecomment-7740423352). Bu ilk başarılı koşu nihai main üzerinde değildi.
- #76, #72 ve #73 birleştirildikten sonra `git switch --detach origin/main` ile `8fbe536734a8676cf1896636f84db7aaece606b3` sürümüne geçildi ve `python baslat.py` ile gerçek uçtan uca prova tekrarlandı. Mevcut .venv, Node/Codex oturumu ve tarayıcı önbelleği kullanıldı; ikinci koşu yeni temiz kurulum değildir.

| Nihai prova | Sonuç |
|---|---|
| Oturum | `oturum_codex_20261215T162504Z_a44ba28a` |
| Run ID | `a44ba28a-68c0-4839-b0bf-7d28b842053c` |
| UTC | 16:25:04–16:28:08 (184 saniye) |
| Ajan 1 | 13 il, 20 AFAD kaydı; end_turn |
| Ajan 2 | 20 kayıt, 250 sentetik poliçe, 5 risk grubu; çıkış kodu 0 (ajan bildirimi), end_turn |
| Ajan 3 | 5 kayıt denetimden geçti; end_turn |
| İzinler ve geçişler | 3 allow_once; Ajan 1 → 2 → 3, tur 0 |
| Nihai karar | approved / onay; red 0/2, sorunlu alan yok |
| Rapor | Ortalama risk 53.10; Balıkesir/Karesi İş Yeri 56.9, prim 1.48 |

Birleşik oturum JSON'u ve rapor içeriği incelendi. Ham kayıt yerelde korunmaktadır; bu bölüm doğrulanmış alanların özeti olup ham log yerine geçmez. Gerçek AFAD verisi sentetik poliçelerle eşleştirilmiştir. #76 PR CI 5/5, #72 ve #73 PR CI 8/8 başarılı; çapraz inceleme onayları mevcut. Ekip çoklu araç kanıtı: [docs/coklu-arac-testi.md](../docs/coklu-arac-testi.md). Nihai release ve bu belge PR'ının CI/incelemesi ayrıca takip edilmelidir.

## 9. TR61 canlı Codex ACP koşusu (#94)

- Ortam: Windows, Codex Zed ACP ve örnek TR61 portföyü.
- Oturum: `oturum_codex_20261223T162315Z_9fd31433`, 23 Aralık 2026, 16:23:15–16:27:14 UTC.
- Ajan 1: 8.883 tarihsel kayıt ve ilçe tehlike özeti.
- Ajan 2: 43 ilçe ve 250 örnek poliçe.
- Ajan 3: İlk turda onay, 0 geri gönderme. Üç ajan da `end_turn` ile tamamlandı ve ACP oturum kimlikleri kaydedildi.
- Ekteki üç sayfalık PDF'nin oturum kimliği birleşik kayıtla eşleşiyor. Burdur/Merkez satırında risk 58,3, katsayı 1,50 ve önerilen ortalama prim 12.785,98 TL.
- Koşunun kullandığı Git SHA oturum kaydında bulunmuyor. Oturum, #100 birleştirilmeden önce başladı. Son `main` commit'i üzerindeki ayrı CI kanıtı [çapraz OS koşusu](https://github.com/MAKU-VBA-GBT-II/group-d/actions/runs/51380908278) üzerinden izlenebilir.

[Birleşik ACP kaydı](../runs/oturum_codex_20261223T162315Z_9fd31433/oturum_birlesik.json) · [Nihai yönetici raporu](../runs/oturum_codex_20261223T162315Z_9fd31433/tur_0_nihai_rapor.md) · [İlçe PDF'i](../runs/oturum_codex_20261223T162315Z_9fd31433/tr61_ilce_raporu_oturum_codex_20261223T162315Z_9fd31433.pdf)

## 10. TR61 V3 canlı OpenCode ACP koşusu (#110, #111, #112, #113, #121, #122)

- Ortam: Windows 11, Python 3.14, OpenCode CLI (`opencode acp`) ve birleşik Kandilli + AFAD TR61 arşivi (`data/policeler-tr61.csv`).
- Oturum: `oturum_opencode_20261227T032342Z_b0d83285` (`run_id`: `b0d83285-f52f-42f3-81a8-4292f9766a14`), 27 Aralık 2026, `03:23:42–03:44:47 UTC`.
- Model ve ad etiketi: Etkin V3 model adı `tr61-v3` (aktif çıktılarda ve PDF'de 0 `"taslak"` ibaresi; arşivlenmiş eski V1/V2 koşularının geriye dönük açılması `tests/test_tr61_rapor.py::test_05_eski_taslak_kosulari_acilir_ve_pdf_uretilir` ile doğrulanmıştır).
- Ajan 1: 8.854 Kandilli + 8.245 AFAD kaydı (`4.577` ortak, `12.522` birleşik tekil) ve 43 ilçe tehlike özeti; `ok=true`.
- Ajan 2: 43 ilçe, 250 poliçe; ortalama risk `49,57`; 1,00 referansına göre `19` altında / `1` eşit (`ANTALYA / Serik`, `1,00`) / `23` üstünde; en yüksek `BURDUR / Merkez` (`1,29`, ortalamanın %29 üstünde), en düşük `ANTALYA / Gazipaşa` (`0,73`, ortalamanın %27 altında); teminat kararı `Artır: 42 · Koru: 90 · Azalt: 15` (`Kasko` var/yok: `28`/`24`, `Trafik` kapsam dışı: `51`); `oneri_durumu.durum = tamam` (`190` cümle, `0` `{ad}` yer tutucusu, `0` TL prim).
- Ajan 3: İlk turda onay (`onay`, `sorunlu_alanlar: []`), 0 geri gönderme, yönetici özeti üretildi.
- Kurumsal PDF: Antetli/logolu dikey A4 HTML/CSS şablonundan üretilen `31` sayfalık PDF'nin (`visuals/tr61-v3-rapor-sayfa1.png`, `visuals/tr61-v3-rapor-sayfa2.png` ve iç sayfalar) görsel denetiminde boş sayfa, grafik başlık/gösterge çakışması veya metin kesilmesi görülmemiştir.

[Birleşik ACP kaydı](../runs/oturum_opencode_20261227T032342Z_b0d83285/oturum_birlesik.json) · [Nihai yönetici raporu](../runs/oturum_opencode_20261227T032342Z_b0d83285/tur_0_nihai_rapor.md) · [İlçe PDF'i](../runs/oturum_opencode_20261227T032342Z_b0d83285/tr61_ilce_raporu_oturum_opencode_20261227T032342Z_b0d83285.pdf)

## 11. Yeni öneri yazım kurallarıyla TR61 V3 canlı Claude Code ACP koşusu (#110, #111, #112, #113, #122)

- Neden: Bölüm 10'daki koşunun cümleleri #132 ile gelen yazım kurallarından önce yazılmıştı; 190 cümlenin 136'sı yeni kurallara uymuyordu.
- Ortam: Windows 11, Python 3.11.9, Claude Code Zed ACP adaptörü (`claude-agent-acp`), `main` `c71ea03`.
- Oturum: `oturum_claude-code_20261227T195036Z_76bf3982`, 27 Aralık 2026, `19:50:36–19:55:10 UTC`. Üç ajan da `end_turn` ile tamamlandı.
- Ajan 1: 8.855 Kandilli + 8.250 AFAD kaydı (`4.580` ortak, `12.525` birleşik tekil).
- Ajan 2: 43 ilçe, 250 poliçe; ortalama risk `49,57`; `19` altında / `1` eşit / `23` üstünde; Burdur Merkez `1,29`, Gazipaşa `0,73`; `Artır: 42 · Koru: 90 · Azalt: 15`. 190 öneri cümlesinin tamamı `ajan2_oneri.py denetle` kontrolünden geçti.
- İzinler: Ajan 2'nin iki toplu kabuk komutu izin listesinin dışında kaldığı için reddedildi; ajan işi izin verilen komutlarla tamamladı. Retler oturum kaydında görünür.
- Ajan 3: İlk turda onay (`sorunlu_alanlar: []`), 0 geri gönderme.
- Kurumsal PDF: 25 sayfa; metin 10, tablo 9, grafik en az 8 punto. Bütün sayfalara bakıldı, taşma veya kesilme görülmedi.

[Birleşik ACP kaydı](../runs/oturum_claude-code_20261227T195036Z_76bf3982/oturum_birlesik.json) · [Nihai yönetici raporu](../runs/oturum_claude-code_20261227T195036Z_76bf3982/tur_0_nihai_rapor.md) · [İlçe PDF'i](../runs/oturum_claude-code_20261227T195036Z_76bf3982/tr61_ilce_raporu_oturum_claude-code_20261227T195036Z_76bf3982.pdf)
