"""TR61 v3: TL fiyatı olmayan, 43 ilçe ortalaması 1 olan göreli katsayı (#112)."""
import csv
import math
from pathlib import Path
if __package__:
    from .ajan2_teminat import COVERAGE_COLUMNS, coverage_decisions
    from .ajan2_tr61 import (WEIGHTS, PolicyValidationError, expected_districts,
                             hazard_components, hazards_by_district, validate_policies)
    from .ajan2_tr61_v2 import DEFAULT_POPULATION, SOURCE, load_population
else:
    from ajan2_teminat import COVERAGE_COLUMNS, coverage_decisions
    from ajan2_tr61 import (WEIGHTS, PolicyValidationError, expected_districts,
                            hazard_components, hazards_by_district, validate_policies)
    from ajan2_tr61_v2 import DEFAULT_POPULATION, SOURCE, load_population

MODEL = "tr61-v3-taslak"
METHOD = "ilce-riski / 43-ilce-ortalama-riski"
# Bina yaşı ve poliçe türü sentetik portföyden gelir, bu yüzden riske girmez.
# Kalan sekiz bileşenin 85 puanı orantılı olarak 100'e tamamlanır.
HAZARD_WEIGHTS = {k: v for k, v in WEIGHTS.items() if k not in ("age", "branch")}
SCALE = 100 / sum(HAZARD_WEIGHTS.values())
DEFAULT_PORTFOLIO = Path(__file__).resolve().parents[1] / "data/policeler-tr61.csv"
REQUIRED_COLUMNS = {"police_id", "il", "ilce", "il_anahtari", "police_turu", "bina_yasi"} | COVERAGE_COLUMNS


def read_policies(path):
    """Poliçe CSV'sini oku. prim_tutari zorunlu değildir, varsa atılır."""
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            headers = reader.fieldnames or []
            if not REQUIRED_COLUMNS.issubset(headers) or len(set(headers)) != len(headers):
                raise PolicyValidationError("CSV başlıkları eksik veya mükerrer")
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise PolicyValidationError("Poliçe CSV okunamadı") from exc
    if any(None in row or None in row.values() for row in rows):
        raise PolicyValidationError("CSV satır uzunluğu geçersiz")
    for row in rows:
        row.pop("prim_tutari", None)
    return rows


def by_id(rows):
    return {p["police_id"].strip(): p for p in rows}


def reference_portfolio(policies, *, allow_subset=False, reference_policies=None, default_policies=None):
    """(seçili gruplar, 43 ilçenin grupları, her grubun kaynağı) döndür.

    Her ilçenin poliçeleri sırasıyla seçili portföyden, yüklenen portföyün süzülmemiş
    halinden, yoksa varsayılan portföyden alınır.
    """
    expected = expected_districts()
    if default_policies is None:
        default_policies = read_policies(DEFAULT_PORTFOLIO)

    selected = validate_policies(policies, expected, allow_subset, require_premium=False)
    uploaded = (validate_policies(reference_policies, expected, True, require_premium=False)
                if reference_policies else {})
    for key, rows in selected.items():
        if uploaded and by_id(uploaded.get(key, [])) != by_id(rows):
            raise PolicyValidationError(f"Seçili portföy referans portföyle uyuşmuyor: {key}")
    defaults = validate_policies(default_policies, expected, require_premium=False)
    groups, origins = {}, {}
    for name, layer in (("varsayilan", defaults), ("yuklenen", uploaded), ("secili", selected)):
        groups.update(layer)
        origins.update(dict.fromkeys(layer, name))
    return selected, groups, origins


def district_scores_v3(hazards, policies, *, population_path=DEFAULT_POPULATION, **portfolio):
    """(ilçe satırları, katsayı referansı) döndür. Referans her zaman 43 ilçedir."""
    results, reference, _, _ = analyze_v3(hazards, policies, population_path=population_path, **portfolio)
    return results, reference


def analyze_v3(hazards, policies, *, population_path=DEFAULT_POPULATION, **portfolio):
    """(ilçe satırları, katsayı referansı, teminat kararları, teminat özeti) döndür."""
    by_key = hazards_by_district(hazards)
    population = load_population(population_path)
    denominator = math.log1p(max(population.values()))
    selected, groups, origins = reference_portfolio(policies, **portfolio)

    computed = {}
    for key in sorted(by_key):
        components = hazard_components(by_key[key])
        n = math.log1p(population[key]) / denominator
        raw = SCALE * math.fsum(HAZARD_WEIGHTS[k] * v for k, v in components.items())
        # Önce 9 basamak: son bitteki toplama farkı bir ondalıklı riski değiştirmesin.
        risk = round(round(max(20, min(95, 0.9 * raw + 10 * n)), 9), 1)
        computed[key] = (origins[key], components, n, risk)

    # fsum: toplama sırasından ve Python sürümünden bağımsız.
    mean = math.fsum(c[3] for c in computed.values()) / len(computed)
    # Riskin her parçadan aldığı puan. Nedenler, 43 ilçe ortalamasından en çok ayrılan parçalardır.
    points = {key: dict({k: 0.9 * SCALE * HAZARD_WEIGHTS[k] * v for k, v in c[1].items()}, nufus=10 * c[2])
              for key, c in computed.items()}
    usual = {k: math.fsum(p[k] for p in points.values()) / len(points) for k in next(iter(points.values()))}
    results = []
    for key in sorted(selected):
        _, components, n, risk = computed[key]
        rows = selected[key]
        difference = {k: round(v - usual[k], 3) for k, v in points[key].items()}
        reasons = sorted(difference, key=lambda k: (-abs(difference[k]), k))[:3]
        results.append({
            "il_anahtari": key[0], "ilce_anahtari": key[1], "ilce": by_key[key]["ilce"],
            "model": MODEL, "risk_skoru": risk, "prim_katsayisi": round(risk / mean, 2),
            "police_sayisi": len(rows), "police_onerisi": None, "bilesenler": components,
            "risk_nedenleri": [{"bilesen": k, "fark": difference[k]} for k in reasons],
            "police_idleri": sorted(p["police_id"] for p in rows),
            "nufus": dict(deger=population[key], referans_yili=2025, kaynak_url=SOURCE,
                          normalize_deger=n, agirlik=10, risk_katkisi=10 * n),
            "branslar": {b.lower(): dict(police_sayisi=sum(p["police_turu"] == b for p in rows))
                         for b in ("DASK", "Konut")},
        })
    reference = {
        "yontem": METHOD, "ilce_sayisi": len(computed), "ortalama_risk": mean,
        "ilce_riskleri": [{"il_anahtari": k[0], "ilce_anahtari": k[1], "risk_skoru": c[3], "portfoy": c[0]}
                          for k, c in computed.items()],
    }
    coefficients = {(r["il_anahtari"], r["ilce_anahtari"]): r["prim_katsayisi"] for r in results}
    return results, reference, *coverage_decisions(selected, coefficients, groups)
