"""TR61 v1 ve v2 hesap sözleşmesinin bağımsız denetimi."""
from collections import defaultdict
from datetime import datetime, timedelta
import math
import csv
from pathlib import Path

if __package__:
    from .simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret
else:
    from simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret


MODEL = "tr61-v1-taslak"
BRANSLAR = {"Konut": 0.8, "İş Yeri": 1, "DASK": 1, "Kasko": 0.3, "Trafik": 0}
ILCELER = {(il_anahtari_uret(il), il_anahtari_uret(ilce))
          for il, ilceler in TR61_IL_ILCE_REHBERI.items() for ilce in ilceler}


MODEL_V2 = "tr61-v2-taslak"
NUFUS_REF = "data/tr61-nufus-2025.csv"
KAYNAK = "https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1"
ONERILER = {'DASK': ('DASK poliçesinin geçerliliği ve beyan bilgileri kontrol edilsin.',
          'DASK beyan bilgileri ve güncel teminat limiti gözden geçirilsin.',
          'DASK geçerliliği ve bina dayanımı öncelikli incelensin.'),
 'Konut': ('Konut poliçesinin mevcut teminatları düzenli gözden geçirilsin.',
           'Konut poliçesinde deprem ek teminatı ve limitler gözden geçirilsin.',
           'Konut deprem ek teminatı, limitler ve bina dayanımı öncelikli incelensin.')}


def nufus_oku():
    tablo = {}
    with (Path(__file__).resolve().parents[1] / NUFUS_REF).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, strict=True)
        if next(reader, []) != ["il_anahtari", "ilce_anahtari", "deger", "referans_yili", "kaynak_url"]:
            raise ValueError("Nüfus başlıkları hatalı")
        for il, ilce, adet, yil, kaynak in reader:
            if ((il, ilce) in tablo or yil != "2025" or kaynak != KAYNAK
                    or not adet.isascii() or not adet.isdigit() or int(adet) <= 0):
                raise ValueError("Nüfus kaydı hatalı")
            tablo[il, ilce] = int(adet)
    if set(tablo) != ILCELER:
        raise ValueError("Nüfus kapsamı hatalı")
    return tablo


def v2_prim_ortalamasi(primler):
    """CSV sıralı toplama, V2 denetiminde sürüme bağlı sum farkını önler."""
    toplam = 0.0
    for tutar in primler:
        toplam += tutar
    return toplam / len(primler) if primler else 0.0


def telafili_prim_ortalamasi(primler):
    """Python 3.12+ yerleşik sum ile üretilmiş eski V2 kayıtları için, her sürümde aynı sonuç."""
    return math.fsum(primler) / len(primler) if primler else 0.0


V2_PRIM_KURALLARI = {"csv-sirali": v2_prim_ortalamasi, "telafili": telafili_prim_ortalamasi}


def v2_prim_kurallari(cikti):
    """Beyan edilen tek kuralı, kural alanı olmayan eski kayıtta bilinen iki kuralı döndür."""
    if "prim_toplama_kurali" not in cikti:
        return list(V2_PRIM_KURALLARI.values())
    if cikti["prim_toplama_kurali"] != "csv-sirali":
        raise ValueError("Prim toplama kuralı csv-sirali olmalı")
    return [v2_prim_ortalamasi]


def brans_hesabi(policeler, risk, katsayi, prim_ortalamasi):
    sonuc = {}
    for ad, oneriler in ONERILER.items():
        primler = [sayisal(p["prim_tutari"]) for p in policeler if p["police_turu"] == ad]
        prim = prim_ortalamasi(primler)
        if not math.isfinite(prim * katsayi):
            raise ValueError("Branş primi sonlu olmalı")
        sonuc[ad.lower()] = {
            "police_sayisi": len(primler),
            "ortalama_mevcut_prim_tl": round(prim, 2) if primler else None,
            "ortalama_onerilen_prim_tl": round(prim * katsayi, 2) if primler else None,
            "police_onerisi": oneriler[int(risk >= 40) + int(risk >= 65)] if primler else None,
        }
    return sonuc


def alan_esit(gelen, beklenen, alan):
    if isinstance(beklenen, dict):
        return (isinstance(gelen, dict) and gelen.keys() == beklenen.keys()
                and all(alan_esit(gelen[k], v, k) for k, v in beklenen.items()))
    if alan in ("normalize_deger", "risk_katkisi"):
        return type(gelen) in (int, float) and math.isclose(gelen, beklenen, rel_tol=0, abs_tol=1e-8)
    if type(beklenen) in (int, float):
        return type(gelen) in (int, float) and gelen == beklenen
    return gelen == beklenen


def utc(deger):
    if not isinstance(deger, str) or not deger.endswith("Z"):
        raise ValueError("UTC zaman damgası gerekli")
    return datetime.fromisoformat(deger[:-1] + "+00:00")


def taze(deger, simdi, alan):
    if not simdi - timedelta(days=14) <= utc(deger) <= simdi:
        raise ValueError(f"{alan} güncel olmalı")


def sayisal(deger, alt=0):
    if isinstance(deger, bool):
        raise ValueError("Sayısal alan geçersiz")
    deger = float(deger)
    if not math.isfinite(deger) or deger < alt:
        raise ValueError("Sayısal alan sınır dışında")
    return deger


def sinirla(deger):
    return min(1.0, max(0.0, deger))


def ortalama(liste):
    return sum(liste) / len(liste) if liste else 0


def tehlike_bilesenleri(tehlike, olaylar):
    """Özeti ham olaylarla doğrula, sekiz deprem ve fay bileşenini 0–1 aralığında döndür."""
    buyuklukler = [sayisal(o["buyukluk"], -2) for o in olaylar]
    derinlikler = [sayisal(o["derinlik_km"]) for o in olaylar if o["derinlik_km"] is not None]
    enerji = sum(10 ** (1.5 * m + 4.8) for m in buyuklukler)
    esik = utc(tehlike["uretim_zamani"]) - timedelta(days=3652)
    siklik = sum(utc(o["olay_zamani"]) >= esik for o in olaylar)
    ozet = {
        "deprem_sayisi": len(olaylar),
        "son_10_yil_deprem_sayisi": siklik,
        "maks_buyukluk": round(max(buyuklukler, default=0), 2),
        "ort_buyukluk": round(ortalama(buyuklukler), 2),
        "ort_derinlik_km": round(ortalama(derinlikler), 2),
        "toplam_sismik_enerji_log10": round(math.log10(enerji), 3) if enerji else 0,
    }
    for alan, deger in ozet.items():
        if not math.isclose(sayisal(tehlike[alan], -10), deger, rel_tol=0, abs_tol=1e-8):
            raise ValueError(f"{alan} ham olaylarla eşleşmiyor")
    return {
        "pga": sinirla(sayisal(tehlike["pga_475_g"]) / 0.8),
        "fault": 1 - sinirla(sayisal(tehlike["en_yakin_fay_km"]) / 50),
        "density": sinirla(sayisal(tehlike["fay_sayisi_25km"]) / 20),
        "frequency": sinirla(math.log1p(siklik) / math.log1p(1000)),
        "maximum": sinirla(ozet["maks_buyukluk"] / 8),
        "mean": sinirla(ozet["ort_buyukluk"] / 8),
        "depth": 1 - sinirla(ozet["ort_derinlik_km"] / 70) if olaylar else 0,
        "energy": sinirla((ozet["toplam_sismik_enerji_log10"] - 8) / 10) if olaylar else 0,
    }


def nufus_katkisi(tehlike, nufuslar):
    adet = nufuslar[tehlike["il_anahtari"], tehlike["ilce_anahtari"]]
    oran = math.log1p(adet) / math.log1p(max(nufuslar.values()))
    return dict(deger=adet, referans_yili=2025, kaynak_url=KAYNAK,
                normalize_deger=oran, agirlik=10, risk_katkisi=10 * oran)


def ilce_hesabi(tehlike, olaylar, policeler, nufuslar=None, prim_ortalamasi=ortalama):
    yaslar = [sinirla(sayisal(p["bina_yasi"]) / 60)
              for p in policeler if p["police_turu"] in ("Konut", "İş Yeri", "DASK")]
    bilesenler = {
        **tehlike_bilesenleri(tehlike, olaylar),
        "age": ortalama(yaslar),
        "branch": ortalama([BRANSLAR[p["police_turu"]] for p in policeler]),
    }
    agirliklar = (30, 10, 5, 10, 10, 5, 5, 10, 10, 5)
    ham = sum(a * b for a, b in zip(agirliklar, bilesenler.values()))
    ek = {}
    if nufuslar:
        ek["nufus"] = nufus_katkisi(tehlike, nufuslar)
        ham = 0.9 * ham + ek["nufus"]["risk_katkisi"]
    risk = round(max(20, min(95, ham)), 1)
    katsayi = round(1 + risk * 0.0085, 2)
    if nufuslar:
        ek["branslar"] = brans_hesabi(policeler, risk, katsayi, prim_ortalamasi)
    primler = [sayisal(p["prim_tutari"]) for p in policeler]
    prim = prim_ortalamasi(primler)
    if not math.isfinite(prim * katsayi):
        raise ValueError("Ortalama prim sonlu olmalı")
    oneri = (
        "Deprem teminatı ve bina dayanımı öncelikli incelensin" if risk >= 65 else
        "Deprem teminatı ve mevcut limitler gözden geçirilsin" if risk >= 40 else
        "Mevcut teminatlar düzenli olarak gözden geçirilsin"
    )
    return {
        "ilce": tehlike["ilce"], "police_turu": "Karma", "model": MODEL_V2 if nufuslar else MODEL,
        **ek,
        "risk_skoru": risk, "prim_katsayisi": katsayi,
        "ortalama_mevcut_prim_tl": round(prim, 2),
        "ortalama_onerilen_prim_tl": round(prim * katsayi, 2),
        "police_onerisi": oneri, "police_sayisi": len(policeler),
        "police_idleri": sorted(p["police_id"] for p in policeler),
        "kaynak": ",".join(sorted(o["kayit_id"] for o in olaylar)),
        "bilesenler": bilesenler,
    }


def ajan1_girdileri(cikti, ajan1, run_id, simdi, modeller):
    """Aynı koşunun Ajan 1 zarfını doğrula, 43 ilçenin tehlike özetini ve ham olaylarını döndür."""
    if ajan1["envelope"]["source_agent"] != "ajan1" or ajan1["envelope"]["run_id"] != run_id:
        raise ValueError("Aynı koşunun Ajan 1 zarfı gerekli")
    ham = ajan1["payload"]["output"]
    if ham["bolge"]["kod"] != "TR61" or cikti["model"] not in modeller:
        raise ValueError("TR61 modeli veya arşiv bölgesi uyumsuz")
    taze(ajan1["payload"]["source_ref"]["fetched_at"], simdi, "Arşiv çekimi")
    kaynaklar = ham["tehlike_kaynaklari"]
    if not kaynaklar or kaynaklar != cikti["tehlike_kaynaklari"]:
        raise ValueError("Tehlike kaynakları Ajan 1 zarfıyla eşleşmeli")
    for kaynak in kaynaklar:
        taze(kaynak["fetched_at"], simdi, "Tehlike kaynağı")

    tehlikeler = {}
    for tehlike in ham["ilce_tehlike_ozeti"]:
        anahtar = (tehlike["il_anahtari"], tehlike["ilce_anahtari"])
        if anahtar in tehlikeler or il_anahtari_uret(tehlike["ilce"]) != anahtar[1]:
            raise ValueError("Tehlike ilçesi mükerrer veya tutarsız")
        taze(tehlike["uretim_zamani"], simdi, "İlçe tehlike özeti")
        tehlikeler[anahtar] = tehlike
    if set(tehlikeler) != ILCELER:
        raise ValueError("Tehlike katmanı 43 TR61 ilçesini içermeli")

    arsiv = defaultdict(list)
    olay_kimlikleri = set()
    for olay in ham["kayitlar"]:
        if olay.get("resmi_ilce_eslesti") is not True:
            continue
        anahtar = (olay["il_anahtari"], olay["ilce_anahtari"])
        kimlik = olay["kayit_id"]
        if anahtar not in ILCELER or not isinstance(kimlik, str) or not kimlik.strip() or kimlik in olay_kimlikleri:
            raise ValueError("Ham olayın ilçe veya kaynak kimliği geçersiz")
        if utc(olay["olay_zamani"]) > simdi:
            raise ValueError("Ham olay gelecekte olamaz")
        olay_kimlikleri.add(kimlik)
        arsiv[anahtar].append(olay)
    return tehlikeler, arsiv


def portfoy_grupla(policeler):
    portfoy = defaultdict(list)
    police_kimlikleri = set()
    for police in policeler:
        anahtar = (il_anahtari_uret(police["il"]), il_anahtari_uret(police["ilce"]))
        kimlik = police["police_id"].strip()
        if anahtar not in ILCELER or police["il_anahtari"] != anahtar[0] or not kimlik or kimlik in police_kimlikleri:
            raise ValueError("Poliçenin ilçe veya poliçe kimliği geçersiz")
        police_kimlikleri.add(kimlik)
        portfoy[anahtar].append(police)
    return portfoy


def kapsam_dogrula(kapsam, portfoy):
    if not portfoy or kapsam not in ("tam-tr61", "csv-ilceleri") or (kapsam == "tam-tr61" and set(portfoy) != ILCELER):
        raise ValueError("Poliçe kapsamı geçersiz")


def beklenen_ilceler(cikti, ajan1, run_id, policeler, simdi):
    """Her aday prim kuralı için ilçe sonuçlarını döndür. V1 ve yeni V2 tek adaylıdır."""
    tehlikeler, arsiv = ajan1_girdileri(cikti, ajan1, run_id, simdi, (MODEL, MODEL_V2))
    portfoy = portfoy_grupla(policeler)
    kapsam_dogrula(cikti["kapsam"], portfoy)
    nufuslar, kurallar = None, [ortalama]
    if cikti["model"] == MODEL_V2:
        if cikti.get("nufus_data_ref") != NUFUS_REF:
            raise ValueError("Nüfus dosyası referansı hatalı")
        nufuslar, kurallar = nufus_oku(), v2_prim_kurallari(cikti)
    return [{k: ilce_hesabi(tehlikeler[k], arsiv[k], grup, nufuslar, kural) for k, grup in portfoy.items()}
            for kural in kurallar]


def denetle_tr61(cikti, ajan1, run_id, policeler, simdi):
    if policeler is None or ajan1 is None:
        return {"tr61_girdileri": "Aynı koşunun Ajan 1 zarfı ve kullanılan poliçe CSV'si gerekli"}
    try:
        adaylar = beklenen_ilceler(cikti, ajan1, run_id, policeler, simdi)
    except (OSError, csv.Error, KeyError, AttributeError, TypeError, ValueError, OverflowError) as hata:
        return {"tr61_girdileri": f"Bağımsız hesap yapılamadı ({hata})"}
    # Mesajın tamamı tek bir kurala uymalı; satır satır kural karıştırılamaz.
    return min((satirlari_denetle(cikti, beklenen, simdi) for beklenen in adaylar), key=len)


def satirlari_denetle(cikti, beklenen, simdi):
    yol = "payload.output.bolge_riskleri"
    hatalar = {}
    gorulen = set()
    for sira, satir in enumerate(cikti["bolge_riskleri"]):
        alan_yolu = f"{yol}[{sira}]"
        if not isinstance(satir, dict):
            hatalar[alan_yolu] = "JSON nesnesi olmalı"
            continue
        anahtar = (satir.get("il_anahtari"), satir.get("ilce_anahtari"))
        if not all(isinstance(k, str) for k in anahtar) or anahtar not in beklenen or anahtar in gorulen:
            hatalar[alan_yolu] = "İlçe kimliği geçersiz, kapsam dışı veya mükerrer"
            continue
        gorulen.add(anahtar)
        for alan, deger in beklenen[anahtar].items():
            gelen = satir.get(alan)
            if alan in ("nufus", "branslar"):
                uygun = alan_esit(gelen, deger, alan)
            elif isinstance(deger, dict):
                uygun = isinstance(gelen, dict) and gelen.keys() == deger.keys() and all(
                    type(gelen[k]) in (int, float) and 0 <= gelen[k] <= 1
                    and math.isclose(gelen[k], v, rel_tol=0, abs_tol=1e-8)
                    for k, v in deger.items()
                )
            elif type(deger) in (int, float):
                uygun = type(gelen) in (int, float) and gelen == deger
            else:
                uygun = gelen == deger
            if not uygun:
                neden = f"bağımsız hesapla uyuşmuyor (beklenen {deger})" if type(deger) in (int, float) else "bağımsız hesapla uyuşmuyor"
                hatalar[f"{alan_yolu}.{alan}"] = neden
        try:
            taze(satir.get("uretim_zamani"), simdi, "Ajan 2 üretim zamanı")
        except ValueError as hata:
            hatalar[f"{alan_yolu}.uretim_zamani"] = str(hata)
    if gorulen != set(beklenen):
        hatalar[yol] = "İlçe listesi poliçe kapsamıyla eşleşmeli"
    return hatalar
