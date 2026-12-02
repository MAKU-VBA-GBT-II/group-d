"""GeoNet browser-page adapter with conservative robots and schema handling."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any
from ajan1_sources.afad import USER_AGENT
from ajan1_sources.base import AccessDecision, AccessStatus, SourceAdapter, evaluate_robots
from ajan1_validation import iso_utc, make_rejection_envelope, missing_source_fields, validate_fields


PAGE_URL = "https://www.geonet.org.nz/earthquake/weak"
DISCLAIMER_URL = "https://www.geonet.org.nz/disclaimer"
POLICY_URL = "https://www.geonet.org.nz/policy"
API_DOCS_URL = "https://api.geonet.org.nz/"
BLOCKED_ORIGIN = "quakesearch.geonet.org.nz"
LICENSE_NAME = "CC BY 3.0 New Zealand"
LICENSE_URL = "https://creativecommons.org/licenses/by/3.0/nz/"
ATTRIBUTION = "GeoNet / Earth Sciences New Zealand"
MAX_LIVE_RECORDS = 10


class GeoNetSourceAdapter(SourceAdapter):
    source_id = "geonet"
    page_url = PAGE_URL
    terms_url = DISCLAIMER_URL

    def __init__(self) -> None:
        super().__init__()
        self.policy_evidence: list[dict[str, str]] = []

    def evaluate_access(self) -> AccessDecision:
        """Fail closed on robots. Public CC BY data and official service docs are
        a documented basis for careful low-rate page use, but not an express
        statement that page scraping is authorized; retain that limitation.
        """
        site = evaluate_robots(
            PAGE_URL,
            USER_AGENT,
            additional_urls=(DISCLAIMER_URL, POLICY_URL),
        )
        self.policy_evidence = [{
            "url": PAGE_URL.rsplit("/", 2)[0] + "/robots.txt",
            "status": site.status.value,
            "checked_at": site.checked_at,
            "reason": site.reason,
        }]
        if site.status is not AccessStatus.ALLOWED:
            self.set_access_decision(site)
            return site

        api = evaluate_robots(API_DOCS_URL, USER_AGENT)
        self.policy_evidence.append({
            "url": "https://api.geonet.org.nz/robots.txt",
            "status": api.status.value,
            "checked_at": api.checked_at,
            "reason": api.reason,
        })
        if api.status is not AccessStatus.ALLOWED:
            self.set_access_decision(api)
            return api

        decision = AccessDecision(
            AccessStatus.ALLOWED,
            "Robots izinli; GeoNet kamuya açık veriyi CC BY 3.0 NZ ile sunuyor ve resmî dokümantasyon veri erişim hizmetini belgeliyor. Dikkatli, en fazla 10 kayıtlık tarayıcı denemesi için kullanım uygunluğu çıkarımdır; web sayfası scraping'i açıkça adlandıran izin bulunmadı. quakesearch.geonet.org.nz robots nedeniyle engellidir ve kullanılmayacaktır.",
            iso_utc(),
        )
        self.set_access_decision(decision)
        return decision

    async def request_page(self, page: Any, **kwargs: Any) -> Any:
        return await self.request_data(lambda: page.goto(PAGE_URL, **kwargs))

    async def set_recent_sort(self, page: Any) -> bool:
        """Use the actual visible sort control; return False if absent."""
        selects = page.locator(".quakes-panel select")
        if await selects.count() < 1:
            return False
        sort_select = selects.last
        options = await sort_select.locator("option").all_text_contents()
        if not any(option.strip() == "Recent first" for option in options):
            return False
        await sort_select.select_option(label="Recent first")
        return True

    async def collect_visible_rows(self, page: Any, limit: int = MAX_LIVE_RECORDS) -> list[dict[str, Any]]:
        if not 1 <= limit <= MAX_LIVE_RECORDS:
            raise ValueError(f"GeoNet tarayıcı denemesi 1–{MAX_LIVE_RECORDS} kayıtla sınırlı.")
        await page.wait_for_selector(".card-quake", state="visible", timeout=30_000)
        return await page.locator(".card-quake").evaluate_all(
            """(cards, maxRows) => cards.slice(0, maxRows).map(card => {
              const link = card.querySelector('a[href^="/earthquake/"]');
              const magnitudeNode = card.querySelector('.number.card-mag');
              const timeNode = card.querySelector('time[datetime]');
              const magnitudeText = (magnitudeNode?.innerText || '').trim().split(/\\n+/)[0] || '';
              const depthLine = [...card.querySelectorAll('span')].map(e => (e.innerText || '').trim()).find(s => /^Depth:\\s*/i.test(s)) || '';
              const timeText = (timeNode?.innerText || '').trim();
              const depth = depthLine.match(/^Depth:\\s*([\\d.]+)\\s*km/i);
              const epoch = Number(card.getAttribute('data-time'));
              return {
                event_id: link ? (link.getAttribute('href').split('/').filter(Boolean).pop() || '') : '',
                detail_url: link ? new URL(link.getAttribute('href'), location.href).href : '',
                magnitude_text: magnitudeText,
                location_text: link ? (link.innerText || '').trim() : '',
                shaking_text: (card.querySelector('.tag-intensity')?.innerText || '').trim(),
                source_time_text: timeText,
                source_epoch_seconds: Number.isFinite(epoch) ? epoch : null,
                event_time_utc: timeNode ? timeNode.getAttribute('datetime') : (Number.isFinite(epoch) ? new Date(epoch * 1000).toISOString().replace(/\\.000Z$/, 'Z') : null),
                depth_km: depth ? Number(depth[1]) : null
              };
            }).filter(row => row.event_id && row.magnitude_text && row.source_time_text)""",
            limit,
        )

    def normalize_records(
        self, raw_rows: list[dict[str, Any]], fetched_at: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Map observed GeoNet DOM values; absent optional source fields stay null."""
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        evaluation_time = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        for index, row in enumerate(raw_rows):
            try:
                event_id = str(row.get("event_id") or "").strip()
                magnitude_match = re.fullmatch(r"\s*([+-]?\d+(?:[.,]\d+)?)\s*", str(row.get("magnitude_text") or ""))
                if not magnitude_match:
                    raise ValueError("buyukluk kaynak DOM'da yok veya geçersiz")
                magnitude = float(magnitude_match.group(1).replace(",", "."))
                event_time = row.get("event_time_utc")
                location = str(row.get("location_text") or "").strip()
                candidate: dict[str, Any] = {
                    "kayit_id": event_id,
                    "buyukluk": magnitude,
                    "tarih_saat": event_time,
                    "konum": location,
                    "kaynak": self.source_id,
                    "uretim_zamani": fetched_at,
                    "eksik_alanlar": [],
                    "derinlik_km": row.get("depth_km"),
                    "enlem": row.get("latitude"),
                    "boylam": row.get("longitude"),
                    "il": row.get("il"),
                    "ilce": row.get("ilce"),
                    "il_anahtari": row.get("il_anahtari"),
                    "buyukluk_turu": row.get("magnitude_type"),
                    # Backward-compatible aliases; the new names above are canonical.
                    "olay_zamani": event_time,
                    "yer": location,
                }
                candidate["eksik_alanlar"] = missing_source_fields(candidate)
                errors = validate_fields(candidate, evaluation_time)
                if errors:
                    rejected.append({
                        "index": index,
                        "event_id": event_id,
                        "reason": "; ".join(errors),
                        "rejection": make_rejection_envelope(index, errors),
                    })
                else:
                    accepted.append(candidate)
            except (ValueError, TypeError) as exc:
                errors = [str(exc)]
                rejected.append({
                    "index": index,
                    "event_id": row.get("event_id"),
                    "reason": "; ".join(errors),
                    "rejection": make_rejection_envelope(index, errors),
                })
        return accepted, rejected


def extract_location_from_html(raw_html: str, event_id: str) -> str | None:
    """Read the exact visible event link label from a previously saved DOM HTML."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", event_id):
        return None
    pattern = rf"<a\b[^>]*href=['\"]/earthquake/{re.escape(event_id)}['\"][^>]*>(.*?)</a>"
    match = re.search(pattern, raw_html, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    text = re.sub(r"<[^>]+>", " ", match.group(1))
    return " ".join(html.unescape(text).split()) or None


def fetched_time_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
