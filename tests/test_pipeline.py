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
            self.assertEqual(man["schemaVersion"], 3)
            self.assertEqual(man["tradeDate"], "2026-12-07")
            self.assertIn("name", man)  # PWA manifest 필드 보존
            # 공통 snapshot_id · run_id 가 세 파일에 모두 들어간다
            self.assertTrue(man.get("snapshot_id"))
            self.assertGreaterEqual(man.get("run_id"), 1)
            self.assertEqual(u.check_snapshot_set(data_path), [])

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


class SnapshotSetAtomicityTest(unittest.TestCase):
    """⑤ 스냅샷 세트 공통 ID · 교체 중단 복원 · run_id 방어 · 커버리지/종목별 오류"""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.data_path = os.path.join(self.td, "data.js")
        _, d = load_fixture()
        header, _ = load_fixture()
        self.header = header
        with open(self.data_path, "w", encoding="utf-8") as f:
            f.write(header + json.dumps(d, ensure_ascii=False, indent=2) + ";\n")
        self.paths = [self.data_path, os.path.join(self.td, "data.json"), os.path.join(self.td, "manifest.json")]

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _snapshot(self, run_id=None, snapshot_id=None, mutate=None):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        if mutate:
            mutate(d)
        now = u.parse_kst("2099-06-01T12:00:00+09:00")
        man = u.build_manifest(d, now=now, run_id=run_id, snapshot_id=snapshot_id)
        return d, man, now

    def _publish(self, run_id=None, snapshot_id=None, mutate=None):
        d, man, now = self._snapshot(run_id=run_id, snapshot_id=snapshot_id, mutate=mutate)
        return u.publish_snapshot(d, self.data_path, self.header, man, now=now)

    def test_common_snapshot_id_and_run_id_across_three_files(self):
        self._publish(run_id=7, snapshot_id="20261220T140000-r7-abc123")
        _, djs = u.load_data(self.data_path)
        djson = read_json(self.paths[1])
        man = read_json(self.paths[2])
        self.assertEqual(djs["snapshot_id"], "20261220T140000-r7-abc123")
        self.assertEqual(djs["run_id"], 7)
        self.assertEqual(djs["manifest"]["snapshot_id"], "20261220T140000-r7-abc123")
        self.assertEqual(djson["snapshot_id"], "20261220T140000-r7-abc123")
        self.assertEqual(djson["run_id"], 7)
        self.assertEqual(man["snapshot_id"], "20261220T140000-r7-abc123")
        self.assertEqual(man["run_id"], 7)
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        self.assertIn("snapshot_id", man)
        self.assertIn("coverage", man)
        self.assertEqual(man["coverage"]["overall"], 100.0)
        self.assertEqual(man["symbolErrors"], [])

    def test_interrupted_replace_restores_previous_good_set(self):
        self._publish(run_id=3, snapshot_id="snap-good-3")
        before = {p: sha256_of(p) for p in self.paths}
        d, man, now = self._snapshot(run_id=4, snapshot_id="snap-new-4",
                                     mutate=lambda x: x["market"].__setitem__("oneLiner", "새 스냅샷"))
        orig = u.os.replace
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:        # data.json 교체 뒤 manifest.json 교체 시점에 중단
                raise OSError("디스크 중단 시뮬레이션")
            return orig(src, dst)

        u.os.replace = flaky
        try:
            with self.assertRaises(u.SnapshotError) as cm:
                u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        finally:
            u.os.replace = orig
        self.assertIn("직전 정상본 복원", str(cm.exception))
        after = {p: sha256_of(p) for p in self.paths}
        self.assertEqual(before, after, "교체 중단 시 세 파일 모두 직전 정상본이어야 합니다")
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        self.assertEqual([f for f in os.listdir(self.td) if ".tmp-" in f], [])

    def test_interrupted_before_any_replace_keeps_previous_good_set(self):
        self._publish(run_id=3, snapshot_id="snap-good-3")
        before = {p: sha256_of(p) for p in self.paths}
        d, man, now = self._snapshot(run_id=4, snapshot_id="snap-new-4")
        orig = u._atomic_tmp
        calls = {"n": 0}

        def flaky_tmp(path, text):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("임시 파일 쓰기 중단")
            return orig(path, text)

        u._atomic_tmp = flaky_tmp
        try:
            with self.assertRaises(u.SnapshotError):
                u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        finally:
            u._atomic_tmp = orig
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        self.assertEqual([f for f in os.listdir(self.td) if ".tmp-" in f], [])

    def test_older_run_cannot_overwrite_newer_snapshot(self):
        self._publish(run_id=5, snapshot_id="snap-5-newest")
        before = {p: sha256_of(p) for p in self.paths}
        # 늦게 끝난 이전 run(4) — 이미 run 5 가 공개돼 있으므로 덮어쓰지 못한다
        d, man, now = self._snapshot(run_id=4, snapshot_id="snap-4-late")
        with self.assertRaises(u.StaleRunError) as cm:
            u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        self.assertIn("run_id 5", str(cm.exception))
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        self.assertEqual(read_json(self.paths[2])["run_id"], 5)
        # 같은 run_id 인데 다른 snapshot_id 인 경우도 덮어쓰지 않는다
        d, man, now = self._snapshot(run_id=5, snapshot_id="snap-5-other")
        with self.assertRaises(u.StaleRunError):
            u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        # 더 새로운 run(6)은 정상 공개
        self._publish(run_id=6, snapshot_id="snap-6")
        self.assertEqual(read_json(self.paths[2])["run_id"], 6)

    def test_allocate_run_is_monotonic_and_unique(self):
        base = u._read_published_ids(self.td)[0]
        ids = [u.allocate_run(self.data_path, now=u.parse_kst("2099-06-01T12:00:00+09:00")) for _ in range(3)]
        self.assertEqual([r for r, _ in ids], [base + 1, base + 2, base + 3])
        self.assertEqual(len({s for _, s in ids}), 3)

    def test_concurrent_rebuilds_use_distinct_run_ids_and_newest_wins(self):
        payloads = []
        for tag in ("runA", "runB"):
            p = os.path.join(self.td, f"payload_{tag}.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"market": {"oneLiner": tag}}, f, ensure_ascii=False)
            payloads.append((tag, p))
        cmd = [sys.executable, os.path.join(TOOLS, "update_data.py")]
        procs = [subprocess.Popen(cmd + [p, "--no-push", "--no-charts", "--no-v4", "--data", self.data_path],
                                  text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _, p in payloads]
        outs = [pr.communicate(timeout=60) for pr in procs]
        codes = [pr.returncode for pr in procs]
        run_ids = []
        for (out, err), code in zip(outs, codes):
            self.assertIn(code, (0, 4), out + err)
            m = __import__("re").search(r"run_id (\d+)", out)
            if m:
                run_ids.append(int(m.group(1)))
        self.assertIn(0, codes)
        self.assertEqual(len(set(run_ids)), 2, f"병렬 실행의 run_id 가 고유해야 합니다: {run_ids}")
        # 세 파일의 공통 ID 가 일치하고 최종 run_id 는 발급된 최대값
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        man = read_json(self.paths[2])
        _, djs = u.load_data(self.data_path)
        djson = read_json(self.paths[1])
        self.assertEqual(man["run_id"], max(run_ids))
        self.assertEqual(djs["run_id"], max(run_ids))
        self.assertEqual(djson["run_id"], max(run_ids))
        self.assertEqual(djs["snapshot_id"], man["snapshot_id"])
        self.assertEqual(djson["snapshot_id"], man["snapshot_id"])
        self.assertEqual(djs["meta"]["baseDate"], "2026-12-07")

    def test_check_snapshot_set_detects_mismatch(self):
        self._publish(run_id=20, snapshot_id="snap-20-good")
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        man = read_json(self.paths[2])
        man["snapshot_id"] = "snap-99-other"
        with open(self.paths[2], "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False)
        errs = u.check_snapshot_set(self.data_path)
        self.assertTrue(any("snapshot_id 불일치" in e for e in errs), errs)
        # data.json run_id 만 달라도 잡는다
        man["snapshot_id"] = "snap-20-good"
        with open(self.paths[2], "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False)
        dj = read_json(self.paths[1])
        dj["run_id"] = 99
        with open(self.paths[1], "w", encoding="utf-8") as f:
            json.dump(dj, f, ensure_ascii=False)
        errs = u.check_snapshot_set(self.data_path)
        self.assertTrue(any("run_id 불일치" in e for e in errs), errs)

    def test_validate_snapshot_rejects_embedded_snapshot_mismatch(self):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        d["snapshot_id"] = "snap-a"
        d["run_id"] = 3
        d["manifest"] = {"snapshot_id": "snap-b", "run_id": 3}
        errs = u.validate_snapshot(d, now=u.parse_kst("2026-12-20T14:00:00+09:00"))
        self.assertTrue(any("snapshot_id 불일치" in e for e in errs), errs)
        d["manifest"]["snapshot_id"] = "snap-a"
        d["manifest"]["run_id"] = 4
        errs = u.validate_snapshot(d, now=u.parse_kst("2026-12-20T14:00:00+09:00"))
        self.assertTrue(any("run_id 불일치" in e for e in errs), errs)

    def test_partial_symbol_missing_keeps_pick_and_records_coverage_and_error(self):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        # 1) 한 종목 차트 누락 — 종목은 남고 커버리지에서만 차트 누락으로 잡힌다
        p = d["tracks"]["A"]["picks"][0]
        code_a = p["code"]
        p.pop("chart", None)
        # 2) 다른 종목 시세 누락 — 종목·인트라데이·다른 시세는 그대로, 0원 항목을 만들지 않는다
        p2 = d["tracks"]["A"]["picks"][1]
        code_b = p2["code"]
        d["quotes"].pop(code_b, None)
        cov = u.build_coverage(d)
        self.assertEqual(cov["total"], 9)
        self.assertEqual(cov["charts"]["missing"], 1)
        self.assertEqual(cov["quotes"]["missing"], 1)
        self.assertLess(cov["overall"], 100.0)
        self.assertEqual(cov["missingQuotes"][0]["code"], code_b)
        self.assertIn("stage", cov["missingQuotes"][0])
        self.assertNotIn(code_b, d["quotes"])
        self.assertIsNotNone(pick_of(d, "A", code_a), "차트 누락 종목이 삭제되면 안 됩니다")
        self.assertIsNotNone(pick_of(d, "A", code_b), "시세 누락 종목이 삭제되면 안 됩니다")
        self.assertTrue(all(q.get("price") != 0 for q in d["quotes"].values()))
        # manifest 에는 커버리지와 종목별 오류가 분리 기록되고 partial 로 공개된다
        now = u.parse_kst("2026-12-10T12:30:00+09:00")
        d["meta"]["updatedAt"] = "2026-12-10T12:00:00+09:00"
        man = u.build_manifest(d, now=now, warnings=["차트 미해결 1건 — 직전 차트 값 유지"],
                               coverage=cov, symbol_errors=[{"code": code_a, "stage": "chart", "error": "테스트"}] + cov["missingQuotes"])
        self.assertTrue(man["partial"])
        self.assertEqual(man["coverage"]["charts"]["missing"], 1)
        self.assertEqual(len(man["symbolErrors"]), 2)
        self.assertEqual(man["symbolErrors"][1]["stage"], "quotes")
        u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        saved = read_json(self.paths[2])
        self.assertEqual(saved["coverage"]["quotes"]["missing"], 1)
        self.assertEqual(len(saved["symbolErrors"]), 2)
        self.assertEqual(saved["status"], "partial")
        # 종목 수는 그대로(삭제 아님) — data.js
        _, djs = u.load_data(self.data_path)
        self.assertEqual(len(djs["tracks"]["A"]["picks"]), 5)

    def test_zero_price_is_rejected_not_treated_as_missing_zero(self):
        with self.assertRaises(u.PayloadError):
            u.validate({"intraday": {"asOf": "2026-12-10 12:13", "date": "2026-12-10",
                                     "rows": [{"code": "024110", "name": "기업은행", "price": 0}]}})
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        first = next(iter(d["quotes"]))
        d["quotes"][first]["price"] = 0
        errs = u.validate_snapshot(d, now=u.parse_kst("2026-12-20T14:00:00+09:00"))
        self.assertTrue(any("price 오류" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
