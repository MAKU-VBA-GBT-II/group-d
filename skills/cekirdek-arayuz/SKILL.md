---
name: cekirdek-arayuz
description: Zed ACP baÄŸlantÄ±sÄ±nÄ± config.json Ã¼zerinden baÅŸlatÄ±r, izin isteklerini yÃ¶netir, oturum kaydÄ± tutar ve ortak mesaj biÃ§imini doÄŸrular.
---

# cekirdek-arayuz: Zed ACP Ã‡ekirdek BaÄŸlantÄ±sÄ± ve Oturum KaydÄ±

Bu skill, EMÄ°N SÄ°GORTA (Grup D) Ã§ok ajanlÄ± sisteminin **Ã‡ekirdek ve ArayÃ¼z** katmanÄ±nÄ± Ã§alÄ±ÅŸtÄ±rmak ve doÄŸrulamak iÃ§in kullanÄ±lÄ±r.

## Kurallar

- Protokol yalnÄ±zca **Zed ACP** (`stdin/stdout` JSON-RPC 2.0) Ã¼zerinden Ã§alÄ±ÅŸÄ±r.
- Kodda ve repoda **API anahtarÄ± veya `.env` dosyasÄ± bulundurulmaz**; kullanÄ±cÄ± yerel ajan aboneliÄŸini kullanÄ±r.
- Ã‡alÄ±ÅŸtÄ±rÄ±lan her araÃ§ ve verilen izin kararÄ± `logs/` dizinine zaman damgasÄ±yla kaydedilir.
- Codex ACP oturumlarÄ±nda Ã§ekirdek, MCP aracÄ±nÄ± ACP baÄŸlantÄ±sÄ± Ã¼zerinden sunar; `src/acp_readonly_mcp.py` yalnÄ±zca depo kÃ¶kÃ¼ altÄ±ndaki izinli metin dosyalarÄ±nÄ± okur ve yazma iÅŸlemi saÄŸlamaz.

## AdÄ±mlar

1. `config.json` dosyasÄ±nda `active_agent` deÄŸerini kontrol et (`claude-code`, `mistral-vibe`, `codex`, `gemini`, `opencode`).
2. Kurulu ACP araÃ§larÄ±nÄ± ve gizli anahtar gÃ¼venliÄŸini denetle:
   ```bash
   python src/acp_cekirdek.py --check
   ```
3. Tek ajan ile gerÃ§ek Zed ACP oturumunu baÅŸlat, izin isteklerini onayla ve canlÄ± Ã§Ä±ktÄ±yÄ± izle:
   ```bash
   python src/acp_cekirdek.py
   ```
4. Ajanlar arasÄ± mesaj zarfÄ±nÄ± ve iÃ§erik sÃ¶zleÅŸmesini `docs/mesaj-bicimi.md` kurallarÄ±na gÃ¶re doÄŸrula:
   ```bash
   python src/acp_cekirdek.py --validate-message data/ornek-ajan1.json
   python src/acp_cekirdek.py --validate-message data/ornek-ajan2.json
   ```
5. OluÅŸan oturum kaydÄ±nÄ± (`logs/oturum_*.json` ve `.jsonl`) kontrol et.

