#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S01(2027-01-01) 수정 회귀 테스트 — F1·F2·F3·F5·F7(G15~G17)·F8(아침 서브셋·로그)·C6(캐시 나이).

실행: python3 tmp/stock-deploy/tests/test_s01_fixes.py
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/tools"
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402
import verify_all as va  # noqa: E402


def load_data():
    return u.load_data(os.path.join(REPO, "data.js"))[1]


class MorningF1F2Test(unittest.TestCase):
    def test_r29_open902_prior_label_and_values_preserved(self):
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        mo = d["morning"]
        self.assertEqual(mo["sessionDate"], "2026-12-30")
        self.assertEqual(len(mo["open902"]), 10)
        for o in mo["open902"]:
            self.assertEqual(o["sessionDate"], "2026-12-29")
            self.assertEqual(o["sessionRole"], "prior")
            self.assertEqual(o["label"], "직전 거래일(2026-12-29) 09:02")
            self.assertIsInstance(o["open"], (int, float))
        # 값 보존(비움/삭제 없음): 12/29 시초가 10건 그대로
        self.assertEqual([o["code"] for o in mo["open902"]],
                         ["092200", "027410", "064400", "121600", "354320", "001450", "086280", "012330", "022100", "018880"])

    def test_r27_r28_r29_snapshot_morning_keys(self):
        snap_root = os.path.join(REPO, ".snapshots")
        dirs = sorted(x for x in os.listdir(snap_root) if os.path.isfile(os.path.join(snap_root, x, "data.json")))[-3:]
        self.assertEqual(len(dirs), 3)
        for dn in dirs:
            sd = json.load(open(os.path.join(snap_root, dn, "data.json"), encoding="utf-8"))
            mo = sd["morning"]
            self.assertTrue(mo.get("sessionDate"), dn)
            for c in mo["checks"]:
                for k in ("track", "preOpenObservedAt", "source"):
                    self.assertIn(k, c, f"{dn} {c.get('code')} {k}")
            for o in mo["open902"]:
                self.assertTrue(o.get("sessionDate"), dn)
                if dn.startswith("20261229"):
                    self.assertEqual(o["sessionRole"], "current")
                    self.assertEqual(o["label"], "오늘 시초가(09:02)")
                else:
                    self.assertEqual(o["sessionRole"], "prior")
                    self.assertIn(f"직전 거래일({o['sessionDate']})", o["label"])

    def test_validate_rejects_missing_keys_and_bad_session(self):
        d = load_data()
        bad = copy.deepcopy(d)
        bad["morning"]["checks"][0].pop("track")
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("메타 키 누락: track" in e for e in errs), errs)
        bad = copy.deepcopy(d)
        bad["morning"]["open902"][0].pop("sessionDate")
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("sessionDate 누락" in e for e in errs), errs)
        bad = copy.deepcopy(d)
        bad["morning"]["open902"][0]["sessionDate"] = "2027-01-04"
        bad["morning"]["open902"][0]["sessionRole"] = "current"
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("이후 — 미래 세션 금지" in e for e in errs), errs)
        bad = copy.deepcopy(d)
        bad["morning"]["open902"][0]["label"] = "오늘 시초가(09:02)"
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("직전 거래일 라벨 누락" in e for e in errs), errs)

    def test_normalize_morning_preopen_legacy_row_becomes_prior(self):
        d = load_data()
        mo = d["morning"]
        mo["lastRun"] = "2026-12-30 08:52"
        mo.pop("sessionDate", None)
        for o in mo["open902"]:
            for k in ("sessionDate", "sessionRole", "label", "baseDate"):
                o.pop(k, None)
        u.normalize_morning(d)
        self.assertEqual(mo["sessionDate"], "2026-12-30")
        for o in mo["open902"]:
            self.assertEqual(o["sessionDate"], "2026-12-29")
            self.assertEqual(o["sessionRole"], "prior")
            self.assertEqual(o["label"], "직전 거래일(2026-12-29) 09:02")
        first = copy.deepcopy(mo)
        u.normalize_morning(d)
        self.assertEqual(first, mo)   # 멱등
        self.assertEqual(u.validate_snapshot(d), [])

    def test_normalize_adds_null_keys_for_legacy_checks(self):
        d = load_data()
        d["morning"]["checks"] = [{"name": "A종목", "code": "005930", "prevClose": 10000, "preOpen": None,
                                   "gapPct": None, "verdictA": "진입 가능", "verdictB": "진입 가능"}]
        d["morning"]["open902"] = []
        u.normalize_morning(d)
        c = d["morning"]["checks"][0]
        for k in ("track", "preOpenObservedAt", "source"):
            self.assertIn(k, c)
            self.assertIsNone(c[k])
        self.assertEqual(c["preOpenStatus"], "unavailable")


class Flow5F3Test(unittest.TestCase):
    def test_normalize_unavailable_to_null_never_zero(self):
        d = load_data()
        p = d["tracks"]["A"]["picks"][0]
        p["flow5"] = {"fr": 0.0, "orq": 0.0, "lastFr": 0.0, "lastOr": 0.0, "asOf": "확인 불가"}
        comp = u.normalize_flow5(d)
        self.assertGreaterEqual(comp["changed"], 1)
        fl = p["flow5"]
        self.assertEqual(fl["status"], "unavailable")
        self.assertEqual(fl["asOf"], "확인 불가")
        for k in ("fr", "orq", "lastFr", "lastOr"):
            self.assertIsNone(fl[k])
        self.assertEqual(u.validate_snapshot(d), [])

    def test_validate_rejects_zero_fill_and_missing_status(self):
        d = load_data()
        p = d["tracks"]["A"]["picks"][0]
        p["flow5"] = {"fr": 0.0, "orq": 0.0, "lastFr": 0.0, "lastOr": 0.0, "asOf": "확인 불가", "status": "unavailable"}
        errs = u.validate_snapshot(d)
        self.assertTrue(any("0.0 채움 금지" in e for e in errs), errs)
        d = load_data()
        d["tracks"]["A"]["picks"][0]["flow5"].pop("status")
        errs = u.validate_snapshot(d)
        self.assertTrue(any("flow5 status 오류" in e for e in errs), errs)

    def test_real_flow5_present_and_provisional_in_deploy(self):
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        for tk in ("A", "B"):
            for p in d["tracks"][tk]["picks"]:
                fl = p["flow5"]
                self.assertIn(fl["status"], ("provisional", "final"))
                self.assertIsInstance(fl["fr"], (int, float))
                self.assertEqual(fl["baseDate"], "2026-12-30")
                self.assertEqual(fl["session"], "정규장 15:30")
                self.assertTrue(fl.get("source"))

    def test_consumers_read_status_asof_not_zero(self):
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn('function flow5View(fl)', app)
        self.assertIn('st === "unavailable"', app)
        self.assertIn('if (fr === null || orq === null) return none;', app)
        bp = open(os.path.join(WS, "work", "quant", "build_payload_1230.py"), encoding="utf-8").read()
        self.assertIn("FLOW5_UNAVAILABLE = dict(fr=None, orq=None", bp)
        self.assertNotIn("dict(fr=0.0, orq=0.0, asOf=\"확인 불가\"", bp)
        self.assertIn("def _flow5_txt(fl)", bp)


class SupplyF5Test(unittest.TestCase):
    def test_structured_fields_and_manual_sentence_conflict(self):
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        sup = d["market"]["indexSupply"]
        for k in ("source", "observedAt", "status", "enteredBy", "enteredAt", "foreigner", "institution", "usedInCalculation"):
            self.assertIn(k, sup)
        self.assertEqual(sup["status"], "provisional")
        self.assertIs(sup["usedInCalculation"], False)
        self.assertEqual((sup["foreigner"], sup["institution"]), (-2460.0, -9193.0))
        self.assertEqual((sup["kosdaq"]["foreigner"], sup["kosdaq"]["institution"]), (801.0, 2134.0))
        self.assertEqual(u.validate_snapshot(d), [])
        # 수기 문장과 충돌하면 실패
        bad = copy.deepcopy(d)
        bad["market"]["notes"] = [n.replace("-2,460억", "-4,195억") if "수급:" in n else n for n in bad["market"]["notes"]]
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("지수 수급 충돌" in e for e in errs), errs)
        # provisional → 계산 입력 금지 가드
        bad2 = copy.deepcopy(d)
        bad2["market"]["indexSupply"]["usedInCalculation"] = True
        errs2 = u.validate_snapshot(bad2)
        self.assertTrue(any("usedInCalculation" in e for e in errs2), errs2)
        bad3 = copy.deepcopy(d)
        bad3["market"]["indexSupply"]["status"] = "settled"
        errs3 = u.validate_snapshot(bad3)
        self.assertTrue(any("indexSupply.status 오류" in e for e in errs3), errs3)


class QuotesAgeC6Test(unittest.TestCase):
    def test_age_and_threshold(self):
        self.assertEqual(u._business_days_between("2026-12-21", "2026-12-30"), 6)
        self.assertEqual(u._business_days_between("2026-12-18", "2026-12-30"), 7)
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        pol = d["meta"]["quotesCachePolicy"]
        self.assertEqual(pol["maxAgeBusinessDays"], 6)
        self.assertEqual(pol["currentMaxAgeBusinessDays"], 6)
        self.assertEqual(pol["staleCount"], 0)
        ages = [q["ageBusinessDays"] for q in d["quotes"].values()]
        self.assertEqual(max(ages), 6)
        self.assertFalse(any(q["stale"] for q in d["quotes"].values()))


class GatesG15G17Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp()
        cls.copy = os.path.join(cls.td, "repo")
        shutil.copytree(REPO, cls.copy)
        cls.res = va.run_all(repo=cls.copy, workspace=WS, use_git=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def _mutate_and_run(self, fn):
        p = os.path.join(self.copy, "data.json")
        orig = open(p, encoding="utf-8").read()
        try:
            d = json.loads(orig)
            fn(d)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
            return va.run_all(repo=self.copy, workspace=WS, use_git=True)
        finally:
            with open(p, "w", encoding="utf-8") as f:
                f.write(orig)

    def test_baseline_17_of_17(self):
        self.assertEqual([g["id"] for g in self.res["gates"]],
                         ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10",
                          "G11", "G12", "G13", "G14", "G15", "G16", "G17"])
        self.assertTrue(self.res["ok"], [g for g in self.res["gates"] if not g["ok"]])
        self.assertEqual(self.res["counts"]["stale"], 0)
        self.assertEqual(self.res["gateManifest"]["gateVersion"], "gates-17")
        by = {g["id"]: g for g in self.res["gates"]}
        self.assertIn("외부 API 미사용", by["G15"]["detail"])
        self.assertIn("로컬 정규장 15:30 재확인", by["G16"]["detail"])
        self.assertIn("거래량·거래대금 비교 제외", by["G16"]["detail"])
        self.assertIn("44~46점 구간 재계산 10/10", by["G17"]["detail"])
        self.assertIn("혼합", by["G17"]["detail"])

    def test_g15_fails_when_sma_tampered(self):
        r = self._mutate_and_run(lambda d: d["market"]["kospiRegime"].__setitem__(
            "sma20", d["market"]["kospiRegime"]["sma20"] + 0.05))
        g = {x["id"]: x for x in r["gates"]}["G15"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g15_fails_when_provisional_supply_used_in_calc(self):
        def mut(d):
            d["market"]["indexSupply"]["usedInCalculation"] = True
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G15"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g16_fails_when_price_date_mixed(self):
        def mut(d):
            d["tracks"]["A"]["picks"][0]["priceSource"]["date"] = "2026-12-29"
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G16"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g17_fails_when_score_tampered(self):
        def mut(d):
            d["tracks"]["A"]["picks"][0]["score"]["total"] += 1
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G17"]
        self.assertFalse(g["ok"], g["detail"])

    def test_morning_profile_and_log(self):
        r = va.run_all(repo=self.copy, workspace=WS, use_git=True, profile="morning")
        ids = [g["id"] for g in r["gates"]]
        self.assertEqual(len(ids), 15)
        self.assertNotIn("G11", ids)
        self.assertNotIn("G14", ids)
        self.assertEqual(set(r["excludedGates"]), {"G11", "G14"})
        self.assertTrue(r["ok"], [g for g in r["gates"] if not g["ok"]])
        with tempfile.TemporaryDirectory() as ld:
            lp, jp = va.write_gate_log(r, ld, 0)
            txt = open(lp, encoding="utf-8").read()
            self.assertIn("gateRunId=", txt)
            self.assertIn("exitCode=0", txt)
            self.assertIn("verify_all 15/15 PASS", txt)
            js = json.load(open(jp, encoding="utf-8"))
            self.assertEqual(js["gateManifest"]["gateRunId"], r["gateManifest"]["gateRunId"])
            self.assertEqual(js["exitCode"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
