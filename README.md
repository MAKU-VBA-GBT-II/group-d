# EMÄ°N SÄ°GORTA â€” Grup D

VBA II (Veri Bilimi ve Analitik) dersi kapsamÄ±ndaki **veri ÅŸirketi simÃ¼lasyonu** Ã§alÄ±ÅŸma deposu.

## Åirket

| Alan | DeÄŸer |
|---|---|
| Åirket adÄ± | EMÄ°N SÄ°GORTA |
| SektÃ¶r | Sigorta |
| Teknoloji kararÄ± | Dil: Python Â· KÃ¼tÃ¼phaneler: pandas, numpy, matplotlib, seaborn, Faker Â· GÃ¶rselleÅŸtirme: PNG |

> Teknoloji serbesttir; karar Hafta 1'de ÅŸirketÃ§e verilip buraya yazÄ±lÄ±r.

## Ãœyeler

Kendi satÄ±rÄ±nÄ±zÄ± baÅŸlangÄ±Ã§ rolÃ¼nÃ¼zle ekleyin. Lider `PM`'dir; diÄŸer Ã¼Ã§ Ã¼ye PM'nin iÅŸe alÄ±mÄ±yla baÅŸlangÄ±Ã§ rollerine yerleÅŸtirilir. Roller GÃ¶rev 1â€“3 boyunca dÃ¶nem planÄ± Â§1.3'e gÃ¶re dÃ¶ner:

- EylÃ¼l ÃœSTÃœNKAYA â€” PM (lider) [@ustunkayaeylul72](https://github.com/ustunkayaeylul72)
- Mehmet Emin EMEK â€” BE (baÅŸlangÄ±Ã§ rolÃ¼) [@emin-emek](https://github.com/emin-emek)
- GÃ¼lbahar VAROL â€” FE (baÅŸlangÄ±Ã§ rolÃ¼) [@gulbaharvarol03-lang](https://github.com/gulbaharvarol03-lang)
- AyÅŸe AYDIN â€” DQ (baÅŸlangÄ±Ã§ rolÃ¼, veri analisti ve kalite) [@ays4ydn](https://github.com/ays4ydn)
- Ebru GÃ–NÃœL â€” Junior Veri Analisti [@ebruug-nl](https://github.com/ebruug-nl)
- Fatma Nisa ARSLAN â€” Junior Veri Analisti [@nisaar-ln](https://github.com/nisaar-ln)

## KlasÃ¶r YapÄ±sÄ±

| Yol | AmaÃ§ |
|---|---|
| `src/` | Kod: simÃ¼lasyon, analiz ve gÃ¶rselleÅŸtirme betikleri |
| `data/` | Ãœretilen veri dosyalarÄ± (`.csv`, `.json`) |
| `visuals/` | DÄ±ÅŸa aktarÄ±lmÄ±ÅŸ grafikler (`.png`) |
| `docs/` | `veri-sozlugu-g1.md`, `analiz-g1.md`, `requirements.md` |
| `tests/` | `test-cases.md`, `test-log.md`, `test_veri_kalitesi.py` |
| `reports/` | HaftalÄ±k sprint raporlarÄ± (`report-wXX.md`) |
| `skills/` | Ajan becerileri ve talimat paketleri (`SKILL.md`) |
| `exchange/` | GÃ¶rev 3 veri deÄŸiÅŸimi (`output.csv`) |

## HÄ±zlÄ± BaÅŸlangÄ±Ã§ & Ã‡alÄ±ÅŸtÄ±rma TalimatlarÄ±

### 1. Sentetik Veri Ãœretimi (BE)
```bash
python src/veri-uret.py
```
*`docs/veri-sozlugu-g1.md` ÅŸemasÄ±na uygun 200 satÄ±rlÄ±k sigorta talep ve Ã¶deme veri kÃ¼mesini (`data/talepler-odemeler.csv`) Ã¼retir.*

### 2. Veri Analizi ve Metrik Hesaplama (DQ)
```bash
python src/analiz.py
```
*TÃ¼m temel metrikleri, 36 aylÄ±k ve 12 Ã§eyreklik zaman serisi trendini ve branÅŸ kÄ±rÄ±lÄ±mlarÄ±nÄ± hesaplar; bulgularÄ± konsola ve rapora dÃ¶ker.*

### 3. Veri GÃ¶rselleÅŸtirme ve Grafik Ãœretimi (FE)
```bash
python src/gorsellestir.py
```
*Zaman serisi (`visuals/ceyreklik-trend.png`) ve branÅŸ kÄ±rÄ±lÄ±mÄ± (`visuals/talep-turu-kirilimi.png`) grafiklerini 300 DPI yÃ¼ksek Ã§Ã¶zÃ¼nÃ¼rlÃ¼kte Ã¼retir.*

### 4. Otomatik Veri Kalitesi Testlerini KoÅŸma (DQ)
```bash
python tests/test_veri_kalitesi.py
```
*`tests/test-cases.md` dosyasÄ±nda tanÄ±mlanan 7 veri kalitesi senaryosunu programatik olarak sÄ±nar ve CI uyumunu doÄŸrular.*

### 5. Ã‡ekirdek ve ArayÃ¼z â€” Zed ACP BaÄŸlantÄ±sÄ± (Ä°nÅŸa HaftasÄ± 1)
```bash
# Kurulum ve gizli anahtar denetimi:
python src/acp_cekirdek.py --check

# Ayar dosyasÄ±ndan (config.json) seÃ§ilen Zed ACP aracÄ±yla oturum baÅŸlatma:
python src/acp_cekirdek.py

# Ã‡ekirdek birim ve protokol testlerini Ã§alÄ±ÅŸtÄ±rma:
python tests/test_acp_cekirdek.py
```
*`config.json` iÃ§inden seÃ§ilen Zed ACP aracÄ±nÄ± (`claude-code`, `mistral-vibe`, `codex`, `gemini`, `opencode`) alt sÃ¼reÃ§ olarak Ã§alÄ±ÅŸtÄ±rÄ±r, izin isteklerini terminalde yÃ¶netir ve izleri `logs/` klasÃ¶rÃ¼ne yazar. Codex ACP oturumuna, yalnÄ±zca depo iÃ§indeki izinli metin dosyalarÄ±nÄ± okuyabilen ve yazma iÅŸlemi sunmayan MCP aracÄ± ACP baÄŸlantÄ±sÄ± Ã¼zerinden verilir; kapsam ve yol denetimi `src/acp_readonly_mcp.py` iÃ§inde yapÄ±lÄ±r. Kodda/repoda API anahtarÄ± veya `.env` bulunmaz.*

