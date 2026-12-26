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

## TR61 V3 — Katsayı ve teminat kararı denetimi (#110, #112)

```bash
python src/ajan3_denetim.py --input <ajan2.json> --ajan1-input <ajan1.json> --policeler <policeler.csv> --decision <karar.json> --report <rapor.md>
```

- Risk puanı yalnızca sekiz deprem ve fay bileşeni ile nüfustan gelir. Bina yaşı ve poliçe türü katsayıya girmez. Kalan 85 puanlık ağırlık 100'e tamamlanır.
- Katsayı, ilçe riskinin 43 ilçenin ortalama riskine oranıdır. Tek ilçe seçildiğinde de ortalama 43 ilçeden alınır. Ortalama 1 değilse veya çıktıda TL fiyat varsa red ver.
- `artır`, `koru`, `azalt` kararını [teminat kararı kuralına](../../docs/tr61-teminat-karari.md) göre ham CSV'den yeniden hesapla. Trafik poliçesine karar verilmişse veya DASK'ta `azalt` varsa red ver.
- Kararların tamamı aynı yöndeyse sonuç onay olabilir, raporda uyarı görünür.
- Öneri cümlelerindeki sayı, tarih, karşılaştırma ve karar yönünü ham veriyle karşılaştır (#111). Süresi dolmuş poliçede yenileme önce önerilmeli, yalnızca ilçe adı değişen cümle tekrar etmemeli. `oneri_durumu.durum` `tamam` değilse red ver.
- Cümleleri kendin düzeltme. Red zarfındaki alan yolu ve gerekçeyle Ajan 2'ye geri gönder.
