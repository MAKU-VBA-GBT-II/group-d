"""Offline tests for Ajan 1 shared validation, serialization, and access gates."""

from __future__ import annotations

import asyncio
import builtins
import json
import ssl
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from ajan1_sources.base import (  # noqa: E402
    AccessDecision,
    AccessStatus,
    SourceAdapter,
    SourceAccessError,
    _NoRedirectHandler,
    _build_ssl_context,
    evaluate_robots,
)
from ajan1_sources.afad import (
    MAX_LIVE_RECORDS,
    AfadSourceAdapter,
    PAGE_URL,
    check_usage_guidance,
)  # noqa: E402
import ajan1_afad  # noqa: E402
from ajan1_afad import collect  # noqa: E402
from ajan1_task_result import serialize_task_result  # noqa: E402
from ajan1_validation import iso_utc, normalize_province_key, utc_now, validate_fields  # noqa: E402


class FakeSourceAdapter(SourceAdapter):
    source_id = "fixture"
    page_url = "https://fixture.invalid/events"
    terms_url = "https://fixture.invalid/terms"

    def evaluate_access(self) -> AccessDecision:
        return self.access_decision

    def normalize_records(self, raw_rows, fetched_at):
        return [], []


def canonical_record(source: str = "usgs") -> dict:
    now = utc_now().replace(microsecond=0)
    return {
        "kayit_id": "fixture-event-1",
        "tarih_saat": iso_utc(now - timedelta(minutes=5)),
        "olay_zamani": iso_utc(now - timedelta(minutes=5)),
        "enlem": 39.0,
        "boylam": 32.0,
        "derinlik_km": 10.0,
        "buyukluk": 3.2,
        "il": "Ankara",
        "ilce": "Çankaya",
        "il_anahtari": "ANKARA",
        "konum": "Çankaya (Ankara)",
        "yer": "Çankaya (Ankara)",
        "kaynak": source,
        "uretim_zamani": iso_utc(now),
        "buyukluk_turu": None,
        "eksik_alanlar": ["buyukluk_turu"],
    }


class SharedValidationTests(unittest.TestCase):
    def test_validator_accepts_new_source_ids_without_enabling_an_adapter(self):
        now = utc_now()
        for source in ("usgs", "emsc", "afad"):
            with self.subTest(source=source):
                self.assertEqual(validate_fields(canonical_record(source), now), [])

    def test_province_key_is_source_independent(self):
        self.assertEqual(normalize_province_key("Kahramanmaraş"), "KAHRAMANMARAS")

    def test_common_serializer_preserves_contract_for_source_specific_records(self):
        now = iso_utc(utc_now().replace(microsecond=0))
        message = serialize_task_result(
            records=[canonical_record("usgs")],
            status="success",
            summary="Synthetic fixture only; no live source access.",
            data_ref="memory://fixture",
            source_url="fixture://usgs",
            fetched_at=now,
            tool_trace=[{
                "tool": "unit-test",
                "command": "serialize synthetic fixture in memory",
                "started_at": now,
                "finished_at": now,
                "exit_code": 0,
            }],
            created_at=now,
        )
        output = message["payload"]["output"]
        self.assertEqual(output["kayit_sayisi"], len(output["kayitlar"]))
        self.assertEqual(output["kayitlar"][0]["kaynak"], "usgs")
        self.assertEqual(message["envelope"]["target_agent"], "cekirdek")

    def test_afad_adapter_maps_source_optional_fields_without_inference(self):
        fetched_at = iso_utc(utc_now().replace(microsecond=0))
        event_time = (utc_now() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        rows = [{
            "event_id": "12345", "event_time": event_time, "latitude": "", "longitude": "",
            "depth_km": "", "magnitude": "2.7", "magnitude_type": "", "place": "Ege Denizi",
        }]
        _, records = AfadSourceAdapter().normalize_records(rows, fetched_at)
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["tarih_saat"], record["olay_zamani"])
        self.assertEqual(record["konum"], "Ege Denizi")
        self.assertIsNone(record["enlem"])
        self.assertIsNone(record["boylam"])
        self.assertIsNone(record["il"])
        self.assertIsNone(record["ilce"])
        self.assertEqual(set(record["eksik_alanlar"]), {"buyukluk_turu", "derinlik_km", "enlem", "boylam", "il", "il_anahtari", "ilce"})


class AccessGateTests(unittest.TestCase):
    def test_access_status_values_are_explicit(self):
        self.assertEqual({status.value for status in AccessStatus}, {"allowed", "denied", "unknown"})

    def test_unknown_and_denied_never_call_data_operation(self):
        for status in (AccessStatus.UNKNOWN, AccessStatus.DENIED):
            with self.subTest(status=status.value):
                adapter = FakeSourceAdapter()
                adapter.set_access_decision(AccessDecision(status, "policy not cleared", iso_utc()))
                operation = MagicMock(return_value="must not run")
                with self.assertRaises(SourceAccessError):
                    asyncio.run(adapter.request_data(operation))
                operation.assert_not_called()

    def test_allowed_calls_data_operation(self):
        adapter = FakeSourceAdapter()
        adapter.set_access_decision(AccessDecision(AccessStatus.ALLOWED, "policy passed", iso_utc()))
        operation = MagicMock(return_value="fixture result")
        result = asyncio.run(adapter.request_data(operation))
        self.assertEqual(result, "fixture result")
        operation.assert_called_once_with()

    @patch("ajan1_sources.base.build_opener")
    def test_robots_404_is_unknown_not_allowed(self, mocked_build_opener):
        mocked_build_opener.return_value.open.side_effect = HTTPError(
            "https://fixture.invalid/robots.txt", 404, "Not Found", {}, None
        )
        decision = evaluate_robots("https://fixture.invalid/events", "test-agent")
        self.assertIs(decision.status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_explicit_robots_disallow_is_denied(self, mocked_build_opener):
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = "https://fixture.invalid/robots.txt"
        response.status = 200
        response.headers.get.return_value = "text/plain"
        response.headers.get_content_type.return_value = "text/plain"
        response.read.return_value = b"User-agent: *\nDisallow: /events\n"
        mocked_build_opener.return_value.open.return_value = response
        decision = evaluate_robots("https://fixture.invalid/events", "test-agent")
        self.assertIs(decision.status, AccessStatus.DENIED)

    @patch("ajan1_sources.base.build_opener")
    def test_all_afad_paths_must_be_allowed_by_same_robots_file(self, mocked_build_opener):
        response = self._mock_robots_response(b"User-agent: *\nDisallow: /map/\n")
        mocked_build_opener.return_value.open.return_value = response
        decision = evaluate_robots(
            "https://fixture.invalid/last-earthquakes.html",
            "test-agent",
            additional_urls=("https://fixture.invalid/map/",),
        )
        self.assertIs(decision.status, AccessStatus.DENIED)

    def test_robots_evaluation_rejects_cross_origin_additional_target_without_request(self):
        with patch("ajan1_sources.base.build_opener") as mocked_build_opener:
            decision = evaluate_robots(
                "https://fixture.invalid/events",
                "test-agent",
                additional_urls=("https://other.invalid/terms",),
            )
        self.assertIs(decision.status, AccessStatus.UNKNOWN)
        mocked_build_opener.assert_not_called()

    @patch("ajan1_sources.base.build_opener")
    def test_redirect_is_not_followed_and_returns_unknown(self, mocked_build_opener):
        mocked_build_opener.return_value.open.side_effect = HTTPError(
            "https://fixture.invalid/robots.txt", 302, "Found",
            {"Location": "https://other.invalid/robots.txt"}, None,
        )
        decision = evaluate_robots("https://fixture.invalid/events", "test-agent")
        self.assertIs(decision.status, AccessStatus.UNKNOWN)
        mocked_build_opener.return_value.open.assert_called_once()
        handler = mocked_build_opener.call_args.args[0]
        self.assertIsInstance(handler, _NoRedirectHandler)
        self.assertIsInstance(mocked_build_opener.call_args.args[1], HTTPSHandler)
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://other.invalid/"))

    def test_ssl_context_keeps_verification_enabled(self):
        ctx = _build_ssl_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)

    def _mock_robots_response(self, content: bytes, content_type: str = "text/plain"):
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = "https://fixture.invalid/robots.txt"
        response.status = 200
        response.headers.get.return_value = content_type
        response.headers.get_content_type.return_value = (
            content_type.split(";", 1)[0].lower() if content_type else "text/plain"
        )
        response.read.return_value = content
        return response

    @patch("ajan1_sources.base.build_opener")
    def test_html_content_type_is_unknown(self, mocked_build_opener):
        mocked_build_opener.return_value.open.return_value = self._mock_robots_response(
            b"<html><body>not robots</body></html>", "text/html"
        )
        self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_html_marked_text_plain_even_after_comment_is_unknown(self, mocked_build_opener):
        mocked_build_opener.return_value.open.return_value = self._mock_robots_response(
            b"<!-- gateway -->\n<html><body>not robots</body></html>"
        )
        self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_missing_or_unexpected_content_type_is_unknown(self, mocked_build_opener):
        for content_type in (None, "application/json"):
            with self.subTest(content_type=content_type):
                mocked_build_opener.return_value.open.return_value = self._mock_robots_response(
                    b"User-agent: *\nAllow: /\n", content_type
                )
                self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_malformed_robots_body_is_unknown(self, mocked_build_opener):
        mocked_build_opener.return_value.open.return_value = self._mock_robots_response(
            b"<gateway response without recognized tag>"
        )
        self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_invalid_utf8_is_unknown(self, mocked_build_opener):
        mocked_build_opener.return_value.open.return_value = self._mock_robots_response(b"User-agent: *\n\xff")
        self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_timeout_and_connection_failure_are_unknown(self, mocked_build_opener):
        for failure in (TimeoutError("timed out"), URLError("connection refused")):
            with self.subTest(failure=type(failure).__name__):
                mocked_build_opener.return_value.open.side_effect = failure
                self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    @patch("ajan1_sources.base.build_opener")
    def test_unexpected_response_error_is_unknown(self, mocked_build_opener):
        response = self._mock_robots_response(b"User-agent: *\nAllow: /\n")
        response.headers.get_content_type.side_effect = RuntimeError("malformed headers")
        mocked_build_opener.return_value.open.return_value = response
        self.assertIs(evaluate_robots("https://fixture.invalid/events", "test-agent").status, AccessStatus.UNKNOWN)

    def test_usage_policy_only_accepts_exact_http_200(self):
        adapter = FakeSourceAdapter()
        for status in (None, 199, 200, 204, 301, 302, 399, 400, 500):
            with self.subTest(status=status):
                self.assertIs(adapter.record_policy_page_status(status).status, AccessStatus.UNKNOWN)
        self.assertIs(
            adapter.record_policy_page_status(200, explicitly_allowed=True).status,
            AccessStatus.ALLOWED,
        )

    def test_afad_usage_policy_remains_unknown_without_explicit_permission(self):
        guidance = check_usage_guidance()
        self.assertEqual(guidance["status"], "unknown")
        self.assertIn("doğrulanmadı", guidance["guidance"])

    def test_dom_collector_enforces_ten_record_maximum(self):
        page = MagicMock()
        page.wait_for_function = AsyncMock()
        page.evaluate = AsyncMock(return_value=[])
        adapter = AfadSourceAdapter()
        with self.assertRaises(ValueError):
            asyncio.run(adapter.collect_visible_rows(page, MAX_LIVE_RECORDS + 1))
        page.wait_for_function.assert_not_awaited()
        page.evaluate.assert_not_awaited()

    def test_dom_collector_waits_for_rendered_table_and_uses_dom_evaluation(self):
        rows = [{"event_id": str(index)} for index in range(MAX_LIVE_RECORDS)]
        page = MagicMock()
        page.wait_for_function = AsyncMock()
        page.evaluate = AsyncMock(return_value=rows)
        result = asyncio.run(AfadSourceAdapter().collect_visible_rows(page, MAX_LIVE_RECORDS))
        self.assertEqual(result, rows)
        page.wait_for_function.assert_awaited_once()
        page.evaluate.assert_awaited_once()
        script, limit = page.evaluate.await_args.args
        self.assertEqual(limit, MAX_LIVE_RECORDS)
        self.assertIn("rows.slice(1, limit + 1)", script)
        self.assertIn("document.querySelectorAll('table')", script)
        self.assertNotIn("fetch(", script)
        self.assertNotIn("XMLHttpRequest", script)

    def test_afad_data_page_is_never_requested_for_unknown_or_denied(self):
        for status in (AccessStatus.UNKNOWN, AccessStatus.DENIED):
            with self.subTest(status=status.value):
                adapter = AfadSourceAdapter()
                adapter.set_access_decision(AccessDecision(status, "policy not cleared", iso_utc()))
                page = MagicMock()
                page.goto = AsyncMock()
                with self.assertRaises(SourceAccessError):
                    asyncio.run(adapter.request_page(page, PAGE_URL, wait_until="domcontentloaded"))
                page.goto.assert_not_awaited()

    def test_collector_never_imports_or_launches_browser_before_permission(self):
        for status in (AccessStatus.UNKNOWN, AccessStatus.DENIED, AccessStatus.ALLOWED):
            with self.subTest(status=status.value), tempfile.TemporaryDirectory() as temp_dir:
                decision = AccessDecision(status, "fixture policy result", iso_utc())
                output_dir = Path(temp_dir) / "data"
                log_dir = Path(temp_dir) / "logs"
                with (
                    patch.object(AfadSourceAdapter, "evaluate_access", return_value=decision),
                    patch.object(ajan1_afad, "make_logger", return_value=(MagicMock(), Path(temp_dir) / "run.log")),
                    patch("builtins.__import__", wraps=builtins.__import__) as mocked_import,
                ):
                    result_path = asyncio.run(collect(MAX_LIVE_RECORDS, output_dir, log_dir))
                self.assertFalse(
                    any(call.args and call.args[0] == "playwright.async_api" for call in mocked_import.call_args_list)
                )
                result = json.loads(result_path.read_text(encoding="utf-8"))
                self.assertEqual(result["payload"]["status"], "failed")
                self.assertEqual(result["payload"]["output"]["kayitlar"], [])


if __name__ == "__main__":
    unittest.main()
