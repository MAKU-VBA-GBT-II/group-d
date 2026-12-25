# AGENTS.md — Emin Sigorta (Grup D) skill envanteri

Bu repodaki skill'ler ve ne işe yaradıkları. Ajan araçları bu dosyayı otomatik okur.

| Skill | Konum | Ne yapar | Nasıl kullanılır |
|---|---|---|---|
| pm-rapor | `skills/pm-rapor/SKILL.md` | Haftalık sprint raporunu Issue/commit izlerinden hazırlar | "pm-rapor ile Hafta N raporunu yaz" |
| be-veri | `skills/be-veri/SKILL.md` | Sigorta talep/ödeme ve portföy poliçe simülasyon verisini üretir | "be-veri ile poliçe ve simülasyon verisini üret" |
| dq-analiz | `skills/dq-analiz/SKILL.md` | Metrik hesabı, kırılımlar ve analiz raporu (docs/analiz-g1.md) | "dq-analiz ile veriyi analiz et ve raporu yaz" |
| fe-gorsel | `skills/fe-gorsel/SKILL.md` | Zaman serisi ve branş kırılımı grafikleri (visuals/) | "fe-gorsel ile grafikleri üret" |
| dq-test | `skills/dq-test/SKILL.md` | Veri kalitesi test senaryoları ve otomatik testi (tests/) | "dq-test ile testleri çalıştır ve logla" |
| cekirdek-arayuz | `skills/cekirdek-arayuz/SKILL.md` | config.json üzerinden Zed ACP aracını ve 3 ajanlı zinciri (`src/acp_zincir.py`) başlatır, web arayüzünü (`src/arayuz.py`) sunar, izinleri yönetir ve `runs/` ile `logs/` kayıtlarını tutar | "cekirdek-arayuz ile 3 ajanlı ACP zincirini veya web arayüzünü başlat" |
| ajan1-alma | `skills/ajan1-alma/SKILL.md` | TR61 (Burdur, Isparta, Antalya) tarihsel deprem arşivi (Kandilli + AFAD), GEM/EMME diri fay segmentleri ve EFEHR ESHM20 PGA/Ss/S1 sismik tehlike verilerini toplar | "ajan1-alma ile TR61 deprem ve tehlike verilerini topla" |
| ajan1-isleme | `skills/ajan1-isleme/SKILL.md` | Ham gözlemleri 43 resmi TR61 ilçesine normalleştirir, fay mesafesi/PGA tehlike özetini hesaplar ve eksik alanı uydurmadan reddeder | "ajan1-isleme ile TR61 kayıtlarını doğrula" |
| ajan1-teslim | `skills/ajan1-teslim/SKILL.md` | Doğrulanmış TR61 deprem kayıtlarını ve 43 ilçe tehlike özetini ortak task_result sözleşmesi, tool_trace ve source_ref ile Çekirdeğe teslim eder | "ajan1-teslim ile TR61 task_result hazırla" |
| ajan2-alma | `skills/ajan2-alma/SKILL.md` | Ajan 1 girdisini doğrular, hatalı veya bayat veriyi gerekçeli red zarfıyla döndürür | "ajan2-alma ile girdiyi doğrula" |
| ajan2-isleme | `skills/ajan2-isleme/SKILL.md` | Uygun afet kayıtlarını poliçelerle eşler, risk ve prim katsayısı hesaplar | "ajan2-isleme ile risk analizi yap" |
| ajan2-teminat-onerisi | `skills/ajan2-teminat-onerisi/SKILL.md` | TR61 V3'te her ilçe ve poliçe için veriye dayanan teminat önerisi cümlelerini yazar | "ajan2-teminat-onerisi ile öneri cümlelerini yaz" |
| ajan2-teslim | `skills/ajan2-teslim/SKILL.md` | Ajan 3 için sözleşmeye uygun JSON ve araç izlerini hazırlar | "ajan2-teslim ile sonucu kaydet" |
| ajan3-alma | `skills/ajan3-alma/SKILL.md` | Ajan 2 risk mesajını ortak sözleşmeye göre doğrular | "ajan3-alma ile Ajan 2 çıktısını kabul et" |
| ajan3-isleme | `skills/ajan3-isleme/SKILL.md` | Risk ve prim sınırlarını, kaynak ve güncelliği denetler | "ajan3-isleme ile onay ve red senaryolarını çalıştır" |
| ajan3-teslim | `skills/ajan3-teslim/SKILL.md` | Karar zarfını, onay raporunu ve araç izini teslim eder | "ajan3-teslim ile denetim kanıtlarını hazırla" |
