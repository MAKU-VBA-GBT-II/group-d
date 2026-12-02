"""Source-independent validation for Ajan 1 earthquake records and messages."""

from __future__ import annotations

import math
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
REQUIRED_RECORD_FIELDS = {
    "kayit_id", "buyukluk", "tarih_saat", "konum", "kaynak", "uretim_zamani", "eksik_alanlar",
}
OPTIONAL_SOURCE_FIELDS = {
    "derinlik_km", "enlem", "boylam", "il", "ilce", "il_anahtari", "buyukluk_turu",
}
OPTIONAL_RECORD_FIELDS = OPTIONAL_SOURCE_FIELDS | {"olay_zamani", "yer"}


def missing_source_fields(event: dict[str, Any]) -> list[str]:
    """List source-dependent optional fields whose values are absent or null."""
    return sorted(field for field in OPTIONAL_SOURCE_FIELDS if event.get(field) is None)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_utc_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not UTC_TIMESTAMP_RE.fullmatch(value):
        raise ValueError("UTC zaman damgası ISO 8601 ve Z son ekli olmalı")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("Zaman damgası UTC değil")
    return parsed


def normalize_province_key(province: str) -> str:
    """Create the contract's ASCII key from a known province name."""
    translated = province.translate(str.maketrans({
        "ç": "c", "Ç": "C", "ğ": "g", "Ğ": "G", "ı": "i", "İ": "I",
        "ö": "o", "Ö": "O", "ş": "s", "Ş": "S", "ü": "u", "Ü": "U",
    }))
    ascii_name = unicodedata.normalize("NFKD", translated).encode("ascii", "ignore").decode("ascii")
    return ascii_name.upper().replace(" ", "")


def validate_fields(event: dict[str, Any], evaluation_time: datetime) -> list[str]:
    """Validate a canonical record without depending on its source adapter."""
    errors: list[str] = []
    if evaluation_time.tzinfo is None or evaluation_time.utcoffset() is None:
        raise ValueError("evaluation_time saat dilimli olmalı")
    evaluation_time = evaluation_time.astimezone(timezone.utc)

    for field in ("kayit_id", "konum", "kaynak"):
        value = event.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{field} eksik veya boş")

    missing = event.get("eksik_alanlar")
    if (not isinstance(missing, list) or any(not isinstance(item, str) for item in missing)
            or len(missing) != len(set(missing))):
        errors.append("eksik_alanlar yinelenmeyen string dizisi olmalı")
    elif missing != missing_source_fields(event):
        errors.append("eksik_alanlar null/eksik isteğe bağlı alanlarla eşleşmiyor")

    for field in ("il", "ilce"):
        value = event.get(field)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            errors.append(f"{field} null veya boş olmayan string olmalı")
    province_key = event.get("il_anahtari")
    if province_key is not None and (
        not isinstance(province_key, str) or not re.fullmatch(r"[A-Z0-9]+", province_key)
    ):
        errors.append("il_anahtari ASCII büyük harf ve boşluksuz olmalı")
    if event.get("il") is None and province_key is not None:
        errors.append("il_anahtari kaynakta il yokken üretilemez")
    source = event.get("kaynak")
    if isinstance(source, str) and source and not re.fullmatch(r"[a-z][a-z0-9_-]*", source):
        errors.append("kaynak küçük harfli kaynak kimliği olmalı")

    try:
        event_dt = parse_utc_timestamp(event.get("tarih_saat"))
        if event_dt > evaluation_time:
            errors.append("tarih_saat gelecekte")
        if event_dt < evaluation_time - timedelta(days=14):
            errors.append("tarih_saat 14 günden eski")
    except (TypeError, ValueError):
        errors.append("tarih_saat ISO 8601 UTC değil")

    legacy_time = event.get("olay_zamani")
    if legacy_time is not None:
        try:
            if parse_utc_timestamp(legacy_time) != parse_utc_timestamp(event.get("tarih_saat")):
                errors.append("olay_zamani eski uyumluluk alanı tarih_saat ile aynı olmalı")
        except (TypeError, ValueError):
            errors.append("olay_zamani eski uyumluluk alanı UTC değil")

    try:
        produced_dt = parse_utc_timestamp(event.get("uretim_zamani"))
        if produced_dt > evaluation_time:
            errors.append("uretim_zamani gelecekte")
    except (TypeError, ValueError):
        errors.append("uretim_zamani ISO 8601 UTC değil")

    for field, lower, upper in (("enlem", -90, 90), ("boylam", -180, 180)):
        value = event.get(field)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not lower <= value <= upper):
            errors.append(f"{field} aralık dışı veya geçersiz")
    depth = event.get("derinlik_km")
    if depth is not None and (isinstance(depth, bool) or not isinstance(depth, (int, float))
            or not math.isfinite(depth) or not 0 <= depth <= 700):
        errors.append("derinlik_km 0–700 km aralığı dışında veya geçersiz")
    magnitude = event.get("buyukluk")
    if (isinstance(magnitude, bool) or not isinstance(magnitude, (int, float))
            or not math.isfinite(magnitude) or not 0 <= magnitude <= 10):
        errors.append("buyukluk 0–10 aralığı dışında veya geçersiz")

    magnitude_type = event.get("buyukluk_turu")
    if magnitude_type is not None and (
        not isinstance(magnitude_type, str) or magnitude_type not in {"ML", "Mw", "mb", "Ms", "MD"}
    ):
        errors.append("buyukluk_turu tanınmıyor")
    legacy_place = event.get("yer")
    if legacy_place is not None and (not isinstance(legacy_place, str) or legacy_place != event.get("konum")):
        errors.append("yer eski uyumluluk alanı konum ile aynı olmalı")
    place = event.get("yer")
    if isinstance(place, str) and not place.strip():
        errors.append("yer boş veya geçersiz")
    return errors


def make_rejection_envelope(record_index: int, errors: list[str]) -> dict[str, Any]:
    fields = [
        field for field in sorted(REQUIRED_RECORD_FIELDS | OPTIONAL_RECORD_FIELDS)
        if any(re.search(rf"\b{re.escape(field)}\b", error) for error in errors)
    ]
    if not fields:
        fields = ["kayit"]
    return {
        "durum": "red",
        "hedef_ajan": "ajan1",
        "gerekce": "; ".join(errors) or "Kayıt doğrulamadan geçmedi",
        "sorunlu_alanlar": [f"kayitlar[{record_index}].{field}" for field in fields],
    }


def validate_task_result(message: dict[str, Any], evaluation_time: datetime | None = None) -> list[str]:
    errors: list[str] = []
    now = evaluation_time or utc_now()
    try:
        envelope = message["envelope"]
        payload = message["payload"]
        output = payload["output"]
        if envelope.get("source_agent") != "ajan1" or envelope.get("target_agent") != "cekirdek":
            errors.append("envelope ajan yönlendirmesi geçersiz")
        if envelope.get("msg_type") != "task_result" or envelope.get("schema_version") != "1.0":
            errors.append("envelope mesaj türü veya şema sürümü geçersiz")
        for field in ("msg_id", "run_id"):
            try:
                if uuid.UUID(envelope.get(field, "")).version != 4:
                    errors.append(f"envelope.{field} UUID4 değil")
            except (TypeError, ValueError, AttributeError):
                errors.append(f"envelope.{field} UUID4 değil")
        try:
            if uuid.UUID(payload.get("task_id", "")).version != 4:
                errors.append("payload.task_id UUID4 değil")
        except (TypeError, ValueError, AttributeError):
            errors.append("payload.task_id UUID4 değil")
        try:
            created_at = parse_utc_timestamp(envelope.get("created_at"))
            if created_at > now.astimezone(timezone.utc):
                errors.append("envelope.created_at gelecekte")
        except (TypeError, ValueError):
            errors.append("envelope.created_at ISO 8601 UTC değil")
    except (KeyError, TypeError, AttributeError):
        return ["envelope/payload/output eksik veya geçersiz"]

    if payload.get("status") not in {"success", "partial", "failed"}:
        errors.append("payload.status geçersiz")
    if not isinstance(output.get("data_ref"), str) or not output["data_ref"].strip():
        errors.append("payload.output.data_ref eksik")
    if not isinstance(output.get("summary"), str) or not output["summary"].strip():
        errors.append("payload.output.summary eksik")
    records = output.get("kayitlar")
    if not isinstance(records, list):
        errors.append("payload.output.kayitlar dizi değil")
        records = []
    count = output.get("kayit_sayisi")
    if isinstance(count, bool) or not isinstance(count, int) or count != len(records):
        errors.append("payload.output.kayit_sayisi kayitlar uzunluğuyla eşleşmiyor")
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            errors.append(f"kayitlar[{index}] nesne değil")
            continue
        missing = REQUIRED_RECORD_FIELDS - record.keys()
        unknown = record.keys() - REQUIRED_RECORD_FIELDS - OPTIONAL_RECORD_FIELDS
        if missing:
            errors.append(f"kayitlar[{index}] zorunlu alan eksik: {', '.join(sorted(missing))}")
        if unknown:
            errors.append(f"kayitlar[{index}] sözleşme dışı alan: {', '.join(sorted(unknown))}")
        errors.extend(f"kayitlar[{index}].{item}" for item in validate_fields(record, now))

    source_ref = payload.get("source_ref")
    if not isinstance(source_ref, dict) or not isinstance(source_ref.get("url"), str) or not source_ref["url"].strip():
        errors.append("payload.source_ref.url eksik")
    try:
        parse_utc_timestamp(source_ref.get("fetched_at") if isinstance(source_ref, dict) else None)
    except (TypeError, ValueError):
        errors.append("payload.source_ref.fetched_at ISO 8601 UTC değil")

    trace = payload.get("tool_trace")
    if not isinstance(trace, list) or not trace:
        errors.append("payload.tool_trace boş veya geçersiz")
    else:
        for index, step in enumerate(trace):
            if not isinstance(step, dict) or not {"tool", "command", "started_at", "finished_at", "exit_code"} <= step.keys():
                errors.append(f"payload.tool_trace[{index}] zorunlu alanları eksik")
                continue
            if (not isinstance(step["tool"], str) or not step["tool"].strip()
                    or not isinstance(step["command"], str) or not step["command"].strip()):
                errors.append(f"payload.tool_trace[{index}] tool/command geçersiz")
            if isinstance(step["exit_code"], bool) or not isinstance(step["exit_code"], int):
                errors.append(f"payload.tool_trace[{index}].exit_code tam sayı değil")
            started_at: datetime | None = None
            try:
                started_at = parse_utc_timestamp(step["started_at"])
            except (TypeError, ValueError):
                errors.append(f"payload.tool_trace[{index}].started_at UTC değil")
            try:
                finished_at = parse_utc_timestamp(step["finished_at"])
                if started_at is not None and finished_at < started_at:
                    errors.append(f"payload.tool_trace[{index}] bitiş zamanı başlangıçtan önce")
            except (TypeError, ValueError):
                errors.append(f"payload.tool_trace[{index}].finished_at UTC değil")
    return errors
