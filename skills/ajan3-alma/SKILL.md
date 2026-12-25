---
name: ajan3-alma
description: Ajan 2 risk mesajını ortak sözleşmeye göre kabul et veya gerekçeli red döndür.
---

# Ajan 3 · Alma

1. Girdi olarak Ajan 2'nin JSON dosyasını kullan. Bağımsız prova için `data/ornek-ajan2.json` dosyasını seç.
2. Repo kökünden [işleme skill'indeki komutu](../ajan3-isleme/SKILL.md) çalıştır. Betik ortak sözleşmenin 1, 2.2 ve 3.2 bölümlerindeki mesaj, araç izi, kaynak ve risk kaydı alanlarını doğrular.
3. Karar dosyasındaki `durum` alanını oku. `red` durumunda Ajan 2'ye `gerekce` ve `sorunlu_alanlar` alanlarıyla birlikte 3.3 karar zarfını ilet.

Ajan 2 örneğindeki `task_id` metin referansı desteklenir. Mesaj ve oturum kimlikleri UUID4 olmalıdır. Tek dosya provasındaki sıra numarası pozitif tamsayı olmalıdır. Ardışık mesaj kontrolü oturum bağlamını tutan Çekirdek'e aittir.

[Ortak mesaj sözleşmesi](../../docs/mesaj-bicimi.md)

ACP koşusunda Çekirdek, aynı oturumun Ajan 1 çıktısını `--ajan1-input` ile verir.

TR61 koşusunda aynı Ajan 1 zarfını ve Ajan 2'nin kullandığı poliçe CSV'sini birlikte al. Çekirdek TR61 portföyünü `--policeler` ile verir.

TR61 V3 koşusunda poliçe CSV'sinde `prim_tutari` gerekmez, `teminat_tutari` ve `deprem_teminati` gerekir. Ajan 2 `--referans-policeler` ile çalıştıysa aynı dosyayı Ajan 3'e de ver. Mesajdaki `yuklenen_data_ref` ile verilen dosya uyuşmazsa sonuç red olur.
