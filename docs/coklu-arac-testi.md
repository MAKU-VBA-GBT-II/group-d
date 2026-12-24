# Çoklu Zed ACP Aracı Testi ve Karşılaştırma Notu (Duyuru 14)

EMİN SİGORTA (Grup D) Çekirdek ve Arayüz katmanı (`src/acp_cekirdek.py`, `src/acp_zincir.py`, `src/arayuz.py`), `config.json` üzerinden birden fazla **Zed ACP** aracını destekleyecek şekilde iki farklı gerçek arka planla uçtan uca test edilmiştir.

## Test Edilen Zed ACP Araçları

| # | Araç Anahtarı | Başlatma Komutu | Veri Kaynağı | Durum | Öne Çıkan Kanıt Oturumu |
| --- | --- | --- | --- | --- | --- |
| 1 | `codex` | `npx -y @agentclientprotocol/codex-acp` (veya `codex-acp`) | AFAD Playwright / Kandilli | Başarılı (`approved`, red döngülü ve düz akış) | `runs/oturum_codex_20261208T083239Z_cb12b39f/oturum_birlesik.json` (`AFAD`), `runs/oturum_codex_20261212T132330Z_3713d8f8/oturum_birlesik.json` (`Ajan 3 red -> Ajan 2 -> onay`) |
| 2 | `opencode` | `opencode acp` (`opencode-ai@1.19.6`) | AFAD Playwright (canlı) | Başarılı (`approved`) | `runs/oturum_opencode_20261214T142016Z_ae06499d/oturum_birlesik.json` |

## İkinci Araç (`opencode acp`) Canlı Koşu Özeti (`oturum_opencode_20261214T142016Z_ae06499d`)

- **Komut & Protokol:** `opencode acp` (`initialize` → `session/new` → `session/prompt`, JSON-RPC 2.0 stdio; `config.json` içinde `preferred_binaries: []` düzeltmesiyle `acp` alt komutunun korunması sağlandı).
- **Akış:**
  1. **Ajan 1 (Tur 0):** `skills/ajan1-*.md` okundu, `python src/ajan1_toplayici.py --source afad ...` ile 20 canlı AFAD deprem kaydı toplandı.
  2. **Ajan 2 (Tur 0):** `skills/ajan2-*.md` okundu, `python src/ajan2_analiz.py` ile 250 poliçe eşleştirilip 5 bölge riski üretildi.
  3. **Ajan 3 (Tur 0):** `skills/ajan3-*.md` okundu, `--ajan1-input` ile kaynak/prim tutarlılığı denetlendi ve **`onay`** kararı + `tur_0_nihai_rapor.md` üretildi (`SANLIURFA / Karaköprü`, risk `37.0/100`, katsayı `1.31`).
- **Süre:** `2026-12-14T14:20:16Z` – `2026-12-14T14:22:48Z` (~2 dk 32 sn, 3 adım tamamı `end_turn`).
- **Birleşik Log:** `logs/birlesik_oturum_opencode_20261214T142016Z_ae06499d.json`

## İki Araç Karşılaştırması

- **`codex` (`codex-acp`):** ChatGPT Codex oturumuyla çalışır; `session/set_mode` (`agent-full-access`) destekler ve skill okuma + betik çalıştırma adımlarını kararlı yürütür (~1 dk 14 sn – 3 dk).
- **`opencode` (`opencode acp`):** Harici API anahtarı veya ücretli abonelik olmadan yerleşik ücretsiz modellerle ACP sunucusu açar; `session/set_mode` gerektirmediği için `ZedAcpClient` mevcut modlarla sorunsuz devam eder (~2 dk 32 sn). Her iki araç da Çekirdek ve `docs/mesaj-bicimi.md` sözleşmesini değiştirmeden tek yapılandırma seçimiyle aynı 3 ajanlı zinciri uçtan uca tamamlamıştır.

## Teminat Önerisi Skill'i İki Araçla Denendi (#111, 24 Aralık 2026)

`skills/ajan2-teminat-onerisi/SKILL.md`, `ZedAcpClient` üzerinden iki araca aynı istemle verildi. Veri, portföyün Burdur bölümüdür: 11 ilçe ve 41 DASK, Konut, İş Yeri poliçesi, toplam 52 öneri. Bu deneme yalnızca Ajan 2'nin öneri adımını kapsar, üç ajanlı onaylı koşu değildir.

| Araç | Süre | Sonuç |
| --- | --- | --- |
| `codex` (`codex-acp` 2.13.0) | 2 dk 2 sn | 52 / 52 öneri denetimden geçti ve çıktıya eklendi |
| `claude-code` (`claude-agent-acp` 0.119.2) | 1 dk 19 sn | 52 / 52 öneri denetimden geçti ve çıktıya eklendi. İlk denetimde dönen 6 cümleyi kendisi düzeltti |

Aynı bilgiden iki aracın yazdığı cümleler:

| Konu | `codex` | `claude-code` |
| --- | --- | --- |
| Gölhisar, ilçe | Gölhisar’da beklenen yer ivmesi 0,35 g ile riski yükselten etkenlerden biri. Risk katsayısı 1,17. Önce süresi dolan 3 poliçe yenilenmeli, ardından değerlendirilen 3 poliçenin teminatı korunmalı. | Gölhisar'da beklenen yer ivmesi 0,35 g ve son 10 yılda 127 deprem var; katsayı bu nedenle 1,17. Süresi dolan 3 poliçe bekletilmeden yenilenmeli, incelenen 3 poliçede teminat korunmalı. |
| Çeltikçi, ilçe | Çeltikçi’de en yakın fayın 28 km uzakta olması riski düşürüyor. Katsayı 0,82 düzeyinde. Önce süresi dolan 5 poliçe yenilenmeli, sonra 1 poliçenin teminatı azaltılabilir. | Çeltikçi'de risk ortalamanın %18 altında; en yakın fay 28 km uzakta ve son 10 yılda yalnızca 11 deprem kaydedilmiş. Önce süresi dolmuş 5 poliçe yenilenmeli. Sonrasında 3 poliçenin teminatı korunmalı, 1 poliçeninki azaltılabilir. |
| Gölhisar, DASK, koru | 23 yaşındaki binanın bulunduğu ilçede risk katsayısı 1,17. DASK bedeli medyanın %19 altında. Süresi 22 Mart 2025’te dolan poliçe önce yenilenmeli, ardından orta düzeydeki bedel korunmalı. | Gölhisar'ın katsayısı 1,17 ve en yakın fay 6,2 km uzakta, yani DASK burada önem taşıyor. 23 yaşındaki binanın poliçe süresi 22 Mart 2025'te dolmuş; önce yenilenmeli, bedel güncel beyanla korunmalı. |
| Ağlasun, Konut, azalt | 3 yaşındaki konutun teminatı medyanın %51 üstünde, ilçe riski ise ortalamanın %7 altında. Süresi 26 Temmuz 2026’da dolan poliçe önce yenilenmeli, sonra teminat azaltılabilir. | Henüz 3 yaşındaki bu konutun teminatı medyanın %51 üstünde, Ağlasun'un riski ise ortalamanın %7 altında. Süresi 26 Temmuz 2026'da dolan poliçe önce yenilenmeli, bu sırada teminat azaltılabilir. |
| Karamanlı, İş Yeri, artır | İş yerinin teminatı medyanın %64 altında ve bina 23 yaşında. Poliçenin süresi 9 Ağustos 2025’te dolmuş. Önce poliçe yenilenmeli, ardından ilçe riski ortalamanın üstünde olduğu için düşük teminat artırılmalı. | Bu iş yerinin teminatı medyanın %64 altında, üstelik poliçenin süresi 9 Ağustos 2025'te dolmuş. Önce yenilenmeli; katsayısı 1,06 olan Karamanlı'daki 23 yaşındaki bina için teminat da artırılmalı. |

**Denemede bulunan sorun:** Parçalar 8 ilçelikken `codex`, cümle dosyasını yazarken altı dakikadan uzun süre olay göndermedi. `config.json` içindeki 300 saniyelik sessizlik sınırında bu koşu düşerdi. Parçalar 4 ilçeye indirildi, son koşuda en uzun sessizlik 27 saniye oldu.
