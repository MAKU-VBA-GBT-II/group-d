---
name: cekirdek-arayuz
description: Zed ACP bağlantısını config.json üzerinden başlatır, üç ajanlı zinciri (Ajan 1 -> Ajan 2 -> Ajan 3) üst limitli geri gönderme döngüsüyle yürütür, arayüz ve izin isteklerini yönetir, oturum kaydı tutar.
---

# cekirdek-arayuz: Zed ACP Çekirdek Zinciri, Geri Gönderme ve Arayüz

Bu skill, EMİN SİGORTA (Grup D) çok ajanlı sisteminin **Çekirdek ve Arayüz** katmanını (Hafta 1–3) çalıştırmak ve doğrulamak için kullanılır.

## Kurallar

- Protokol yalnızca **Zed ACP** (`stdin/stdout` JSON-RPC 2.0) üzerinden çalışır.
- Kodda ve repoda **API anahtarı veya `.env` dosyası bulundurulmaz**; kullanıcı yerel ajan aboneliğini kullanır.
- Üç ajanlı zincirde (`Ajan 1 -> Ajan 2 -> Ajan 3`) her adım arasındaki JSON çıktısı `docs/mesaj-bicimi.md` sözleşmesine göre doğrulanır.
- Geri gönderme (`red` zarfı) döngüsü en fazla **2 tur** (`max_red_turu: 2`) sürer; üst sınır aşılırsa zincir çökmeden `max_retry_reached` ile durur.
- Tüm adım, araç/komut, izin ve geri gönderme izleri `runs/<oturum-id>/` ve `logs/` dizinlerine kaydedilir.

## Adımlar

1. `config.json` dosyasında `active_agent` ve `chain` (`max_red_turu`, `default_source`) ayarlarını kontrol et (`claude-code`, `mistral-vibe`, `codex`, `gemini`, `opencode`).
2. Kurulu ACP araçlarını ve gizli anahtar güvenliğini denetle:
   ```bash
   python src/acp_cekirdek.py --check
   ```
3. Üç ajanlı Zed ACP zincirini terminalden başlat (farklı ACP araçları `--agent` ile seçilebilir):
   ```bash
   python src/acp_zincir.py --source afad
   python src/acp_zincir.py --agent opencode --source afad
   ```
   *(Geri gönderme testini görmek için `--initial-ajan1 tests/fixtures/ajan1_hatali_girdi.json --max-tur 2` parametresini, çoklu araç karşılaştırması için `docs/coklu-arac-testi.md` belgesini kullan.)*
4. Dört bileşenli Streamlit web arayüzünü başlat:
   ```bash
   streamlit run src/arayuz.py
   ```
   Arayüzde (a) görev girişi + ajan seçimi, (b) canlı ajan ilerlemesi ve akış izi, (c) kullanıcı izin onay/ret ekranı ve (d) nihai rapor ile birleşik oturum günlüğü yer alır.
5. Tek ajan bağlantısı veya zarf doğrulaması gerektiğinde:
   ```bash
   python src/acp_cekirdek.py
   python src/acp_cekirdek.py --validate-message data/ornek-ajan1.json
   ```
6. Oluşan birleşik oturum kayıtlarını (`runs/<oturum-id>/oturum_birlesik.json`, `.jsonl` ve `logs/birlesik_*.json`) kontrol et.
