---
name: ajan1-alma
description: AFAD, Kandilli, GeoNet ve MGM kaynaklarından izinli ve güncel afet verisini Playwright ile toplar; her kaydın kaynak ve üretim zamanını korur.
---

# Ajan 1 — Web Verisi Alma

Bu skill, resmi AFAD, Kandilli Rasathanesi, GeoNet ve MGM web sayfalarından kamuya açık, görev kapsamındaki verileri toplar. Deprem gözlemleri ile meteorolojik uyarıları ayrı veri akışları olarak ele al. Ortak mesaj sözleşmesinin Bölüm 3.1'inde zorunlu olay olguları ile kaynakta bulunursa taşınacak isteğe bağlı coğrafi alanlar ayrıdır. Meteorolojik uyarıları deprem kayıtlarına dönüştürme veya bu sözleşme üzerinden teslim etme; ayrı tut ve çekirdekten uygun şema/iş akışı talep et.

## Kaynak ve erişim kuralları

- Deprem gözlemleri için görevde belirtilen AFAD/Kandilli/GeoNet sayfasını, meteorolojik uyarılar için MGM sayfasını kullan; veri türlerini karıştırma. GeoNet'in Yeni Zelanda kapsamını ve CC BY 3.0 NZ atfını koru. Kaynak kurum ve tam sayfa URL'sini kaydet.
- Sayfa JavaScript ile oluşturuluyorsa içeriği tarayıcıda tamamlanmış biçimde almak için Playwright kullan. Sayfa hazır olana kadar uygun DOM durumunu bekle; yüklenmemiş tabloyu boş veri sayma.
- Her kaynağa erişmeden önce ilgili `robots.txt` dosyasını ve kullanım koşullarını kontrol et. Yasaklı yolları tarama; koşullar otomatik toplamaya izin vermiyorsa dur ve çekirdekten yönlendirme iste.
- İstekleri aralıklı ve düşük hızda gönder. Aynı sayfayı sık yenileme; sunucunun `Retry-After` talimatına uy, hata veya hız sınırında bekle. Erişim kısıtlamalarını aşmaya çalışma.
- Kişisel veri toplama, çıkartma veya kaydetme. Yalnızca olay/gözlem, coğrafi ve teknik alanları al.

## Alma adımları

1. Görevdeki kaynakları, istenen zaman aralığını ve gözlem türünü belirle. Yalnızca izinli resmi kaynaklarda çalış.
2. Her kaynak için erişim kurallarını kontrol et ve Playwright ile sayfanın güncel verisini al.
3. Gözlem zamanını, koordinatları/konumu, ölçüm değerini ve kaynağın sunduğu gerekli alanları birlikte çıkar. Her sayısal değeri kendi kayıt satırıyla ve geldiği URL/kaynakla ilişkilendir; kaynak bilgisini sonradan toplu biçimde tahmin etme.
4. Her deprem kaydına `kaynak` (`afad`, `kandilli` veya `geonet`) ve UTC `uretim_zamani` ekle. Kaynağın vermediği isteğe bağlı coğrafi alanları `null` bırak; `eksik_alanlar` listesinde belirt. Koordinattan il/ilçe tahmin etme. Meteorolojik uyarıları deprem kayıt şemasına yazma.
5. Her kaynak isteğinde tam sayfa URL'sini ve UTC çekim zamanını kaydet. Ortak sözleşmedeki `source_ref` tek `url` ve `fetched_at` çifti taşıdığı için farklı kaynak URL'lerini tek alana sıkıştırma; her kaynak için ayrı, o kaynaktan gelen kayıtları içeren `task_result` üret. Aynı URL'den birden çok kayıt alınmışsa bu kayıtlar tek kaynak referansını paylaşabilir.
6. Ham alanları değiştirmeden önce kaynağın anlamını koru; normalize etme ve alan eşleme `ajan1-isleme` skill'inin işidir.
7. Hiçbir araç çağrısını izsiz bırakma: kullanılan her araç için `tool_trace` kaydı hazırla.

## Eksik veya eski veri

- `buyukluk`, `tarih_saat`, `konum`, `kaynak` veya `uretim_zamani` eksik/geçersizse kaydı reddet. Eksik isteğe bağlı alanları 0/boş metinle doldurma; `null` ve `eksik_alanlar` ile koru.
- Görevde verilen zaman aralığının dışında kalan veya güncelliği doğrulanamayan veriyi reddet. Aralık belirtilmemişse son 14 günden eski gözlemleri eski say ve teslimata alma.
- Sayfa boş, eski, tutarsız ya da erişilemezse bunu başarılı toplama gibi bildirme. Uygun durumda `partial` veya `failed` sonucu ve açık hata/eksik alan bilgisiyle çekirdeğe dön.

## Araç izi

`payload.tool_trace` boş olamaz. Playwright dâhil her araç kullanımı için şu alanları doldur:

- `tool`: araç adı (ör. `playwright`)
- `command`: yapılan işlem (URL gezinmesi, bekleme veya veri çıkarma adımı)
- `started_at`, `finished_at`: UTC ISO 8601 zamanları
- `exit_code`: başarılı işlemde `0`, başarısız işlemde uygun sıfır dışı değer

## Çıktı

Ham gözlemleri `ajan1-isleme` skill'ine aktar. Çekirdeğe gönderilecek teslim mesajı için `ajan1-teslim` skill'ini kullan; mesaj biçimi `docs/mesaj-bicimi.md` ile uyumlu olmalıdır.
