"""TR61 v1: açıklanabilir, kalibre edilmemiş eğitim amaçlı risk endeksi."""
import math
from collections import defaultdict
if __package__:
    from .simulasyon import il_anahtari_uret, TR61_IL_ILCE_REHBERI
else:
    from simulasyon import il_anahtari_uret, TR61_IL_ILCE_REHBERI

WEIGHTS = {"pga": 30, "fault": 10, "density": 5, "frequency": 10, "maximum": 10,
           "mean": 5, "depth": 5, "energy": 10, "age": 10, "branch": 5}
BRANCH = {"Konut": 0.8, "İş Yeri": 1.0, "DASK": 1.0, "Kasko": 0.3, "Trafik": 0.0}


def bounded(value):
    return max(0.0, min(1.0, value))


def number(row, key, minimum=0):
    value = row.get(key)
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{key}: eksik veya geçersiz")
    value = float(value)
    if not math.isfinite(value) or value < minimum:
        raise ValueError(f"{key}: geçersiz")
    return value


class PolicyValidationError(ValueError):
    """Kullanıcı portföyü hatası."""


def validate_policies(policies, expected, allow_subset=False, *, require_premium=True):
    groups = defaultdict(list)
    seen = set()
    for p in policies:
        if not isinstance(p, dict):
            raise PolicyValidationError("Poliçe satırı nesne olmalı")
        for field in ("police_id", "il", "ilce", "il_anahtari", "police_turu"):
            if not isinstance(p.get(field), str) or not p[field].strip():
                raise PolicyValidationError(f"Eksik poliçe alanı: {field}")
        key = (il_anahtari_uret(p["il"]), il_anahtari_uret(p["ilce"]))
        if key not in expected or p["il_anahtari"] != key[0]:
            raise PolicyValidationError(f"Geçersiz poliçe ilçesi: {key}")
        pid = p["police_id"].strip()
        if pid in seen:
            raise PolicyValidationError("Mükerrer poliçe")
        seen.add(pid)
        if p["police_turu"] not in BRANCH:
            raise PolicyValidationError("Bilinmeyen poliçe türü")
        if p["police_turu"] in ("Konut", "İş Yeri", "DASK"):
            try:
                number(p, "bina_yasi")
            except (ValueError, TypeError) as exc:
                raise PolicyValidationError("Geçersiz bina yaşı") from exc
        if require_premium:
            try:
                number(p, "prim_tutari")
            except (ValueError, TypeError) as exc:
                raise PolicyValidationError("Geçersiz veya eksik TL prim tutarı") from exc
        groups[key].append(p)
    if not groups or (not allow_subset and set(groups) != expected):
        raise PolicyValidationError("Poliçe ilçe kapsamı eksik")
    return groups


def expected_districts():
    return {(il_anahtari_uret(il), il_anahtari_uret(d))
            for il, districts in TR61_IL_ILCE_REHBERI.items() for d in districts}


def hazards_by_district(hazards):
    expected = expected_districts()
    by_key = {}
    for h in hazards:
        key = (h["il_anahtari"], h["ilce_anahtari"])
        if key not in expected or key in by_key:
            raise ValueError(f"Geçersiz veya mükerrer tehlike ilçesi: {key}")
        by_key[key] = h
    if set(by_key) != expected:
        raise ValueError("43 ilçe tehlike kapsamı eksik")
    return by_key


def hazard_components(h):
    """Bir ilçenin sekiz normalize deprem ve fay bileşeni. Poliçe verisi kullanmaz."""
    count = number(h, "son_10_yil_deprem_sayisi")
    total = number(h, "deprem_sayisi")
    if count > total:
        raise ValueError("Deprem sayıları tutarsız")
    # Olay olmayan ilçede olay istatistiği uygulanmaz; tehlike katmanı korunur.
    return {
        "pga": bounded(number(h, "pga_475_g") / 0.8),
        "fault": 1 - bounded(number(h, "en_yakin_fay_km") / 50),
        "density": bounded(number(h, "fay_sayisi_25km") / 20),
        "frequency": bounded(math.log1p(count) / math.log1p(1000)),
        "maximum": bounded(number(h, "maks_buyukluk", -2) / 8) if total else 0,
        "mean": bounded(number(h, "ort_buyukluk", -2) / 8) if total else 0,
        "depth": 1 - bounded(number(h, "ort_derinlik_km") / 70) if total else 0,
        "energy": bounded((number(h, "toplam_sismik_enerji_log10", -10) - 8) / 10) if total else 0,
    }


def risk_components(h, rows):
    """V1 ve V2'nin on normalize risk bileşeni."""
    components = hazard_components(h)
    ages, branches = [], []
    for p in rows:
        branch = p["police_turu"]
        if branch not in BRANCH:
            raise ValueError("Bilinmeyen poliçe türü")
        branches.append(BRANCH[branch])
        if branch in ("Konut", "İş Yeri", "DASK"):
            ages.append(bounded(number(p, "bina_yasi") / 60))
    components["age"] = sum(ages) / len(ages) if ages else 0
    components["branch"] = sum(branches) / len(branches)
    return components


def district_scores(hazards, policies, *, allow_subset=False):
    by_key = hazards_by_district(hazards)
    groups = validate_policies(policies, expected_districts(), allow_subset)
    result = []
    for key in sorted(groups):
        h, rows = by_key[key], groups[key]
        components = risk_components(h, rows)
        risk = round(max(20, min(95, sum(WEIGHTS[k] * v for k, v in components.items()))), 1)
        coefficient = round(1 + risk * 0.0085, 2)
        base_mean = sum(number(p, "prim_tutari") for p in rows) / len(rows)
        recommendation = (
            "Deprem teminatı ve bina dayanımı öncelikli incelensin" if risk >= 65 else
            "Deprem teminatı ve mevcut limitler gözden geçirilsin" if risk >= 40 else
            "Mevcut teminatlar düzenli olarak gözden geçirilsin"
        )
        result.append({"ortalama_mevcut_prim_tl": round(base_mean, 2),
                       "ortalama_onerilen_prim_tl": round(base_mean * coefficient, 2),
                       "police_onerisi": recommendation,
                       "il_anahtari": key[0], "ilce_anahtari": key[1], "ilce": h["ilce"],
                       "risk_skoru": risk, "prim_katsayisi": round(1 + risk * 0.0085, 2),
                       "police_sayisi": len(rows), "model": "tr61-v1-taslak",
                       "bilesenler": components, "police_idleri": sorted(p["police_id"] for p in rows)})
    return result


def sensitivity_report(results, *, base_weights=None):
    """Her ağırlığı ayrı ayrı ±%20 değiştirip toplamı 100'e normalize et."""
    baseline = { (r["il_anahtari"], r["ilce_anahtari"]): r["risk_skoru"] for r in results }
    scenarios = []
    base_weights = WEIGHTS if base_weights is None else base_weights
    for component in base_weights:
        for factor in (0.8, 1.2):
            weights = dict(base_weights)
            weights[component] *= factor
            total = sum(weights.values())
            scores = {}
            for r in results:
                key = (r["il_anahtari"], r["ilce_anahtari"])
                raw = sum(100 * weights[k] / total * v for k, v in r["bilesenler"].items())
                scores[key] = round(max(20, min(95, raw)), 1)
            delta = [abs(scores[k] - baseline[k]) for k in baseline]
            scenarios.append({"component": component, "factor": factor,
                              "max_abs_delta": round(max(delta), 3),
                              "mean_abs_delta": round(sum(delta)/len(delta), 3),
                              "districts": [{"il": k[0], "ilce": k[1], "risk": scores[k],
                                             "delta": round(scores[k]-baseline[k], 3)} for k in sorted(scores)]})
    return scenarios
