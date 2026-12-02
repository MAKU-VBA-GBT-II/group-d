# AGENTS.md — Emin Sigorta (Grup D) skill envanteri

Bu repodaki skill'ler ve ne işe yaradıkları. Ajan araçları bu dosyayı otomatik okur.

| Skill | Konum | Ne yapar | Nasıl kullanılır |
|---|---|---|---|
| pm-rapor | `skills/pm-rapor/SKILL.md` | Haftalık sprint raporunu Issue/commit izlerinden hazırlar | "pm-rapor ile Hafta N raporunu yaz" |
| be-veri | `skills/be-veri/SKILL.md` | Sigorta talep/ödeme ve portföy poliçe simülasyon verisini üretir | "be-veri ile poliçe ve simülasyon verisini üret" |
| dq-analiz | `skills/dq-analiz/SKILL.md` | Metrik hesabı, kırılımlar ve analiz raporu (docs/analiz-g1.md) | "dq-analiz ile veriyi analiz et ve raporu yaz" |
| fe-gorsel | `skills/fe-gorsel/SKILL.md` | Zaman serisi ve branş kırılımı grafikleri (visuals/) | "fe-gorsel ile grafikleri üret" |
| dq-test | `skills/dq-test/SKILL.md` | Veri kalitesi test senaryoları ve otomatik testi (tests/) | "dq-test ile testleri çalıştır ve logla" |
| cekirdek-arayuz | `skills/cekirdek-arayuz/SKILL.md` | config.json üzerinden Zed ACP aracını başlatır, izinleri yönetir ve `logs/` oturum kaydı tutar | "cekirdek-arayuz ile ACP oturumunu başlat ve test et" |
| ajan2-alma | `skills/ajan2-alma/SKILL.md` | Ajan 1 girdisini doğrular, hatalı veya bayat veriyi gerekçeli red zarfıyla döndürür | "ajan2-alma ile girdiyi doğrula" |
| ajan2-isleme | `skills/ajan2-isleme/SKILL.md` | Uygun afet kayıtlarını poliçelerle eşler, risk ve prim katsayısı hesaplar | "ajan2-isleme ile risk analizi yap" |
| ajan2-teslim | `skills/ajan2-teslim/SKILL.md` | Ajan 3 için sözleşmeye uygun JSON ve araç izlerini hazırlar | "ajan2-teslim ile sonucu kaydet" |
