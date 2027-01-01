#!/usr/bin/env python3
"""2026-12-26 스윙방 #138+#139 통합 7건 — 단위 테스트.

 1. 격리(quarantine) 플래그 전파 — 헤드라인 집계 격리 행 0건 · 제외 건수 별도
 2. 종이 거래 장부 엄밀화 — calcTime < entryTime(같음 거부) · 체결 필드 확장 · 비용 선택 불변성
 3. OpenDART as-of — filedAt ≤ signalAt · 정정공시 소급 누수 차단
 4. universeSnapshotId fullHash(64자) · 스키마 필드(정직한 null)
 5. G2 재합산 차단 — 정규장 헤드라인 타 세션 재합산 0건 단정
 6. 배포 지문 + gateRunId 연결 — gate_manifest.json 생성·대조
 7. truthStrip 분리 표기 — 정규장/시간외 · 성과 표본(독립) vs 데이터 행 수

실행:  python3 tmp/stock-deploy/tests/test_patch_7.py -v
"""
import copy
import json
import os
import re
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
WS = os.path.dirname(os.path.dirname(REPO))
TOOLS = os.path.join(REPO, "tools")
sys.path.insert(0, TOOLS)

import opendart_asof as oda  # noqa: E402
import paper_ledger as pl  # noqa: E402
import quarantine as qa  # noqa: E402
import universe_snapshot as us  # noqa: E402
import verify_all as va  # noqa: E402

DATA = os.path.join(WS, "work", "quant", "data")
DATA_JSON = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
HISTORY = DATA_JSON["history"]


class QuarantineTest(unittest.TestCase):
    @staticmethod
    def _raw_expected():
        """원장(data.json history)에서 직접 계산한 기대 집계 — 함수 결과를 기대값으로 재사용하지 않는다."""
        head, quar, by_reason = [], [], {}
        for h in HISTORY:
            if not isinstance(h, dict) or not h.get("review"):
                continue
            reasons = []
            if qa.normalize_session(h.get("priceBasis")) != qa.HEADLINE_SESSION:
                reasons.append("session_mismatch")
            if str(h.get("date") or "") < qa.EARLIEST_SNAPSHOT_DATE:
                reasons.append("snapshot_unavailable")
            picks = {tk: len(((h.get("tracks") or {}).get(tk) or {}).get("picks") or []) for tk in ("A", "B")}
            rows = picks["A"] + picks["B"]
            if reasons:
                quar.append((h, rows, picks))
                key = "+".join(reasons)
                by_reason[key] = by_reason.get(key, 0) + rows
            else:
                head.append((h, rows, picks))
        return head, quar, by_reason

    def test_real_history_headline_vs_quarantine(self):
        head, quar, by_reason = self._raw_expected()
        ev = qa.evaluate_history(HISTORY)
        self.assertEqual(ev["headlineSession"], "minute_1530")
        # 고정 기대값(10행·1일) 대신 원장 실측 행수·불변식 동적 검증
        self.assertEqual(ev["headline"]["rows"], sum(r for _, r, _ in head))
        self.assertEqual(ev["headline"]["byTrack"],
                         {"A": sum(p["A"] for *_, p in head), "B": sum(p["B"] for *_, p in head)})
        self.assertEqual(ev["headline"]["evalDays"], len(head))
        self.assertEqual(ev["headline"]["dates"], sorted(h["date"] for h, *_ in head))
        self.assertEqual(ev["quarantined"]["rows"], sum(r for _, r, _ in quar))
        self.assertEqual(ev["quarantined"]["byTrack"],
                         {"A": sum(p["A"] for *_, p in quar), "B": sum(p["B"] for *_, p in quar)})
        self.assertEqual(ev["quarantined"]["byReason"], by_reason)
        self.assertEqual(ev["excludedCount"], ev["quarantined"]["rows"])
        self.assertEqual(ev["allRows"], ev["headline"]["rows"] + ev["quarantined"]["rows"])
        self.assertEqual(ev["quarantineRowsInHeadline"], 0)
        # 격리 행 제외 단언 유지: 격리 행이 실제로 존재하고 헤드라인 날짜와 격리 날짜가 겹치지 않는다
        self.assertGreater(ev["quarantined"]["rows"], 0)
        self.assertEqual(set(ev["headline"]["dates"]) & set(ev["quarantined"]["dates"]), set())

    def test_row_quarantine_reasons(self):
        r_daily = {"date": "2026-12-22", "priceBasis": "daily_after_hours"}
        self.assertEqual(qa.row_quarantine_reasons(r_daily), ["session_mismatch"])
        r_old = {"date": "2026-12-01", "priceBasis": "daily_after_hours"}
        self.assertEqual(qa.row_quarantine_reasons(r_old),
                         ["session_mismatch", "snapshot_unavailable"])
        r_ok = {"date": "2026-12-23", "priceBasis": "minute_1530"}
        self.assertEqual(qa.row_quarantine_reasons(r_ok), [])
        ann = qa.annotate_row(r_old)
        self.assertTrue(ann["quarantine"])
        self.assertEqual(ann["quarantineReason"], "session_mismatch+snapshot_unavailable")
        self.assertFalse(qa.annotate_row(r_ok)["quarantine"])

    def test_lineage_session_mismatch_propagates(self):
        r = {"date": "2026-12-23", "priceBasis": "minute_1530"}
        self.assertEqual(qa.row_quarantine_reasons(r, lineage_status="session_mismatch"),
                         ["session_mismatch"])

    def test_headline_aggregate_excludes_quarantine(self):
        head, quar, _ = self._raw_expected()
        agg = qa.headline_aggregate(HISTORY)
        # 고정 기대값(5·-2.23) 대신 원장 review 실측에서 동적 합산 기대값 계산
        for tk in ("A", "B"):
            rvs = [((h.get("review") or {}).get(tk) or {}) for h, *_ in head]
            n = sum(int(x.get("n") or 0) for x in rvs)
            s = sum(float(x["avgRet"]) * int(x["n"]) for x in rvs
                    if x.get("avgRet") is not None and int(x.get("n") or 0) > 0)
            self.assertEqual(agg["headline"][tk]["n"], n)
            self.assertEqual(agg["headline"][tk]["days"], len(head))
            self.assertAlmostEqual(agg["headline"][tk]["avgRet"], round(s / n, 4) if n else None, places=4)
            self.assertEqual(agg["headline"][tk]["quarantineRowsIncluded"], 0)
        self.assertEqual(agg["excluded"], sum(r for _, r, _ in quar))
        self.assertEqual(agg["headlineRows"], sum(r for _, r, _ in head))
        self.assertEqual(agg["quarantineRowsInHeadline"], 0)
        # 격리 행 제외 단언 유지: 격리 행까지 합산한 n 보다 헤드라인 n 이 작아야 한다(제외가 실제로 작동)
        all_n = sum(int(((h.get("review") or {}).get(tk) or {}).get("n") or 0)
                    for h in HISTORY if h.get("review") for tk in ("A", "B"))
        self.assertLess(agg["headline"]["A"]["n"] + agg["headline"]["B"]["n"], all_n)

    def test_assert_headline_clean_real(self):
        self.assertEqual(qa.assert_headline_clean(HISTORY), [])

    def test_assert_headline_clean_detects_mixed_date(self):
        h = copy.deepcopy(HISTORY)
        # 같은 날짜에 정규장 행과 격리 행을 섞어 넣으면 재합산 위험으로 잡혀야 한다
        base = next(x for x in h if x["date"] == "2026-12-23")
        dup = copy.deepcopy(base)
        dup["priceBasis"] = "daily_after_hours"
        h.append(dup)
        errs = qa.assert_headline_clean(h)
        self.assertTrue(any("섞임" in e for e in errs))

    def test_old_row_quarantined_not_in_headline(self):
        before = qa.evaluate_history(HISTORY)
        h = copy.deepcopy(HISTORY)
        base = next(x for x in h if x["date"] == "2026-12-23")
        old = copy.deepcopy(base)
        old["date"] = "2026-11-28"
        old["priceBasis"] = "minute_1530"   # 세션은 정규장이지만 스냅샷 부재 구간
        h.append(old)
        ev = qa.evaluate_history(h)
        # 고정 10행 대신 추가 전 실측 행수 기준 — 추가 행은 헤드라인에 안 들어감
        self.assertEqual(ev["headline"]["rows"], before["headline"]["rows"])
        self.assertEqual(ev["headline"]["evalDays"], before["headline"]["evalDays"])
        self.assertEqual(ev["headline"]["dates"], before["headline"]["dates"])
        self.assertGreater(ev["quarantined"]["rows"], before["quarantined"]["rows"])
        self.assertTrue(any("snapshot_unavailable" in k for k in ev["quarantined"]["byReason"]))


class PaperLedgerStrictTest(unittest.TestCase):
    def _kw(self, **over):
        base = dict(track="A", code="005930", name="테스트", signal_date="2026-12-24",
                    calc_time="2026-12-24T17:55:00+09:00", entry_date="2026-12-28",
                    entry_time="2026-12-28T09:02:00+09:00", entry_ref_price=10000)
        base.update(over)
        return base

    def test_calc_equal_entry_rejected(self):
        ok, why = pl.check_calc_lt_entry("2026-12-28T09:02:00+09:00", "2026-12-28T09:02:00+09:00")
        self.assertFalse(ok)
        self.assertIn("==", why)
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(calc_time="2026-12-28T09:02:00+09:00"))

    def test_new_fields_and_defaults(self):
        e = pl.make_entry(**self._kw())
        for k in ("entryPriceSourceAt", "bid", "ask", "tradable", "haltOrLockStatus",
                  "unfilledReason", "fillRatio", "costBreakdown"):
            self.assertIn(k, e)
        self.assertEqual(e["entryPriceSourceAt"], e["entryTime"])
        self.assertIsNone(e["bid"])
        self.assertIsNone(e["ask"])
        self.assertIsNone(e["tradable"])
        self.assertEqual(e["haltOrLockStatus"], "확인 불가")
        self.assertIsNone(e["unfilledReason"])
        self.assertEqual(e["fillRatio"], 1.0)
        self.assertEqual(set(e["costBreakdown"]), {"feePct", "taxPct", "spreadPct", "slippagePct"})
        self.assertAlmostEqual(sum(e["costBreakdown"].values()), 0.30, places=9)

    def test_quote_and_status_validation(self):
        e = pl.make_entry(**self._kw(bid=9990, ask=10010, tradable=True, fill_ratio=0.5))
        self.assertEqual(e["haltOrLockStatus"], "정상")
        self.assertEqual(e["tradable"], True)
        self.assertEqual(e["fillRatio"], 0.5)
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(bid=10010, ask=9990))            # ask < bid
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(fill_ratio=1.5))                  # 범위 밖
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(fill_ratio=0))                    # 사유 없는 미체결
        e2 = pl.make_entry(**self._kw(entry_ref_price=None, entry_ref_basis="unavailable",
                                      fill_ratio=0, unfilled_reason="시초가 미체결"))
        self.assertEqual(e2["fillRatio"], 0.0)
        self.assertEqual(e2["unfilledReason"], "시초가 미체결")
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(tradable=False))                  # tradable=false 인데 체결비율 > 0
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(halt_or_lock_status="이상"))     # 허용값 아님
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(entry_price_source_at="2026-12-28T09:03:00+09:00"))
        with self.assertRaises(pl.PaperLedgerError):
            pl.make_entry(**self._kw(cost_breakdown={"feePct": 0.03, "taxPct": 0.20,
                                                     "spreadPct": 0.0, "slippagePct": 0.10}))

    def test_stress_positive_sign_helper_unchanged(self):
        self.assertTrue(pl.stress_positive(1.0)["pass"])
        self.assertFalse(pl.stress_positive(0.55)["pass"])

    def test_cost_selection_invariance_robust_set(self):
        entries = [
            {"id": "T1", "status": "closed", "grossReturnPct": 2.0},
            {"id": "T2", "status": "closed", "grossReturnPct": 1.5},
            {"id": "T3", "status": "open"},
        ]
        inv = pl.cost_selection_invariance(entries)
        self.assertTrue(inv["invariant"])
        self.assertEqual(inv["sets"]["base"], ["T1", "T2"])
        self.assertEqual(inv["sets"]["stress_2x"], ["T1", "T2"])
        self.assertEqual(inv["closedCount"], 2)
        sign = pl.cost_sign_gate(entries)
        self.assertTrue(sign["ok"])
        self.assertAlmostEqual(sign["stress_0_50"], 1.25, places=4)
        self.assertAlmostEqual(sign["stress_0_60"], 1.15, places=4)

    def test_cost_selection_invariance_detects_marginal_trade(self):
        entries = [
            {"id": "ROBUST", "status": "closed", "grossReturnPct": 2.0},
            {"id": "MARGINAL", "status": "closed", "grossReturnPct": 0.55},
        ]
        inv = pl.cost_selection_invariance(entries)
        self.assertFalse(inv["invariant"])
        self.assertEqual(inv["changed"], ["MARGINAL"])
        self.assertIn("MARGINAL", inv["sets"]["base"])
        self.assertNotIn("MARGINAL", inv["sets"]["stress_2x"])
        sign = pl.cost_sign_gate(entries)
        self.assertTrue(sign["ok"])        # 평균은 아직 양수 — 선택 집합만 비용에 따라 달라진다
        low = pl.cost_sign_gate([{"status": "closed", "grossReturnPct": 0.55},
                                 {"status": "closed", "grossReturnPct": 0.10}])
        self.assertFalse(low["ok"])        # 0.50%·0.60% 부호 유지 실패

    def test_empty_ledger_cost_gates_not_faked(self):
        inv = pl.cost_selection_invariance([])
        self.assertTrue(inv["invariant"])
        self.assertEqual(inv["closedCount"], 0)
        sign = pl.cost_sign_gate([])
        self.assertIsNone(sign["ok"])       # 표본 0건을 통과로 지어내지 않는다
        agg = pl.aggregate([])
        self.assertIn("costSelectionInvariance", agg)
        self.assertIn("costSignGate", agg)


class OpenDartAsofTest(unittest.TestCase):
    SIG = "2026-12-23T15:30:00+09:00"

    def _base(self, **over):
        r = {"receiptNo": "20261217900689", "filedAt": "2026-12-17T18:30:00+09:00",
             "isAmendment": False, "vintage": "original"}
        r.update(over)
        return r

    def test_self_check_passes(self):
        self.assertEqual(oda.asof_self_check(), [])

    def test_original_before_signal_allowed(self):
        self.assertTrue(oda.is_allowed_asof(self._base(), self.SIG))

    def test_filed_after_signal_rejected(self):
        late = self._base(receiptNo="20261224000456", filedAt="2026-12-24T08:00:00+09:00")
        errs = oda.validate_disclosure(late, signal_at=self.SIG)
        self.assertTrue(any("접수 전 공시 누수" in e for e in errs))

    def test_amended_retro_leak_blocked(self):
        retro = self._base(receiptNo="20261224000123", filedAt="2026-12-24T08:00:00+09:00",
                           isAmendment=True, vintage="amended")
        errs = oda.validate_disclosure(retro, signal_at=self.SIG)
        self.assertTrue(any("정정공시 소급 누수" in e for e in errs))
        self.assertFalse(oda.is_allowed_asof(retro, self.SIG))

    def test_amended_before_signal_allowed(self):
        ok = self._base(receiptNo="20261222000123", filedAt="2026-12-22T09:10:00+09:00",
                        isAmendment=True, vintage="amended")
        self.assertTrue(oda.is_allowed_asof(ok, self.SIG))

    def test_vintage_flag_mismatch_rejected(self):
        bad = self._base(isAmendment=False, vintage="amended")
        self.assertTrue(any("불일치" in e for e in oda.validate_disclosure(bad, signal_at=self.SIG)))
        self.assertTrue(any("vintage" in e for e in oda.validate_disclosure(
            self._base(vintage="corrected"), signal_at=self.SIG)))

    def test_receipt_no_format_and_date_match(self):
        self.assertTrue(any("형식" in e for e in oda.validate_disclosure(
            self._base(receiptNo="2026121790068"), signal_at=self.SIG)))
        bad_dt = self._base(receiptNo="20261218000689")       # receipt 날짜 ≠ filedAt 날짜
        self.assertTrue(any("날짜" in e for e in oda.validate_disclosure(bad_dt, signal_at=self.SIG)))

    def test_missing_signal_rejected(self):
        self.assertTrue(any("signalAt" in e for e in oda.validate_disclosure(self._base(), signal_at=None)))

    def test_filter_keeps_only_asof_allowed(self):
        orig = self._base()
        ok = self._base(receiptNo="20261222000123", filedAt="2026-12-22T09:10:00+09:00",
                        isAmendment=True, vintage="amended")
        late = self._base(receiptNo="20261224000456", filedAt="2026-12-24T08:00:00+09:00",
                          isAmendment=True, vintage="amended")
        self.assertEqual(len(oda.filter_asof([orig, ok, late], self.SIG)), 2)


class UniverseSchemaV2Test(unittest.TestCase):
    def test_real_registry_fullhash_and_schema_fields(self):
        reg = us.load_registry(None, DATA)
        self.assertEqual(us.SCHEMA_VERSION, "universe-snapshot-v2")
        mj = json.load(open(os.path.join(REPO, "manifest.json"), encoding="utf-8"))
        for d in reg["availableDates"]:
            e = reg["snapshots"][d]
            self.assertRegex(e["fullHash"], r"^[0-9a-f]{64}$")
            self.assertEqual(e["constituentHash"], "sha256:" + e["fullHash"])
            self.assertTrue(e["universeSnapshotId"].endswith(e["fullHash"][:12]))
            for k in us.SCHEMA_FIELDS:
                self.assertIn(k, e)
            # 원천에 없는 필드는 지어내지 않고 null + unavailableFields
            for k in ("effectiveTo", "listedDate", "delistedDate", "haltReason", "priceAdjustFactor"):
                self.assertIsNone(e[k])
                self.assertIn(k, e["unavailableFields"])
            self.assertEqual(e["effectiveFrom"], d)
            self.assertIsInstance(e["collectedAt"], str)
            self.assertEqual(e["calendarVersion"], mj.get("krxCalendarVersion"))
        self.assertEqual(us.validate_registry(reg, DATA), [])

    def test_tamper_fullhash_detected(self):
        reg = us.load_registry(None, DATA)
        bad = json.loads(json.dumps(reg))
        d = bad["availableDates"][-1]
        bad["snapshots"][d]["fullHash"] = "0" * 64
        self.assertTrue(any("fullHash" in x for x in us.validate_registry(bad, recompute=False)))
        bad2 = json.loads(json.dumps(reg))
        bad2["snapshots"][d]["fullHash"] = "abc"          # 64자 아님
        self.assertTrue(any("fullHash" in x for x in us.validate_registry(bad2, recompute=False)))

    def test_missing_schema_field_detected(self):
        reg = us.load_registry(None, DATA)
        bad = json.loads(json.dumps(reg))
        d = bad["availableDates"][0]
        bad["snapshots"][d].pop("haltReason")
        self.assertTrue(any("haltReason" in x for x in us.validate_registry(bad, recompute=False)))

    def test_null_field_not_in_unavailable_list_detected(self):
        reg = us.load_registry(None, DATA)
        bad = json.loads(json.dumps(reg))
        d = bad["availableDates"][0]
        bad["snapshots"][d]["unavailableFields"].remove("listedDate")
        self.assertTrue(us.validate_registry(bad, recompute=False))

    def test_full_hash_of_rejects_short(self):
        with self.assertRaises(ValueError):
            us.full_hash_of("sha256:abcd")


class GateExtensionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = va.run_all(use_git=False)
        cls.by_id = {g["id"]: g for g in cls.res["gates"]}

    def test_seventeen_gates_all_pass_except_git(self):
        self.assertEqual(len(self.res["gates"]), 17)
        failed = [g["id"] for g in self.res["gates"] if not g["ok"] and g["id"] != "G6"]
        self.assertEqual(failed, [])

    def test_g2_headline_reaggregation_zero(self):
        d = self.by_id["G2"]["detail"]
        self.assertIn("정규장 헤드라인 재합산 타 세션 0건", d)
        self.assertIn("격리 제외 79행", d)

    def test_g3_quarantine_excluded_from_headline(self):
        d = self.by_id["G3"]["detail"]
        ev = qa.evaluate_history(HISTORY)
        # 고정 10행·79행 대신 실측 재계산 기대 문구와 대조(행수·트랙·평가일 동적)
        self.assertIn(f"격리(quarantine) 제외 {ev['excludedCount']}행", d)
        self.assertIn("격리 행 헤드라인 포함 0건", d)
        self.assertIn(f"정규장 헤드라인 {ev['headline']['rows']}행 (A {ev['headline']['byTrack']['A']} · B {ev['headline']['byTrack']['B']} · 평가일 {ev['headline']['evalDays']}일)", d)
        self.assertEqual(self.res["quarantine"]["excludedCount"], ev["excludedCount"])
        self.assertEqual(self.res["quarantine"]["headline"]["rows"], ev["headline"]["rows"])
        self.assertEqual(self.res["quarantine"]["headline"]["rows"],
                         ev["headline"]["byTrack"]["A"] + ev["headline"]["byTrack"]["B"])
        self.assertEqual(self.res["quarantine"]["quarantineRowsInHeadline"], 0)
        self.assertGreater(ev["excludedCount"], 0)

    def test_g4_cost_selection_and_sign(self):
        d = self.by_id["G4"]["detail"]
        self.assertIn("거래 선택 불변성(동일 거래 집합) True", d)
        self.assertIn("0.50/0.60% 부호 유지 None", d)     # 빈 장부 — 지어내지 않음
        csg = va.cost_sensitivity_gate(1.0, [
            {"id": "M", "status": "closed", "grossReturnPct": 0.55},
            {"id": "R", "status": "closed", "grossReturnPct": 2.0},
        ])
        self.assertFalse(csg["selectionInvariance"]["invariant"])
        self.assertEqual(csg["selectionInvariance"]["changed"], ["M"])
        csg_low = va.cost_sensitivity_gate(1.0, [
            {"id": "M", "status": "closed", "grossReturnPct": 0.55},
            {"id": "L", "status": "closed", "grossReturnPct": 0.10},
        ])
        self.assertFalse(csg_low["stressSign"]["ok"])

    def test_g5_asof_selfcheck(self):
        self.assertIn("OpenDART as-of(filedAt ≤ signalAt · 정정공시 소급 누수 차단) 자체검증 PASS",
                      self.by_id["G5"]["detail"])

    def test_g7_fullhash_detail(self):
        self.assertIn("fullHash 64자", self.by_id["G7"]["detail"])


class GateManifestTest(unittest.TestCase):
    def test_build_manifest_and_verify(self):
        gm = va.build_gate_manifest()
        self.assertRegex(gm["gateRunId"], r"^gr-\d{8}T\d{6}Z-[0-9a-f]{8}$")
        self.assertEqual(gm["gateVersion"], "gates-17")
        self.assertEqual(len(gm["assets"]["web"]), 6)
        self.assertGreaterEqual(len(gm["assets"]["personal"]), 9)
        self.assertGreaterEqual(len(gm["assets"]["share"]), 6)
        self.assertTrue(gm["sync"]["ok"])
        self.assertEqual(gm["sync"]["mismatches"], [])
        mj = json.load(open(os.path.join(REPO, "manifest.json"), encoding="utf-8"))
        self.assertEqual(gm["bound"]["snapshot_id"], mj["snapshot_id"])
        self.assertEqual(gm["bound"]["run_id"], mj["run_id"])
        self.assertEqual(va.verify_gate_manifest(gm), [])

    def test_write_and_read_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "gate_manifest.json")
            va.write_gate_manifest(va.build_gate_manifest(), p)
            back = json.load(open(p, encoding="utf-8"))
            self.assertEqual(va.verify_gate_manifest(back), [])

    def test_tampered_fingerprint_detected(self):
        gm = va.build_gate_manifest()
        bad = copy.deepcopy(gm)
        bad["assets"]["web"]["app.js"]["sha256"] = "0" * 64
        self.assertTrue(any("지문 불일치" in e for e in va.verify_gate_manifest(bad)))

    def test_tampered_bound_snapshot_detected(self):
        gm = va.build_gate_manifest()
        bad = copy.deepcopy(gm)
        bad["bound"]["snapshot_id"] = "19990101T000000-r0-000000"
        self.assertTrue(any("bound.snapshot_id" in e for e in va.verify_gate_manifest(bad)))

    def test_bad_gate_run_id_detected(self):
        gm = va.build_gate_manifest()
        bad = copy.deepcopy(gm)
        bad["gateRunId"] = "gate-123"
        errs = va.verify_gate_manifest(bad)
        self.assertTrue(any("gateRunId" in e for e in errs))

    def test_gate_manifest_file_written_by_run_all(self):
        path = os.path.join(REPO, "gate_manifest.json")
        self.assertTrue(os.path.exists(path))
        back = json.load(open(path, encoding="utf-8"))
        self.assertEqual(va.verify_gate_manifest(back), [])
        self.assertEqual(back["gateVersion"], "gates-17")


class BannerStripSevenTest(unittest.TestCase):
    """7건 — truthStrip 분리 표기(정규장/시간외 · 합산 해석 금지 · 성과 표본 독립)."""

    def test_web_app_has_new_strip_logic(self):
        src = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        for token in ("QUARANTINE_SNAPSHOT_START", "historyQuarantineStats", "historyQuarantineReasons",
                      "합산 해석 금지 · 데이터 행 수", "성과 표본(독립)", "제외(격리)",
                      "스냅샷 부재(재현 불가)", "정규장 ' + esc(String(qs.headlineRows)) + '행 / 시간외 "):
            self.assertIn(token, src)
        self.assertNotIn("var st = historySampleStats();", src)
        self.assertNotIn("n=' + esc(String(st.n))", src)

    def test_personal_and_share_in_sync(self):
        web = va.fingerprint_web(REPO)
        pers = va.fingerprint_dir(os.path.join(WS, "mini-apps", "krx-swing"))
        shr = va.fingerprint_dir(os.path.join(WS, "mini-apps", "krx-swing-share"))
        self.assertEqual(pers["style.css"]["sha256"], web["style.css"]["sha256"])
        self.assertEqual(pers["data.js"]["sha256"], web["data.js"]["sha256"])
        self.assertTrue(va.check_miniapp_sync(REPO, os.path.join(WS, "mini-apps", "krx-swing"),
                                              os.path.join(WS, "mini-apps", "krx-swing-share"))["ok"])
        for d in ("krx-swing", "krx-swing-share"):
            t = open(os.path.join(WS, "mini-apps", d, "app.js"), encoding="utf-8").read()
            self.assertIn("합산 해석 금지 · 데이터 행 수", t)

    def test_banner_verify_script_updated(self):
        t = open(os.path.join(TESTS, "verify_1226_banner.py"), encoding="utf-8").read()
        self.assertIn("정규장 10행 / 시간외 79행 (합산 해석 금지 · 데이터 행 수)", t)
        self.assertIn("성과 표본(독립)", t)
        self.assertIn("제외(격리) 79행", t)
        self.assertNotIn("'n=89행' in t", t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
