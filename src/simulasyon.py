#!/usr/bin/env python3
"""
Emin Sigorta (Grup D) — Sentetik Portföy Poliçe ve Bölgesel Simülasyon Motoru
Sürüm: 2.0 (Çok Ajanlı Şirket Programı - Senaryo Genişletme)

AFAD, Kandilli Rasathanesi ve TR61 sismik tehlike kaynaklarıyla entegrasyona uygun;
il/ilçe bazlı, ortak il anahtarı (il_anahtari) üreten, dış parametre desteğine
(il listesi ve satır sayısı) ve sabit tohuma (SEED=42) sahip simülasyon betiği.

Not (#112): Sentetik poliçe fiyatı (`prim_tutari`) kaldırılmıştır; program
yalnız ortalaması 1 olan göreli katsayı hesaplar.

Varsayılan çıktı: data/policeler.csv
"""

import argparse
import csv
import random
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict

# ── Sabit Tohum ──────────────────────────────────────────────────────────────
DEFAULT_SEED = 42
DEFAULT_SATIR_SAYISI = 250

# ── İl ve İlçe Referans Veritabanı ──────────────────────────────────────────
# Özellikle deprem ve afet risk analizi senaryosunda AFAD ve MGM verileriyle
# doğrudan örtüşen 81 il ve kritik sismik/meteorolojik ilçeler
IL_ILCE_REHBERI: Dict[str, List[str]] = {
    "İstanbul": ["Kadıköy", "Beşiktaş", "Üsküdar", "Bakırköy", "Avcılar", "Maltepe", "Kartal", "Sarıyer", "Fatih", "Pendik"],
    "Ankara": ["Çankaya", "Keçiören", "Yenimahalle", "Mamak", "Etimesgut", "Sincan"],
    "İzmir": ["Konak", "Karşıyaka", "Bornova", "Buca", "Bayraklı", "Çiğli", "Seferihisar", "Urla"],
    "Kocaeli": ["İzmit", "Gebze", "Gölcük", "Körfez", "Derince", "Kartepe"],
    "Kahramanmaraş": ["Onikişubat", "Dulkadiroğlu", "Elbistan", "Pazarcık", "Afşin", "Göksun", "Türkoğlu"],
    "Hatay": ["Antakya", "İskenderun", "Defne", "Samandağ", "Kırıkhan", "Dörtyol", "Arsuz"],
    "Malatya": ["Battalgazi", "Yeşilyurt", "Doğanşehir", "Akçadağ"],
    "Gaziantep": ["Şahinbey", "Şehitkamil", "Nizip", "İslahiye", "Nurdağı"],
    "Adana": ["Seyhan", "Çukurova", "Yüreğir", "Ceyhan", "Kozan"],
    "Bursa": ["Osmangazi", "Nilüfer", "Yıldırım", "Gemlik", "Mudanya", "İnegöl"],
    "Antalya": ["Muratpaşa", "Kepez", "Konyaaltı", "Alanya", "Manavgat"],
    "Muğla": ["Bodrum", "Fethiye", "Marmaris", "Menteşe", "Milas"],
    "Çanakkale": ["Merkez", "Biga", "Çan", "Gelibolu", "Ayvacık"],
    "Balıkesir": ["Karesi", "Altıeylül", "Bandırma", "Edremit", "Ayvalık"],
    "Sakarya": ["Adapazarı", "Serdivan", "Erenler", "Hendek", "Akyazı"],
    "Düzce": ["Merkez", "Akçakoca", "Kaynaşlı", "Gölyaka", "Çilimli"],
    "Yalova": ["Merkez", "Çiftlikköy", "Çınarcık", "Altınova"],
    "Bingöl": ["Merkez", "Genç", "Karlıova", "Solhan"],
    "Elazığ": ["Merkez", "Kovancılar", "Karakoçan", "Sivrice", "Maden"],
    "Diyarbakır": ["Bağlar", "Kayapınar", "Sur", "Yenişehir", "Ergani"],
    "Şanlıurfa": ["Haliliye", "Eyyübiye", "Karaköprü", "Siverek", "Birecik"],
    "Samsun": ["İlkadım", "Atakum", "Canik", "Bafra", "Çarşamba"],
    "Trabzon": ["Ortahisar", "Akçaabat", "Yomra", "Vakfıkebir"],
    "Konya": ["Selçuklu", "Meram", "Karatay", "Ereğli", "Akşehir"],
    "Kayseri": ["Melikgazi", "Kocasinan", "Talas", "Develi"],
    "Eskişehir": ["Tepebaşı", "Odunpazarı", "Sivrihisar"],
    "Denizli": ["Pamukkale", "Merkezefendi", "Çivril", "Acıpayam"],
    "Mersin": ["Yenişehir", "Akdeniz", "Mezitli", "Toroslar", "Tarsus"],
    "Tekirdağ": ["Süleymanpaşa", "Çorlu", "Çerkezköy", "Şarköy"],
    "Van": ["İpekyolu", "Tuşba", "Edremit", "Erciş"],
}

TR61_IL_ILCE_REHBERI = {
    "Antalya": [
        "Akseki",
        "Aksu",
        "Alanya",
        "Demre",
        "Döşemealtı",
        "Elmalı",
        "Finike",
        "Gazipaşa",
        "Gündoğmuş",
        "İbradı",
        "Kaş",
        "Kemer",
        "Kepez",
        "Konyaaltı",
        "Korkuteli",
        "Kumluca",
        "Manavgat",
        "Muratpaşa",
        "Serik"
    ],
    "Burdur": [
        "Ağlasun",
        "Altınyayla",
        "Bucak",
        "Çavdır",
        "Çeltikçi",
        "Gölhisar",
        "Karamanlı",
        "Kemer",
        "Merkez",
        "Tefenni",
        "Yeşilova"
    ],
    "Isparta": [
        "Aksu",
        "Atabey",
        "Eğirdir",
        "Gelendost",
        "Gönen",
        "Keçiborlu",
        "Merkez",
        "Senirkent",
        "Sütçüler",
        "Şarkikaraağaç",
        "Uluborlu",
        "Yalvaç",
        "Yenişarbademli"
    ]
}

POLICE_TURLERI = [
    "Konut",
    "İş Yeri",
    "DASK",
    "Kasko",
    "Trafik",
]

# Branş bazlı varsayılan teminat sınırları (TL) — Issue #112 gereği prim_tutari üretilmez
BRANS_LIMITLERI = {
    "Konut":   {"teminat": (500_000, 5_000_000)},
    "İş Yeri": {"teminat": (1_000_000, 15_000_000)},
    "DASK":    {"teminat": (300_000, 1_500_000)},
    "Kasko":   {"teminat": (250_000, 2_500_000)},
    "Trafik":  {"teminat": (100_000, 500_000)},
}


# ── İl ve Karakter Normalizasyonu (AFAD / MGM Uyumu) ─────────────────────────

def il_anahtari_uret(metin: str) -> str:
    """
    Türkçe karakter ve büyük/küçük harf (özellikle İ/ı) farklılıklarını ortadan kaldırarak
    AFAD, Kandilli ve MGM kayıtlarıyla %100 örtüşen standart bir ortak anahtar üretir.

    Örnekler:
      'İstanbul'      -> 'ISTANBUL'
      'İZMİR'         -> 'IZMIR'
      'Kahramanmaraş' -> 'KAHRAMANMARAS'
      'Diyarbakır'    -> 'DIYARBAKIR'
      'Çanakkale'     -> 'CANAKKALE'
    """
    if not metin or not isinstance(metin, str):
        return ""

    # 1. Aşama: İ ve ı harflerini standart I karakterine eşitle
    m = metin.replace("İ", "I").replace("i", "I").replace("ı", "I").replace("I", "I")

    # 2. Aşama: Diğer Türkçe karakterleri ASCII büyük harfe çevir
    tr_tablo = str.maketrans({
        "ç": "C", "Ç": "C",
        "ğ": "G", "Ğ": "G",
        "ö": "O", "Ö": "O",
        "ş": "S", "Ş": "S",
        "ü": "U", "Ü": "U",
    })
    m = m.translate(tr_tablo).strip().upper()

    # 3. Aşama: Fazla boşlukları veya tireleri temizle
    m = re.sub(r"[\s\-]+", "_", m)
    return m


def rastgele_tarih(baslangic: datetime, bitis: datetime) -> str:
    """Belirtilen iki tarih arasında rastgele YYYY-MM-DD biçiminde tarih üretir."""
    delta = (bitis - baslangic).days
    gun = random.randint(0, delta)
    return (baslangic + timedelta(days=gun)).strftime("%Y-%m-%d")


# ── Sentetik Veri Simülasyonu ────────────────────────────────────────────────

def police_uret(
    satir_sayisi: int = DEFAULT_SATIR_SAYISI,
    secili_iller: Optional[List[str]] = None,
    seed: int = DEFAULT_SEED,
    tr61: bool = False,
) -> List[Dict]:
    """
    Senaryoya uygun sentetik sigorta poliçeleri üretir (#112: prim_tutari içermez).

    Parametreler:
      satir_sayisi: Üretilecek toplam satır sayısı (varsayılan: 250).
      secili_iller: Filtreleme yapılacak il listesi. Verilmezse tüm referans iller kullanılır.
      seed: Tekrarlanabilirliği sağlayan rastgele tohum (varsayılan: 42).
      tr61: True ise 43 TR61 ilçesinin tamamını kapsayan portföy üretilir.
    """
    random.seed(seed)
    if tr61 and secili_iller:
        raise ValueError('TR61 modunda il filtresi kullanmayın.')

    # İl listesini belirle
    if tr61:
        kullanilabilir_rehber = TR61_IL_ILCE_REHBERI
    elif secili_iller:
        # Gelen il isimlerini rehberdeki eşleşenlerle eşle
        istenen_anahtarlar = {il_anahtari_uret(il): il for il in secili_iller}
        kullanilabilir_rehber = {
            il: ilceler
            for il, ilceler in IL_ILCE_REHBERI.items()
            if il_anahtari_uret(il) in istenen_anahtarlar
        }
        # Eğer özel girilen il listede yoksa tekil olarak ekle
        for il in secili_iller:
            k = il_anahtari_uret(il)
            if not any(il_anahtari_uret(var_il) == k for var_il in kullanilabilir_rehber):
                kullanilabilir_rehber[il] = ["Merkez"]
    else:
        kullanilabilir_rehber = IL_ILCE_REHBERI

    mevcut_iller = list(kullanilabilir_rehber.keys())
    zorunlu_ilceler = [(il, ilce) for il, ilceler in kullanilabilir_rehber.items() for ilce in ilceler] if tr61 else []
    if satir_sayisi < len(zorunlu_ilceler):
        raise ValueError('TR61 için en az 43 poliçe gerekir.')
    if tr61:
        random.shuffle(zorunlu_ilceler)

    baslangic_donemi = datetime(2024, 1, 1)
    bitis_donemi = datetime(2026, 11, 25)

    satirlar: List[Dict] = []

    for i in range(1, satir_sayisi + 1):
        police_id = f"POL-{i:05d}"
        if tr61:
            il, ilce = zorunlu_ilceler[(i - 1) % len(zorunlu_ilceler)]
        else:
            il = random.choice(mevcut_iller)
            ilce = random.choice(kullanilabilir_rehber[il])
        il_anahtari = il_anahtari_uret(il)
        police_turu = random.choice(POLICE_TURLERI)

        # Teminat tutarı belirleme (#112 gereği sentetik prim_tutari üretilmez)
        t_alt, t_ust = BRANS_LIMITLERI[police_turu]["teminat"]
        teminat_tutari = round(random.uniform(t_alt, t_ust), 2)
        random.random()  # eski prim çekiminin yeri, diğer sütunlar değişmesin

        # Tarihler
        baslangic_tarihi = rastgele_tarih(baslangic_donemi, bitis_donemi)
        bas_dt = datetime.strptime(baslangic_tarihi, "%Y-%m-%d")
        bitis_tarihi = (bas_dt + timedelta(days=365)).strftime("%Y-%m-%d")

        # Ek senaryo alanları: bina yaşı ve deprem teminatı
        if police_turu in ("Konut", "İş Yeri", "DASK"):
            bina_yasi = random.randint(1, 40)
            if police_turu == "DASK":
                deprem_teminati = "Evet"
            else:
                deprem_teminati = "Evet" if random.random() < 0.85 else "Hayır"
        else:
            bina_yasi = ""  # Araç sigortalarında bina yaşı uygulanmaz
            deprem_teminati = "Evet" if (police_turu == "Kasko" and random.random() < 0.70) else "Hayır"

        satirlar.append({
            "police_id": police_id,
            "il": il,
            "ilce": ilce,
            "il_anahtari": il_anahtari,
            "police_turu": police_turu,
            "teminat_tutari": teminat_tutari,
            "baslangic_tarihi": baslangic_tarihi,
            "bitis_tarihi": bitis_tarihi,
            "bina_yasi": bina_yasi,
            "deprem_teminati": deprem_teminati,
        })

    return satirlar


# ── CSV Yazımı ───────────────────────────────────────────────────────────────

def csv_yaz(satirlar: List[Dict], dosya_yolu: str = "data/policeler.csv") -> str:
    """Verilen poliçe satırlarını BOM'suz UTF-8 kodlamasıyla CSV dosyasına kaydeder."""
    hedef = Path(dosya_yolu)
    hedef.parent.mkdir(parents=True, exist_ok=True)

    alanlar = [
        "police_id",
        "il",
        "ilce",
        "il_anahtari",
        "police_turu",
        "teminat_tutari",
        "baslangic_tarihi",
        "bitis_tarihi",
        "bina_yasi",
        "deprem_teminati",
    ]

    with open(hedef, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=alanlar)
        writer.writeheader()
        writer.writerows(satirlar)

    print(f"[OK] {len(satirlar)} poliçe kaydı oluşturuldu -> {hedef.resolve()}")
    return str(hedef.resolve())


# ── Komut Satırı Arayüzü (CLI) ───────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Emin Sigorta — Sentetik Poliçe ve Bölgesel Simülasyon Motoru (Sürüm 2)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Örnek Kullanımlar:
  # 1. Varsayılan veri seti üretimi (250 satır, SEED=42, data/policeler.csv):
  python src/simulasyon.py

  # 2. Belirli illere göre simülasyon:
  python src/simulasyon.py --iller "Kocaeli,Kahramanmaraş,İzmir"

  # 3. 43 TR61 ilçesini kapsayan portföy üretimi:
  python src/simulasyon.py --tr61 --cikti data/policeler-tr61.csv

  # 4. Özel çıktı yolu, satır sayısı ve özel tohum:
  python src/simulasyon.py --adet 500 --cikti data/ozel-policeler.csv --tohum 99
        """,
    )
    parser.add_argument(
        "--adet", "--satir-sayisi",
        dest="adet",
        type=int,
        default=DEFAULT_SATIR_SAYISI,
        help=f"Üretilecek poliçe adedi (varsayılan: {DEFAULT_SATIR_SAYISI})",
    )
    parser.add_argument(
        "--iller",
        type=str,
        default=None,
        help="Simülasyona dahil edilecek virgülle ayrılmış il listesi (Örn: 'İstanbul,İzmir,Kahramanmaraş')",
    )
    parser.add_argument(
        "--tohum", "--seed",
        dest="tohum",
        type=int,
        default=DEFAULT_SEED,
        help=f"Rastgele tohum değeri (varsayılan: {DEFAULT_SEED})",
    )
    parser.add_argument(
        "--cikti", "--output",
        dest="cikti",
        type=str,
        default="data/policeler.csv",
        help="Çıktı CSV dosya yolu (varsayılan: data/policeler.csv)",
    )

    parser.add_argument('--tr61', action='store_true', help='43 TR61 ilçesini kapsayan sentetik portföy')
    args = parser.parse_args()

    # İl listesini ayrıştır
    secili_iller = None
    if args.iller:
        secili_iller = [il.strip() for il in args.iller.split(",") if il.strip()]

    veriler = police_uret(
        satir_sayisi=args.adet,
        secili_iller=secili_iller,
        seed=args.tohum,
        tr61=args.tr61,
    )

    csv_yaz(veriler, args.cikti)


if __name__ == "__main__":
    main()
