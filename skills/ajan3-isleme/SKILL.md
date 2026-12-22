---
name: ajan3-isleme
description: Bölge risklerini, prim katsayılarını ve verinin güncelliğini Python ile denetle.
---

# Ajan 3 · İşleme

Repo kökünden Python 3.10+ ile çalıştır. Her çalıştırma için yeni karar ve rapor yolu seç.

```bash
python src/ajan3_denetim.py --input data/ornek-ajan2.json --decision logs/prova-ajan3/onay.json --report reports/prova-ajan3/yonetici.md
python src/ajan3_denetim.py --input tests/fixtures/ajan3_hatali_girdi.json --decision logs/prova-ajan3/red.json --report reports/prova-ajan3/red-raporu.md
python -m unittest discover -s tests -p test_ajan3.py -v
```

- Risk skoru 0–100 aralığında, prim katsayısı pozitif ve her ikisi de sonlu sayı olmalıdır.
- Kayıt sayısı risk listesinin uzunluğuyla eşleşmelidir. Her kayıtta kaynak kimlikleri ve geçerli UTC üretim zamanı bulunmalıdır.
- Üretim zamanı gerçek UTC denetim zamanına göre en fazla 14 gün önce olmalıdır. Gelecek tarih red nedenidir.
- Çıkış kodu `0` onayı, `1` gerekçeli reddi gösterir. Komut ve dosya hatalarında süreç çıktısını incele.

[Ortak mesaj sözleşmesi](../../docs/mesaj-bicimi.md)

ACP koşusunda `--ajan1-input` ile gelen kayıtlarda her kaynak kimliğini ve ilini eşleştir. Prim katsayısını `1 + risk_skoru × 0.0085` ile iki aşamalı yuvarlama toleransı içinde karşılaştır.

TR61 modelinde `--ajan1-input` ve `--policeler` zorunludur. İlçe riskini, katsayıyı ve TL primleri [TR61 risk modeli](../../docs/tr61-risk-modeli.md) uyarınca bağımsız hesapla. Olaylar tarihsel olabilir. Arşiv çekimi, tehlike katmanı ve analiz üretim zamanı güncel olmalıdır.
