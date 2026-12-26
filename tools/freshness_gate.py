#!/usr/bin/env python3
"""원천-파생 신선도 게이트 (G11) + 수집 성공 생존 신호 heartbeat (G14) — 2026-12-26 스윙방 #150 ③.

목적
  파생 데이터·캐시(배포 `data.json` · `data.js` 내장 manifest · 중간 산출물)가 원천
  (`manifest.json` · `work/quant/data/hist_source.json`)보다 낡거나 어긋난 채로
  계산·검증·표시되는 것을 **fail-closed** 로 막는다(낡은 캐시 오보 사례 대응).

검사 항목 (파생 레코드 — `sourceSnapshotId` · `baseDate` · `generatedAt` · KRX 달력)
  1) 원천 manifest 정합 — snapshot_id · tradeDate(거래일) · generatedAt(KST +09:00) ·
     krxCalendar 메타(버전·연도·휴장일 수)가 정본 KRX 달력과 일치
  2) 파생 레코드 — `sourceSnapshotId` == manifest.snapshot_id,
     `baseDate` == manifest.tradeDate 이고 KRX 매매거래일(주말·휴장일·달력 범위 밖 차단),
     `generatedAt` 은 **명시적 KST(+09:00)** 만 허용(UTC `Z`/`+00:00`·오프셋 없음 거부),
     파생 generatedAt 이 원천보다 앞서지 않음, 미래 시각 아님
  3) hist_source 정합 — updatedAt(KST) · window.to == baseDate · window.days 에 baseDate 포함 ·
     window 의 모든 날짜가 매매거래일 · 일별 checkedAt(KST) · total > 0
  4) 경과 신선도 — baseDate 이후 지난 매매거래일 수가 manifest.staleThresholdBusinessDays 이하
  5) history 달력 — history.date / evalDate 가 모두 KRX 매매거래일이고 evalDate ≤ baseDate

heartbeat (G14)
  수집 성공 생존 신호 = `hist_source.json` 의 updatedAt + 기준일 checkedAt + manifest.generatedAt.
  누락 · KST 아님 · 장 마감(15:30) 전 · 게시가 수집보다 앞섬 · 미래 시각 · 오래된 생존 신호(지연)면 차단.

실행:
  python3 tmp/stock-deploy/tools/freshness_gate.py            # 배포본 검사
  python3 tmp/stock-deploy/tools/freshness_gate.py --json
  python3 tmp/stock-deploy/tools/freshness_gate.py --heartbeat
종료코드: 0 = 신선(통과), 1 = 차단(FAIL-CLOSED).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = "freshness-gate-v1"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?$")
FUTURE_TOLERANCE_SEC = 300          # 5분 — 시계 오차 허용
DEFAULT_MAX_AGE_BDAYS = 2           # manifest.staleThresholdBusinessDays 기본값과 동일

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import update_data as ud  # noqa: E402  (KRX 휴장일·달력 버전 정본 상수만 사용)


# ---------------------------------------------------------------------------
# 시간대 · 달력
# ---------------------------------------------------------------------------
def parse_kst_strict(value) -> tuple[datetime | None, str | None]:
    """ISO-8601 타임스탬프를 **KST(+09:00) 명시** 형식만 허용해 파싱.

    반환 (datetime|None, 오류코드|None). 오류코드:
      missing_timestamp · invalid_timestamp_format · timezone_missing · timezone_not_kst
    UTC(`Z` · `+00:00`)나 오프셋 없는 값은 통과하지 않는다(시간대 오류 → fail-closed).
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "missing_timestamp"
    if not isinstance(value, str):
        return None, "invalid_timestamp_format"
    s = value.strip()
    m = TS_RE.fullmatch(s)
    if not m:
        return None, "invalid_timestamp_format"
    off = m.group(3)
    if off is None:
        return None, "timezone_missing"
    if off != "+09:00":
        # UTC(Z·+00:00) 또는 다른 오프셋 — KST(+09:00) 표기가 아님
        return None, "timezone_not_kst"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None, "invalid_timestamp_format"
    if dt.utcoffset() != timedelta(hours=9):
        return None, "timezone_not_kst"
    return dt.astimezone(KST), None


def load_krx_calendar() -> dict:
    """정본 KRX 달력(update_data.py 상수) — 버전 · 연도 · 휴장일 목록 · 특별 개장."""
    return {
        "version": ud.KRX_CALENDAR_VERSION,
        "years": list(ud.KRX_CALENDAR_YEARS),
        "holidays": sorted(ud.KRX_HOLIDAYS),
        "holidaysCount": len(ud.KRX_HOLIDAYS),
        "specialOpen": dict(ud.KRX_SPECIAL_OPEN),
    }


def is_trading_day(d: date, cal: dict | None = None) -> tuple[bool, str]:
    """(매매거래일 여부, 사유코드) — 주말 · 휴장일 · 달력 범위 밖 차단."""
    cal = cal or load_krx_calendar()
    if d.year not in cal["years"]:
        return False, "calendar_out_of_range"
    if d.weekday() >= 5:
        return False, "krx_holiday_weekend"
    if d.isoformat() in cal["holidays"]:
        return False, "krx_holiday"
    return True, "ok"


def trading_day_check(date_str, cal: dict | None = None) -> dict:
    """날짜 문자열(YYYY-MM-DD)이 KRX 매매거래일인지 검사 → {ok, code, message}."""
    cal = cal or load_krx_calendar()
    if not isinstance(date_str, str) or not DATE_RE.fullmatch(date_str):
        return {"ok": False, "code": "invalid_date", "message": f"날짜 형식 오류: {date_str!r}"}
    try:
        d = date.fromisoformat(date_str)
    except ValueError:
        return {"ok": False, "code": "invalid_date", "message": f"날짜 형식 오류: {date_str!r}"}
    ok, code = is_trading_day(d, cal)
    if ok:
        sp = (cal.get("specialOpen") or {}).get(date_str)
        msg = f"{date_str} KRX 매매거래일" + (f" (특별 개장 {sp} — 개장 시각 변경)" if sp else "")
        return {"ok": True, "code": "ok", "message": msg}
    if code == "calendar_out_of_range":
        return {"ok": False, "code": code,
                "message": f"{date_str} — KRX 달력({cal['version']}) 범위 밖 연도({d.year}) · 휴장일 미반영"}
    if code == "krx_holiday_weekend":
        return {"ok": False, "code": code, "message": f"{date_str} 토·일 — KRX 휴장일(주말) · 거래일 아님"}
    return {"ok": False, "code": code, "message": f"{date_str} KRX 휴장일 — 거래일 아님"}


def norm_day(value) -> str:
    """날짜 문자열 정규화 — hist_source window.days 의 `YYYYMMDD` 를 `YYYY-MM-DD` 로."""
    s = str(value or "").strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
    return s


def missed_trading_days(base_date: str, now_date: date, cal: dict | None = None) -> int:
    """base_date 다음 날부터 now_date 까지(양끝 제외 아님 · base 제외, now 포함) 지난 매매거래일 수."""
    cal = cal or load_krx_calendar()
    try:
        d = date.fromisoformat(str(base_date))
    except ValueError:
        return 0
    n = 0
    cur = d + timedelta(days=1)
    while cur <= now_date:
        if is_trading_day(cur, cal)[0]:
            n += 1
        cur += timedelta(days=1)
    return n


def calendar_meta_errors(manifest: dict, cal: dict | None = None) -> list[dict]:
    """manifest.krxCalendar 메타(버전 · 연도 · 휴장일 수)와 정본 KRX 달력 대조."""
    cal = cal or load_krx_calendar()
    errs: list[dict] = []
    mk = (manifest or {}).get("krxCalendar")
    top_ver = (manifest or {}).get("krxCalendarVersion")
    if top_ver is not None and top_ver != cal["version"]:
        errs.append({"code": "calendar_version_mismatch",
                     "message": f"manifest.krxCalendarVersion {top_ver!r} ≠ 정본 {cal['version']!r}"})
    if not isinstance(mk, dict) or not mk:
        errs.append({"code": "calendar_meta_missing", "message": "manifest.krxCalendar 메타 없음"})
        return errs
    if mk.get("version") != cal["version"]:
        errs.append({"code": "calendar_version_mismatch",
                     "message": f"krxCalendar.version {mk.get('version')!r} ≠ 정본 {cal['version']!r}"})
    years = mk.get("years")
    if not isinstance(years, list) or [int(y) for y in years] != list(cal["years"]):
        errs.append({"code": "calendar_years_mismatch",
                     "message": f"krxCalendar.years {years!r} ≠ 정본 {cal['years']!r}"})
    if mk.get("holidaysCount") != cal["holidaysCount"]:
        errs.append({"code": "calendar_holidays_count_mismatch",
                     "message": f"krxCalendar.holidaysCount {mk.get('holidaysCount')!r} ≠ 정본 {cal['holidaysCount']} (달력 개정·변조)"})
    return errs


# ---------------------------------------------------------------------------
# 원천-파생 대조 (G11)
# ---------------------------------------------------------------------------
def _ts_error(err: str, label: str) -> dict:
    if err == "missing_timestamp":
        return {"code": f"{label}_missing", "message": f"{label} 누락"}
    if err == "timezone_missing":
        return {"code": f"{label}_timezone_missing", "message": f"{label} 에 시간대(+09:00 KST) 표기가 없음"}
    if err == "timezone_not_kst":
        return {"code": f"{label}_timezone_not_kst",
                "message": f"{label} 가 KST(+09:00) 표기가 아님 — UTC·다른 오프셋 거부(시간대 오류)"}
    return {"code": f"{label}_invalid", "message": f"{label} 형식 오류: {err}"}


def validate_derived(derived: dict, manifest: dict, hist_source: dict, *,
                     now: datetime | None = None, cal: dict | None = None,
                     max_age_business_days: int | None = None,
                     history: list[dict] | None = None) -> dict:
    """파생 레코드 vs 원천(manifest.json · hist_source.json) 대조 — fail-closed.

    반환: {ok, blocked, failClosed, status, reasons[], messages[], checks{}, detail}
    """
    cal = cal or load_krx_calendar()
    errs: list[dict] = []
    checks: dict[str, dict] = {}

    def fail(code: str, message: str, check_key: str | None = None, detail=None):
        errs.append({"code": code, "message": message})
        if check_key:
            checks.setdefault(check_key, {"ok": False, "errors": []})
            checks[check_key]["ok"] = False
            checks[check_key]["errors"].append(code)
            if detail is not None:
                checks[check_key]["detail"] = detail

    def ok(key: str, detail=None):
        rec = checks.setdefault(key, {"ok": True, "errors": []})
        rec["ok"] = rec["ok"] and not rec["errors"]
        if detail is not None:
            rec["detail"] = detail

    derived = derived if isinstance(derived, dict) else {}
    manifest = manifest if isinstance(manifest, dict) else None
    hist_source = hist_source if isinstance(hist_source, dict) else None
    now_dt = None
    if now is not None:
        now_dt = now if isinstance(now, datetime) else datetime.fromisoformat(str(now))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=KST)

    # ---- 1) 원천 manifest
    m_snap = m_trade = None
    m_gen = None
    if not manifest:
        fail("manifest_missing", "원천 manifest.json 없음", "manifest")
    else:
        m_snap = manifest.get("snapshot_id")
        m_trade = str(manifest.get("tradeDate") or "")
        if not m_snap:
            fail("manifest_snapshot_missing", "manifest.snapshot_id 누락", "manifest")
        if not m_trade:
            fail("manifest_trade_date_missing", "manifest.tradeDate 누락", "manifest")
        else:
            td = trading_day_check(m_trade, cal)
            if not td["ok"]:
                fail(f"source_base_date_{td['code']}",
                     f"원천 기준일(tradeDate) {td['message']}", "manifest_calendar")
            else:
                ok("manifest_calendar", td["message"])
        m_gen, m_gen_err = parse_kst_strict(manifest.get("generatedAt"))
        if m_gen_err:
            e = _ts_error(m_gen_err, "manifest_generated")
            fail(e["code"], f"원천 {e['message']}", "manifest")
        elif m_trade and DATE_RE.fullmatch(m_trade) and m_gen.date().isoformat() < m_trade:
            fail("manifest_generated_before_base",
                 f"manifest.generatedAt {m_gen.isoformat()} 이 기준일 {m_trade} 보다 앞섬", "manifest")
        if manifest.get("stale") is True:
            fail("manifest_marked_stale", "원천 manifest 가 stale=true 로 표시됨", "manifest")
        for ce in calendar_meta_errors(manifest, cal):
            fail(ce["code"], ce["message"], "calendar")
        ok("manifest", f"snapshot {m_snap} · tradeDate {m_trade}" if m_snap and m_trade else None)

    # ---- 2) 파생 레코드
    d_snap = derived.get("sourceSnapshotId")
    d_base = str(derived.get("baseDate") or "")
    if not d_snap:
        fail("derived_source_snapshot_missing", "파생 데이터에 sourceSnapshotId 누락", "sourceSnapshotId")
    elif manifest is not None and m_snap is not None and str(d_snap) != str(m_snap):
        fail("source_snapshot_mismatch",
             f"파생 sourceSnapshotId {d_snap!r} ≠ 원천 manifest.snapshot_id {m_snap!r}", "sourceSnapshotId")
    else:
        ok("sourceSnapshotId", f"{d_snap}")
    if not d_base:
        fail("derived_base_date_missing", "파생 데이터에 baseDate 누락", "baseDate")
    else:
        if manifest is not None and m_trade and d_base != m_trade:
            fail("base_date_mismatch",
                 f"파생 baseDate {d_base} ≠ 원천 manifest.tradeDate {m_trade}", "baseDate")
        td = trading_day_check(d_base, cal)
        if not td["ok"]:
            fail(f"base_date_{td['code']}", f"파생 baseDate — {td['message']}", "krxCalendar")
        else:
            ok("krxCalendar", td["message"])
            ok("baseDate", f"{d_base} (매매거래일)")
    d_gen_raw = derived.get("generatedAt")
    d_gen, d_gen_err = parse_kst_strict(d_gen_raw)
    if d_gen_err:
        e = _ts_error(d_gen_err, "derived_generated")
        fail(e["code"], f"파생 {e['message']}", "generatedAt")
    else:
        if m_gen is not None and d_gen < m_gen:
            fail("derived_older_than_source",
                 f"파생 generatedAt {d_gen.isoformat()} 이 원천 generatedAt {m_gen.isoformat()} 보다 낡음",
                 "generatedAt")
        if now_dt is not None and d_gen > now_dt + timedelta(seconds=FUTURE_TOLERANCE_SEC):
            fail("derived_generated_in_future",
                 f"파생 generatedAt {d_gen.isoformat()} 이 현재 시각 {now_dt.isoformat()} 보다 미래",
                 "generatedAt")
        else:
            ok("generatedAt", f"{d_gen.isoformat()} (KST +09:00)")
    dk = derived.get("krxCalendarVersion")
    if dk and dk != cal["version"]:
        fail("calendar_version_mismatch", f"파생 krxCalendarVersion {dk!r} ≠ 정본 {cal['version']!r}", "calendar")

    # ---- 3) hist_source 정합
    if not hist_source:
        fail("hist_source_missing", "원천 hist_source.json 없음", "hist_source")
    else:
        h_upd, h_err = parse_kst_strict(hist_source.get("updatedAt"))
        if h_err:
            e = _ts_error(h_err, "hist_source_updated")
            fail(e["code"], f"hist_source {e['message']}", "hist_source")
        win = hist_source.get("window") if isinstance(hist_source.get("window"), dict) else {}
        w_to = str(win.get("to") or "")
        w_from = str(win.get("from") or "")
        w_days = [norm_day(x) for x in (win.get("days") or [])]
        ref_base = d_base or m_trade or ""
        if not w_to:
            fail("hist_source_window_missing", "hist_source.window.to 누락", "hist_source")
        elif ref_base and w_to != ref_base:
            fail("hist_source_window_to_mismatch",
                 f"hist_source.window.to {w_to} ≠ 기준일 {ref_base} — 원천이 파생보다 낡음/어긋남", "hist_source")
        if w_from and w_to and w_from > w_to:
            fail("hist_source_window_invalid", f"hist_source.window.from {w_from} > to {w_to}", "hist_source")
        for ds in w_days:
            td = trading_day_check(ds, cal)
            if not td["ok"]:
                fail(f"hist_source_day_{td['code']}",
                     f"hist_source.window 날짜 오류 — {td['message']}", "hist_source_calendar")
        if ref_base:
            ymd = ref_base.replace("-", "")
            if w_days and w_days[-1] != ref_base:
                fail("hist_source_day_missing",
                     f"hist_source.window.days 마지막 {w_days[-1]!r} ≠ 기준일 {ref_base}", "hist_source")
            days = hist_source.get("days") if isinstance(hist_source.get("days"), dict) else {}
            day_rec = days.get(ymd) if isinstance(days, dict) else None
            if not isinstance(day_rec, dict):
                fail("hist_source_day_missing", f"hist_source.days 에 기준일 {ymd} 기록 없음", "hist_source")
            else:
                chk, c_err = parse_kst_strict(day_rec.get("checkedAt"))
                if c_err:
                    e = _ts_error(c_err, "hist_source_checked")
                    fail(e["code"], f"hist_source[{ymd}] {e['message']}", "hist_source")
                if not (isinstance(day_rec.get("total"), (int, float)) and day_rec.get("total") > 0):
                    fail("hist_source_day_total_zero",
                         f"hist_source[{ymd}] total={day_rec.get('total')!r} — 수집 0건", "hist_source")
                if h_upd is not None and chk is not None and chk > h_upd + timedelta(seconds=FUTURE_TOLERANCE_SEC):
                    fail("hist_source_updated_before_day",
                         f"hist_source.updatedAt {h_upd.isoformat()} 이 일별 checkedAt {chk.isoformat()} 보다 앞섬",
                         "hist_source")
        if h_upd is not None and ref_base and DATE_RE.fullmatch(ref_base):
            close_at = datetime.fromisoformat(ref_base + "T15:30:00+09:00")
            if h_upd < close_at:
                fail("hist_source_updated_before_base",
                     f"hist_source.updatedAt {h_upd.isoformat()} 이 기준일 장 마감 {close_at.isoformat()} 보다 앞섬",
                     "hist_source")
        if not any(e["code"].startswith("hist_source") for e in errs):
            ok("hist_source", f"updatedAt {h_upd.isoformat() if h_upd else '—'} · window {w_from}~{w_to} ({len(w_days)}일)")

    # ---- 4) 경과 신선도 (now 기준)
    if now_dt is not None and (d_base or m_trade):
        ref_base = d_base or m_trade
        threshold = max_age_business_days
        if threshold is None:
            threshold = int((manifest or {}).get("staleThresholdBusinessDays") or DEFAULT_MAX_AGE_BDAYS)
        missed = missed_trading_days(ref_base, now_dt.date(), cal)
        if missed > threshold:
            fail("data_age_exceeded",
                 f"기준일 {ref_base} 이후 매매거래일 {missed}일 경과 > 허용 {threshold}일 — 낡은 데이터", "age")
        else:
            ok("age", f"기준일 {ref_base} 이후 경과 매매거래일 {missed}일 ≤ 허용 {threshold}일")

    # ---- 5) history 달력 검증
    if history is not None:
        h_errs = history_calendar_errors(history, cal, d_base or m_trade or None)
        if h_errs:
            for e in h_errs:
                fail(e["code"], e["message"], "history_calendar")
        else:
            ok("history_calendar", f"history {len(history)}행 날짜·평가일 모두 매매거래일")

    for k in list(checks):
        if checks[k]["errors"]:
            checks[k]["ok"] = False

    ok_all = not errs
    codes = []
    for e in errs:
        if e["code"] not in codes:
            codes.append(e["code"])
    return {
        "schemaVersion": SCHEMA_VERSION,
        "ok": ok_all,
        "blocked": not ok_all,
        "failClosed": True,
        "status": "fresh" if ok_all else "blocked",
        "reasons": codes,
        "messages": [f"{e['code']}: {e['message']}" for e in errs],
        "checks": checks,
        "detail": ("파생-원천 신선도 일치 (KST · KRX 거래일 · snapshot · baseDate · generatedAt · hist_source)"
                   if ok_all else "차단(fail-closed) — " + " / ".join(f"{e['code']}: {e['message']}" for e in errs[:6])),
    }


def history_calendar_errors(history: list[dict], cal: dict | None = None, base_date: str | None = None) -> list[dict]:
    """history 각 행의 date / evalDate 가 KRX 매매거래일인지, evalDate ≤ 기준일 인지."""
    cal = cal or load_krx_calendar()
    out: list[dict] = []
    for h in history or []:
        if not isinstance(h, dict):
            continue
        d = str(h.get("date") or "")
        if d:
            td = trading_day_check(d, cal)
            if not td["ok"]:
                out.append({"code": f"history_date_{td['code']}",
                            "message": f"history date {td['message']}"})
        ev = str(h.get("evalDate") or "")
        if not ev:
            sens = h.get("sensitivity") if isinstance(h.get("sensitivity"), dict) else {}
            ev = str(sens.get("evalDate") or "")
        if ev:
            te = trading_day_check(ev, cal)
            if not te["ok"]:
                out.append({"code": f"history_eval_date_{te['code']}",
                            "message": f"history {d} evalDate {te['message']}"})
            if base_date and ev > base_date:
                out.append({"code": "history_eval_after_base",
                            "message": f"history {d} evalDate {ev} > 기준일 {base_date}"})
    return out


def build_derived_record(data_json: dict) -> dict:
    """배포 data.json → 신선도 게이트가 대조할 파생 레코드."""
    meta = data_json.get("meta") if isinstance(data_json.get("meta"), dict) else {}
    summary = data_json.get("summary") if isinstance(data_json.get("summary"), dict) else {}
    kc = meta.get("krxCalendar") if isinstance(meta.get("krxCalendar"), dict) else {}
    return {
        "sourceSnapshotId": data_json.get("snapshot_id") or summary.get("dataVersion"),
        "baseDate": meta.get("baseDate"),
        "generatedAt": meta.get("updatedAt"),
        "krxCalendarVersion": kc.get("version") or data_json.get("krxCalendarVersion"),
        "dataVersion": summary.get("dataVersion"),
    }


def validate_deployed(deploy_dir: str | None = None, data_dir: str | None = None, *,
                      now: datetime | None = None, cal: dict | None = None) -> dict:
    """배포본(tmp/stock-deploy) 의 파생 레코드 vs manifest.json · hist_source.json 검사."""
    deploy_dir = deploy_dir or REPO
    data_dir = data_dir or os.path.join(WS, "work", "quant", "data")
    try:
        mj = json.load(open(os.path.join(deploy_dir, "manifest.json"), encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        mj = None
        err = f"manifest.json 읽기 실패: {e}"
    else:
        err = None
    try:
        dj = json.load(open(os.path.join(deploy_dir, "data.json"), encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        dj = None
        err = (err + " / " if err else "") + f"data.json 읽기 실패: {e}"
    try:
        hs = json.load(open(os.path.join(data_dir, "hist_source.json"), encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        hs = None
        err = (err + " / " if err else "") + f"hist_source.json 읽기 실패: {e}"
    if err:
        return {"schemaVersion": SCHEMA_VERSION, "ok": False, "blocked": True, "failClosed": True,
                "status": "blocked", "reasons": ["load_failed"], "messages": [err],
                "checks": {}, "detail": f"차단(fail-closed) — {err}"}
    derived = build_derived_record(dj)
    res = validate_derived(derived, mj, hs, now=now, cal=cal, history=dj.get("history") or [])
    res["derived"] = derived
    return res


# ---------------------------------------------------------------------------
# 수집 성공 생존 신호 (heartbeat) — G14
# ---------------------------------------------------------------------------
def check_heartbeat(manifest: dict, hist_source: dict, *, now: datetime | None = None,
                    cal: dict | None = None) -> dict:
    """수집 성공 생존 신호 타임스탬프 점검 — 누락·KST 아님·장 전·지연·미래 시각 차단."""
    cal = cal or load_krx_calendar()
    errs: list[dict] = []
    now_dt = None
    if now is not None:
        now_dt = now if isinstance(now, datetime) else datetime.fromisoformat(str(now))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=KST)
    manifest = manifest if isinstance(manifest, dict) else {}
    hist_source = hist_source if isinstance(hist_source, dict) else None

    def fail(code, message):
        errs.append({"code": code, "message": message})

    base = str(manifest.get("tradeDate") or "")
    if not base:
        fail("heartbeat_base_missing", "manifest.tradeDate 없음 — 기준일을 알 수 없음")
    else:
        td = trading_day_check(base, cal)
        if not td["ok"]:
            fail(f"heartbeat_base_{td['code']}", f"기준일 {td['message']}")
    last_collect = last_checked = None
    threshold = int(manifest.get("staleThresholdBusinessDays") or DEFAULT_MAX_AGE_BDAYS)
    if not hist_source:
        fail("heartbeat_missing", "hist_source.json 없음 — 수집 성공 생존 신호 누락")
    else:
        upd, u_err = parse_kst_strict(hist_source.get("updatedAt"))
        if u_err:
            e = _ts_error(u_err, "heartbeat_updated")
            fail(e["code"], f"수집 생존 신호(hist_source.updatedAt) {e['message']}")
        else:
            last_collect = upd
        days = hist_source.get("days") if isinstance(hist_source.get("days"), dict) else {}
        ymd = base.replace("-", "") if base else ""
        rec = days.get(ymd) if ymd else None
        if not isinstance(rec, dict):
            fail("heartbeat_day_missing", f"hist_source.days[{ymd}] 없음 — 기준일 수집 성공 기록 누락")
        else:
            chk, c_err = parse_kst_strict(rec.get("checkedAt"))
            if c_err:
                e = _ts_error(c_err, "heartbeat_checked")
                fail(e["code"], f"수집 checkedAt {e['message']}")
            else:
                last_checked = chk
            if not (isinstance(rec.get("total"), (int, float)) and rec.get("total") > 0):
                fail("heartbeat_zero_total", f"기준일 수집 total={rec.get('total')!r} — 수집 0건(실패)")
        win = hist_source.get("window") if isinstance(hist_source.get("window"), dict) else {}
        if base and str(win.get("to") or "") != base:
            fail("heartbeat_window_mismatch",
                 f"hist_source.window.to {win.get('to')!r} ≠ 기준일 {base} — 수집 생존 신호가 낡음")
        if last_collect is not None and base and DATE_RE.fullmatch(base):
            close_at = datetime.fromisoformat(base + "T15:30:00+09:00")
            if last_collect < close_at:
                fail("heartbeat_before_close",
                     f"마지막 수집 성공 {last_collect.isoformat()} 이 기준일 장 마감 {close_at.isoformat()} 전")
    published, p_err = parse_kst_strict(manifest.get("generatedAt"))
    if p_err:
        e = _ts_error(p_err, "heartbeat_published")
        fail(e["code"], f"게시 시각(manifest.generatedAt) {e['message']}")
    if last_collect is not None and published is not None and published < last_collect:
        fail("heartbeat_publish_before_collect",
             f"게시 {published.isoformat()} < 마지막 수집 성공 {last_collect.isoformat()}")
    last_signal = max([t for t in (last_collect, last_checked, published) if t is not None], default=None)
    if now_dt is not None and last_signal is not None and last_signal > now_dt + timedelta(seconds=FUTURE_TOLERANCE_SEC):
        fail("heartbeat_in_future", f"수집 생존 신호 {last_signal.isoformat()} 이 현재 시각보다 미래")
    missed = None
    if now_dt is not None and base and DATE_RE.fullmatch(base):
        missed = missed_trading_days(base, now_dt.date(), cal)
        if missed > threshold:
            fail("heartbeat_delayed",
                 f"마지막 수집 성공 뒤 매매거래일 {missed}일 경과 > 허용 {threshold}일 — 수집 지연(heartbeat 지연)")
    if manifest.get("stale") is True:
        fail("heartbeat_stale_flag", "manifest.stale=true — 수집 생존 신호 만료 표시")
    ok = not errs
    return {
        "schemaVersion": SCHEMA_VERSION,
        "ok": ok,
        "alive": ok,
        "status": "alive" if ok else "delayed_or_missing",
        "reasons": list(dict.fromkeys(e["code"] for e in errs)),
        "messages": [f"{e['code']}: {e['message']}" for e in errs],
        "baseDate": base or None,
        "lastCollectionAt": last_collect.isoformat() if last_collect else None,
        "lastCheckedAt": last_checked.isoformat() if last_checked else None,
        "lastPublishedAt": published.isoformat() if published else None,
        "missedTradingDays": missed,
        "thresholdBusinessDays": threshold,
        "detail": ((f"생존 신호 정상 — 마지막 수집 {last_collect.isoformat() if last_collect else '—'} · "
                    f"게시 {published.isoformat() if published else '—'} · 기준일 {base} 이후 지연 {missed}거래일 ≤ 허용 {threshold}일")
                   if ok else "차단 — " + " / ".join(f"{e['code']}: {e['message']}" for e in errs[:5])),
    }


def load_deployed_inputs(deploy_dir: str | None = None, data_dir: str | None = None):
    deploy_dir = deploy_dir or REPO
    data_dir = data_dir or os.path.join(WS, "work", "quant", "data")
    mj = json.load(open(os.path.join(deploy_dir, "manifest.json"), encoding="utf-8"))
    hs = json.load(open(os.path.join(data_dir, "hist_source.json"), encoding="utf-8"))
    return mj, hs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="원천-파생 신선도 게이트(G11) · 수집 생존 신호 heartbeat(G14)")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--now", default=None, help="기준 현재 시각 ISO(+09:00)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--heartbeat", action="store_true", help="G14 heartbeat 만 출력")
    a = ap.parse_args(argv)
    now = datetime.now(KST)
    if a.now:
        now, err = parse_kst_strict(a.now)
        if err:
            print(f"❌ --now 형식 오류: {err}")
            return 1
    data_dir = a.data_dir or os.path.join(WS, "work", "quant", "data")
    if a.heartbeat:
        try:
            mj, hs = load_deployed_inputs(a.repo, data_dir)
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "status": "blocked", "detail": f"입력 읽기 실패: {e}", "reasons": ["load_failed"]}
        else:
            res = check_heartbeat(mj, hs, now=now)
        if a.json:
            print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
        else:
            tag = "PASS" if res["ok"] else "FAIL"
            print(f"[{tag}] G14 heartbeat — {res['detail']}")
        return 0 if res["ok"] else 1
    res = validate_deployed(a.repo, data_dir, now=now)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    else:
        tag = "PASS" if res["ok"] else "FAIL"
        print(f"[{tag}] G11 원천-파생 신선도 — {res['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
