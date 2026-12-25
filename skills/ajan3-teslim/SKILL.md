---
name: ajan3-teslim
description: Karar zarfını, onaylanan yönetici raporunu ve gerçek çalıştırma kayıtlarını teslim et.
---

# Ajan 3 · Teslim

- Onayda `hedef_ajan: null` ve `sorunlu_alanlar: []` içeren karar zarfını yönetici raporuyla birlikte sakla.
- Redde `hedef_ajan: ajan2` olan karar zarfını sakla. Gerekçede ve sorunlu alan listesinde düzeltilecek alanların yollarını kontrol et. Red için yönetici raporu beklenmez.
- Python komutlarını çalıştırırken başlangıç ve bitiş UTC zamanını, gerçek çıkış kodunu, standart çıktıyı ve standart hata çıktısını kaydet. Girdideki Ajan 2 araç izini Ajan 3'ün çalıştırma kaydı olarak kullanma.
- Duyuru 11 kanıtına kodu, üç skill'i, onay ve red zarflarını, yönetici raporunu ve otomatik test kaydını ekle.

[Ortak mesaj sözleşmesi](../../docs/mesaj-bicimi.md)

Ajan 3 red verirse Çekirdek gerekçeyi Ajan 2’ye aktarır. Yeniden analizden sonra Ajan 3 yeni karar ve varsa rapor üretir. Her iki denetimi aynı ACP oturumunda kaydet.

TR61 onay raporunda ilçe kapsamı, risk, katsayı, mevcut ve önerilen ortalama TL primleri ile teminat inceleme önerisi yer alır. Poliçe kimliklerini yönetici raporuna yazma.

TR61 V3 onayında karar zarfına `yonetici_ozeti` ve `one_cikan_sayilar` alanlarını betik yazar. Özeti elle değiştirme veya yeniden yazma. PDF raporu bu alanı ilk sayfada kullanır (#113).
