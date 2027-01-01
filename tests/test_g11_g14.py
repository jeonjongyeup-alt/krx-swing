#!/usr/bin/env python3
"""2026-12-26 스윙방 #150 4건 — G11 신선도 게이트 · G12 실험 해시 체인 · G13 합성 리허설 · G14 heartbeat.

실행:  python3 tmp/stock-deploy/tests/test_g11_g14.py -v
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
WS = os.path.dirname(os.path.dirname(REPO))
TOOLS = os.path.join(REPO, "tools")
sys.path.insert(0, TOOLS)

import experiments_chain as ec  # noqa: E402
import freshness_gate as fg  # noqa: E402
import paper_ledger as pl  # noqa: E402
import rehearsal_sim as rs  # noqa: E402
import update_data as ud  # noqa: E402
import verify_all as va  # noqa: E402

KST = timezone(timedelta(hours=9))
DATA = os.path.join(WS, "work", "quant", "data")
DOCS = os.path.join(WS, "documents", "krx-swing")


class FreshnessGateTest(unittest.TestCase):
    def setUp(self):
        self.cal = fg.load_krx_calendar()
        self.manifest = rs.synthetic_manifest(self.cal)
        self.hs = rs.synthetic_hist_source()
        self.derived = rs.synthetic_derived()
        self.now = datetime(2026, 12, 25, 21, 0, tzinfo=KST)

    def test_parse_kst_strict_accepts_only_plus09(self):
        dt, err = fg.parse_kst_strict("2026-12-25T20:00:00+09:00")
        self.assertIsNone(err)
        self.assertEqual(dt.utcoffset(), timedelta(hours=9))
        self.assertEqual(fg.parse_kst_strict("2026-12-25T11:00:00Z")[1], "timezone_not_kst")
        self.assertEqual(fg.parse_kst_strict("2026-12-25T11:00:00+00:00")[1], "timezone_not_kst")
        self.assertEqual(fg.parse_kst_strict("2026-12-25T20:00:00")[1], "timezone_missing")
        self.assertEqual(fg.parse_kst_strict(None)[1], "missing_timestamp")
        self.assertEqual(fg.parse_kst_strict("not-a-date")[1], "invalid_timestamp_format")

    def test_trading_day_calendar(self):
        self.assertTrue(fg.trading_day_check("2026-12-24", self.cal)["ok"])
        self.assertEqual(fg.trading_day_check("2026-12-25", self.cal)["code"], "krx_holiday")
        self.assertEqual(fg.trading_day_check("2026-12-26", self.cal)["code"], "krx_holiday_weekend")
        self.assertEqual(fg.trading_day_check("2026-12-31", self.cal)["code"], "krx_holiday")
        sp = fg.trading_day_check("2027-01-04", self.cal)
        self.assertTrue(sp["ok"])
        self.assertIn("10:00", sp["message"])
        self.assertEqual(fg.trading_day_check("2028-01-03", self.cal)["code"], "calendar_out_of_range")

    def test_norm_day_compact(self):
        self.assertEqual(fg.norm_day("20261224"), "2026-12-24")
        self.assertEqual(fg.norm_day("2026-12-24"), "2026-12-24")

    def test_valid_synthetic_passes(self):
        r = fg.validate_derived(self.derived, self.manifest, self.hs, now=self.now, cal=self.cal)
        self.assertTrue(r["ok"])
        self.assertEqual(r["status"], "fresh")
        self.assertFalse(r["blocked"])

    def test_snapshot_mismatch_blocks(self):
        r = fg.validate_derived(rs.synthetic_derived(sourceSnapshotId="X"), self.manifest, self.hs, now=self.now, cal=self.cal)
        self.assertFalse(r["ok"])
        self.assertIn("source_snapshot_mismatch", r["reasons"])

    def test_missing_fields_block(self):
        d = dict(self.derived); d.pop("sourceSnapshotId")
        self.assertIn("derived_source_snapshot_missing",
                      fg.validate_derived(d, self.manifest, self.hs, now=self.now, cal=self.cal)["reasons"])
        d = dict(self.derived); d.pop("generatedAt")
        self.assertIn("derived_generated_missing",
                      fg.validate_derived(d, self.manifest, self.hs, now=self.now, cal=self.cal)["reasons"])
        d = dict(self.derived); d.pop("baseDate")
        self.assertIn("derived_base_date_missing",
                      fg.validate_derived(d, self.manifest, self.hs, now=self.now, cal=self.cal)["reasons"])

    def test_timezone_utc_blocks_both_sides(self):
        r = fg.validate_derived(rs.synthetic_derived(generatedAt="2026-12-25T11:00:00Z"), self.manifest, self.hs,
                                now=self.now, cal=self.cal)
        self.assertIn("derived_generated_timezone_not_kst", r["reasons"])
        m = rs.synthetic_manifest(self.cal, generatedAt="2026-12-25T11:00:00+00:00")
        r = fg.validate_derived(self.derived, m, self.hs, now=self.now, cal=self.cal)
        self.assertIn("manifest_generated_timezone_not_kst", r["reasons"])

    def test_derived_older_than_source_blocks(self):
        r = fg.validate_derived(rs.synthetic_derived(generatedAt="2026-12-25T10:00:00+09:00"), self.manifest, self.hs,
                                now=self.now, cal=self.cal)
        self.assertIn("derived_older_than_source", r["reasons"])

    def test_holiday_and_weekend_base_block(self):
        m = rs.synthetic_manifest(self.cal, tradeDate="2026-12-25", generatedAt="2026-12-25T21:00:00+09:00")
        d = rs.synthetic_derived(baseDate="2026-12-25", generatedAt="2026-12-25T21:00:00+09:00")
        r = fg.validate_derived(d, m, self.hs, now=self.now, cal=self.cal)
        self.assertFalse(r["ok"])
        self.assertTrue(any("krx_holiday" in x for x in r["reasons"]), r["reasons"])
        m2 = rs.synthetic_manifest(self.cal, tradeDate="2026-12-26", generatedAt="2026-12-26T21:00:00+09:00")
        d2 = rs.synthetic_derived(baseDate="2026-12-26", generatedAt="2026-12-26T21:00:00+09:00")
        r2 = fg.validate_derived(d2, m2, self.hs, now=self.now, cal=self.cal)
        self.assertTrue(any("krx_holiday_weekend" in x for x in r2["reasons"]), r2["reasons"])

    def test_hist_source_stale_window_blocks(self):
        hs = rs.synthetic_hist_source(window={"from": "2026-12-18", "to": "2026-12-23",
                                             "days": ["20261218", "20261221", "20261222", "20261223"]})
        r = fg.validate_derived(self.derived, self.manifest, hs, now=self.now, cal=self.cal)
        self.assertIn("hist_source_window_to_mismatch", r["reasons"])

    def test_age_exceeded_blocks(self):
        r = fg.validate_derived(self.derived, self.manifest, self.hs,
                                now=datetime(2027, 1, 5, 9, 0, tzinfo=KST), cal=self.cal)
        self.assertIn("data_age_exceeded", r["reasons"])

    def test_calendar_tamper_blocks(self):
        m = rs.synthetic_manifest(self.cal)
        m["krxCalendar"] = dict(m["krxCalendar"], holidaysCount=1)
        r = fg.validate_derived(self.derived, m, self.hs, now=self.now, cal=self.cal)
        self.assertIn("calendar_holidays_count_mismatch", r["reasons"])

    def test_history_holiday_eval_block(self):
        r = fg.validate_derived(self.derived, self.manifest, self.hs, now=self.now, cal=self.cal,
                                history=[{"date": "2026-12-24", "evalDate": "2026-12-25"}])
        self.assertFalse(r["ok"])
        self.assertTrue(any("history_eval_date_krx_holiday" in x for x in r["reasons"]))

    def test_real_deployed_is_fresh(self):
        mj = json.load(open(os.path.join(REPO, "manifest.json"), encoding="utf-8"))
        r = fg.validate_deployed(REPO, DATA, now=datetime.now(KST))
        self.assertTrue(r["ok"], r.get("messages"))
        self.assertEqual(r["derived"]["sourceSnapshotId"], mj["snapshot_id"])


class HeartbeatTest(unittest.TestCase):
    def setUp(self):
        self.cal = fg.load_krx_calendar()
        self.m = rs.synthetic_manifest(self.cal)
        self.hs = rs.synthetic_hist_source()
        self.now = datetime(2026, 12, 25, 21, 0, tzinfo=KST)

    def test_alive(self):
        r = fg.check_heartbeat(self.m, self.hs, now=self.now, cal=self.cal)
        self.assertTrue(r["ok"])
        self.assertEqual(r["status"], "alive")
        self.assertEqual(r["missedTradingDays"], 0)

    def test_missing_updated_at_blocks(self):
        hs = rs.synthetic_hist_source(); hs.pop("updatedAt")
        r = fg.check_heartbeat(self.m, hs, now=self.now, cal=self.cal)
        self.assertIn("heartbeat_updated_missing", r["reasons"])

    def test_utc_blocks(self):
        r = fg.check_heartbeat(self.m, rs.synthetic_hist_source(updatedAt="2026-12-25T03:00:00Z"), now=self.now, cal=self.cal)
        self.assertIn("heartbeat_updated_timezone_not_kst", r["reasons"])

    def test_delayed_blocks(self):
        r = fg.check_heartbeat(self.m, self.hs, now=datetime(2027, 1, 4, 10, 0, tzinfo=KST), cal=self.cal)
        self.assertFalse(r["ok"])
        self.assertIn("heartbeat_delayed", r["reasons"])
        self.assertEqual(r["missedTradingDays"], 4)

    def test_weekend_holiday_not_counted_as_delay(self):
        # 12-24 기준 → 12-28 아침(개장 전 아직 거래일 1일) ≤ 허용 2일
        r = fg.check_heartbeat(self.m, self.hs, now=datetime(2026, 12, 28, 8, 0, tzinfo=KST), cal=self.cal)
        self.assertTrue(r["ok"], r["reasons"])
        self.assertEqual(r["missedTradingDays"], 1)

    def test_zero_total_blocks(self):
        hs = rs.synthetic_hist_source(days={"20261224": {"checkedAt": "2026-12-25T12:00:00+09:00", "total": 0}})
        r = fg.check_heartbeat(self.m, hs, now=self.now, cal=self.cal)
        self.assertIn("heartbeat_zero_total", r["reasons"])

    def test_real_heartbeat_alive(self):
        mj, hs = fg.load_deployed_inputs(REPO, DATA)
        r = fg.check_heartbeat(mj, hs, now=datetime.now(KST))
        self.assertTrue(r["ok"], r.get("messages"))
        # 12-25 시각 하드코딩 제거 → 배포 원천(hist_source.updatedAt · 기준일 checkedAt · manifest.generatedAt) 실측값과 동적 자기일관 대조
        self.assertEqual(r["lastCollectionAt"], hs["updatedAt"])
        self.assertTrue(r["lastCollectionAt"].endswith("+09:00"))
        self.assertEqual(r["lastCheckedAt"], hs["days"][mj["tradeDate"].replace("-", "")]["checkedAt"])
        self.assertEqual(r["lastPublishedAt"], mj["generatedAt"])


class ExperimentsChainTest(unittest.TestCase):
    SPECS = [{"id": "EXP-001", "status": "rejected", "summary": "실험 1 — 기각"},
             {"id": "EXP-002", "status": "pending", "summary": "실험 2 — 보류"},
             {"id": "OBS-001", "status": "frozen", "summary": "관찰 1 — 동결"}]

    def _chain(self):
        return ec.build_chain(self.SPECS, code_commit="abc1234", snapshot_id="SNAP-1",
                              recorded_at="2026-12-26T12:00:00+09:00")

    def test_chain_hash_links(self):
        ch = self._chain()
        self.assertEqual(ec.verify_chain(ch), [])
        self.assertEqual(ch[0]["prevHash"], ec.GENESIS_PREV)
        self.assertEqual(ch[1]["prevHash"], ch[0]["entryHash"])
        self.assertEqual(len(ch[0]["entryHash"]), 64)

    def test_one_char_tamper_detected(self):
        ch = self._chain()
        bad = copy.deepcopy(ch)
        bad[1]["summary"] = bad[1]["summary"].replace("2", "9", 1)
        errs = ec.verify_chain(bad)
        self.assertTrue(any("entryHash 불일치" in e for e in errs), errs)

    def test_relinked_tamper_breaks_next_prevhash(self):
        ch = self._chain()
        bad = copy.deepcopy(ch)
        bad[0]["summary"] = bad[0]["summary"] + "!"
        bad[0]["entryHash"] = ec.compute_entry_hash(bad[0])
        errs = ec.verify_chain(bad)
        self.assertTrue(any("prevHash 절단" in e for e in errs), errs)

    def test_delete_or_reorder_detected(self):
        ch = self._chain()
        self.assertTrue(ec.verify_chain(ch[1:]))
        self.assertTrue(ec.verify_chain([ch[1], ch[0], ch[2]]))

    def test_append_only_and_version(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "chain.jsonl")
            ec.write_chain(self._chain(), p)
            before = ec.load_chain(p)
            new = ec.append_experiment(p, id="EXP-003", status="rejected", summary="실험 3 — 기각",
                                       code_commit="abc1234", snapshot_id="SNAP-1",
                                       recorded_at="2026-12-26T12:05:00+09:00")
            after = ec.load_chain(p)
            self.assertEqual(ec.verify_append_only(before, after), [])
            self.assertEqual(ec.verify_chain(after), [])
            self.assertEqual(new["seq"], 4)
            self.assertEqual(new["prevHash"], before[-1]["entryHash"])
            v2 = ec.append_experiment(p, id="EXP-002", status="adopted", summary="실험 2 v2 — 채택",
                                      version=2, code_commit="abc1234", snapshot_id="SNAP-1",
                                      recorded_at="2026-12-26T12:10:00+09:00")
            self.assertEqual(v2["version"], 2)
            self.assertEqual(ec.verify_chain(ec.load_chain(p)), [])
            with self.assertRaises(ec.ChainError):
                ec.append_experiment(p, id="EXP-002", status="adopted", summary="dup", version=2,
                                     code_commit="abc1234", snapshot_id="SNAP-1")

    def test_append_refused_on_tampered_chain(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "chain.jsonl")
            ch = self._chain()
            ch[1]["status"] = "adopted"   # 해시 재계산 없음
            with open(p, "w", encoding="utf-8") as f:
                for e in ch:
                    f.write(ec.dump_line(e) + "\n")
            with self.assertRaises(ec.ChainError):
                ec.append_experiment(p, id="EXP-009", status="pending", summary="x",
                                     code_commit="abc1234", snapshot_id="SNAP-1")

    def test_real_chain_file_valid_and_matches_md(self):
        entries = ec.load_chain(os.path.join(DATA, "experiments_chain.jsonl"))
        self.assertEqual(ec.verify_chain(entries), [])
        ids = [e["id"] for e in entries]
        self.assertEqual(ids, [f"EXP-{i:03d}" for i in range(1, 9)] + ["OBS-001", "OBS-002",
                                                                    "EXP-009", "EXP-009", "EXP-010", "EXP-010",
                                                                    "EXP-011", "EXP-011"])
        md = open(os.path.join(DOCS, "experiments.md"), encoding="utf-8").read()
        parsed = va.parse_experiments_md(md, DOCS)
        self.assertEqual(ec.verify_against_records(entries, parsed, md), [])
        by = {e["id"]: e for e in entries}
        self.assertEqual(by["EXP-008"]["status"], "rejected")
        self.assertEqual(by["OBS-001"]["status"], "frozen")
        self.assertEqual(by["EXP-007"]["status"], "pending")


class PaperLedgerReconcileTest(unittest.TestCase):
    def _valid(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "l.jsonl")
            pl.init_ledger(p, overwrite=True)
            rec = pl.make_entry(track="A", code="SYN001", name="합성", signal_date="2026-12-23",
                                calc_time="2026-12-23T17:55:00+09:00", entry_date="2026-12-24",
                                entry_time="2026-12-24T09:02:00+09:00", entry_ref_price=100.0)
            pl.append_entry(rec, p)
            pl.close_entry(rec["id"], exit_date="2026-12-26", exit_price=105.0, exit_reason="target", path=p)
            return pl.load_ledger(p)

    HIST = [{"date": "2026-12-23", "tracks": {"A": {"picks": [{"code": "SYN001"}]}, "B": {"picks": []}}}]

    def test_empty_ledger_passes(self):
        r = pl.reconcile([], history=[], as_of="2026-12-24")
        self.assertTrue(r["ok"])
        self.assertTrue(r["empty"])

    def test_valid_entry_passes(self):
        r = pl.reconcile(self._valid(), history=self.HIST, as_of="2026-12-24")
        self.assertTrue(r["ok"], r["issues"])
        self.assertEqual(r["closed"], 1)

    def test_gross_mismatch_detected(self):
        e = self._valid()
        e[0]["grossReturnPct"] = round(e[0]["grossReturnPct"] + 1.0, 4)
        r = pl.reconcile(e, history=self.HIST, as_of="2026-12-24")
        self.assertFalse(r["ok"])
        self.assertTrue(any("grossReturnPct" in x for x in r["issues"]))

    def test_orphan_and_duplicate_and_future_detected(self):
        e = self._valid()
        orph = copy.deepcopy(e); orph[0]["code"] = "SYN999"
        self.assertFalse(pl.reconcile(orph, history=self.HIST, as_of="2026-12-24")["ok"])
        self.assertFalse(pl.reconcile(e * 2, history=self.HIST, as_of="2026-12-24")["ok"])
        rf = pl.reconcile(e, history=self.HIST, as_of="2026-12-23")
        self.assertFalse(rf["ok"])
        self.assertTrue(any("미래 거래" in x for x in rf["issues"]))


class StaleQuoteGuardTest(unittest.TestCase):
    """리허설에서 발견·수정: 기준일 라벨이 새 날짜여도 실제 시세 관측이 낡으면 재개 차단."""

    def test_meta_basedate_cannot_fake_fresh_quotes(self):
        data = {"meta": {"baseDate": "2027-01-12"},
                "quotes": {"SYN001": {"observed_at": "2026-12-24T15:30:00+09:00"}}}
        fr = ud.risk_state_freshness(data, "2027-01-12")
        self.assertFalse(fr["fresh"])
        self.assertEqual(fr["reason"], "stale_quotes")

    def test_real_quote_observation_is_fresh(self):
        data = {"meta": {"baseDate": "2026-12-24"},
                "quotes": {"SYN001": {"observed_at": "2026-12-24T15:30:00+09:00"}}}
        self.assertTrue(ud.risk_state_freshness(data, "2026-12-24")["fresh"])

    def test_no_observation_falls_back_to_basedate(self):
        data = {"meta": {"baseDate": "2026-12-24"}, "quotes": {}}
        self.assertTrue(ud.risk_state_freshness(data, "2026-12-24")["fresh"])


class RehearsalAndIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = va.run_all(use_git=False)
        cls.by_id = {g["id"]: g for g in cls.res["gates"]}

    def test_rehearsal_six_pass(self):
        rr = rs.run_all()
        self.assertTrue(rr["ok"], [s for s in rr["scenarios"] if not s["ok"]])
        self.assertEqual(rr["total"], 6)
        self.assertEqual(rr["passed"], 6)

    def test_seventeen_gates_and_details(self):
        self.assertEqual([g["id"] for g in self.res["gates"]],
                         [f"G{i}" for i in range(1, 18)])
        self.assertTrue(self.by_id["G11"]["ok"], self.by_id["G11"]["detail"])
        self.assertTrue(self.by_id["G12"]["ok"], self.by_id["G12"]["detail"])
        self.assertTrue(self.by_id["G13"]["ok"], self.by_id["G13"]["detail"])
        self.assertTrue(self.by_id["G14"]["ok"], self.by_id["G14"]["detail"])
        self.assertTrue(self.by_id["G15"]["ok"], self.by_id["G15"]["detail"])
        self.assertTrue(self.by_id["G16"]["ok"], self.by_id["G16"]["detail"])
        self.assertTrue(self.by_id["G17"]["ok"], self.by_id["G17"]["detail"])
        self.assertIn("실전 발동 0회 = 미검증", self.by_id["G13"]["detail"])
        self.assertIn("reconcile PASS", self.by_id["G8"]["detail"])
        self.assertEqual(self.res["gateManifest"]["gateVersion"], "gates-17")

    def test_ui_has_new_labels_and_sync(self):
        for d in (REPO, os.path.join(WS, "mini-apps", "krx-swing"), os.path.join(WS, "mini-apps", "krx-swing-share")):
            s = open(os.path.join(d, "app.js"), encoding="utf-8").read()
            for tok in ("실전 발동 0회 = 미검증", "haltTriggerStats", "독립 거래일 수", "최대 동시보유",
                        "평균 노출 일치 비교", "확인 불가"):
                self.assertIn(tok, s, f"{d}: {tok}")
        self.assertTrue(va.check_miniapp_sync(REPO, os.path.join(WS, "mini-apps", "krx-swing"),
                                              os.path.join(WS, "mini-apps", "krx-swing-share"))["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
