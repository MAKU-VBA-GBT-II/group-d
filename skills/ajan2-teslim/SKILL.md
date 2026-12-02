---
name: ajan2-teslim
description: Hesaplanan risk ve prim analiz sonuçlarını docs/mesaj-bicimi.md standardında paketleme, tool_trace izlerini ekleme ve Ajan 3'e teslim etme becerisi.
version: 1.0
---

# Ajan 2: Çıktı Paketleme ve Teslim Becerisi (Skill)

**Sorumlu:** Gülbahar VAROL (Ajan 2 — Veri İşleme ve Eşleme)  
**Araç / Çalışma Ortamı:** Python / ACP uyumlu ajanlarla kullanılabilir  

## Amaç
Hesaplama çıktısını Ajan 3'ün (Denetim ve Nihai Rapor) doğrudan doğrulayabileceği biçimde zarflamak ve diske (`data/ornek-ajan2.json`) kaydetmektir.

## Teslim Standartları
1. **Zarf Alanları:**
   * `source_agent`: "ajan2"
   * `target_agent`: "ajan3"
   * `msg_type`: "task_result"
   * `seq`: Bir önceki adımdan 1 fazla
2. **Yük Alanları:**
   * `output.records`: Hesaplanan bölge sayısı (örn: 5)
   * `output.bolge_riskleri`: Her biri `il_anahtari`, `ilce`, `police_turu`, `risk_skoru`, `prim_katsayisi`, `kaynak` ve `uretim_zamani` içeren nesneler dizisi.
3. **Zorunlu Araç İzi (`tool_trace`):**
   * Çalıştırılan pandas ve python adımları, başlangıç-bitiş zaman damgaları ve çıkış kodları (0) ile eksiksiz olarak pakete gömülür.

Red çıktısı Bölüm 3.3 uyarınca üst seviyede yalnızca durum, hedef_ajan, gerekce ve sorunlu_alanlar alanlarını içerir. Kullanılmayan ajan araçları çalıştırılmış gibi kaydedilmez.
