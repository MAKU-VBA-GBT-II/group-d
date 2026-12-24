"""TR61 v2 educational exposure index; v1 remains available."""
import csv
import math
from pathlib import Path
if __package__:
    from .ajan2_tr61 import district_scores, WEIGHTS, number, sensitivity_report
    from .simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret
else:
    from ajan2_tr61 import district_scores, WEIGHTS, number, sensitivity_report
    from simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret

MODEL = "tr61-v2-taslak"
PREMIUM_RULE = "csv-sirali"  # Ajan 3 denetimi bu kurala göre yapar.
SOURCE = "https://veriportali.tuik.gov.tr/tr/databrowser/tuik/categories/11/11_1/11_1_1/TR%2CDF_ADNKS_T22%2C1.1"
DEFAULT_POPULATION = Path(__file__).resolve().parents[1] / "data/tr61-nufus-2025.csv"

def load_population(path=DEFAULT_POPULATION):
    expected = {(il_anahtari_uret(il), il_anahtari_uret(d))
                for il, ds in TR61_IL_ILCE_REHBERI.items() for d in ds}
    result = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        fields = ["il_anahtari", "ilce_anahtari", "deger", "referans_yili", "kaynak_url"]
        if reader.fieldnames != fields:
            raise ValueError("Nüfus CSV başlıkları geçersiz")
        for row in reader:
            key = (row["il_anahtari"], row["ilce_anahtari"])
            if None in row or None in row.values() or key not in expected or key in result:
                raise ValueError("Nüfus ilçesi geçersiz veya mükerrer")
            if not row["deger"].isascii() or not row["deger"].isdigit() or int(row["deger"]) <= 0:
                raise ValueError("Nüfus pozitif tam sayı olmalı")
            if row["referans_yili"] != "2025" or row["kaynak_url"] != SOURCE:
                raise ValueError("Nüfus yılı veya kaynağı geçersiz")
            result[key] = int(row["deger"])
    if set(result) != expected:
        raise ValueError("43 ilçe nüfusu zorunlu")
    return result

def premium_mean(values):
    """V2'de Python 3.11 ile aynı sırada topla. 3.12+ sum farklı sonuç verebilir."""
    total = 0.0
    for value in values:
        total += value
    return total / len(values)


BRANCH_ADVICE = {
    "DASK": ("DASK poliçesinin geçerliliği ve beyan bilgileri kontrol edilsin.",
             "DASK beyan bilgileri ve güncel teminat limiti gözden geçirilsin.",
             "DASK geçerliliği ve bina dayanımı öncelikli incelensin."),
    "Konut": ("Konut poliçesinin mevcut teminatları düzenli gözden geçirilsin.",
              "Konut poliçesinde deprem ek teminatı ve limitler gözden geçirilsin.",
              "Konut deprem ek teminatı, limitler ve bina dayanımı öncelikli incelensin.")
}
GENERAL_ADVICE = ("Mevcut teminatlar düzenli olarak gözden geçirilsin",
                  "Deprem teminatı ve mevcut limitler gözden geçirilsin",
                  "Deprem teminatı ve bina dayanımı öncelikli incelensin")


def recommendations(risk):
    """İlçe riskine göre (karma öneri, branş önerileri)."""
    level = 2 if risk >= 65 else 1 if risk >= 40 else 0
    return GENERAL_ADVICE[level], {b: texts[level] for b, texts in BRANCH_ADVICE.items()}


def branch_summary(rows, branch, risk, coefficient):
    values = [number(p, "prim_tutari") for p in rows if p["police_turu"] == branch]
    if not values:
        return dict(police_sayisi=0, ortalama_mevcut_prim_tl=None,
                    ortalama_onerilen_prim_tl=None, police_onerisi=None)
    mean = premium_mean(values)
    if not math.isfinite(mean * coefficient):
        raise ValueError("Prim sonlu olmalı")
    return dict(police_sayisi=len(values), ortalama_mevcut_prim_tl=round(mean,2),
                ortalama_onerilen_prim_tl=round(mean*coefficient,2),
                police_onerisi=recommendations(risk)[1][branch])

def district_scores_v2(hazards, policies, *, allow_subset=False, population_path=DEFAULT_POPULATION):
    population = load_population(population_path)
    denominator = math.log1p(max(population.values()))
    results = district_scores(hazards, policies, allow_subset=allow_subset)
    for row in results:
        key = (row["il_anahtari"], row["ilce_anahtari"])
        n = math.log1p(population[key])/denominator
        raw = sum(WEIGHTS[k]*v for k,v in row["bilesenler"].items())
        risk = round(max(20,min(95,0.9*raw+10*n)),1)
        coefficient = round(1+risk*0.0085,2)
        rows = [p for p in policies if (il_anahtari_uret(p["il"]),il_anahtari_uret(p["ilce"])) == key]
        mean = premium_mean([number(p, "prim_tutari") for p in rows])
        if not math.isfinite(mean*coefficient):
            raise ValueError("Prim sonlu olmalı")
        row.update(model=MODEL, risk_skoru=risk, prim_katsayisi=coefficient,
                   ortalama_mevcut_prim_tl=round(mean, 2),
                   ortalama_onerilen_prim_tl=round(mean*coefficient,2),
                   police_onerisi=recommendations(risk)[0],
                   nufus=dict(deger=population[key], referans_yili=2025, kaynak_url=SOURCE,
                              normalize_deger=n, agirlik=10, risk_katkisi=10*n),
                   branslar={b.lower():branch_summary(rows,b,risk,coefficient) for b in ("DASK","Konut")})
    return results


def sensitivity_report_v2(results):
    """11 ağırlığı tek tek değiştirir, temel satırları değiştirmez."""
    weights = {k: 0.9 * w for k, w in WEIGHTS.items()}
    weights["nufus"] = 10
    rows = [dict(r, bilesenler={**r["bilesenler"], "nufus": r["nufus"]["normalize_deger"]})
            for r in results]
    return sensitivity_report(rows, base_weights=weights)


if __name__ == "__main__":
    import json
    import sys

    with open(sys.argv[1], encoding="utf-8") as file:
        rows = json.load(file)["payload"]["output"]["bolge_riskleri"]
    print("Bileşen | Çarpan | En büyük mutlak fark | Ortalama mutlak fark")
    print("---|---:|---:|---:")
    for s in sensitivity_report_v2(rows):
        print(f"{s['component']} | {s['factor']} | {s['max_abs_delta']} | {s['mean_abs_delta']}")
