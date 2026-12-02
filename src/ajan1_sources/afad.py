"""AFAD-specific policy checks, HTML field interpretation, and record mapping."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ajan1_sources.base import AccessDecision, AccessStatus, SourceAdapter, evaluate_robots
from ajan1_validation import (
    iso_utc,
    make_rejection_envelope,
    missing_source_fields,
    normalize_province_key,
    validate_fields,
)


PAGE_URL = "https://deprem.afad.gov.tr/last-earthquakes.html"
MAP_URL = "https://deprem.afad.gov.tr/map/"
TUTORIAL_URL = "https://deprem.afad.gov.tr/tutorial-videos"
USER_AGENT = "EminSigorta-Ajan1/0.1 (public earthquake data; contact: project maintainer)"
MIN_REQUEST_GAP_SECONDS = 11
MAX_LIVE_RECORDS = 10
AFAD_SOURCE_TIMEZONE = timezone(timedelta(hours=3))


class AfadSourceAdapter(SourceAdapter):
    source_id = "afad"
    page_url = PAGE_URL
    terms_url = ""

    def evaluate_access(self) -> AccessDecision:
        decision = evaluate_robots(
            self.page_url,
            USER_AGENT,
            additional_urls=(MAP_URL, TUTORIAL_URL),
        )
        self.set_access_decision(decision)
        return decision

    async def request_page(self, page: Any, url: str, **kwargs: Any) -> Any:
        """Navigate to an AFAD data page only through the shared access gate."""
        return await self.request_data(lambda: page.goto(url, **kwargs))

    async def collect_visible_rows(self, page: Any, limit: int = MAX_LIVE_RECORDS) -> list[dict[str, str]]:
        """Wait for and read only the rendered earthquake table; never call a data API."""
        if not 1 <= limit <= MAX_LIVE_RECORDS:
            raise ValueError(f"Tarayıcı denemesi 1–{MAX_LIVE_RECORDS} kayıtla sınırlı.")
        await page.wait_for_function(
            """() => [...document.querySelectorAll('table')].some(table => {
              const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLocaleLowerCase('tr-TR');
              const headers = [...table.querySelectorAll('tr:first-child th, tr:first-child td')].map(cell => norm(cell.innerText));
              const joined = headers.join('|');
              return table.querySelectorAll('tr').length > 1 &&
                ['tarih', 'enlem', 'boylam', 'derinlik', 'büyüklük'].every(name => joined.includes(name));
            })""",
            timeout=20_000,
        )
        return await page.evaluate(
            """limit => {
              const norm = s => (s || '').replace(/\\s+/g, ' ').trim();
              const tables = [...document.querySelectorAll('table')];
              for (const table of tables) {
                const rows = [...table.querySelectorAll('tr')];
                if (rows.length < 2) continue;
                const headers = [...rows[0].querySelectorAll('th,td')]
                  .map(cell => norm(cell.innerText).toLocaleLowerCase('tr-TR'));
                const joined = headers.join('|');
                if (!['tarih', 'enlem', 'boylam', 'derinlik', 'büyüklük'].every(name => joined.includes(name))) continue;
                const fieldIndex = (...needles) => headers.findIndex(h => needles.some(n => h.includes(n)));
                const indexes = {
                  event_time: fieldIndex('tarih'), latitude: fieldIndex('enlem'), longitude: fieldIndex('boylam'),
                  depth_km: fieldIndex('derinlik'), magnitude_type: fieldIndex('tip'), magnitude: fieldIndex('büyüklük'),
                  place: fieldIndex('yer'), event_id: fieldIndex('deprem id', 'deprem ıd', 'eventid')
                };
                return rows.slice(1, limit + 1).map(row => {
                  const values = [...row.querySelectorAll('td,th')].map(cell => norm(cell.innerText));
                  const link = row.querySelector('a[href*="eventid"],a[href*="depremdetay"],a[href*="event/"]');
                  let id = indexes.event_id >= 0 ? (values[indexes.event_id] || '') : '';
                  if (!/^\\d+$/.test(id)) {
                    const href = link ? new URL(link.href, location.href).href : '';
                    id = (href.match(/[?&](?:eventid|id)=(\\d+)/i) || href.match(/(?:depremdetay|event)\\/(\\d+)/i) || [,''])[1];
                  }
                  const at = index => index >= 0 ? (values[index] || '') : '';
                  return {
                    event_time: at(indexes.event_time), latitude: at(indexes.latitude), longitude: at(indexes.longitude),
                    depth_km: at(indexes.depth_km), magnitude_type: at(indexes.magnitude_type), magnitude: at(indexes.magnitude),
                    place: at(indexes.place), event_id: id
                  };
                }).filter(row => Object.values(row).some(Boolean));
              }
              return [];
            }""",
            limit,
        )

    def normalize_records(self, raw_rows: list[dict[str, Any]], fetched_at: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return extract_rows(raw_rows, fetched_at)


def check_robots(url: str, user_agent: str = USER_AGENT) -> tuple[bool, str]:
    """Backward-compatible AFAD robots check for existing callers."""
    decision = evaluate_robots(url, user_agent)
    return decision.status is AccessStatus.ALLOWED, decision.reason


def check_usage_guidance() -> dict[str, str]:
    """Report policy state conservatively until explicit automated-use permission is verified."""
    return {
        "status": "unknown",
        "guidance": "AFAD için otomatik Playwright erişimine açık kullanım izni doğrulanmadı.",
        "checked_at": iso_utc(),
    }


def parse_event_time(raw: str) -> str:
    # AFAD visible-list timestamps are interpreted as TRT (UTC+03:00), then
    # converted explicitly to UTC for the shared message contract.
    local = datetime.strptime(raw.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=AFAD_SOURCE_TIMEZONE)
    return iso_utc(local.astimezone(timezone.utc))


def numeric_value(raw: str, field: str) -> float:
    try:
        result = float(raw.replace(",", ".").strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Geçersiz {field} sayısı: {raw!r}") from exc
    if not math.isfinite(result):
        raise ValueError(f"Sonlu olmayan {field} sayısı: {raw!r}")
    return result


def normalize_location(raw_place: str) -> tuple[str | None, str | None, str]:
    """Extract AFAD's conservative 'district (province)' form; preserve raw text."""
    match = re.fullmatch(r"\s*([^()]+?)\s*\(([^()]+)\)\s*", raw_place)
    if not match:
        return None, None, raw_place.strip()
    district, province = (part.strip() for part in match.groups())
    if not district or not province or any(mark in district for mark in (" - ", "[", ",")):
        return None, None, raw_place.strip()
    return province, district, raw_place.strip()


def extract_rows(page_rows: list[dict[str, Any]], fetched_at: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    raw_records: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    evaluation_time = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))

    for index, row in enumerate(page_rows):
        raw = {str(key): str(value).strip() if value is not None else None for key, value in row.items()}
        raw_records.append({"row_number": index + 1, "fields": raw})
        try:
            event_id = str(raw.get("event_id", "")).strip()
            event_time = parse_event_time(str(raw.get("event_time", "")))
            latitude_text = str(raw.get("latitude") or "").strip()
            longitude_text = str(raw.get("longitude") or "").strip()
            depth_text = str(raw.get("depth_km") or "").strip()
            magnitude = numeric_value(str(raw.get("magnitude", "")), "buyukluk")
            latitude = numeric_value(latitude_text, "enlem") if latitude_text else None
            longitude = numeric_value(longitude_text, "boylam") if longitude_text else None
            depth = numeric_value(depth_text, "derinlik_km") if depth_text else None
            place = str(raw.get("place", "")).strip()
            magnitude_type = str(raw.get("magnitude_type") or "").strip() or None
            province, district, raw_place = normalize_location(place)
            candidate: dict[str, Any] = {
                "kayit_id": f"EQ-{event_id}" if event_id else "",
                "tarih_saat": event_time,
                "olay_zamani": event_time,
                "enlem": latitude,
                "boylam": longitude,
                "derinlik_km": depth,
                "buyukluk": magnitude,
                "il": province,
                "ilce": district,
                "il_anahtari": normalize_province_key(province) if province else None,
                "konum": raw_place or place,
                "yer": raw_place or place,
                "buyukluk_turu": magnitude_type,
                "kaynak": "afad",
                "uretim_zamani": fetched_at,
                "eksik_alanlar": [],
            }
            candidate["eksik_alanlar"] = missing_source_fields(candidate)
            errors = validate_fields(candidate, evaluation_time)
            if errors:
                raw_records[-1]["validation_errors"] = errors
                raw_records[-1]["rejection"] = make_rejection_envelope(index, errors)
            else:
                candidates.append(candidate)
        except (ValueError, TypeError) as exc:
            errors = [str(exc)]
            raw_records[-1]["validation_errors"] = errors
            raw_records[-1]["rejection"] = make_rejection_envelope(index, errors)
    return raw_records, candidates
