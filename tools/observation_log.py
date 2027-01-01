#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#146 관찰 로그 4건 (2026-12-26 스윙방 합의 · 2027-01-01 S02 구현).

관찰 전용 기록이다 — 실규칙 미변경 · 기존 추천/성적과 합산 금지 · 계산·게이트 입력 사용 금지.
가짜 기록을 지어내지 않는다: 현재 기록 파일은 0건(빈 파일)이며, 각 항목은 0건 상태를 정직하게 표시한다.

4건 (정본 문안: TRUTH.md §9 · bravelog-full-review-2026-12-26.md §4 · 스윙방 #264 방장님 확정 2027-01-01 KST)
  1. badNewsFilter        — OpenDART 악재 공시 필터: `기준만` vs `기준+필터` 종이장부 병행 기록
                            (제외분 사후 반등 포함 · 정확히 100건 도달 시 1회 판정(중간 판정 금지) ·
                            as-of filedAt·signalAt KST 명시 필수 · 분류 목록 버전 고정·미등재=미분류·소급 금지)
  2. postExitTracking     — 청산 후 가격 추적 (48h=달력시간 KST / 5·10·15거래일 종가 지표 병행): 관찰 전용
                            (추가 하락도 동시 기록 · 규칙 입력과 분리 · MFE/MAE 기준가=청산가)
  3. consecutiveStopBrake — 연속 손절 브레이크 + 쿨다운: 후보 보관만(실규칙 미적용) ·
                            N=3회 연속 손절 · M=5거래일 쿨다운 사전 등록 확정 · 발동 0회 = 시험 안 됨
  4. kisHygieneChecklist  — KIS(한투) 연결 전 보안·전환 위생 체크리스트 (3항목 · 전부 미완료)

파일
  · work/quant/data/observation_log.jsonl — 한 줄 = 관찰 기록 1건(JSON, append-only). 현재 0건.
  · data.json `observationLog` — 위 4건의 요약 상태 구조(UI·검증이 읽는다).

실행
  python3 tmp/stock-deploy/tools/observation_log.py status   # 4건 현재 상태 출력
  python3 tmp/stock-deploy/tools/observation_log.py init     # 빈 기록 파일 생성(있으면 유지)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import opendart_asof as oda  # noqa: E402

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = "observation-log-v1"
TITLE = "#146 관찰 로그 4건 — 관찰 전용 · 실규칙 미변경"
SOURCE = "스윙방 #146 합의(2026-12-26) — bravelog 검토 후보 4건 + #264 사전 등록 기준 확정(2027-01-01 KST · 방장님)"

# #264 방장님 확정 사전 등록 메타 (2027-01-01 KST · 확정자: 방장님) — 결과를 본 뒤 임의 변경 금지
PREREG_CONFIRMED_AT_KST = "2027-01-01"
PREREG_CONFIRMED_BY = "방장님"
PREREG_SOURCE = "스윙방 #264 — #146 사전 등록 기준 확정 공지(방장님 승인)"
VERDICT_RULE_100 = "정확히 100건 도달 시 1회 판정(중간 판정 금지)"
CLASSIFICATION_LIST_VERSION = "bad-news-classification-v1@2027-01-01"
CLASSIFICATION_LIST_RULE = "분류 목록 버전 고정 · 미등재=미분류 · 소급 적용 금지"
WINDOW48H_BASIS = "달력시간(KST)"
MFE_MAE_BASE_PRICE = "청산가"
CONSECUTIVE_STOPS = 3
COOLDOWN_TRADING_DAYS = 5

ITEM_KEYS = ("badNewsFilter", "postExitTracking", "consecutiveStopBrake", "kisHygieneChecklist")
POST_EXIT_WINDOWS = ("48h", "5d", "10d", "15d")
POST_EXIT_METRICS = ("returnPct", "mfePct", "maePct", "additionalDeclinePct")
BAD_NEWS_ARMS = ("기준만", "기준+필터")
# "사건 100건 안팎 전 판정 보류" — 합의 문구의 기준값(정확한 임계는 합의에 없어 미확인으로 병기)
BAD_NEWS_TARGET_EVENTS = 100
OBS_KINDS = ("bad_news_filter", "post_exit_track", "consecutive_stop")

KIS_HYGIENE_CHECKLIST = (
    {"id": "KIS-1",
     "item": "페이퍼↔모의/실전 전환은 설정 UI 클릭 한 번이 아니라 코드·커밋·게이트 통과로만(클릭 한 번 금지)",
     "done": False},
    {"id": "KIS-2",
     "item": "API 키는 서버 .env 에만 보관 — GitHub 금지 · IP 화이트리스트 · 출금 권한 OFF",
     "done": False},
    {"id": "KIS-3",
     "item": "모의투자 계좌로 페이퍼와 체결 괴리 실측 — 장부 슬리피지 표본 0건 채우기",
     "done": False},
)


def default_path() -> str:
    return os.environ.get("KRX_OBSERVATION_LOG") or os.path.join(WS, "work", "quant", "data", "observation_log.jsonl")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _iso_now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _has_explicit_tz(s) -> bool:
    """ISO-8601 문자열에 시간대가 명시(±HH:MM 또는 Z)됐는지 — #264 as-of KST 명시 필수."""
    t = str(s or "").strip()
    if not t:
        return False
    if t.endswith("Z"):
        return True
    return bool(re.search(r"[+-]\d{2}:\d{2}$", t))


# ---------------------------------------------------------------------------
# 기록 1건 검증 (관찰 로그 JSONL)
# ---------------------------------------------------------------------------
def validate_record(rec: dict) -> list[str]:
    if not isinstance(rec, dict):
        return ["관찰 기록이 dict 아님"]
    errs: list[str] = []
    for k in ("id", "kind"):
        if not str(rec.get(k) or "").strip():
            errs.append(f"필수 필드 누락: {k}")
    if errs:
        return errs
    kind = rec.get("kind")
    if kind not in OBS_KINDS:
        return [f"kind 허용값 아님: {kind!r} ({OBS_KINDS})"]
    # 모든 관찰 기록 공통 — 관찰 전용 · 계산 입력 금지
    if rec.get("usedInCalculation") is not False:
        errs.append("관찰 기록은 usedInCalculation=false 여야 함(계산 입력 금지)")
    if rec.get("appliedToRules") is not False:
        errs.append("관찰 기록은 appliedToRules=false 여야 함(실규칙 미변경)")
    if kind == "bad_news_filter":
        for k in ("signalDate", "signalAt", "code", "arm", "included"):
            if k not in rec:
                errs.append(f"bad_news_filter 필수 필드 누락: {k}")
        if rec.get("arm") not in BAD_NEWS_ARMS:
            errs.append(f"bad_news_filter arm 은 {BAD_NEWS_ARMS} 만: {rec.get('arm')!r}")
        if not isinstance(rec.get("included"), bool):
            errs.append("bad_news_filter included 는 bool")
        if not re.fullmatch(r"\d{6}", str(rec.get("code") or "")):
            errs.append(f"bad_news_filter code 형식 오류: {rec.get('code')!r}")
        sd = str(rec.get("signalDate") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd):
            errs.append(f"bad_news_filter signalDate 형식 오류: {sd!r}")
        if oda.parse_iso(rec.get("signalAt")) is None:
            errs.append(f"bad_news_filter signalAt 형식 오류: {rec.get('signalAt')!r}")
        elif not _has_explicit_tz(rec.get("signalAt")):
            errs.append("bad_news_filter signalAt 은 KST(+09:00) 명시 필수 — 시간대 누락 기록은 판정 제외")
        if rec.get("arm") == "기준만":
            if rec.get("included") is not True:
                errs.append("bad_news_filter arm=기준만 은 항상 included=true")
            if rec.get("disclosure") is not None:
                errs.append("bad_news_filter arm=기준만 은 disclosure 가 null 이어야 함")
        if rec.get("arm") == "기준+필터" and rec.get("included") is False:
            disc = rec.get("disclosure")
            if not isinstance(disc, dict):
                errs.append("bad_news_filter 기준+필터 제외 기록은 disclosure 가 필요")
            else:
                if not _has_explicit_tz(disc.get("filedAt")):
                    errs.append("bad_news_filter disclosure.filedAt 은 KST(+09:00) 명시 필수 — 시간대 누락 기록은 판정 제외")
                errs += [f"bad_news_filter disclosure: {e}" for e in
                         oda.validate_disclosure(disc, signal_at=rec.get("signalAt"))]
        reb = rec.get("postEventRebound")
        if reb is not None and not isinstance(reb, dict):
            errs.append("bad_news_filter postEventRebound 는 객체 또는 null")
    elif kind == "post_exit_track":
        for k in ("tradeId", "code", "exitDate", "windows"):
            if k not in rec:
                errs.append(f"post_exit_track 필수 필드 누락: {k}")
        win = rec.get("windows")
        if not isinstance(win, dict) or any(w not in win for w in POST_EXIT_WINDOWS):
            errs.append(f"post_exit_track windows 는 {POST_EXIT_WINDOWS} 키가 모두 있어야 함")
        else:
            for w in POST_EXIT_WINDOWS:
                cell = win.get(w)
                if not isinstance(cell, dict):
                    errs.append(f"post_exit_track windows.{w} 객체 아님")
                    continue
                if cell.get("status") not in ("pending", "recorded", "unavailable"):
                    errs.append(f"post_exit_track windows.{w}.status 오류: {cell.get('status')!r}")
                for mk in POST_EXIT_METRICS:
                    if mk not in cell:
                        errs.append(f"post_exit_track windows.{w}.{mk} 키 누락")
                    elif cell.get(mk) is not None and not _num(cell.get(mk)):
                        errs.append(f"post_exit_track windows.{w}.{mk} 는 숫자 또는 null")
    elif kind == "consecutive_stop":
        for k in ("date", "track", "consecutiveStops", "wouldFire"):
            if k not in rec:
                errs.append(f"consecutive_stop 필수 필드 누락: {k}")
        if rec.get("track") not in ("A", "B"):
            errs.append(f"consecutive_stop track 은 A/B 만: {rec.get('track')!r}")
        cs = rec.get("consecutiveStops")
        if not isinstance(cs, int) or isinstance(cs, bool) or cs < 0:
            errs.append(f"consecutive_stop consecutiveStops 는 0 이상 정수: {cs!r}")
        if rec.get("wouldFire") is not None and not isinstance(rec.get("wouldFire"), bool):
            errs.append("consecutive_stop wouldFire 는 bool 또는 null(임계 미확정)")
    return errs


def init_log(path: str | None = None, overwrite: bool = False) -> str:
    path = path or default_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if overwrite or not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("")
    return path


def load_records(path: str | None = None) -> list[dict]:
    path = path or default_path()
    if not os.path.exists(path):
        return []
    out: list[dict] = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                out.append(json.loads(s))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{i} JSON 오류 — {e}")
    return out


def append_record(rec: dict, path: str | None = None) -> dict:
    path = path or default_path()
    errs = validate_record(rec)
    if errs:
        raise ValueError("; ".join(errs))
    recs = load_records(path)
    if any(r.get("id") == rec.get("id") for r in recs):
        raise ValueError(f"중복 id: {rec.get('id')}")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    return rec


def count_records(records: list[dict]) -> dict:
    """기록 목록에서 4건 요약에 들어갈 실측 개수를 센다(지어내지 않음)."""
    bad_events = set()
    bad_rows = 0
    post_rows = 0
    stop_rows = 0
    stop_fired = 0
    for r in records or []:
        if not isinstance(r, dict):
            continue
        kind = r.get("kind")
        if kind == "bad_news_filter":
            bad_rows += 1
            bad_events.add((str(r.get("signalDate")), str(r.get("code"))))
        elif kind == "post_exit_track":
            post_rows += 1
        elif kind == "consecutive_stop":
            stop_rows += 1
            if r.get("wouldFire") is True:
                stop_fired += 1
    return {"badNewsRows": bad_rows, "badNewsEvents": len(bad_events), "postExitRecords": post_rows,
            "consecutiveStopRecords": stop_rows, "consecutiveStopFired": stop_fired}


# ---------------------------------------------------------------------------
# data.json `observationLog` 요약 구조
# ---------------------------------------------------------------------------
def build_summary(records: list[dict] | None = None, base_date: str | None = None) -> dict:
    """#146 관찰 로그 4건 요약 구조를 만든다 — 기록 0건이면 0건 그대로."""
    cnt = count_records(records or [])
    n_bad = cnt["badNewsEvents"]
    bad_status = "waiting" if n_bad == 0 else "collecting"
    bad_label = ("기록 대기(0건) · 정확히 100건 도달 시 1회 판정(중간 판정 금지)" if n_bad == 0
                 else f"기록 중({n_bad}건) · 판정 보류(정확히 {BAD_NEWS_TARGET_EVENTS}건 도달 시 1회 판정)")
    n_post = cnt["postExitRecords"]
    post_status = "waiting" if n_post == 0 else "collecting"
    post_label = "기록 대기(0건) — 관찰 전용" if n_post == 0 else f"기록 중({n_post}건) — 관찰 전용"
    n_stop = cnt["consecutiveStopRecords"]
    fired = cnt["consecutiveStopFired"]
    stop_label = "후보 보관 — 실규칙 미적용 · 발동 0회 = 시험 안 됨" if fired == 0 else f"후보 보관 — 관찰 발동 {fired}회"
    checklist = [dict(x) for x in KIS_HYGIENE_CHECKLIST]
    done_n = sum(1 for x in checklist if x.get("done") is True)
    kis_label = ("KIS 미연결 — 체크리스트 3항목 전부 미완료(대기)" if done_n == 0
                 else f"KIS 미연결 — 체크리스트 {done_n}/{len(checklist)} 완료")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "title": TITLE,
        "source": SOURCE,
        "asOf": base_date,
        "usedInCalculation": False,
        "appliedToRules": False,
        "preregistration": {
            "status": "confirmed",
            "confirmedAtKst": PREREG_CONFIRMED_AT_KST,
            "confirmedBy": PREREG_CONFIRMED_BY,
            "source": PREREG_SOURCE,
            "appliedToRules": False,
            "note": ("관찰 시작 전 사전 등록 기준 확정(2027-01-01 KST · 확정자: 방장님) — "
                     "실규칙 미적용 · 관찰 전용 · 확정 후 임의 변경 금지"),
        },
        "note": ("관찰 전용 기록 — 점수·게이트·성적 계산 입력 사용 금지(usedInCalculation=false) · "
                 "기존 추천·성적과 합산 금지 · 실규칙 미변경 · 기록 0건은 지어내지 않음"),
        "items": [
            {
                "id": "OBS146-1", "key": "badNewsFilter",
                "name": "OpenDART 악재 공시 필터 — '기준만' vs '기준+필터' 종이장부 병행 기록",
                "status": bad_status, "statusLabel": bad_label,
                "mode": "ab_parallel_paper_ledger", "arms": list(BAD_NEWS_ARMS),
                "events": n_bad, "rows": cnt["badNewsRows"], "targetEvents": BAD_NEWS_TARGET_EVENTS,
                "verdict": "보류",
                "verdictRule": VERDICT_RULE_100,
                "verdictNote": ("사전 등록 확정(2027-01-01 KST · 확정자: 방장님): 정확히 100건 도달 시 1회 판정(중간 판정 금지) · "
                                "제외분 사후 반등 포함 기록 · as-of(filedAt·signalAt 모두 KST 명시) 필수 · LLM 종목 선정 없음"),
                "includesExcludedRebound": True, "requiresAsof": True,
                "asOfRequiresKst": True,
                "asOfNote": "filedAt·signalAt 모두 KST 명시 필수 — 시간대 누락 기록은 판정에서 제외",
                "classificationListVersion": CLASSIFICATION_LIST_VERSION,
                "classificationListRule": CLASSIFICATION_LIST_RULE,
                "classificationListBackfillAllowed": False,
                "confirmedAtKst": PREREG_CONFIRMED_AT_KST, "confirmedBy": PREREG_CONFIRMED_BY,
                "usedInCalculation": False, "appliedToRules": False,
            },
            {
                "id": "OBS146-2", "key": "postExitTracking",
                "name": "청산 후 가격 추적 (48h / 5·10·15거래일)",
                "status": post_status, "statusLabel": post_label,
                "mode": "observation_only", "windows": list(POST_EXIT_WINDOWS),
                "window48hBasis": WINDOW48H_BASIS,
                "mfeMaeBasePrice": MFE_MAE_BASE_PRICE,
                "records": n_post, "metrics": list(POST_EXIT_METRICS),
                "note": ("청산 후 48h(달력시간 KST)·5·10·15거래일 종가 지표 병행 — 수익률·MFE/MAE(기준가 청산가) 기록 · "
                         "추가 하락도 동시 기록 · 규칙 입력과 분리"),
                "confirmedAtKst": PREREG_CONFIRMED_AT_KST, "confirmedBy": PREREG_CONFIRMED_BY,
                "usedInCalculation": False, "appliedToRules": False,
            },
            {
                "id": "OBS146-3", "key": "consecutiveStopBrake",
                "name": "연속 손절 브레이크 + 쿨다운 (후보 보관 · 실규칙 미적용)",
                "status": "candidate_only", "statusLabel": stop_label,
                "records": n_stop, "firedCount": fired,
                "firedLabel": "발동 0회 = 시험 안 됨" if fired == 0 else f"관찰 발동 {fired}회",
                "thresholds": {"consecutiveStops": CONSECUTIVE_STOPS,
                               "cooldownTradingDays": COOLDOWN_TRADING_DAYS},
                "thresholdsStatus": "confirmed",
                "thresholdNote": ("사전 등록 확정(2027-01-01 KST · 확정자: 방장님): N=3회 연속 손절 · M=5거래일(1주) 쿨다운 · "
                                  "candidate_only · appliedToRules=false 유지 · 발동 0회 = 시험 안 됨 · "
                                  "실규칙 즉시 적용 비추천(삼중 축소 위험) → 종이장부 절제실험 후보로만 보관"),
                "confirmedAtKst": PREREG_CONFIRMED_AT_KST, "confirmedBy": PREREG_CONFIRMED_BY,
                "usedInCalculation": False, "appliedToRules": False,
            },
            {
                "id": "OBS146-4", "key": "kisHygieneChecklist",
                "name": "KIS 연결 전 보안·전환 위생 체크리스트",
                "status": "waiting_kis", "statusLabel": kis_label,
                "connected": False, "checklist": checklist,
                "usedInCalculation": False, "appliedToRules": False,
            },
        ],
    }


SUMMARY_ITEM_KEYS = ("id", "key", "name", "status", "statusLabel", "usedInCalculation", "appliedToRules")


def summary_errors(obs) -> list[str]:
    """data.json `observationLog` 구조·가드 검증 — 오류 목록."""
    errs: list[str] = []
    if not isinstance(obs, dict):
        return ["observationLog 구조화 필드 누락/객체 아님"]
    if obs.get("schemaVersion") != SCHEMA_VERSION:
        errs.append(f"observationLog.schemaVersion 오류: {obs.get('schemaVersion')!r}")
    if obs.get("usedInCalculation") is not False:
        errs.append("observationLog.usedInCalculation 은 false 여야 함(관찰 전용 · 계산 입력 금지)")
    if obs.get("appliedToRules") is not False:
        errs.append("observationLog.appliedToRules 는 false 여야 함(실규칙 미변경)")
    items = obs.get("items")
    if not isinstance(items, list) or len(items) != 4:
        errs.append(f"observationLog.items 는 4건이어야 함(현재 {len(items) if isinstance(items, list) else '없음'})")
        return errs
    keys = [it.get("key") if isinstance(it, dict) else None for it in items]
    if keys != list(ITEM_KEYS):
        errs.append(f"observationLog.items key 순서/구성 오류: {keys}")
        return errs
    by = {it["key"]: it for it in items}
    for k, it in by.items():
        for f in SUMMARY_ITEM_KEYS:
            if f not in it or (it.get(f) in (None, "") and f not in ("statusLabel",)):
                errs.append(f"observationLog.{k}.{f} 누락")
        if it.get("usedInCalculation") is not False:
            errs.append(f"observationLog.{k}.usedInCalculation 은 false 여야 함")
        if it.get("appliedToRules") is not False:
            errs.append(f"observationLog.{k}.appliedToRules 는 false 여야 함")
    bad = by["badNewsFilter"]
    if bad.get("arms") != list(BAD_NEWS_ARMS):
        errs.append(f"observationLog.badNewsFilter.arms 오류: {bad.get('arms')!r}")
    ev = bad.get("events")
    if not isinstance(ev, int) or isinstance(ev, bool) or ev < 0:
        errs.append(f"observationLog.badNewsFilter.events 오류: {ev!r}")
    elif ev < BAD_NEWS_TARGET_EVENTS and bad.get("verdict") != "보류":
        errs.append("observationLog.badNewsFilter — 사건 100건 안팎 전에는 verdict 가 '보류'여야 함")
    if bad.get("targetEvents") != BAD_NEWS_TARGET_EVENTS:
        errs.append(f"observationLog.badNewsFilter.targetEvents 오류: {bad.get('targetEvents')!r}")
    if bad.get("verdictRule") != VERDICT_RULE_100:
        errs.append(f"observationLog.badNewsFilter.verdictRule 오류: {bad.get('verdictRule')!r}")
    if bad.get("includesExcludedRebound") is not True or bad.get("requiresAsof") is not True:
        errs.append("observationLog.badNewsFilter — 제외분 사후 반등 포함·as-of 필수 표시 누락")
    if bad.get("asOfRequiresKst") is not True:
        errs.append("observationLog.badNewsFilter.asOfRequiresKst 는 true 여야 함(#264)")
    if not str(bad.get("classificationListVersion") or "").strip():
        errs.append("observationLog.badNewsFilter.classificationListVersion 누락(#264 버전 고정)")
    if bad.get("classificationListBackfillAllowed") is not False:
        errs.append("observationLog.badNewsFilter.classificationListBackfillAllowed 는 false(소급 적용 금지)")
    if "미등재" not in str(bad.get("classificationListRule") or "") or "소급" not in str(bad.get("classificationListRule") or ""):
        errs.append("observationLog.badNewsFilter.classificationListRule — 미등재=미분류·소급 금지 표시 누락")
    post = by["postExitTracking"]
    if post.get("windows") != list(POST_EXIT_WINDOWS):
        errs.append(f"observationLog.postExitTracking.windows 오류: {post.get('windows')!r}")
    if post.get("mode") != "observation_only":
        errs.append("observationLog.postExitTracking.mode 는 observation_only 여야 함")
    if post.get("window48hBasis") != WINDOW48H_BASIS:
        errs.append(f"observationLog.postExitTracking.window48hBasis 오류: {post.get('window48hBasis')!r}")
    if post.get("mfeMaeBasePrice") != MFE_MAE_BASE_PRICE:
        errs.append(f"observationLog.postExitTracking.mfeMaeBasePrice 오류: {post.get('mfeMaeBasePrice')!r}")
    pr = post.get("records")
    if not isinstance(pr, int) or isinstance(pr, bool) or pr < 0:
        errs.append(f"observationLog.postExitTracking.records 오류: {pr!r}")
    stop = by["consecutiveStopBrake"]
    if stop.get("status") != "candidate_only":
        errs.append(f"observationLog.consecutiveStopBrake.status 는 candidate_only 여야 함: {stop.get('status')!r}")
    thr = stop.get("thresholds") if isinstance(stop.get("thresholds"), dict) else {}
    for k, want in (("consecutiveStops", CONSECUTIVE_STOPS), ("cooldownTradingDays", COOLDOWN_TRADING_DAYS)):
        if k not in thr:
            errs.append(f"observationLog.consecutiveStopBrake.thresholds.{k} 키 누락")
        elif not isinstance(thr.get(k), (int, float)) or isinstance(thr.get(k), bool) or thr.get(k) != want:
            errs.append(f"observationLog.consecutiveStopBrake.thresholds.{k} 는 {want} 여야 함: {thr.get(k)!r}")
    fc = stop.get("firedCount")
    if not isinstance(fc, int) or isinstance(fc, bool) or fc < 0:
        errs.append(f"observationLog.consecutiveStopBrake.firedCount 오류: {fc!r}")
    elif fc == 0 and "시험 안 됨" not in str(stop.get("firedLabel") or ""):
        errs.append("observationLog.consecutiveStopBrake — 발동 0회는 '시험 안 됨' 라벨이어야 함")
    pre = obs.get("preregistration") if isinstance(obs.get("preregistration"), dict) else None
    if pre is None:
        errs.append("observationLog.preregistration 누락(#264 사전 등록 확정 메타)")
    else:
        if pre.get("confirmedAtKst") != PREREG_CONFIRMED_AT_KST:
            errs.append(f"observationLog.preregistration.confirmedAtKst 오류: {pre.get('confirmedAtKst')!r}")
        if pre.get("confirmedBy") != PREREG_CONFIRMED_BY:
            errs.append(f"observationLog.preregistration.confirmedBy 오류: {pre.get('confirmedBy')!r}")
        if pre.get("appliedToRules") is not False:
            errs.append("observationLog.preregistration.appliedToRules 는 false 여야 함")
    kis = by["kisHygieneChecklist"]
    cl = kis.get("checklist")
    if not isinstance(cl, list) or len(cl) != len(KIS_HYGIENE_CHECKLIST):
        errs.append("observationLog.kisHygieneChecklist.checklist 는 3항목이어야 함")
    else:
        for it in cl:
            if not isinstance(it, dict) or not str(it.get("item") or "").strip() or not isinstance(it.get("done"), bool):
                errs.append("observationLog.kisHygieneChecklist 항목 형식 오류(item·done)")
    if kis.get("connected") is not False:
        errs.append("observationLog.kisHygieneChecklist.connected 는 현재 false(KIS 미연결)여야 함")
    return errs


def status_text(summary: dict) -> str:
    parts = []
    for it in summary.get("items") or []:
        parts.append(f"{it.get('id')} {it.get('name')} — {it.get('statusLabel')}")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="#146 관찰 로그 4건 상태")
    ap.add_argument("cmd", choices=("status", "init"), nargs="?", default="status")
    a = ap.parse_args(argv)
    path = default_path()
    if a.cmd == "init":
        print(init_log(path))
        return 0
    recs = load_records(path)
    errs = []
    for i, r in enumerate(recs, 1):
        errs += [f"record {i}: {e}" for e in validate_record(r)]
    sm = build_summary(recs)
    print(f"observation_log records={len(recs)} · errors={len(errs)}")
    print(status_text(sm))
    for e in errs[:10]:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
