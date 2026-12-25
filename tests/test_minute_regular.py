#!/usr/bin/env python3
"""봉 출처 전환 — 네이버 분봉 15:30 정규장 OHLCV 수집·적용 회귀 테스트 (2026-12-25).

실행:
  python3 tmp/stock-deploy/tests/test_minute_regular.py -v
"""
import copy
import gzip
import json
import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/tools"
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import minute_regular as MR  # noqa: E402
import update_data as u  # noqa: E402
import v4_metrics as V  # noqa: E402


def _min_item(ts, px, vol):
    return f"{ts}|null|null|null|{px}|{vol}"


def _use_source_path(td):
    """임시 hist_source.json 경로로 전환(원래 값 복원은 호출부 finally)."""
    path = os.path.join(td, "hist_source.json")
    old = MR.SRC_PATH
    MR.SRC_PATH = path
    MR._SOURCE_MEMO.update({"path": None, "mtime": None, "doc": None})
    return path, old


class ParseMinuteTest(unittest.TestCase):
    def test_regular_session_only_and_ohlcv(self):
        items = [
            _min_item("202612240900", 100, 10),      # 정규장 시작
            _min_item("202612240901", 105, 20),
            _min_item("202612240930", 95, 50),       # 최저
            _min_item("202612241520", 120, 300),     # 최고
            _min_item("202612241530", 110, 400),     # 15:30 종가·누적거래량
            _min_item("202612241540", 125, 500),     # 시간외 — 제외
            _min_item("202612241959", 99, 900),      # 시간외 — 제외
            _min_item("202612230900", 50, 5),
            _min_item("202612230900", "null", 5),    # 가격 null — 무시
        ]
        out = MR.parse_minute_items(items)
        self.assertEqual(sorted(out.keys()), ["20261223", "20261224"])
        d24 = out["20261224"]
        self.assertEqual(d24[0], 100.0)   # first
        self.assertEqual(d24[1], 120.0)   # high(정규장만, 시간외 125 제외)
        self.assertEqual(d24[2], 95.0)    # low
        self.assertEqual(d24[3], 110.0)   # last = 15:30 가격
        self.assertEqual(d24[4], 400)     # vol = 15:30 누적(시간외 900 아님)
        self.assertEqual(d24[5], "1530")
        self.assertEqual(d24[6], 5)       # 정규장 분봉 수

    def test_missing_1530_bar_is_incomplete(self):
        items = [_min_item("202612240900", 100, 10), _min_item("202612241518", 101, 30)]
        out = MR.parse_minute_items(items)
        self.assertEqual(out["20261224"][5], "1518")
        self.assertFalse(MR.is_complete_bar(out["20261224"]))


class ApplyMinuteRowsTest(unittest.TestCase):
    def test_override_keeps_open_and_includes_open_in_high_low(self):
        rows = [["20261223", "100", "105", "95", "102", "1000"],
                ["20261224", "103", "120", "90", "104", "1500"]]
        bars = {"20261224": [104, 108, 101, 106, 1400, "1530", 300]}
        new_rows, results, changed = MR.apply_minute_rows(rows, bars, dates=["20261224"])
        self.assertEqual(changed, 1)
        self.assertEqual(results[0]["tag"], MR.TAG_MINUTE)
        self.assertEqual(results[0]["action"], "updated")
        # 시가=일봉 시가(103) 유지 · 고가/저가=분봉(108/101) · 종가=분봉 15:30(106) · 거래량=15:30 누적(1400)
        self.assertEqual(new_rows[1][:6], ["20261224", 103, 108, 101, 106, 1400])
        self.assertEqual(new_rows[0], rows[0])          # 다른 날짜는 그대로

    def test_open_outside_minute_range_is_included(self):
        rows = [["20261224", "130", "131", "129", "131", "100"]]
        bars = {"20261224": [128, 129, 127, 128, 900, "1530", 300]}
        new_rows, _, _ = MR.apply_minute_rows(rows, bars, dates=["20261224"])
        self.assertEqual(new_rows[0][2], 130)   # high = max(분봉 129, 시가 130)
        self.assertEqual(new_rows[0][3], 127)

    def test_same_row_not_counted_changed(self):
        rows = [["20261224", "103", "108", "101", "106", "1400"]]
        bars = {"20261224": [104, 108, 101, 106, 1400, "1530", 300]}
        _, results, changed = MR.apply_minute_rows(rows, bars, dates=["20261224"])
        self.assertEqual(changed, 0)
        self.assertEqual(results[0]["action"], "same")

    def test_no_minute_keeps_daily_and_tags_fallback(self):
        rows = [["20261224", "100", "110", "99", "105", "1000"]]
        _, results, changed = MR.apply_minute_rows(rows, {}, dates=["20261224"])
        self.assertEqual(changed, 0)
        self.assertEqual(results[0]["tag"], MR.TAG_FALLBACK)
        self.assertEqual(results[0]["action"], "kept_daily")

    def test_incomplete_minute_does_not_overwrite(self):
        rows = [["20261224", "100", "110", "99", "105", "1000"]]
        bars = {"20261224": [100, 108, 99, 101, 700, "1518", 50]}
        new_rows, results, changed = MR.apply_minute_rows(rows, bars, dates=["20261224"])
        self.assertEqual(changed, 0)
        self.assertEqual(results[0]["tag"], MR.TAG_INCOMPLETE)
        self.assertEqual(new_rows[0][4], "105")      # 덮지 않음

    def test_previously_verified_bar_survives_failed_refetch(self):
        rows = [["20261224", "100", "110", "99", "105", "1000"]]
        prev = {"days": {"20261224": {"minute_1530": ["005930"], "fallback": [], "incomplete": [],
                                     "openFirst": [], "missing": []}}}
        _, results, changed = MR.apply_minute_rows(rows, {}, code="005930", prev_doc=prev,
                                                   dates=["20261224"])
        self.assertEqual(changed, 0)
        self.assertEqual(results[0]["tag"], MR.TAG_MINUTE)
        self.assertEqual(results[0]["action"], "kept_prev")

    def test_missing_hist_row_created_from_minute_with_open_first_tag(self):
        rows = [["20261223", "100", "105", "95", "102", "1000"]]
        bars = {"20261224": [104, 108, 101, 106, 1400, "1530", 300]}
        new_rows, results, changed = MR.apply_minute_rows(rows, bars, dates=["20261224"])
        self.assertEqual(changed, 1)
        self.assertEqual(results[0]["tag"], MR.TAG_OPEN_FIRST)
        self.assertEqual(results[0]["action"], "created")
        self.assertEqual(new_rows[-1][:6], ["20261224", 104, 108, 101, 106, 1400])


class SourceDocTest(unittest.TestCase):
    def test_record_source_of_and_window(self):
        with tempfile.TemporaryDirectory() as td:
            path, old = _use_source_path(td)
            try:
                doc = {"days": {}}
                res = {
                    "111111": {"date": "20261224", "tag": MR.TAG_MINUTE, "action": "same"},
                    "222222": {"date": "20261224", "tag": MR.TAG_FALLBACK, "action": "kept_daily"},
                    "333333": {"date": "20261224", "tag": MR.TAG_INCOMPLETE, "action": "kept_incomplete"},
                    "444444": {"date": "20261224", "tag": MR.TAG_MINUTE, "action": "kept_prev"},
                }
                ent = MR.record_day_codes(doc, "20261224", res)
                self.assertEqual(ent["minute_1530"], ["111111", "444444"])
                self.assertEqual(ent["fallback"], ["222222"])
                self.assertEqual(ent["incomplete"], ["333333"])
                self.assertEqual(ent["keptPrev"], ["444444"])
                MR.save_source(doc)
                self.assertEqual(MR.source_of("111111", "20261224"), MR.TAG_MINUTE)
                self.assertEqual(MR.source_of("222222", "2026-12-24"), MR.TAG_FALLBACK)
                self.assertEqual(MR.source_of("333333", "20261224"), MR.TAG_INCOMPLETE)
                self.assertEqual(MR.source_of("111111", "20261215"), MR.TAG_PRIOR)
                self.assertEqual(MR.source_of("999999", "20261224"), MR.TAG_UNKNOWN)
                w = MR.window_of()
                self.assertEqual(w["from"], "2026-12-24")
                self.assertEqual(w["to"], "2026-12-24")
                # 재료드 후에도 window·priorUnconvertedBefore 가 갱신된다
                doc2 = MR.load_source()
                self.assertEqual(doc2["priorUnconvertedBefore"], "2026-12-24")
                self.assertEqual(doc2["window"]["days"], ["20261224"])
            finally:
                MR.SRC_PATH = old
                MR._SOURCE_MEMO.update({"path": None, "mtime": None, "doc": None})

    def test_merge_keeps_other_codes(self):
        doc = {"days": {}}
        MR.record_day_codes(doc, "20261224", {
            "111111": {"tag": MR.TAG_MINUTE}, "222222": {"tag": MR.TAG_MINUTE}})
        MR.record_day_codes(doc, "20261224", {"111111": {"tag": MR.TAG_FALLBACK}}, merge=True)
        ent = doc["days"]["20261224"]
        self.assertEqual(ent["fallback"], ["111111"])
        self.assertEqual(ent["minute_1530"], ["222222"])


class HistSuspectSourceTest(unittest.TestCase):
    """잠정치 의심 경고 — 분봉 15:30 확정 봉이면 억제, 태그 없으면 경고 유지."""

    def _write_hist(self, td, code="900001"):
        path = os.path.join(td, f"{code}.csv.gz")
        lines = []
        for i in range(24):
            d = f"202611{i + 1:02d}"
            lines.append(f"{d}|1000|1010|990|1000|100")
        # 마지막 봉: 거래량 30배 · 윗꼬리 10% → 잠정치 의심 조건(3.0배·2.0%) 충족
        lines.append("20261125|1000|1100|1000|1000|3000")
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def test_suspect_suppressed_when_minute_verified(self):
        with tempfile.TemporaryDirectory() as td:
            self._write_hist(td)
            old_hist, old_src = V.HIST_DIR, MR.SRC_PATH
            path, _ = _use_source_path(td)
            V.HIST_DIR = td
            V._hist_memo.clear()
            try:
                h = V.hist("900001")
                self.assertTrue(h["suspectLast"])
                self.assertEqual(h["lastBarSource"], MR.TAG_UNKNOWN)
                self.assertTrue(any("잠정치 의심" in x for x in h["issues"]))

                MR.save_source({"days": {"20261125": {"minute_1530": ["900001"], "fallback": [],
                                                      "incomplete": [], "openFirst": [], "missing": []}}})
                V._hist_memo.clear()
                h2 = V.hist("900001")
                self.assertFalse(h2["suspectLast"])
                self.assertIsNone(h2["suspectReason"])
                self.assertEqual(h2["lastBarSource"], MR.TAG_MINUTE)
                self.assertIn("15:30 분봉 정규장 확정", h2["suspectSuppressed"])
                self.assertFalse(any("잠정치 의심" in x for x in h2["issues"]))
            finally:
                V.HIST_DIR, MR.SRC_PATH = old_hist, old_src
                V._hist_memo.clear()
                MR._SOURCE_MEMO.update({"path": None, "mtime": None, "doc": None})


class PriceSourceManifestTest(unittest.TestCase):
    def _data(self):
        return {"meta": {"baseDate": "2026-12-24"},
                "tracks": {"A": {"picks": [{"code": "111111", "name": "가나", "close": 100}]},
                           "B": {"picks": [{"code": "222222", "name": "다라", "close": 200}]}}}

    def test_fallback_tag_warns_and_minute_tag_is_clean(self):
        with tempfile.TemporaryDirectory() as td:
            path, old = _use_source_path(td)
            try:
                MR.save_source({"days": {"20261224": {"minute_1530": ["111111"], "fallback": ["222222"],
                                                      "incomplete": [], "openFirst": [], "missing": []}}})
                d = self._data()
                warns = []
                ps = u.build_price_source(d, warns)
                self.assertEqual(ps["baseDateTag"], "mixed")
                self.assertEqual(ps["picks"]["222222"], MR.TAG_FALLBACK)
                self.assertEqual(len(ps["fallback"]), 1)
                self.assertTrue(any("분봉" in w and "222222" in w for w in warns))
                self.assertEqual(d["tracks"]["A"]["picks"][0]["priceSource"]["tag"], MR.TAG_MINUTE)

                MR.save_source({"days": {"20261224": {"minute_1530": ["111111", "222222"], "fallback": [],
                                                      "incomplete": [], "openFirst": [], "missing": []}}})
                d2 = self._data()
                warns2 = []
                ps2 = u.build_price_source(d2, warns2)
                self.assertEqual(ps2["baseDateTag"], "minute_1530")
                self.assertEqual(warns2, [])
            finally:
                MR.SRC_PATH = old
                MR._SOURCE_MEMO.update({"path": None, "mtime": None, "doc": None})

    def test_manifest_includes_price_source(self):
        _, d = u.load_data(os.path.join(REPO, "data.js"))
        m = u.build_manifest(d, now=u.parse_kst("2026-12-25T12:30:00+09:00"))
        self.assertIn("priceSource", m)
        self.assertIn("baseDateTag", m["priceSource"])
        self.assertTrue(any("분봉 15:30" in x for x in m["dataSources"]))


class NaverChartRegularTest(unittest.TestCase):
    def test_naver_chart_overrides_recent_day_with_minute(self):
        import add_charts
        orig_daily, orig_refresh = add_charts._naver_daily_chart, MR.refresh_bars
        daily = [["2026-12-23", 100, 105, 95, 102, 1000],
                 ["2026-12-24", 103, 108, 101, 104, 1500]]
        try:
            add_charts._naver_daily_chart = lambda code, days=60: [list(r) for r in daily]
            MR.refresh_bars = lambda code, **k: ({"20261224": [104, 107, 102, 106, 1400, "1530", 300]},
                                                  "fetched")
            out = add_charts.naver_chart("900001", 60)
        finally:
            add_charts._naver_daily_chart, MR.refresh_bars = orig_daily, orig_refresh
        self.assertEqual(out[0], daily[0])                                  # 분봉 없는 날은 일봉 그대로
        self.assertEqual(out[1], ["2026-12-24", 103, 107, 102, 106, 1400])  # 시가=일봉, 나머지=분봉 정규장

    def test_naver_chart_without_minute_returns_daily(self):
        import add_charts
        orig_daily, orig_refresh = add_charts._naver_daily_chart, MR.refresh_bars
        daily = [["2026-12-24", 103, 108, 101, 104, 1500]]
        try:
            add_charts._naver_daily_chart = lambda code, days=60: [list(r) for r in daily]
            MR.refresh_bars = lambda code, **k: (None, "failed")
            out = add_charts.naver_chart("900001", 60)
        finally:
            add_charts._naver_daily_chart, MR.refresh_bars = orig_daily, orig_refresh
        self.assertEqual(out, daily)


class NormalizeMorningIdempotentTest(unittest.TestCase):
    def test_note_suffix_not_duplicated_on_rerun(self):
        _, d = u.load_data(os.path.join(REPO, "data.js"))
        d = copy.deepcopy(d)
        d["morning"]["lastRun"] = "2026-12-24 08:52"
        u.normalize_morning(d)
        first = [c.get("note") for c in d["morning"]["checks"]]
        u.normalize_morning(d)
        second = [c.get("note") for c in d["morning"]["checks"]]
        self.assertEqual(first, second)
        for note in second:
            self.assertEqual(str(note).count("08:52 예상체결가 미수신"), 1, note)


if __name__ == "__main__":
    unittest.main(verbosity=2)
