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
from datetime import datetime, timedelta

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


def synthetic_watched_pick(i):
    """SummaryTwoAxesTest 합성 관측 종목 — 실제 data.js 종목·분류 결과에 의존하지 않는 최소 필드."""
    return {
        "rank": i,
        "name": f"합성종목{i}",
        "code": f"{900000 + i:06d}",
        "market": "KOSPI",
        "close": 10000 + i * 100,
        "atr": 3.0,
        "eligibility": {"status": "통과", "excluded": False, "reasons": [], "missing": []},
        "eligibilityBlocked": False,
        "entryBlocked": False,
        "heatBlocked": False,
        "pullbackEntry": {"mode": "즉시·분할 가능", "overheated": False},
    }


def load_watched_fixture():
    """지수 게이트 '상회(진입 허용)' · Track B 관측 5종목 · 검증 전용(rejected) 상태를 합성한 픽스처.

    실제 data.js/data.json 의 KOSPI 20SMA 방향·관측 종목 수(관망이면 0개)에 기대지 않는다.
    """
    _, d = load_fixture()
    allow = {"above20Sma": True, "status": "진입 허용"}
    d.setdefault("market", {})
    d["market"]["kospiRegime"] = dict(d["market"].get("kospiRegime") or {}, **allow)
    b = d.setdefault("tracks", {}).setdefault("B", {})
    b["gate"] = dict(b.get("gate") or {}, **allow)
    b["entryBlocked"] = False
    b["picksExposed"] = True
    b["picks"] = [synthetic_watched_pick(i) for i in range(1, 6)]
    d.setdefault("verification", {})["status"] = "rejected"
    return d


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
        # 픽 로딩 순서와 무관하게 고정 종목(024110 · 종가 18990)으로 시세 전환을 검증한다
        p = d["tracks"]["B"]["picks"][0]
        p["code"] = "024110"
        p["close"] = 18990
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
        # 아침 갭 로그의 관측 시각도 시나리오 기준일로 맞춘다(픽스처의 오늘 날짜 12/24 가 세션 판정을 덮지 않게)
        if isinstance(d.get("morning"), dict):
            d["morning"]["lastRun"] = "2026-12-09 08:52"
            d["morning"]["date"] = "2026-12-09"
        # 현재 기준일 픽과 무관하게 B 1번 픽을 고정 종목(024110)으로 사용한다
        p = d["tracks"]["B"]["picks"][0]
        p["code"] = "024110"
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
        # 2026-12-25: 오래된 intraday quotes(12/01~12/10) 정리 뒤에는 픽스처에 그 종목이 없다 — 시험용으로 직접 만든다
        _code = next(iter(d["quotes"]))
        q = d["quotes"][_code]
        q["intraday_observed_at"] = "2026-12-10T12:13:00+09:00"
        q["close_observed_at"] = "2026-12-07T15:30:00+09:00"
        q["source"] = "picks"  # 12/10 12:13 장중가보다 이른 12/07 15:30 종가를 대표라고 주장 → 불일치
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("대표 시세 불일치" in e for e in errs), errs)

        d = self._valid_snapshot()
        _code = next(iter(d["quotes"]))
        d["quotes"].pop(_code)
        d["quotes"][_code] = {"price": 0, "date": "2026-12-10"}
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
            _, cur_fixture = load_fixture()
            self.assertEqual(man["schemaVersion"], 4)
            self.assertEqual(man["tradeDate"], cur_fixture["meta"]["baseDate"])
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
        # 기준일과 무관하게 최신 관측을 2026-12-10 12:13(목) 장중으로 고정한다
        d["meta"]["baseDate"] = "2026-12-07"
        d["meta"].pop("closeObservedAt", None)
        d["quotes"] = {}
        d["morning"] = {"status": "pending", "lastRun": None, "checks": []}
        d["intraday"] = {"asOf": "2026-12-10 12:13", "date": "2026-12-10", "rows": []}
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
        # 현재 공개본의 run_id 에서 출발(고정 숫자를 쓰면 실제 스냅샷이 올라갈수록 충돌)
        self.base_run = u._read_published_ids(self.td)[0]
        self.b1 = self.base_run + 1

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
        r7 = self.b1
        self._publish(run_id=r7, snapshot_id=f"20261220T140000-r{r7}-abc123")
        _, djs = u.load_data(self.data_path)
        djson = read_json(self.paths[1])
        man = read_json(self.paths[2])
        self.assertEqual(djs["snapshot_id"], f"20261220T140000-r{r7}-abc123")
        self.assertEqual(djs["run_id"], r7)
        self.assertEqual(djs["manifest"]["snapshot_id"], f"20261220T140000-r{r7}-abc123")
        self.assertEqual(djson["snapshot_id"], f"20261220T140000-r{r7}-abc123")
        self.assertEqual(djson["run_id"], r7)
        self.assertEqual(man["snapshot_id"], f"20261220T140000-r{r7}-abc123")
        self.assertEqual(man["run_id"], r7)
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        self.assertIn("snapshot_id", man)
        self.assertIn("coverage", man)
        self.assertEqual(man["coverage"]["overall"], 100.0)
        self.assertEqual(man["symbolErrors"], [])

    def test_interrupted_replace_restores_previous_good_set(self):
        r1 = self.b1
        self._publish(run_id=r1, snapshot_id="snap-good-1")
        before = {p: sha256_of(p) for p in self.paths}
        d, man, now = self._snapshot(run_id=r1 + 1, snapshot_id="snap-new-2",
                                     mutate=lambda x: x["market"].__setitem__("oneLiner", "새 스냅샷"))
        orig = u.os.replace
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            # 스테이징(4회) + 포인터(1회) 뒤, 루트 파일 교체 두 번째(manifest.json) 시점에 중단
            if calls["n"] == 4 + 1 + 2:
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
        # 활성 포인터도 직전 스냅샷으로 되돌아갔다
        act = u._read_active(self.td)
        self.assertEqual(act["snapshot_id"], "snap-good-1")
        # 복구할 것이 없다(일관된 상태)
        self.assertFalse(u.recover_snapshot(self.data_path)["recovered"])

    def test_interrupted_before_any_replace_keeps_previous_good_set(self):
        self._publish(run_id=self.b1, snapshot_id="snap-good-1")
        before = {p: sha256_of(p) for p in self.paths}
        d, man, now = self._snapshot(run_id=self.b1 + 1, snapshot_id="snap-new-2")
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
        r5 = self.b1 + 2
        self._publish(run_id=r5, snapshot_id="snap-5-newest")
        before = {p: sha256_of(p) for p in self.paths}
        # 늦게 끝난 이전 run(r5-1) — 이미 r5 가 공개돼 있으므로 덮어쓰지 못한다
        d, man, now = self._snapshot(run_id=r5 - 1, snapshot_id="snap-4-late")
        with self.assertRaises(u.StaleRunError) as cm:
            u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        self.assertIn(f"run_id {r5}", str(cm.exception))
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        self.assertEqual(read_json(self.paths[2])["run_id"], r5)
        # 같은 run_id 인데 다른 snapshot_id 인 경우도 덮어쓰지 않는다
        d, man, now = self._snapshot(run_id=r5, snapshot_id="snap-5-other")
        with self.assertRaises(u.StaleRunError):
            u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        # 더 새로운 run(r5+1)은 정상 공개
        self._publish(run_id=r5 + 1, snapshot_id="snap-6")
        self.assertEqual(read_json(self.paths[2])["run_id"], r5 + 1)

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
        _, cur_fixture = load_fixture()
        self.assertEqual(djs["meta"]["baseDate"], cur_fixture["meta"]["baseDate"])

    def test_check_snapshot_set_detects_mismatch(self):
        self._publish(run_id=self.b1, snapshot_id="snap-20-good")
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
        dj["run_id"] = self.b1 + 99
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
        #    (A·B 양쪽에 겹치는 종목을 지우면 누락 2건이 되므로 A 전용 종목을 고른다)
        b_codes = {str(p.get("code")) for p in d["tracks"]["B"]["picks"]}
        p2 = next(p for p in d["tracks"]["A"]["picks"] if str(p.get("code")) not in b_codes)
        code_b = p2["code"]
        d["quotes"].pop(code_b, None)
        cov = u.build_coverage(d)
        _, fx = load_fixture()
        fx_total = sum(len((((fx.get("tracks") or {}).get(t) or {}).get("picks")) or []) for t in ("A", "B"))
        self.assertEqual(cov["total"], fx_total)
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
        base = d["meta"]["baseDate"]
        now = u.parse_kst(base + "T16:00:00+09:00")
        d["meta"]["updatedAt"] = base + "T15:40:00+09:00"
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


# ------------------------------------------------------------------
# ⑥ 동점 보조 정렬 고정 · 고점 2개 분리 (work/bt/sim_portfolio.py v2)
# ------------------------------------------------------------------
WS = os.path.dirname(os.path.dirname(REPO))
BT = os.path.join(WS, "work", "bt")
if BT not in sys.path:
    sys.path.insert(0, BT)
import numpy as np  # noqa: E402
import sim_portfolio as S  # noqa: E402


def _synth_market(closes0, codes=None, tvs=None, scores=None, D=26):
    """3종목 합성 시장: 0번 종목만 5일 저장 신호(M), 6일 시초가 100 진입 후 closes0 경로."""
    closes0 = list(closes0)
    D = len(closes0)
    C = np.full((3, D), 100.0, dtype=np.float32)
    C[0, :] = np.asarray(closes0, dtype=np.float32)
    O, H, L = C.copy(), C.copy(), C.copy()
    TV20 = np.full((3, D), 5e9, dtype=np.float32)
    score = np.zeros((3, D), dtype=np.float32)
    score[0, 5] = 3.0
    shares = np.full(3, 2e9, dtype=np.float32)
    z = dict(O=O, H=H, L=L, C=C, TV20=TV20, score=score, shares=shares,
             codes=np.array(codes or ["000001", "000002", "000003"]),
             names=np.array(["가", "나", "다"]), markets=np.array(["KOSPI"] * 3),
             dates=np.array([f"202601{1 + i:02d}" for i in range(D)]))
    M = np.zeros((3, D), dtype=bool)
    M[0, 5] = True
    return z, M


class TieBreakRuleTest(unittest.TestCase):
    """동점 시 4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑, 결측은 항상 뒤."""

    def test_sort_key_order(self):
        def c(sc, tv, code):
            return (sc, 0, 100.0, 0.0, 1.0, 100.0, tv, code)
        cands = [
            c(2.0, float("nan"), "000001"),   # 점수 동률, 거래대금 결측 → 그룹 맨 뒤
            c(2.0, 500.0, "000009"),
            c(2.0, 500.0, "000002"),          # 점수·거래대금 동률 → 코드 오름차순이 앞
            c(3.0, 10.0, "000099"),           # 점수가 높으면 거래대금이 작아도 먼저
            c(float("nan"), 9999.0, "000000"),  # 점수 결측 → 전체 맨 뒤
            c(2.0, 100.0, "000000"),
        ]
        got = [x[7] for x in sorted(cands, key=S._cand_sort_key_v2)]
        self.assertEqual(got, ["000099", "000002", "000009", "000000", "000001", "000000"])

    def test_portfolio_picks_higher_turnover_on_score_tie(self):
        # 같은 점수 3.0: 인덱스 0(000001)이 거래대금 더 큼 → v2 는 000001, 기존 인덱스 큰 순은 000002
        path = [100.0] * 26
        z, M = _synth_market(path, codes=["000001", "000002", "000003"])
        # 두 종목 모두 신호가 나도록 M 확장 → 0번은 거래대금 90억, 1번은 20억
        self.assertTrue(M[0, 5])
        M[1, 5] = True
        z["TV20"][0, 5] = 9e9
        z["TV20"][1, 5] = 2e9
        z["score"][1, 5] = 3.0
        kw = dict(hold=8, stop=0.5, t0=0, t1=25, max_pos=1, base_frac=0.5, cash_floor=0.0,
                  use_breaker=False)
        r_v2 = S.run_portfolio(z, M, tie_mode="v2", **kw)
        r_legacy = S.run_portfolio(z, M, tie_mode="legacy", **kw)
        self.assertEqual([t["code"] for t in r_v2["_trades"]], ["000001"])
        self.assertEqual([t["code"] for t in r_legacy["_trades"]], ["000002"])

    def test_portfolio_picks_lower_code_on_score_and_turnover_tie(self):
        path = [100.0] * 26
        z, M = _synth_market(path, codes=["000009", "000003", "000005"])
        M[1, 5] = True
        z["score"][1, 5] = 3.0  # 점수 동률
        # TV20 동률(둘 다 5e9) → 종목코드 오름차순: 000003(1번)이 000009(0번)보다 먼저
        r = S.run_portfolio(z, M, hold=8, stop=0.5, t0=0, t1=25, max_pos=1, base_frac=0.5,
                            cash_floor=0.0, use_breaker=False, tie_mode="v2")
        self.assertEqual([t["code"] for t in r["_trades"]], ["000003"])


class SplitPeakTest(unittest.TestCase):
    """고점 2개 분리: 운영 고점(재개 시 리셋) vs 전역 고점(리셋 없음 · 2단계 -18% 최종 차단)."""

    PATH_A = [100.0] * 6 + [100.0] + [79.0] * 3 + [70.0] * 16       # 79에서 1단계, 70에서 멈춤
    PATH_B = [100.0] * 6 + [100.0] + [79.0] * 3 + [70.0] + [60.0] * 15  # 60에서 전역 -18% 이탈

    def _run(self, path, reset):
        z, M = _synth_market(path)
        return S.run_portfolio(z, M, hold=8, stop=0.5, t0=0, t1=25, max_pos=1, base_frac=0.5,
                               cash_floor=0.0, dd1=0.10, dd2=0.18, cooldown=2, use_breaker=True,
                               split_peaks=True, op_reset_stage1=reset, stage2_permanent=True,
                               tie_mode="v2")

    def test_stage1_resume_resets_operational_peak_only(self):
        r = self._run(self.PATH_A, reset=True)
        m = r["metrics"]
        self.assertEqual(m["stage1Triggers"], 1)
        self.assertEqual(m["stage2Triggers"], 0)
        self.assertEqual(m["opPeakResets"], 1)
        self.assertEqual(m["finalState"], 0)
        self.assertFalse(m["haltedAtEnd"])
        self.assertEqual(m["finalOperationalPeak"], 89.5)   # 재개 시점 자산으로 리셋
        self.assertEqual(m["finalGlobalPeak"], 100.0)      # 전역 고점은 리셋하지 않음
        res = [e for e in r["events"] if e["type"] == "stage1_resume"][0]
        self.assertTrue(res["peakReset"])
        self.assertEqual(res["globalPeak"], 100.0)

    def test_without_reset_operational_peak_deadlocks_into_repeated_halts(self):
        r = self._run(self.PATH_A, reset=False)
        m = r["metrics"]
        self.assertGreaterEqual(m["stage1Triggers"], 2)  # 재개 직후 같은 -15% 로 다시 발동
        self.assertEqual(m["opPeakResets"], 0)
        self.assertEqual(m["finalOperationalPeak"], 100.0)
        self.assertTrue(m["haltedAtEnd"])

    def test_global_peak_stage2_fires_even_after_operational_peak_reset(self):
        r = self._run(self.PATH_B, reset=True)
        m = r["metrics"]
        self.assertEqual(m["opPeakResets"], 1)
        self.assertEqual(m["stage1Triggers"], 1)
        self.assertEqual(m["stage2Triggers"], 1)
        self.assertEqual(m["finalState"], 2)
        self.assertTrue(m["haltedAtEnd"])
        self.assertEqual(m["finalGlobalPeak"], 100.0)
        ev = [e for e in r["events"] if e["type"] == "stage2_trigger"][0]
        self.assertLessEqual(ev["globalDdPct"], -18.0)


# ------------------------------------------------------------------
# ⑦ 규칙 상태 기계 · 전이 감사 (update_data.evaluate_risk_state)
# ------------------------------------------------------------------
class RiskStateMachineTest(unittest.TestCase):
    def _fixture(self):
        _, d = load_fixture()
        d.pop("riskState", None)
        d["meta"]["baseDate"] = "2026-12-07"
        # 시나리오(12-07~12-10) 이후의 관측 시각이 섞이면 '낡은 시세' 판정이 깨진다 — 픽스처 관측을 12-07 로 고정
        if isinstance(d.get("morning"), dict):
            d["morning"]["lastRun"] = "2026-12-07 08:52"
        d["intraday"] = {"asOf": "", "date": "", "label": "", "rows": []}
        for q in (d.get("quotes") or {}).values():
            if isinstance(q, dict):
                q["observed_at"] = "2026-12-07T15:30:00+09:00"
        return d

    def _set_fresh_obs(self, d, date_str):
        d["intraday"] = {"asOf": f"{date_str} 12:10", "date": date_str, "label": "장중", "status": "open",
                         "note": "테스트", "rows": []}
        for q in d.get("quotes", {}).values():
            if isinstance(q, dict):
                q["observed_at"] = f"{date_str}T12:10:00+09:00"

    def test_split_peaks_and_stale_quote_resume_block(self):
        d = self._fixture()
        now = u.parse_kst("2027-01-13T12:30:00+09:00")
        # 1) 초기화
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-10", "equity": 100.0}, now=now, snapshot_id="snap-t1")
        self.assertEqual(s["halt_state"], "normal")
        self.assertEqual(d["riskState"]["peak_equity"], 100.0)
        self.assertEqual(d["riskState"]["global_peak"], 100.0)
        # 본안: 20% 정상 비중(full)으로 시작 · Track B 단독 기준 · 냉각 10거래일
        self.assertEqual(d["riskState"]["frac_pct"], 20.0)
        self.assertEqual(d["riskState"]["frac_mode"], "full")
        self.assertEqual(d["riskState"]["model"], "split-peak-hysteresis-v3")
        self.assertEqual(d["riskState"]["rules"]["resumeCooldownDays"], 10)
        self.assertIn("Track B", d["riskState"]["appliesTo"])
        self.assertEqual(d["riskState"]["snapshot_id"], "snap-t1")
        # 2) 운영 고점 대비 -10.5% → 1단계 발동 (재개 가능일 = 10영업일 뒤 12-24)
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-10", "equity": 89.5}, now=now, snapshot_id="snap-t2")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage1")
        self.assertEqual(rs["resume_eligible_after"], "2026-12-24")
        # 3) 재개 예정일인데 시세가 12-10 에서 멈춰 있음(낡은 시세) → 재개·운영 고점 리셋 차단
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-24", "equity": 89.5}, now=now, snapshot_id="snap-t3")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage1")
        self.assertTrue(rs["resume_guard"]["blocked"])
        self.assertEqual(rs["resume_guard"]["reason"], "stale_quotes")
        self.assertEqual(rs["peak_equity"], 100.0)
        self.assertEqual(rs["peak_reset_count"], 0)
        self.assertTrue(any(t["type"] == "resume_blocked" for t in rs["transitions"]))
        # 4) 시세가 12-24 까지 신선해지면 재개: 운영 고점만 리셋, 전역 고점은 그대로
        self._set_fresh_obs(d, "2026-12-24")
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-24", "equity": 89.5}, now=now, snapshot_id="snap-t4")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "normal")
        self.assertEqual(rs["peak_equity"], 89.5)
        self.assertEqual(rs["global_peak"], 100.0)
        self.assertEqual(rs["peak_reset_count"], 1)
        self.assertEqual(rs["frac_pct"], 20.0)
        self.assertEqual(rs["frac_mode"], "full")
        self.assertFalse(rs["resume_guard"]["blocked"])
        # 5) 운영 고점 리셋 뒤에도 전역 고점 -18.1% 이면 2단계 최종 차단선이 걸린다 · 냉각 10거래일(2027-01-12: 12/25·12/31·1/1 휴장 제외)
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-24", "equity": 81.9}, now=now, snapshot_id="snap-t5")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertEqual(rs["global_peak"], 100.0)
        self.assertEqual(rs["resume_eligible_after"], "2027-01-12")
        # 6) 2단계: 원인 분류 없이 수동 재개 → 차단(halt_reason_missing)
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-28", "equity": 81.9, "manualResume": True},
                                  now=now, snapshot_id="snap-t6")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertTrue(rs["resume_guard"]["blocked"])
        self.assertEqual(rs["resume_guard"]["reason"], "halt_reason_missing")
        # 7) 원인이 분류돼도 냉각 10영업일 전에는 재개 불가(cooldown)
        s = u.evaluate_risk_state(d, {"asOf": "2026-12-28", "equity": 81.9, "manualResume": True,
                                      "reasonCategory": "시장 급락"}, now=now, snapshot_id="snap-t7")
        rs = d["riskState"]
        self.assertEqual(rs["halt_reason"], "시장 급락")
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertEqual(rs["resume_guard"]["reason"], "cooldown")
        # 8) 냉각 후 + 신선한 시세지만 재검증 미통과 → 차단(revalidation_required)
        self._set_fresh_obs(d, "2027-01-12")
        s = u.evaluate_risk_state(d, {"asOf": "2027-01-12", "equity": 81.9, "manualResume": True,
                                      "revalidation": {"passed": False, "note": "냉각 중 성적 미확인"}},
                                  now=now, snapshot_id="snap-t8")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertEqual(rs["resume_guard"]["reason"], "revalidation_required")
        # 9) 냉각 10거래일 + 원인 분류 + 재검증 통과 + 수동 해제 → 재개
        s = u.evaluate_risk_state(d, {"asOf": "2027-01-12", "equity": 81.9, "manualResume": True,
                                      "revalidation": {"passed": True, "note": "냉각 중 모의 신호 정상 · 후보 수 회복"}},
                                  now=now, snapshot_id="snap-t9")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "normal")
        self.assertEqual(rs["peak_equity"], 81.9)
        self.assertEqual(rs["global_peak"], 100.0)
        self.assertEqual(rs["frac_pct"], 20.0)
        self.assertEqual(rs["frac_mode"], "full")
        self.assertTrue(rs["revalidation"]["passed"])
        self.assertTrue(any(t["type"] == "stage2_manual_resume" and t.get("fracResetTo") == 20.0
                            for t in rs["transitions"]))
        self.assertEqual(rs["snapshot_id"], "snap-t9")

    def test_hysteresis_shrink_and_expand_with_min_trades_and_dwell(self):
        d = self._fixture()
        now = u.parse_kst("2026-12-20T12:00:00+09:00")
        u.evaluate_risk_state(d, {"asOf": "2026-12-10", "equity": 100.0}, now=now, snapshot_id="s1")
        # 본안 기본값: 20% 정상 비중(full)
        self.assertEqual(d["riskState"]["frac_pct"], 20.0)
        self.assertEqual(d["riskState"]["frac_mode"], "full")
        # 19건(전부 -2%) → 최소 표본 20건 미달 → 20% 유지
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "closedTrades": [{"retPct": -2.0}] * 19},
                              now=now, snapshot_id="s2")
        self.assertEqual(d["riskState"]["frac_pct"], 20.0)
        self.assertEqual(d["riskState"]["segment_trades"], 19)
        # 20건째 → PF 0 < 0.90 & 표본 20건 → 10%로 축소(구간 표본은 새로 셈)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "closedTrades": [{"retPct": -2.0}]},
                              now=now, snapshot_id="s3")
        rs = d["riskState"]
        self.assertEqual(rs["frac_pct"], 10.0)
        self.assertEqual(rs["frac_mode"], "low")
        self.assertEqual(rs["segment_trades"], 0)
        self.assertTrue(any(t["type"] == "frac_shrink" and t.get("fromPct") == 20.0 and t.get("toPct") == 10.0
                            for t in rs["transitions"]))
        # 축소 직후 20건 이익(PF ≫ 1.10)이어도 10거래일 유지 조건 미충족(12-15: 2영업일) → 10% 유지
        u.evaluate_risk_state(d, {"asOf": "2026-12-15", "closedTrades": [{"retPct": 2.0}] * 20},
                              now=now, snapshot_id="s4")
        self.assertEqual(d["riskState"]["frac_pct"], 10.0)
        self.assertEqual(d["riskState"]["frac_mode"], "low")
        # 10영업일 경과(12-28) 후 PF ≥ 1.10 → 20% 정상 비중으로 복귀
        u.evaluate_risk_state(d, {"asOf": "2026-12-28", "closedTrades": [{"retPct": 2.0}]},
                              now=now, snapshot_id="s5")
        rs = d["riskState"]
        self.assertEqual(rs["frac_pct"], 20.0)
        self.assertEqual(rs["frac_mode"], "full")
        self.assertEqual(rs["segment_trades"], 0)
        self.assertTrue(any(t["type"] == "frac_expand" and t.get("fromPct") == 10.0 and t.get("toPct") == 20.0
                            for t in rs["transitions"]))

    def test_hysteresis_band_hold(self):
        d = self._fixture()
        now = u.parse_kst("2026-12-20T12:00:00+09:00")
        u.evaluate_risk_state(d, {"asOf": "2026-12-10", "equity": 100.0}, now=now, snapshot_id="h1")
        # PF = 1.00 (0.90~1.10 완충 구간) → 20% 정상 비중 그대로 유지(축소·복귀 없음)
        u.evaluate_risk_state(d, {"asOf": "2026-12-10",
                                  "closedTrades": [{"retPct": 1.0}, {"retPct": -1.0}] * 10},
                              now=now, snapshot_id="h2")
        rs = d["riskState"]
        self.assertEqual(rs["frac_pct"], 20.0)
        self.assertEqual(rs["frac_mode"], "full")
        self.assertAlmostEqual(rs["segment_pf"], 1.0, places=3)
        self.assertFalse(any(t.get("type") in ("frac_expand", "frac_shrink") for t in rs["transitions"]))

    def test_legacy_v1_default_migrates_to_full_20(self):
        # 구버전 기본 상태(split-peak-hysteresis-v1 · low/10%)는 재개 전 기본값이므로 본안(full/20%)으로 이전
        d = self._fixture()
        old = u.default_risk_state(u.parse_kst("2026-12-20T14:49:40+09:00"), "old-snap")
        old["model"] = "split-peak-hysteresis-v1"
        old["frac_mode"], old["frac_pct"] = "low", 10.0
        old["rules"].pop("fracStartMode", None)
        old["rules"].pop("fracStartPct", None)
        d["riskState"] = old
        now = u.parse_kst("2026-12-20T15:10:00+09:00")
        u.evaluate_risk_state(d, None, now=now, snapshot_id="new-snap")
        rs = d["riskState"]
        self.assertEqual(rs["model"], "split-peak-hysteresis-v3")
        self.assertEqual(rs["frac_mode"], "full")
        self.assertEqual(rs["frac_pct"], 20.0)
        self.assertEqual(rs["rules"].get("fracStartMode"), "full")
        self.assertEqual(rs["rules"].get("fracStartPct"), 20.0)
        self.assertEqual(rs["snapshot_id"], "new-snap")

    def test_validation_rejects_bad_risk_state(self):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        now = u.parse_kst("2026-12-20T14:00:00+09:00")
        d["riskState"] = dict(d.get("riskState") or u.default_risk_state(now, d.get("snapshot_id")))
        d["riskState"]["halt_state"] = "weird"
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("halt_state" in e for e in errs), errs)
        d["riskState"]["halt_state"] = "normal"
        d["riskState"]["frac_mode"] = "weird-mode"
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("frac_mode" in e for e in errs), errs)
        d["riskState"]["frac_mode"] = "full"
        d["riskState"]["snapshot_id"] = "other-snap"
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("riskState 와 data 의 snapshot_id 불일치" in e for e in errs), errs)

    def test_update_data_maintains_risk_state_and_matches_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            data_path = os.path.join(td, "data.js")
            shutil.copyfile(os.path.join(REPO, "data.js"), data_path)
            payload = os.path.join(td, "payload.json")
            with open(payload, "w", encoding="utf-8") as f:
                json.dump({"riskState": {"asOf": "2026-12-10", "equity": 100.0}}, f, ensure_ascii=False)
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "update_data.py"), payload,
                                "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                               text=True, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dj = read_json(os.path.join(td, "data.json"))
            man = read_json(os.path.join(td, "manifest.json"))
            self.assertIn("riskState", dj)
            self.assertEqual(dj["riskState"]["snapshot_id"], dj["snapshot_id"])
            self.assertEqual(dj["riskState"]["snapshot_id"], man["snapshot_id"])
            self.assertEqual(man.get("riskState", {}).get("halt_state"), dj["riskState"]["halt_state"])
            self.assertEqual(u.check_snapshot_set(data_path), [])


# ------------------------------------------------------------------
# 인스팅트 3대 안전장치 — 실패 주입 테스트 4종 (2026-12-22)
#   ① 오래된 재무 캐시  ② 누락된 제외 분류  ③ 08:52 예상체결가 미수신  ④ 교체 중 강제 종료
# ------------------------------------------------------------------
import v4_metrics as V  # noqa: E402
import eligibility as ELIG  # noqa: E402


class InstinctGuardTest(unittest.TestCase):
    """① 오래된 재무 캐시 — 조회 실패 시 직전 값을 현재값처럼 쓰지 않고 '확인 불가'로 분리."""

    def test_stale_financial_cache_becomes_unconfirmed_not_current(self):
        old_day = "2026-12-19"
        cache = {"024110": {"day": old_day, "status": "흑자", "note": "2026.3Q 영업이익 +1억",
                             "detail": {"period": "2026.3Q", "op": 1, "net": 1, "source": "네이버 금융 분기 실적"}}}
        orig_fetch, orig_cache = V._fetch_fin, V.FIN_CACHE
        state = {"fails": 0, "ok": 0, "verbose": False}
        try:
            def boom(code):
                raise TimeoutError("network down")
            V._fetch_fin = boom
            status, note, detail = V.profit("024110", cache, state)
        finally:
            V._fetch_fin = orig_fetch
        self.assertEqual(status, "확인 불가")
        self.assertTrue(detail["stale"])
        self.assertEqual(detail["asOf"], old_day)
        self.assertEqual(detail["previousStatus"], "흑자")
        self.assertIn("직전 확인 2026-12-19: 흑자", note)
        # 캐시는 지우거나 현재값으로 덮지 않는다(참고용 as-of 보존)
        self.assertEqual(cache["024110"]["day"], old_day)
        self.assertEqual(cache["024110"]["status"], "흑자")

    def test_attach_marks_pick_unconfirmed_when_fetch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            cache_path = os.path.join(td, "fin.json")
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({"079160": {"day": "2026-12-19", "status": "흑자", "note": "직전", "detail": {}}}, f,
                          ensure_ascii=False)
            _, d = load_fixture()
            # 테스트용 1종목만 남겨 빠르게
            pick = copy.deepcopy(d["tracks"]["A"]["picks"][0])
            pick["code"], pick["name"] = "079160", "CJ CGV"
            d["tracks"]["A"]["picks"] = [pick]
            d["tracks"]["B"]["picks"] = []
            for k in ("profitStatus", "profitNote", "profitDetail", "profitStale", "profitAsOf"):
                pick.pop(k, None)
            orig = (V._fetch_fin, V.FIN_CACHE, V.breadth)
            try:
                V.FIN_CACHE = cache_path
                V._fetch_fin = lambda code: (_ for _ in ()).throw(ConnectionError("no net"))
                V.breadth = lambda *a, **k: None
                stats = V.attach(d, base_date="2026-12-07", verbose=False)
            finally:
                V._fetch_fin, V.FIN_CACHE, V.breadth = orig
            self.assertEqual(d["tracks"]["A"]["picks"][0]["profitStatus"], "확인 불가")
            self.assertTrue(d["tracks"]["A"]["picks"][0]["profitStale"])
            self.assertEqual(d["tracks"]["A"]["picks"][0]["profitAsOf"], "2026-12-19")
            self.assertTrue(any("재무 조회 실패" in e.get("error", "") for e in stats["errors"]))
            # 커버리지에서도 확인 불가를 ok 로 세지 않는다
            cov = u.build_coverage(d)
            self.assertEqual(cov["fin"]["ok"], 0)

    def test_old_cache_same_day_is_used_only_if_fetched_today(self):
        today = datetime.now(u.KST).strftime("%Y-%m-%d")
        cache = {"024110": {"day": today, "status": "흑자", "note": "오늘", "detail": {}}}
        orig = V._fetch_fin
        try:
            V._fetch_fin = lambda code: (_ for _ in ()).throw(AssertionError("오늘 캐시면 재조회 안 함"))
            st, note, det = V.profit("024110", cache, {"fails": 0, "ok": 0, "verbose": False})
        finally:
            V._fetch_fin = orig
        self.assertEqual(st, "흑자")
        self.assertFalse(det["stale"])
        self.assertEqual(det["asOf"], today)


class ExclusionClassificationTest(unittest.TestCase):
    """② 누락된 제외 분류 — 미수신이면 통과 금지(확인 불가), 제외 분류는 제외."""

    TODAY = "2026-12-22"
    UNI = {"005930": {"endType": "stock", "tradable": "tradable", "status": "OPEN", "asOf": "2026-12-20"},
           "069500": {"endType": "etf", "tradable": "tradable", "status": "CLOSE", "asOf": "2026-12-20"}}
    OK = {"managed": False, "investmentWarning": False, "investmentRisk": False, "delisting": False,
          "asOf": "2026-12-22", "source": "KRX/DART 확인"}

    def test_missing_classification_never_passes(self):
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self.UNI, {}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertFalse(r["excluded"])
        self.assertEqual(sorted(r["missing"]), sorted(list(ELIG.REQUIRED_EXTRA)))
        # 분류가 일부만 있어도 통과 금지
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self.UNI,
                               {"005930": {"managed": False, "investmentWarning": False}}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertIn("investmentRisk", r["missing"])
        # 유니버스에 코드가 없어도 확인 불가
        r = ELIG.classify_pick({"name": "신규주", "code": "999999"}, self.UNI, {"999999": dict(self.OK)}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertIn("endType", r["missing"])

    def test_full_clean_classification_passes(self):
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self.UNI, {"005930": dict(self.OK)},
                               today=self.TODAY)
        self.assertEqual(r["status"], "통과")
        self.assertEqual(r["reasons"], [])

    def test_excluded_classifications(self):
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self.UNI,
                               {"005930": dict(self.OK, managed=True)}, today=self.TODAY)
        self.assertEqual(r["status"], "제외")
        self.assertIn("관리종목", " ".join(r["reasons"]))
        r = ELIG.classify_pick({"name": "KODEX 200", "code": "069500"}, self.UNI, {"069500": dict(self.OK)},
                               today=self.TODAY)
        self.assertEqual(r["status"], "제외")
        self.assertTrue(any("ETF" in x for x in r["reasons"]))
        for nm in ("미래에셋스팩1호", "제이알글로벌리츠", "삼성화재우", "현대차2우B"):
            r = ELIG.classify_pick({"name": nm, "code": "005930"}, self.UNI, {"005930": dict(self.OK)},
                                   today=self.TODAY)
            self.assertEqual(r["status"], "제외", nm)
        u2 = {"001570": {"endType": "stock", "tradable": "halt", "status": "OPEN", "asOf": "2026-12-20"}}
        r = ELIG.classify_pick({"name": "금양", "code": "001570"}, u2, {"001570": dict(self.OK)}, today=self.TODAY)
        self.assertEqual(r["status"], "제외")
        self.assertTrue(any("거래정지" in x for x in r["reasons"]))

    def test_attach_eligibility_and_coverage_counts(self):
        _, d = load_fixture()
        pick = d["tracks"]["A"]["picks"][0]
        code = str(pick["code"])
        uni = {code: {"endType": "stock", "tradable": "tradable", "status": "OPEN", "asOf": "2026-12-20"}}
        # 분류 미수신 → 확인 불가 + entryBlocked
        s = ELIG.attach_eligibility(d, universe=uni, extra={}, today=self.TODAY)
        self.assertEqual(pick["eligibility"]["status"], "확인 불가")
        self.assertTrue(pick.get("entryBlocked"))
        self.assertTrue(pick.get("eligibilityBlocked"))
        cov = u.build_coverage(d)
        self.assertEqual(cov["eligibility"]["passed"], 0)
        self.assertGreaterEqual(cov["eligibility"]["unverified"], 1)
        # 한 종목만 확인값이 있으면 그 종목(트랙 중복 포함)만 통과
        s2 = ELIG.attach_eligibility(d, universe=uni, extra={code: dict(self.OK)}, today=self.TODAY)
        self.assertEqual(pick["eligibility"]["status"], "통과")
        self.assertNotIn("entryBlocked", pick)
        cov2 = u.build_coverage(d)
        expect_pass = sum(1 for tk in ("A", "B")
                          for p in (d["tracks"].get(tk) or {}).get("picks", []) if str(p.get("code")) == code)
        self.assertEqual(cov2["eligibility"]["passed"], expect_pass)
        # 분류가 확인된 종목이 아닌 다른 pick 은 확인 불가로 남는다
        others = [p for tk in ("A", "B") for p in (d["tracks"].get(tk) or {}).get("picks", [])
                  if str(p.get("code")) != code]
        self.assertTrue(all(p["eligibility"]["status"] == "확인 불가" for p in others))
        # manifest 에 제외/확인 불가 경고가 남는다(원문자료)
        now = datetime.now(u.KST) + timedelta(minutes=1)
        man = u.build_manifest(d, now=now, warnings=[f"제외 분류 미수신 {cov2['eligibility']['unverified']}종목 — 후보 통과 금지(확인 불가)"])
        self.assertTrue(man["partial"])
        self.assertEqual(man["coverage"]["eligibility"]["passed"], expect_pass)

    def test_payload_classification_merge_is_merged_atomically(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "classification.json")
            n = ELIG.merge_classification({"asOf": "2026-12-22", "source": "테스트",
                                           "items": {"005930": {"managed": False}}}, p)
            self.assertEqual(n, 1)
            items, meta = ELIG.load_classification(p)
            self.assertIn("005930", items)
            self.assertEqual(meta["asOf"], "2026-12-22")
            self.assertEqual([f for f in os.listdir(td) if ".tmp-" in f], [])


class MorningAuctionSeparationTest(unittest.TestCase):
    """③ 08:52 예상체결가 미수신 — 09:02 시초가·전일 종가로 대체하지 않고 unavailable, 로그 분리."""

    def _data_with_checks(self):
        _, d = load_fixture()
        d["morning"] = {
            "status": "done", "statusLabel": "12/22 08:52 점검 완료", "lastRun": "2026-12-22 08:52",
            "checks": [
                {"name": "A종목", "code": "005930", "prevClose": 10000, "preOpen": None, "gapPct": None,
                 "verdictA": "진입 가능", "verdictB": "진입 가능", "obsAt": "08:52"},
                {"name": "B종목", "code": "000660", "prevClose": 20000, "preOpen": 20200, "gapPct": 1.0,
                 "verdictA": "진입 가능", "verdictB": "확인 불가", "source": "확정 시초가 09:02",
                 "obsAt": "09:02"},
                {"name": "C종목", "code": "035420", "prevClose": 30000, "preOpen": 30200, "gapPct": 0.67,
                 "verdictA": "진입 가능", "verdictB": "진입 가능", "obsAt": "08:52", "source": "동시호가 예상체결"},
                {"name": "D종목", "code": "035720", "prevClose": 40000, "preOpen": 40000, "gapPct": 0.0,
                 "verdictA": "진입 가능", "verdictB": "진입 가능", "obsAt": "09:00"},
            ],
        }
        return d

    def test_unavailable_no_fallback_and_0902_separate(self):
        d = self._data_with_checks()
        comp = u.normalize_morning(d)
        ch = d["morning"]["checks"]
        self.assertEqual(ch[0]["preOpenStatus"], "unavailable")
        self.assertIsNone(ch[0]["preOpen"])
        self.assertIsNone(ch[0]["gapPct"])
        self.assertEqual(ch[0]["verdictA"], "확인 불가")
        self.assertEqual(ch[0]["verdictB"], "확인 불가")
        self.assertIn("대체하지 않음", ch[0]["note"])
        # 09:02 확정 시초가로 보이는 항목은 checks 에서 빠지고(이중 카운트 금지) open902 로 분리된다
        self.assertEqual([c["name"] for c in ch], ["A종목", "C종목", "D종목"])
        self.assertNotIn("B종목", [c["name"] for c in ch])
        o902 = d["morning"].get("open902") or []
        self.assertEqual(len(o902), 1)
        self.assertEqual(o902[0]["kind"], "open_0902")
        self.assertEqual(o902[0]["name"], "B종목")
        self.assertEqual(o902[0]["open"], 20200)
        self.assertEqual(o902[0]["openObservedAt"], "09:02")
        self.assertEqual(o902[0]["source"], "확정 시초가 09:02")   # 실제 출처 보존
        self.assertEqual(comp["open902"], 1)
        self.assertEqual(comp["moved"], 1)
        self.assertEqual(comp["checks"], 3)
        # 08:52 정상 항목은 유지
        self.assertEqual(ch[1]["preOpenStatus"], "ok")
        self.assertEqual(ch[1]["preOpen"], 30200)
        # 09:00 관측값도 08:52 로 쓰지 않는다
        self.assertEqual(ch[2]["preOpenStatus"], "unavailable")
        self.assertIsNone(ch[2]["preOpen"])
        # 이동된 항목은 unavailable 로 이중 카운트하지 않는다 (실제 미수신 2 + 이동 1)
        self.assertEqual(comp["unavailable"], 2)
        now = datetime.now(u.KST) + timedelta(minutes=1)
        self.assertEqual(u.validate_snapshot(d, now=now), [])

    def test_validate_rejects_unavailable_with_fallback_value(self):
        d = self._data_with_checks()
        u.normalize_morning(d)
        d["morning"]["checks"][0]["preOpen"] = 10000   # 전일 종가로 몰래 대체
        now = datetime.now(u.KST) + timedelta(minutes=1)
        errs = u.validate_snapshot(d, now=now)
        self.assertTrue(any("대체값 금지" in e for e in errs), errs)

    def test_cli_normalizes_morning_and_records_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            data_path = os.path.join(td, "data.js")
            shutil.copyfile(os.path.join(REPO, "data.js"), data_path)
            payload = os.path.join(td, "payload.json")
            with open(payload, "w", encoding="utf-8") as f:
                json.dump({"morning": {"status": "done", "checks": [
                    {"name": "A종목", "code": "005930", "prevClose": 10000, "preOpen": None,
                     "verdictA": "진입 가능", "verdictB": "진입 가능"}]}}, f, ensure_ascii=False)
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "update_data.py"), payload,
                                "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                               text=True, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dj = read_json(os.path.join(td, "data.json"))
            man = read_json(os.path.join(td, "manifest.json"))
            c = dj["morning"]["checks"][0]
            self.assertEqual(c["preOpenStatus"], "unavailable")
            self.assertIsNone(c["preOpen"])
            self.assertEqual(c["verdictA"], "확인 불가")
            self.assertEqual(man["components"]["morning"]["unavailable"], 1)
            self.assertTrue(any("08:52 예상체결가 미수신" in w for w in man["warnings"]))
            self.assertEqual(u.check_snapshot_set(data_path), [])


class ForcedKillRecoveryTest(unittest.TestCase):
    """④ 교체 중 강제 종료 — 활성 포인터의 세트로 복원되어 섞인 스냅샷·잘못된 후보 0건."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.data_path = os.path.join(self.td, "data.js")
        header, d = load_fixture()
        self.header = header
        with open(self.data_path, "w", encoding="utf-8") as f:
            f.write(header + json.dumps(d, ensure_ascii=False, indent=2) + ";\n")
        self.paths = [self.data_path, os.path.join(self.td, "data.json"), os.path.join(self.td, "manifest.json")]
        self.base_run = u._read_published_ids(self.td)[0]

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _snapshot(self, run_id, snapshot_id, one_liner="테스트"):
        _, d = load_fixture()
        d["market"]["oneLiner"] = one_liner
        u.rebuild_quotes_detail(d)
        now = datetime.now(u.KST) + timedelta(minutes=1)
        man = u.build_manifest(d, now=now, run_id=run_id, snapshot_id=snapshot_id)
        return d, man, now

    def test_pointer_and_set_exist_after_publish(self):
        d, man, now = self._snapshot(self.base_run + 1, "snap-A")
        u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        act = u._read_active(self.td)
        self.assertEqual(act["snapshot_id"], "snap-A")
        for nm in u.SNAP_FILES:
            self.assertEqual(u._sha256_file(os.path.join(self.td, nm)), act["files"][nm])
        self.assertTrue(os.path.isdir(os.path.join(self.td, ".snapshots", "snap-A")))
        self.assertFalse(u.recover_snapshot(self.data_path)["recovered"])

    def test_hard_kill_mid_root_replace_is_recovered_to_consistent_set(self):
        # 직전 정상본 1개
        d, man, now = self._snapshot(self.base_run + 1, "snap-A", "이전 정상본")
        u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        # 다음 스냅샷을 스테이징+포인터 전환까지 하고, 루트 교체 전에 '강제 종료'라고 가정
        d2, man2, now2 = self._snapshot(self.base_run + 2, "snap-B", "새 스냅샷")
        texts = {"data.js": self.header + json.dumps(d2, ensure_ascii=False, indent=2) + ";\n",
                 "data.json": json.dumps(d2, ensure_ascii=False, indent=2) + "\n"}
        # data.json 만 새 세트로 바뀐 '섞인' 루트 상태를 만든다(manifest·data.js 는 이전)
        with open(self.paths[1], "w", encoding="utf-8") as f:
            f.write(texts["data.json"])
        self.assertNotEqual(u.check_snapshot_set(self.data_path), [])
        # 활성 포인터를 새 세트로 옮겨 둔 상태(강제 종료 지점)
        sd = u._set_dir(self.td, "snap-B")
        os.makedirs(sd, exist_ok=True)
        # 새 세트를 정식으로 스테이징한다
        man_doc = dict(man2)
        texts["manifest.json"] = json.dumps(man_doc, ensure_ascii=False, indent=2) + "\n"
        # 세 파일의 snapshot_id 를 맞춘다(검증 통과용)
        d2["snapshot_id"], d2["run_id"] = "snap-B", man2.get("run_id") or self.base_run + 2
        d2["manifest"] = man_doc
        texts["data.js"] = self.header + json.dumps(d2, ensure_ascii=False, indent=2) + ";\n"
        texts["data.json"] = json.dumps(d2, ensure_ascii=False, indent=2) + "\n"
        sd, hashes = u._stage_snapshot_set(self.td, "snap-B", texts, now2)
        u._write_active(self.td, {"snapshot_id": "snap-B", "run_id": d2["run_id"], "files": hashes,
                                   "publishedAt": u.iso_kst(now2)})
        # 루트는 여전히 섞인 상태(새 data.json + 옛 manifest/data.js)
        self.assertNotEqual(u.check_snapshot_set(self.data_path), [])
        rec = u.recover_snapshot(self.data_path)
        self.assertTrue(rec["recovered"])
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        _, djs = u.load_data(self.data_path)
        djson = read_json(self.paths[1])
        man_root = read_json(self.paths[2])
        self.assertEqual(djs["snapshot_id"], "snap-B")
        self.assertEqual(djson["snapshot_id"], "snap-B")
        self.assertEqual(man_root["snapshot_id"], "snap-B")
        self.assertEqual(djs["market"]["oneLiner"], "새 스냅샷")
        # 혼합 스냅샷 0건 · 모든 후보는 새 세트의 picks 그대로
        self.assertEqual(len(djs["tracks"]["A"]["picks"]), len(d2["tracks"]["A"]["picks"]))
        for p in djs["tracks"]["A"]["picks"]:
            self.assertTrue(p["code"].isdigit() and len(p["code"]) == 6)

    def test_kill_before_pointer_switch_keeps_previous_set(self):
        d, man, now = self._snapshot(self.base_run + 1, "snap-A", "이전 정상본")
        u.publish_snapshot(d, self.data_path, self.header, man, now=now)
        before = {p: sha256_of(p) for p in self.paths}
        # 스테이징 도중 실패(포인터 전환 전) — 루트는 그대로
        d2, man2, now2 = self._snapshot(self.base_run + 2, "snap-B", "새 스냅샷")
        orig = u.os.replace
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("강제 종료 시뮬레이션")
            return orig(src, dst)
        u.os.replace = flaky
        try:
            with self.assertRaises(u.SnapshotError):
                u.publish_snapshot(d2, self.data_path, self.header, man2, now=now2)
        finally:
            u.os.replace = orig
        self.assertEqual(before, {p: sha256_of(p) for p in self.paths})
        self.assertEqual(u.check_snapshot_set(self.data_path), [])
        self.assertEqual(u._read_active(self.td)["snapshot_id"], "snap-A")
        self.assertFalse(u.recover_snapshot(self.data_path)["recovered"])


# ------------------------------------------------------------------
# ⑩ KRX 휴장일 달력 · 2027-01-04 10:00 개장 (2026-12-22 2차)
# ------------------------------------------------------------------
class KrxHolidayCalendarTest(unittest.TestCase):
    def _obs_1230(self):
        _, d = load_fixture()
        d["meta"]["baseDate"] = "2026-12-30"
        d["meta"]["baseDateLabel"] = "12/30(수) 종가 기준"
        d.setdefault("intraday", {})["asOf"] = "2026-12-30 15:30"
        d["intraday"]["date"] = "2026-12-30"
        d["intraday"]["rows"] = []
        for q in d.get("quotes", {}).values():
            if isinstance(q, dict):
                q["observed_at"] = "2026-12-30T15:30:00+09:00"
        return d

    def test_trading_days_skip_krx_holidays_year_end_and_2027(self):
        self.assertIn("2026-12-25", u.KRX_HOLIDAYS)
        self.assertIn("2026-12-31", u.KRX_HOLIDAYS)
        self.assertIn("2027-01-01", u.KRX_HOLIDAYS)
        self.assertEqual(u.KRX_SPECIAL_OPEN, {"2027-01-04": "10:00"})
        self.assertEqual(u.KRX_CALENDAR_VERSION, "krx-2026-2027-v1")
        from datetime import date
        d0 = date(2026, 12, 30)
        # 12-31(연말 휴장) · 1-1(신정) · 1-2~3(주말)은 거래일이 아니다
        self.assertEqual(u._weekdays_after(d0, date(2026, 12, 31)), 0)
        self.assertEqual(u._weekdays_after(d0, date(2027, 1, 1)), 0)
        self.assertEqual(u._weekdays_after(d0, date(2027, 1, 3)), 0)
        # 2027-01-04(월 · 10:00 개장)이 첫 거래일
        self.assertEqual(u._weekdays_after(d0, date(2027, 1, 4)), 1)
        self.assertEqual(u._weekdays_after(d0, date(2027, 1, 5)), 2)
        self.assertEqual(u._add_business_days("2026-12-30", 1), "2027-01-04")
        self.assertEqual(u._add_business_days("2026-12-30", 2), "2027-01-05")
        self.assertEqual(u._add_business_days("2026-12-24", 1), "2026-12-28")  # 12-25 성탄절 건너뜀
        self.assertEqual(u._add_business_days("2027-02-05", 1), "2027-02-10")  # 설날 연휴 + 대체공휴일(2/9)
        self.assertEqual(u._add_business_days("2027-09-13", 1), "2027-09-17")  # 추석 연휴(9/14~16)

    def test_manifest_stale_business_days_on_2027_01_01_and_01_04(self):
        d = self._obs_1230()
        # 2027-01-01(휴장일) 관측 기준 거래일 경과 0 → 지연 아님
        man_0101 = u.build_manifest(d, now=u.parse_kst("2027-01-01T10:00:00+09:00"))
        self.assertEqual(man_0101["staleBusinessDays"], 0)
        self.assertFalse(man_0101["stale"])
        # 2027-01-04(첫 거래일 · 10:00 개장) 09:30 점검 시점: 거래일 경과 1 → 아직 지연 아님
        man_0104 = u.build_manifest(d, now=u.parse_kst("2027-01-04T09:30:00+09:00"))
        self.assertEqual(man_0104["staleBusinessDays"], 1)
        self.assertFalse(man_0104["stale"])
        self.assertEqual(man_0104["krxCalendarVersion"], u.KRX_CALENDAR_VERSION)
        self.assertEqual(man_0104["krxSpecialOpen"], {"2027-01-04": "10:00"})
        self.assertIn("10:00", man_0104["krxSpecialOpenNote"])
        # 2027-01-05: 거래일 경과 2 → 지연
        man_0105 = u.build_manifest(d, now=u.parse_kst("2027-01-05T08:00:00+09:00"))
        self.assertEqual(man_0105["staleBusinessDays"], 2)
        self.assertTrue(man_0105["stale"])

    def test_calendar_out_of_range_warns_instead_of_guessing(self):
        w = []
        n = u._weekdays_after(__import__("datetime").date(2027, 12, 29),
                              __import__("datetime").date(2028, 1, 5), warnings=w)
        self.assertGreaterEqual(n, 1)
        self.assertTrue(any("calendar_out_of_range" in x for x in w), w)
        w2 = []
        self.assertEqual(u._add_business_days("2027-12-30", 3, warnings=w2), "2028-01-04")
        self.assertTrue(any("calendar_out_of_range" in x for x in w2), w2)
        d = self._obs_1230()
        man = u.build_manifest(d, now=u.parse_kst("2028-01-05T10:00:00+09:00"))
        self.assertTrue(any("calendar_out_of_range" in x for x in man["warnings"]), man["warnings"])


# ------------------------------------------------------------------
# ⑪ profitStaleDays — 확인 불가 + 직전 정상 경과 일수 (2026-12-22 2차)
# ------------------------------------------------------------------
class ProfitStaleDaysTest(unittest.TestCase):
    def test_profit_stale_days_from_as_of(self):
        orig = V._fetch_fin
        cache = {"024110": {"day": "2026-12-19", "status": "흑자", "note": "2026.3Q 영업이익 +1억",
                             "detail": {"period": "2026.3Q", "op": 1, "net": 1}}}
        try:
            V._fetch_fin = lambda code: (_ for _ in ()).throw(TimeoutError("down"))
            st, note, det = V.profit("024110", cache, {"fails": 0, "ok": 0, "verbose": False}, today="2026-12-22")
        finally:
            V._fetch_fin = orig
        self.assertEqual(st, "확인 불가")          # 확인 불가는 그대로 유지
        self.assertTrue(det["stale"])
        self.assertEqual(det["asOf"], "2026-12-19")
        self.assertEqual(det["staleDays"], 3)      # 12-19 → 12-22 = 3일
        self.assertEqual(V.stale_days("2026-12-22", "2026-12-22"), 0)
        self.assertEqual(V.stale_days("2026-12-10", "2026-12-22"), 12)
        self.assertIsNone(V.stale_days("", "2026-12-22"))

    def test_no_previous_as_of_has_no_stale_days(self):
        orig = V._fetch_fin
        cache = {"024110": {"day": "2026-12-19", "status": "확인 불가", "note": "직전 실패", "detail": {}}}
        try:
            V._fetch_fin = lambda code: (_ for _ in ()).throw(TimeoutError("down"))
            st, note, det = V.profit("024110", cache, {"fails": 0, "ok": 0, "verbose": False}, today="2026-12-22")
        finally:
            V._fetch_fin = orig
        self.assertEqual(st, "확인 불가")
        self.assertIsNone(det["staleDays"])
        self.assertIsNone(det["asOf"])

    def test_attach_sets_profit_stale_days_on_pick(self):
        with tempfile.TemporaryDirectory() as td:
            cache_path = os.path.join(td, "fin.json")
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({"079160": {"day": "2026-12-19", "status": "흑자", "note": "직전", "detail": {}}}, f,
                          ensure_ascii=False)
            _, d = load_fixture()
            pick = copy.deepcopy(d["tracks"]["A"]["picks"][0])
            pick["code"], pick["name"] = "079160", "CJ CGV"
            d["tracks"]["A"]["picks"] = [pick]
            d["tracks"]["B"]["picks"] = []
            for k in ("profitStatus", "profitNote", "profitDetail", "profitStale", "profitAsOf", "profitStaleDays"):
                pick.pop(k, None)
            orig = (V._fetch_fin, V.FIN_CACHE, V.breadth)
            try:
                V.FIN_CACHE = cache_path
                V._fetch_fin = lambda code: (_ for _ in ()).throw(ConnectionError("no net"))
                V.breadth = lambda *a, **k: None
                V.attach(d, base_date="2026-12-07", verbose=False, today="2026-12-22")
            finally:
                V._fetch_fin, V.FIN_CACHE, V.breadth = orig
            p0 = d["tracks"]["A"]["picks"][0]
            self.assertEqual(p0["profitStatus"], "확인 불가")
            self.assertTrue(p0["profitStale"])
            self.assertEqual(p0["profitAsOf"], "2026-12-19")
            self.assertEqual(p0["profitStaleDays"], 3)


# ------------------------------------------------------------------
# ⑫ Track B — C + KOSPI 20일선 상회 필터 (모의 관찰) · 국면 게이트
# ------------------------------------------------------------------
class TrackBRegimeGateTest(unittest.TestCase):
    def _rows(self, closes):
        from datetime import date, timedelta
        out, d = [], date(2026, 11, 1)
        for i, c in enumerate(closes):
            out.append([d.strftime("%Y%m%d"), str(c), str(c), str(c), str(c), "100"])
            d += timedelta(days=1)
        return out

    def test_kospi_below_20sma_blocks_new_entry(self):
        rows = self._rows([100.0] * 19 + [90.0])   # 종가 90 < 20SMA 99.5
        g = V.kospi_regime("2026-12-31", rows=rows)
        self.assertFalse(g["above20Sma"])
        self.assertEqual(g["label"], "KOSPI 20일선 하회")
        self.assertEqual(g["status"], "관망(신규 진입 보류)")
        self.assertIn("관망", g["note"])
        self.assertIn("모의 관찰 기록은 유지", g["rule"])

    def test_kospi_above_20sma_allows_entry(self):
        rows = self._rows([100.0] * 19 + [105.0])   # 종가 105 > 20SMA 100.25
        g = V.kospi_regime("2026-12-31", rows=rows)
        self.assertTrue(g["above20Sma"])
        self.assertEqual(g["status"], "진입 허용")

    def test_insufficient_data_is_unconfirmed_and_blocked(self):
        g = V.kospi_regime("2026-12-31", rows=self._rows([100.0] * 5))
        self.assertIsNone(g["above20Sma"])
        self.assertEqual(g["status"], "확인 불가(신규 진입 보류)")

    def test_apply_track_b_profile_sets_mode_gate_rule_and_selection(self):
        _, d = load_fixture()
        rows = self._rows([100.0] * 19 + [90.0])
        g = V.kospi_regime("2026-12-07", rows=rows)
        V.apply_track_b_profile(d, g)
        B = d["tracks"]["B"]
        self.assertEqual(B["mode"], "모의 관찰")
        self.assertEqual(B["gate"]["status"], "관망(신규 진입 보류)")
        self.assertEqual(d["market"]["kospiRegime"]["above20Sma"], False)
        self.assertIn("KOSPI", B["rule"]["gate"])
        self.assertIn("가점", B["rule"]["rsi"])
        self.assertIn("4축 점수", B["selection"]["sort"])
        self.assertIn("PF 0.342", B["historyNote"])
        # 상회로 바뀌면 같은 데이터의 게이트만 진입 허용으로 자동 전환된다
        V.apply_track_b_profile(d, V.kospi_regime("2026-12-07", rows=self._rows([100.0] * 19 + [110.0])))
        self.assertEqual(d["tracks"]["B"]["gate"]["status"], "진입 허용")

    def test_real_index_hist_regime_on_base_date(self):
        g = V.kospi_regime("2026-12-07")
        if g.get("close") is None:
            self.skipTest("index_hist.json 없음")
        self.assertEqual(g["asOf"], "2026-12-07")
        self.assertAlmostEqual(g["sma20"], 5113.47, places=1)
        self.assertTrue(g["above20Sma"])
        self.assertEqual(g["status"], "진입 허용")

    def test_signal_tags_rsi_is_bonus_reference_not_requirement(self):
        h = V.series_for("024110", "2026-12-07", 18990)
        if not h:
            self.skipTest("hist 캐시 없음")
        t = V.signal_tags(h)
        self.assertFalse(any("RSI" in f for f in t["failed"]), t["failed"])
        self.assertNotIn("RSI(14) A급(<30)", t["passed"])
        self.assertEqual(set(t["passed"]) | set(t["failed"]),
                         {"매집봉 경과일 1~20", "CMF(20)>0", "ATR(14)≤5%", "거래대금 100억↑"})
        self.assertIn(t["rsiRole"], ("가점", "참고", "없음"))
        self.assertIn("가점", t["rule"])


# ------------------------------------------------------------------
# 2026-12-22 감사 P0·P1 TOP 5 — 신규 경계 테스트
#   ① riskState 부동소수 경계 · ② 분류 만료/선별 필터 · ③ KOSPI 관망 TOP 5 비노출
#   ④ 09:02/10:00 오라벨·이중 카운트 · ⑤ hist 무결성 · 시간외/NXT 차단 · 검증 배너
# ------------------------------------------------------------------
class AuditRiskBoundaryTest(unittest.TestCase):
    """P0 B-01/G-05: 정확히 -10.0% / -18.0% 경계에서 발동 · stage2 resume_guard."""

    def _fixture(self):
        _, d = load_fixture()
        d.pop("riskState", None)
        d["meta"]["baseDate"] = "2026-12-07"
        return d

    def _fresh(self, d, date_str):
        d["intraday"] = {"asOf": f"{date_str} 12:10", "date": date_str, "label": "장중", "status": "open",
                         "note": "테스트", "rows": []}
        for q in d.get("quotes", {}).values():
            if isinstance(q, dict):
                q["observed_at"] = f"{date_str}T12:10:00+09:00"

    def _init(self, d, equity):
        now = u.parse_kst("2027-01-13T12:30:00+09:00")
        u.evaluate_risk_state(d, {"asOf": "2026-12-10", "equity": equity}, now=now, snapshot_id="s0")
        return now

    def test_exact_minus_10_percent_triggers_stage1(self):
        d = self._fixture(); now = self._init(d, 100.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 90.0}, now=now, snapshot_id="s1")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage1")
        ev = [t for t in rs["transitions"] if t["type"] == "stage1_trigger"][-1]
        self.assertEqual(ev["ddOperationalPct"], -10.0)

    def test_just_above_minus_10_does_not_trigger(self):
        d = self._fixture(); now = self._init(d, 100.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 90.01}, now=now, snapshot_id="s1")
        self.assertEqual(d["riskState"]["halt_state"], "normal")

    def test_89_99_triggers_stage1(self):
        d = self._fixture(); now = self._init(d, 100.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 89.99}, now=now, snapshot_id="s1")
        self.assertEqual(d["riskState"]["halt_state"], "stage1")

    def test_exact_minus_18_1000_to_820_triggers_stage2(self):
        d = self._fixture(); now = self._init(d, 1000.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 820.0}, now=now, snapshot_id="s1")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        ev = [t for t in rs["transitions"] if t["type"] == "stage2_trigger"][-1]
        self.assertEqual(ev["ddGlobalPct"], -18.0)
        # 발동 직후 가드도 차단 상태(자동 재개 없음)
        self.assertTrue(rs["resume_guard"]["blocked"])
        self.assertIn(rs["resume_guard"]["reason"], ("cooldown", "halt_reason_missing", "manual_resume_required"))

    def test_exact_minus_10_and_minus_18_300_to_270_and_246(self):
        d = self._fixture(); now = self._init(d, 300.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 270.0}, now=now, snapshot_id="s1")
        self.assertEqual(d["riskState"]["halt_state"], "stage1")
        d2 = self._fixture(); now2 = self._init(d2, 300.0)
        u.evaluate_risk_state(d2, {"asOf": "2026-12-11", "equity": 246.0}, now=now2, snapshot_id="s1")
        self.assertEqual(d2["riskState"]["halt_state"], "stage2")

    def test_stage1_to_stage2_exact_minus_18_boundary(self):
        d = self._fixture(); now = self._init(d, 1000.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 900.0}, now=now, snapshot_id="s1")
        self.assertEqual(d["riskState"]["halt_state"], "stage1")
        u.evaluate_risk_state(d, {"asOf": "2026-12-12", "equity": 820.0}, now=now, snapshot_id="s2")
        self.assertEqual(d["riskState"]["halt_state"], "stage2")

    def test_stage2_without_manual_resume_is_blocked_with_reason(self):
        d = self._fixture(); now = self._init(d, 1000.0)
        u.evaluate_risk_state(d, {"asOf": "2026-12-11", "equity": 820.0, "reasonCategory": "시장 급락"},
                              now=now, snapshot_id="s1")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertTrue(rs["resume_guard"]["blocked"])
        # 냉각 10거래일 경과(2027-01-12) + 신선한 시세지만 manualResume:false → 수동 재개 필요로 차단
        self._fresh(d, "2027-01-12")
        u.evaluate_risk_state(d, {"asOf": "2027-01-12", "equity": 820.0, "manualResume": False},
                              now=now, snapshot_id="s2")
        rs = d["riskState"]
        self.assertEqual(rs["halt_state"], "stage2")
        self.assertTrue(rs["resume_guard"]["blocked"])
        self.assertEqual(rs["resume_guard"]["reason"], "manual_resume_required")
        # manualResume 없음(키 미제시)도 동일하게 차단 기록
        u.evaluate_risk_state(d, {"asOf": "2027-01-12", "equity": 820.0}, now=now, snapshot_id="s3")
        self.assertTrue(d["riskState"]["resume_guard"]["blocked"])
        self.assertEqual(d["riskState"]["resume_guard"]["reason"], "manual_resume_required")


class EligibilityFreshnessFilterTest(unittest.TestCase):
    """P1 B-02/G-03: 분류 만료(7일) → 확인 불가 · 제외 종목 TOP 5 제거 · 확인 불가 entryBlocked."""

    TODAY = "2026-12-22"

    def _uni(self, code, as_of="2026-12-20"):
        return {code: {"endType": "stock", "tradable": "tradable", "status": "OPEN", "asOf": as_of}}

    def _ok(self, as_of="2026-12-22", **kw):
        d = {"managed": False, "investmentWarning": False, "investmentRisk": False, "delisting": False,
             "asOf": as_of, "source": "테스트"}
        d.update(kw)
        return d

    def test_stale_classification_asof_downgraded_to_unconfirmed(self):
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self._uni("005930"),
                               {"005930": self._ok("2025-01-01")}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertIn("classificationExpired", r["missing"])
        self.assertIn("만료", r["checks"]["classificationFresh"])

    def test_missing_classification_asof_downgraded(self):
        ok = self._ok(); ok.pop("asOf")
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self._uni("005930"),
                               {"005930": ok}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertIn("classificationAsOf", r["missing"])

    def test_stale_universe_asof_downgraded(self):
        r = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self._uni("005930", "2026-12-01"),
                               {"005930": self._ok()}, today=self.TODAY)
        self.assertEqual(r["status"], "확인 불가")
        self.assertIn("universeExpired", r["missing"])

    def test_freshness_boundary_7_days_ok_8_days_expired(self):
        r7 = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self._uni("005930", "2026-12-20"),
                                {"005930": self._ok("2026-12-15")}, today=self.TODAY)
        self.assertEqual(r7["status"], "통과")   # 12-15 → 12-22 = 7일(경계 허용)
        r8 = ELIG.classify_pick({"name": "삼성전자", "code": "005930"}, self._uni("005930", "2026-12-20"),
                                {"005930": self._ok("2026-12-14")}, today=self.TODAY)
        self.assertEqual(r8["status"], "확인 불가")  # 8일 → 만료
        self.assertIn("classificationExpired", r8["missing"])

    def test_excluded_pick_removed_from_top5_and_ranks_renumbered(self):
        _, d = load_fixture()
        all_picks = [(tk, p) for tk in ("A", "B") for p in d["tracks"][tk]["picks"]]
        uni = {str(p["code"]): {"endType": "stock", "tradable": "tradable", "status": "OPEN",
                                 "asOf": "2026-12-20"} for _, p in all_picks}
        extra = {str(p["code"]): self._ok() for _, p in all_picks}
        b0 = d["tracks"]["B"]["picks"][0]
        # 같은 종목이 Track A·B 양쪽에 있으면(중복 픽) 제외 건수도 2가 되므로 B 전용 종목을 고른다
        a_codes = {str(p["code"]) for p in d["tracks"]["A"]["picks"]}
        b0 = next(p for p in d["tracks"]["B"]["picks"] if str(p["code"]) not in a_codes)
        code0, name0 = str(b0["code"]), b0["name"]
        extra[code0] = self._ok(investmentWarning=True)
        s = ELIG.attach_eligibility(d, universe=uni, extra=extra, today=self.TODAY)
        self.assertEqual(s["excluded"], 1)
        self.assertEqual(s["removed"], 1)
        codes_b = [str(p["code"]) for p in d["tracks"]["B"]["picks"]]
        self.assertNotIn(code0, codes_b)
        self.assertEqual([p["rank"] for p in d["tracks"]["B"]["picks"]], [1, 2, 3, 4])
        self.assertEqual(d["tracks"]["B"]["excludedByEligibility"][-1]["code"], code0)
        self.assertEqual(d["eligibilityFilter"]["removed"][-1]["code"], code0)
        self.assertTrue(all(p["eligibility"]["status"] == "통과" and "entryBlocked" not in p
                            for p in d["tracks"]["B"]["picks"]))
        self.assertEqual(len(d["tracks"]["A"]["picks"]), 5)

    def test_unverified_pick_marked_entry_blocked(self):
        _, d = load_fixture()
        codes = {str(p["code"]) for tk in ("A", "B") for p in d["tracks"][tk]["picks"]}
        uni = {c: {"endType": "stock", "tradable": "tradable", "status": "OPEN", "asOf": "2026-12-20"} for c in codes}
        ELIG.attach_eligibility(d, universe=uni, extra={}, today=self.TODAY)
        for tk in ("A", "B"):
            for p in d["tracks"][tk]["picks"]:
                self.assertTrue(p.get("entryBlocked"))
                self.assertTrue(p.get("eligibilityBlocked"))
                self.assertIn("확인 불가", p.get("entryBlockedReason") or "")


class KospiGateHidesTop5Test(unittest.TestCase):
    """P1 G-04: KOSPI < 20SMA → 관망(신규 진입 보류) · TOP 5 비노출(기록은 보관)."""

    def _rows(self, closes):
        from datetime import date as _date
        out, d = [], _date(2026, 11, 1)
        for c in closes:
            out.append([d.strftime("%Y%m%d"), str(c), str(c), str(c), str(c), "100"])
            d += timedelta(days=1)
        return out

    def test_below_20sma_blocks_and_hides_top5_then_restores(self):
        _, d = load_fixture()
        below = V.kospi_regime("2026-12-20", rows=self._rows([100.0] * 19 + [90.0]))
        V.apply_track_b_profile(d, below)
        B = d["tracks"]["B"]
        self.assertTrue(B["entryBlocked"])
        self.assertFalse(B["picksExposed"])
        self.assertEqual(B["status"], "관망(신규 진입 보류)")
        self.assertIn("관망", B["entryStatus"])
        self.assertTrue(all(p.get("marketGateBlocked") for p in B["picks"]))
        self.assertEqual(len(B["picks"]), 5)   # 모의 관찰 기록은 보관
        above = V.kospi_regime("2026-12-20", rows=self._rows([100.0] * 19 + [110.0]))
        V.apply_track_b_profile(d, above)
        self.assertFalse(B["entryBlocked"])
        self.assertTrue(B["picksExposed"])
        self.assertEqual(B["status"], "active")
        self.assertTrue(all("marketGateBlocked" not in p for p in B["picks"]))

    def test_insufficient_index_data_is_blocked(self):
        _, d = load_fixture()
        g = V.kospi_regime("2026-12-20", rows=self._rows([100.0] * 5))
        V.apply_track_b_profile(d, g)
        self.assertTrue(d["tracks"]["B"]["entryBlocked"])
        self.assertFalse(d["tracks"]["B"]["picksExposed"])


class MorningSpecialOpenTest(unittest.TestCase):
    """P1 B-03/G-08: 타임스탬프만 승격 금지 · 10:00 개장 동적 임계/라벨 보존 · 이중 카운트 제거."""

    def test_timestamp_only_0902_is_not_promoted_to_confirmed_open(self):
        _, d = load_fixture()
        d["morning"] = {"status": "done", "lastRun": "2026-12-22 08:52", "checks": [
            {"name": "에코프로", "code": "086520", "prevClose": 170000, "preOpen": 170000, "gapPct": 0.0,
             "preOpenObservedAt": "09:02", "verdictA": "진입 가능", "verdictB": "진입 가능"}]}
        comp = u.normalize_morning(d)
        self.assertEqual(comp["open902"], 0)
        self.assertEqual(comp["moved"], 0)
        self.assertEqual(comp["unavailable"], 1)
        c = d["morning"]["checks"][0]
        self.assertEqual(c["preOpenStatus"], "unavailable")
        self.assertIsNone(c["preOpen"])
        self.assertIsNone(c["gapPct"])
        self.assertEqual(c["verdictA"], "확인 불가")
        self.assertIn("타임스탬프만으로", c["note"])
        self.assertNotIn("open902", d["morning"])

    def test_special_open_1000_preserves_observation_and_dynamic_threshold(self):
        _, d = load_fixture()
        d["morning"] = {"status": "done", "statusLabel": "2027-01-04 08:52 점검", "lastRun": "2027-01-04 08:52", "checks": [
            {"name": "특별종목", "code": "005930", "prevClose": 29500, "preOpen": 30000,
             "preOpenObservedAt": "10:00", "source": "확정 시초가(10:00)", "verdictA": "확인 불가", "verdictB": "진입 가능"},
            {"name": "동시호가종목", "code": "000660", "prevClose": 20000, "preOpen": 19800,
             "preOpenObservedAt": "09:35", "source": "동시호가 예상체결", "verdictA": "진입 가능", "verdictB": "진입 가능"},
            {"name": "개장뒤종목", "code": "035420", "prevClose": 30000, "preOpen": 30000,
             "preOpenObservedAt": "10:05", "source": "동시호가 예상체결", "verdictA": "진입 가능", "verdictB": "진입 가능"}]}
        comp = u.normalize_morning(d)
        self.assertEqual(comp["open902"], 1)
        self.assertEqual(comp["moved"], 1)
        self.assertEqual(comp["unavailable"], 1)   # 10:05 만 미수신
        self.assertEqual(comp["openTime"], "10:00")
        o = d["morning"]["open902"][0]
        self.assertEqual(o["openObservedAt"], "10:00")           # 09:02로 덮어쓰지 않음
        self.assertEqual(o["source"], "확정 시초가(10:00)")          # 출처 보존
        self.assertEqual(o["openTime"], "10:00")
        self.assertEqual(o["open"], 30000)
        self.assertEqual(o["gapPct"], round((30000 / 29500 - 1) * 100, 2))
        ch = d["morning"]["checks"]
        self.assertEqual([c["name"] for c in ch], ["동시호가종목", "개장뒤종목"])
        self.assertEqual(ch[0]["preOpenStatus"], "ok")
        self.assertEqual(ch[0]["preOpen"], 19800)
        self.assertEqual(ch[1]["preOpenStatus"], "unavailable")
        self.assertIn("10:00", ch[1]["note"])
        now = datetime.now(u.KST) + timedelta(minutes=1)
        self.assertEqual(u.validate_snapshot(d, now=now), [])

    def test_preopen_threshold_uses_special_open_date(self):
        c = {"preOpenObservedAt": "09:35", "preOpen": 100, "source": "동시호가 예상체결"}
        ok, _, is_open = u._preopen_check(c, "2027-01-04")
        self.assertTrue(ok)
        self.assertFalse(is_open)
        ok2, _, is_open2 = u._preopen_check(c, "2026-12-22")
        self.assertFalse(ok2)
        self.assertFalse(is_open2)
        c2 = {"preOpenObservedAt": "10:05", "preOpen": 100, "source": "동시호가 예상체결"}
        self.assertFalse(u._preopen_check(c2, "2027-01-04")[0])

    def test_regular_session_bounds_special_open(self):
        self.assertEqual(u._session_bounds("2027-01-04"), ("10:00", "15:30"))
        self.assertEqual(u._session_bounds("2026-12-22"), ("09:00", "15:30"))
        self.assertFalse(u._in_regular_session(u.parse_kst("2027-01-04 09:35")))
        self.assertTrue(u._in_regular_session(u.parse_kst("2027-01-04 10:05")))
        self.assertTrue(u._in_regular_session(u.parse_kst("2026-12-22 15:30")))
        self.assertFalse(u._in_regular_session(u.parse_kst("2026-12-22 15:45")))
        self.assertFalse(u._in_regular_session(u.parse_kst("2026-12-22 08:59")))


class HistIntegrityTest(unittest.TestCase):
    """P1 B-04: hist 무결성 — 음수/0 가격 · 중복 날짜 · 역순 · 잠정치 봉 검증/경고/정렬."""

    CODE = "018880"

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.orig = V.HIST_DIR
        V.HIST_DIR = self.td
        V._hist_memo.clear()

    def tearDown(self):
        V.HIST_DIR = self.orig
        V._hist_memo.clear()
        shutil.rmtree(self.td, ignore_errors=True)

    def _rows(self, n=40, base=10000.0):
        rows = []
        d0 = datetime(2026, 1, 2)
        for i in range(n):
            d = (d0 + timedelta(days=i)).strftime("%Y%m%d")
            cl = base + i
            o, h, l, v = cl - 50, cl + 80, cl - 90, 100000
            rows.append([d, o, h, l, cl, v])
        return rows

    def _write(self, rows, name=None):
        import gzip
        p = os.path.join(self.td, f"{name or self.CODE}.csv.gz")
        with gzip.open(p, "wt", encoding="utf-8") as f:
            for r in rows:
                f.write("|".join(str(x) for x in r) + "\n")

    def test_nonpositive_price_marks_invalid_and_stops_signal(self):
        rows = self._rows()
        rows[-1][4] = -1000   # 종가 음수
        self._write(rows)
        h = V.hist(self.CODE)
        self.assertIs(h["valid"], False)
        self.assertTrue(any("비정상 가격" in x for x in h["issues"]))
        t = V.signal_tags(h)
        self.assertEqual(t["status"], "확인 불가")
        self.assertEqual(t["passed"], [])
        self.assertIsNone(V.winrate(h, 7, 15))
        # 0 가격도 동일
        V._hist_memo.clear()
        rows0 = self._rows(); rows0[-1][4] = 0
        self._write(rows0)
        h0 = V.hist(self.CODE)
        self.assertFalse(h0["valid"])
        self.assertTrue(any("비정상 가격" in x for x in h0["issues"]))

    def test_middle_negative_bar_also_invalid(self):
        rows = self._rows()
        rows[20][4] = -500
        self._write(rows)
        h = V.hist(self.CODE)
        self.assertIs(h["valid"], False)
        self.assertTrue(any("비정상 가격" in x for x in h["issues"]))

    def test_duplicate_date_removed_keeping_last(self):
        rows = self._rows()
        dup = list(rows[-1]); dup[4] = 12345
        rows.append(dup)
        self._write(rows)
        h = V.hist(self.CODE)
        self.assertTrue(h["valid"])
        self.assertEqual(len(h["dates"]), len(set(h["dates"])))
        self.assertEqual(len(h["dates"]), 40)
        self.assertEqual(h["c"][-1], 12345)
        self.assertTrue(any("중복 날짜" in x for x in h["issues"]))
        self.assertTrue(h["repaired"])

    def test_reversed_dates_are_sorted_ascending(self):
        rows = self._rows()
        self._write(list(reversed(rows)))
        h = V.hist(self.CODE)
        self.assertTrue(h["valid"])
        self.assertEqual(h["dates"], sorted(h["dates"]))
        self.assertEqual(h["dates"][-1], rows[-1][0][:4] + "-" + rows[-1][0][4:6] + "-" + rows[-1][0][6:])
        self.assertEqual(h["c"][-1], rows[-1][4])
        self.assertTrue(any("날짜 역순" in x for x in h["issues"]))

    def test_provisional_marker_bar_quarantined(self):
        rows = self._rows()
        last = list(rows[-1]); last[4] = 99999; last.append("P")
        rows[-1] = last
        self._write(rows)
        h = V.hist(self.CODE)
        self.assertTrue(h["valid"])
        self.assertIn(rows[-1][0][:4] + "-" + rows[-1][0][4:6] + "-" + rows[-1][0][6:], h["provisional"])
        self.assertEqual(len(h["dates"]), 39)     # 잠정치 봉은 계산에서 격리
        self.assertEqual(h["c"][-1], rows[-2][4])
        self.assertTrue(any("잠정치 봉 격리" in x for x in h["issues"]))

    def test_suspect_last_bar_warns(self):
        rows = self._rows()
        prev = rows[-1][4]
        rows[-1][5] = 320000                 # 직전 20봉 평균(10만)의 3.2배
        rows[-1][2] = round(prev * 1.03)     # 고가/종가 +3%
        self._write(rows)
        h = V.hist(self.CODE)
        self.assertTrue(h["valid"])
        self.assertTrue(h["suspectLast"])
        self.assertIn("잠정치 의심", h["suspectReason"])
        t = V.signal_tags(h)
        self.assertEqual(t["status"], "주의")
        self.assertTrue(t["integrity"]["suspectLast"])

    def test_attach_stops_signal_on_invalid_hist(self):
        d = copy.deepcopy(load_fixture()[1])
        bpick = copy.deepcopy(d["tracks"]["B"]["picks"][0])
        bpick["code"], bpick["name"] = self.CODE, "테스트종목"
        d["tracks"]["B"]["picks"] = [bpick]
        d["tracks"]["A"]["picks"] = []
        rows = self._rows(40, base=float(bpick["close"]))
        rows[-1][4] = -1
        self._write(rows)
        import add_charts
        orig = (V._fetch_fin, V.FIN_CACHE, V.breadth, add_charts.naver_chart)
        with tempfile.TemporaryDirectory() as td:
            try:
                V.FIN_CACHE = os.path.join(td, "fin.json")
                V._fetch_fin = lambda code: (_ for _ in ()).throw(ConnectionError("no net"))
                V.breadth = lambda *a, **k: None
                add_charts.naver_chart = lambda *a, **k: None
                stats = V.attach(d, base_date="2026-12-21", verbose=False, today="2026-12-22")
            finally:
                V._fetch_fin, V.FIN_CACHE, V.breadth, add_charts.naver_chart = orig
        self.assertTrue(any("일봉 무결성" in e.get("error", "") for e in stats["errors"]))
        p0 = d["tracks"]["B"]["picks"][0]
        self.assertEqual(p0["dataIntegrity"]["status"], "확인 불가")
        self.assertEqual(p0["trackBSignal"]["status"], "확인 불가")
        self.assertIn("pullbackEntry", p0)


class SessionPriceLeakTest(unittest.TestCase):
    """P1 B-05: 정규장 밖 intraday(시간외·NXT) 차단 · closeObservedAt 15:30 고정 · picks.close↔hist 교차검증."""

    def _now(self):
        return datetime.now(u.KST) + timedelta(minutes=1)

    def test_afterhours_intraday_blocked_from_quotes_and_validation(self):
        _, d = load_fixture()
        d["meta"]["baseDate"] = "2026-12-21"
        b = d["tracks"]["B"]["picks"][0]
        code, close = str(b["code"]), b["close"]
        d["quotes"] = {}
        d["intraday"] = {"asOf": "2026-12-21 15:45", "date": "2026-12-21", "label": "12/21 15:45 시간외",
                         "status": "open", "note": "테스트",
                         "rows": [{"code": code, "name": b["name"], "track": "B", "price": round(close * 1.3)}]}
        detail = u.rebuild_quotes_detail(d)
        q = d["quotes"][code]
        self.assertEqual(q["price"], close)       # 확정 종가 유지(시간외 가격이 덮지 않음)
        self.assertEqual(q["source"], "picks")
        self.assertNotIn("intraday_price", q)
        self.assertGreaterEqual(detail["outside_ignored"], 1)
        errs = u.validate_snapshot(d, now=self._now())
        self.assertTrue(any("정규장" in e and "15:45" in e for e in errs), errs)

    def test_existing_afterhours_intraday_quote_cannot_represent(self):
        _, d = load_fixture()
        base = d["meta"]["baseDate"]
        b = d["tracks"]["B"]["picks"][0]
        code, close = str(b["code"]), b["close"]
        bogus = round(close * 1.3)
        d["quotes"] = {code: {
            "price": bogus, "date": base, "label": "15:45 시간외", "source": "intraday",
            "observed_at": base + "T15:45:00+09:00",
            "intraday_price": bogus, "intraday_observed_at": base + "T15:45:00+09:00",
            "intraday_date": base, "intraday_label": "15:45 시간외",
            "close_price": close, "close_observed_at": base + "T15:30:00+09:00",
            "close_date": base, "close_label": "장 마감"}}
        detail = u.rebuild_quotes_detail(d)
        q = d["quotes"][code]
        self.assertEqual(q["price"], close)
        self.assertEqual(q["source"], "picks")
        self.assertTrue(q.get("intraday_blocked"))
        self.assertGreaterEqual(detail["outside_ignored"], 1)
        self.assertEqual(u.validate_snapshot(d, now=self._now()), [])
        # 정규장 밖 관측을 대표로 주장하는 quote 는 거부
        q["source"] = "intraday"
        errs = u.validate_snapshot(d, now=self._now())
        self.assertTrue(any("정규장 밖 관측" in e for e in errs), errs)

    def test_close_observed_at_must_be_1530(self):
        _, d = load_fixture()
        base = d["meta"]["baseDate"]
        d["meta"]["closeObservedAt"] = base + "T18:00:00+09:00"
        errs = u.validate_snapshot(d, now=self._now())
        self.assertTrue(any("closeObservedAt" in e and "15:30" in e for e in errs), errs)
        key, asof, _ = u._manifest_session(d)
        self.assertEqual(key, "close")
        self.assertEqual(asof, base + "T15:30:00+09:00")

    def test_picks_close_vs_hist_mismatch_blocked(self):
        _, d = load_fixture()
        b = d["tracks"]["B"]["picks"][0]     # 018880 · 3,775
        old = b["close"]
        bogus = round(old * 1.3)
        b["close"] = bogus
        b["target"] = round(bogus * 1.10)
        b["stop"] = round(bogus * 0.93)
        b["stop7"] = round(bogus * 0.93)
        b["stop10"] = round(bogus * 0.90)
        b["gapBanA"] = round(bogus * 1.05)
        b["gapBanB"] = round(bogus * 1.02)
        errs = u.validate_snapshot(d, now=self._now())
        self.assertTrue(any("불일치" in e and "15:30 확정종가" in e and "비정상 급등" in e for e in errs), errs)
        # 작은 불일치(+3%)도 확정종가 교차검증 실패로 차단
        b["close"] = round(old * 1.03)
        b["target"] = round(b["close"] * 1.10)
        b["stop"] = round(b["close"] * 0.93)
        b["stop7"] = b["stop"]
        errs2 = u.validate_snapshot(d, now=self._now())
        self.assertTrue(any("확정종가 교차검증 실패" in e for e in errs2), errs2)

    def test_series_for_mismatch_is_flagged_not_silent(self):
        import add_charts
        orig = add_charts.naver_chart
        try:
            add_charts.naver_chart = lambda *a, **k: None
            h = V.series_for("018880", "2026-12-21", 4907)
        finally:
            add_charts.naver_chart = orig
        self.assertIsNotNone(h)
        self.assertEqual(h.get("valid"), False)
        self.assertIn("closeMismatch", h)
        hc_expected = V.hist_until("018880", "2026-12-21")["c"][-1]
        self.assertEqual(h["closeMismatch"]["histClose"], hc_expected)
        self.assertTrue(any("확정종가 교차검증 실패" in x for x in h["issues"]))

    def test_old_intraday_rows_cleared_on_publish(self):
        with tempfile.TemporaryDirectory() as td:
            data_path = os.path.join(td, "data.js")
            header, d = load_fixture()
            d["intraday"] = {"asOf": "2026-12-10 12:13", "date": "2026-12-10", "label": "12/10 장중",
                             "status": "open", "note": "이전 추천",
                             "rows": [{"code": "079160", "name": "CJ CGV", "track": "A", "price": 5410}]}
            with open(data_path, "w", encoding="utf-8") as f:
                f.write(header + json.dumps(d, ensure_ascii=False, indent=2) + ";\n")
            payload = os.path.join(td, "payload.json")
            with open(payload, "w", encoding="utf-8") as f:
                f.write("{}")
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "update_data.py"), payload,
                                "--no-push", "--no-charts", "--no-v4", "--data", data_path],
                               text=True, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dj = read_json(os.path.join(td, "data.json"))
            man = read_json(os.path.join(td, "manifest.json"))
            self.assertEqual(dj["intraday"]["rows"], [])
            self.assertTrue(any("이전 기준일(2026-12-10) 장중 데이터" in w for w in man["warnings"]), man["warnings"])


class VerificationBannerTest(unittest.TestCase):
    """P0 G-01/G-02/G-06: [매수 금지 · 파이프라인 검증 전용] · 관찰 트랙 (EXP-001 기각) · 구버전 문구 정리."""

    def test_data_js_has_forced_verification_state(self):
        _, d = load_fixture()
        v = d["verification"]
        self.assertEqual(v["banner"], "[매수 금지 · 파이프라인 검증 전용]")
        self.assertEqual(v["status"], "rejected")
        self.assertEqual([x["id"] for x in v["rejected"]], ["EXP-001", "EXP-002", "EXP-003", "EXP-004", "EXP-005", "EXP-006"])
        self.assertEqual([x["id"] for x in v["frozen"]], ["OBS-001", "OBS-002"])
        # 2026-12-25 정합: experiments.md 기준 EXP-006은 기각(2026-12-22 실측) — pending 아님
        self.assertEqual([x["id"] for x in v["pending"]], ["EXP-007"])
        self.assertTrue(any(x["id"] == "EXP-006" and "PEAD" in x["hypothesis"] and x["verdict"].startswith("기각")
                            for x in v["rejected"]))
        self.assertFalse(any(x["id"] == "EXP-006" for x in v["pending"]))
        self.assertTrue(all(x["verdict"].startswith("기각") for x in v["rejected"]))
        B = d["tracks"]["B"]
        self.assertEqual(B["role"], "관찰 트랙 (EXP-001 기각)")
        self.assertEqual(B["roleLabel"], "관찰 트랙 (EXP-001 기각)")
        self.assertNotIn("주력 후보", json.dumps(d["principles"], ensure_ascii=False))
        self.assertTrue(any(r["id"] == "verification" and r["value"] == "[매수 금지 · 파이프라인 검증 전용]"
                            for r in d["principles"]["riskRules"]))
        # 구버전 문구 정리
        halt = d["backtest"]["portfolioSim"]["rules"]["halt"]
        self.assertIn("10거래일", halt)
        self.assertNotIn("5거래일 경과", halt)
        self.assertNotIn("창 종료까지", halt)
        sched = json.dumps(d["principles"]["schedule"], ensure_ascii=False)
        self.assertNotIn("11/30", sched)
        self.assertNotIn("12/04", sched)
        self.assertIn("12:10", sched)
        self.assertIn("일시정지", sched)
        self.assertEqual(d["intraday"]["rows"], [])          # 12/10 옛 장중 데이터 정리
        self.assertEqual(d["intraday"].get("date"), None)
        for b in d["principles"]["buys"]:
            self.assertNotIn("장중 이탈 시 종가 확인 없이", b.get("body", ""))

    def test_validate_rejects_missing_banner_and_old_role(self):
        _, d = load_fixture()
        u.rebuild_quotes_detail(d)
        now = datetime.now(u.KST) + timedelta(minutes=1)
        # 2026-12-30 r29 는 KOSPI 20SMA 하회(above20Sma=False · entryBlocked=True)가 정상이라
        # 게이트 '상회(진입 허용)' 상태를 합성해 entryBlocked 불일치 검사를 데이터 방향과 무관하게 고정한다.
        d["market"]["kospiRegime"]["above20Sma"] = True
        d["market"]["kospiRegime"]["status"] = "진입 허용"
        d["tracks"]["B"]["gate"]["above20Sma"] = True
        d["tracks"]["B"]["gate"]["status"] = "진입 허용"
        d["tracks"]["B"]["entryBlocked"] = False
        self.assertEqual(u.validate_snapshot(d, now=now), [])
        d2 = copy.deepcopy(d); d2.pop("verification")
        errs = u.validate_snapshot(d2, now=now)
        self.assertTrue(any("verification.banner" in e for e in errs), errs)
        d3 = copy.deepcopy(d); d3["tracks"]["B"]["roleLabel"] = "주력 후보"
        errs3 = u.validate_snapshot(d3, now=now)
        self.assertTrue(any("주력 후보" in e or "구버전" in e for e in errs3), errs3)
        d4 = copy.deepcopy(d); d4["tracks"]["B"]["entryBlocked"] = True   # gate 는 상회(True)인데 불일치
        errs4 = u.validate_snapshot(d4, now=now)
        self.assertTrue(any("entryBlocked" in e and "불일치" in e for e in errs4), errs4)
        d5 = copy.deepcopy(d); d5["tracks"]["B"]["gate"]["above20Sma"] = False  # gate 하회(관망)인데 entryBlocked=False
        d5["tracks"]["B"]["gate"]["status"] = "관망(신규 진입 보류)"
        d5["tracks"]["B"]["entryBlocked"] = False
        errs5 = u.validate_snapshot(d5, now=now)
        self.assertTrue(any("entryBlocked" in e and "불일치" in e for e in errs5), errs5)

    def test_apply_verification_forces_label_and_banner(self):
        _, d = load_fixture()
        d.pop("verification", None)
        d["tracks"]["B"]["role"] = d["tracks"]["B"]["roleLabel"] = "주력 후보"
        V.apply_verification(d)
        self.assertEqual(d["verification"]["banner"], "[매수 금지 · 파이프라인 검증 전용]")
        self.assertEqual(d["tracks"]["B"]["roleLabel"], "관찰 트랙 (EXP-001 기각)")
        self.assertEqual(d["tracks"]["B"]["role"], "관찰 트랙 (EXP-001 기각)")
        self.assertEqual(d["tracks"]["B"]["verification"]["banner"], "[매수 금지 · 파이프라인 검증 전용]")


class SummaryTwoAxesTest(unittest.TestCase):
    """2026-12-23 P1 — 데이터 품질(dataQuality)·진입 가능성(eligibility) 두 축 + nextUpdateAt/expiresAt 분리."""

    def test_summary_has_two_axes_and_separate_update_expiry(self):
        d = load_watched_fixture()
        self.assertEqual(len(u._watched_picks(d)), 5)
        s = u.build_summary(d, d.get("snapshot_id"), d.get("manifest"))
        dq = s.get("dataQuality")
        el = s.get("eligibility")
        self.assertIsInstance(dq, dict)
        self.assertIsInstance(el, dict)
        self.assertEqual(dq["status"], "ok")
        self.assertEqual(dq["checked"], dq["total"])
        self.assertEqual(dq["total"], len(u._watched_picks(d)))
        self.assertIn(f"{dq['checked']}/{dq['total']}", dq["label"])
        self.assertEqual(el["eligibleCount"], 0)
        self.assertIn(el["status"], ("blocked", "wait"))
        self.assertTrue(el.get("reason"))
        # 두 시각은 다른 필드이고 expiresAt 은 nextUpdateAt 보다 뒤(유예)
        self.assertTrue(s.get("nextUpdateAt") and s.get("expiresAt"))
        self.assertNotEqual(s["nextUpdateAt"], s["expiresAt"])
        nxt = datetime.fromisoformat(s["nextUpdateAt"])
        exp = datetime.fromisoformat(s["expiresAt"])
        self.assertGreater(exp, nxt)
        # 기대값은 픽스처의 meta.nextRuns(가장 이른 미완료 점검) 와 만료 규칙에서 동적으로 계산한다
        ref = datetime.fromisoformat(d["meta"]["baseDate"] + "T00:00:00+09:00")
        runs = [r for r in (d["meta"].get("nextRuns") or [])
                if isinstance(r, dict) and r.get("when") and r.get("status") != "done"]
        whens = sorted(x for x in (u._parse_next_when(r["when"], ref) for r in runs) if x)
        self.assertTrue(whens, "다음 점검 예정(nextRuns)이 있어야 합니다")
        self.assertEqual(nxt, whens[0])
        self.assertEqual(exp, u.freshness_expiry(d["meta"]["baseDate"], d["meta"], whens[0]))
        self.assertIn("거래일", s.get("expiresRule", ""))

    def test_freshness_expiry_uses_next_trading_day_and_evening_clock(self):
        meta = {"nextRuns": [{"id": "evening", "when": "12/24(목) 17:55", "status": "pending"}]}
        e1 = u.freshness_expiry("2026-12-24", meta, None)  # 12/25 성탄절 휴장 → 12/28(월)
        self.assertEqual(e1.strftime("%Y-%m-%d %H:%M"), "2026-12-28 17:55")
        e2 = u.freshness_expiry("2026-12-30", meta, None)  # 12/31·1/1 휴장 → 2027-01-04(월)
        self.assertEqual(e2.strftime("%Y-%m-%d %H:%M"), "2027-01-04 17:55")
        # nextUpdateAt 보다 최소 60분 뒤로
        nxt = datetime(2026, 12, 23, 17, 55, tzinfo=u.KST)
        e3 = u.freshness_expiry("2026-12-22", {"nextRuns": [{"id": "evening", "when": "12/23(수) 17:55"}]}, nxt)
        self.assertEqual(e3.strftime("%Y-%m-%d %H:%M"), "2026-12-23 18:55")

    def test_data_quality_reflects_partial_and_unknown(self):
        d = load_watched_fixture()
        for p in u._watched_picks(d)[:2]:
            p["eligibility"] = {"status": "확인 불가", "reasons": []}
            p["eligibilityBlocked"] = True
        dq = u.build_data_quality(d)
        self.assertEqual(dq["status"], "partial")
        self.assertEqual(dq["checked"], 3)
        self.assertEqual(dq["total"], 5)
        for p in u._watched_picks(d):
            p["eligibility"] = {"status": "확인 불가"}
            p["eligibilityBlocked"] = True
        dq2 = u.build_data_quality(d)
        self.assertEqual(dq2["status"], "unknown")
        self.assertEqual(dq2["checked"], 0)

    def test_eligibility_zero_in_verification_only_and_not_confused_with_quality(self):
        d = load_watched_fixture()
        el = u.build_eligibility(d)
        dq = u.build_data_quality(d)
        self.assertEqual(dq["status"], "ok")          # 데이터 검사는 완료
        self.assertEqual(el["eligibleCount"], 0)        # 그러나 진입 후보는 0
        self.assertEqual(el["status"], "blocked")
        self.assertIn("매수 금지", el["reason"])
        d2 = copy.deepcopy(d)
        d2["verification"]["status"] = "verified"
        for p in u._watched_picks(d2):
            p["eligibility"] = {"status": "통과"}
            p["eligibilityBlocked"] = False
            p["entryBlocked"] = False
            p["heatBlocked"] = False
            p["atr"] = 4.0
            p["pullbackEntry"] = {"mode": "즉시·분할 가능", "overheated": False}
        el2 = u.build_eligibility(d2)
        self.assertEqual(el2["status"], "ok")
        self.assertEqual(el2["eligibleCount"], len(u._watched_picks(d2)))

    def test_data_quality_unknown_when_no_watched_picks(self):
        """관측 종목 0개(지수 게이트 하회·관망·비노출)면 데이터 품질은 unknown 0/0 이 정상 기대값."""
        d = load_watched_fixture()
        gate_off = {"above20Sma": False, "status": "관망(신규 진입 보류)"}
        d["market"]["kospiRegime"].update(gate_off)
        d["tracks"]["B"]["gate"].update(gate_off)
        d["tracks"]["B"]["entryBlocked"] = True
        d["tracks"]["B"]["picksExposed"] = False
        self.assertEqual(u._watched_picks(d), [])
        dq = u.build_data_quality(d)
        self.assertEqual(dq["status"], "unknown")
        self.assertEqual(dq["checked"], 0)
        self.assertEqual(dq["total"], 0)
        # P0-2(2027-01-01): watched_picks==0(관망) 라벨을 '관찰 대상 없음(관망)'으로 정정
        self.assertEqual(dq["label"], "관찰 대상 없음(관망)")
        el = u.build_eligibility(d)
        self.assertEqual(el["status"], "blocked")
        self.assertEqual(el["eligibleCount"], 0)
        self.assertEqual(el["waitCount"], 0)
        self.assertEqual(el["reason"], "관찰 대상 없음(관망·비노출)")
        s = u.build_summary(d, d.get("snapshot_id"), d.get("manifest"))
        self.assertEqual(s["dataQuality"]["status"], "unknown")
        self.assertEqual(s["dataQuality"]["total"], 0)
        self.assertEqual(s["eligibility"]["status"], "blocked")
        self.assertEqual(s["eligibility"]["eligibleCount"], 0)

    def test_watched_picks_empty_when_not_exposed_or_no_picks(self):
        """게이트 상회라도 비노출(picksExposed=False)·빈 목록이면 관측 0개 → 데이터 품질 unknown 0/0."""
        d = load_watched_fixture()
        d["tracks"]["B"]["picksExposed"] = False
        self.assertEqual(u._watched_picks(d), [])
        dq = u.build_data_quality(d)
        self.assertEqual((dq["status"], dq["checked"], dq["total"]), ("unknown", 0, 0))
        d2 = load_watched_fixture()
        d2["tracks"]["B"]["picks"] = []
        self.assertEqual(u._watched_picks(d2), [])
        dq2 = u.build_data_quality(d2)
        self.assertEqual((dq2["status"], dq2["checked"], dq2["total"]), ("unknown", 0, 0))


class CohortSensitivityTest(unittest.TestCase):
    """2026-12-23 P1 — 성적표 민감도 진단(평균·중앙값·최대 기여·ex-top1)과 허수 방지."""

    def _entry(self, d, date):
        for h in d.get("history") or []:
            if isinstance(h, dict) and h.get("date") == date:
                return h
        return None

    def test_1221_cohort_metrics_match_verified_returns(self):
        _, d = load_fixture()
        for h in d.get("history") or []:
            h.pop("sensitivity", None)
        u.attach_cohort_sensitivity(d)
        e = self._entry(d, "2026-12-21")
        s = e.get("sensitivity")
        self.assertIsInstance(s, dict)
        self.assertEqual(s["signalAt"], "2026-12-21T15:30:00+09:00")
        self.assertEqual(s["evalAt"], "2026-12-22T15:30:00+09:00")
        self.assertEqual(s["costAssumption"]["basePct"], 0.30)
        self.assertEqual(s["costAssumption"]["altPct"], 0.35)
        a = s["tracks"]["A"]
        b = s["tracks"]["B"]
        self.assertAlmostEqual(a["avg"], -4.15, places=2)
        self.assertAlmostEqual(a["median"], -2.11, places=2)
        self.assertEqual(a["top"]["name"], "삼진제약")
        self.assertAlmostEqual(a["top"]["ret"], -10.13, places=2)
        self.assertAlmostEqual(a["exTop1"], -2.65, places=2)
        self.assertAlmostEqual(a["avgNet30"], -4.45, places=2)
        self.assertAlmostEqual(a["avgNet35"], -4.50, places=2)
        self.assertAlmostEqual(b["avg"], 0.46, places=2)
        self.assertAlmostEqual(b["median"], -0.68, places=2)
        self.assertEqual(b["top"]["name"], "롯데지주")
        self.assertAlmostEqual(b["top"]["ret"], 6.73, places=2)
        self.assertAlmostEqual(b["exTop1"], -1.11, places=2)   # 롯데지주 제외 시 마이너스 전환
        self.assertLess(b["exTop1"], 0)
        self.assertAlmostEqual(b["avgNet30"], 0.16, places=2)
        self.assertAlmostEqual(b["avgNet35"], 0.11, places=2)
        # 신호 시각 진입 가능 N — 과열·눌림 대기 분리, 검증 전용이라 진입 가능 0
        self.assertEqual(a["entry"]["eligibleN"], 0)
        self.assertEqual(a["entry"]["waitN"], 5)
        self.assertEqual(b["entry"]["eligibleN"], 0)
        self.assertEqual(b["entry"]["waitN"], 2)
        self.assertIn("과열·눌림 대기", a["entry"]["note"])
        self.assertIn("진입 금지", a["entryRule"])
        self.assertIn("중앙값", s["disclaimer"])

    def test_disclaimer_is_stored_in_data_js(self):
        _, d = load_fixture()
        e = self._entry(d, "2026-12-21")
        sens = e.get("sensitivity") or {}
        self.assertIn("실현 성적 대체값 아님", sens.get("disclaimer", ""))
        self.assertIn("중앙값", sens.get("disclaimer", ""))
        self.assertIn("ex-top1", sens.get("disclaimer", ""))

    def test_no_sensitivity_for_uncomputable_entries_and_no_fabrication(self):
        _, d = load_fixture()
        for h in d.get("history") or []:
            h.pop("sensitivity", None)
        u.attach_cohort_sensitivity(d)
        base = d["meta"]["baseDate"]
        latest = [h for h in d["history"] if h.get("date") == base]
        self.assertTrue(latest, "현재 기준일 항목이 history 에 있어야 합니다")
        # 다음 거래일 근거(postReview·review.returns·뒤 날짜 quotes)가 없는 최신 항목에는 민감도를 만들지 않는다
        self.assertNotIn("sensitivity", latest[-1], base)
        # 근거가 있는 과거 항목은 계산된다(함수 자체가 죽지 않음)
        self.assertTrue(any(isinstance(h.get("sensitivity"), dict) for h in d["history"]))

    def test_sensitivity_survives_when_postreview_rotates(self):
        _, d = load_fixture()
        first = copy.deepcopy(self._entry(d, "2026-12-21").get("sensitivity"))
        self.assertIsInstance(first, dict)
        # 다음 거래일 아침 점검에서 postReview 가 다른 코호트로 바뀌어도 12/21 진단은 남는다(review.returns 근거)
        d["morning"]["postReview"] = [{"name": "x", "code": "000000", "track": "A", "ret": 1.0}]
        u.attach_cohort_sensitivity(d)
        after = self._entry(d, "2026-12-21").get("sensitivity")
        self.assertEqual(after["tracks"]["B"]["exTop1"], first["tracks"]["B"]["exTop1"])
        self.assertEqual(after["tracks"]["A"]["median"], first["tracks"]["A"]["median"])

    def test_snapshot_entry_records_signal_time_entry_fields(self):
        _, d = load_fixture()
        e = u.snapshot_entry(d, d["meta"]["baseDate"])
        for tk in ("A", "B"):
            for p in e["tracks"][tk]["picks"]:
                self.assertIn("eligibilityStatus", p)
                self.assertIn("entryMode", p)
                self.assertIn("entryBlockedSignal", p)


class HistoryBasisTagTest(unittest.TestCase):
    """2026-12-25: 성적표 오염 구간 분리 태그(priceBasis·ruleEpoch) · entryStatus 명확화 · winRate1y 고지."""

    def test_tag_history_basis_maps_dates(self):
        _, d = load_fixture()
        info = u.tag_history_basis(d)
        self.assertGreaterEqual(info["tagged"], 11)
        by = {h["date"]: h for h in d["history"]}
        for dt in ("2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07",
                   "2026-12-21", "2026-12-22"):
            self.assertEqual(by[dt]["priceBasis"], "daily_after_hours", dt)
        for dt in ("2026-12-23", "2026-12-24"):
            self.assertEqual(by[dt]["priceBasis"], "minute_1530", dt)
        for dt in ("2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"):
            self.assertEqual(by[dt]["ruleEpoch"], "legacy", dt)
        for dt in ("2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"):
            self.assertEqual(by[dt]["ruleEpoch"], "verify_1222", dt)
        self.assertEqual(by["2026-12-23"]["tracks"]["A"]["priceBasis"], "minute_1530")
        self.assertEqual(by["2026-12-22"]["review"]["priceBasis"], "daily_after_hours")
        self.assertEqual(by["2026-12-22"]["review"]["ruleEpoch"], "verify_1222")
        self.assertTrue(all(h.get("priceBasisLabel") and h.get("ruleEpochLabel") for h in d["history"]))

    def test_sensitivity_pricebasis_text_follows_tag(self):
        _, d = load_fixture()
        u.tag_history_basis(d)
        for h in d["history"]:
            h.pop("sensitivity", None)
        u.attach_cohort_sensitivity(d)
        by = {h["date"]: h for h in d["history"]}
        s22 = by["2026-12-22"]["sensitivity"]
        self.assertEqual(s22.get("priceBasisTag"), "daily_after_hours")
        self.assertIn("시간외 포함 일봉 종가", s22["priceBasis"])
        self.assertIn("정규장 확정 종가 아님", s22["priceBasis"])
        s23 = by["2026-12-23"]["sensitivity"]
        self.assertEqual(s23.get("priceBasisTag"), "minute_1530")
        self.assertIn("확정종가 →", s23["priceBasis"])
        self.assertNotIn("시간외 포함", s23["priceBasis"])

    def test_tag_performance_basis_marks_backtest(self):
        _, d = load_fixture()
        out = u.tag_performance_basis(d)
        self.assertEqual(out["backtest"], "daily_after_hours")
        self.assertEqual(d["backtest"]["priceBasis"], "daily_after_hours")
        self.assertIn("시간외", d["backtest"]["priceBasisNote"])
        self.assertEqual(d["backtest"]["walkforward"]["priceBasis"], "daily_after_hours")

    def test_entry_status_above_gate_is_not_plain_entry_allowed(self):
        from datetime import date as _date, timedelta
        _, d = load_fixture()
        rows, dd = [], _date(2026, 11, 1)
        for c in [100.0] * 19 + [110.0]:
            rows.append([dd.strftime("%Y%m%d"), str(c), str(c), str(c), str(c), "100"])
            dd += timedelta(days=1)
        V.apply_track_b_profile(d, V.kospi_regime("2026-12-20", rows=rows))
        B = d["tracks"]["B"]
        self.assertEqual(B["gate"]["status"], "진입 허용")   # 기존 로직·테스트 호환
        self.assertNotEqual(B["entryStatus"], "진입 허용")
        self.assertIn("검증 전용", B["entryStatus"])
        self.assertIn("매수 금지", B["entryStatus"])

    def test_winrate_marks_daily_after_hours_basis(self):
        h = V.hist("090460") or V.hist("005930")
        if not h:
            self.skipTest("hist 캐시 없음")
        wr = V.winrate(h, 5, 10)
        if wr is None or wr.get("status") != "ok":
            self.skipTest("승률 표본 부족")
        self.assertEqual(wr.get("priceBasis"), "daily_after_hours")
        self.assertIn("시간외", wr.get("priceBasisNote") or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)