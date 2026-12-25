---
name: ajan2-teslim
description: Hesaplanan risk ve prim analiz sonuçlarını docs/mesaj-bicimi.md standardında paketleme, tool_trace izlerini ekleme ve Ajan 3'e teslim etme becerisi.
version: 1.2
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

## Hafta 2 — Oturum bazlı teslim
Çekirdeğin verdiği göreceli `--output` ve `--red-output` yollarını kullan; ortak örnek dosyaları gerçek koşuda değiştirme. Girdi `run_id` değerini koru, `seq` değerini bir artır. `data_ref` ve `source_ref.url` oturumun göreceli dosya yollarını göstermeli; her risk/prim çiftinde `kaynak` ve `uretim_zamani` bulunmalı. Çekirdek birleşik araç izini toplar ve red durumunda hedef ajanı yeniden çalıştırır. Başarılı ve red sonrası onay örnekleri PR #63 altındaki `runs/oturum_codex_20261206T225226Z_35028379/` ve `runs/oturum_codex_20261206T225455Z_c5de6bdd/` dizinlerindedir.

## Hafta 3 - Capraz OS uyumlulugu
- JSON ciktilarini BOM icermeyen UTF-8 biciminde yaz.
- Depo icindeki dosya referanslarini goreli ve POSIX biciminde tut.
- Harici dosya referanslarinda kisisel klasor yollarini maskele.
- Maskelenmis harici referanslarin dogrudan acilabilir olmadigini dikkate al.
- Oturum kayitlarina API anahtari veya kisisel bilgi ekleme.
- Gercek arac izlerini, UTC zamanlarini ve cikis kodlarini koru.
- Ham oturum kayitlarini degistirme veya yapay kanit uretme.
- Ajan 3 teslim sozlesmesini ve red dongusunu koru.


## TR61 — entegrasyon taslağı
TR61 çıktısında 43 ilçenin tamamını, model sürümünü, bileşenleri, poliçe kimliklerini ve kaynak referanslarını Ajan 3'e ilet. Bağımsız denetim tamamlanmadan onay iddia etme.

## TR61 V3 — Fiyatsız teslim (#112)
V3 çıktısında `katsayi_referansi` alanını 43 ilçe riskiyle birlikte teslim et. `ortalama_mevcut_prim_tl`, `ortalama_onerilen_prim_tl` ve `prim_toplama_kurali` alanlarını ekleme. Özetinde poliçe fiyatı yazma. Alanlar: [TR61 V3 katsayı ve çıktı sözleşmesi](../../docs/tr61-katsayi-sozlesmesi.md).

## TR61 V3 — Öneri cümleleriyle teslim (#111)
`oneri_durumu.durum` `tamam` değilse çıktıyı Ajan 3'e teslim etme. Önce ajan2-teminat-onerisi skill'indeki `ekle` adımını bitir. Alanlar: [TR61 V3 öneri sözleşmesi](../../docs/tr61-oneri-sozlesmesi.md).
