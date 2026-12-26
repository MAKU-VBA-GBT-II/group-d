"""Ajan 3: TR61 V3 teminat önerisi cümlelerinin bağımsız denetimi (#111).

Ajan 2'nin src/ajan2_oneri.py kodunu çağırmaz. Cümledeki sayı, tarih, karşılaştırma ve karar yönünü
Ajan 1 zarfı, poliçe CSV'si ve Ajan 3'ün kendi hesabıyla karşılaştırır. Kurala bağlıdır, dilin
akıcılığını ölçmez. Kurallar: docs/tr61-oneri-sozlesmesi.md
"""
from collections import Counter
from datetime import date
import re

if __package__:
    from .simulasyon import TR61_IL_ILCE_REHBERI
else:
    from simulasyon import TR61_IL_ILCE_REHBERI


ARTIR, KORU, AZALT = "artır", "koru", "azalt"
AYLAR = ("ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık")
YER_ADLARI = {ad for il, ilceler in TR61_IL_ILCE_REHBERI.items() for ad in (il, *ilceler)}
FIILLER = {ARTIR: "artır|yükselt|ekle(?!nti)", KORU: "koru|sürdür", AZALT: "azalt|düşür|indir(?!im)"}
DIGER_IS = r"\b(?:güncelle|gözden geçir|kontrol e|incele)"
# Durum anlatan biçimler öneri değildir: "riski artırıyor", "riski yükselten fay", "düşürdüğü".
DURUM_EKI = re.compile(r"(?:[ıiuü]yor(?:lar|ler)?|makta(?:dır)?|mekte(?:dir)?|[ae]n|d[ıiuü]ğ\w*)$")
OLUMSUZ_EK = re.compile(r"m[ae](?:m[ae]|z|d[ae]n|y[ıi]n|s[ıi]n(?:l[ae]r)?$)|m[ıiuü]yor")
OLUMSUZ_SOZ = re.compile(r"[^.;,]{0,40}?\b(?:gerek (?:yok|değil|kalma)|gerekli değil|gereksiz|gerekm(?:ez|iyor)"
                         r"|öner(?:il)?m(?:ez|iyor)|değil|yanlış|(?:doğru|uygun) ol(?:maz|mayabilir)|olmama(?:lı|sı)|olmasın)\b")
EK_TEMINAT = r"deprem (?:ek )?teminat"
TEMINAT_YOK = rf"{EK_TEMINAT}\w* (?:yok|bulunmu|bulunma|olma[yd]|eksik|ekle)|eksik {EK_TEMINAT}"
TEMINAT_VAR = rf"{EK_TEMINAT}\w* (?:var\b|mevcut|bulunuyor|bulunan)"
DOLMUS = r"\bsüresi[^.;]{0,40}?\b(?:dol(?:muş|du|an)|bitmiş|geçmiş|sona er(?:miş|di|en))"
SURUYOR = (r"\bsüresi[^.;,]{0,40}?\b(?:devam e[dt]|sür(?:üyor|mekte)|dolma(?:mış|dı|yan|dan)|geçerli(?! değil))"
           r"|\btarihine kadar geçerli(?! değil)|\bh[aâ]l[aâ] geçerli(?! değil)|\byürürlükte(?! değil)")
YASAK = (("fiyat veya prim yazılamaz", r"₺|\b(?:tl|lira\w*|prim\w*|fiyat\w*|ücret\w*)\b"),
         ("ödeme garantisi verilemez", r"\b(?:garanti\w*|kesinlikle|karşılan(?:ır|acak)\w*|öden(?:ir|ecek)\w*)\b"),
         ("poliçe numarası yazılamaz", r"\bpol-?\d"))
YAZIYLA = r"(?<!\bher )\b(?:iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on) (?:poliçe|bina|konut|iş yeri|yaş|deprem|fay|km)"
SAYIM = (("süresi dolmamış", r"dolma(?:mış|yan|dı)|geçerli|devam ed"), ("süresi dolmuş", r"\bsüresi\b.*\bdol|\bdol(?:muş|an)|yenile"),
         ("deprem teminatı olmayan", TEMINAT_YOK), (ARTIR, r"\b(?:artır|yükselt|ekle)"), (KORU, r"\b(?:koru|sürdür|aynı düzeyde)"),
         (AZALT, r"\b(?:azalt|düşür|indir)"))


def kucuk(metin):
    return metin.replace("’", "'").replace("I", "ı").replace("İ", "i").lower()


def yuzde(oran):
    return round((oran - 1) * 100)


def uyar(sayi_metni, degerler, *, tam=False):
    """Yazılan sayı, değerlerden birinin o basamağa yuvarlanmış hâli mi? İki yöne de yuvarlanabilen yarım kabul edilir."""
    basamak = len(sayi_metni.partition(",")[2])
    sayi = float(sayi_metni.replace(",", "."))
    pay = 1e-9 if tam else 0.5 * 10 ** -basamak + 1e-9
    return any(abs(float(d) - sayi) <= pay for d in degerler)


def tarih_oku(metin):
    try:
        return date.fromisoformat(metin)
    except (TypeError, ValueError) as hata:
        raise ValueError("bitis_tarihi YYYY-AA-GG biçiminde olmalı") from hata


# --- Cümleden okunanlar -------------------------------------------------------

def karsilastirma(metin, basla, bit, oranlar):
    """%N ya da çıplak 'ortalamanın altında' ifadesi için (olası oranlar, yön)."""
    once = re.split(r"[.;](?!\d)", metin[:basla])[-1]
    dayanak = [m.group(1) for m in re.finditer(r"\b(ortalama|medyan)", once)]
    if dayanak:
        adaylar = [oranlar[dayanak[-1]]]
    else:
        adaylar = list(oranlar.values())
    yon = re.match(r"\)?(?:['’]?\w*)?(?: (?:kadar|daha|oranında))* ?\(?(altında|alt|düşük|az|üstünde|üst|üzerinde|yüksek|fazla)", metin[bit:])
    isaret = None if not yon else -1 if yon.group(1).startswith(("alt", "düş", "az")) else 1
    return [o for o in adaylar if o is not None], isaret


def sayim_turleri(metin, basla, bit):
    """İlçe önerisindeki poliçe sayısının neyi saydığı. Belirsizse olası bütün türler."""
    if re.match(r"(?:'\w+)? (?:\w+ )?poliçe(?:den|nin) \d", metin[bit:]) or re.search(r"\btoplam(?:da)? $", metin[:basla]):
        return ["toplam"]
    sinir = r"[.;,:]| ve | ile |\bise\b"
    sol = [m.end() for m in re.finditer(sinir, metin[:basla])]
    sag = re.search(sinir, metin[bit:])
    parca = metin[sol[-1] if sol else 0: bit + sag.start() if sag else len(metin)]
    ic = re.search(r"\d+ (?:\w+ )?poliçe(?:den|nin) $", parca[:basla - (sol[-1] if sol else 0)])
    if ic:
        parca = parca[ic.end():]
    turler = [ad for ad, desen in SAYIM if re.search(desen, parca)]
    if "süresi dolmamış" in turler and "süresi dolmuş" in turler:
        turler.remove("süresi dolmuş")
    if turler == ["deprem teminatı olmayan", ARTIR]:
        turler = turler[:1]  # "deprem teminatı olmayan 2 binaya eklenmeli"
    return turler


def sayilari_denetle(metin, veri):
    """(sorunlar, doğrulanan farklı veri sayısı)."""
    sorunlar, dogru = [], set()

    def tarih(m):
        gun, ay, yil = int(m.group(1)), AYLAR.index(m.group(2)) + 1, int(m.group(3))
        if veri["bitis"] is None or (yil, ay, gun) != (veri["bitis"].year, veri["bitis"].month, veri["bitis"].day):
            sorunlar.append(f"tarih veriyle uyuşmuyor: {m.group(0)}")
        else:
            dogru.add("tarih")
        return " " * len(m.group(0))

    metin = re.sub(rf"\b(\d{{1,2}}) ({'|'.join(AYLAR)}) (\d{{4}})", tarih, metin)
    metin = re.sub(r"\b43 ilçe\w*|\b25 km (?:içinde|çevresinde|yarıçap\w*)", lambda m: " " * len(m.group(0)), metin)
    metin = re.sub(r"\bson 10 yıl", "son on yıl", metin)
    for m in re.finditer(r"(%\s?)?(\d+(?:[.,]\d+)*)", metin):
        sayi, once, sonra = m.group(2), metin[:m.start()], metin[m.end():]
        goster = " ".join((once[-14:] + m.group(0) + sonra[:14]).split())
        if not re.fullmatch(r"\d+(?:,\d+)?", sayi):
            sorunlar.append(f"sayı biçimi hatalı, ondalık virgülle yazılmalı: {sayi}")
            continue
        parca = re.split(r"[.;](?!\d)", once)[-1]
        ad, degerler, tam = "sayı", veri["ondalik"], "," not in sayi
        if m.group(1):
            oranlar, isaret = karsilastirma(metin, m.start(), m.end(), veri["oranlar"])
            degerler = [abs(yuzde(o)) for o in oranlar if isaret is None or yuzde(o) * isaret > 0]
            ad = "yüzde"
        elif re.match(r"\s*km\b", sonra):
            derinlik = re.search(r"derinli(?:(?!\bfay)[^,;.])*$", parca)
            ad, tam = ("ortalama derinlik", False) if derinlik else ("fay uzaklığı", False)
            degerler = veri["derinlik"] if derinlik else [veri["fay_km"]]
        elif re.match(r"\s*g\b", sonra):
            ad, degerler, tam = "PGA", [veri["pga"]], False
        elif re.match(r"\s*(?:yaş|yıllık)", sonra):
            ad, degerler, tam = "bina yaşı", veri["yas"], True
        elif re.match(r"\s*kat(?!say)", sonra):
            ad, degerler, tam = "teminat oranı", [o for o in [veri["oranlar"]["medyan"]] if o is not None], False
        elif "," not in sayi and re.match(r"\s*(?:adet )?deprem", sonra):
            on_yil = re.search(r"son on yıl[^,;]*$", parca)
            ad, tam = "deprem sayısı", True
            degerler = [veri["deprem_10"]] if on_yil else [veri["deprem"], veri["deprem_10"]]
        elif "," not in sayi and re.match(r"\s*(?:diri )?fay", sonra):
            ad, degerler, tam = "fay sayısı", [veri["fay_sayisi"]], True
        elif "," not in sayi and re.match(r"'|\s*(?:adet )?(?:\w+ ){0,2}?(?:poliçe|bina|konut|iş yer)", sonra):
            turler = sayim_turleri(metin, m.start(), m.end())
            ad, tam = " / ".join(turler) or "poliçe sayısı", True
            degerler = [veri["sayim"][t] for t in turler or veri["sayim"]] if veri["sayim"] else []
        else:
            yakin = r"\w*(?: (?!ve\b|risk|deprem|katsayı|büyüklü)\w+){0,2} $"
            for anahtar, desen in (("katsayı", "katsayı"), ("en büyük deprem", "en büyük deprem"),
                                   ("ortalama büyüklük", "ortalama büyüklü"), ("ortalama risk", "ortalama risk"), ("ortalama", "ortalaması")):
                if re.search(desen + yakin, parca):
                    ad, degerler = anahtar, veri["adli"][anahtar]
                    break
            else:
                if re.match(r" (?:olan )?(?:ilçe )?katsayı", sonra):
                    ad, degerler = "katsayı", veri["adli"]["katsayı"]
        if uyar(sayi, degerler, tam=tam):
            dogru.add((ad, sayi))
        else:
            sorunlar.append(f"{ad} veriyle uyuşmuyor: '{goster}'")
    return sorunlar, dogru


def yonu_denetle(metin, oranlar):
    """Yüzde yazılmadan yapılan ortalama ve medyan karşılaştırmaları."""
    sorunlar = []
    for m in re.finditer(r"\b(ortalama|medyan)(?:sı)?(?:nın|ın|dan|sından|ya göre|a göre|sına göre)(?: (?!%)[^\W\d]+){0,2}?"
                         r" (altında|düşük|üstünde|üzerinde|yüksek)", metin):
        oran = oranlar[m.group(1)]
        if oran is None or yuzde(oran) * (-1 if m.group(2) in ("altında", "düşük") else 1) <= 0:
            sorunlar.append(f"karşılaştırma yanlış: '{m.group(0)}'")
    return sorunlar


def onerilen_isler(metin):
    """({karar: ilk konumu}, olumsuz öneriler). Durum anlatan biçimler sayılmaz."""
    isler, olumsuz = {}, []
    for karar, kok in {**FIILLER, "yenile": "yenile"}.items():
        for m in re.finditer(rf"\b(?:{kok})\w*", metin):
            if OLUMSUZ_EK.search(m.group(0)) or OLUMSUZ_SOZ.match(metin[m.end():]):
                olumsuz.append(m.group(0))
            elif karar == "yenile" and m.group(0).endswith("ken") or not DURUM_EKI.search(m.group(0)):
                isler.setdefault(karar, m.start())
    if m := re.search(r"\baynı düzeyde (?:kal|tut|bırak)", metin):
        isler[KORU] = min(isler.get(KORU, m.start()), m.start())
    return isler, olumsuz


def cumleyi_denetle(oneri, veri):
    """Tek önerinin sorunları. Boş liste uygun demektir."""
    if not isinstance(oneri, str) or not oneri.strip():
        return ["öneri boş"]
    metin = " ".join(kucuk(oneri).split())
    sorunlar, dogru = sayilari_denetle(metin, veri)
    sorunlar += yonu_denetle(metin, veri["oranlar"])
    sorunlar += [neden for neden, desen in YASAK if re.search(desen, metin)]
    if m := re.search(YAZIYLA, metin):
        sorunlar.append(f"sayılar rakamla yazılmalı: '{m.group(0)}'")
    yabanci = sorted(ad for ad in YER_ADLARI - {veri["il"], veri["ilce"], "Merkez"}
                     if re.search(rf"\b{ad}(?!\w)", oneri))
    if yabanci:
        sorunlar.append(f"başka yer adı geçiyor: {', '.join(yabanci)}")

    yok = re.search(TEMINAT_YOK, metin)
    if yok and not veri["teminatsiz"]:
        sorunlar.append("deprem teminatı var, yok yazılmış")
    if veri["karar"] and veri["teminatsiz"] and re.search(TEMINAT_VAR, metin):
        sorunlar.append("deprem teminatı yok, var yazılmış")
    if len(dogru) + bool(yok) < 2:
        sorunlar.append("en az iki somut veri içermeli")

    isler, olumsuz = onerilen_isler(metin)
    if olumsuz:
        sorunlar.append(f"kararın tersi söylenmiş: '{olumsuz[0]}'")
    sorunlar += [f"karar yönü yanlış: {k} önerilmiş" for k in (ARTIR, KORU, AZALT) if k in isler and k in veri["yasak"]]
    if veri["karar"]:
        if veri["karar"] not in isler:
            sorunlar.append(f"karar yazılmamış: {veri['karar']}")
        if veri["karar"] == ARTIR and veri["teminatsiz"] and not re.search(EK_TEMINAT, metin):
            sorunlar.append("eksik deprem teminatı yazılmamış")
        if veri["tur"] == "DASK" and re.search(r"\b(?:iptal|sonlandır|fesh)", metin):
            sorunlar.append("DASK için iptal önerilemez")
    else:
        if veri["ilce"] not in oneri:
            sorunlar.append("ilçe adı geçmiyor")
        if not isler and not re.search(DIGER_IS, metin):
            sorunlar.append("ne yapılacağı yazılmamış")
    if veri["dolmus"]:
        if "yenile" not in isler or any(yer < isler["yenile"] for yer in isler.values()):
            sorunlar.append("süresi dolmuş, önce yenileme önerilmeli")
        # İlçe önerisinde süresi dolmamış poliçeler de olabilir; oradaki sayılar ayrıca denetlenir.
        if veri["karar"] and re.search(SURUYOR, metin):
            sorunlar.append("süresi dolmuş, devam ediyor yazılmış")
    elif re.search(DOLMUS, metin):
        sorunlar.append("süresi dolmamış, dolmuş yazılmış")
    return sorunlar


def adsiz(oneri):
    """Yer adları çıkarılmış metin, yalnız adı değiştirilen tekrarları bulmak için."""
    return " ".join(kucuk(re.sub(rf"\b(?:{'|'.join(sorted(YER_ADLARI, key=len, reverse=True))})(?:['’]\w+)?(?!\w)", "#", oneri)).split())


# --- Veri ve toplu denetim ----------------------------------------------------

def ilce_verisi(tehlike, risk, ortalama, katsayi, policeler, kararlar, bugun):
    olay = tehlike["deprem_sayisi"]
    buyukluk = {"en büyük deprem": [tehlike["maks_buyukluk"]] if olay else [],
                "ortalama büyüklük": [tehlike["ort_buyukluk"]] if olay else []}
    adli = {"katsayı": [katsayi], "ortalama risk": [ortalama], **buyukluk}
    adli["ortalama"] = [ortalama, *buyukluk["ortalama büyüklük"]]
    dolmus = sum(tarih_oku(p["bitis_tarihi"]) < bugun for p in policeler)
    sayi = Counter(k["karar"] for k in kararlar)
    return {
        "il": tehlike["il"], "ilce": tehlike["ilce"], "tur": None, "karar": None, "bitis": None, "dolmus": dolmus > 0,
        "teminatsiz": sum(k["karar"] is not None and not k["deprem_teminati"] for k in kararlar), "yas": [],
        "yasak": {k for k in (ARTIR, AZALT) if not sayi[k]}, "oranlar": {"ortalama": katsayi, "medyan": None},
        "fay_km": tehlike["en_yakin_fay_km"], "derinlik": [tehlike["ort_derinlik_km"]] if olay else [],
        "pga": tehlike["pga_475_g"], "fay_sayisi": tehlike["fay_sayisi_25km"],
        "deprem": olay, "deprem_10": tehlike["son_10_yil_deprem_sayisi"],
        "adli": adli, "ondalik": [risk, *(d for liste in adli.values() for d in liste)],
        "sayim": {"toplam": len(policeler), "süresi dolmuş": dolmus, "süresi dolmamış": len(policeler) - dolmus,
                  "deprem teminatı olmayan": sum(k["karar"] is not None and not k["deprem_teminati"] for k in kararlar),
                  ARTIR: sayi[ARTIR], KORU: sayi[KORU], AZALT: sayi[AZALT]},
    }


def police_verisi(ilce, police, karar, bugun):
    bitis, girdi = tarih_oku(police["bitis_tarihi"]), karar["girdiler"]
    return {**ilce, "tur": karar["police_turu"], "karar": karar["karar"], "bitis": bitis, "dolmus": bitis < bugun,
            "teminatsiz": not karar["deprem_teminati"], "yas": [girdi["bina_yasi"]], "sayim": None,
            "yasak": {ARTIR, KORU, AZALT} - {karar["karar"]},
            "oranlar": {"ortalama": ilce["oranlar"]["ortalama"], "medyan": girdi["teminat_orani"]}}


def onerileri_denetle(cikti, hesap, bugun):
    """V3 çıktısındaki bütün önerileri denetle, {alan yolu: neden} döndür.

    hesap: {ilçe anahtarı: (tehlike, risk, ortalama risk, katsayı, poliçeler, {poliçe kimliği: beklenen karar})}
    """
    yol, hatalar, metinler = "payload.output", {}, {}
    veriler, kararlar, policeler = {}, {}, {}
    for anahtar, (tehlike, risk, ortalama, katsayi, grup, beklenen) in hesap.items():
        veriler[anahtar] = ilce_verisi(tehlike, risk, ortalama, katsayi, grup, list(beklenen.values()), bugun)
        for police in grup:
            kimlik = police["police_id"].strip()
            if kimlik in beklenen:
                policeler[kimlik], kararlar[kimlik] = (anahtar, police), beklenen[kimlik]

    durum = cikti.get("oneri_durumu")
    istenen = {"durum": "tamam", "degerlendirme_tarihi": bugun.isoformat(),
               "cumle_sayisi": len(veriler) + sum(k["karar"] is not None for k in kararlar.values())}
    if not isinstance(durum, dict):
        durum = {}
    for alan, deger in istenen.items():
        if type(durum.get(alan)) is not type(deger) or durum[alan] != deger:
            hatalar[f"{yol}.oneri_durumu.{alan}"] = f"beklenen {deger}, gelen {durum.get(alan)}"
    if durum.get("durum") != "tamam":
        return hatalar  # Cümleler henüz eklenmemiş; her satır için ayrı hata yazma.

    def denet(alan_yolu, oneri, veri, on=""):
        if sorunlar := cumleyi_denetle(oneri, veri):
            hatalar[alan_yolu] = on + "; ".join(sorunlar)
        if isinstance(oneri, str) and oneri.strip():
            metinler.setdefault(adsiz(oneri), []).append(alan_yolu)

    for sira, satir in enumerate(cikti["bolge_riskleri"]):
        anahtar = (satir.get("il_anahtari"), satir.get("ilce_anahtari")) if isinstance(satir, dict) else None
        if anahtar in veriler:
            denet(f"{yol}.bolge_riskleri[{sira}].police_onerisi", satir.get("police_onerisi"), veriler[anahtar],
                  "/".join(anahtar) + ": ")
    satirlar = cikti.get("teminat_kararlari")
    for sira, satir in enumerate(satirlar if isinstance(satirlar, list) else []):
        kimlik = satir.get("police_id") if isinstance(satir, dict) else None
        kimlik = kimlik.strip() if isinstance(kimlik, str) else None
        if kimlik not in kararlar:
            continue
        satir_yolu, karar = f"{yol}.teminat_kararlari[{sira}]", kararlar[kimlik]
        anahtar, police = policeler[kimlik]
        bitis = tarih_oku(police["bitis_tarihi"])
        for alan, deger in (("bitis_tarihi", bitis.isoformat()), ("suresi_dolmus", bitis < bugun)):
            if satir.get(alan) is not deger and (isinstance(deger, bool) or satir.get(alan) != deger):
                hatalar[f"{satir_yolu}.{alan}"] = f"{kimlik}: CSV ile uyuşmuyor (beklenen {deger})"
        if karar["karar"] is None:
            if satir.get("oneri") is not None:
                hatalar[f"{satir_yolu}.oneri"] = f"{kimlik}: Kasko için öneri yazılamaz"
        else:
            denet(f"{satir_yolu}.oneri", satir.get("oneri"), police_verisi(veriler[anahtar], police, karar, bugun), f"{kimlik}: ")
    for yollar in metinler.values():
        for tekrar in yollar[1:]:
            neden = f"{yollar[0]} ile aynı cümle, yalnız yer adı farklı olabilir"
            hatalar[tekrar] = f"{hatalar[tekrar]}; {neden}" if tekrar in hatalar else neden
    return hatalar
