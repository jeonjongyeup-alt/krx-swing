#!/usr/bin/env python3
"""합성 장애 리허설 3종 (G13) — 2026-12-26 스윙방 #150 ④.

**격리 실행**: 임시 디렉토리 · 합성 입력 · mock 어댑터만 사용한다.
실데이터 파일 · 실제 규칙 상태(data.json riskState) · 주문 경로는 0건 접촉한다.
(규칙 상태 기계는 update_data.evaluate_risk_state 함수만 합성 dict 로 호출 — 읽기·쓰기 파일 없음)

시나리오 6종
  (a) 중단 트리거 합성 — 운영 고점 -10% → 1단계 중단(신규 진입 차단 · 보유 유지),
      전역 고점 -18% → 2단계 전량 청산(보유 0) 상태 전이 · 1단계 재개(10거래일 + 신선 시세) 확인
  (b) 낡은 원천 · 휴장일 · UTC 시간대 오류 · 경과 초과 → G11 fail-closed 차단
  (c) 동일 신호 중복 입력 → 멱등 무시(중복 저장 0건)
  (d) 해시 체인 과거 1글자 변조 → G12 변조 탐지 + append 거부
  (e) 수집 생존 신호(heartbeat) 누락/지연 → G14 경고·차단
  (f) 종이장부 대사(reconcile) 불일치 → 탐지(빈 장부 0건은 PASS)

실행: python3 tmp/stock-deploy/tools/rehearsal_sim.py [--json]
종료코드: 0 = 6/6 PASS, 1 = 하나라도 FAIL.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import experiments_chain as ec  # noqa: E402
import freshness_gate as fg  # noqa: E402
import paper_ledger as pl  # noqa: E402
import update_data as ud  # noqa: E402


# ---------------------------------------------------------------------------
# 합성 입력 (실데이터 0건 참조)
# ---------------------------------------------------------------------------
def synthetic_calendar() -> dict:
    return fg.load_krx_calendar()


def synthetic_manifest(cal: dict | None = None, **over) -> dict:
    cal = cal or synthetic_calendar()
    m = {
        "snapshot_id": "REH-20261224-TEST-001",
        "tradeDate": "2026-12-24",
        "generatedAt": "2026-12-25T20:00:00+09:00",
        "stale": False,
        "staleThresholdBusinessDays": 2,
        "krxCalendarVersion": cal["version"],
        "krxCalendar": {"version": cal["version"], "years": list(cal["years"]),
                        "holidaysCount": cal["holidaysCount"]},
    }
    m.update(over)
    return m


def synthetic_hist_source(**over) -> dict:
    h = {
        "schemaVersion": 1,
        "updatedAt": "2026-12-25T12:00:00+09:00",
        "window": {"from": "2026-12-18", "to": "2026-12-24",
                   "days": ["20261218", "20261221", "20261222", "20261223", "20261224"]},
        "days": {
            "20261224": {"checkedAt": "2026-12-25T12:00:00+09:00", "total": 100,
                         "minute_1530": 100, "fallback": 0, "incomplete": 0},
        },
        "priceRule": "확정 종가 = 네이버 분봉 1분 15:30 정규장 가격",
    }
    h.update(over)
    return h


def synthetic_derived(**over) -> dict:
    d = {"sourceSnapshotId": "REH-20261224-TEST-001", "baseDate": "2026-12-24",
         "generatedAt": "2026-12-25T20:00:00+09:00", "krxCalendarVersion": fg.load_krx_calendar()["version"]}
    d.update(over)
    return d


# ---------------------------------------------------------------------------
# (a) 중단 트리거 · mock 브로커
# ---------------------------------------------------------------------------
class MockBroker:
    """주문 경로 없는 mock 어댑터 — 상태 전이에 따라 진입 차단/전량 청산만 기록."""

    def __init__(self, positions: dict[str, float], halt_state: str = "normal"):
        self.positions = dict(positions)
        self.halt_state = halt_state
        self.fills: list[dict] = []
        self.blocked_entries: list[str] = []

    def sync_state(self, halt_state: str, price_map: dict[str, float], as_of: str) -> dict:
        """상태 머신 결과를 반영: stage1 = 신규 진입 중단(보유 유지) · stage2 = 전량 청산."""
        before = self.halt_state
        self.halt_state = halt_state
        liquidated = {}
        if halt_state == "stage2" and before != "stage2":
            for code, qty in list(self.positions.items()):
                px = float(price_map.get(code, 0.0))
                self.fills.append({"date": as_of, "code": code, "qty": qty, "price": px,
                                   "side": "sell", "reason": "stage2_halt_전량청산"})
                liquidated[code] = qty
            self.positions = {}
        return {"liquidated": liquidated, "kept": dict(self.positions)}

    def enter(self, code: str, qty: int, price: float, as_of: str) -> bool:
        if self.halt_state in ("stage1", "stage2"):
            self.blocked_entries.append(f"{as_of} {code}")
            return False
        self.fills.append({"date": as_of, "code": code, "qty": qty, "price": price,
                           "side": "buy", "reason": "signal"})
        self.positions[code] = self.positions.get(code, 0) + qty
        return True


def _eval_data(base_date: str, observed_date: str, obs_hhmm: str = "15:30") -> dict:
    """규칙 상태 기계 함수에 넣을 합성 데이터 dict (파일 아님)."""
    return {
        "meta": {"baseDate": base_date},
        "quotes": {"SYN001": {"observed_at": f"{observed_date}T{obs_hhmm}:00+09:00", "price": 100}},
    }


def scenario_a_halts() -> dict:
    findings: list[str] = []
    checks: list[tuple[str, bool, str]] = []

    # 1) 2026-12-21 초기화(자산 100) — 정상 상태에서 mock 매수 1건 허용
    data = _eval_data("2026-12-21", "2026-12-21")
    broker = MockBroker({"SYN001": 10})
    r0 = ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                                now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    broker.sync_state(r0["halt_state"], {"SYN001": 100.0}, "2026-12-21")
    checks.append(("초기화 normal · 고점 100", r0["halt_state"] == "normal" and r0["peak_equity"] == 100.0 and r0["global_peak"] == 100.0, str(r0)))
    enter_ok = broker.enter("SYN002", 5, 50.0, "2026-12-21")
    checks.append(("정상 상태 mock 매수 허용", enter_ok is True and len(broker.positions) == 2, str(broker.positions)))

    # 2) 2026-12-22 자산 90.0 = 운영 고점 대비 정확히 -10% → 1단계 중단
    data = _eval_data("2026-12-22", "2026-12-22")
    # 이전 상태를 이어 받는다(evaluate_risk_state 는 data["riskState"] 가 있으면 이어감)
    # 1차 호출(초기화)
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                           now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    r1 = ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-22", "equity": 90.0},
                                now=datetime(2026, 12, 22, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    rs1 = data["riskState"]
    t1 = [t.get("type") for t in rs1.get("transitions") or []]
    checks.append(("정확히 -10.0% → 1단계 중단 발동", r1["halt_state"] == "stage1" and "stage1_trigger" in t1, f"{r1} / {t1}"))
    checks.append(("1단계 resume_eligible_after = 10거래일 뒤",
                   rs1.get("resume_eligible_after") == ud._add_business_days("2026-12-22", 10),
                   f"{rs1.get('resume_eligible_after')} vs {ud._add_business_days('2026-12-22', 10)}"))
    sync1 = broker.sync_state(r1["halt_state"], {"SYN001": 100.0, "SYN002": 50.0}, "2026-12-22")
    checks.append(("1단계: 보유 유지 · 전량 청산 없음",
                   len(sync1["liquidated"]) == 0 and len(broker.positions) == 2, str(sync1)))
    blocked = broker.enter("SYN003", 1, 10.0, "2026-12-22")
    checks.append(("1단계: 신규 진입 차단", blocked is False and "SYN003" not in broker.positions, str(broker.blocked_entries)))

    # 3) 2026-12-23 자산 82.0 = 전역 고점 100 대비 정확히 -18% → 2단계 · 전량 청산
    data = _eval_data("2026-12-23", "2026-12-23")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                           now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-22", "equity": 90.0},
                           now=datetime(2026, 12, 22, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    r2 = ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-23", "equity": 82.0, "reasonCategory": "시장 급락"},
                                now=datetime(2026, 12, 23, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    rs2 = data["riskState"]
    t2 = [t.get("type") for t in rs2.get("transitions") or []]
    checks.append(("정확히 -18.0% → 2단계 중단 발동", r2["halt_state"] == "stage2" and "stage2_trigger" in t2, f"{r2} / {t2}"))
    s2note = next((t.get("note", "") for t in rs2.get("transitions") or [] if t.get("type") == "stage2_trigger"), "")
    checks.append(("2단계 전이 사유 = 전량 청산·중단", "전량 청산" in s2note, s2note))
    checks.append(("2단계 원인 분류 기록", rs2.get("halt_reason") == "시장 급락", str(rs2.get("halt_reason"))))
    sync2 = broker.sync_state(r2["halt_state"], {"SYN001": 82.0, "SYN002": 41.0}, "2026-12-23")
    checks.append(("2단계: 보유 전량 청산(보유 0 · 매도 기록 2건)",
                   len(sync2["liquidated"]) == 2 and not broker.positions and
                   sum(1 for f in broker.fills if f.get("reason") == "stage2_halt_전량청산") == 2, str(sync2)))
    checks.append(("2단계: 신규 진입 차단", broker.enter("SYN004", 1, 10.0, "2026-12-23") is False, str(broker.blocked_entries)))

    # 4) 2단계 자동 재개 금지(manualResume 없음) · 1단계 재개(10거래일 + 신선 시세) 확인
    data = _eval_data("2027-01-12", "2027-01-12")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                           now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-22", "equity": 90.0},
                           now=datetime(2026, 12, 22, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    r3 = ud.evaluate_risk_state(data, incoming={"asOf": "2027-01-12", "equity": 92.0},
                                now=datetime(2027, 1, 12, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    rs3 = data["riskState"]
    t3 = [t.get("type") for t in rs3.get("transitions") or []]
    checks.append(("1단계: 10거래일 경과 + 신선 시세 → 재개 · 운영 고점 리셋",
                   r3["halt_state"] == "normal" and "stage1_resume" in t3 and
                   rs3.get("peak_equity") == 92.0 and rs3.get("global_peak") == 100.0 and
                   rs3.get("peak_reset_count") == 1, f"{r3} / peak {rs3.get('peak_equity')} / {t3}"))

    data = _eval_data("2026-12-23", "2026-12-23")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                           now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-22", "equity": 90.0},
                           now=datetime(2026, 12, 22, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    r4 = ud.evaluate_risk_state(data, incoming={"asOf": "2027-01-12", "equity": 82.0, "manualResume": False},
                                now=datetime(2027, 1, 12, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    checks.append(("2단계: manualResume 없이 자동 재개 금지",
                   r4["halt_state"] == "stage2" and r4["resume_blocked"] is True, str(r4)))

    # 5) 1단계: 10거래일이 지났어도 최신 관측이 기준일보다 낡으면 재개·고점 리셋 차단
    data = _eval_data("2027-01-12", "2026-12-24")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-21", "equity": 100.0},
                           now=datetime(2026, 12, 21, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    ud.evaluate_risk_state(data, incoming={"asOf": "2026-12-22", "equity": 90.0},
                           now=datetime(2026, 12, 22, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    r5 = ud.evaluate_risk_state(data, incoming={"asOf": "2027-01-12", "equity": 95.0},
                                now=datetime(2027, 1, 12, 18, 0, tzinfo=KST), snapshot_id="REH-SNAP")
    rs5 = data["riskState"]
    checks.append(("1단계: 낡은 시세면 재개 차단(resume_blocked·stale_quotes) · 고점 리셋 없음",
                   r5["halt_state"] == "stage1" and r5["resume_blocked"] is True and
                   rs5.get("resume_guard", {}).get("reason") == "stale_quotes" and rs5.get("peak_reset_count") == 0, str(r5)))

    bad = [c for c in checks if not c[1]]
    for n, ok, d in checks:
        if not ok:
            findings.append(f"{n}: {d}")
    return {"id": "a", "name": "(a) -10%/-18% 중단 트리거 합성 → 1단계 중단 · 2단계 전량 청산",
            "ok": not bad, "passed": len(checks) - len(bad), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(bad)}/{len(checks)} 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
# (b) G11 fail-closed
# ---------------------------------------------------------------------------
def scenario_b_freshness() -> dict:
    cal = synthetic_calendar()
    now_ok = datetime(2026, 12, 25, 21, 0, tzinfo=KST)
    manifest = synthetic_manifest(cal)
    hs = synthetic_hist_source()
    base = synthetic_derived()
    checks: list[tuple[str, bool, str]] = []

    r = fg.validate_derived(base, manifest, hs, now=now_ok, cal=cal)
    checks.append(("합성 정상 입력 → 통과(fresh)", r["ok"] is True and r["status"] == "fresh", str(r["messages"])))

    # 낡은 원천 스냅샷
    r = fg.validate_derived(synthetic_derived(sourceSnapshotId="REH-20261223-TEST-000"), manifest, hs, now=now_ok, cal=cal)
    checks.append(("sourceSnapshotId 불일치 → 차단(source_snapshot_mismatch)",
                   r["ok"] is False and r["blocked"] is True and "source_snapshot_mismatch" in r["reasons"], str(r["reasons"])))
    # 파생이 원천보다 낡음
    r = fg.validate_derived(synthetic_derived(generatedAt="2026-12-25T10:00:00+09:00"), manifest, hs, now=now_ok, cal=cal)
    checks.append(("파생 generatedAt < 원천 → 차단(derived_older_than_source)",
                   r["ok"] is False and "derived_older_than_source" in r["reasons"], str(r["reasons"])))
    # 원천 hist_source 가 파생 기준일보다 낡음
    stale_hs = synthetic_hist_source(window={"from": "2026-12-18", "to": "2026-12-23",
                                            "days": ["20261218", "20261221", "20261222", "20261223"]})
    r = fg.validate_derived(base, manifest, stale_hs, now=now_ok, cal=cal)
    checks.append(("hist_source window.to 어긋남 → 차단(hist_source_window_to_mismatch)",
                   r["ok"] is False and "hist_source_window_to_mismatch" in r["reasons"], str(r["reasons"])))
    # 휴장일(2026-12-25 성탄절)
    hol_m = synthetic_manifest(cal, tradeDate="2026-12-25", generatedAt="2026-12-25T20:00:00+09:00")
    r = fg.validate_derived(synthetic_derived(baseDate="2026-12-25", generatedAt="2026-12-25T21:00:00+09:00"),
                            hol_m, hs, now=now_ok, cal=cal)
    checks.append(("휴장일(12-25) → 차단(krx_holiday)",
                   r["ok"] is False and any("krx_holiday" in x for x in r["reasons"]), str(r["reasons"])))
    # 주말(2026-12-26)
    wk_m = synthetic_manifest(cal, tradeDate="2026-12-26", generatedAt="2026-12-26T20:00:00+09:00")
    r = fg.validate_derived(synthetic_derived(baseDate="2026-12-26", generatedAt="2026-12-26T21:00:00+09:00"),
                            wk_m, hs, now=datetime(2026, 12, 26, 22, 0, tzinfo=KST), cal=cal)
    checks.append(("주말(12-26) → 차단(krx_holiday_weekend)",
                   r["ok"] is False and any("krx_holiday_weekend" in x for x in r["reasons"]), str(r["reasons"])))
    # UTC 시간대 오류 (파생)
    r = fg.validate_derived(synthetic_derived(generatedAt="2026-12-25T11:00:00Z"), manifest, hs, now=now_ok, cal=cal)
    checks.append(("파생 generatedAt UTC(Z) → 차단(timezone_not_kst)",
                   r["ok"] is False and "derived_generated_timezone_not_kst" in r["reasons"], str(r["reasons"])))
    # 시간대 표기 없음(naive)
    r = fg.validate_derived(synthetic_derived(generatedAt="2026-12-25T20:00:00"), manifest, hs, now=now_ok, cal=cal)
    checks.append(("파생 generatedAt 시간대 표기 없음 → 차단(timezone_missing)",
                   r["ok"] is False and "derived_generated_timezone_missing" in r["reasons"], str(r["reasons"])))
    # UTC 시간대 오류 (원천 manifest)
    utc_m = synthetic_manifest(cal, generatedAt="2026-12-25T11:00:00+00:00")
    r = fg.validate_derived(base, utc_m, hs, now=now_ok, cal=cal)
    checks.append(("원천 generatedAt UTC(+00:00) → 차단(timezone_not_kst)",
                   r["ok"] is False and "manifest_generated_timezone_not_kst" in r["reasons"], str(r["reasons"])))
    # 필수 필드 누락
    d_missing = dict(base); d_missing.pop("sourceSnapshotId")
    r = fg.validate_derived(d_missing, manifest, hs, now=now_ok, cal=cal)
    checks.append(("sourceSnapshotId 누락 → 차단(derived_source_snapshot_missing)",
                   r["ok"] is False and "derived_source_snapshot_missing" in r["reasons"], str(r["reasons"])))
    # 경과 초과(낡은 데이터)
    r = fg.validate_derived(base, manifest, hs, now=datetime(2027, 1, 5, 9, 0, tzinfo=KST), cal=cal)
    checks.append(("기준일 뒤 매매거래일 2일 초과 → 차단(data_age_exceeded)",
                   r["ok"] is False and "data_age_exceeded" in r["reasons"], str(r["reasons"])))
    # 달력 메타 변조(휴장일 수 불일치)
    tam = synthetic_manifest(cal)
    tam["krxCalendar"] = dict(tam["krxCalendar"], holidaysCount=25)
    r = fg.validate_derived(base, tam, hs, now=now_ok, cal=cal)
    checks.append(("KRX 달력 메타 휴장일 수 불일치 → 차단(calendar_holidays_count_mismatch)",
                   r["ok"] is False and "calendar_holidays_count_mismatch" in r["reasons"], str(r["reasons"])))
    # history 휴장일 행
    r = fg.validate_derived(base, manifest, hs, now=now_ok, cal=cal,
                            history=[{"date": "2026-12-24", "evalDate": "2026-12-25"}])
    checks.append(("history evalDate 가 휴장일 → 차단",
                   r["ok"] is False and any("history_eval_date_krx_holiday" in x for x in r["reasons"]), str(r["reasons"])))

    bad = [c for c in checks if not c[1]]
    findings = [f"{n}: {d}" for n, ok, d in checks if not ok]
    return {"id": "b", "name": "(b) 낡은 원천 · 휴장일 · UTC 시간대 오류 → G11 fail-closed 차단",
            "ok": not bad, "passed": len(checks) - len(bad), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(bad)}/{len(checks)} 차단 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
# (c) 동일 신호 중복 입력 — 멱등 무시
# ---------------------------------------------------------------------------
class IdempotentSignalSink:
    """합성 신호 저장소(mock) — 같은 신호 키는 한 번만 저장하고 중복은 무시한다."""

    KEY_FIELDS = ("track", "code", "signalDate", "ruleEpoch")

    def __init__(self, path: str):
        self.path = path
        self.records: dict[str, dict] = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if s:
                        r = json.loads(s)
                        self.records[r["key"]] = r

    @classmethod
    def signal_key(cls, sig: dict) -> str:
        raw = "|".join(str(sig.get(k, "")) for k in cls.KEY_FIELDS)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def payload_hash(sig: dict) -> str:
        blob = json.dumps(sig, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def put(self, sig: dict) -> str:
        key = self.signal_key(sig)
        ph = self.payload_hash(sig)
        if key in self.records:
            if self.records[key]["payloadHash"] == ph:
                return "duplicate_ignored"
            return "conflict_rejected"
        rec = {"key": key, "payloadHash": ph, "signal": sig}
        self.records[key] = rec
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        return "stored"

    def line_count(self) -> int:
        if not os.path.exists(self.path):
            return 0
        with open(self.path, encoding="utf-8") as f:
            return sum(1 for x in f if x.strip())


def scenario_c_duplicate_signal(tmp: str) -> dict:
    checks: list[tuple[str, bool, str]] = []
    path = os.path.join(tmp, "signal_sink.jsonl")
    sink = IdempotentSignalSink(path)
    sig = {"track": "B", "code": "SYN001", "name": "합성종목", "signalDate": "2026-12-24",
           "ruleEpoch": "verify_1222", "close": 100, "target": 110, "stop": 93}
    r1 = sink.put(sig)
    r2 = sink.put(dict(sig))                     # 동일 신호 재입력
    r3 = IdempotentSignalSink(path).put(dict(sig))  # 재시작(디스크 재로드) 뒤 재입력
    checks.append(("첫 신호 저장(stored)", r1 == "stored", r1))
    checks.append(("동일 신호 재입력 → 멱등 무시(duplicate_ignored)", r2 == "duplicate_ignored" and r3 == "duplicate_ignored", f"{r2}/{r3}"))
    checks.append(("중복 저장 0건 — 줄 수 1", sink.line_count() == 1, str(sink.line_count())))
    # 같은 키인데 내용이 다르면 조용히 덮지 않고 충돌로 거부
    conflict = dict(sig, close=999)
    rc = sink.put(conflict)
    checks.append(("같은 키·다른 내용 → 덮어쓰지 않고 충돌 거부(conflict_rejected)",
                   rc == "conflict_rejected" and sink.line_count() == 1 and sink.records[IdempotentSignalSink.signal_key(sig)]["signal"]["close"] == 100, rc))
    # 다른 날짜 신호는 별개로 저장
    sig2 = dict(sig, signalDate="2026-12-23")
    r4 = sink.put(sig2)
    checks.append(("다른 signalDate 는 다른 신호로 저장", r4 == "stored" and sink.line_count() == 2, f"{r4}/{sink.line_count()}"))
    bad = [c for c in checks if not c[1]]
    findings = [f"{n}: {d}" for n, ok, d in checks if not ok]
    return {"id": "c", "name": "(c) 동일 신호 중복 입력 → 멱등 무시(중복 저장 0건)",
            "ok": not bad, "passed": len(checks) - len(bad), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(bad)}/{len(checks)} 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
# (d) 해시 체인 변조 탐지
# ---------------------------------------------------------------------------
def scenario_d_chain_tamper(tmp: str) -> dict:
    checks: list[tuple[str, bool, str]] = []
    path = os.path.join(tmp, "chain.jsonl")
    specs = [
        {"id": "EXP-001", "status": "rejected", "summary": "합성 실험 1 — 기각"},
        {"id": "EXP-002", "status": "pending", "summary": "합성 실험 2 — 보류"},
        {"id": "OBS-001", "status": "frozen", "summary": "합성 관찰 1 — 동결"},
    ]
    entries = ec.build_chain(specs, code_commit="0000000", snapshot_id="REH-SNAP",
                             recorded_at="2026-12-26T12:00:00+09:00")
    ec.write_chain(entries, path)
    checks.append(("합성 체인 3건 verify_chain PASS", ec.verify_chain(ec.load_chain(path)) == [], str(ec.verify_chain(ec.load_chain(path))[:2])))

    # 과거 항목(2번째 줄) 1글자 변조
    raw = open(path, encoding="utf-8").read().splitlines()
    line2 = raw[1]
    idx = line2.find("합성 실험 2")
    assert idx >= 0
    tampered = line2[:idx] + ("합성 실험 3" if line2[idx:idx + 6] != "합성 실험 3" else "합성 실험 4") + line2[idx + 6:]
    # 정확히 1글자만 바꾼다: '2' → '9'
    j = line2.find("실험 2")
    tampered = line2[:j + 3] + "9" + line2[j + 4:]
    checks.append(("변조 줄이 원본과 정확히 1글자 차이", tampered != line2 and sum(a != b for a, b in zip(tampered, line2)) == 1, f"{line2[:40]}…"))
    raw[1] = tampered
    tpath = os.path.join(tmp, "chain_tampered.jsonl")
    with open(tpath, "w", encoding="utf-8") as f:
        f.write("\n".join(raw) + "\n")
    t_entries = ec.load_chain(tpath)
    errs = ec.verify_chain(t_entries)
    checks.append(("1글자 변조 → entryHash 불일치 탐지", any("entryHash 불일치" in e for e in errs), str(errs[:3])))
    checks.append(("verify_chain FAIL(오류 목록 비어 있지 않음)", len(errs) > 0, str(len(errs))))

    # 2차 변조: 내용 1글자 + 그 항목 entryHash 를 재계산해 덮어써도 다음 항목 prevHash 와 절단
    relinked = json.loads(json.dumps(ec.load_chain(path)))
    relinked[1]["summary"] = relinked[1]["summary"].replace("2", "9", 1)
    relinked[1]["entryHash"] = ec.compute_entry_hash(relinked[1])
    errs2 = ec.verify_chain(relinked)
    checks.append(("entryHash 재계산 변조 → 다음 항목 prevHash 절단 탐지", any("prevHash 절단" in e for e in errs2), str(errs2[:3])))

    # 변조된 체인에 append 시도 → 거부
    rejected = False
    try:
        ec.append_experiment(tpath, id="EXP-003", status="rejected", summary="합성 실험 3 — 기각",
                             code_commit="0000000", snapshot_id="REH-SNAP", recorded_at="2026-12-26T12:05:00+09:00")
    except ec.ChainError:
        rejected = True
    checks.append(("변조된 체인은 append 거부", rejected, str(rejected)))

    # 정상 체인 append-only: 기존 prefix 불변 + 새 항목 체인 연결
    before = ec.load_chain(path)
    new = ec.append_experiment(path, id="EXP-002", status="adopted", summary="합성 실험 2 — v2 채택",
                               version=2, code_commit="0000000", snapshot_id="REH-SNAP",
                               recorded_at="2026-12-26T12:10:00+09:00")
    after = ec.load_chain(path)
    checks.append(("정상 append — 기존 3건 1바이트도 불변",
                   ec.verify_append_only(before, after) == [] and ec.verify_chain(after) == [], str(ec.verify_append_only(before, after))))
    checks.append(("정상 append — 같은 id 새 version(EXP-002 v2) 허용 · seq 4 · prevHash = 직전 entryHash",
                   new["seq"] == 4 and new["prevHash"] == before[-1]["entryHash"] and new["version"] == 2, f"{new['seq']}/{new['prevHash'][:12]}"))
    # 같은 id·같은 version 재append 는 거부
    dup_rej = False
    try:
        ec.append_experiment(path, id="EXP-002", status="adopted", summary="중복 version", version=2,
                             code_commit="0000000", snapshot_id="REH-SNAP")
    except ec.ChainError:
        dup_rej = True
    checks.append(("같은 id·같은 version 재append 거부", dup_rej, str(dup_rej)))

    bad = [c for c in checks if not c[1]]
    findings = [f"{n}: {d}" for n, ok, d in checks if not ok]
    return {"id": "d", "name": "(d) 해시 체인 과거 1글자 변조 → G12 변조 탐지 · append 거부",
            "ok": not bad, "passed": len(checks) - len(bad), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(bad)}/{len(checks)} 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
# (e) heartbeat 누락/지연
# ---------------------------------------------------------------------------
def scenario_e_heartbeat() -> dict:
    cal = synthetic_calendar()
    m = synthetic_manifest(cal)
    hs = synthetic_hist_source()
    now_ok = datetime(2026, 12, 25, 21, 0, tzinfo=KST)
    checks: list[tuple[str, bool, str]] = []

    r = fg.check_heartbeat(m, hs, now=now_ok, cal=cal)
    checks.append(("합성 정상 생존 신호 → alive", r["ok"] is True and r["status"] == "alive", str(r["messages"])))

    hs_missing = synthetic_hist_source()
    hs_missing.pop("updatedAt")
    r = fg.check_heartbeat(m, hs_missing, now=now_ok, cal=cal)
    checks.append(("updatedAt 누락 → 차단(heartbeat_updated_missing)",
                   r["ok"] is False and "heartbeat_updated_missing" in r["reasons"], str(r["reasons"])))

    hs_utc = synthetic_hist_source(updatedAt="2026-12-25T03:00:00Z")
    r = fg.check_heartbeat(m, hs_utc, now=now_ok, cal=cal)
    checks.append(("updatedAt UTC(Z) → 차단(timezone_not_kst)",
                   r["ok"] is False and "heartbeat_updated_timezone_not_kst" in r["reasons"], str(r["reasons"])))

    # 지연: 기준일 12-24 뒤 매매거래일 4일 경과(12-28·29·30·1-4) > 허용 2일
    r = fg.check_heartbeat(m, hs, now=datetime(2027, 1, 4, 10, 0, tzinfo=KST), cal=cal)
    checks.append(("수집 지연(4거래일 경과 > 허용 2일) → 차단(heartbeat_delayed)",
                   r["ok"] is False and "heartbeat_delayed" in r["reasons"], f"{r['reasons']} missed={r.get('missedTradingDays')}"))

    hs_zero = synthetic_hist_source(days={"20261224": {"checkedAt": "2026-12-25T12:00:00+09:00", "total": 0}})
    r = fg.check_heartbeat(m, hs_zero, now=now_ok, cal=cal)
    checks.append(("기준일 수집 0건 → 차단(heartbeat_zero_total)",
                   r["ok"] is False and "heartbeat_zero_total" in r["reasons"], str(r["reasons"])))

    hs_win = synthetic_hist_source(window={"from": "2026-12-18", "to": "2026-12-23",
                                           "days": ["20261218", "20261221", "20261222", "20261223"]})
    r = fg.check_heartbeat(m, hs_win, now=now_ok, cal=cal)
    checks.append(("생존 신호 기준일 어긋남 → 차단(heartbeat_window_mismatch)",
                   r["ok"] is False and "heartbeat_window_mismatch" in r["reasons"], str(r["reasons"])))

    hs_early = synthetic_hist_source(updatedAt="2026-12-24T10:00:00+09:00")
    r = fg.check_heartbeat(m, hs_early, now=now_ok, cal=cal)
    checks.append(("장 마감(15:30) 전 수집 시각 → 차단(heartbeat_before_close)",
                   r["ok"] is False and "heartbeat_before_close" in r["reasons"], str(r["reasons"])))

    bad = [c for c in checks if not c[1]]
    findings = [f"{n}: {d}" for n, ok, d in checks if not ok]
    return {"id": "e", "name": "(e) 수집 생존 신호(heartbeat) 누락·지연 → G14 차단",
            "ok": not bad, "passed": len(checks) - len(bad), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(bad)}/{len(checks)} 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
# (f) 종이장부 대사(reconcile) 불일치
# ---------------------------------------------------------------------------
def scenario_f_reconcile(tmp: str) -> dict:
    checks: list[tuple[str, bool, str]] = []

    # 빈 장부 0건 PASS
    r0 = pl.reconcile([], history=[], as_of="2026-12-24")
    checks.append(("빈 장부 0건 → reconcile PASS", r0["ok"] is True and r0["n"] == 0 and r0["empty"] is True, str(r0)))

    history = [{
        "date": "2026-12-23",
        "tracks": {"A": {"picks": [{"code": "SYN001", "name": "합성종목", "close": 100}]}, "B": {"picks": []}},
    }]
    lpath = os.path.join(tmp, "paper_ledger.jsonl")
    pl.init_ledger(lpath, overwrite=True)
    rec = pl.make_entry(track="A", code="SYN001", name="합성종목", signal_date="2026-12-23",
                        calc_time="2026-12-23T17:55:00+09:00", entry_date="2026-12-24",
                        entry_time="2026-12-24T09:02:00+09:00", entry_ref_price=100.0,
                        memo="합성 리허설")
    pl.append_entry(rec, lpath)
    pl.close_entry(rec["id"], exit_date="2026-12-26", exit_price=105.0, exit_reason="target", path=lpath)
    entries = pl.load_ledger(lpath)
    r_ok = pl.reconcile(entries, history=history, as_of="2026-12-24")
    checks.append(("정상 장부 1건 ↔ history 대조 → PASS", r_ok["ok"] is True and r_ok["closed"] == 1, str(r_ok["issues"])))

    # 수익률 불일치(청산가/기준가 재계산과 기록값 차이)
    bad = json.loads(json.dumps(entries))
    bad[0]["grossReturnPct"] = round(bad[0]["grossReturnPct"] + 1.5, 4)
    r_bad = pl.reconcile(bad, history=history, as_of="2026-12-24")
    checks.append(("grossReturnPct 변조 → 불일치 탐지",
                   r_bad["ok"] is False and any("grossReturnPct" in x for x in r_bad["issues"]), str(r_bad["issues"][:2])))

    # 고아 거래(history 추천에 없는 종목)
    orphan = json.loads(json.dumps(entries))
    orphan[0]["code"] = "SYN999"
    r_or = pl.reconcile(orphan, history=history, as_of="2026-12-24")
    checks.append(("history 추천에 없는 종목 → 고아 거래 탐지",
                   r_or["ok"] is False and any("추천에 SYN999 없음" in x for x in r_or["issues"]), str(r_or["issues"][:2])))

    # 중복 id
    dup = json.loads(json.dumps(entries)) * 2
    r_dup = pl.reconcile(dup, history=history, as_of="2026-12-24")
    checks.append(("중복 id → 탐지", r_dup["ok"] is False and any("중복 id" in x for x in r_dup["issues"]), str(r_dup["issues"][:2])))

    # 미래 거래(진입일 > 기준일)
    r_fut = pl.reconcile(entries, history=history, as_of="2026-12-23")
    checks.append(("진입일 > 기준일(미래 거래) → 탐지",
                   r_fut["ok"] is False and any("미래 거래" in x for x in r_fut["issues"]), str(r_fut["issues"][:2])))

    badc = [c for c in checks if not c[1]]
    findings = [f"{n}: {d}" for n, ok, d in checks if not ok]
    return {"id": "f", "name": "(f) 종이장부 대사(reconcile) 불일치 → 탐지(빈 장부 0건 PASS)",
            "ok": not badc, "passed": len(checks) - len(badc), "total": len(checks),
            "checks": [{"name": n, "ok": ok, "detail": d if not ok else ""} for n, ok, d in checks],
            "findings": findings,
            "detail": f"{len(checks) - len(badc)}/{len(checks)} 확인" + ((" — " + " / ".join(findings[:3])) if findings else "")}


# ---------------------------------------------------------------------------
def run_all() -> dict:
    """임시 디렉토리에서 6개 시나리오 격리 실행 → {ok, scenarios[], passed, total}."""
    with tempfile.TemporaryDirectory(prefix="krx-rehearsal-") as tmp:
        scenarios = [
            scenario_a_halts(),
            scenario_b_freshness(),
            scenario_c_duplicate_signal(tmp),
            scenario_d_chain_tamper(tmp),
            scenario_e_heartbeat(),
            scenario_f_reconcile(tmp),
        ]
    bad = [s for s in scenarios if not s["ok"]]
    return {
        "schemaVersion": "rehearsal-sim-v1",
        "isolated": True,
        "realDataTouched": 0,
        "ok": not bad,
        "passed": len(scenarios) - len(bad),
        "total": len(scenarios),
        "scenarios": scenarios,
        "detail": f"합성 리허설 {len(scenarios) - len(bad)}/{len(scenarios)} PASS (임시 디렉토리 · 합성 입력 · mock 어댑터 · 실데이터 0건 접촉)",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="합성 장애 리허설 6종 (격리 실행)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = run_all()
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for s in res["scenarios"]:
            print(f"[{'PASS' if s['ok'] else 'FAIL'}] ({s['id']}) {s['name']} — {s['detail']}")
            for c in s.get("checks") or []:
                if not c["ok"]:
                    print(f"       ✗ {c['name']} :: {c['detail'][:300]}")
        print(f"\n===== {res['detail']} =====")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
