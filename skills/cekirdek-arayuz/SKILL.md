---
name: cekirdek-arayuz
description: Zed ACP bağlantısını config.json üzerinden başlatır, izin isteklerini yönetir, oturum kaydı tutar ve ortak mesaj biçimini doğrular.
---

# cekirdek-arayuz: Zed ACP Çekirdek Bağlantısı ve Oturum Kaydı

Bu skill, EMİN SİGORTA (Grup D) çok ajanlı sisteminin **Çekirdek ve Arayüz** katmanını çalıştırmak ve doğrulamak için kullanılır.

## Kurallar

- Protokol yalnızca **Zed ACP** (`stdin/stdout` JSON-RPC 2.0) üzerinden çalışır.
- Kodda ve repoda **API anahtarı veya `.env` dosyası bulundurulmaz**; kullanıcı yerel ajan aboneliğini kullanır.
- Çalıştırılan her araç ve verilen izin kararı `logs/` dizinine zaman damgasıyla kaydedilir.

- Codex ACP oturumlarında çekirdek, MCP aracını ACP bağlantısı üzerinden sunar; `src/acp_readonly_mcp.py` yalnızca depo kökü altındaki izinli metin dosyalarını okur ve yazma işlemi sağlamaz.

## Adımlar

1. `config.json` dosyasında `active_agent` değerini kontrol et (`claude-code`, `mistral-vibe`, `codex`, `gemini`, `opencode`).
2. Kurulu ACP araçlarını ve gizli anahtar güvenliğini denetle:
   ```bash
   python src/acp_cekirdek.py --check
   ```
3. Tek ajan ile gerçek Zed ACP oturumunu başlat, izin isteklerini onayla ve canlı çıktıyı izle:
   ```bash
   python src/acp_cekirdek.py
   ```
4. Ajanlar arası mesaj zarfını ve içerik sözleşmesini `docs/mesaj-bicimi.md` kurallarına göre doğrula:
   ```bash
   python src/acp_cekirdek.py --validate-message data/ornek-ajan1.json
   python src/acp_cekirdek.py --validate-message data/ornek-ajan2.json
   ```
5. Oluşan oturum kaydını (`logs/oturum_*.json` ve `.jsonl`) kontrol et.
