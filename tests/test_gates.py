#!/usr/bin/env python3
"""2026-12-26 승인 6건 — 자동 게이트 · 유니버스 스냅샷 · 종이 거래 장부 단위 테스트.

실행:  python3 tmp/stock-deploy/tests/test_gates.py -v
"""
import json
import os
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
WS = os.path.dirname(os.path.dirname(REPO))
TOOLS = os.path.join(REPO, "tools")
sys.path.insert(0, TOOLS)

import paper_ledger as pl  # noqa: E402
import universe_snapshot as us  # noqa: E402
import verify_all as va  # noqa: E402

DOCS = os.path.join(WS, "documents", "krx-swing")
DATA = os.path.join(WS, "work", "quant", "data")


class UniverseSnapshotTest(unittest.TestCase):
    ROWS = [
        {"market": "KOSPI", "code": "005930", "name": "삼성전자", "endType": "stock", "tradable": "tradable", "status": "OPEN", "traded": "2026-12-24T18:00:00+09:00"},
        {"market": "KOSDAQ", "code": "000660", "name": "테스트", "endType": "stock", "tradable": "halt", "status": "CLOSE", "traded": "2026-12-24T18:01:25+09:00"},
        {"market": "KOSPI", "code": "999999", "name": "ETF", "endType": "etf", "tradable": "tradable", "status": "CLOSE", "traded": "2026-12-24T18:00:10+09:00"},
    ]

    def test_constituent_hash_is_order_independent(self):
        self.assertEqual(us.constituent_hash(self.ROWS), us.constituent_hash(list(reversed(self.ROWS))))

    def test_constituent_hash_changes_with_membership(self):
        changed = [dict(r) for r in self.ROWS]
        changed[0]["tradable"] = "halt"
        self.assertNotEqual(us.constituent_hash(self.ROWS), us.constituent_hash(changed))

    def test_universe_snapshot_id_format(self):
        h = us.constituent_hash(self.ROWS)
        sid = us.make_universe_snapshot_id("2026-12-24", h)
        self.assertRegex(sid, r"^us1-20261224-[0-9a-f]{12}$")

    def test_universe_snapshot_id_rejects_bad_date(self):
        with self.assertRaises(ValueError):
            us.make_universe_snapshot_id("20261224", "sha256:" + "a" * 64)

    def test_build_entry_fields(self):
        e = us.build_snapshot_entry(self.ROWS, "/x/universe_raw_1224.json")
        self.assertEqual(e["effectiveDate"], "2026-12-24")
        self.assertEqual(e["sourcePublishedAt"], "2026-12-24T18:01:25+09:00")
        self.assertEqual(e["constituentCount"], 3)
        self.assertEqual(e["stockCount"], 2)
        self.assertEqual(e["tradableCount"], 2)
        self.assertEqual(e["tradingHaltCount"], 1)
        self.assertEqual(e["suspensionHistory"]["count"], 1)
        self.assertEqual(e["suspensionHistory"]["items"][0]["code"], "000660")
        self.assertEqual(e["delistingHistory"]["status"], "unavailable")
        self.assertEqual(e["delistingHistory"]["label"], us.UNAVAILABLE_LABEL)
        self.assertEqual(e["status"], "available")
        self.assertEqual(len(e["fullHash"]), 64)
        self.assertEqual(e["constituentHash"], "sha256:" + e["fullHash"])
        self.assertTrue(e["universeSnapshotId"].endswith(e["fullHash"][:12]))
        for k in us.SCHEMA_FIELDS:
            self.assertIn(k, e)
        self.assertIsNone(e["listedDate"])          # 원천에 없으면 null (지어내지 않음)
        self.assertIsNone(e["delistedDate"])
        self.assertIsNone(e["haltReason"])
        self.assertIsNone(e["priceAdjustFactor"])
        self.assertIsNone(e["effectiveTo"])
        self.assertIsNone(e["collectedAt"])           # 가짜 경로 — 파일 mtime 없음
        self.assertIn("listedDate", e["unavailableFields"])

    def test_effective_date_from_filename_when_no_traded(self):
        rows = [{"code": "005930", "market": "KOSPI", "endType": "stock", "tradable": "tradable", "status": "CLOSE"}]
        self.assertEqual(us.effective_date_of(rows, "universe_raw_1207.json"), "2026-12-07")

    def test_unavailable_entry_label(self):
        u = us.unavailable_entry("2026-11-30")
        self.assertEqual(u["status"], "unavailable")
        self.assertIsNone(u["universeSnapshotId"])
        self.assertEqual(u["label"], "재현 불가 (snapshot unavailable)")

    def test_lookup_real_registry(self):
        reg = us.load_registry(None, DATA)
        hit = us.lookup(reg, "2026-12-24")
        self.assertTrue(hit["universeSnapshotId"].startswith("us1-20261224-"))
        miss = us.lookup(reg, "2026-11-30")
        self.assertEqual(miss["status"], "unavailable")
        self.assertEqual(miss["label"], "재현 불가 (snapshot unavailable)")

    def test_real_registry_validates(self):
        reg = us.load_registry(None, DATA)
        self.assertEqual(us.validate_registry(reg, DATA), [])
        self.assertGreaterEqual(len(reg["availableDates"]), 5)

    def test_validate_registry_detects_tamper(self):
        reg = us.load_registry(None, DATA)
        bad = json.loads(json.dumps(reg))
        d = bad["availableDates"][0]
        bad["snapshots"][d]["universeSnapshotId"] = "us1-19990101-000000000000"
        self.assertTrue(us.validate_registry(bad, recompute=False))
        bad2 = json.loads(json.dumps(reg))
        bad2["snapshots"][d]["delistingHistory"]["label"] = "있음"
        self.assertTrue(us.validate_registry(bad2, recompute=False))

    def test_validate_registry_rejects_empty(self):
        self.assertTrue(us.validate_registry({"schemaVersion": us.SCHEMA_VERSION, "snapshots": {}}))


class PaperLedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paper-ledger-")
        self.path = os.path.join(self.tmp, "paper_ledger.jsonl")

    def _entry(self, **kw):
        base = dict(track="A", code="005930", name="테스트", signal_date="2026-12-24",
                    calc_time="2026-12-24T17:55:00+09:00", entry_date="2026-12-28",
                    entry_time="2026-12-28T09:02:00+09:00", entry_ref_price=10000)
        base.update(kw)
        return pl.make_entry(**base)

    def test_cost_scenarios_defaults(self):
        sc = pl.cost_scenarios(1.0)
        self.assertEqual(sc["base"], 0.7)
        self.assertEqual(sc["sensitivity"], 0.65)
        self.assertEqual(sc["stress"], 0.5)
        self.assertEqual(sc["stress_2x"], 0.4)
        self.assertEqual(pl.DEFAULT_COSTS, {"base": 0.30, "sensitivity": 0.35, "stress": 0.50, "stress_2x": 0.60})

    def test_stress_positive_gate(self):
        self.assertTrue(pl.stress_positive(1.0)["pass"])
        self.assertFalse(pl.stress_positive(0.55)["pass"])   # 0.50%는 +, 0.60%는 -
        self.assertFalse(pl.stress_positive(0.30)["pass"])

    def test_entry_fields(self):
        e = self._entry()
        for k in ("id", "entryDate", "entryRefPrice", "entryRefBasis", "exitDate", "exitReason",
                  "netReturnPct", "slippageMemo", "signalDate", "calcTime", "entryTime",
                  "entryPriceSourceAt", "bid", "ask", "tradable", "haltOrLockStatus",
                  "unfilledReason", "fillRatio", "costBreakdown"):
            self.assertIn(k, e)
        self.assertEqual(e["entryRefBasis"], "09:02_open")
        self.assertEqual(e["status"], "open")
        self.assertIsNone(e["netReturnPct"])
        self.assertEqual(e["fillRatio"], 1.0)
        self.assertEqual(e["haltOrLockStatus"], "확인 불가")   # tradable 미수신 → 지어내지 않음
        self.assertAlmostEqual(sum(e["costBreakdown"].values()), 0.3, places=9)

    def test_entry_unavailable_price_is_null(self):
        e = self._entry(entry_ref_price=None)
        self.assertEqual(e["entryRefBasis"], "unavailable")
        self.assertIsNone(e["entryRefPrice"])

    def test_entry_unavailable_with_price_rejected(self):
        with self.assertRaises(pl.PaperLedgerError):
            self._entry(entry_ref_price=10000, entry_ref_basis="unavailable")

    def test_entry_lookahead_calc_after_entry_rejected(self):
        with self.assertRaises(pl.PaperLedgerError):
            self._entry(calc_time="2026-12-28T09:05:00+09:00")

    def test_entry_signal_date_must_precede_entry_date(self):
        with self.assertRaises(pl.PaperLedgerError):
            self._entry(signal_date="2026-12-28")

    def test_calc_lt_entry_helpers(self):
        self.assertTrue(pl.check_calc_lt_entry("2026-12-24T17:55:00+09:00", "2026-12-28T09:02:00+09:00")[0])
        self.assertFalse(pl.check_calc_lt_entry("2026-12-28T09:02:01+09:00", "2026-12-28T09:02:00+09:00")[0])
        # 같음 '=' 도 저장 거부 (엄격 부등호 calcTime < entryTime)
        self.assertFalse(pl.check_calc_lt_entry("2026-12-28T09:02:00+09:00", "2026-12-28T09:02:00+09:00")[0])
        with self.assertRaises(pl.PaperLedgerError):
            self._entry(calc_time="2026-12-28T09:02:00+09:00")

    def test_init_empty_ledger_has_zero_entries(self):
        pl.init_ledger(self.path)
        self.assertEqual(os.path.getsize(self.path), 0)
        self.assertEqual(pl.load_ledger(self.path), [])
        agg = pl.aggregate(pl.load_ledger(self.path))
        self.assertEqual(agg["n"], 0)
        self.assertIsNone(agg["avgNetPct"])

    def test_append_close_aggregate(self):
        pl.init_ledger(self.path)
        e = self._entry()
        pl.append_entry(e, self.path)
        r = pl.close_entry(e["id"], exit_date="2027-01-08", exit_price=11000, exit_reason="target",
                           slippage_memo="09:02 시초가 10,050 → 체결 10,100 (+0.5%)", path=self.path)
        self.assertEqual(r["status"], "closed")
        self.assertAlmostEqual(r["grossReturnPct"], 10.0, places=4)
        self.assertAlmostEqual(r["netReturnPct"], 9.7, places=4)
        agg = pl.aggregate(pl.load_ledger(self.path))
        self.assertEqual(agg["n"], 1)
        self.assertEqual(agg["closed"], 1)
        self.assertEqual(agg["winRatePct"], 100.0)
        self.assertAlmostEqual(agg["byCost"]["stress_2x"]["avgNetPct"], 9.4, places=4)
        self.assertEqual(agg["slippageMemoCount"], 1)

    def test_close_unavailable_entry_does_not_invent_return(self):
        pl.init_ledger(self.path)
        e = self._entry(entry_ref_price=None)
        pl.append_entry(e, self.path)
        r = pl.close_entry(e["id"], exit_date="2027-01-08", exit_price=11000, exit_reason="target", path=self.path)
        self.assertEqual(r["status"], "unavailable")
        self.assertIsNone(r["netReturnPct"])
        self.assertEqual(pl.aggregate(pl.load_ledger(self.path))["closed"], 0)

    def test_duplicate_id_rejected(self):
        pl.init_ledger(self.path)
        e = self._entry()
        pl.append_entry(e, self.path)
        with self.assertRaises(pl.PaperLedgerError):
            pl.append_entry(e, self.path)

    def test_close_twice_rejected(self):
        pl.init_ledger(self.path)
        e = self._entry()
        pl.append_entry(e, self.path)
        pl.close_entry(e["id"], exit_date="2027-01-08", exit_price=11000, exit_reason="target", path=self.path)
        with self.assertRaises(pl.PaperLedgerError):
            pl.close_entry(e["id"], exit_date="2027-01-08", exit_price=11000, exit_reason="target", path=self.path)

    def test_aggregate_scenarios_on_mixed_returns(self):
        entries = [
            {"status": "closed", "grossReturnPct": 2.0},
            {"status": "closed", "grossReturnPct": -1.0},
            {"status": "open"},
        ]
        agg = pl.aggregate(entries)
        self.assertEqual(agg["n"], 3)
        self.assertEqual(agg["closed"], 2)
        self.assertEqual(agg["open"], 1)
        self.assertAlmostEqual(agg["avgNetPct"], (1.7 + -1.3) / 2, places=4)
        self.assertEqual(agg["winRatePct"], 50.0)


class ExperimentsRegistryTest(unittest.TestCase):
    SAMPLE = """# 대장
## 기각 / 종료된 실험
| ID | 가설 | 출처 | 핵심 결과 | 판정 | 보고서 |
| --- | --- | --- | --- | --- | --- |
| `EXP-001` | 가설1 | 출처 | 결과 | **기각** | `rep1.md` |
| `EXP-002` | 가설2 | 출처 | 결과 | **기각** | `rep2.md` |
| `EXP-004` | 가설4 | 출처 |  | **기각** | `` |
> **OHLCV 결론**: 탐색 종료.
## 동결 관찰
| `OBS-001` | 정의 | 동결 관찰 | 규칙 |
### `EXP-005` (보류)
- 사전 상태: `보류`
"""

    def test_parse_detects_gap_and_missing_reason(self):
        p = va.parse_experiments_md(self.SAMPLE)
        self.assertIn("EXP-003", p["missingIds"])
        self.assertEqual(p["attempted"], 4)
        self.assertEqual(p["rejected"], 3)
        self.assertEqual(p["pending"], 1)
        self.assertEqual(p["denominator"], 4)
        self.assertTrue(any("EXP-004" in x and ("보고서" in x or "기각 사유" in x) for x in p["issues"]))
        self.assertTrue(p["ohlcvClosed"])

    def test_parse_real_registry(self):
        text = open(os.path.join(DOCS, "experiments.md"), encoding="utf-8").read()
        p = va.parse_experiments_md(text, DOCS)
        self.assertEqual(p["issues"], [])
        self.assertTrue(p["ok"])
        self.assertEqual(p["attempted"], 12)
        self.assertEqual(p["rejectedIds"], ["EXP-001", "EXP-002", "EXP-003", "EXP-004", "EXP-005", "EXP-006", "EXP-008", "EXP-009", "EXP-012"])
        self.assertEqual(p["pendingIds"], ["EXP-007"])
        self.assertEqual(p["adoptedIds"], ["EXP-010", "EXP-011"])
        self.assertEqual(p["frozenIds"], ["OBS-001", "OBS-002"])
        self.assertEqual(p["denominator"], 12)
        self.assertEqual(p["passRatePct"], 16.7)
        self.assertEqual(p["adopted"], 2)
        self.assertEqual(p["missingIds"], [])

    def test_cross_check_real_verification(self):
        text = open(os.path.join(DOCS, "experiments.md"), encoding="utf-8").read()
        p = va.parse_experiments_md(text, DOCS)
        data = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        self.assertEqual(va.cross_check_experiments_registry(p, data["verification"]), [])
        bad = json.loads(json.dumps(data["verification"]))
        bad["pending"] = [{"id": "EXP-006"}, {"id": "EXP-007"}]
        self.assertTrue(va.cross_check_experiments_registry(p, bad))

    def test_real_registry_has_role_and_opendart_axis(self):
        text = open(os.path.join(DOCS, "experiments.md"), encoding="utf-8").read()
        self.assertIn("손실 방지", text)
        self.assertIn("후보 압축기", text)
        self.assertIn("OpenDART", text)


class GateHelperTest(unittest.TestCase):
    def test_cost_sensitivity_gate(self):
        g = va.cost_sensitivity_gate(1.0)
        self.assertTrue(g["ok"])
        self.assertEqual(g["thresholds"], [0.30, 0.35, 0.50, 0.60])

    def test_lineage_same_session_match(self):
        r = va.lineage_compare(19900, 19900, "minute_1530", "minute_1530")
        self.assertTrue(r["pass"])
        self.assertEqual(r["status"], "match")

    def test_lineage_same_session_mismatch_fails(self):
        r = va.lineage_compare(19900, 19950, "minute_1530", "minute_1530")
        self.assertFalse(r["pass"])
        self.assertEqual(r["status"], "mismatch")

    def test_lineage_different_session_is_separated_warning(self):
        r = va.lineage_compare(19900, 19900, "minute_1530", "daily_after_hours")
        self.assertFalse(r["pass"])
        self.assertEqual(r["status"], "session_mismatch")
        self.assertIn("경고", r["warning"])
        self.assertIn("분리", r["warning"])

    def test_normalize_session(self):
        self.assertEqual(va.normalize_session("minute_1530"), "minute_1530")
        self.assertEqual(va.normalize_session("daily_afterhours_fallback"), "daily_after_hours")
        self.assertEqual(va.normalize_session("daily_after_hours"), "daily_after_hours")
        self.assertEqual(va.normalize_session(None), "unavailable")

    def test_eval_date_must_be_after_base_date(self):
        self.assertEqual(va.check_eval_dates([{"date": "2026-12-23", "evalDate": "2026-12-24"}]), [])
        self.assertTrue(va.check_eval_dates([{"date": "2026-12-24", "evalDate": "2026-12-24"}]))
        self.assertTrue(va.check_eval_dates([{"date": "2026-12-24", "evalDate": "2026-12-23"}]))
        self.assertTrue(va.check_eval_dates([{"date": "2026-12-23", "evalDate": "2026-12-24",
                                              "sensitivity": {"evalDate": "2026-12-23"}}]))

    def test_runtime_order(self):
        m = {"generatedAt": "2026-12-25T20:59:16+09:00", "sessionAsOf": "2026-12-24T15:30:00+09:00"}
        s = {"asOf": "2026-12-24T15:30:00+09:00"}
        self.assertEqual(va.check_runtime_order(m, s), [])
        self.assertTrue(va.check_runtime_order(m, {"asOf": "2026-12-26T09:00:00+09:00"}))

    def test_privacy_scan(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "app.js")
            open(p, "w", encoding="utf-8").write("var x = '049630 재영솔루텍';")
            self.assertTrue(va.privacy_scan([p]))
            open(p, "w", encoding="utf-8").write("var pin = '0813';")
            self.assertTrue(any("0813" in x for x in va.privacy_scan([p])))
            open(p, "w", encoding="utf-8").write("var ok = '01234567890';")
            self.assertEqual(va.privacy_scan([p]), [])


class TruthStaleTest(unittest.TestCase):
    TRUTH = "> **기준일**: `2026-12-26 05:10 KST` (`run_id: 22`, `snapshot_id: 20261225T205916-r22-794511`)\n> **기준 커밋 해시**: `e705aec` (`origin/main`)\n"
    MAN = {"snapshot_id": "20261225T205916-r22-794511", "run_id": 22}

    def test_parse_truth(self):
        t = va.parse_truth_md(self.TRUTH)
        self.assertEqual(t, {"commit": "e705aec", "runId": 22, "snapshotId": "20261225T205916-r22-794511"})

    def test_head_match_ok(self):
        r = va.truth_staleness(self.TRUTH, head_full="e705aec1234567890", parent_full="0000000", manifest=self.MAN)
        self.assertFalse(r["stale"])
        self.assertEqual(r["status"], "ok")
        self.assertTrue(r["snapshotMatch"])
        self.assertTrue(r["runMatch"])

    def test_head_mismatch_prints_stale(self):
        r = va.truth_staleness(self.TRUTH, head_full="abcdef1234567890", parent_full="1111111", manifest=self.MAN)
        self.assertTrue(r["stale"])
        self.assertEqual(r["status"], "stale")
        self.assertIn("낡음 경고 (STALE)", r["message"])

    def test_parent_match_is_ok_parent(self):
        r = va.truth_staleness(self.TRUTH, head_full="abcdef1234567890", parent_full="e705aec1234567890", manifest=self.MAN)
        self.assertFalse(r["stale"])
        self.assertEqual(r["status"], "ok_parent")

    def test_snapshot_mismatch_stale(self):
        man = {"snapshot_id": "20261228T080000-r23-xxxxxx", "run_id": 23}
        r = va.truth_staleness(self.TRUTH, head_full="e705aec1234567890", parent_full="0000000", manifest=man)
        self.assertTrue(r["stale"])
        self.assertIn("낡음 경고 (STALE)", r["message"])
        self.assertFalse(r["snapshotMatch"])
        self.assertFalse(r["runMatch"])

    def test_missing_hash_stale(self):
        r = va.truth_staleness("no hash here", head_full="e705aec", parent_full="0000000", manifest=self.MAN)
        self.assertTrue(r["stale"])
        self.assertIn("낡음 경고 (STALE)", r["message"])

    def test_no_git_is_unreadable_stale(self):
        r = va.truth_staleness(self.TRUTH, head_full=None, parent_full=None, manifest=self.MAN)
        self.assertTrue(r["stale"])
        self.assertEqual(r["status"], "unreadable")


class VerifyAllIntegrationTest(unittest.TestCase):
    """실제 저장소 데이터에 대해 게이트 실행 (G6 git 해시는 별도 수동 검증)."""

    @classmethod
    def setUpClass(cls):
        cls.res = va.run_all(use_git=False)

    def test_seventeen_gates_present(self):
        self.assertEqual([g["id"] for g in self.res["gates"]],
                         ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10",
                          "G11", "G12", "G13", "G14", "G15", "G16", "G17"])

    def test_all_but_git_hash_pass(self):
        failed = [g["id"] for g in self.res["gates"] if not g["ok"] and g["id"] != "G6"]
        self.assertEqual(failed, [])

    def test_real_universe_and_ledger(self):
        self.assertIn("2026-12-24", self.res["universe"]["snapshots"])
        self.assertEqual(self.res["paperLedger"]["n"], 0)

    def test_shared_miniapp_privacy_clean(self):
        share = os.path.join(WS, "mini-apps", "krx-swing-share")
        files = [os.path.join(share, f) for f in os.listdir(share) if os.path.isfile(os.path.join(share, f))]
        self.assertEqual(va.privacy_scan(files), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
