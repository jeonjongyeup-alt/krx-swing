#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S02(2027-01-01) 수정 회귀 테스트 — F6(배당락 기준 문안)·F4(KRX [12008] 외국인계 구조화)·
#146 관찰 로그 4건·G16 표기 보완.

실행: python3 tmp/stock-deploy/tests/test_s02_fixes.py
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
import observation_log as ol  # noqa: E402
import update_data as u  # noqa: E402
import verify_all as va  # noqa: E402

INDEX_BASIS_TEXT = "원지수 종가 · 배당락 조정 없음 (TR 미사용)"


def load_data():
    return u.load_data(os.path.join(REPO, "data.js"))[1]


class IndexBasisF6Test(unittest.TestCase):
    def test_deploy_index_basis_field(self):
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        ib = d["market"]["indexBasis"]
        self.assertEqual(ib["text"], INDEX_BASIS_TEXT)
        self.assertIs(ib["totalReturn"], False)
        self.assertIs(ib["dividendAdjusted"], False)
        self.assertTrue(ib["source"])
        self.assertEqual(u.validate_snapshot(d), [])

    def test_validate_rejects_wrong_index_basis(self):
        d = load_data()
        bad = copy.deepcopy(d); bad["market"]["indexBasis"]["text"] = "수정주가 · TR 포함"
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("indexBasis.text" in e for e in errs), errs)
        bad2 = copy.deepcopy(d); bad2["market"]["indexBasis"]["totalReturn"] = True
        errs2 = u.validate_snapshot(bad2)
        self.assertTrue(any("totalReturn" in e for e in errs2), errs2)
        bad3 = copy.deepcopy(d); bad3["market"].pop("indexBasis")
        errs3 = u.validate_snapshot(bad3)
        self.assertTrue(any("indexBasis" in e for e in errs3), errs3)

    def test_ui_and_docs_statement(self):
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn("function indexBasisText()", app)
        self.assertIn(INDEX_BASIS_TEXT, app)
        self.assertIn("indexBasisNote", app)
        self.assertIn("idx-basis", app)
        truth = open(os.path.join(WS, "documents", "krx-swing", "TRUTH.md"), encoding="utf-8").read()
        self.assertIn("원지수 종가 · 배당락 조정 없음` (TR 미사용)", truth)
        readme = open(os.path.join(REPO, "README-DATA.md"), encoding="utf-8").read()
        self.assertIn(INDEX_BASIS_TEXT, readme)


class KrxForeignerF4Test(unittest.TestCase):
    def test_deploy_unavailable_and_flow5_intact(self):
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        n = 0
        for tk in ("A", "B"):
            for p in d["tracks"][tk]["picks"]:
                kx = p["krxForeignerSupply"]
                n += 1
                for k in ("source", "asOf", "status", "foreigner", "otherForeigner", "foreignerTotal", "usedInCalculation"):
                    self.assertIn(k, kx)
                self.assertEqual(kx["status"], "unavailable")
                for k in ("foreigner", "otherForeigner", "foreignerTotal"):
                    self.assertIsNone(kx[k], f"{p['code']} {k}")
                self.assertIs(kx["usedInCalculation"], False)
                self.assertIn("12008", kx["source"])
                # 기존 flow5(네이버 근사)는 그대로 유지 — 숫자 존재 · provisional
                fl = p["flow5"]
                self.assertEqual(fl["status"], "provisional")
                self.assertIsInstance(fl["fr"], (int, float))
                self.assertIsInstance(fl["orq"], (int, float))
        self.assertEqual(n, 10)

    def test_validate_guards(self):
        d = load_data()
        # 1) 누락
        bad = copy.deepcopy(d); bad["tracks"]["A"]["picks"][0].pop("krxForeignerSupply")
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("krxForeignerSupply" in e and "누락" in e for e in errs), errs)
        # 2) unavailable 인데 0 채움
        bad = copy.deepcopy(d); bad["tracks"]["A"]["picks"][0]["krxForeignerSupply"]["foreigner"] = 0.0
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("추정치·0 채움 금지" in e for e in errs), errs)
        # 3) provisional 인데 usedInCalculation=true
        bad = copy.deepcopy(d); kx = bad["tracks"]["A"]["picks"][0]["krxForeignerSupply"]
        kx.update({"status": "provisional", "asOf": "2026-12-30", "foreigner": 10.0,
                   "otherForeigner": 5.0, "foreignerTotal": 15.0, "usedInCalculation": True})
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("provisional 인데 usedInCalculation" in e for e in errs), errs)
        # 4) provisional 인데 합계 불일치
        bad = copy.deepcopy(d); kx = bad["tracks"]["A"]["picks"][0]["krxForeignerSupply"]
        kx.update({"status": "provisional", "asOf": "2026-12-30", "foreigner": 10.0,
                   "otherForeigner": 5.0, "foreignerTotal": 99.0, "usedInCalculation": False})
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("foreignerTotal" in e for e in errs), errs)
        # 5) status 오류
        bad = copy.deepcopy(d); bad["tracks"]["B"]["picks"][0]["krxForeignerSupply"]["status"] = "estimated"
        errs = u.validate_snapshot(bad)
        self.assertTrue(any("krxForeignerSupply.status 오류" in e for e in errs), errs)
        # 6) 정상 provisional(합계 일치 · usedInCalculation=false)은 통과
        ok = copy.deepcopy(d); kx = ok["tracks"]["A"]["picks"][0]["krxForeignerSupply"]
        kx.update({"status": "provisional", "asOf": "2026-12-30", "foreigner": 10.0,
                   "otherForeigner": 5.0, "foreignerTotal": 15.0, "usedInCalculation": False})
        self.assertEqual(u.validate_snapshot(ok), [])

    def test_ui_consumer_and_build_payload(self):
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn("function krxForeignerView(kx)", app)
        self.assertIn("KRX 외국인계(12008)", app)
        self.assertIn("KRX [12008] 미연결(추정치 없음)", app)
        bp = open(os.path.join(WS, "work", "quant", "build_payload_1230.py"), encoding="utf-8").read()
        self.assertIn("KRX_FOREIGNER_UNAVAILABLE", bp)
        self.assertIn("krxForeignerSupply=dict(KRX_FOREIGNER_UNAVAILABLE)", bp)


class ObservationLog146Test(unittest.TestCase):
    def test_deploy_summary_and_zero_record_file(self):
        p = ol.default_path()
        self.assertTrue(os.path.exists(p))
        recs = ol.load_records(p)
        self.assertEqual(recs, [])   # 기록 0건 — 가짜 기록 없음
        d = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        obs = d["observationLog"]
        self.assertEqual(obs["schemaVersion"], "observation-log-v1")
        self.assertIs(obs["usedInCalculation"], False)
        self.assertIs(obs["appliedToRules"], False)
        keys = [x["key"] for x in obs["items"]]
        self.assertEqual(keys, list(ol.ITEM_KEYS))
        by = {x["key"]: x for x in obs["items"]}
        for it in obs["items"]:
            self.assertIs(it["usedInCalculation"], False)
            self.assertIs(it["appliedToRules"], False)
        bad = by["badNewsFilter"]
        self.assertEqual(bad["arms"], ["기준만", "기준+필터"])
        self.assertEqual(bad["events"], 0)
        self.assertEqual(bad["targetEvents"], 100)
        self.assertEqual(bad["verdict"], "보류")
        self.assertEqual(bad["verdictRule"], "정확히 100건 도달 시 1회 판정(중간 판정 금지)")
        self.assertIs(bad["includesExcludedRebound"], True)
        self.assertIs(bad["requiresAsof"], True)
        self.assertIs(bad["asOfRequiresKst"], True)
        self.assertTrue(bad["classificationListVersion"])
        self.assertIs(bad["classificationListBackfillAllowed"], False)
        self.assertIn("미등재", bad["classificationListRule"])
        post = by["postExitTracking"]
        self.assertEqual(post["windows"], ["48h", "5d", "10d", "15d"])
        self.assertEqual(post["records"], 0)
        self.assertEqual(post["mode"], "observation_only")
        self.assertEqual(post["window48hBasis"], "달력시간(KST)")
        self.assertEqual(post["mfeMaeBasePrice"], "청산가")
        stop = by["consecutiveStopBrake"]
        self.assertEqual(stop["status"], "candidate_only")
        self.assertEqual(stop["firedCount"], 0)
        self.assertIn("시험 안 됨", stop["firedLabel"])
        self.assertEqual(stop["thresholds"], {"consecutiveStops": 3, "cooldownTradingDays": 5})
        self.assertIs(stop["appliedToRules"], False)
        self.assertEqual(stop["thresholdsStatus"], "confirmed")
        pre = obs["preregistration"]
        self.assertEqual(pre["confirmedAtKst"], "2027-01-01")
        self.assertEqual(pre["confirmedBy"], "방장님")
        self.assertIs(pre["appliedToRules"], False)
        kis = by["kisHygieneChecklist"]
        self.assertIs(kis["connected"], False)
        self.assertEqual(len(kis["checklist"]), 3)
        self.assertTrue(all(x["done"] is False for x in kis["checklist"]))
        self.assertEqual(u.validate_snapshot(d), [])

    def test_validate_rejects_tampered_summary(self):
        d = load_data()
        bad = copy.deepcopy(d); bad.pop("observationLog")
        self.assertTrue(any("observationLog" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["usedInCalculation"] = True
        self.assertTrue(any("usedInCalculation" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["appliedToRules"] = True
        self.assertTrue(any("appliedToRules" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["items"][0]["verdict"] = "채택"
        self.assertTrue(any("verdict" in e or "보류" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["items"][2]["status"] = "applied"
        self.assertTrue(any("candidate_only" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["items"][2]["thresholds"]["consecutiveStops"] = 5
        self.assertTrue(any("consecutiveStops" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["items"][1]["window48hBasis"] = "거래시간"
        self.assertTrue(any("window48hBasis" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["preregistration"]["confirmedBy"] = "기타"
        self.assertTrue(any("confirmedBy" in e for e in u.validate_snapshot(bad)))
        bad = copy.deepcopy(d); bad["observationLog"]["items"][3]["connected"] = True
        self.assertTrue(any("connected" in e for e in u.validate_snapshot(bad)))

    def test_record_validators_and_summary_counts(self):
        base = {"usedInCalculation": False, "appliedToRules": False}
        good_news = dict(base, id="OBS146-1-2026-12-30-005930-기준+필터", kind="bad_news_filter",
                         signalDate="2026-12-30", signalAt="2026-12-30T15:30:00+09:00",
                         code="005930", arm="기준+필터", included=False,
                         disclosure={"receiptNo": "20261230000123", "filedAt": "2026-12-30T09:00:00+09:00",
                                     "isAmendment": False, "vintage": "original"})
        self.assertEqual(ol.validate_record(good_news), [])
        naive = copy.deepcopy(good_news); naive["signalAt"] = "2026-12-30T15:30:00"
        self.assertTrue(any("KST" in e for e in ol.validate_record(naive)))
        naive_f = copy.deepcopy(good_news); naive_f["disclosure"]["filedAt"] = "2026-12-30T09:00:00"
        self.assertTrue(any("KST" in e for e in ol.validate_record(naive_f)))
        late = copy.deepcopy(good_news); late["disclosure"]["filedAt"] = "2026-12-30T18:00:00+09:00"
        self.assertTrue(any("누수" in e for e in ol.validate_record(late)))
        wrong_arm = copy.deepcopy(good_news); wrong_arm["arm"] = "기준만"
        self.assertTrue(any("기준만" in e for e in ol.validate_record(wrong_arm)))
        applied = copy.deepcopy(good_news); applied["appliedToRules"] = True
        self.assertTrue(any("appliedToRules" in e for e in ol.validate_record(applied)))
        good_post = dict(base, id="OBS146-2-PT-1", kind="post_exit_track", tradeId="PT-1", code="005930",
                         exitDate="2026-12-30",
                         windows={w: {"status": "pending", "returnPct": None, "mfePct": None,
                                      "maePct": None, "additionalDeclinePct": None}
                                  for w in ol.POST_EXIT_WINDOWS})
        self.assertEqual(ol.validate_record(good_post), [])
        bad_post = copy.deepcopy(good_post); bad_post["windows"].pop("48h")
        self.assertTrue(any("windows" in e for e in ol.validate_record(bad_post)))
        good_stop = dict(base, id="OBS146-3-A-2026-12-30", kind="consecutive_stop", date="2026-12-30",
                         track="A", consecutiveStops=2, wouldFire=None)
        self.assertEqual(ol.validate_record(good_stop), [])
        # 요약 집계 — 기록이 생기면 0건이 아닌 실측으로 바뀐다(지어내지 않음)
        sm = ol.build_summary([good_news, good_post, dict(good_stop, wouldFire=True)], "2026-12-30")
        by = {x["key"]: x for x in sm["items"]}
        self.assertEqual(by["badNewsFilter"]["events"], 1)
        self.assertEqual(by["badNewsFilter"]["status"], "collecting")
        self.assertEqual(by["postExitTracking"]["records"], 1)
        self.assertEqual(by["consecutiveStopBrake"]["firedCount"], 1)
        self.assertNotIn("시험 안 됨", by["consecutiveStopBrake"]["firedLabel"])

    def test_ui_and_readme_present(self):
        app = open(os.path.join(REPO, "app.js"), encoding="utf-8").read()
        self.assertIn("function renderObservationLog()", app)
        self.assertIn("observationLogBox", app)
        self.assertIn("#146 관찰 로그 4건", app)
        html = open(os.path.join(REPO, "index.html"), encoding="utf-8").read()
        self.assertIn('id="observationLogCard"', html)
        self.assertIn('id="observationLogBox"', html)
        for p in ("mini-apps/krx-swing/app.js", "mini-apps/krx-swing-share/app.js"):
            self.assertIn("renderObservationLog", open(os.path.join(WS, p), encoding="utf-8").read())


class GatesS02Test(unittest.TestCase):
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

    def test_baseline_and_g16_corrected_name(self):
        self.assertTrue(self.res["ok"], [g for g in self.res["gates"] if not g["ok"]])
        by = {g["id"]: g for g in self.res["gates"]}
        self.assertIn("내부 일관성(로컬 정규장 15:30 재확인)", by["G16"]["name"])
        self.assertIn("로컬 정규장 15:30 재확인", by["G16"]["detail"])
        self.assertIn("TR 미사용", by["G15"]["name"])
        self.assertIn("(TR 미사용)", by["G15"]["detail"])
        self.assertIn("#146 관찰 로그 4건", by["G8"]["name"])
        self.assertIn("발동 0회=시험 안 됨", by["G8"]["detail"])
        self.assertIn("KRX [12008] 외국인계 수급 10 unavailable", by["G17"]["detail"])

    def test_g15_fails_when_index_basis_tampered(self):
        def mut(d):
            d["market"]["indexBasis"]["totalReturn"] = True
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G15"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g17_fails_when_krx_unavailable_zero_filled(self):
        def mut(d):
            d["tracks"]["A"]["picks"][0]["krxForeignerSupply"]["foreigner"] = 0.0
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G17"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g17_fails_when_provisional_used_in_calc(self):
        def mut(d):
            kx = d["tracks"]["A"]["picks"][0]["krxForeignerSupply"]
            kx.update({"status": "provisional", "asOf": "2026-12-30", "foreigner": 1.0,
                       "otherForeigner": 1.0, "foreignerTotal": 2.0, "usedInCalculation": True})
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G17"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g8_fails_when_observation_summary_forged(self):
        def mut(d):
            d["observationLog"]["items"][0]["events"] = 5
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G8"]
        self.assertFalse(g["ok"], g["detail"])

    def test_g17_fails_when_observation_log_used_in_calc(self):
        def mut(d):
            d["observationLog"]["usedInCalculation"] = True
        r = self._mutate_and_run(mut)
        g = {x["id"]: x for x in r["gates"]}["G17"]
        self.assertFalse(g["ok"], g["detail"])


class ReadmeAnnotationTest(unittest.TestCase):
    def test_c5_annotation_and_s02_section(self):
        readme = open(os.path.join(REPO, "README-DATA.md"), encoding="utf-8").read()
        self.assertIn("188/188", readme)
        self.assertIn("값 유효 1건 미확인(`indexSupply.observedAt = null`)", readme)
        self.assertIn("S02(2027-01-01)", readme)


if __name__ == "__main__":
    unittest.main(verbosity=2)
