"""Shared source-adapter contract and fail-closed access gate."""

from __future__ import annotations

import inspect
import re
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Awaitable, Callable, TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from ajan1_validation import iso_utc


class AccessStatus(str, Enum):
    ALLOWED = "allowed"
    DENIED = "denied"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class AccessDecision:
    status: AccessStatus
    reason: str
    checked_at: str


class SourceAccessError(PermissionError):
    def __init__(self, decision: AccessDecision):
        self.decision = decision
        super().__init__(f"{decision.status.value}: {decision.reason}")


T = TypeVar("T")


class _NoRedirectHandler(HTTPRedirectHandler):
    """Refuse redirects so policy checks never contact a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SourceAdapter(ABC):
    """Base interface. Data operations stay blocked until policy checks allow them."""

    source_id: str
    page_url: str
    terms_url: str

    def __init__(self) -> None:
        self.access_decision = AccessDecision(
            AccessStatus.UNKNOWN,
            "Kaynak erişim politikası henüz doğrulanmadı.",
            iso_utc(),
        )

    @abstractmethod
    def evaluate_access(self) -> AccessDecision:
        """Check the source's applicable access policy; this must not fetch records."""

    @abstractmethod
    def normalize_records(self, raw_rows: list[dict[str, Any]], fetched_at: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Map source-shaped rows into canonical records and rejection details."""

    def set_access_decision(self, decision: AccessDecision) -> None:
        self.access_decision = decision

    def record_policy_page_status(
        self,
        status_code: int | None,
        *,
        explicitly_allowed: bool = False,
    ) -> AccessDecision:
        if status_code != 200 or not explicitly_allowed:
            decision = AccessDecision(
                AccessStatus.UNKNOWN,
                (
                    f"Resmî kullanım koşulları doğrulanamadı (HTTP {status_code or 'no response'})."
                    if status_code != 200
                    else "Kullanım koşullarında otomatik erişime açık izin açıkça doğrulanmadı."
                ),
                iso_utc(),
            )
        else:
            decision = AccessDecision(
                AccessStatus.ALLOWED,
                "Resmî kullanım koşulları açıkça otomatik erişime izin veriyor.",
                iso_utc(),
            )
        self.set_access_decision(decision)
        return decision

    def require_data_access(self) -> None:
        if self.access_decision.status is not AccessStatus.ALLOWED:
            raise SourceAccessError(self.access_decision)

    async def request_data(self, operation: Callable[[], Awaitable[T] | T]) -> T:
        """The only adapter data-request entry point; unknown/denied never calls operation."""
        self.require_data_access()
        result = operation()
        if inspect.isawaitable(result):
            return await result
        return result


def _build_ssl_context() -> ssl.SSLContext:
    """Build a verified TLS context using system roots plus certifi bundle when installed."""
    context = ssl.create_default_context()
    try:
        import certifi

        cafile = certifi.where()
        if cafile:
            context.load_verify_locations(cafile=cafile)
    except Exception:
        # Keep verified system defaults if certifi is unavailable.
        pass
    return context


def evaluate_robots(
    url: str,
    user_agent: str,
    additional_urls: tuple[str, ...] = (),
) -> AccessDecision:
    """Check one robots file against one or more same-origin paths."""
    checked_at = iso_utc()
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    targets = (url, *additional_urls)
    if not parsed.scheme or not parsed.netloc or any(
        (target_parsed := urlparse(target)).scheme != parsed.scheme
        or target_parsed.netloc != parsed.netloc
        for target in targets
    ):
        return AccessDecision(AccessStatus.UNKNOWN, "robots.txt kontrol hedefleri aynı resmî origin üzerinde değil.", checked_at)
    request = Request(robots_url, headers={"User-Agent": user_agent})
    try:
        # Do not let urllib follow redirects, even briefly contacting another host.
        opener = build_opener(_NoRedirectHandler(), HTTPSHandler(context=_build_ssl_context()))
        with opener.open(request, timeout=20) as response:
            if response.geturl() != robots_url:
                return AccessDecision(AccessStatus.UNKNOWN, "robots.txt yönlendirildi; hedefe gidilmedi.", checked_at)
            if response.status != 200:
                return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt HTTP {response.status}: {robots_url}", checked_at)
            content_type = response.headers.get("Content-Type")
            if not content_type or response.headers.get_content_type().lower() != "text/plain":
                return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt Content-Type text/plain değil: {robots_url}", checked_at)
            body_bytes = response.read(512_001)
            if len(body_bytes) > 512_000:
                return AccessDecision(AccessStatus.UNKNOWN, "robots.txt boyut sınırını aşıyor.", checked_at)
            body = body_bytes.decode("utf-8", errors="strict")
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeError, ValueError, AttributeError) as exc:
        return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt okunamadı ({robots_url}): {exc}", checked_at)
    except Exception as exc:
        # Malformed response objects and unexpected protocol errors fail closed.
        return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt yanıtı geçersiz ({robots_url}): {type(exc).__name__}", checked_at)

    if re.search(r"<(?:!doctype\s+html|/?(?:html|head|body|script|title|iframe|meta|form|div|table))(?:\s|/|>)", body, re.IGNORECASE):
        return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt yerine HTML yanıtı alındı: {robots_url}", checked_at)

    # RobotFileParser silently ignores malformed/unknown lines. Reject them so
    # an error page or corrupted policy cannot degrade into an allow-all result.
    valid_directives = {"user-agent", "allow", "disallow", "sitemap", "crawl-delay", "request-rate", "host"}
    meaningful_lines = [line.strip() for line in body.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if any(":" not in line or line.split(":", 1)[0].strip().lower() not in valid_directives for line in meaningful_lines):
        return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt şüpheli veya bozuk yönerge içeriyor: {robots_url}", checked_at)
    if any(line.split(":", 1)[0].strip().lower() == "user-agent" and not line.split(":", 1)[1].strip() for line in meaningful_lines):
        return AccessDecision(AccessStatus.UNKNOWN, f"robots.txt bozuk User-agent yönergesi içeriyor: {robots_url}", checked_at)

    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(body.splitlines())
    denied = [target for target in targets if not parser.can_fetch(user_agent, target)]
    if denied:
        return AccessDecision(
            AccessStatus.DENIED,
            f"robots.txt bu kullanıcı aracının erişimini yasaklıyor: {', '.join(denied)}",
            checked_at,
        )
    return AccessDecision(AccessStatus.ALLOWED, f"robots.txt kontrol edilen yollar için erişime izin veriyor: {robots_url}", checked_at)
