from __future__ import annotations

import sys
import json
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ajan1_sources.base import AccessDecision, AccessStatus, SourceAccessError
from ajan1_sources.geonet import GeoNetSourceAdapter, MAX_LIVE_RECORDS, extract_location_from_html
from ajan1_task_result import serialize_task_result
from ajan1_validation import iso_utc, utc_now, validate_task_result


class FakePage:
    def __init__(self, rows=None, fail=False):
        self.rows = rows or []
        self.fail = fail
        self.goto_calls = 0

    async def goto(self, *args, **kwargs):
        self.goto_calls += 1
        return None

    async def wait_for_selector(self, *args, **kwargs):
        if self.fail:
            raise RuntimeError("empty or malformed DOM")

    def locator(self, selector):
        return FakeLocator(self.rows)


class FakeLocator:
    def __init__(self, rows):
        self.rows = rows

    async def evaluate_all(self, expression, limit):
        return self.rows[:limit]


class GeoNetAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_and_denied_access_never_navigate(self):
        for state in (AccessStatus.UNKNOWN, AccessStatus.DENIED):
            adapter = GeoNetSourceAdapter()
            adapter.set_access_decision(AccessDecision(state, "blocked by robots", "2026-12-02T00:00:00Z"))
            page = FakePage()
            with self.assertRaises(SourceAccessError):
                await adapter.request_page(page)
            self.assertEqual(page.goto_calls, 0)

    def test_unknown_robots_stops_before_other_policy_requests(self):
        adapter = GeoNetSourceAdapter()
        unknown = AccessDecision(AccessStatus.UNKNOWN, "bad robots response", "2026-12-02T00:00:00Z")
        with patch("ajan1_sources.geonet.evaluate_robots", return_value=unknown) as robots:
            result = adapter.evaluate_access()
        self.assertEqual(result.status, AccessStatus.UNKNOWN)
        robots.assert_called_once()


class GeoNetDomTests(unittest.IsolatedAsyncioTestCase):
    async def test_dom_collection_caps_at_ten(self):
        rows = [{"event_id": str(i), "magnitude_text": "2.1", "source_time_text": "time"} for i in range(20)]
        adapter = GeoNetSourceAdapter()
        result = await adapter.collect_visible_rows(FakePage(rows), limit=MAX_LIVE_RECORDS)
        self.assertEqual(len(result), 10)
        with self.assertRaises(ValueError):
            await adapter.collect_visible_rows(FakePage(rows), limit=11)

    async def test_empty_or_malformed_dom_propagates_failure(self):
        with self.assertRaisesRegex(RuntimeError, "empty or malformed DOM"):
            await GeoNetSourceAdapter().collect_visible_rows(FakePage(fail=True))

    def test_optional_null_fields_are_accepted_and_listed_without_fabrication(self):
        rows = [{
            "event_id": "2026p000001",
            "event_time_utc": "2026-12-02T00:00:00Z",
            "magnitude_text": "2.9",
            "location_text": "15 km north-east of Paraparaumu",
            "depth_km": 27,
        }]
        accepted, rejected = GeoNetSourceAdapter().normalize_records(rows, "2026-12-02T00:00:00Z")
        self.assertEqual(rejected, [])
        self.assertEqual(len(accepted), 1)
        record = accepted[0]
        self.assertEqual(record["buyukluk"], 2.9)
        self.assertEqual(record["konum"], "15 km north-east of Paraparaumu")
        self.assertEqual(record["tarih_saat"], "2026-12-02T00:00:00Z")
        self.assertIsNone(record["enlem"])
        self.assertIsNone(record["boylam"])
        self.assertIsNone(record["il"])
        self.assertIsNone(record["ilce"])
        self.assertNotIn("0", record.values())
        self.assertNotIn("", record.values())
        self.assertEqual(record["eksik_alanlar"], ["boylam", "buyukluk_turu", "enlem", "il", "il_anahtari", "ilce"])

    def test_required_source_facts_are_rejected_when_missing(self):
        for field, value in (("magnitude_text", ""), ("event_time_utc", None), ("location_text", "")):
            with self.subTest(field=field):
                row = {
                    "event_id": "2026p000001",
                    "event_time_utc": "2026-12-02T00:00:00Z",
                    "magnitude_text": "2.9",
                    "location_text": "Aotearoa region",
                    "depth_km": None,
                }
                row[field] = value
                accepted, rejected = GeoNetSourceAdapter().normalize_records([row], "2026-12-02T00:00:00Z")
                self.assertEqual(accepted, [])
                self.assertEqual(len(rejected), 1)

    def test_existing_real_geonet_dom_records_pass_new_source_independent_schema(self):
        root = Path(__file__).resolve().parents[1]
        raw_path = root / "data/ajan1/geonet/geonet-raw-20261202T153015Z.json"
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        self.assertIs(raw["synthetic"], False)
        self.assertEqual(raw["license"]["attribution"], "GeoNet / Earth Sciences New Zealand")
        self.assertIn("CC BY 3.0", raw["license"]["name"])
        rows = []
        for observed in raw["observations"]:
            row = dict(observed)
            row["location_text"] = extract_location_from_html(raw["raw_html"], row["event_id"])
            rows.append(row)
        records, rejected = GeoNetSourceAdapter().normalize_records(rows, raw["source"]["fetched_at"])
        self.assertEqual(len(records), 10)
        self.assertEqual(rejected, [])
        self.assertTrue(all(record["konum"] and record["kayit_id"] for record in records))
        self.assertTrue(all(record["enlem"] is None and record["boylam"] is None for record in records))
        self.assertTrue(all(record["il"] is None and record["ilce"] is None for record in records))
        self.assertEqual(len({record["kayit_id"] for record in records}), 10)

    def test_failed_empty_task_result_matches_common_contract_and_uuid4(self):
        result = serialize_task_result(
            [],
            "failed",
            "GeoNet observation not canonicalizable; no values invented.",
            "data/ajan1/geonet/raw.json",
            "https://www.geonet.org.nz/earthquake/weak",
            "2026-12-02T00:00:00Z",
            [{"tool": "playwright", "command": "offline contract fixture", "started_at": "2026-12-02T00:00:00Z", "finished_at": "2026-12-02T00:00:00Z", "exit_code": 0}],
        )
        self.assertEqual(validate_task_result(result), [])
        self.assertEqual(result["envelope"]["target_agent"], "cekirdek")
        self.assertEqual(result["payload"]["output"]["kayit_sayisi"], len(result["payload"]["output"]["kayitlar"]))
        for value in (result["envelope"]["msg_id"], result["envelope"]["run_id"], result["payload"]["task_id"]):
            self.assertEqual(uuid.UUID(value).version, 4)

    def test_task_result_accepts_source_optional_nulls_and_enforces_uuid4(self):
        now = iso_utc(utc_now().replace(microsecond=0))
        records, rejected = GeoNetSourceAdapter().normalize_records([{
            "event_id": "2026p000001", "event_time_utc": now, "magnitude_text": "2.9",
            "location_text": "15 km north-east of Paraparaumu", "depth_km": None,
        }], now)
        self.assertFalse(rejected)
        result = serialize_task_result(
            records, "partial", "Some source-dependent fields are unavailable.",
            "memory://geonet-fixture", "https://www.geonet.org.nz/earthquake/weak", now,
            [{"tool": "unit-test", "command": "validate offline record", "started_at": now, "finished_at": now, "exit_code": 0}],
            created_at=now,
        )
        self.assertEqual(validate_task_result(result), [])
        self.assertEqual(result["payload"]["output"]["kayit_sayisi"], 1)


if __name__ == "__main__":
    unittest.main()
