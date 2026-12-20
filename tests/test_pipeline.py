#!/usr/bin/env python3
"""update_data.py 시세·스냅샷 파이프라인 회귀 테스트.

실행:
  python3 tmp/stock-deploy/tests/test_pipeline.py -v

시나리오
  ① 같은 날 장중 갱신 (09:37 → 12:13 이 같은 날짜라도 최신 관측 시각으로 반영)
  ② 역순 재시도 응답 (12:13 뒤에 도착한 09:37 응답이 최신값을 덮지 못함)
  ③ 부분 실패/검증 실패 시 직전 정상본 유지 (+ 부분 실패는 manifest partial 로 공개)
  ④ 장 마감 전후 전환 (장중 → 확정 종가 → 다음 날 장중)
"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/tools"
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402


def load_fixture():
    header, data = u.load_data(os.path.join(REPO, "data.js"))
    return header, copy.deepcopy(data)


def sha256_of(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pick_of(data, track, code):
    for p in ((data.get("tracks") or {}).get(track) or {}).get("picks") or []:
        if str(p.get("code")) == str(code):
            return p
    return None


def set_intraday(data, as_of, date, rows):
    data["intraday"] = {
        "asOf": as_of, "date": date,
        "label": f"{int(date[5:7])}/{int(date[8:10])}(목) {as_of[11:]} 장중",
        "status": "open", "note": "테스트", "rows": rows,
    }


class SameDayIntradayTest(unittest.TestCase):
    """① 같은 날 장중 갱신"""

    def test_same_day_0907_to_1213_updates_quote(self):
        _, d = load_fixture()
        d["meta"]["baseDate"] = "2026-12-07"
        d["tracks"]["B"]["picks"][0]["code"] = "024110"
        d["tracks"]["B"]["picks"][0]["close"] = 18990
        d["quotes"] = {"024110": {"price": 19390, "date": "2026-12-10",
                                  "label": "12/10(목) 09:37 장중", "source": "intraday"}}
        set_intraday(d, "2026-12-10 12:13", "2026-12-10", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 19470, "state": "정상 범위"}
        ])
        detail = u.rebuild_quotes_detail(d)
        self.assertGreaterEqual(detail["changed"], 1)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 19470)
        self.assertEqual(q["date"], "2026-12-10")
        self.assertEqual(q["observed_at"], "2026-12-10T12:13:00+09:00")
        self.assertEqual(q["source"], "intraday")
        self.assertEqual(q["session"], "intraday")
        # 장중가와 확정 종가가 별도 필드로 함께 보존된다
        self.assertEqual(q["intraday_price"], 19470)
        self.assertEqual(q["close_price"], 18990)
        self.assertEqual(q["close_observed_at"], "2026-12-07T15:30:00+09:00")

    def test_legacy_quote_without_observed_at_is_inferred_from_label(self):
        _, d = load_fixture()
        d["meta"]["baseDate"] = "2026-12-07"
        d["quotes"] = {"049630": {"price": 5920, "date": "2026-12-10",
                                  "label": "12/10(목) 12:13 장중", "source": "intraday"}}
        d["intraday"] = {"asOf": "", "date": "", "label": "", "rows": []}
        u.rebuild_quotes_detail(d)
        q = d["quotes"]["049630"]
        self.assertEqual(q["observed_at"], "2026-12-10T12:13:00+09:00")
        self.assertEqual(q["intraday_observed_at"], "2026-12-10T12:13:00+09:00")


class OutOfOrderRetryTest(unittest.TestCase):
    """② 역순 재시도 응답 — 더 오래된 observed_at 은 최신값을 덮지 못한다"""

    def _after_1213(self, d):
        d["meta"]["baseDate"] = "2026-12-07"
        d["quotes"] = {}
        set_intraday(d, "2026-12-10 12:13", "2026-12-10", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 19470, "state": "정상 범위"}
        ])
        u.rebuild_quotes_detail(d)
        self.assertEqual(d["quotes"]["024110"]["price"], 19470)
        return d

    def test_older_retry_after_newer_is_ignored(self):
        _, d = load_fixture()
        self._after_1213(d)
        # 09:37 응답이 12:13 응답보다 늦게 도착(역순)
        set_intraday(d, "2026-12-10 09:37", "2026-12-10", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 19390, "state": "정상 범위"}
        ])
        detail = u.rebuild_quotes_detail(d)
        self.assertEqual(detail["changed"], 0)
        self.assertGreaterEqual(detail["stale_ignored"], 1)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 19470)
        self.assertEqual(q["observed_at"], "2026-12-10T12:13:00+09:00")
        self.assertEqual(q["intraday_price"], 19470)
        self.assertEqual(q["intraday_observed_at"], "2026-12-10T12:13:00+09:00")

    def test_same_timestamp_retry_is_idempotent(self):
        _, d = load_fixture()
        self._after_1213(d)
        detail = u.rebuild_quotes_detail(d)
        self.assertEqual(detail["changed"], 0)
        self.assertEqual(detail["stale_ignored"], 0)

    def test_replaying_old_base_date_cannot_override_newer_intraday(self):
        _, d = load_fixture()
        self._after_1213(d)
        # 12/07 종가(관측 12/07 15:30)를 다시 계산해도 12/10 장중가가 대표 최신가로 남는다
        d["intraday"] = {"asOf": "", "date": "", "label": "", "rows": []}
        u.rebuild_quotes_detail(d)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 19470)
        self.assertEqual(q["source"], "intraday")
        self.assertEqual(q["close_price"], 18990)


class CloseTransitionTest(unittest.TestCase):
    """④ 장 마감 전후 전환 — 장중 → 확정 종가 → 다음 날 장중"""

    def _base(self):
        _, d = load_fixture()
        d["meta"]["baseDate"] = "2026-12-09"
        d["meta"]["baseDateLabel"] = "12/9(수) 종가 기준"
        p = pick_of(d, "B", "024110")
        self.assertIsNotNone(p)
        p["close"] = 18000
        p["target"] = 19800
        p["stop"] = 16740
        p["stop7"] = 16740
        d["quotes"] = {}
        d["intraday"] = {"asOf": "", "date": "", "label": "", "rows": []}
        u.rebuild_quotes_detail(d)
        self.assertEqual(d["quotes"]["024110"]["price"], 18000)
        self.assertEqual(d["quotes"]["024110"]["source"], "picks")
        return d

    def test_intraday_then_close_then_next_day_intraday(self):
        d = self._base()
        # 1) 12/10 장 시작 직후 장중 현재가 — 전일 확정 종가(12/9 15:30)보다 늦다
        set_intraday(d, "2026-12-10 09:35", "2026-12-10", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 18500, "state": "정상 범위"}
        ])
        u.rebuild_quotes_detail(d)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 18500)
        self.assertEqual(q["source"], "intraday")
        self.assertEqual(q["close_price"], 18000)
        self.assertEqual(u._manifest_session(d)[0], "intraday")

        # 2) 같은 날 14:38 장중 갱신
        set_intraday(d, "2026-12-10 14:38", "2026-12-10", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 18550, "state": "정상 범위"}
        ])
        u.rebuild_quotes_detail(d)
        self.assertEqual(d["quotes"]["024110"]["price"], 18550)

        # 3) 12/10 종가 확정(관측 15:30) — 같은 날 14:38 장중가보다 늦어 대표가 확정 종가로 전환
        d["meta"]["baseDate"] = "2026-12-10"
        d["meta"]["baseDateLabel"] = "12/10(목) 종가 기준"
        p = pick_of(d, "B", "024110")
        p["close"] = 18600
        p["target"] = 20460
        p["stop7"] = 17298
        p["stop"] = 17670
        u.rebuild_quotes_detail(d)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 18600)
        self.assertEqual(q["source"], "picks")
        self.assertEqual(q["session"], "close")
        self.assertEqual(q["observed_at"], "2026-12-10T15:30:00+09:00")
        self.assertEqual(q["close_price"], 18600)
        self.assertEqual(q["intraday_price"], 18550)  # 장중가는 별도 보존
        self.assertEqual(u._manifest_session(d)[0], "close")

        # 4) 다음 날(12/11) 09:35 장중 — 전날 확정 종가보다 늦어 다시 장중가가 대표
        set_intraday(d, "2026-12-11 09:35", "2026-12-11", [
            {"code": "024110", "name": "기업은행", "track": "B", "price": 18700, "state": "정상 범위"}
        ])
        u.rebuild_quotes_detail(d)
        q = d["quotes"]["024110"]
        self.assertEqual(q["price"], 18700)
        self.assertEqual(q["source"], "intraday")
        self.assertEqual(q["close_price"], 18600)
        self.assertEqual(q["close_date"], "2026-12-10")
        self.assertEqual(u._manifest_session(d)[0], "intraday")


class ValidationPublishTest(unittest.TestCase):
    """③ 부분 실패/검증 실패 시 직전 정상본 유지 + manifest 상태"""

    def _valid_snapshot(self):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        return d

    def test_valid_snapshot_passes(self):
        d = self._valid_snapshot()
        errs = u.validate_snapshot(d, now=u.parse_kst("2099-06-01T12:00:00+09:00"))
        self.assertEqual(errs, [])

    def test_validation_catches_missing_fields_duplicates_counts_and_timestamps(self):
        now = u.parse_kst("2099-06-01T12:00:00+09:00")

        d = self._valid_snapshot()
        del d["tracks"]["A"]["picks"][0]["close"]
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("필수 필드 누락" in e for e in errs), errs)

        d = self._valid_snapshot()
        d["tracks"]["A"]["picks"][1]["code"] = d["tracks"]["A"]["picks"][0]["code"]
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("코드 중복" in e for e in errs), errs)

        d = self._valid_snapshot()
        extra = copy.deepcopy(d["tracks"]["A"]["picks"][0])
        extra["rank"] = 6
        extra["code"] = "999999"
        d["tracks"]["A"]["picks"].append(extra)
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("개수 6 > 5" in e for e in errs), errs)

        d = self._valid_snapshot()
        first_code = next(iter(d["quotes"]))
        d["quotes"][first_code]["observed_at"] = "2199-01-01T00:00:00+09:00"
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("미래 시각" in e for e in errs), errs)

        d = self._valid_snapshot()
        q = d["quotes"]["024110"]
        q["source"] = "picks"  # 12/10 12:13 장중가보다 이른 12/07 15:30 종가를 대표라고 주장 → 불일치
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("대표 시세 불일치" in e for e in errs), errs)

        d = self._valid_snapshot()
        d["quotes"].pop("024110")
        d["quotes"]["024110"] = {"price": 0, "date": "2026-12-10"}
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("price 오류" in e for e in errs), errs)

    def test_cli_validation_failure_keeps_previous_good_files(self):
        with tempfile.TemporaryDirectory() as td:
            data_path = os.path.join(td, "data.js")
            shutil.copyfile(os.path.join(REPO, "data.js"), data_path)
            # 1) 정상 실행 — 직전 정상본 생성
            good_payload = os.path.join(td, "payload_good.json")
            with open(good_payload, "w", encoding="utf-8") as f:
                json.dump({}, f)
            r1 = subprocess.run(
                [sys.executable, os.path.join(TOOLS, "update_data.py"), good_payload,
                 "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                text=True, capture_output=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            paths = [data_path, os.path.join(td, "data.json"), os.path.join(td, "manifest.json")]
            before = {p: sha256_of(p) for p in paths}
            self.assertTrue(all(os.path.exists(p) for p in paths))
            man = read_json(paths[2])
            self.assertEqual(man["schemaVersion"], 2)
            self.assertEqual(man["tradeDate"], "2026-12-07")
            self.assertIn("name", man)  # PWA manifest 필드 보존

            # 2) 스냅샷 검증 실패 payload — picks 코드 중복
            _, d = load_fixture()
            p1 = copy.deepcopy(d["tracks"]["A"]["picks"][0])
            p2 = copy.deepcopy(d["tracks"]["A"]["picks"][1])
            p2["code"] = p1["code"]
            bad_payload = os.path.join(td, "payload_bad.json")
            with open(bad_payload, "w", encoding="utf-8") as f:
                json.dump({"tracks": {"A": {"picks": [p1, p2]}}}, f, ensure_ascii=False)
            r2 = subprocess.run(
                [sys.executable, os.path.join(TOOLS, "update_data.py"), bad_payload,
                 "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                text=True, capture_output=True)
            self.assertEqual(r2.returncode, 3, r2.stdout + r2.stderr)
            self.assertIn("직전 정상본 유지", r2.stdout)
            after = {p: sha256_of(p) for p in paths}
            self.assertEqual(before, after, "검증 실패 시 기존 정상본이 바뀌면 안 됩니다")

            # 3) payload 형식 오류(장중 현재가 누락) — 코드 2, 기존 본 유지
            bad2 = os.path.join(td, "payload_bad2.json")
            with open(bad2, "w", encoding="utf-8") as f:
                json.dump({"intraday": {"asOf": "2026-12-10 12:13", "date": "2026-12-10",
                                        "rows": [{"code": "024110", "name": "기업은행"}]}}, f)
            r3 = subprocess.run(
                [sys.executable, os.path.join(TOOLS, "update_data.py"), bad2,
                 "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                text=True, capture_output=True)
            self.assertEqual(r3.returncode, 2, r3.stdout + r3.stderr)
            after3 = {p: sha256_of(p) for p in paths}
            self.assertEqual(before, after3)
            # 임시 파일이 남지 않는다
            leftovers = [f for f in os.listdir(td) if ".tmp-" in f]
            self.assertEqual(leftovers, [])

    def test_partial_failure_is_published_with_partial_manifest(self):
        d = self._valid_snapshot()
        now = u.parse_kst("2026-12-10T12:30:00+09:00")
        warnings = ["차트 미해결 1건 — 직전 차트 값 유지", "v4 지표 계산 실패: TimeoutError — 직전 값 유지"]
        comps = {"charts": {"ok": False, "failed": 1}, "v4": {"ok": False}}
        man = u.build_manifest(d, now=now, warnings=warnings, components=comps)
        self.assertTrue(man["partial"])
        self.assertFalse(man["stale"])
        self.assertEqual(man["status"], "partial")
        self.assertEqual(len(man["warnings"]), 2)
        with tempfile.TemporaryDirectory() as td:
            data_path = os.path.join(td, "data.js")
            header, _ = load_fixture()
            with open(data_path, "w", encoding="utf-8") as f:
                f.write(header + "{}\n")
            u.publish_snapshot(d, data_path, header, man, now=u.parse_kst("2099-06-01T12:00:00+09:00"))
            doc = read_json(os.path.join(td, "manifest.json"))
            self.assertEqual(doc["status"], "partial")
            self.assertTrue(doc["partial"])
            self.assertEqual(doc["warnings"], warnings)
            self.assertEqual(doc["components"]["charts"]["failed"], 1)
            self.assertEqual(doc["name"], "KRX 스윙 퀀트 대시보드")
            rebuilt = read_json(os.path.join(td, "data.json"))
            self.assertEqual(rebuilt["manifest"]["status"], "partial")
            self.assertEqual([f for f in os.listdir(td) if ".tmp-" in f], [])

    def test_stale_status_by_business_days(self):
        d = self._valid_snapshot()
        # 최신 관측: 2026-12-10 12:13 (목) → 같은 날은 정상
        man_ok = u.build_manifest(d, now=u.parse_kst("2026-12-10T13:00:00+09:00"))
        self.assertFalse(man_ok["stale"])
        self.assertEqual(man_ok["status"], "ok")
        # 토요일(12-12): 금요일(12-11) 1영업일 지났지만 기준(2영업일) 미만 → 아직 지연 아님
        man_sat = u.build_manifest(d, now=u.parse_kst("2026-12-12T10:00:00+09:00"))
        self.assertFalse(man_sat["stale"])
        # 월요일(12-14): 금요일·월요일 2영업일 경과 → 지연
        man_mon = u.build_manifest(d, now=u.parse_kst("2026-12-14T10:00:00+09:00"))
        self.assertTrue(man_mon["stale"])
        self.assertEqual(man_mon["status"], "stale")
        self.assertEqual(man_mon["staleBusinessDays"], 2)
        # 12-20(일): 훨씬 오래 지연
        man_far = u.build_manifest(d, now=u.parse_kst("2026-12-20T13:00:00+09:00"))
        self.assertTrue(man_far["stale"])
        self.assertGreaterEqual(man_far["staleBusinessDays"], 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
