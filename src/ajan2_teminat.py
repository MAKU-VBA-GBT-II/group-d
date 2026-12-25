"""TR61 v3: poliçe bazında artır / koru / azalt teminat kararı (#110)."""
import statistics
if __package__:
    from .ajan2_tr61 import PolicyValidationError, number
else:
    from ajan2_tr61 import PolicyValidationError, number

RULE = "teminat-puan-v1"
DECISION_TYPES = ("DASK", "Konut", "İş Yeri")
COVERAGE_COLUMNS = {"teminat_tutari", "deprem_teminati"}
INCREASE, KEEP, DECREASE = "artır", "koru", "azalt"
# (alt, üst): alt sınırın altı -1, üst sınırın üstü +1, arası 0.
RISK_BAND = (0.95, 1.05)
COVERAGE_BAND = (0.75, 1.25)
NEW_BUILDING, OLD_BUILDING = 10, 25


def band(value, low, high):
    return -1 if value < low else 1 if value > high else 0


def tr(value):
    return f"{value:.2f}".replace(".", ",")


def coverage(policy):
    try:
        value = number(policy, "teminat_tutari")
    except (TypeError, ValueError) as exc:
        raise PolicyValidationError("Geçersiz teminat tutarı") from exc
    if value <= 0:
        raise PolicyValidationError("Teminat tutarı pozitif olmalı")
    return value


def has_earthquake_cover(policy):
    value = policy.get("deprem_teminati")
    if value not in ("Evet", "Hayır"):
        raise PolicyValidationError("deprem_teminati Evet veya Hayır olmalı")
    if policy["police_turu"] == "DASK" and value == "Hayır":
        raise PolicyValidationError("DASK poliçesinde deprem_teminati Hayır olamaz")
    return value == "Evet"


def coverage_medians(groups):
    """43 ilçelik referans portföyde tür başına medyan teminat."""
    values = {kind: [] for kind in DECISION_TYPES}
    for rows in groups.values():
        for p in rows:
            if p["police_turu"] in values:
                values[p["police_turu"]].append(coverage(p))
    return {kind: statistics.median(v) if v else None for kind, v in values.items()}


def explain(kind, coefficient, age, ratio, points, reason):
    risk = {-1: "ortalamanın altında", 0: "ortalama düzeyde", 1: "ortalamanın üstünde"}[points["risk"]]
    building = {-1: "yeni", 0: "orta yaşlı", 1: "eski"}[points["bina_yasi"]]
    level = {-1: "düşük", 0: "orta", 1: "yüksek"}[points["teminat"]]
    text = (f"İlçe katsayısı {tr(coefficient)} ({risk}), bina {age:g} yaşında ({building}), teminat "
            f"{kind} medyanının {tr(ratio)} katı ({level}).")
    return text + {"deprem-teminati-yok": " Poliçede deprem teminatı yok.",
                   "dask-azaltilmaz": " DASK zorunlu sigorta olduğu için azaltma önerilmez."}.get(reason, "")


def decide(policy, coefficient, medians):
    """Tek poliçenin kararı. Trafik için None döner, Kasko'da yalnızca teminat varlığı bildirilir."""
    kind = policy["police_turu"]
    if kind == "Trafik":
        return None
    covered = has_earthquake_cover(policy)
    base = {"police_id": policy["police_id"], "police_turu": kind, "deprem_teminati": covered}
    if kind == "Kasko":
        return dict(base, karar=None, neden="kasko-teminat-kontrolu", gerekce=(
            "Kasko poliçesinde deprem teminatı " + ("var." if covered else "yok.")
            + " Bina riskine dayalı karar uygulanmaz."), girdiler=None, puanlar=None)

    age, amount = number(policy, "bina_yasi"), coverage(policy)
    ratio = round(amount / medians[kind], 2)  # Karşılaştırma yayımlanan oranla yapılır.
    points = {"risk": band(coefficient, *RISK_BAND),
              "bina_yasi": -1 if age <= NEW_BUILDING else 1 if age >= OLD_BUILDING else 0,
              "teminat": band(ratio, *COVERAGE_BAND)}
    total = points["risk"] + points["bina_yasi"] - points["teminat"]
    if not covered:
        decision, reason = INCREASE, "deprem-teminati-yok"
    elif total >= 2:
        decision, reason = INCREASE, "puan"
    elif total > -2:
        decision, reason = KEEP, "puan"
    elif kind == "DASK":
        decision, reason = KEEP, "dask-azaltilmaz"
    else:
        decision, reason = DECREASE, "puan"
    return dict(base, karar=decision, neden=reason,
                gerekce=explain(kind, coefficient, age, ratio, points, reason),
                girdiler={"prim_katsayisi": coefficient, "bina_yasi": age, "teminat_tutari": amount,
                          "tur_medyani": medians[kind], "teminat_orani": ratio},
                puanlar=dict(points, toplam=total))


def coverage_decisions(selected, coefficients, reference_groups):
    """Seçili portföyün kararları ve özeti. Medyanlar 43 ilçelik referanstan gelir."""
    medians = coverage_medians(reference_groups)
    decisions = []
    for key in sorted(selected):
        for policy in sorted(selected[key], key=lambda p: p["police_id"]):
            row = decide(policy, coefficients[key], medians)
            if row:
                decisions.append(dict(il_anahtari=key[0], ilce_anahtari=key[1], **row))
    count = {k: sum(d["karar"] == k for d in decisions) for k in (INCREASE, KEEP, DECREASE)}
    summary = {"kural": RULE, "tur_medyanlari": medians, "artir": count[INCREASE], "koru": count[KEEP],
               "azalt": count[DECREASE],
               "kasko_deprem_teminati_var": sum(d["karar"] is None and d["deprem_teminati"] for d in decisions),
               "kasko_deprem_teminati_yok": sum(d["karar"] is None and not d["deprem_teminati"] for d in decisions),
               "trafik_kapsam_disi": sum(p["police_turu"] == "Trafik" for rows in selected.values() for p in rows)}
    return decisions, summary
