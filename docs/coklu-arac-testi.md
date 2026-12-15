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
