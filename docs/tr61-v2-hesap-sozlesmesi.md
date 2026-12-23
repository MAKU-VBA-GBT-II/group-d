# TR61 v2 hesap sözleşmesi — uygulama taslağı (#89)

Model: tr61-v2-taslak. Eğitim amaçlı göreli maruziyet/risk endeksi; aktüeryal fiyat teklifi değildir.

## Nüfus
TÜİK ADNKS 2025, 31.12.2025, toplam ilçe nüfusu (merkez ve belde/köy dahil).
Kaynak: https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1
Hedef dosya: data/tr61-nufus-2025.csv; il_anahtari, ilce_anahtari, deger, referans_yili, kaynak_url.
Dosya henüz temin edilmedi. Tam 43 benzersiz ilçe, pozitif tam sayı nüfus, 2025 yılı ve kaynak zorunlu; eksik/tekrarlı/yanlış kayıt red. Alt kapsamda da normalizasyon tam 43 ilçe üzerinden sabitlenir.
N = log1p(ilçe nüfusu) / log1p(43 ilçenin maksimum nüfusu).
Eski 10 bileşenin ağırlıkları 0.9 ile çarpılır; nüfus ağırlığı 10 puan. Risk = round(max(20,min(95,0.9 * eski ağırlıklı HAM toplam + 10*N)),1). Eski yuvarlanmış veya kırpılmış risk kullanılmaz.
Katsayı = round(1 + risk * 0.0085,2).
nufus: deger, referans_yili, kaynak_url, normalize_deger (yuvarlanmamış), agirlik (10), risk_katkisi (10*N, yuvarlanmamış). Nüfus tehlike değil maruziyet göstergesidir; ağırlık uzman kalibrasyonu değildir.

## Branşlar
branslar.dask ve branslar.konut: police_sayisi, ortalama_mevcut_prim_tl, ortalama_onerilen_prim_tl, police_onerisi.
Tam eşleşen DASK/Konut türleri gruplanır. Ortalama = sum(prim_tutari)/sayı; mevcut round(ortalama,2), önerilen round(ortalama*katsayı,2). Boş grup: sayı 0, diğer üç alan null. Ekranda veri yok.
Öneriler ilçe riskine göre:
DASK <40: DASK poliçesinin geçerliliği ve beyan bilgileri kontrol edilsin.
DASK 40–64.9: DASK beyan bilgileri ve güncel teminat limiti gözden geçirilsin.
DASK >=65: DASK geçerliliği ve bina dayanımı öncelikli incelensin.
Konut <40: Konut poliçesinin mevcut teminatları düzenli gözden geçirilsin.
Konut 40–64.9: Konut poliçesinde deprem ek teminatı ve limitler gözden geçirilsin.
Konut >=65: Konut deprem ek teminatı, limitler ve bina dayanımı öncelikli incelensin.
DASK zorunlu sigortasının yerine konut poliçesi önerilmez; gerçek fiyat veya kapsam garantisi verilmez.
Eski karma alanlar korunur. Ajan 3 bağımsız CSV ve ham arşiv üzerinden hesaplar; sayısal risk/prim alanları yuvarlama sonrası eşit, bileşen ve nüfus katkısı abs_tol=1e-8, rel_tol=0. Eski v1 kayıtları ayrı okunur.
## Durum
Resmi 43 ilçe dosyası, uygulama, örnek gerçek ilçe çıktısı, testler ve canlı ACP henüz tamamlanmadı. Bu belge entegrasyon hazırlığıdır.
