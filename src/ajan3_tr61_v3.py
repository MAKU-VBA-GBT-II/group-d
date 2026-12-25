"""TR61 v3 bağımsız denetimi: ortalaması 1 olan katsayı (#112), teminat kararı (#110) ve öneriler (#111).

Ajan 2'nin hesap kodunu çağırmaz. Risk puanı yalnızca deprem, fay ve nüfus verisinden gelir;
bina yaşı ve poliçe türü katsayıya girmez, bina yaşı yalnızca poliçenin teminat kararında kullanılır.
"""
import csv
import math
from pathlib import Path
import re
from statistics import median

if __package__:
    from .ajan3_tr61 import (BRANSLAR, ILCELER, NUFUS_REF, ajan1_girdileri, kapsam_dogrula,
                             nufus_katkisi, nufus_oku, portfoy_grupla, satirlari_denetle, sayisal,
                             taze, tehlike_bilesenleri, utc)
    from .ajan3_oneri import onerileri_denetle
    from .simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret
else:
    from ajan3_tr61 import (BRANSLAR, ILCELER, NUFUS_REF, ajan1_girdileri, kapsam_dogrula,
                            nufus_katkisi, nufus_oku, portfoy_grupla, satirlari_denetle, sayisal,
                            taze, tehlike_bilesenleri, utc)
    from ajan3_oneri import onerileri_denetle
    from simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret


MODEL_V3 = "tr61-v3-taslak"
YONTEM = "ilce-riski / 43-ilce-ortalama-riski"
KARAR_KURALI = "teminat-puan-v1"
VARSAYILAN_REF = "data/policeler-tr61.csv"
# Bina yaşı (10) ve poliçe türü (5) çıkınca kalan 85 puan orantılı olarak 100'e tamamlanır.
AGIRLIKLAR = {"pga": 30, "fault": 10, "density": 5, "frequency": 10,
              "maximum": 10, "mean": 5, "depth": 5, "energy": 10}
KARAR_TURLERI = ("DASK", "Konut", "İş Yeri")
SUTUNLAR = {"police_id", "il", "ilce", "il_anahtari", "police_turu", "bina_yasi",
            "teminat_tutari", "deprem_teminati", "bitis_tarihi"}
TL_TUTARI = re.compile(r"₺\s*\d|\d\s*(?:₺|(?:TL|lira)\b)", re.IGNORECASE)
CIKTI = "payload.output"


def policeleri_oku(yol, sutunlar=SUTUNLAR):
    with Path(yol).open(encoding="utf-8-sig", newline="") as dosya:
        okuyucu = csv.DictReader(dosya, strict=True)
        basliklar = okuyucu.fieldnames or []
        if not sutunlar.issubset(basliklar) or len(set(basliklar)) != len(basliklar):
            raise ValueError("Poliçe CSV başlıkları eksik veya mükerrer")
        policeler = list(okuyucu)
    if any(None in satir or None in satir.values() for satir in policeler):
        raise ValueError("Poliçe CSV satır uzunluğu geçersiz")
    return policeler


def fiyatsiz(policeler):
    """Kimliğe göre satırlar. prim_tutari V3'te kullanılmaz, karşılaştırmaya da girmez."""
    return {p["police_id"].strip(): {k: v for k, v in p.items() if k != "prim_tutari"} for p in policeler}


def referans_gruplari(secili, yuklenen):
    """43 ilçenin poliçeleri ve kaynağı: seçili CSV, yoksa yüklenen CSV, yoksa varsayılan portföy."""
    for anahtar, policeler in secili.items():
        if yuklenen and fiyatsiz(policeler) != fiyatsiz(yuklenen.get(anahtar, [])):
            raise ValueError(f"Seçili poliçeler referans CSV ile uyuşmuyor: {'/'.join(anahtar)}")
    varsayilan = portfoy_grupla(policeleri_oku(Path(__file__).resolve().parents[1] / VARSAYILAN_REF))
    gruplar = {}
    for anahtar in ILCELER:
        for ad, katman in (("secili", secili), ("yuklenen", yuklenen), ("varsayilan", varsayilan)):
            if anahtar in katman:
                gruplar[anahtar] = (ad, katman[anahtar])
                break
        else:
            raise ValueError("Referans portföy 43 TR61 ilçesini içermeli")
    return gruplar


def risk_hesabi(tehlikeler, arsiv, nufuslar):
    """Her ilçe için (bileşenler, nüfus, bir ondalıklı risk) döndür."""
    sonuc = {}
    toplam_agirlik = sum(AGIRLIKLAR.values())
    for anahtar, tehlike in tehlikeler.items():
        bilesenler = tehlike_bilesenleri(tehlike, arsiv[anahtar])
        nufus = nufus_katkisi(tehlike, nufuslar)
        ham = 100 / toplam_agirlik * math.fsum(AGIRLIKLAR[k] * v for k, v in bilesenler.items())
        # 1e-9'a yuvarlama, son basamak toplama farkının bir ondalıklı riski değiştirmesini önler.
        risk = round(round(max(20, min(95, 0.9 * ham + nufus["risk_katkisi"])), 9), 1)
        sonuc[anahtar] = bilesenler, nufus, risk
    return sonuc


def teminat(police):
    tutar = sayisal(police["teminat_tutari"])
    if tutar <= 0:
        raise ValueError("Teminat tutarı pozitif olmalı")
    return tutar


def bant(deger, alt, ust):
    return (deger > ust) - (deger < alt)


def karar_hesabi(police, katsayi, medyanlar):
    """Tek poliçenin beklenen kararı. Trafik kapsam dışıdır (None), Kasko'da karar yoktur."""
    tur = police["police_turu"]
    if tur == "Trafik":
        return None
    if police["deprem_teminati"] not in ("Evet", "Hayır"):
        raise ValueError("deprem_teminati Evet veya Hayır olmalı")
    var = police["deprem_teminati"] == "Evet"
    satir = {"police_turu": tur, "deprem_teminati": var, "karar": None,
             "neden": "kasko-teminat-kontrolu", "girdiler": None, "puanlar": None}
    if tur == "Kasko":
        return satir
    if tur == "DASK" and not var:
        raise ValueError("DASK poliçesinde deprem_teminati Hayır olamaz")
    yas, tutar = sayisal(police["bina_yasi"]), teminat(police)
    oran = round(tutar / medyanlar[tur], 2)
    puan = {"risk": bant(katsayi, 0.95, 1.05), "bina_yasi": (yas >= 25) - (yas <= 10),
            "teminat": bant(oran, 0.75, 1.25)}
    puan["toplam"] = puan["risk"] + puan["bina_yasi"] - puan["teminat"]
    if not var:
        karar, neden = "artır", "deprem-teminati-yok"
    elif puan["toplam"] >= 2:
        karar, neden = "artır", "puan"
    elif puan["toplam"] >= -1:
        karar, neden = "koru", "puan"
    elif tur == "DASK":
        karar, neden = "koru", "dask-azaltilmaz"
    else:
        karar, neden = "azalt", "puan"
    return {**satir, "karar": karar, "neden": neden, "puanlar": puan,
            "girdiler": {"prim_katsayisi": katsayi, "bina_yasi": yas, "teminat_tutari": tutar,
                         "tur_medyani": medyanlar[tur], "teminat_orani": oran}}


def esit(gelen, beklenen):
    if isinstance(beklenen, dict):
        return (isinstance(gelen, dict) and gelen.keys() == beklenen.keys()
                and all(esit(gelen[k], v) for k, v in beklenen.items()))
    if type(beklenen) in (int, float):
        return type(gelen) in (int, float) and math.isclose(gelen, beklenen, rel_tol=0, abs_tol=1e-8)
    return type(gelen) is type(beklenen) and gelen == beklenen


def karsilastir(gelen, beklenen, yol, hatalar, on=""):
    """Beklenen her alanı karşılaştır, uyuşmayanı yoluyla yaz."""
    for alan, deger in beklenen.items():
        if not esit(gelen.get(alan), deger):
            ek = "" if isinstance(deger, dict) else f" (beklenen {deger}, gelen {gelen.get(alan)})"
            hatalar[f"{yol}.{alan}"] = f"{on}bağımsız hesapla uyuşmuyor{ek}"


def fiyat_alanlari(deger, yol=CIKTI):
    """TL alanı ya da metinde TL tutarı taşıyan yolları döndür."""
    if isinstance(deger, dict):
        for ad, alt in deger.items():
            if str(ad).lower().endswith("_tl") or ad in ("prim_tutari", "prim_toplama_kurali"):
                yield f"{yol}.{ad}"
            else:
                yield from fiyat_alanlari(alt, f"{yol}.{ad}")
    elif isinstance(deger, list):
        for sira, alt in enumerate(deger):
            yield from fiyat_alanlari(alt, f"{yol}[{sira}]")
    elif isinstance(deger, str) and TL_TUTARI.search(deger):
        yield yol


def referansi_denetle(referans, riskler, ortalama, gruplar, hatalar):
    yol = f"{CIKTI}.katsayi_referansi"
    if not isinstance(referans, dict):
        hatalar[yol] = "JSON nesnesi olmalı"
        return
    karsilastir(referans, {"yontem": YONTEM, "ilce_sayisi": 43, "ortalama_risk": ortalama}, yol, hatalar)
    satirlar = referans.get("ilce_riskleri")
    yol += ".ilce_riskleri"
    if not isinstance(satirlar, list) or not all(isinstance(s, dict) for s in satirlar):
        hatalar[yol] = "43 ilçenin risk listesi olmalı"
        return
    anahtarlar = [(s.get("il_anahtari"), s.get("ilce_anahtari")) for s in satirlar]
    if len(satirlar) != len(ILCELER) or any(k not in anahtarlar for k in ILCELER):
        hatalar[yol] = "43 ilçeyi birer kez içermeli"
        return
    for sira, (anahtar, satir) in enumerate(zip(anahtarlar, satirlar)):
        beklenen = {"risk_skoru": riskler[anahtar]}
        # Risk artık poliçeye bağlı değildir; alan yalnızca gönderilmişse denetlenir.
        if "portfoy" in satir:
            beklenen["portfoy"] = gruplar[anahtar][0]
        karsilastir(satir, beklenen, f"{yol}[{sira}]", hatalar)
    # Beyan edilen sayılarla: yuvarlama öncesi 43 katsayının ortalaması 1 olmalı.
    beyan = referans.get("ortalama_risk")
    puanlar = [s.get("risk_skoru") for s in satirlar]
    if all(type(v) in (int, float) and math.isfinite(v) for v in [beyan, *puanlar]) and beyan > 0:
        oran = math.fsum(v / beyan for v in puanlar) / len(puanlar)
        if abs(oran - 1) > 1e-8:
            hatalar[f"{CIKTI}.katsayi_referansi"] = f"43 katsayının ortalaması 1 olmalı (gelen {oran:.6f})"


def kararlari_denetle(cikti, secili, katsayilar, gruplar, hatalar):
    """Kararları denetle, {poliçe kimliği: bağımsız hesaplanan karar} döndür."""
    degerler = {tur: [] for tur in KARAR_TURLERI}
    for _, policeler in gruplar.values():
        for police in policeler:
            if police["police_turu"] in degerler:
                degerler[police["police_turu"]].append(teminat(police))
    medyanlar = {tur: median(v) if v else None for tur, v in degerler.items()}
    beklenen, trafik = {}, set()
    for anahtar, policeler in secili.items():
        for police in policeler:
            kimlik = police["police_id"].strip()
            satir = karar_hesabi(police, katsayilar[anahtar], medyanlar)
            if satir is None:
                trafik.add(kimlik)
            else:
                beklenen[kimlik] = {"il_anahtari": anahtar[0], "ilce_anahtari": anahtar[1], **satir}

    yol = f"{CIKTI}.teminat_kararlari"
    satirlar = cikti.get("teminat_kararlari")
    if not isinstance(satirlar, list):
        hatalar[yol] = "Poliçe karar listesi olmalı"
        satirlar = []
    gorulen = set()
    for sira, satir in enumerate(satirlar):
        satir_yolu = f"{yol}[{sira}]"
        kimlik = satir.get("police_id") if isinstance(satir, dict) else None
        kimlik = kimlik.strip() if isinstance(kimlik, str) else None
        if kimlik in trafik:
            hatalar[satir_yolu] = f"{kimlik}: Trafik poliçesine deprem kararı verilemez"
            continue
        if kimlik not in beklenen or kimlik in gorulen:
            hatalar[satir_yolu] = "Poliçe kimliği geçersiz, kapsam dışı veya mükerrer"
            continue
        gorulen.add(kimlik)
        if satir.get("police_turu") == "DASK" and satir.get("karar") == "azalt":
            hatalar[f"{satir_yolu}.karar"] = f"{kimlik}: DASK zorunlu sigortadır, azalt kararı verilemez"
            continue
        karsilastir(satir, beklenen[kimlik], satir_yolu, hatalar, f"{kimlik}: ")
        gerekce, girdi = satir.get("gerekce"), beklenen[kimlik]["girdiler"]
        gerekli = [f"{girdi['bina_yasi']:g}", *(f"{girdi[k]:.2f}".replace(".", ",")
                   for k in ("prim_katsayisi", "teminat_orani"))] if girdi else []
        sayilar = re.findall(r"\d+(?:,\d+)?", gerekce) if isinstance(gerekce, str) else []
        if not isinstance(gerekce, str) or not gerekce.strip() or not set(gerekli) <= set(sayilar):
            hatalar[f"{satir_yolu}.gerekce"] = f"{kimlik}: gerekçe boş veya katsayı, bina yaşı, teminat oranı veriyle uyuşmuyor"
    if eksik := sorted(set(beklenen) - gorulen):
        hatalar.setdefault(yol, f"{len(eksik)} poliçenin geçerli kararı yok (ör. {', '.join(eksik[:3])})")

    kararlar = [s["karar"] for s in beklenen.values()]
    kasko = [s["deprem_teminati"] for s in beklenen.values() if s["police_turu"] == "Kasko"]
    ozet = cikti.get("teminat_ozeti")
    if not isinstance(ozet, dict):
        hatalar[f"{CIKTI}.teminat_ozeti"] = "JSON nesnesi olmalı"
        return beklenen
    karsilastir(ozet, {
        "kural": KARAR_KURALI, "tur_medyanlari": medyanlar,
        "artir": kararlar.count("artır"), "koru": kararlar.count("koru"), "azalt": kararlar.count("azalt"),
        "kasko_deprem_teminati_var": kasko.count(True), "kasko_deprem_teminati_yok": kasko.count(False),
        "trafik_kapsam_disi": len(trafik)}, f"{CIKTI}.teminat_ozeti", hatalar)
    return beklenen


def ilce_eklerini_denetle(cikti, secili, hatalar):
    """Eski bileşen kalıntısını ve gönderilmişse branş sayılarını denetle."""
    for sira, satir in enumerate(cikti["bolge_riskleri"]):
        if not isinstance(satir, dict):
            continue
        yol = f"{CIKTI}.bolge_riskleri[{sira}]"
        bilesenler = satir.get("bilesenler")
        if isinstance(bilesenler, dict) and {"age", "branch"} & set(bilesenler):
            hatalar[f"{yol}.bilesenler"] = "bina yaşı ve poliçe türü risk puanından çıkarılmalı (#112)"
        if "branslar" not in satir:
            continue
        branslar = satir["branslar"]
        policeler = secili.get((satir.get("il_anahtari"), satir.get("ilce_anahtari")), [])
        for ad in ("DASK", "Konut"):
            brans = branslar.get(ad.lower()) if isinstance(branslar, dict) else None
            adet = sum(p["police_turu"] == ad for p in policeler)
            if not isinstance(brans, dict) or not esit(brans.get("police_sayisi"), adet):
                hatalar[f"{yol}.branslar.{ad.lower()}"] = f"poliçe sayısı CSV ile uyuşmuyor (beklenen {adet})"
            elif brans.get("police_onerisi") is not None:
                hatalar[f"{yol}.branslar.{ad.lower()}.police_onerisi"] = "V3'te branş öneri metni bulunmaz (#111)"


def denetle_tr61_v3(cikti, ajan1, run_id, policeler, simdi, referans_policeler=None, olusturma=None):
    if policeler is None or ajan1 is None:
        return {"tr61_girdileri": "Aynı koşunun Ajan 1 zarfı ve kullanılan poliçe CSV'si gerekli"}
    hatalar = {yol: "V3 çıktısında TL fiyat bulunamaz" for yol in fiyat_alanlari(cikti)}
    try:
        tehlikeler, arsiv = ajan1_girdileri(cikti, ajan1, run_id, simdi, (MODEL_V3,))
        secili = portfoy_grupla(policeler)
        kapsam_dogrula(cikti["kapsam"], secili)
        if any(p["police_turu"] not in BRANSLAR for p in policeler):
            raise ValueError("Bilinmeyen poliçe türü")
        referans = cikti.get("katsayi_referansi")
        beyan = referans.get("yuklenen_data_ref") if isinstance(referans, dict) else None
        if bool(beyan) != (referans_policeler is not None):
            raise ValueError("Referans CSV beyanı ile Ajan 3'e verilen --referans-policeler uyuşmuyor")
        gruplar = referans_gruplari(secili, portfoy_grupla(referans_policeler or []))
        if cikti.get("nufus_data_ref") != NUFUS_REF:
            raise ValueError("Nüfus dosyası referansı hatalı")
        hesap = risk_hesabi(tehlikeler, arsiv, nufus_oku())
        riskler = {k: v[2] for k, v in hesap.items()}
        ortalama = math.fsum(riskler.values()) / len(riskler)
        katsayilar = {k: round(r / ortalama, 2) for k, r in riskler.items()}
        beklenen = {k: {
            "ilce": tehlikeler[k]["ilce"], "police_turu": "Karma", "model": MODEL_V3,
            "nufus": hesap[k][1], "risk_skoru": riskler[k], "prim_katsayisi": katsayilar[k],
            "police_sayisi": len(grup), "police_idleri": sorted(p["police_id"] for p in grup),
            "kaynak": ",".join(sorted(o["kayit_id"] for o in arsiv[k])), "bilesenler": hesap[k][0],
        } for k, grup in secili.items()}
        hatalar.update(satirlari_denetle(cikti, beklenen, simdi))
        referansi_denetle(referans, riskler, ortalama, gruplar, hatalar)
        kararlar = kararlari_denetle(cikti, secili, katsayilar, gruplar, hatalar)
        ilce_eklerini_denetle(cikti, secili, hatalar)
        # Sürenin dolup dolmadığı, Ajan 2 mesajının üretildiği güne göre değerlendirilir.
        taze(olusturma, simdi, "Ajan 2 mesajı")
        hatalar.update(onerileri_denetle(cikti, {
            k: (tehlikeler[k], riskler[k], ortalama, katsayilar[k], grup,
                {p["police_id"].strip(): kararlar[p["police_id"].strip()] for p in grup if p["police_id"].strip() in kararlar})
            for k, grup in secili.items()}, utc(olusturma).date()))
    except (OSError, csv.Error, KeyError, AttributeError, TypeError, ValueError, OverflowError) as hata:
        hatalar["tr61_girdileri"] = f"Bağımsız hesap yapılamadı ({hata})"
    return hatalar


def yon_uyarisi(ozet):
    """Birden çok kararın tamamı aynı yöndeyse uyarı metni, değilse None."""
    sayilar = {ad: ozet[alan] for ad, alan in (("artır", "artir"), ("koru", "koru"), ("azalt", "azalt"))}
    dolu = [ad for ad, adet in sayilar.items() if adet]
    if len(dolu) == 1 and sayilar[dolu[0]] > 1:
        return (f"Uyarı: {sayilar[dolu[0]]} teminat kararının tamamı aynı yönde ({dolu[0]}). "
                "Kapsam ve karar kuralı gözden geçirilmeli.")
    return None


def tr(deger, basamak=2):
    return f"{deger:.{basamak}f}".replace(".", ",")


def yuzde_farki(katsayi):
    fark = round((katsayi - 1) * 100)
    return f"%{abs(fark)} {'üstünde' if fark > 0 else 'altında'}" if fark else ""


def ilce_adi(satir):
    """Okunabilir ilçe adı. Merkez, Kemer ve Aksu gibi birden çok ilde geçen adlara il eklenir."""
    iller = [il for il, ilceler in TR61_IL_ILCE_REHBERI.items() if satir["ilce"] in ilceler]
    if len(iller) == 1:
        return satir["ilce"]
    return f"{next(il for il in iller if il_anahtari_uret(il) == satir['il_anahtari'])} {satir['ilce']}"


def yonetici_ozeti(cikti):
    """Denetlenmiş V3 çıktısından öne çıkan sayılar ve en fazla dört cümlelik özet (#113)."""
    sirali = sorted(cikti["bolge_riskleri"], key=lambda s: (-s["risk_skoru"], s["il_anahtari"], s["ilce_anahtari"]))
    ozet, ortalama = cikti["teminat_ozeti"], cikti["katsayi_referansi"]["ortalama_risk"]
    ilk, son = ({"ilce": ilce_adi(s), "katsayi": s["prim_katsayisi"]} for s in (sirali[0], sirali[-1]))
    alt = sum(s["prim_katsayisi"] < 1 for s in sirali)
    ust = sum(s["prim_katsayisi"] > 1 for s in sirali)
    sayilar = {"ilce_sayisi": len(sirali), "police_sayisi": sum(s["police_sayisi"] for s in sirali),
               "ortalama_risk": round(ortalama, 2), "en_yuksek_katsayi": ilk, "en_dusuk_katsayi": son,
               "birin_altinda": alt, "bire_esit": len(sirali) - alt - ust, "birin_ustunde": ust,
               "artir": ozet["artir"], "koru": ozet["koru"], "azalt": ozet["azalt"]}

    def acikla(s):
        fark = yuzde_farki(s["katsayi"])
        return f"{tr(s['katsayi'])} ({s['ilce']}, {'ortalamanın ' + fark if fark else 'ortalama düzeyde'})"

    cumleler = [f"{len(sirali)} ilçe ve {sayilar['police_sayisi']} poliçe denetimden geçti; "
                f"katsayıda 1,00, 43 ilçenin ortalama riskini ({tr(ortalama)}) gösterir."]
    if len(sirali) == 1:
        cumleler.append(f"İlçenin katsayısı {acikla(ilk)}.")
    else:
        cumleler += [f"En yüksek katsayı {acikla(ilk)}, en düşük katsayı {acikla(son)}.",
                     f"{alt} ilçe ortalamanın altında, {ust} ilçe üstünde"
                     + (f", {sayilar['bire_esit']} ilçe ortalama düzeyde." if sayilar["bire_esit"] else ".")]
    toplam = ozet["artir"] + ozet["koru"] + ozet["azalt"]
    if toplam:
        cumleler.append(f"Teminat kararı verilen {toplam} poliçenin {ozet['artir']} tanesinde artırma, "
                        f"{ozet['koru']} tanesinde koruma, {ozet['azalt']} tanesinde azaltma öneriliyor.")
    return {"yonetici_ozeti": " ".join(cumleler), "one_cikan_sayilar": sayilar}


def rapor_v3(cikti):
    """Denetlenmiş V3 çıktısından rapor satırları. TL fiyat ve poliçe kimliği yazılmaz."""
    def konum(satir):
        return f"{satir['il_anahtari']} / {satir['ilce']}"

    sirali = sorted(cikti["bolge_riskleri"], key=lambda s: s["risk_skoru"], reverse=True)
    ozet = cikti["teminat_ozeti"]
    sayim = {}
    for satir in cikti["teminat_kararlari"]:
        if satir["karar"]:
            ilce = sayim.setdefault((satir["il_anahtari"], satir["ilce_anahtari"]), {})
            ilce[satir["karar"]] = ilce.get(satir["karar"], 0) + 1
    uyari = yon_uyarisi(ozet)
    satirlar = [
        "", "## Yönetici özeti", "",
        yonetici_ozeti(cikti)["yonetici_ozeti"],
        *(["", f"> **{uyari}**"] if uyari else []),
        "", "## Denetlenen ilçeler", "",
        "| İl / İlçe | Poliçe sayısı | Risk | Katsayı | Ortalamaya göre | Artır | Koru | Azalt |",
        "| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for s in sirali:
        yon = yuzde_farki(s["prim_katsayisi"]) or "ortalama düzeyde"
        k = sayim.get((s["il_anahtari"], s["ilce_anahtari"]), {})
        satirlar.append(f"| {konum(s)} | {s['police_sayisi']} | {tr(s['risk_skoru'], 1)} | {tr(s['prim_katsayisi'])} "
                        f"| {yon} | {k.get('artır', 0)} | {k.get('koru', 0)} | {k.get('azalt', 0)} |")
    satirlar += ["", "## İlçe önerileri", ""]
    satirlar += [f"- **{konum(s)}:** {' '.join(s['police_onerisi'].split())}" for s in sirali]
    return satirlar + [
        "", "## Kapsam", "",
        f"Trafik poliçeleri ({ozet['trafik_kapsam_disi']}) teminat kararının dışındadır. Kasko poliçelerinin "
        f"{ozet['kasko_deprem_teminati_var']} tanesinde deprem teminatı var, "
        f"{ozet['kasko_deprem_teminati_yok']} tanesinde yok.",
        "DASK zorunlu sigortadır. Hiçbir karar iptal veya yasal tutarın altına inme anlamına gelmez.",
    ]
