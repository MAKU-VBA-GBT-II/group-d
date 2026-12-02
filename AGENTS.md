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
| ajan1-alma | `skills/ajan1-alma/SKILL.md` | Robots/kullanım kapılarını koruyarak izinli kaynaklardan Playwright ile veri toplar | "ajan1-alma ile izinli deprem kaynağını tara" |
| ajan1-isleme | `skills/ajan1-isleme/SKILL.md` | Ham gözlemleri ortak sözleşmeye göre doğrular; eksik alanı uydurmadan reddeder | "ajan1-isleme ile kayıtları doğrula" |
| ajan1-teslim | `skills/ajan1-teslim/SKILL.md` | Doğrulanmış kayıtları ortak task_result sözleşmesiyle Çekirdeğe teslim eder | "ajan1-teslim ile task_result hazırla" |
