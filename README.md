# EMİN SİGORTA — Grup D

VBA II (Veri Bilimi ve Analitik) dersi kapsamındaki **Çok Ajanlı Veri Şirketi Simülasyonu** deposu.

## Şirket ve Senaryo

| Alan | Değer |
|---|---|
| Şirket adı | **EMİN SİGORTA** |
| Sektör | Sigorta (Afet Riski & Göreli Katsayı / Teminat Değerlendirmesi) |
| Teknoloji | Python 3.10+ · Zed ACP · Playwright · Streamlit · pandas, numpy, matplotlib |

### 3 Ajanlı Sistem Özeti
Kullanıcı tek bir iş verir; **Çekirdek (`src/acp_zincir.py` / `src/arayuz.py`)**, seçilen Zed ACP aracı üzerinden üç uzman ajanı ortak mesaj sözleşmesi ([docs/mesaj-bicimi.md](docs/mesaj-bicimi.md)) ve izin kapılarıyla sırayla yürütür:

1. **Ajan 1 — Web Veri Toplama (`src/ajan1_toplayici.py`, `src/ajan1_arsiv.py`, `src/ajan1_tehlike.py`):** TR61 tarihsel deprem arşivi (KOERI + AFAD), GEM/EMME diri fay segmentleri, EFEHR ESHM20 PGA/Ss/S1 tehlike eğrileri ile güncel AFAD (Playwright) ve Kandilli (HTTP GET) kayıtlarını `robots.txt` kurallarına uyarak toplar, doğrular ve alan birimleriyle teslim eder.
2. **Ajan 2 — Veri İşleme & Risk Analizi (`src/ajan2_analiz.py`, `src/ajan2_tr61_v3.py`):** Ajan 1 çıktısını doğrular (hatalı/bayat veride Ajan 1'e gerekçeli `red` zarfı üretir), 250 şirket poliçesiyle (`data/policeler-tr61.csv` / `data/policeler.csv`) eşleştirerek bölgesel risk skoru, 43 ilçe ortalaması **1,00** olan göreli katsayı ve üç yönlü (`artır` / `koru` / `azalt`) teminat kararı hesaplar. Program TL cinsinden poliçe fiyatı üretmez (#112).
3. **Ajan 3 — Denetim & Yönetici Raporu (`src/ajan3_denetim.py`, `src/ajan3_tr61_v3.py`, `src/ajan3_tr61.py`):** Ajan 2 çıktısını ham veriden bağımsız yeniden hesaplayarak katsayı ortalamasının `1,00` olduğunu, TL fiyat bulunmadığını, teminat kararlarının tutarlılığını ve güncelliği denetler; hata varsa Ajan 2'ye gerekçeli `red` zarfı döndürür (en fazla 2 tur), uygunsa `onay` verip nihai yönetici raporunu (`.md`) üretir.

## Üyeler ve Roller

- **Eylül ÜSTÜNKAYA** — PM & Ajan 3 (Denetim ve Nihai Rapor) [@ustunkayaeylul72](https://github.com/ustunkayaeylul72)
- **Ayşe AYDIN** — Çekirdek ve Arayüz (Zed ACP, Orkestrasyon, Web UI) [@ays4ydn](https://github.com/ays4ydn)
- **Mehmet Emin EMEK** — Ajan 1 (Web Veri Toplama ve Doğrulama) [@emin-emek](https://github.com/emin-emek)
- **Gülbahar VAROL** — Ajan 2 (Veri İşleme, Eşleme ve Risk Hesabı) [@gulbaharvarol03-lang](https://github.com/gulbaharvarol03-lang)
- **Ebru GÖNÜL** — Junior Veri Analisti (Ajan 1 kaynak ve `robots.txt` desteği) [@ebruug-nl](https://github.com/ebruug-nl)
- **Fatma Nisa ARSLAN** — Junior Veri Analisti (Veri sözlüğü ve mesaj biçimi desteği) [@nisaar-ln](https://github.com/nisaar-ln)

---

## Ön Koşullar

- **Python 3.10+** (`python` veya `python3`)
- **Node.js 18+ / `npx`** (Codex veya Claude Code Zed ACP adaptörleri için)
- **Yerel oturumu açık en az 1 Zed ACP aracı** (repoda API anahtarı veya `.env` bulunmaz):
  - **Codex (ChatGPT):** `npx -y @agentclientprotocol/codex-acp` (veya kurulu `codex-acp`)
  - **OpenCode CLI:** `opencode acp` (`npm install -g opencode-ai`)
  - **Claude Code:** `npx -y @agentclientprotocol/claude-agent-acp` (veya kurulu `claude-agent-acp`)
  - **Google Gemini CLI:** `gemini --acp` (`npm install -g @google/gemini-cli`)
  - **Mistral Vibe:** `vibe-acp`

---

## İndirip Doğrudan Çalıştırma (Windows · macOS · Linux)

Depoyu klonladıktan (veya `final` Release ZIP'ini açtıktan) sonra tek komutla kurulum yapıp arayüzü açabilirsiniz:

```bash
git clone https://github.com/MAKU-VBA-GBT-II/group-d.git
cd group-d

# Windows:
python baslat.py

# macOS / Linux:
python3 baslat.py
```

`baslat.py` yalnızca Python standart kütüphanesini kullanır ve ilk çalışmada şunları otomatik yapar:
- Repo içinde izole **`.venv`** oluşturur (sistem Python'una dokunmaz; PEP 668 güvenli).
- `requirements.txt` bağımlılıklarını ve **Playwright Chromium** tarayıcısını kurar.
- `config.json` yoksa `config.example.json` şablonundan oluşturur.
- Sonraki çalıştırmalarda kurulumu atlayıp doğrudan 4 bileşenli Streamlit arayüzünü başlatır.

### Web Arayüzü ve TR61 Özellikleri (`src/arayuz.py`)

![EMİN SİGORTA — Streamlit Web Arayüzü](visuals/streamlit-arayuz.png)

- **TR61 Bölgesel Mod (`tr61-arsiv`) ve Kapsam Seçimi:** Örnek TR61 portföyü (`data/policeler-tr61.csv`, 43 ilçe, `prim_tutari` sütunu içermez) veya kullanıcı tarafından yüklenen poliçe CSV dosyası üzerinde il/ilçe filtresi uygulanabilir; seçilen aynı CSV dosyası Ajan 2 ve Ajan 3'e tutarlı biçimde aktarılır.
- **Varsayılan Akış ve Göreli Katsayı Formülü (#110, #112):** Arayüz ve CLI, `config.json` içindeki `default_source: tr61-arsiv` ayarıyla TR61 akışını açar. V3 hesap modelinde sentetik portföyden gelen bina yaşı ve poliçe türü risk puanından çıkarılarak kalan 8 gerçek deprem/fay bileşeni 100'e ölçeklenir (nüfus katkısı aynı kalır) ve katsayı **`ilçenin risk puanı ÷ 43 ilçenin ortalama risk puanı`** olarak hesaplanır. Böylece 43 ilçenin katsayı ortalaması `1,00` olur, düşük riskli ilçeler `1,00`'in altında (ör. Gazipaşa `0,73`), yüksek riskli ilçeler üstünde (ör. Burdur Merkez `1,29`) yer alır. Önceki `1 + 0,0085 × risk` formülü her ilçede ≥`1,17` artış çıkardığı ve sentetik `prim_tutari` değerleri gerçek piyasa fiyatını yansıtmadığı için değiştirilmiştir; TL cinsinden poliçe fiyatı üretilmez.
- **Üç Yönlü Teminat Kararı ve DASK Kuralı (#110):** Depremle ilgili poliçelerde `Konut` ve `İş Yeri` için `artır`, `koru` veya `azalt`; `DASK` için `artır` veya `koru` kararı verilir. `Kasko` poliçeleri için karar verilmez (`karar: null`), yalnızca deprem teminatı olup olmadığı bildirilir; `Trafik` poliçeleri deprem kararının dışındadır. **DASK zorunlu sigorta olduğu için DASK'a hiçbir zaman `azalt` kararı verilmez ve bu kural DASK'ın iptali veya yasal teminat tutarının altına inilmesi anlamına gelmez.** Ayrıntılı V3 kuralları [docs/tr61-katsayi-sozlesmesi.md](docs/tr61-katsayi-sozlesmesi.md), [docs/tr61-teminat-karari.md](docs/tr61-teminat-karari.md) ve [docs/veri-sozlugu.md](docs/veri-sozlugu.md) dosyalarındadır (arşivlenen V2 modeli ve formül değişim gerekçesi: [docs/tr61-v2-hesap-sozlesmesi.md](docs/tr61-v2-hesap-sozlesmesi.md)).
- **İlçe Sonuçları ve PDF Rapor İndirme:** Onaylanan (`approved`) koşularda ilçe risk skoru, ortalamaya göreli katsayı, üç yönlü teminat önerisi ve deprem/fay tehlike özeti ekranda gösterilir ve **İlçe raporunu PDF indir** düğmesiyle çok sayfalı Türkçe PDF olarak indirilebilir. Red veya iptal durumlarında nihai PDF sunulmaz.
- **Dinamik İzin Akışı, Güvenli İptal ve Anahtar Temizliği:** İzin ekranı adaptörün `options[].kind` alanına göre gerçek `optionId`'yi seçer; zincir çalışırken **İşlemi Durdur (İptal Et)** butonuyla alt süreç güvenli sonlandırılır ve ACP alt sürecine sağlayıcı API anahtarları aktarılmaz.

### Yararlı Başlatıcı Seçenekleri
```bash
# Arayüzü açmadan yalnız kurulum ve ortam/güvenlik doğrulaması (CI ve temiz kurulum testi):
python baslat.py --sadece-kur

# Web arayüzü yerine doğrudan 3 ajanlı CLI zincirini çalıştırma:
python baslat.py --cli

# Tüm birim ve sahte ACP entegrasyon testlerini .venv içinde çalıştırma:
# Windows:
.venv\Scripts\python.exe -m unittest discover -s tests
# macOS / Linux:
.venv/bin/python -m unittest discover -s tests
```

---

## TR61 Deprem Arşivi Kaynak Dağılımı (Kandilli + AFAD, #121)

TR61 (Antalya, Isparta, Burdur) tarihsel deprem arşivi (`data/ajan1/tr61/tr61-deprem-arsivi-task-result.json`, `data/ajan1/tr61/tr61-deprem-arsivi.csv`, `data/ajan1/tr61/tr61-deprem-ozet.json`), **B.Ü. KRDAE-BDTİM (Kandilli)** tarihsel veritabanı (`zeqdb`) + canlı bülteni (`lst0.asp`) ile **AFAD Deprem Kataloğu** (`https://deprem.afad.gov.tr/event-catalog`, Playwright ile yıl yıl, UTC) + güncel API v2 kayıtlarının tekilleştirilmiş birleşimidir:

| Kaynak | Kayıt sayısı | Tarih aralığı (UTC) | Açıklama |
|---|---:|---|---|
| Kandilli (B.Ü. KRDAE-BDTİM) | 8.852 | 1914-10-03 – 2026-12-25 | Tarihsel `zeqdb` arşivi + canlı bülten (`4.275` yalnız Kandilli, `4.577` AFAD ile ortak) |
| AFAD (Deprem Kataloğu + APIv2) | 8.245 | 1990-07-05 – 2026-12-25 | Karasal TR61 kayıtları (`3.668` yalnız AFAD, `4.577` Kandilli ile ortak; `6.403` açık deniz/körfez kaydı hariç) |
| İki kaynakta ortak (tek sayılan) | 4.577 | 1990 – 2026 | Aynı deprem bir kez sayılmıştır (`±15 sn`, `2005 öncesi ±30 sn`, `±0,50°`, UTC) |
| **Birleşik tekil toplam** | **12.520** | **1914-10-03 – 2026-12-25** | **Antalya: 5.886 · Burdur: 3.877 · Isparta: 2.757** |

- **Saat dilimi ve tekilleştirme:** AFAD katalog sayfası açılışta TSİ (UTC+3) ile geldiğinden Playwright oturumu **UTC** moduna alınır (doğrulanamazsa açık `TRT → UTC` çevrimi uygulanır); böylece 3 saatlik kayma kaynaklı çift sayım engellenir. 20 tarihsel depremin elle karşılaştırılmasıyla (1990–2004 dönemindeki tam-derece yuvarlamaları ve ağlar arası konum farkları nedeniyle) eşleme kuralı `±15 sn` (`2005 öncesi ±30 sn`) ve `±0,50°` olarak doğrulanmıştır.
- **Kesintisiz çalışma (fallback):** AFAD kataloğundan veri alınamazsa program durmaz; Kandilli verisiyle devam eder ve bunu hem Ajan 3 raporunda hem kurumsal PDF raporunun kaynak bölümünde açık uyarıyla bildirir.
- **AFAD geçmiş kayıtları öncesi ve sonrası V3 risk / katsayı değişimi (#112 etkisi):** 3.668 yeni karasal AFAD depremi özellikle önceden az kayıtlı ilçelerde (İbradı `+3,6`, Kepez `+2,1`, Gönen `+2,0`, Kaş `+1,7`, Aksu `+1,5`) deprem sıklığı ve enerji bileşenlerini güncelleyerek 43 ilçe ortalama riskini **`48,77` → `49,57`** düzeyine taşımıştır (1'in altı `19 → 19`, tam `1,00` `0 → 1`, 1'in üstü `24 → 23`). Payda (`49,57`) hafif yükseldiği için `#112` örneklerindeki Burdur Merkez (`1,30 → 1,29`) ve Gölhisar (`1,22 → 1,21`) katsayıları `0,01` güncellenmiştir:

| İlçe | Risk (Önce) | Risk (Sonra) | Katsayı (Önce) | Katsayı (Sonra) |
|---|---:|---:|---:|---:|
| Gazipaşa (Antalya) | 35,8 | 36,2 | 0,73 | 0,73 |
| Alanya (Antalya) | 42,0 | 42,5 | 0,86 | 0,86 |
| İbradı (Antalya — en yüksek artış) | 40,8 | 44,4 | 0,84 | 0,90 |
| Isparta Merkez | 49,9 | 50,5 | 1,02 | 1,02 |
| Gölhisar (Burdur) | 59,5 | 60,1 | 1,22 | 1,21 |
| Burdur Merkez | 63,3 | 63,8 | 1,30 | 1,29 |

Ayrıntılı 20 deprem karşılaştırma tablosu ve 43 ilçenin tamamına ait önce/sonra listesi [docs/tr61-afad-kaynak-dogrulama.md](docs/tr61-afad-kaynak-dogrulama.md) dosyasındadır.

---

## Yapılandırma (`config.example.json` / `config.json`)

Örnek ayar dosyası ([config.example.json](config.example.json)) UTF-8 BOM'suz, anahtarsızdır, varsayılan akışı (`default_source: tr61-arsiv`, `tr61_v3: true`) içerir ve 5 Zed ACP aracını resmî komutlarıyla hazır tanımlar:

- `codex` → `["npx", "-y", "@agentclientprotocol/codex-acp"]`
- `opencode` → `["opencode", "acp"]`
- `claude-code` → `["npx", "-y", "@agentclientprotocol/claude-agent-acp"]`
- `gemini` → `["gemini", "--acp"]`
- `mistral-vibe` → `["vibe-acp"]`

Çekirdek (`src/acp_cekirdek.py`), ACP alt süreçlerini başlatırken `.venv/Scripts` (Windows) veya `.venv/bin` (Linux/macOS) dizinini `PATH` başına ekler ve `PYTHONUTF8=1` tanımlar.

---

## Gerçek Uçtan Uca Koşudan Örnek Çıktı (`tr61-v3`, #113, #122)

Aşağıdaki çıktı, güncel `tr61-v3` modeli ve birleşik Kandilli + AFAD TR61 arşivi üzerinde Claude Code Zed ACP ile yapılan gerçek 3 ajanlı koşudan ([oturum_birlesik.json](runs/oturum_claude-code_20261227T195036Z_76bf3982/oturum_birlesik.json) · [tur_0_nihai_rapor.md](runs/oturum_claude-code_20261227T195036Z_76bf3982/tur_0_nihai_rapor.md) · [kurumsal PDF raporu](runs/oturum_claude-code_20261227T195036Z_76bf3982/tr61_ilce_raporu_oturum_claude-code_20261227T195036Z_76bf3982.pdf)) alınmıştır:

> **Yönetici Özeti:** 43 ilçe ve 250 poliçe denetimden geçti; katsayıda `1,00`, 43 ilçenin ortalama riskini (`49,57`) gösterir. En yüksek katsayı **`1,29`** (`BURDUR / Merkez`, ortalamanın %29 üstünde), en düşük katsayı **`0,73`** (`ANTALYA / Gazipaşa`, ortalamanın %27 altında). `19` ilçe ortalamanın altında, `23` ilçe üstünde, `1` ilçe (`ANTALYA / Serik`, `1,00`) ortalama düzeyde. Teminat kararı verilen `147` poliçenin **`42`** tanesinde artırma, **`90`** tanesinde koruma, **`15`** tanesinde azaltma öneriliyor (`Kasko` deprem teminatı var/yok: `28`/`24`, `Trafik` kapsam dışı: `51`).

| İl / İlçe | Poliçe | Risk | Katsayı | Ortalamaya göre | Artır | Koru | Azalt |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| BURDUR / Merkez | 6 | 63,8 | 1,29 | %29 üstünde | 2 | 2 | 0 |
| BURDUR / Gölhisar | 6 | 60,1 | 1,21 | %21 üstünde | 0 | 3 | 0 |
| ISPARTA / Gelendost | 6 | 56,7 | 1,14 | %14 üstünde | 1 | 3 | 0 |
| ANTALYA / Serik | 6 | 49,4 | 1,00 | ortalama düzeyde | 1 | 1 | 0 |
| ANTALYA / Alanya | 6 | 42,5 | 0,86 | %14 altında | 0 | 2 | 0 |
| ANTALYA / Gazipaşa | 5 | 36,2 | 0,73 | %27 altında | 1 | 0 | 0 |

![TR61 V3 Kurumsal PDF Raporu — Sayfa 1](visuals/tr61-v3-rapor-sayfa1.png)

Geri gönderme (red → yeniden çalışma → onay) kanıtları:
- Ajan 2 → Ajan 1 geri gönderme ve onay: [runs/oturum_codex_20261206T225455Z_c5de6bdd](runs/oturum_codex_20261206T225455Z_c5de6bdd)
- Ajan 3 → Ajan 2 geri gönderme ve onay: [runs/oturum_codex_20261212T132330Z_3713d8f8](runs/oturum_codex_20261212T132330Z_3713d8f8)

---

## Klasör Yapısı

| Yol | Amaç |
|---|---|
| `baslat.py` | Windows · macOS · Linux tek komutlu başlatıcı (`.venv` + Playwright + arayüz) |
| `requirements.txt` | Standart Python bağımlılık listesi |
| `config.example.json` / `config.json` | Anahtarsız Zed ACP araç ayarları |
| `AGENTS.md` | Tüm ajan beceri (`SKILL.md`) envanteri |
| `src/` | Çekirdek (`acp_cekirdek.py`, `acp_zincir.py`), arayüz (`arayuz.py`), TR61 rapor/grafik (`tr61_rapor.py`, `tr61_grafik.py`) ve Ajan 1–3 betikleri |
| `skills/` | Ajan 1–3 (`alma`, `isleme`, `teslim`), `ajan2-teminat-onerisi` ve Çekirdek beceri talimatları |
| `assets/` & `visuals/` | Kurumsal SVG logo, Türkçe fontlar/lisanslar (`Source Sans 3`, `Source Serif 4`) ve rapor/arayüz görselleri |
| `data/` | Şirket ve TR61 poliçe verisi (`policeler.csv`, `policeler-tr61.csv`) ile deprem/fay arşivi |
| `docs/` | Mesaj sözleşmesi (`mesaj-bicimi.md`), öneri, veri sözlüğü ve analiz raporları |
| `runs/` & `logs/` | Gerçek birleşik ACP oturum kanıtları ve nihai yönetici raporları |
| `tests/` | Otomatik birim/entegrasyon testleri ve `test-log.md` |
| `.github/workflows/` | 3-OS (`capraz-os-test.yml`), Ajan 2 ve veri kalitesi CI iş akışları |
