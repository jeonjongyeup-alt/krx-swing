#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 6건(2027-01-01 · 제로베이스 전면 재감사 #305 합의) 회귀 테스트.

  P0-1 SHADOW-001 결정론 선정 스크립트 동결 — 2회 실행 dataHash·selectionHash 100% 일치 · 원장 무수정
  P0-2 Track A DA4 표기 · EV 음수 경고 · "관찰 대상 없음(관망)" 문구
  P0-3 성적표 review.note 참고치 문구 · 화면 명시
  P0-4 외부 확정 시세 대조 WARN 정책 · 운영/전략 판정 게이트 구분 메타
  P0-5 EXP-006 기각 문구 복구 · 재빌드 템플릿 · 상태 모순 검출
  P0-6 문서-실측 불일치 정정 · 중단·폐기 기준 초안

실행: python3 tmp/stock-deploy/tests/test_p0_fixes.py
"""
import copy
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
sys.path.insert(0, TOOLS)
import external_confirm as xc  # noqa: E402
import update_data as u  # noqa: E402
import verify_all as va  # noqa: E402

RESEARCH = os.path.join(WS, "work", "quant", "krx_7y_research")
SEL_PATH = os.path.join(RESEARCH, "shadow001_select.py")
SNAP_PATH = os.path.join(RESEARCH, "shadow001_select_snapshots", "shadow001_snapshot_20261130.json")
DOCS = os.path.join(WS, "documents", "krx-swing")
REVIEW_NOTE = "종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)"
LEDGER_SHA = "d664681066992384ef841e1bc510d9556e95e0b1f83d514e33ce89e83530731c"
CHAIN_SHA = "647323caf2334071139243080c254b165b55e970781e702cfc56cc210400d629"


def load_json(name):
    with open(os.path.join(REPO, name), encoding="utf-8") as f:
        return json.load(f)


def read_text(path):
    return Path(path).read_text(encoding="utf-8")


def load_select_module():
    spec = importlib.util.spec_from_file_location("shadow001_select", SEL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


class P01ShadowSelectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_select_module()
        cls.snap = json.load(open(SNAP_PATH, encoding="utf-8"))

    def test_script_session_and_filter_meta(self):
        src = read_text(SEL_PATH)
        for tok in ("입력 데이터 세션 정의", "시간외", "정규장 확정", "필터 정의 미확정 상태 동결", "확정 시 재동결",
                    "실제 원장(shadow001_ledger.jsonl)에는 절대 쓰지 않는다", "SELECT_VERSION"):
            self.assertIn(tok, src)
        sd = self.snap["sessionDefinition"]
        self.assertIn("정규장", sd["price"])
        self.assertIn("시간외", sd["turnover"])
        self.assertIn("네이버", sd["excludedSource"])
        fds = self.snap["filterDefinitionStatus"]
        self.assertEqual(fds["status"], "frozen-unconfirmed")
        self.assertIn("확정 시 재동결", fds["label"])
        self.assertIn("DA4", fds["detail"])

    def test_two_runs_identical_hashes_and_top20(self):
        r1 = self.mod.select_from_snapshot(self.snap, SNAP_PATH)
        r2 = self.mod.select_from_snapshot(self.snap, SNAP_PATH)
        self.assertEqual(r1["inputSnapshot"]["dataHash"], r2["inputSnapshot"]["dataHash"])
        self.assertEqual(r1["selectionHash"], r2["selectionHash"])
        self.assertEqual(len(r1["inputSnapshot"]["dataHash"]), 64)
        self.assertEqual(len(r1["selectionHash"]), 64)
        c1 = [x["code"] for x in r1["portfolios"]["V"]["holdings"]]
        c2 = [x["code"] for x in r2["portfolios"]["V"]["holdings"]]
        self.assertEqual(c1, c2)
        self.assertEqual(len(c1), 20)
        self.assertEqual(len(set(c1)), 20)
        self.assertEqual([x["rank"] for x in r1["portfolios"]["V"]["holdings"]], list(range(1, 21)))
        # 결정론적 신호: 변동성 오름차순
        vals = [x["signalValue"] for x in r1["portfolios"]["V"]["holdings"]]
        self.assertEqual(vals, sorted(vals))
        # EXP-011 실측 coverage(20261130)와 유니버스 크기 일치
        self.assertEqual(r1["universe"]["nLiquidity"], 610)
        self.assertEqual(r1["universe"]["nEligible"], 528)
        self.assertEqual(r1["universe"]["nVolOkNoGpa"], 594)
        self.assertTrue(r1["dryRun"])
        self.assertFalse(r1["ledgerWrite"])
        self.assertTrue(r1["ledgerUntouched"])
        self.assertEqual(r1["ledgerSha256"], LEDGER_SHA)

    def test_snapshot_tamper_rejected(self):
        bad = copy.deepcopy(self.snap)
        bad["adj_cl"][0][0] = float(bad["adj_cl"][0][0]) + 1.0
        with self.assertRaises(self.mod.SelectError):
            self.mod.select_from_snapshot(bad, SNAP_PATH)
        bad2 = copy.deepcopy(self.snap)
        bad2["parameters"]["liqMinMedianKrw"] = 1
        with self.assertRaises(self.mod.SelectError):
            self.mod.select_from_snapshot(bad2, SNAP_PATH)

    def test_official_missing_signal_date_unavailable_no_naver_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(self.mod.UnavailableError) as cm:
                self.mod.build_snapshot("2026-12-30", os.path.join(td, "x.json"))
            self.assertIn("공식 시세 미확보", str(cm.exception))
            self.assertIn("네이버", str(cm.exception))
            self.assertFalse(os.path.exists(os.path.join(td, "x.json")))

    def test_ledger_and_chain_immutable(self):
        lp = os.path.join(RESEARCH, "shadow001_ledger.jsonl")
        cp = os.path.join(WS, "work", "quant", "data", "experiments_chain.jsonl")
        self.assertEqual(sha256_file(lp), LEDGER_SHA)
        self.assertEqual(os.path.getsize(lp), 1361)
        row = json.loads(read_text(lp).strip())
        self.assertEqual((row["status"], row["recordRole"], row["recordType"]), ("waiting", "baseline", "signal_snapshot"))
        self.assertEqual(sha256_file(cp), CHAIN_SHA)
        self.assertEqual(len([x for x in read_text(cp).splitlines() if x.strip()]), 16)


class P02Da4AndLabelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = load_json("data.json")
        cls.app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        cls.html = open(os.path.join(REPO, "index.html"), encoding="utf-8").read()

    def test_track_a_da4_fields(self):
        A = self.d["tracks"]["A"]
        self.assertIsNone(A["rule"]["atrFilter"])          # 정상 선언 — 버그 수정 아님(#303 정정)
        self.assertIsNone(A["rule"]["valueFilter"])
        self.assertEqual(self.d["tracks"]["B"]["rule"]["atrFilter"], 5)
        da4 = A["da4"]
        self.assertEqual(da4["finding"], "DA4")
        self.assertEqual(da4["label"], "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용)")
        self.assertIn("연구 계약(Track B: ATR≤5% · 100억↑)", da4["researchContract"])
        self.assertIn("비교 관찰군(검증 무관 · EV 음수 구간 경고)", da4["roleWarning"])
        self.assertEqual(da4["evNegative"]["count"], 4)
        self.assertEqual(da4["evNegative"]["total"], 5)
        self.assertEqual(sorted(da4["evNegative"]["codes"]), sorted(["114190", "078600", "108860", "058970"]))
        self.assertIn("비교 관찰군(검증 무관 · EV 음수 구간 경고)", A["roleNote"])
        neg = [p for p in A["picks"] if isinstance(p.get("oos"), dict) and p["oos"].get("ev", 0) < 0]
        self.assertEqual(len(neg), 4)
        for p in neg:
            self.assertIn("EV 음수", p.get("evWarning", ""))
            self.assertIn("비교 관찰군(검증 무관 · EV 음수 구간 경고)", p["evWarning"])

    def test_ui_da4_and_ev_warning_strings(self):
        for tok in ("trackADa4Detail", "trackAEvNegCount", "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용)",
                    "연구 계약(Track B: ATR≤5% · 100억↑)", "비교 관찰군(검증 무관 · EV 음수 구간 경고)",
                    "EV 음수", "data-ev-warning", "감사 DA4"):
            self.assertIn(tok, self.app, tok)
        for tok in ("trackADa4Note", "ATR·거래대금 상한 없음", "비교 관찰군(검증 무관 · EV 음수 구간 경고)", "감사 DA4"):
            self.assertIn(tok, self.html, tok)

    def test_unknown_label_changed_and_summary_matches(self):
        self.assertEqual(self.d["summary"]["dataQuality"]["status"], "unknown")
        self.assertEqual(self.d["summary"]["dataQuality"]["label"], "관찰 대상 없음(관망)")
        self.assertEqual(self.d["summary"]["eligibility"]["reason"], "관찰 대상 없음(관망·비노출)")
        self.assertNotIn("검사한 종목 없음", json.dumps(self.d["summary"], ensure_ascii=False))
        # 빈 관찰 목록에서 build 함수가 새 라벨을 낸다
        d = copy.deepcopy(self.d)
        d["tracks"]["B"]["picksExposed"] = False
        d["tracks"]["B"]["entryBlocked"] = True
        self.assertEqual(u.build_data_quality(d)["label"], "관찰 대상 없음(관망)")
        self.assertEqual(u.build_eligibility(d)["reason"], "관찰 대상 없음(관망·비노출)")

    def test_three_copies_synced(self):
        for base in (REPO, os.path.join(WS, "mini-apps", "krx-swing"), os.path.join(WS, "mini-apps", "krx-swing-share")):
            js = open(os.path.join(base, "app.js"), encoding="utf-8").read()
            html = open(os.path.join(base, "index.html"), encoding="utf-8").read()
            self.assertIn("관찰 대상 없음(관망)", js)
            self.assertIn("trackADa4Note", html)
            self.assertIn("evWarning", open(os.path.join(base, "data.js"), encoding="utf-8").read())


class P03ScorecardReferenceTest(unittest.TestCase):
    def test_review_note_on_all_reviewed_history(self):
        d = load_json("data.json")
        n = 0
        for h in d["history"]:
            rv = h.get("review")
            if isinstance(rv, dict) and (rv.get("A") or rv.get("B")):
                self.assertEqual(rv.get("note"), REVIEW_NOTE, h.get("date"))
                n += 1
        self.assertEqual(n, 12)
        dj_src = open(os.path.join(REPO, "data.js"), encoding="utf-8").read()
        self.assertIn(REVIEW_NOTE, dj_src)

    def test_scorecard_screen_statement(self):
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn("histReferenceNote", app)
        self.assertIn("sensReferenceNote", app)
        self.assertIn("종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)", app)
        self.assertGreaterEqual(app.count("종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)"), 3)
        # history 수치 무변조 — r29 확정 평균(12/29 review) 값이 그대로
        h = next(x for x in load_json("data.json")["history"] if x["date"] == "2026-12-29")
        self.assertEqual(h["review"]["A"]["avgRet"], 4.16)
        self.assertEqual(h["review"]["B"]["avgRet"], 0.96)


class P04ExternalConfirmAndGateKindsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = load_json("data.json")
        cls.picks = list(cls.d["tracks"]["A"]["picks"]) + list(cls.d["tracks"]["B"]["picks"])
        cls.res = va.run_all(use_git=False)

    def test_policy_missing_before_publish_is_warn(self):
        now = datetime(2026, 12, 31, 9, 0, tzinfo=xc.KST)
        r = xc.evaluate("2026-12-30", self.picks, "/nonexistent-dir-xyz", now=now)
        self.assertEqual(r["status"], "missing")
        self.assertTrue(r["warn"])
        self.assertFalse(r["fail"])
        self.assertTrue(r["buyLock"])
        self.assertEqual(r["label"], "WARN / 임시 방어선 — 정본 전환 완료 아님")
        self.assertEqual(r["lockText"], "매수 잠금 유지")
        self.assertIn("매수 잠금 유지", r["detail"])

    def test_policy_delayed_after_publish_deadline_is_warn(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=xc.KST)
        r = xc.evaluate("2026-12-30", self.picks, "/nonexistent-dir-xyz", now=now)
        self.assertEqual(r["status"], "delayed")
        self.assertTrue(r["warn"])
        self.assertFalse(r["fail"])
        self.assertEqual(r["expectedPublishKst"], "2026-12-31T13:00:00+09:00")
        self.assertIn("공식 게시 지연", r["detail"])

    def test_policy_file_match_confirmed_and_mismatch_fail(self):
        rows = [{"code": p["code"], "clpr": p["close"]} for p in self.picks]
        r = xc.evaluate("2026-12-30", self.picks, "/nonexistent-dir-xyz", exists=True, raw={"rows": rows})
        self.assertEqual(r["status"], "confirmed")
        self.assertEqual(r["matched"], 10)
        self.assertFalse(r["warn"])
        self.assertFalse(r["fail"])
        self.assertIn("정본 전환 완료 아님", r["detail"])
        bad = copy.deepcopy(rows)
        bad[0]["clpr"] = bad[0]["clpr"] + 100
        r2 = xc.evaluate("2026-12-30", self.picks, "/nonexistent-dir-xyz", exists=True, raw={"rows": bad})
        self.assertEqual(r2["status"], "mismatch")
        self.assertTrue(r2["fail"])
        self.assertTrue(r2["warn"])
        self.assertEqual(r2["matched"], 9)

    def test_manifest_and_ui_carry_warn(self):
        ec = self.d["manifest"]["externalConfirm"]
        self.assertEqual(ec["policy"], "WARN")
        self.assertTrue(ec["warn"])
        self.assertTrue(ec["buyLock"])
        self.assertEqual(ec["label"], "WARN / 임시 방어선 — 정본 전환 완료 아님")
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn("tsExternalConfirm", app)
        self.assertIn("임시 방어선 — 정본 전환 완료 아님", app)
        self.assertIn("매수 잠금 유지", app)

    def test_verify_all_g16_warn_and_gate_kinds(self):
        by = {g["id"]: g for g in self.res["gates"]}
        self.assertTrue(by["G16"]["ok"], by["G16"]["detail"])
        self.assertIn("임시 방어선 — 정본 전환 완료 아님", by["G16"]["detail"])
        self.assertIn("매수 잠금 유지", by["G16"]["detail"])
        self.assertIn("로컬 정규장 15:30 재확인", by["G16"]["detail"])
        ext = self.res["externalConfirm"]
        self.assertEqual(ext["policy"], "WARN")
        self.assertTrue(ext["buyLock"])
        gk = self.res["gateKinds"]
        self.assertEqual(gk["strategy"], ["G3", "G4", "G12"])
        self.assertEqual(len(gk["operational"]), 14)
        for g in self.res["gates"]:
            self.assertIn(g["kind"], ("운영 게이트", "전략 판정 게이트"), g["id"])
        gm = json.load(open(os.path.join(REPO, "gate_manifest.json"), encoding="utf-8"))
        self.assertEqual(gm["gateKinds"]["strategy"], ["G3", "G4", "G12"])
        for gid in ("G3", "G4", "G12"):
            self.assertEqual(by[gid]["kind"], "전략 판정 게이트")
        self.assertEqual(by["G16"]["kind"], "운영 게이트")


class P05Exp006RegressionTest(unittest.TestCase):
    def test_principles_rejected_consistent(self):
        d = load_json("data.json")
        p = d["principles"]
        ptxt = json.dumps(p, ensure_ascii=False)
        self.assertIsNone(re.search(r"EXP-006[^\"]{0,80}대기", ptxt), "EXP-006 대기 문구 잔존")
        rej = {x["id"]: x for x in d["verification"]["rejected"]}
        self.assertEqual(rej["EXP-006"]["verdict"], "기각 (코호트 A·B 모두)")
        buy = next(b for b in p["buys"] if "파이프라인 검증 전용" in b["title"])
        self.assertIn("EXP-006(OpenDART PEAD) 기각 (코호트 A·B 모두)", buy["body"])
        rr = next(r for r in p["riskRules"] if r["id"] == "verification")
        self.assertIn("EXP-006 기각 (코호트 A·B 모두)", rr["short"])
        self.assertIn("코호트 A·B 모두", rr["desc"])
        self.assertNotIn("대기", rr["short"])
        self.assertNotIn("은 대기입니다", rr["desc"])

    def test_static_template_restores_old_text_and_validation_detects(self):
        d = load_json("data.json")
        old = copy.deepcopy(d)
        buy = next(b for b in old["principles"]["buys"] if "파이프라인 검증 전용" in b["title"])
        buy["body"] = "EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006(OpenDART PEAD) 대기."
        rr = next(r for r in old["principles"]["riskRules"] if r["id"] == "verification")
        rr["short"] = "[매수 금지 · 파이프라인 검증 전용] EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006 대기"
        rr["desc"] = "EXP-006(실적공시 후 표류)은 대기입니다."
        errs = u.validate_snapshot(old)
        self.assertTrue(any("EXP-006" in e for e in errs), errs[:5])
        changes = u.apply_static_consistency(old)
        self.assertTrue(any("EXP-006 기각" in c for c in changes), changes)
        self.assertIsNone(re.search(r"EXP-006[^\"]{0,80}대기", json.dumps(old["principles"], ensure_ascii=False)))
        errs2 = u.validate_snapshot(old)
        self.assertFalse(any("EXP-006" in e for e in errs2), errs2[:5])

    def test_data_js_and_synced_copies_consistent(self):
        for base in (REPO, os.path.join(WS, "mini-apps", "krx-swing"), os.path.join(WS, "mini-apps", "krx-swing-share")):
            js = open(os.path.join(base, "data.js"), encoding="utf-8").read()
            self.assertNotIn("EXP-006(OpenDART PEAD) 대기", js)
            self.assertIn("EXP-006(OpenDART PEAD) 기각 (코호트 A·B 모두)", js)


class P06DocsAndStopKillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.truth = read_text(os.path.join(DOCS, "TRUTH.md"))
        cls.prereg = read_text(os.path.join(DOCS, "shadow001-lowvol-2027-prereg-2026-12-27.md"))

    def test_truth_measurement_fixed(self):
        self.assertIn("1,358종목", self.truth)
        self.assertIn("`minute_1530` 1,350", self.truth)
        self.assertNotIn("1,351종목", self.truth)
        self.assertIn("922봉", self.truth)
        self.assertIn("922봉(중위", self.truth)
        self.assertIn("912봉(98.9%)", self.truth)
        self.assertNotIn("919봉 중 **912봉(99.2%)**", self.truth)

    def test_v4_and_comment_and_docstring(self):
        vm = read_text(os.path.join(REPO, "tools", "v4_metrics.py"))
        self.assertIn("최근 12/16~12/30 10거래일만 분봉 정규장", vm)
        self.assertNotIn("12/16~12/24 7거래일", vm)
        html = read_text(os.path.join(REPO, "index.html"))
        self.assertIn("메뉴 허브 6줄", html)
        self.assertNotIn("메뉴 허브 5줄", html)
        self.assertNotIn("shadow001_ledger.jsonl 0바이트", html)
        self.assertIn("1행 1,361B", html)
        bs = read_text(os.path.join(WS, "work", "quant", "build_snapshot_1230.py"))
        self.assertNotIn("mv_1207 * close_1221 / close_1207", bs)
        self.assertNotIn("12/07 snapshot", bs)
        self.assertIn("2026-12-30", bs)

    def test_prereg_kept_with_postscript_only(self):
        self.assertIn("0바이트 초기화", self.prereg)   # 역사 문서 원문 보존
        self.assertIn("추신 · 2027-01-01 실측 병기", self.prereg)
        self.assertIn("1행 · 1,361B", self.prereg)
        self.assertIn(LEDGER_SHA, self.prereg)

    def test_stop_kill_criteria_draft(self):
        self.assertIn("중단·폐기 기준 (Stop / Kill Criteria)", self.truth)
        self.assertIn("[초안 · 미확정]", self.truth)
        for tok in ("RULE_CHANGE", "LOOKAHEAD", "POST_HOC_REPLACEMENT", "DATA_DELAY_LOCK",
                    "채택(승격 후보)", "보류(현상 유지)", "폐기(자격 격하)", "VOL_EDGE_GONE",
                    "COST060_DEFENSE_GONE", "CROWDING_REPEAT", "진짜 OOS"):
            self.assertIn(tok, self.truth, tok)

    def test_p0_section_recorded(self):
        for tok in ("P0-1", "P0-2", "P0-3", "P0-4", "P0-5", "P0-6", "제로베이스 P0 6건 로컬 수정"):
            self.assertIn(tok, self.truth)


if __name__ == "__main__":
    unittest.main(verbosity=2)
