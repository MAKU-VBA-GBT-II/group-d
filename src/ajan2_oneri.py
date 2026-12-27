"""TR61 v3: ajanın yazacağı teminat önerileri için bilgi hazırlar, cümleleri denetler, çıktıya ekler (#111).

    hazirla  KLASOR/bilgi_1.json, bilgi_2.json, ... dosyalarını yazar
    denetle  ajanın yazdığı KLASOR/cumle_N.json dosyasını denetler
    ekle     bütün parçaları denetler ve Ajan 2 çıktısına ekler

Kurallar: skills/ajan2-teminat-onerisi/SKILL.md, docs/tr61-oneri-sozlesmesi.md
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
if __package__:
    from .ajan2_teminat import DECREASE, INCREASE, KEEP
    from .ajan2_tr61 import PolicyValidationError, expected_districts, hazards_by_district, validate_policies
    from .ajan2_tr61_v3 import MODEL, read_policies
else:
    from ajan2_teminat import DECREASE, INCREASE, KEEP
    from ajan2_tr61 import PolicyValidationError, expected_districts, hazards_by_district, validate_policies
    from ajan2_tr61_v3 import MODEL, read_policies

# Bazı ACP araçları dosyayı yazarken olay göndermez. Küçük parça, sessizlik zaman aşımını önler.
DISTRICTS_PER_PART = 4
MAX_SENTENCES, MAX_LENGTH, MAX_SAME_PATTERN = 3, 420, 3
MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


# --- Bilgiler ---------------------------------------------------------------

def rounded(value, digits):
    """Türkçe ondalıklı metin. Yarım değer yukarı yuvarlanır (48,45 -> 48,5)."""
    step = Decimal(1).scaleb(-digits)
    return str(Decimal(str(round(value, 4))).quantize(step, ROUND_HALF_UP)).replace(".", ",")


def distance(km):
    return rounded(km, 0 if km >= 10 else 1) + " km"


def long_date(value):
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def percent(ratio):
    return round((ratio - 1) * 100)


def versus(ratio, base):
    p = percent(ratio)
    return f"{base} düzeyinde" if p == 0 else f"{base}nın %{abs(p)} {'üstünde' if p > 0 else 'altında'}"


def end_date(policy):
    try:
        return date.fromisoformat(policy["bitis_tarihi"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PolicyValidationError("Geçersiz veya eksik bitis_tarihi") from exc


def reason_text(name, h):
    quakes = {"maximum": ("kayıtlı en büyük deprem ", "maks_buyukluk", 1, ""),
              "mean": ("kayıtlı depremlerin ortalama büyüklüğü ", "ort_buyukluk", 1, ""),
              "depth": ("kayıtlı depremlerin ortalama derinliği ", "ort_derinlik_km", 0, " km")}
    if name in quakes:
        before, field, digits, after = quakes[name]
        return before + rounded(h[field], digits) + after if h["deprem_sayisi"] else "kayıtlı deprem yok"
    return {"pga": f"beklenen yer ivmesi (PGA) {rounded(h['pga_475_g'], 2)} g",
            "fault": f"en yakın fay {distance(h['en_yakin_fay_km'])} uzakta",
            "density": f"25 km içinde {h['fay_sayisi_25km']} fay",
            "frequency": f"son 10 yılda {h['son_10_yil_deprem_sayisi']} deprem",
            "energy": "kayıtlı depremlerin toplam enerjisi",
            "nufus": "ilçe nüfusu"}[name]


def district_facts(row, h, mean_risk, policies, decisions, today):
    expired = sum(end_date(p) < today for p in policies)
    count = {k: sum(d["karar"] == k for d in decisions) for k in (INCREASE, KEEP, DECREASE)}
    uncovered = sum(d["karar"] is not None and not d["deprem_teminati"] for d in decisions)
    facts = {
        "ilce": h["ilce"], "il": h["il"],
        "katsayi": rounded(row["prim_katsayisi"], 2),
        "katsayi_yorumu": versus(row["prim_katsayisi"], "ortalama"),
        "risk": rounded(row["risk_skoru"], 1), "ortalama_risk": rounded(mean_risk, 1),
        "en_yakin_fay": distance(h["en_yakin_fay_km"]),
        "son_10_yildaki_deprem": h["son_10_yil_deprem_sayisi"],
        "kayitli_deprem": h["deprem_sayisi"],
        "en_buyuk_deprem": rounded(h["maks_buyukluk"], 1) if h["deprem_sayisi"] else None,
        "nedenler": [{"bilgi": reason_text(r["bilesen"], h),
                      "etki": "riski ortalamaya göre " + ("yükseltiyor" if r["fark"] > 0 else "düşürüyor")}
                     for r in row["risk_nedenleri"]],
        "policeler": {"toplam": len(policies), "suresi_dolmus": expired, "artir": count[INCREASE],
                      "koru": count[KEEP], "azalt": count[DECREASE], "deprem_teminati_olmayan_bina": uncovered},
    }
    numbers = {
        "km": [h["en_yakin_fay_km"]], "derinlik": [h["ort_derinlik_km"]] if h["deprem_sayisi"] else [],
        "deprem": [h["son_10_yil_deprem_sayisi"], h["deprem_sayisi"]],
        "son10": [h["son_10_yil_deprem_sayisi"]],
        "fay": [h["fay_sayisi_25km"]], "g": [h["pga_475_g"]],
        "yuzde": [abs(percent(row["prim_katsayisi"]))],
        "police": list(facts["policeler"].values()),
        "diger": [row["prim_katsayisi"], row["risk_skoru"], mean_risk]
                 + ([h["maks_buyukluk"], h["ort_buyukluk"]] if h["deprem_sayisi"] else []),
    }
    check = {"sayac": facts["policeler"], "tur": None, "karar": None, "sayilar": numbers, "katsayi": row["prim_katsayisi"], "oran": None,
             "bitis": None, "dolmus": expired > 0, "teminatsiz": uncovered > 0, "ilce": h["ilce"], "il": h["il"],
             "yasak_karar": {k for k in (INCREASE, DECREASE) if not count[k]}}
    return facts, check


def policy_facts(decision, policy, district, district_check, today):
    end, inputs = end_date(policy), decision["girdiler"]
    ratio = inputs["teminat_orani"]
    facts = {
        "tur": decision["police_turu"], "ilce": district["ilce"], "karar": decision["karar"],
        "karar_nedeni": decision["gerekce"],
        "bina_yasi": f"{inputs['bina_yasi']:g}",
        "teminat_duzeyi": versus(ratio, f"{decision['police_turu']} poliçelerinin medyanı"),
        "deprem_teminati": "var" if decision["deprem_teminati"] else "yok",
        "bitis_tarihi": long_date(end), "suresi_dolmus": end < today,
    }
    numbers = dict(district_check["sayilar"], yas=[inputs["bina_yasi"]], kat=[ratio], police=[],
                   yuzde=district_check["sayilar"]["yuzde"] + [abs(percent(ratio))])
    allowed = {decision["karar"]}
    return facts, dict(district_check, tur=decision["police_turu"], karar=decision["karar"], sayilar=numbers,
                       oran=ratio, bitis=end, dolmus=end < today, teminatsiz=not decision["deprem_teminati"],
                       yasak_karar={INCREASE, DECREASE} - allowed)


def build_facts(packet, hazards, policies):
    """[(ilçe anahtarı, ilçe bilgisi, {poliçe kimliği: bilgi})], {anahtar: denetim ölçütü}, değerlendirme tarihi."""
    output = packet["payload"]["output"]
    if output.get("model") != MODEL:
        raise PolicyValidationError(f"Öneri cümleleri yalnızca {MODEL} çıktısına yazılır")
    today = datetime.fromisoformat(packet["envelope"]["created_at"].replace("Z", "+00:00")).date()
    by_key = hazards_by_district(hazards)
    groups = validate_policies(policies, expected_districts(), True, require_premium=False)
    decisions = defaultdict(list)
    for d in output["teminat_kararlari"]:
        decisions[d["il_anahtari"], d["ilce_anahtari"]].append(d)
    items, checks = [], {}
    for row in output["bolge_riskleri"]:
        key = row["il_anahtari"], row["ilce_anahtari"]
        rows = {p["police_id"]: p for p in groups.get(key, [])}
        if sorted(rows) != row["police_idleri"]:
            raise PolicyValidationError(f"Poliçe dosyası Ajan 2 çıktısıyla uyuşmuyor: {key}")
        name = "/".join(key)
        facts, checks[name] = district_facts(row, by_key[key], output["katsayi_referansi"]["ortalama_risk"],
                                             list(rows.values()), decisions[key], today)
        own = {}
        for d in decisions[key]:
            if d["karar"] is not None:
                own[d["police_id"]], checks[d["police_id"]] = policy_facts(
                    d, rows[d["police_id"]], facts, checks[name], today)
        items.append((name, facts, own))
    return items, checks, today


def split_parts(items):
    return [items[i:i + DISTRICTS_PER_PART] for i in range(0, len(items), DISTRICTS_PER_PART)]


# --- Cümle denetimi ---------------------------------------------------------

def lower(text):
    return text.replace("I", "ı").replace("İ", "i").lower()


ACTIONS = {INCREASE: r"\b(?:artır|yükselt|ekle[nmyr])", KEEP: r"\b(?:korun|koruy|korumay|sürdür|aynı düzeyde)",
           DECREASE: r"\b(?:azalt|düşür|indir(?!im))"}
RENEW = r"\byenile"
OTHER_ACTION = r"\b(?:güncelle|gözden geçir|kontrol e|incele)"
# "artırılmamalı", "eklenmesin", "artırılması gerekmez" kararın tersini söyler.
NEGATIVE = (r"\b(?:artır|yükselt|ekle|koru|sürdür|azalt|düşür|indir|yenile)\w*?"
            r"(?:m[ae]m[ae]|m[ae]z|m[ae]d|m[iıuü]yor|m[ae]s[iı]n(?:l[ae]r)?\b|m[ae]y(?![iıae]\b)"
            r"|\w*[^.;,]{0,40}?\b(?:gerek (?:yok|değil|kalma)|gerekli değil|gereksiz|gerekm(?:ez|iyor|em[ei])"
            r"|öner(?:il)?m(?:ez|iyor|em[ei])|değil|yanlış|(?:doğru|uygun) olma[zy]))")
PRICE = r"₺|\b(?:tl|lira\w*|prim\w*|fiyat\w*|ücret\w*|indirim\w*|ucuz\w*|pahalı\w*)\b"
GUARANTEE = r"\b(?:garanti\w*|kesinlikle|ödene(?:cek|ceği)\w*|ödenir|karşılan(?:ır|acak)\w*|tazminat\w*)\b"
# "23 yaşındaki DASK poliçesi" binanın yaşını poliçeye yükler. "23 yaşındaki binanın DASK poliçesi" doğrudur.
AGE_OF_POLICY = (r"\b(?:yaşındaki|yıllık) (?:(?!bina\w|yapı\w|konut\w|yeri\w|için\b|ve\b)\w+ ){0,4}?(?:poliçe|dask|sigorta|teminat)\w*"
                 r"|\b(?:poliçe|teminat|sigorta)\w* \d+ yaşında(?!ki)")
NO_OBJECT = (r"\b(?:teminat|bedel|poliçe) (?:artırmalı|yükseltmeli|eklemeli|azaltmalı|düşürmeli|korumalı|sürdürmeli|yenilemeli"
             r"|artırabilir|azaltabilir|düşürebilir)\b")
DATE = rf"\b(\d{{1,2}}) ({'|'.join(MONTHS)}) (\d{{4}})"
UNITS = (("km", r"\s*km\b"), ("yas", r"\s*(?:yaş|yıllık)"), ("deprem", r"\s*(?:adet )?deprem"),
         ("fay", r"\s*(?:diri )?fay"), ("g", r"\s*g\b"), ("kat", r"\s*kat"),
         ("police", r"\s*(?:adet )?(?:(?:dask|konut|iş yeri|kasko|trafik) )?(?:poliçe|bina|konut|iş yeri)|['’]"))


def matches(token, values, *, whole=True):
    digits = len(token.partition(",")[2])
    if not digits and not whole:
        values = [v for v in values if float(v).is_integer()]
    return any(token == text for v in values
               for text in (rounded(v, digits), rounded(round(v, 2), digits)))


def check_numbers(text, check):
    """(sorunlar, cümledeki farklı somut veri sayısı)."""
    problems, used, allowed = [], set(), check["sayilar"]

    def read_date(m):
        if check["bitis"] is None or m.group(0) != long_date(check["bitis"]):
            problems.append(f"tarih veride yok: {m.group(0)}")
        used.add("tarih")
        return " "
    rest = lower(re.sub(DATE, read_date, text))
    rest = re.sub(r"\b43 ilçe\w*|\b25 km (?:içinde|çevresinde|yarıçap\w*)", " ", rest)
    rest = re.sub(r"\bson 10 yıl\w*", " son-on-yıl ", rest)
    for m in re.finditer(r"(%\s?)?(\d+(?:[.,]\d+)*)", rest):
        token, after = m.group(2), rest[m.end():]
        shown = m.group(0) + after[:12].rstrip()
        if not re.fullmatch(r"\d+(?:,\d+)?", token):
            problems.append(f"sayı biçimi hatalı, virgül kullan: {token}")
            continue
        unit = "yuzde" if m.group(1) else next((u for u, p in UNITS if re.match(p, after)
                                                and not (u == "police" and "," in token)), "diger")
        if unit == "deprem" and re.search(r"son-on-yıl\s*(?:\w+\s+){0,2}$", rest[:m.start()]):
            unit = "son10"
        if unit == "km" and re.search(r"derinli[^.;]*$", rest[:m.start()]):
            unit = "derinlik"
        if matches(token, allowed.get(unit, []), whole=unit != "diger"):
            used.add((unit, token))
        else:
            problems.append(f"sayı veriyle uyuşmuyor: {shown}")
    return problems, used


def check_direction(low, check):
    problems = []
    for word, ratio in (("ortalama", check["katsayi"]), ("medyan", check["oran"])):
        for m in re.finditer(rf"\b{word}\w*(?:,? (?!%|ortalama|medyan|risk|katsayı|teminat|bedel)\w+){{0,3}}?(,? \(?%\s?(\d+))?(?: kadar| daha)*"
                             r" \(?(altında|üstünde|üzerinde|yüksek|düşük)\w*", low):
            p = None if ratio is None else percent(ratio)
            if p is None or p == 0 or (p > 0) != (m.group(3) in ("üstünde", "üzerinde", "yüksek")) or (m.group(2) and int(m.group(2)) != abs(p)):
                problems.append(f"karşılaştırma yanlış: {m.group(0)}")
    return problems


N = r"\b(\d+)(?:['’]\w+)?(?: (?!süresi|teminat|bedel|yaş|deprem|fay|risk|km|ve\b)\w+){0,3} "
COUNTERS = (("toplam", r"\b(\d+) (?:\w+ ){0,2}poliçe(?:den|nin (?=\d))"),
            ("suresi_dolmus", N + r"süresi[^.\d]{0,20}? dol"),
            ("suresi_dolmus", r"\bsüresi dol\w+ (\d+)"),
            ("deprem_teminati_olmayan_bina", N + r"deprem (?:ek )?teminatı (?:yok|bulunmuyor|ekle)"),
            ("deprem_teminati_olmayan_bina", r"\bdeprem (?:ek )?teminatı (?:olmayan|bulunmayan|eksik) (\d+)"),
            ("artir", N + r"(?:(?:teminat|bedel)\w* )?(?:artır|yükselt)"),
            ("koru", N + r"(?:(?:teminat|bedel)\w* )?(?:korun|sürdür)"),
            ("azalt", N + r"(?:(?:teminat|bedel)\w* )?(?:azalt|düşür)"))


def check_counts(low, counts):
    """İlçe önerisinde her sayı, saydığı şeyle eşleşmeli."""
    found = [(name, m) for name, pattern in COUNTERS for m in re.finditer(pattern, low)]
    names = [name for name, _ in found]
    return [f"sayı veriyle uyuşmuyor: {m.group(0).strip()} ({name}: {counts[name]})"
            for name, m in found if int(m.group(1)) != counts[name]] + [
            f"aynı karar iki kez sayılmış: {name}" for name in ("artir", "koru", "azalt") if names.count(name) > 1]


def check_sentence(text, check):
    """Tek önerinin sorun listesi. Boş liste uygun demektir."""
    if not isinstance(text, str) or not text.strip():
        return ["öneri yok"]
    problems, used = check_numbers(text, check)
    low = lower(text)
    problems += check_direction(low, check) + check_wording(text, check)
    if check["tur"] is None:
        problems += check_counts(low, check["sayac"])
    # "Yakın fay riski artırıyor" bir teminat kararı değildir.
    acts = re.sub(r"\brisk\w* (?:(?!teminat|bedel|poliçe)\w+ ){0,3}?(?:artır|yükselt|azalt|düşür)\w*", " ", low)
    if negative := re.search(NEGATIVE, acts):
        problems.append(f"olumsuz öneri yazılamaz, kararı doğrudan söyle: {negative.group(0)}")

    count = len(re.findall(r"[.!?](?=\s|$)", text.strip()))
    if not 1 <= count <= MAX_SENTENCES or len(text) > MAX_LENGTH:
        problems.append(f"en fazla {MAX_SENTENCES} cümle ve {MAX_LENGTH} karakter olmalı, noktayla bitmeli")
    uncovered = re.search(r"deprem (?:ek )?teminatı (?:yok|bulunmuyor|olmayan|eksik|eklen)", low)
    if uncovered and not check["teminatsiz"]:
        problems.append("deprem teminatı var, yok yazılmış")
    if len(used) + bool(uncovered) < 2:
        problems.append("en az iki somut veri içermeli")
    if re.search(PRICE, low):
        problems.append("fiyat, prim veya TL yazılamaz")
    if re.search(GUARANTEE, low):
        problems.append("ödeme garantisi verilemez")
    if re.search(r"\bpol-\d", low):
        problems.append("poliçe numarası yazılamaz")
    if re.search(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}", text):
        problems.append("doldurulmamış şablon alanı ({...}) bırakılamaz")

    found = {k: m.start() for k, p in ACTIONS.items() if (m := re.search(p, acts))}
    renew = re.search(RENEW, acts)
    problems += [f"karar yönü yanlış: '{k}' önerilmiş" for k in sorted(check["yasak_karar"]) if k in found]
    if check["karar"]:
        if check["karar"] not in found:
            problems.append(f"karar açıkça yazılmamış: {check['karar']}")
        if check["karar"] == INCREASE and check["teminatsiz"] and not re.search(r"deprem (?:ek )?teminatı", low):
            problems.append("eksik deprem teminatı söylenmemiş")
    else:
        if check["ilce"] not in text:
            problems.append(f"ilçe adı geçmiyor: {check['ilce']}")
        if not found and not renew and not re.search(OTHER_ACTION, acts):
            problems.append("ne yapılacağı yazılmamış")
    if check["tur"] == "DASK" and re.search(r"\biptal|\bsonlandır", low):
        problems.append("DASK için iptal önerilemez")
    said_expired = re.search(r"\bsüresi[^.]{0,40}? dol(?:muş|du|an)", low)
    if check["dolmus"]:
        if not said_expired:
            problems.append("süresinin dolduğu yazılmamış")
        if not renew or any(i < renew.start() for i in found.values()):
            problems.append("süresi dolmuş, önce yenileme önerilmeli")
    elif said_expired:
        problems.append("süresi dolmamış, dolmuş yazılmış")
    return problems


def locative_error(text, name):
    """"Kaş'de", "Yalvaç'de" gibi yanlış ek. Doğruysa boş metin."""
    word = lower(name)
    vowel = next(c for c in reversed(word) if c in "aeıioöuü")
    right = ("t" if word[-1] in "fstkçşhp" else "d") + ("a" if vowel in "aıou" else "e")
    m = re.search(rf"\b{re.escape(name)}['’]([dt][ae])(?:n|ki)?\b", text)
    return f"{m.group(0)} yerine {name}'{right}" if m and m.group(1) != right else ""


def check_wording(text, check):
    """Anlamı veya yazımı bozan, sayı denetiminin göremediği ifadeler."""
    problems, low = [], lower(text)
    if m := re.search(AGE_OF_POLICY, low):
        problems.append(f"yaş binaya aittir, poliçeye değil: {m.group(0)}")
    if m := re.search(NO_OBJECT, low):
        problems.append(f"edilgen yaz (\"teminat artırılmalı\"): {m.group(0)}")
    if re.search(r"\b[Dd]ask\b", text):
        problems.append("DASK büyük harfle yazılmalı")
    if "\u0307" in text:
        problems.append("bozuk harf (i̇): \"iş yeri\" yaz")
    if wrong := locative_error(text, check["ilce"]):
        problems.append(f"ek yanlış: {wrong}")
    if check["ilce"] == "Merkez" and re.search(r"\bMerkez\b", text) and check["il"] not in text:
        problems.append(f"hangi il belli değil: {check['il']} Merkez")
    return problems


def mask_names(text, check):
    for name in (check["ilce"], check["il"]):
        text = re.sub(rf"\b{re.escape(name)}(?:['’]\w+)?", "#", text)
    return " ".join(lower(text).split())


def check_all(texts, checks, names):
    """{anahtar: sorunlar}. Tekrarları verilen bütün cümleler arasında arar."""
    problems = {k: check_sentence(texts.get(k), checks[k]) for k in checks}
    problems.update({k: ["bilgi dosyasında olmayan anahtar"] for k in texts if k not in checks})
    same, pattern = defaultdict(list), defaultdict(list)
    for k, c in checks.items():
        text = texts.get(k)
        if not isinstance(text, str) or not text.strip():
            continue
        other = [n for n in names - {c["ilce"], c["il"]} if re.search(rf"\b{re.escape(n)}\b", text)]
        if other:
            problems[k].append(f"başka ilçe adı geçiyor: {', '.join(sorted(other))}")
        masked = mask_names(text, c)
        same[masked].append(k)
        pattern[re.sub(rf"\b\d{{1,2}} (?:{'|'.join(map(lower, MONTHS))}) \d{{4}}|\d+(?:,\d+)?", "0", masked)].append(k)
    for keys in same.values():
        for k in keys[1:]:
            problems[k].append(f"{keys[0]} ile aynı cümle")
    for keys in pattern.values():
        for k in keys[MAX_SAME_PATTERN:]:
            if len(keys) > MAX_SAME_PATTERN:
                problems[k].append(f"aynı kalıp {len(keys)} kez kullanılmış, en fazla {MAX_SAME_PATTERN}")
    return {k: v for k, v in problems.items() if v}


# --- Dosyalar ve komutlar ---------------------------------------------------

def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PolicyValidationError(f"JSON okunamadı: {Path(path).name}: {exc}") from exc


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_texts(path):
    value = read_json(path)
    groups = [value.get(k) for k in ("ilceler", "policeler")] if isinstance(value, dict) else [None]
    if not all(isinstance(g, dict) for g in groups):
        raise PolicyValidationError(f"{Path(path).name}: 'ilceler' ve 'policeler' nesneleri gerekli")
    return {**groups[0], **groups[1]}


def part_keys(part):
    return [k for name, _, own in part for k in (name, *own)]


def attach(packet, texts, policies, today):
    output = packet["payload"]["output"]
    ends = {p["police_id"]: end_date(p) for p in policies}
    for row in output["bolge_riskleri"]:
        row["police_onerisi"] = texts[f"{row['il_anahtari']}/{row['ilce_anahtari']}"].strip()
    for d in output["teminat_kararlari"]:
        end = ends[d["police_id"]]
        d.update(oneri=texts[d["police_id"]].strip() if d["karar"] else None,
                 bitis_tarihi=end.isoformat(), suresi_dolmus=end < today)
    output["oneri_durumu"] = {"durum": "tamam", "degerlendirme_tarihi": today.isoformat(), "cumle_sayisi": len(texts)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("komut", choices=("hazirla", "denetle", "ekle"))
    parser.add_argument("--input", required=True, help="ajan2_analiz.py --tr61-v3 çıktısı")
    parser.add_argument("--ajan1-input", required=True, help="Ajan 1 çıktısı")
    parser.add_argument("--policeler", required=True, help="Ajan 2'nin analiz ettiği poliçe CSV'si")
    parser.add_argument("--klasor", required=True, help="bilgi_N.json ve cumle_N.json klasörü")
    parser.add_argument("--parca", type=int, help="denetle: yalnızca bu parça")
    parser.add_argument("--output", help="ekle: sonuç dosyası (varsayılan: --input üzerine yazar)")
    args = parser.parse_args(argv)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    folder = Path(args.klasor)
    try:
        packet, policies = read_json(args.input), read_policies(args.policeler)
        hazards = read_json(args.ajan1_input)["payload"]["output"]["ilce_tehlike_ozeti"]
        items, checks, today = build_facts(packet, hazards, policies)
        parts = split_parts(items)
        if args.komut == "hazirla":
            for i, part in enumerate(parts, 1):
                write_json(folder / f"bilgi_{i}.json", {
                    "parca": i, "parca_sayisi": len(parts), "degerlendirme_tarihi": long_date(today),
                    "ilceler": {name: dict(facts, police_bilgileri=own) for name, facts, own in part}})
            print(f"[+] {len(parts)} parça, {len(checks)} öneri yazılacak: {folder.as_posix()}/bilgi_1.json ...")
            return 0
        if args.parca is not None and not 1 <= args.parca <= len(parts):
            raise PolicyValidationError(f"Parça 1 ile {len(parts)} arasında olmalı")
        # Tek parça denetlenirken önceki parçalar da okunur, böylece tekrarlar erken görülür.
        last = args.parca if args.komut == "denetle" and args.parca else len(parts)
        texts = {}
        for i in range(1, last + 1):
            for k, v in read_texts(folder / f"cumle_{i}.json").items():
                if k in texts:
                    raise PolicyValidationError(f"cumle_{i}.json: {k} önceki parçada da var")
                texts[k] = v
        scope = [k for part in parts[:last] for k in part_keys(part)]
        names = {h[f] for h in hazards for f in ("il", "ilce")} - {"Merkez"}
        problems = check_all(texts, {k: checks[k] for k in scope}, names)
        if problems:
            print(f"[!] {len(problems)} öneri düzeltilmeli:")
            for k, v in problems.items():
                print(f"- {k}: {'; '.join(v)}")
            return 1
        if args.komut == "ekle":
            attach(packet, texts, policies, today)
            packet["payload"]["tool_trace"].append({
                "tool": "python", "command": "ajan2_oneri ekle", "started_at": started,
                "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "exit_code": 0})
            write_json(args.output or args.input, packet)
        print(f"[+] {len(texts)} öneri uygun" + (", çıktıya eklendi" if args.komut == "ekle" else ""))
        return 0
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"[!] {exc!r}" if isinstance(exc, KeyError) else f"[!] {exc}")
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
