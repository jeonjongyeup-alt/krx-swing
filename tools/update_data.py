#!/usr/bin/env python3
"""KRX 스윙 대시보드 data.js 갱신기.

사용법
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json --no-push
  옵션: --no-charts(일봉 보충 끄기) --no-v4(v4 지표 계산 끄기) --data 다른 data.js(시험용)

동작
 1) payload.json 을 data.js 의 window.KRX_DATA 에 깊은 병합(객체 재귀 / 배열 통째 교체)
 2) 기준일(meta.baseDate)이 바뀌면 직전 추천 TOP 5 를 history 에 '진행중' 으로 자동 누적
 3) meta.updatedAt / updatedLabel 을 현재 시각(KST)으로 갱신
 4) picks[].chart(최근 60거래일 일봉) 보충 — work/quant/data/hist 캐시 → 네이버 금융
 5) v4 지표(재무 배지·눌림 진입가·2단 익절·1년 승률·시장 폭)를 v4_metrics.py 로 재계산
 6) quotes(종목별 최신가) 재구성 — 종목별 관측 시각(observed_at) 기준.
    · 장중 현재가(intraday_*)와 확정 종가(close_*)를 따로 보관하고, 대표 최신가는 관측 시각이
      더 늦은 쪽(같은 시각이면 확정 종가)으로 정합니다.
    · 같은 날 장중 갱신(09:37 → 12:13)은 시각이 더 늦어 반영되고, 역순으로 늦게 도착한
      응답(12:13 뒤에 온 09:37)은 더 오래된 observed_at 이라 최신값을 덮지 못합니다.
 7) 스냅샷 검증(필수 필드·종목 수·중복·시각·quotes 일관성) → 통과한 경우에만 임시 파일에 쓰고
    data.js·data.json·manifest.json 을 원자적으로 교체합니다. 실패하면 직전 정상본을 유지합니다.
    manifest.json 에는 schemaVersion·tradeDate·session·generatedAt·status·partial·stale·warnings 가
    들어가고, 기존 PWA manifest 필드(name·icons·start_url …)는 그대로 보존합니다.
 8) index.html 의 ?v= 캐시 버스팅 갱신 + 미니앱(mini-apps/krx-swing/data.js) 동기화
 9) git add -A → commit → push origin main

payload 검증: intraday.rows 에 code·price 가 없거나 commonIssues/picks[].issues 형식이
깨져 있으면 빈 값으로 덮어쓰지 않도록 0 이 아닌 코드로 중단합니다.
스냅샷 검증 실패 시 코드 3, payload 형식 오류 시 코드 2 로 끝납니다.
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import traceback
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)                      # tmp/stock-deploy
WS = os.path.dirname(os.path.dirname(REPO))        # workspace root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, "data.js")
MIRRORS = [os.path.join(WS, "mini-apps", "krx-swing", "data.js"),
           os.path.join(WS, "tmp", "stockapp", "data.js")]
WEEK = "월화수목금토일"
RULES = {"A": {"target": 10, "stop": 5, "hold": 10}, "B": {"target": 10, "stop": 7, "hold": 15}}
SNAP_FIELDS = ("rank", "name", "code", "market", "sector", "close", "change", "target",
               "stop", "stop7", "stop10", "holdA", "holdB", "atr")
SNAP_SCHEMA_VERSION = 4
# 2026-12-22 3차 마감(A안): 요약 데이터 계약 버전 — 앱(app.js)이 기대하는 값과 다르면 '미확인'으로 강등
SUMMARY_SCHEMA_VERSION = 2
LOCK_NAME = ".snapshot.lock"
SEQ_NAME = ".snapshot_run_id"
SNAP_DIR_NAME = ".snapshots"
ACTIVE_NAME = "ACTIVE.json"
SNAP_FILES = ("data.json", "manifest.json", "data.js")   # 교체 순서: data.js 가 마지막 커밋 지점
CLOSE_RULE = "15:30 KRX 정규장 확정종가 고정(시간외 단일가·대체거래소 가격 혼입 금지)"
MISSING_POLICY = "미수신·오류 수치는 추정하지 않고 '확인 불가'로 표기(직전 값을 현재값처럼 쓰지 않음)"
# ---- 정규장 시간창(2026-12-22 감사 반영) — 시간외 단일가·NXT 가격이 확정종가를 덮지 않는다 ----
KRX_REGULAR_OPEN = "09:00"
KRX_REGULAR_CLOSE = "15:30"
# ---- 매수 금지 · 파이프라인 검증 전용 (2026-12-22 사용자 확정 · EXP-001 기각) ----
VERIFY_BANNER = "[매수 금지 · 파이프라인 검증 전용]"
VERIFY_STATUS = "rejected"
TRACK_B_ROLE = "관찰 트랙 (EXP-001 기각)"
# ---- P0 6건(2027-01-01) 정적 정합 템플릿 ----
# P0-3: 실전 누적 성적은 종가→종가 참고치 — 수치 변조 없이 표기만 정합.
REVIEW_REFERENCE_NOTE = "종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)"
# P0-2: Track A DA4 표기·EV 음수 경고 (atrFilter=None 은 정상 선언 — 버그 아님).
DA4_LABEL = "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용)"
DA4_RESEARCH_CONTRACT = "연구 계약(Track B: ATR≤5% · 100억↑)과 다름 — 서비스 Track A는 상한 없음(감사 DA4)"
DA4_ROLE_WARNING = "비교 관찰군(검증 무관 · EV 음수 구간 경고)"
DA4_NOTE = ("Track A는 4축 원안 비교 관찰군으로 검증 대상이 아니며(검증 무관), " + DA4_LABEL + " — " +
            DA4_RESEARCH_CONTRACT + ". 종목별 OOS 기대값(EV)이 음수인 구간은 EV 음수 경고 배지로 표시합니다.")
DA4_ROLE_NOTE = ("원안(4축 합산) 기준을 비교·관찰하기 위한 기록 트랙 — " + DA4_ROLE_WARNING + ". " + DA4_LABEL +
                 " — " + DA4_RESEARCH_CONTRACT + ". 2년 OOS PF 0.93 · MDD -50.9%. 관찰 대상은 Track B"
                 "(EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용)입니다.")
# P0-5: EXP-006 기각 문구 표준(생성 원천) — 재빌드·스냅샷 복원으로 되돌아가지 않게 여기서 항상 보정한다.
EXP006_REJECT_VERDICT = "기각 (코호트 A·B 모두)"
EXP006_BUY_BODY = ("Track B C는 무작위 기준선 A 대조에서 5개 구간 전부 무작위 이하로 기각(EXP-001 · 매수 금지)됐습니다. "
                   "EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006(OpenDART PEAD) 기각 (코호트 A·B 모두). "
                   "새 신호 가설이 기준선 A 95백분위를 통과하기 전까지 이 화면의 수치는 매수 판단이 아니라 "
                   "데이터 파이프라인·잠정치 격리·모의 기록 검증용입니다.")
EXP006_RISK_SHORT = ("[매수 금지 · 파이프라인 검증 전용] EXP-001~005 기각 · OBS-001~002 동결 관찰 · "
                     "EXP-006 기각 (코호트 A·B 모두)")
EXP006_RISK_DESC = ("experiments.md(2026-12-22 확정): EXP-001 Track B C · EXP-002 시장폭 보조 게이트 · EXP-003 단기 반전 · "
                    "EXP-004 상대강도 · EXP-005 신고가 돌파가 모두 기각됐고, OBS-001·OBS-002는 2027 미사용 구간 동결 관찰, "
                    "EXP-006(실적공시 후 표류 · PEAD · OpenDART 실측)은 기각(2026-12-22, 코호트 A·B 모두)됐습니다. "
                    "새 신호 가설이 기준선 A(같은 날짜·같은 건수 무작위 · 95백분위)를 통과하기 전까지 이 대시보드는 "
                    "매수 추천이 아니라 데이터 파이프라인·잠정치 격리·모의 기록 규격 검증 전용입니다.")
RISK_APPLIES_TO = "Track B 관찰 트랙 (EXP-001 기각) 단독 기준 (Track A 모의 기록 분리 · 페이퍼 규칙 상태 · 자동 주문 없음)"
DD_EPS_PCT = 1e-9   # 낙폭(%) 경계 비교 엡실론 — 100→90.0 = 정확히 -10.0% 발동
DATA_SOURCES = [
    "일봉: 로컬 캐시 work/quant/data/hist/*.csv.gz — 최근 거래일은 네이버 분봉 15:30 정규장 OHLCV(시가=네이버 일봉 시가) · 분봉 보관 기간(약 6거래일) 밖 과거 일봉은 네이버 일봉 그대로(시간외 단일가 포함, 한계) · 캐시 없을 때만 네이버 금융 일별 API",
    "종가 출처 태그: work/quant/data/hist_source.json (minute_1530 · daily_afterhours_fallback · minute_incomplete · prior_unconverted) — 폴백은 manifest.warnings에 경고",
    "재무 배지: 네이버 금융 분기/연간 확정치(isConsensus=N)만 · 조회 실패 시 확인 불가",
    "시세: 장중 현재가(09:30·12:10·14:30 네이버 금융)와 확정 종가(기준일 15:30 KRX 정규장)를 분리 보관",
    "유니버스·제외 분류: 네이버 금융 시가총액 목록 스냅샷(endType·tradable·status) + classification.json(관리·투자경고·투자위험·정리매매 확인값)",
]
# 종가 출처 태그 → manifest.priceSource / warnings 에서 쓰는 이름
PRICE_SOURCE_TAGS = {
    "minute_1530": "네이버 분봉 15:30 정규장 확정 OHLCV",
    "daily_afterhours_fallback": "분봉 미수신 — 네이버 일봉(시간외 단일가 포함) 폴백(정규장 확정종가 아님)",
    "minute_incomplete": "분봉에 15:30 봉 없음 — 덮어쓰지 않고 기존 값 유지",
    "minute_open_first": "일봉 시가 없음 — 분봉 첫 체결가로 시가 대체",
    "prior_unconverted": "분봉 보관 기간 이전 — 네이버 일봉 그대로(시간외 포함, 한계)",
    "unknown": "출처 태그 이력 없음",
}
PRICE_SOURCE_WARN_TAGS = ("daily_afterhours_fallback", "minute_incomplete", "minute_open_first")
REQUIRED_PICK_FIELDS = ("rank", "name", "code", "close", "change", "target", "stop", "stop7",
                        "gapBanA", "gapBanB", "holdA", "holdB", "atr")
STALE_BUSINESS_DAYS = 2
# ---- KRX 거래일 달력 (버전 고정 · 2026-12-22) ------------------------------------
# 거래일 = 평일 − KRX_HOLIDAYS. 매매거래일 기준으로만 셉니다(주말·휴장일 제외).
# · v1(2026-12-22): 2026-12-25(성탄절) · 2026-12-31(연말 휴장 · KRX 2026-12-17 안내, 결제일 제외)
#   · 2027-01-01(신정) + 2027년 법정 공휴일·대체공휴일(우주항공청 2027년 월력요항 ·
#   관공서의 공휴일에 관한 규정, 2026년 노동절·제헌절 공휴일 지정 반영).
#   ※ 2026년은 현재 판정에 필요한 연말 구간(12-25·12-31)만 수록합니다.
#   ※ 임시공휴일·선거일·2027-12-31 연말 휴장(관례상 휴장 · KRX 공식 공고 전)처럼 확정되지 않은
#     휴장은 여기 넣지 않았습니다 — 지정·공고되면 이 세트를 갱신하세요(manual update 필요).
KRX_CALENDAR_VERSION = "krx-2026-2027-v1"
KRX_CALENDAR_YEARS = (2026, 2027)
KRX_HOLIDAYS = frozenset({
    # 2026
    "2026-12-25",  # 성탄절 (금)
    "2026-12-31",  # 연말 휴장 (목) — KRX 2026-12-17 안내 · 결제일에서도 제외
    # 2027 — 법정 공휴일
    "2027-01-01",  # 신정 (금)
    "2027-02-06", "2027-02-07", "2027-02-08",  # 설날 연휴 (토·일·월)
    "2027-02-09",  # 대체공휴일(설날) (화)
    "2027-03-01",  # 삼일절 (월)
    "2027-05-01",  # 노동절 (토)
    "2027-05-03",  # 대체공휴일(노동절) (월)
    "2027-05-05",  # 어린이날 (수)
    "2027-05-13",  # 부처님오신날 (목)
    "2027-06-06",  # 현충일 (일) — 대체공휴일 없음
    "2027-07-17",  # 제헌절 (토)
    "2027-07-19",  # 대체공휴일(제헌절) (월)
    "2027-08-15",  # 광복절 (일)
    "2027-08-16",  # 대체공휴일(광복절) (월)
    "2027-09-14", "2027-09-15", "2027-09-16",  # 추석 연휴 (화·수·목)
    "2027-10-03",  # 개천절 (일)
    "2027-10-04",  # 대체공휴일(개천절) (월)
    "2027-10-09",  # 한글날 (토)
    "2027-10-11",  # 대체공휴일(한글날) (월)
    "2027-12-25",  # 기독탄신일 (토)
    "2027-12-27",  # 대체공휴일(기독탄신일) (월)
})
# 개장식 등으로 정규장 개장 시각이 임시 변경되는 날 (HH:MM · KST)
KRX_SPECIAL_OPEN = {"2027-01-04": "10:00"}
KRX_SPECIAL_OPEN_NOTE = ("2027-01-04(월) 증시 개장식 — 정규장 10:00~15:30(개장만 1시간 연기 · "
                         "장개시전 시간외 종가매매 09:30~09:40 · KRX 2026-12-17 안내)")
# 규칙 상태 기계(riskState) — 2026-12-22 개선판: -18% 냉각 10거래일 + 원인 분류·재검증·수동 재개 · Track B 단독 기준
RISK_STATE_SCHEMA = 2
RISK_MODEL = "split-peak-hysteresis-v3"
RISK_FRAC_FULL, RISK_FRAC_LOW = "full", "low"
RISK_RULES = {
    "operationalPeakResetOnStage1Resume": True,   # 1단계 재개 시 운영 고점을 현재 자산으로 리셋
    "globalPeakReset": False,                      # 전역 고점은 리셋하지 않음(2단계 최종 차단선)
    "ddStage1Pct": -10.0, "ddStage2Pct": -18.0, "resumeCooldownDays": 10,
    "stage2MinCooldownDays": 10, "stage2RequiresHaltReason": True,
    "stage2RequiresRevalidation": True, "stage2RequiresManualResume": True,
    "fracLowPct": 10.0, "fracHighPct": 20.0,
    "fracStartMode": "full", "fracStartPct": 20.0,   # 본안: 20% 정상 비중으로 시작(실전 PF<0.90 시 10% 전환)
    "expandPf": 1.10, "shrinkPf": 0.90, "minTrades": 20, "dwellDays": 10,
    "appliesTo": "Track B 관찰 트랙 (EXP-001 기각) 단독 기준 (Track A 모의 기록 분리 · 자동 주문 없음)",
    "costPct": 0.30, "costSensitivityPct": [0.23, 0.35],
    "breakevenAfterTp1": {"enabled": True, "tp1Pct": 5.0, "exitBasis": "close", "bufferPct": 0.0,
                         "options": [0.0, -1.0]},
    "stagedEntry": "2회 분할 50%+50% · 2차는 -3~4% 눌림·지지 확인 시(손절선 이탈 시 2차 진입 금지)",
}
STAGE2_REASON_CATEGORIES = ("시장 급락", "신호 실패", "체결·결측", "기타")
MAX_RISK_TRANSITIONS = 40
PWA_KEYS = ("name", "short_name", "description", "start_url", "scope", "display", "orientation",
            "background_color", "theme_color", "lang", "icons")
DEFAULT_PWA = {
    "name": "KRX 스윙 퀀트 대시보드",
    "short_name": "KRX 스윙",
    "description": "Track A 원안 vs Track B 2년 검증 개선안 — 국내 주식 스윙 리서치 대시보드",
    "start_url": "./index.html",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait-primary",
    "background_color": "#0a0e17",
    "theme_color": "#0a0e17",
    "lang": "ko",
    "icons": [],
}


# ------------------------------------------------------------------ 파일 입출력
def load_payload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i = src.index("{")
    j = src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def dump_data(path, header, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")


def deep_merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# ------------------------------------------------------------------ 시각 helpers
def parse_kst(s, default_time=None):
    """'YYYY-MM-DD HH:MM' / ISO 문자열 / 날짜만 → KST aware datetime (실패 시 None)."""
    if s is None:
        return None
    if isinstance(s, datetime):
        return s.astimezone(KST) if s.tzinfo else s.replace(tzinfo=KST)
    txt = str(s).strip()
    if not txt:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        txt = f"{txt}T{default_time or '15:30'}:00"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", txt):
        txt = txt.replace(" ", "T") + ":00"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", txt):
        txt = txt.replace(" ", "T")
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def iso_kst(dt):
    return dt.astimezone(KST).isoformat(timespec="seconds") if dt else None


def _price_num(v):
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        n = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return int(round(n)) if abs(n - round(n)) < 1e-9 else n


def _infer_quote_time(q):
    """observed_at 이 없던 구버전 quotes 의 관측 시각을 date·label 에서 복원."""
    date = str(q.get("date") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", str(q.get("label") or ""))
    if m:
        return parse_kst(f"{date} {int(m.group(1)):02d}:{m.group(2)}")
    return parse_kst(date, "15:30" if str(q.get("source")) == "picks" else "09:30")


def _norm_quote(q):
    """기존 quotes 항목을 새 구조(관측 시각·source/session·intraday_*/close_*)로 정규화."""
    if not isinstance(q, dict):
        return None
    price = _price_num(q.get("price"))
    if price is None:
        return None
    e = dict(q)
    e["price"] = price
    src = str(q.get("source") or "").strip()
    obs = parse_kst(q.get("observed_at")) or _infer_quote_time(q)
    if obs:
        e["observed_at"] = iso_kst(obs)
    if src in ("intraday", "picks"):
        e["source"] = src
        e["session"] = "intraday" if src == "intraday" else "close"
    if src == "intraday" or e.get("intraday_price") not in (None, ""):
        if e.get("intraday_price") in (None, ""):
            e["intraday_price"] = price
        if not e.get("intraday_observed_at") and obs:
            e["intraday_observed_at"] = iso_kst(obs)
        if not e.get("intraday_date"):
            e["intraday_date"] = str(q.get("date") or "")[:10]
        if not e.get("intraday_label"):
            e["intraday_label"] = q.get("label") or ""
    if src == "picks" or e.get("close_price") not in (None, ""):
        if e.get("close_price") in (None, ""):
            e["close_price"] = price
        if not e.get("close_observed_at") and obs:
            e["close_observed_at"] = iso_kst(obs)
        if not e.get("close_date"):
            e["close_date"] = str(q.get("date") or "")[:10]
        if not e.get("close_label"):
            e["close_label"] = q.get("label") or ""
    return e


def _session_bounds(date_str):
    """그 날의 KRX 정규장 시작·종료(HH:MM) — KRX_SPECIAL_OPEN(지연 개장) 반영 · 종료는 항상 15:30."""
    d = str(date_str or "")[:10]
    return KRX_SPECIAL_OPEN.get(d, KRX_REGULAR_OPEN), KRX_REGULAR_CLOSE


def _in_regular_session(dt):
    """dt(KST aware)가 해당 날짜 KRX 정규장(개장~15:30) 안인가 — 시간외 단일가·NXT 차단."""
    if dt is None:
        return False
    o, c = _session_bounds(dt.date().isoformat())
    m = dt.hour * 60 + dt.minute
    return _hhmm_minutes(o) <= m <= _hhmm_minutes(c)


def _close_obs_from_meta(meta):
    """확정 종가 관측 시각 — 기준일의 15:30 KRX 정규장 마감으로 고정(meta.closeObservedAt 의 임의 시각 무시)."""
    base = str((meta or {}).get("baseDate") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        return None
    return parse_kst(base, KRX_REGULAR_CLOSE)


def _anchor_close_obs(dt):
    """close_observed_at 을 그 날짜의 15:30 으로 고정(18:00 같은 임의 시각 차단)."""
    if dt is None:
        return None
    return dt.replace(hour=15, minute=30, second=0, microsecond=0)


def _recompute_quote_rep(e):
    """intraday_* 와 close_* 중 관측 시각이 더 늦은 후보를 대표 최신가(price)로 고른다.

    · 정규장(개장~15:30 · KRX_SPECIAL_OPEN 반영) 밖의 intraday 관측(시간외 단일가·NXT)은 후보에서 제외한다.
    · 확정 종가 관측 시각은 항상 그 날짜 15:30 으로 고정한다.
    """
    cands = []
    ip = _price_num(e.get("intraday_price"))
    io = parse_kst(e.get("intraday_observed_at"))
    if ip is not None and io and _in_regular_session(io):
        cands.append((io, 0, "intraday", ip, str(e.get("intraday_date") or e.get("date") or "")[:10],
                      e.get("intraday_label") or e.get("label") or ""))
    cp = _price_num(e.get("close_price"))
    co = _anchor_close_obs(parse_kst(e.get("close_observed_at")))
    if cp is not None and co:
        cands.append((co, 1, "picks", cp, str(e.get("close_date") or e.get("date") or "")[:10],
                      e.get("close_label") or e.get("label") or ""))
    if not cands:
        return
    # 관측 시각 우선, 같은 시각이면 확정 종가(1) 우선
    best = max(cands, key=lambda c: (c[0], c[1]))
    e["price"] = best[3]
    e["source"] = best[2]
    e["session"] = "intraday" if best[2] == "intraday" else "close"
    e["observed_at"] = iso_kst(best[0])
    e["date"] = best[4]
    e["label"] = best[5]


# ------------------------------------------------------------------ 검증
class PayloadError(Exception):
    pass


class SnapshotError(Exception):
    pass


class StaleRunError(SnapshotError):
    """더 최신 run_id 의 스냅샷이 이미 공개된 뒤 늦게 끝난 이전 run — 덮어쓰지 않는다."""
    pass


# ------------------------------------------------------------------ 잠금 · run_id · snapshot_id
def _lock_path(data_path):
    return os.path.join(os.path.dirname(os.path.abspath(data_path)), LOCK_NAME)


def _seq_path(data_path):
    return os.path.join(os.path.dirname(os.path.abspath(data_path)), SEQ_NAME)


@contextmanager
def snapshot_lock(data_path, timeout=60.0):
    """같은 data.js 를 쓰는 rebuild 끼리 직렬화하는 파일 잠금(fcntl.flock)."""
    lp = _lock_path(data_path)
    os.makedirs(os.path.dirname(lp), exist_ok=True)
    fh = open(lp, "a+")
    try:
        deadline = time.time() + timeout
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > deadline:
                    raise SnapshotError("스냅샷 잠금 대기 시간 초과")
                time.sleep(0.05)
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        fh.close()


def _read_published_ids(data_dir):
    """공개된 활성 포인터(ACTIVE.json) → manifest.json → data.js 순으로 (run_id, snapshot_id)."""
    ap = os.path.join(data_dir, SNAP_DIR_NAME, ACTIVE_NAME)
    try:
        with open(ap, encoding="utf-8") as f:
            m = json.load(f)
        if isinstance(m, dict) and (m.get("run_id") is not None or m.get("snapshot_id")):
            rid = int(m["run_id"]) if m.get("run_id") is not None else 0
            return rid, m.get("snapshot_id")
    except Exception:
        pass
    mp = os.path.join(data_dir, "manifest.json")
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
        if isinstance(m, dict) and (m.get("run_id") is not None or m.get("snapshot_id")):
            rid = int(m["run_id"]) if m.get("run_id") is not None else 0
            return rid, m.get("snapshot_id")
    except Exception:
        pass
    try:
        _, d = load_data(os.path.join(data_dir, "data.js"))
        m = d.get("manifest") or {}
        rid = int(m["run_id"]) if m.get("run_id") is not None else int(d.get("run_id") or 0)
        return rid, (m.get("snapshot_id") or d.get("snapshot_id"))
    except Exception:
        pass
    return 0, None


def _allocate_run_unlocked(data_path, now=None):
    """잠금을 이미 잡은 상태에서 단조 증가 run_id 와 공통 snapshot_id 를 발급."""
    now = now or datetime.now(KST)
    d = os.path.dirname(os.path.abspath(data_path))
    seq_p = _seq_path(data_path)
    cur = 0
    try:
        with open(seq_p, encoding="utf-8") as f:
            cur = int((f.read() or "0").strip() or 0)
    except Exception:
        cur = 0
    pub_id, _ = _read_published_ids(d)
    run_id = max(cur, pub_id) + 1
    tmp = seq_p + f".tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(run_id))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, seq_p)
    snapshot_id = f"{now.strftime('%Y%m%dT%H%M%S')}-r{run_id}-{secrets.token_hex(3)}"
    return run_id, snapshot_id


def allocate_run(data_path, now=None):
    """rebuild 시작 시점에 run_id·snapshot_id 를 예약(잠금 안에서 번호만 발급)."""
    with snapshot_lock(data_path):
        return _allocate_run_unlocked(data_path, now=now)


def _valid_issues(items, where):
    if isinstance(items, dict):
        items = items.get("items")
    if not isinstance(items, list):
        raise PayloadError(f"{where} 는 배열이어야 합니다")
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not str(it.get("title") or "").strip():
            raise PayloadError(f"{where}[{i}] 에 title 이 없습니다")
        if not str(it.get("summary") or "").strip():
            print(f"  ! {where}[{i}] summary 가 비어 있습니다(계속 진행)")


def validate(payload):
    intraday = payload.get("intraday")
    if isinstance(intraday, dict):
        rows = intraday.get("rows")
        if rows is not None:
            if not isinstance(rows, list):
                raise PayloadError("intraday.rows 는 배열이어야 합니다")
            for i, row in enumerate(rows):
                if (not isinstance(row, dict) or not str(row.get("code") or "").strip()
                        or row.get("price") in (None, "", 0)
                        or (isinstance(row.get("price"), (int, float)) and row.get("price") <= 0)):
                    raise PayloadError(f"intraday.rows[{i}] 에 code·price 가 없습니다(빈 값·0원 덮어쓰기 방지)")

    if "commonIssues" in payload and payload["commonIssues"] is not None:
        _valid_issues(payload["commonIssues"], "commonIssues")

    for track in ("A", "B"):
        picks = ((payload.get("tracks") or {}).get(track) or {}).get("picks") or []
        if not isinstance(picks, list):
            raise PayloadError(f"tracks.{track}.picks 는 배열이어야 합니다")
        for i, pick in enumerate(picks):
            if not isinstance(pick, dict):
                raise PayloadError(f"tracks.{track}.picks[{i}] 형식 오류")
            for field in ("issues", "news"):
                if field in pick and pick[field]:
                    _valid_issues(pick[field], f"tracks.{track}.picks[{i}].{field}")


def _hist_close_ref(code, base_date):
    """검증용 hist 확정 종가 — base_date 봉이 있으면 (date, close), 없으면 None(검증 생략)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(base_date or "")):
        return None
    try:
        import v4_metrics
        h = v4_metrics.hist_until(str(code), str(base_date))
    except Exception:
        return None
    if not h or not h.get("dates") or h.get("valid") is False:
        return None
    if h["dates"][-1] != str(base_date):
        return None
    try:
        return h["dates"][-1], float(h["c"][-1])
    except Exception:
        return None


# ------------------------------------------------------------------ S01(2027-01-01) 공통 — 기준일 가드 · flow5 · 지수 수급
QUOTES_MAX_AGE_BDAYS = 6          # quotes 캐시 최고 나이(매매거래일) — 초과 시 stale=true · 계산 입력 사용 금지
FLOW5_SOURCE = "네이버 금융 종목 추세(외국인·기관 순매수 수량 × 종가 근사)"
FLOW5_SESSION = "정규장 15:30"
MORNING_CHECK_REQUIRED_KEYS = ("track", "preOpenObservedAt", "source")
INDEX_SUPPLY_REQUIRED_KEYS = ("source", "observedAt", "status", "enteredBy", "enteredAt",
                              "baseDate", "session", "foreigner", "institution", "usedInCalculation")
# ------------------------------------------------------------------ S02(2027-01-01) — F4 · F6 · #146 관찰 로그
KRX_FOREIGNER_SOURCE = "KRX 정보데이터시스템 [12008] 투자자별 거래실적(외국인계 = 외국인 + 기타외국인)"
KRX_FOREIGNER_UNAVAILABLE_NOTE = "KRX [12008] 미연결 — 추정치·0 채움 없이 확인 불가(unavailable)"
KRX_FOREIGNER_REQUIRED_KEYS = ("source", "asOf", "status", "foreigner", "otherForeigner",
                                "foreignerTotal", "usedInCalculation")
KRX_FOREIGNER_STATUSES = ("provisional", "final", "unavailable")
INDEX_BASIS_TEXT = "원지수 종가 · 배당락 조정 없음 (TR 미사용)"
INDEX_BASIS_SOURCE = "index_hist.json 원지수 OHLCV (KOSPI/KOSDAQ 일봉)"


def _iso_from_ymd(s):
    s = str(s or "").strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    return m.group(1) if m else ""


def _prev_trading_day(date_str):
    """date_str(YYYY-MM-DD) 의 직전 매매거래일(KRX 휴장·주말 제외)."""
    try:
        d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date() - timedelta(days=1)
        for _ in range(40):
            if _is_trading_day(d):
                return d.isoformat()
            d -= timedelta(days=1)
    except Exception:
        pass
    return ""


def _business_days_between(d0, d1):
    """d0(YYYY-MM-DD) 다음날부터 d1(포함)까지 매매거래일 수 — d1<d0/형식오류면 None."""
    try:
        a = datetime.strptime(str(d0)[:10], "%Y-%m-%d").date()
        b = datetime.strptime(str(d1)[:10], "%Y-%m-%d").date()
    except Exception:
        return None
    if b < a:
        return None
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if _is_trading_day(d):
            n += 1
    return n


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def normalize_flow5(data):
    """S01 F3 — flow5 미수신/확인 불가를 0.0 으로 채우지 않고 null + status='unavailable' 로 정규화."""
    changed = 0
    base = str(((data or {}).get("meta") or {}).get("baseDate") or "")[:10]
    for tk in ("A", "B"):
        for p in ((((data or {}).get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if not isinstance(p, dict) or "flow5" not in p:
                continue
            fl = p.get("flow5") if isinstance(p.get("flow5"), dict) else {}
            st = str(fl.get("status") or "").lower()
            asof = str(fl.get("asOf") or "")
            unavailable = (st == "unavailable" or asof in ("", "확인 불가", "unavailable", "None")
                           or not (_is_num(fl.get("fr")) and _is_num(fl.get("orq"))))
            if unavailable:
                new = {"fr": None, "orq": None, "lastFr": None, "lastOr": None,
                       "asOf": "확인 불가", "status": "unavailable",
                       "source": fl.get("source") or FLOW5_SOURCE,
                       "session": fl.get("session") or FLOW5_SESSION, "baseDate": None}
            else:
                bd = _iso_from_ymd(asof) or base
                new = dict(fl)
                new["asOf"] = asof
                new["status"] = st if st in ("provisional", "final") else "provisional"
                new["source"] = fl.get("source") or FLOW5_SOURCE
                new["session"] = fl.get("session") or FLOW5_SESSION
                new["baseDate"] = bd
                new["fr"] = round(float(fl["fr"]), 1)
                new["orq"] = round(float(fl["orq"]), 1)
            if new != fl:
                p["flow5"] = new
                changed += 1
    return {"changed": changed}


def _flow5_errors(fl, where):
    """S01 F3 — flow5 빈칸→0.0 채움 차단 검증."""
    errs = []
    if not isinstance(fl, dict):
        return [f"{where}.flow5 객체 아님"]
    st = str(fl.get("status") or "").lower()
    asof = str(fl.get("asOf") or "")
    if st == "unavailable" or asof in ("확인 불가", "unavailable"):
        for k in ("fr", "orq", "lastFr", "lastOr"):
            if fl.get(k) is not None:
                errs.append(f"{where}.flow5 status=unavailable 인데 {k} 값 존재({fl.get(k)!r}) — 0.0 채움 금지(null만 허용)")
        if asof not in ("확인 불가", "unavailable"):
            errs.append(f"{where}.flow5 status=unavailable 인데 asOf 가 확인 불가가 아님: {asof!r}")
        if st != "unavailable":
            errs.append(f"{where}.flow5 asOf 확인 불가 인데 status 가 unavailable 이 아님: {st!r}")
    elif st in ("provisional", "final"):
        if asof in ("확인 불가", "unavailable") or not _iso_from_ymd(asof):
            errs.append(f"{where}.flow5 asOf 오류: {asof!r}")
        for k in ("fr", "orq"):
            if not _is_num(fl.get(k)):
                errs.append(f"{where}.flow5 {k} 결측({fl.get(k)!r}) — status={st} 인데 숫자 아님")
    else:
        errs.append(f"{where}.flow5 status 오류(또는 누락): {st!r} — provisional|final|unavailable")
    return errs


def _parse_index_supply_sentence(notes):
    """수기 market.notes 문장에서 코스피·코스닥 외국인/기관 순매수(억)를 추출."""
    out = {}
    joined = "\n".join(str(x) for x in (notes or []) if isinstance(x, str))
    for venue, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        m = re.search(label + r"\s*외국인\s*([+-]?[\d,]+(?:\.\d+)?)\s*억[^\n]{0,40}?기관\s*([+-]?[\d,]+(?:\.\d+)?)\s*억", joined)
        if m:
            try:
                out[venue] = {"foreigner": float(m.group(1).replace(",", "")),
                              "institution": float(m.group(2).replace(",", ""))}
            except ValueError:
                pass
    return out


def _supply_errors(data):
    """S01 F5 — 지수 수급 구조화 필드 · 잠정값 계산 입력 금지 · 수기 문장 충돌 검증."""
    errs = []
    mk = (data or {}).get("market") if isinstance((data or {}).get("market"), dict) else {}
    sup = mk.get("indexSupply")
    if not isinstance(sup, dict):
        return ["market.indexSupply 구조화 필드 누락"]
    for k in INDEX_SUPPLY_REQUIRED_KEYS:
        if k not in sup:
            errs.append(f"market.indexSupply.{k} 키 누락")
    if sup.get("status") not in ("provisional", "final"):
        errs.append(f"market.indexSupply.status 오류: {sup.get('status')!r} (provisional|final)")
    bd = str(((data.get("meta") or {}).get("baseDate") or ""))[:10]
    if sup.get("baseDate") and bd and str(sup.get("baseDate"))[:10] != bd:
        errs.append(f"market.indexSupply.baseDate {sup.get('baseDate')!r} ≠ 기준일 {bd}")
    if sup.get("session") not in (None, "정규장 15:30"):
        errs.append(f"market.indexSupply.session 오류: {sup.get('session')!r}")
    for k in ("foreigner", "institution"):
        if sup.get(k) is not None and not _is_num(sup.get(k)):
            errs.append(f"market.indexSupply.{k} 숫자 오류: {sup.get(k)!r}")
    if sup.get("observedAt") is not None and parse_kst(sup.get("observedAt")) is None:
        errs.append(f"market.indexSupply.observedAt 형식 오류: {sup.get('observedAt')!r}")
    if not str(sup.get("enteredBy") or "").strip():
        errs.append("market.indexSupply.enteredBy 누락(입력자 추적)")
    if parse_kst(sup.get("enteredAt")) is None:
        errs.append(f"market.indexSupply.enteredAt 형식 오류: {sup.get('enteredAt')!r}")
    # #227·#230 합의 가드 — 잠정(provisional) 수급은 게이트·성적 계산 입력에 들어갈 수 없다
    if sup.get("status") == "provisional" and sup.get("usedInCalculation") is not False:
        errs.append("market.indexSupply.status=provisional 인데 usedInCalculation 이 False 가 아님 — 잠정 수급은 게이트·성적 계산 입력 금지")
    if sup.get("status") == "provisional":
        for path, obj in (("market.kospiRegime", mk.get("kospiRegime")),
                          ("tracks.B.gate", (((data.get("tracks") or {}).get("B") or {}).get("gate")))):
            if isinstance(obj, dict) and any("supply" in str(k).lower() for k in obj.keys()):
                errs.append(f"{path} 에 지수 수급 키 존재 — 수급은 게이트 계산 입력이 아니다")
    # 수기 문장 ↔ 구조화 필드 충돌 체크
    parsed = _parse_index_supply_sentence(mk.get("notes") or [])
    for venue, got in parsed.items():
        target = sup if venue == "KOSPI" else (sup.get("kosdaq") if isinstance(sup.get("kosdaq"), dict) else {})
        for k in ("foreigner", "institution"):
            if target.get(k) is None:
                errs.append(f"market.indexSupply.{'kosdaq' if venue == 'KOSDAQ' else 'kospi'}.{k} 가 None 인데 수기 문장 값 {got[k]} 과 대조 불가")
            elif abs(float(target.get(k)) - float(got[k])) > 0.05:
                errs.append(f"지수 수급 충돌({venue}.{k}): 구조화 {target.get(k)} ≠ 수기 문장 {got[k]}")
    return errs


def default_krx_foreigner_supply(base_date=None):
    """S02 F4 — KRX [12008] 외국인계 미연결 상태의 정직한 기본값(unavailable · null)."""
    return {
        "source": KRX_FOREIGNER_SOURCE,
        "asOf": None,
        "status": "unavailable",
        "foreigner": None,
        "otherForeigner": None,
        "foreignerTotal": None,
        "unit": "억원",
        "usedInCalculation": False,
        "requestedBaseDate": base_date,
        "note": KRX_FOREIGNER_UNAVAILABLE_NOTE,
    }


def normalize_krx_foreigner_supply(data):
    """S02 F4 — 픽마다 KRX [12008] 외국인계 필드가 없으면 unavailable(null)로 둔다. flow5 는 건드리지 않는다."""
    changed = 0
    base = str(((data or {}).get("meta") or {}).get("baseDate") or "")[:10]
    for tk in ("A", "B"):
        for p in ((((data or {}).get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if not isinstance(p, dict):
                continue
            if not isinstance(p.get("krxForeignerSupply"), dict):
                p["krxForeignerSupply"] = default_krx_foreigner_supply(base)
                changed += 1
    return {"changed": changed}


def _krx_foreigner_errors(kx, where):
    """S02 F4 — KRX [12008] 외국인계(외국인+기타외국인) 구조·가드 검증.

    · status: provisional | final | unavailable
    · unavailable 이면 foreigner/otherForeigner/foreignerTotal 모두 null 만 허용(추정치·0 채움 금지)
    · provisional/final 이면 숫자 3종 + foreignerTotal == foreigner + otherForeigner + asOf(YYYY-MM-DD)
    · provisional 은 usedInCalculation:false 강제(계산·게이트 입력 금지)
    """
    errs = []
    if not isinstance(kx, dict):
        return [f"{where}.krxForeignerSupply 구조화 필드 누락/객체 아님"]
    for k in KRX_FOREIGNER_REQUIRED_KEYS:
        if k not in kx:
            errs.append(f"{where}.krxForeignerSupply.{k} 키 누락")
    if not str(kx.get("source") or "").strip():
        errs.append(f"{where}.krxForeignerSupply.source 누락")
    st = str(kx.get("status") or "").lower()
    if st not in KRX_FOREIGNER_STATUSES:
        errs.append(f"{where}.krxForeignerSupply.status 오류: {kx.get('status')!r} — provisional|final|unavailable")
    uic = kx.get("usedInCalculation")
    if not isinstance(uic, bool):
        errs.append(f"{where}.krxForeignerSupply.usedInCalculation 은 bool 이어야 함: {uic!r}")
    if st == "unavailable":
        for k in ("foreigner", "otherForeigner", "foreignerTotal"):
            if kx.get(k) is not None:
                errs.append(f"{where}.krxForeignerSupply status=unavailable 인데 {k} 값 존재({kx.get(k)!r}) — 추정치·0 채움 금지(null만 허용)")
        if uic is not False:
            errs.append(f"{where}.krxForeignerSupply status=unavailable 인데 usedInCalculation 이 false 가 아님")
    elif st in ("provisional", "final"):
        asof = str(kx.get("asOf") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", asof):
            errs.append(f"{where}.krxForeignerSupply.asOf 오류(YYYY-MM-DD): {asof!r}")
        num_ok = True
        for k in ("foreigner", "otherForeigner", "foreignerTotal"):
            if not _is_num(kx.get(k)):
                errs.append(f"{where}.krxForeignerSupply.{k} 숫자 결측/오류: {kx.get(k)!r} — status={st}")
                num_ok = False
        if num_ok and abs((float(kx["foreigner"]) + float(kx["otherForeigner"])) - float(kx["foreignerTotal"])) > 1e-6:
            errs.append(f"{where}.krxForeignerSupply.foreignerTotal({kx.get('foreignerTotal')}) ≠ foreigner+otherForeigner({float(kx['foreigner']) + float(kx['otherForeigner'])})")
        if st == "provisional" and uic is not False:
            errs.append(f"{where}.krxForeignerSupply.status=provisional 인데 usedInCalculation 이 False 가 아님 — 잠정 수급은 계산·게이트 입력 금지")
    return errs


def _index_basis_errors(data):
    """S02 F6 — 지수 기준 문안(원지수 종가 · 배당락 조정 없음 (TR 미사용)) 검증."""
    errs = []
    mk = (data or {}).get("market") if isinstance((data or {}).get("market"), dict) else {}
    ib = mk.get("indexBasis")
    if not isinstance(ib, dict):
        return ["market.indexBasis 기준 문안 누락"]
    if ib.get("text") != INDEX_BASIS_TEXT:
        errs.append(f"market.indexBasis.text 오류: {ib.get('text')!r} — '{INDEX_BASIS_TEXT}' 이어야 함")
    if ib.get("totalReturn") is not False:
        errs.append("market.indexBasis.totalReturn 은 false(TR 미사용)여야 함")
    if ib.get("dividendAdjusted") is not False:
        errs.append("market.indexBasis.dividendAdjusted 는 false(배당락 조정 없음)여야 함")
    if not str(ib.get("source") or "").strip():
        errs.append("market.indexBasis.source 누락")
    return errs


def _observation_log_errors(data):
    """S02 #146 — 관찰 로그 4건 요약 구조(data.observationLog) 검증."""
    import observation_log as ol  # noqa: E402 (지연 import — 순환 참조 방지)
    return ol.summary_errors((data or {}).get("observationLog"))


def apply_static_consistency(data):
    """P0-2·P0-3·P0-5 정적 문안을 데이터에서 생성·복구한다(재빌드·스냅샷 복원으로 원복 금지).

    · P0-5: principles 의 EXP-006 문구를 verification.rejected 의 EXP-006 판정(기각)에 맞춰 생성한다.
    · P0-2: tracks.A.da4(DA4 정책 + 픽별 EV 음수 경고)를 picks 에서 다시 계산한다.
    · P0-3: review 가 있는 history 행에 review.note = 종가→종가 참고치 (수치·다른 필드는 무변경).
    반환: 변경 요약 문자열 목록.
    """
    changes = []
    # P0-5 — principles vs verification.rejected 상태 모순 복구/생성
    ver = data.get("verification") if isinstance(data.get("verification"), dict) else {}
    rejected = ver.get("rejected") if isinstance(ver.get("rejected"), list) else []
    exp6 = next((x for x in rejected if isinstance(x, dict) and x.get("id") == "EXP-006"), None)
    p = data.get("principles") if isinstance(data.get("principles"), dict) else None
    if p and exp6 and str(exp6.get("verdict") or "").startswith("기각"):
        for b in p.get("buys") or []:
            if isinstance(b, dict) and "파이프라인 검증 전용" in str(b.get("title") or ""):
                if b.get("body") != EXP006_BUY_BODY:
                    b["body"] = EXP006_BUY_BODY
                    changes.append("principles.buys[파이프라인 검증 전용].body → EXP-006 기각 (코호트 A·B 모두)")
        for r in p.get("riskRules") or []:
            if isinstance(r, dict) and r.get("id") == "verification":
                if r.get("short") != EXP006_RISK_SHORT:
                    r["short"] = EXP006_RISK_SHORT
                    changes.append("principles.riskRules[verification].short → EXP-006 기각 (코호트 A·B 모두)")
                if r.get("desc") != EXP006_RISK_DESC:
                    r["desc"] = EXP006_RISK_DESC
                    changes.append("principles.riskRules[verification].desc → EXP-006 기각 (코호트 A·B 모두)")
    # P0-2 — Track A DA4 표기 + EV 음수 경고
    tracks = data.get("tracks") if isinstance(data.get("tracks"), dict) else {}
    A = tracks.get("A") if isinstance(tracks.get("A"), dict) else None
    if A is not None:
        picks = A.get("picks") if isinstance(A.get("picks"), list) else []
        neg = [x for x in picks if isinstance(x, dict) and isinstance(x.get("oos"), dict)
               and isinstance(x["oos"].get("ev"), (int, float)) and not isinstance(x["oos"].get("ev"), bool)
               and x["oos"]["ev"] < 0]
        da4 = {
            "finding": "DA4",
            "label": DA4_LABEL,
            "researchContract": DA4_RESEARCH_CONTRACT,
            "roleWarning": DA4_ROLE_WARNING,
            "note": DA4_NOTE,
            "atrFilter": None,
            "valueFilter": None,
            "evNegative": {
                "count": len(neg), "total": len(picks),
                "codes": [str(x.get("code")) for x in neg],
                "label": f"EV 음수 {len(neg)}/{len(picks)} — {DA4_ROLE_WARNING}",
            },
            "source": "감사 DA4(#303~#305 정정: atrFilter=None 은 정상 선언 · 5는 tracks.B 필드) — 표기·정책 정리",
        }
        if A.get("da4") != da4:
            A["da4"] = da4
            changes.append("tracks.A.da4 → DA4 표기·EV 음수 경고 재계산")
        if A.get("roleNote") != DA4_ROLE_NOTE:
            A["roleNote"] = DA4_ROLE_NOTE
            changes.append("tracks.A.roleNote → 비교 관찰군(검증 무관 · EV 음수 구간 경고)")
        for x in picks:
            if not isinstance(x, dict):
                continue
            ev = (x.get("oos") or {}).get("ev") if isinstance(x.get("oos"), dict) else None
            if isinstance(ev, (int, float)) and not isinstance(ev, bool) and ev < 0:
                warn = f"EV 음수 {ev:+.2f}% — {DA4_ROLE_WARNING}"
                if x.get("evWarning") != warn:
                    x["evWarning"] = warn
                    changes.append(f"tracks.A.picks[{x.get('code')}].evWarning 추가")
            elif "evWarning" in x:
                x.pop("evWarning", None)
                changes.append(f"tracks.A.picks[{x.get('code')}].evWarning 제거(EV 음수 아님)")
    # P0-2 — summary 의 관망 라벨 정정(기존 저장값이 옛 문구면 새 문구로)
    sm = data.get("summary") if isinstance(data.get("summary"), dict) else None
    if sm:
        dq = sm.get("dataQuality") if isinstance(sm.get("dataQuality"), dict) else None
        if dq and dq.get("label") == "검사한 종목 없음":
            dq["label"] = "관찰 대상 없음(관망)"
            changes.append("summary.dataQuality.label → 관찰 대상 없음(관망)")
        el = sm.get("eligibility") if isinstance(sm.get("eligibility"), dict) else None
        if el and el.get("reason") == "검사한 종목 없음(관망·비노출)":
            el["reason"] = "관찰 대상 없음(관망·비노출)"
            changes.append("summary.eligibility.reason → 관찰 대상 없음(관망·비노출)")
    # P0-3 — history[].review.note 참고치 명시(수치·다른 필드 무변경)
    for h in data.get("history") or []:
        if not isinstance(h, dict):
            continue
        rv = h.get("review")
        if isinstance(rv, dict) and (rv.get("A") or rv.get("B")):
            if rv.get("note") != REVIEW_REFERENCE_NOTE:
                rv["note"] = REVIEW_REFERENCE_NOTE
                changes.append(f"history[{h.get('date')}].review.note = 참고치 문구")
    return changes


def validate_snapshot(data, now=None):
    """공개 전 스냅샷 검증 — 오류 메시지 목록(빈 목록이면 통과)."""
    errs = []
    now = now or datetime.now(KST)
    if not isinstance(data, dict):
        return ["data 가 객체가 아닙니다"]

    meta = data.get("meta")
    base_bd = str((meta or {}).get("baseDate") or "")[:10] if isinstance(meta, dict) else ""
    if not isinstance(meta, dict):
        errs.append("meta 없음")
    else:
        bd = str(meta.get("baseDate") or "")
        bdd = parse_kst(bd) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", bd) else None
        if bdd is None:
            errs.append(f"meta.baseDate 형식 오류: {bd!r}")
        elif bdd.date() > now.date() + timedelta(days=1):
            errs.append(f"meta.baseDate 가 미래입니다: {bd}")
        if meta.get("updatedAt"):
            ud = parse_kst(meta.get("updatedAt"))
            if ud is None:
                errs.append(f"meta.updatedAt 시각 형식 오류: {meta.get('updatedAt')!r}")
            elif ud > now + timedelta(minutes=5):
                errs.append("meta.updatedAt 가 미래 시각입니다")
        if meta.get("closeObservedAt"):
            co_m = parse_kst(meta.get("closeObservedAt"))
            if co_m is None:
                errs.append(f"meta.closeObservedAt 시각 형식 오류: {meta.get('closeObservedAt')!r}")
            elif bdd is not None and (co_m.date().isoformat() != bdd.date().isoformat()
                                     or co_m.hour != 15 or co_m.minute != 30):
                errs.append(f"meta.closeObservedAt 는 기준일 {bd} 15:30 KRX 정규장 마감으로 고정이어야 합니다: "
                            f"{meta.get('closeObservedAt')!r}")

    # 매수 금지 · 파이프라인 검증 전용 배너 강제(EXP-001 기각)
    ver = data.get("verification")
    if not isinstance(ver, dict) or str(ver.get("banner") or "").strip() != VERIFY_BANNER:
        errs.append(f"verification.banner 누락/불일치 — {VERIFY_BANNER} 강제 노출 필수")

    tracks = data.get("tracks")
    total_picks = 0
    if not isinstance(tracks, dict):
        errs.append("tracks 없음")
    else:
        for tk in ("A", "B"):
            tr = tracks.get(tk)
            if not isinstance(tr, dict):
                errs.append(f"tracks.{tk} 없음")
                continue
            if tk == "B":
                for rk in ("role", "roleLabel"):
                    rv = str(tr.get(rk) or "")
                    if "주력 후보" in rv or rv != TRACK_B_ROLE:
                        errs.append(f"tracks.B.{rk} 구버전/누락 — '{TRACK_B_ROLE}' 이어야 합니다")
                g = tr.get("gate")
                if isinstance(g, dict) and tr.get("entryBlocked") is not None:
                    gb = ((g.get("above20Sma") is not True) or ("관망" in str(g.get("status") or ""))
                          or ("보류" in str(g.get("status") or "")))
                    if bool(tr.get("entryBlocked")) != gb:
                        errs.append("tracks.B.entryBlocked 와 시장 국면 게이트 상태 불일치")
            picks = tr.get("picks")
            if not isinstance(picks, list):
                errs.append(f"tracks.{tk}.picks 배열 아님")
                continue
            if len(picks) > 5:
                errs.append(f"tracks.{tk}.picks 개수 {len(picks)} > 5")
            total_picks += len(picks)
            seen_codes, seen_ranks = set(), set()
            for i, p in enumerate(picks):
                if not isinstance(p, dict):
                    errs.append(f"tracks.{tk}.picks[{i}] 객체 아님")
                    continue
                missing = [f for f in REQUIRED_PICK_FIELDS if p.get(f) in (None, "")]
                if missing:
                    errs.append(f"tracks.{tk}.picks[{i}]({p.get('name') or '?'}) 필수 필드 누락: {','.join(missing)}")
                code = str(p.get("code") or "")
                if not re.fullmatch(r"\d{6}", code):
                    errs.append(f"tracks.{tk}.picks[{i}] 코드 오류: {code!r}")
                elif code in seen_codes:
                    errs.append(f"tracks.{tk}.picks 코드 중복: {code}")
                seen_codes.add(code)
                rank = p.get("rank")
                if rank in seen_ranks:
                    errs.append(f"tracks.{tk}.picks 순위 중복: {rank}")
                seen_ranks.add(rank)
                for f in ("close", "target", "stop", "atr"):
                    v = p.get(f)
                    if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                        errs.append(f"tracks.{tk}.picks[{i}].{f} 값 오류: {v!r}")
                cl, tg, st = p.get("close"), p.get("target"), p.get("stop")
                if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (cl, tg, st)):
                    if not (st < cl < tg):
                        errs.append(f"tracks.{tk}.picks[{i}]({p.get('name')}) 가격 순서 오류(stop<close<target)")
                # picks.close ↔ hist 15:30 확정종가 교차검증 — 시간외·NXT·비정상 급등 차단
                if isinstance(cl, (int, float)) and not isinstance(cl, bool) and cl > 0 and base_bd:
                    ref = _hist_close_ref(code, base_bd)
                    if ref is not None:
                        hdate, hclose = ref
                        if hclose > 0:
                            diff_pct = (float(cl) / hclose - 1.0) * 100.0
                            if abs(diff_pct) > 0.5:
                                if abs(diff_pct) >= 15.0:
                                    errs.append(f"tracks.{tk}.picks[{i}]({p.get('name')}) close {cl:,} ↔ hist {hdate} 15:30 확정종가 "
                                                f"{hclose:,.0f} 불일치({diff_pct:+.2f}%) — 비정상 급등(시간외·NXT 가격 혼입 의심) 차단")
                                else:
                                    errs.append(f"tracks.{tk}.picks[{i}]({p.get('name')}) close {cl:,} ↔ hist {hdate} 15:30 확정종가 "
                                                f"{hclose:,.0f} 불일치({diff_pct:+.2f}%) — 확정종가 교차검증 실패")
    if total_picks == 0:
        errs.append("전체 추천 종목이 0개입니다")
    # 제외 분류(eligibility) — 있으면 형식 검사
    if isinstance(tracks, dict):
        for tk in ("A", "B"):
            for i, p in enumerate(((tracks.get(tk) or {}).get("picks") or [])):
                if not isinstance(p, dict) or "eligibility" not in p:
                    continue
                el = p.get("eligibility")
                if not isinstance(el, dict) or el.get("status") not in ("통과", "제외", "확인 불가"):
                    errs.append(f"tracks.{tk}.picks[{i}] eligibility 형식 오류")

    # S01 F3 — flow5 빈칸→0.0 채움 차단 검증 (flow5 가 있는 픽 전부)
    if isinstance(tracks, dict):
        for tk in ("A", "B"):
            for i, p in enumerate(((tracks.get(tk) or {}).get("picks") or [])):
                if isinstance(p, dict) and "flow5" in p:
                    errs += _flow5_errors(p.get("flow5"), f"tracks.{tk}.picks[{i}]")
    # S01 F5 — 지수 수급 구조화 필드 + 잠정값 계산 입력 금지 + 수기 문장 충돌
    errs += _supply_errors(data)
    # S02 F4 — KRX [12008] 외국인계 수급 구조화 필드(픽 전부 · flow5 와 별도) + 잠정·미연결 가드
    if isinstance(tracks, dict):
        for tk in ("A", "B"):
            for i, p in enumerate(((tracks.get(tk) or {}).get("picks") or [])):
                if isinstance(p, dict):
                    errs += _krx_foreigner_errors(p.get("krxForeignerSupply"), f"tracks.{tk}.picks[{i}]")
    # S02 F6 — 지수 기준 문안(원지수 종가 · 배당락 조정 없음 (TR 미사용))
    errs += _index_basis_errors(data)
    # S02 #146 — 관찰 로그 4건 구조·가드(관찰 전용 · 실규칙 미변경 · 계산 입력 금지)
    errs += _observation_log_errors(data)

    mo = data.get("morning")
    if isinstance(mo, dict):
        # S01 F1 — morning.sessionDate(기준 거래일) 필수, lastRun 날짜와 일치해야 한다
        msd = str(mo.get("sessionDate") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", msd):
            errs.append(f"morning.sessionDate 누락/형식 오류: {mo.get('sessionDate')!r}")
        else:
            derived = _morning_date(mo, data)
            if derived and msd != derived:
                errs.append(f"morning.sessionDate {msd} ≠ lastRun 기준 거래일 {derived}")
        # 08:52 예상체결가 로그(checks)와 09:02 확정 시초가 로그(open902)를 섞지 않는다
        checks = mo.get("checks")
        if checks is not None and not isinstance(checks, list):
            errs.append("morning.checks 배열 아님")
        if isinstance(checks, list):
            for i, c in enumerate(checks):
                if not isinstance(c, dict):
                    errs.append(f"morning.checks[{i}] 객체 아님")
                    continue
                # S01 F2 — preOpenObservedAt·source·track 키 존재 검사(null 허용, 키 누락 금지)
                for rk in MORNING_CHECK_REQUIRED_KEYS:
                    if rk not in c:
                        errs.append(f"morning.checks[{i}] 메타 키 누락: {rk} (null 이어도 키는 있어야 함)")
                if "track" in c and c.get("track") not in (None, "A", "B", "A+B"):
                    errs.append(f"morning.checks[{i}] track 값 오류: {c.get('track')!r}")
                stt = c.get("preOpenStatus")
                if stt is None:
                    errs.append(f"morning.checks[{i}] preOpenStatus 누락")
                elif stt == "unavailable":
                    if c.get("preOpen") not in (None, 0, ""):
                        errs.append(f"morning.checks[{i}] unavailable 인데 preOpen 값 존재(대체값 금지)")
                    if str(c.get("verdictA") or "") != "확인 불가" or str(c.get("verdictB") or "") != "확인 불가":
                        errs.append(f"morning.checks[{i}] unavailable 인데 판정이 확인 불가가 아님")
                elif stt == "ok":
                    if _price_num(c.get("preOpen")) is None:
                        errs.append(f"morning.checks[{i}] preOpen 오류")
                elif stt is not None:
                    errs.append(f"morning.checks[{i}] preOpenStatus 오류: {stt!r}")
                # S01 C5 — 수치 4필드(출처·기준일·세션·잠정/확정) 존재
                if not str(c.get("source") or "").strip() and stt == "ok":
                    errs.append(f"morning.checks[{i}] source 누락(예상체결가 수치 출처 필요)")
                if c.get("baseDate") not in (None, msd) and msd:
                    errs.append(f"morning.checks[{i}] baseDate {c.get('baseDate')!r} ≠ morning.sessionDate {msd}")
        o902 = mo.get("open902")
        if o902 is not None:
            if not isinstance(o902, list):
                errs.append("morning.open902 배열 아님")
            else:
                for i, c in enumerate(o902):
                    if not isinstance(c, dict):
                        errs.append(f"morning.open902[{i}] 객체 아님")
                        continue
                    # S01 F1 — sessionDate 필수 + morning.sessionDate 와 비교(미래 세션 금지 · 불일치는 직전 거래일 라벨 필수)
                    sd = str(c.get("sessionDate") or "")[:10]
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd):
                        errs.append(f"morning.open902[{i}] sessionDate 누락/형식 오류: {c.get('sessionDate')!r}")
                    elif msd and sd > msd:
                        errs.append(f"morning.open902[{i}] sessionDate {sd} 가 morning.sessionDate {msd} 이후 — 미래 세션 금지")
                    elif msd:
                        role = "current" if sd == msd else "prior"
                        if c.get("sessionRole") not in (None, role):
                            errs.append(f"morning.open902[{i}] sessionRole {c.get('sessionRole')!r} ≠ sessionDate 기준 {role}")
                        if role == "prior" and not re.search(r"직전 거래일\(" + re.escape(sd) + r"\)", str(c.get("label") or "")):
                            errs.append(f"morning.open902[{i}] 직전 거래일 라벨 누락: {c.get('label')!r}")
                    if c.get("kind") != "open_0902":
                        errs.append(f"morning.open902[{i}] kind 는 open_0902 여야 합니다")
                    elif _price_num(c.get("open")) is None:
                        errs.append(f"morning.open902[{i}] open 오류")
                    elif c.get("openObservedAt") and not re.fullmatch(r"\d{2}:\d{2}", str(c.get("openObservedAt"))):
                        errs.append(f"morning.open902[{i}] openObservedAt 형식 오류: {c.get('openObservedAt')!r}")
                    elif c.get("openTime") and not re.fullmatch(r"\d{2}:\d{2}", str(c.get("openTime"))):
                        errs.append(f"morning.open902[{i}] openTime 형식 오류: {c.get('openTime')!r}")
                    elif (c.get("openObservedAt") and c.get("openTime")
                          and _hhmm_minutes(c.get("openObservedAt")) < _hhmm_minutes(c.get("openTime"))):
                        errs.append(f"morning.open902[{i}] openObservedAt 이 개장 시각 전 — 확정 시초가 아님")

    intr = data.get("intraday")
    if isinstance(intr, dict):
        rows = intr.get("rows")
        if rows is not None and not isinstance(rows, list):
            errs.append("intraday.rows 배열 아님")
        if isinstance(rows, list):
            seen_it = set()
            for i, r in enumerate(rows):
                if not isinstance(r, dict):
                    errs.append(f"intraday.rows[{i}] 객체 아님")
                    continue
                code = str(r.get("code") or "")
                if not re.fullmatch(r"\d{6}", code):
                    errs.append(f"intraday.rows[{i}] 코드 오류: {code!r}")
                if _price_num(r.get("price")) is None:
                    errs.append(f"intraday.rows[{i}] price 오류")
                key = (code, str(r.get("track") or ""))
                if key in seen_it:
                    errs.append(f"intraday.rows 중복: {key}")
                seen_it.add(key)
        asof = parse_kst(intr.get("asOf")) if intr.get("asOf") else None
        if intr.get("asOf") and asof is None:
            errs.append(f"intraday.asOf 시각 형식 오류: {intr.get('asOf')!r}")
        if asof and asof > now + timedelta(minutes=5):
            errs.append("intraday.asOf 가 미래 시각입니다")
        idate = str(intr.get("date") or (intr.get("asOf") or ""))[:10]
        if isinstance(rows, list) and rows:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", idate) and base_bd and idate < base_bd:
                errs.append(f"intraday 가 이전 기준일({idate}) 데이터 — 현재 기준일 {base_bd}와 불일치(정리 필요)")
            if asof and not _in_regular_session(asof):
                so, sc = _session_bounds(asof.date().isoformat())
                errs.append(f"intraday.asOf {asof.strftime('%H:%M')} 가 정규장({so}~{sc}) 밖 — "
                            "시간외·NXT 가격은 확정종가를 대체할 수 없습니다")

    quotes = data.get("quotes")
    if not isinstance(quotes, dict) or not quotes:
        errs.append("quotes 없음 또는 비어 있음")
    else:
        for code, q in quotes.items():
            if not re.fullmatch(r"\d{6}", str(code)):
                errs.append(f"quotes 키 오류: {code!r}")
                continue
            if not isinstance(q, dict):
                errs.append(f"quotes[{code}] 객체 아님")
                continue
            if _price_num(q.get("price")) is None:
                errs.append(f"quotes[{code}] price 오류")
            qd = str(q.get("date") or "")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", qd) or parse_kst(qd) is None:
                errs.append(f"quotes[{code}] date 오류: {qd!r}")
            obs = parse_kst(q.get("observed_at"))
            if obs is None:
                errs.append(f"quotes[{code}] observed_at 없음/오류")
            elif obs > now + timedelta(minutes=5):
                errs.append(f"quotes[{code}] observed_at 미래 시각")
            src = q.get("source")
            if src not in ("intraday", "picks"):
                errs.append(f"quotes[{code}] source 오류: {src!r}")
            io = parse_kst(q.get("intraday_observed_at"))
            co = parse_kst(q.get("close_observed_at"))
            io_ok = bool(io and _in_regular_session(io))
            if co and (co.hour != 15 or co.minute != 30):
                errs.append(f"quotes[{code}] close_observed_at 은 15:30 고정이어야 합니다: {q.get('close_observed_at')!r}")
            if src == "intraday":
                if io is None:
                    errs.append(f"quotes[{code}] source=intraday 인데 intraday_observed_at 없음")
                elif not io_ok:
                    errs.append(f"quotes[{code}] 정규장 밖 관측({io.strftime('%H:%M')} · 시간외·NXT)이 대표 시세를 덮음 — 차단")
            if io_ok and co and src in ("intraday", "picks"):
                win = "picks" if _anchor_close_obs(co) >= io else "intraday"
                if src != win:
                    errs.append(f"quotes[{code}] 대표 시세 불일치(관측 시각 기준 {win} 우선, source={src})")

    hist = data.get("history")
    if hist is not None:
        if not isinstance(hist, list):
            errs.append("history 배열 아님")
        else:
            dates = []
            for i, h in enumerate(hist):
                if not isinstance(h, dict):
                    errs.append(f"history[{i}] 객체 아님")
                    continue
                d = str(h.get("date") or "")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or parse_kst(d) is None:
                    errs.append(f"history[{i}].date 오류: {d!r}")
                dates.append(d)
            if len(set(dates)) != len(dates):
                errs.append("history 날짜 중복")
            if dates != sorted(dates):
                errs.append("history 날짜 정렬 안 됨")

    # 스냅샷 세트 일관성 — data 와 내장 manifest 의 snapshot_id·run_id 가 다르면 혼합본으로 거부
    mf = data.get("manifest")
    if isinstance(mf, dict) and data.get("snapshot_id"):
        if mf.get("snapshot_id") and mf.get("snapshot_id") != data.get("snapshot_id"):
            errs.append("data 와 manifest 의 snapshot_id 불일치")
        if mf.get("run_id") is not None and data.get("run_id") is not None \
                and int(mf.get("run_id")) != int(data.get("run_id")):
            errs.append("data 와 manifest 의 run_id 불일치")

    # P0-5 회귀 검출 — principles 의 EXP-006 상태가 verification.rejected 의 기각과 모순되면 오류
    pv = data.get("principles") if isinstance(data.get("principles"), dict) else None
    if pv and isinstance(ver, dict):
        rej_ids = {x.get("id") for x in (ver.get("rejected") or []) if isinstance(x, dict)}
        if "EXP-006" in rej_ids:
            ptxt = json.dumps(pv, ensure_ascii=False)
            if re.search(r"EXP-006[^\"]{0,80}대기", ptxt):
                errs.append("principles EXP-006 문구가 verification.rejected(기각)와 모순 — '대기' 금지")

    # 규칙 상태 기계(riskState) — 필드 형식·스냅샷 일치
    rs = data.get("riskState")
    if rs is not None:
        if not isinstance(rs, dict):
            errs.append("riskState 객체 아님")
        else:
            if rs.get("halt_state") not in ("normal", "stage1", "stage2"):
                errs.append(f"riskState.halt_state 오류: {rs.get('halt_state')!r}")
            for f in ("peak_equity", "global_peak", "halt_equity"):
                v = rs.get(f)
                if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0):
                    errs.append(f"riskState.{f} 값 오류: {v!r}")
            fp = rs.get("frac_pct")
            if fp is not None and (not isinstance(fp, (int, float)) or isinstance(fp, bool) or not (0 < fp <= 100)):
                errs.append(f"riskState.frac_pct 값 오류: {fp!r}")
            fm = rs.get("frac_mode")
            if fm is not None and fm not in (RISK_FRAC_FULL, RISK_FRAC_LOW):
                errs.append(f"riskState.frac_mode 오류: {fm!r}")
            trs = rs.get("transitions")
            if trs is not None and not isinstance(trs, list):
                errs.append("riskState.transitions 배열 아님")
            elif isinstance(trs, list) and len(trs) > 60:
                errs.append("riskState.transitions 개수 초과")
            if rs.get("snapshot_id") and data.get("snapshot_id") and rs.get("snapshot_id") != data.get("snapshot_id"):
                errs.append("riskState 와 data 의 snapshot_id 불일치")
    return errs


def check_snapshot_set(data_path):
    """data.js · data.json · manifest.json 세 파일의 snapshot_id·run_id 일치 여부(불일치 오류 목록)."""
    d = os.path.dirname(os.path.abspath(data_path))
    errs = []
    _, data_js = load_data(data_path)
    try:
        data_json = json.load(open(os.path.join(d, "data.json"), encoding="utf-8"))
    except Exception as e:
        data_json = None
        errs.append(f"data.json 읽기 실패: {type(e).__name__}")
    try:
        man = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))
    except Exception as e:
        man = None
        errs.append(f"manifest.json 읽기 실패: {type(e).__name__}")
    sets = {"data.js": (data_js.get("snapshot_id"), data_js.get("run_id")),
            "data.js#manifest": ((data_js.get("manifest") or {}).get("snapshot_id"),
                                (data_js.get("manifest") or {}).get("run_id"))}
    if data_json is not None:
        sets["data.json"] = (data_json.get("snapshot_id"), data_json.get("run_id"))
    if man is not None:
        sets["manifest.json"] = (man.get("snapshot_id"), man.get("run_id"))
    snaps = {k: v for k, v in sets.items() if v[0] or v[1]}
    if snaps:
        ids = {v[0] for v in snaps.values()}
        rids = {v[1] for v in snaps.values()}
        if len(ids) > 1:
            errs.append("snapshot_id 불일치: " + ", ".join(f"{k}={v[0]}" for k, v in snaps.items()))
        if len(rids) > 1:
            errs.append("run_id 불일치: " + ", ".join(f"{k}={v[1]}" for k, v in snaps.items()))
    return errs


# ------------------------------------------------------------------ history
def _md_label(date_str):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        return f"{d.month}/{d.day}({WEEK[d.weekday()]}) 종가 기준"
    except Exception:
        return f"{date_str} 종가 기준"


def _snap_entry_signals(p):
    """신호 시점의 진입 가능 정보 — 성적표 민감도 진단의 '진입 가능 N' 근거(사후 정보 섞지 않음)."""
    el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else {}
    pb = p.get("pullbackEntry") if isinstance(p.get("pullbackEntry"), dict) else {}
    st = str(el.get("status") or "")
    out = {
        "entryMode": (str(pb.get("mode") or "") or None),
        "entryOverheated": (bool(pb.get("overheated")) if pb else None),
        "eligibilityStatus": (st or None),
        "entryBlockedSignal": bool(p.get("eligibilityBlocked") is True or p.get("entryBlocked") is True
                                    or p.get("heatBlocked") is True or st in ("확인 불가", "제외")),
    }
    return out


def snapshot_entry(data, date, label=None):
    """현재 tracks 의 TOP 5 를 history 항목으로 만듭니다."""
    entry = {"date": date, "label": label or _md_label(date), "status": "진행중", "asOf": date,
             "tracks": {}}
    for track in ("A", "B"):
        tr = (data.get("tracks") or {}).get(track) or {}
        picks = []
        for p in tr.get("picks") or []:
            if not isinstance(p, dict):
                continue
            snap = {k: p.get(k) for k in SNAP_FIELDS if k in p}
            for k, v in _snap_entry_signals(p).items():
                if v is not None:
                    snap[k] = v
            picks.append(snap)
        rule = dict(RULES[track])
        if isinstance(tr.get("rule"), dict):
            for k in ("target", "stop", "hold"):
                if isinstance(tr["rule"].get(k), (int, float)):
                    rule[k] = tr["rule"][k]
        entry["tracks"][track] = {"label": f"Track {track}", "rule": rule, "picks": picks}
    return entry


def history_keys(data):
    hist = data.get("history")
    return {h.get("date") for h in hist if isinstance(h, dict)} if isinstance(hist, list) else set()


def archive_previous(data, new_base):
    """기준일이 바뀌면 병합 전 화면의 추천을 history 에 남깁니다(같은 날짜는 보존)."""
    old_base = (data.get("meta") or {}).get("baseDate")
    if not old_base or not new_base or old_base == new_base:
        return None
    if old_base in history_keys(data):
        return None
    if not any(((data.get("tracks") or {}).get(t) or {}).get("picks") for t in ("A", "B")):
        return None
    label = (data.get("meta") or {}).get("baseDateLabel") or _md_label(old_base)
    entry = snapshot_entry(data, old_base, label)
    data.setdefault("history", []).append(entry)
    print(f"  · history 누적 {old_base} ({label}) — {(data.get('meta') or {}).get('baseDate')} 기준 추천")
    return entry


def ensure_current_snapshot(data):
    base = (data.get("meta") or {}).get("baseDate")
    if not base or base in history_keys(data):
        return
    if not any(((data.get("tracks") or {}).get(t) or {}).get("picks") for t in ("A", "B")):
        return
    label = (data.get("meta") or {}).get("baseDateLabel") or _md_label(base)
    data.setdefault("history", []).append(snapshot_entry(data, base, label))
    print(f"  · history 에 현재 기준일 스냅샷 추가 {base}")


def sort_history(data):
    hist = data.get("history")
    if isinstance(hist, list):
        data["history"] = sorted(hist, key=lambda h: str(h.get("date") or ""))


# ------------------------------------------------------------------ 성적표 구간 태그 (2026-12-25 오염 분리)
# history 각 기준일의 기준가·평가가 어떤 가격 기준으로 기록됐는지, 어떤 규칙 시기인지 태깅한다.
#  · priceBasis: minute_1530(정규장 15:30 분봉 확정) | daily_after_hours(시간외 단일가 포함 일봉 · 오염 구간) | mixed
#  · ruleEpoch : legacy(2026-12-22 개편 전 구 규칙) | verify_1222(검증 전용 개편 이후 — Track B C+KOSPI 20일선 · 모의 관찰)
# 11/27~12/22 기록은 시간외 단일가가 섞인 네이버 일봉 종가로 계산됐고(12/21·12/22 review 포함 — hist 정규장 복원은 12/24 저녁),
# 12/23 기준일부터 정규장 15:30 분봉 확정 종가로 기록됐다(data 실측 대조: 12/23·12/24 pick.close = hist 분봉 종가 일치).
PRICE_BASIS_MINUTE_FROM = "2026-12-23"
RULE_EPOCH_VERIFY_FROM = "2026-12-21"
PRICE_BASIS_LABELS = {
    "minute_1530": "정규장 15:30 분봉 기준",
    "daily_after_hours": "시간외 포함 일봉 기준(오염 구간) — 정규장 확정 종가 아님",
    "mixed": "혼합(정규장 분봉·시간외 포함 일봉)",
}
RULE_EPOCH_LABELS = {
    "legacy": "구 규칙(2026-12-22 개편 전)",
    "verify_1222": "검증 전용 개편(2026-12-22~) — 매수 금지 · 모의 관찰",
}


def _entry_price_basis(date_str):
    d = str(date_str or "")[:10]
    return "minute_1530" if (d and d >= PRICE_BASIS_MINUTE_FROM) else "daily_after_hours"


def _entry_rule_epoch(date_str):
    d = str(date_str or "")[:10]
    return "verify_1222" if (d and d >= RULE_EPOCH_VERIFY_FROM) else "legacy"


def tag_history_basis(data):
    """history 각 항목·트랙·review 에 priceBasis·ruleEpoch 를 단다(멱등 · 날짜 규칙)."""
    hist = data.get("history")
    out = {"tagged": 0, "priceBasis": {}, "ruleEpoch": {}}
    if not isinstance(hist, list):
        return out
    for entry in hist:
        if not isinstance(entry, dict) or not entry.get("date"):
            continue
        pb = _entry_price_basis(entry.get("date"))
        ep = _entry_rule_epoch(entry.get("date"))
        entry["priceBasis"] = pb
        entry["priceBasisLabel"] = PRICE_BASIS_LABELS.get(pb)
        entry["ruleEpoch"] = ep
        entry["ruleEpochLabel"] = RULE_EPOCH_LABELS.get(ep)
        for tk in ("A", "B"):
            tr = (entry.get("tracks") or {}).get(tk)
            if isinstance(tr, dict):
                tr["priceBasis"] = pb
                tr["ruleEpoch"] = ep
        rv = entry.get("review")
        if isinstance(rv, dict):
            rv["priceBasis"] = pb
            rv["ruleEpoch"] = ep
        out["tagged"] += 1
        out["priceBasis"][pb] = out["priceBasis"].get(pb, 0) + 1
        out["ruleEpoch"][ep] = out["ruleEpoch"].get(ep, 0) + 1
    return out


def tag_performance_basis(data):
    """2년 백테스트·워크포워드·비용 스트레스 고지 — 전 구간 네이버 일봉(시간외 단일가 포함) 기준."""
    bt = data.get("backtest")
    if not isinstance(bt, dict):
        return None
    bt["priceBasis"] = "daily_after_hours"
    bt["priceBasisLabel"] = "네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가 아님"
    bt["priceBasisNote"] = ("2년 백테스트(500거래일)·워크포워드·비용 스트레스는 전 구간 네이버 일봉 기준입니다 — "
                           "일봉 종가·고가·저가·거래량에 시간외 단일가 체결이 포함돼 정규장 15:30 확정 종가가 아닙니다(정규장 보정 0/500거래일).")
    wf = bt.get("walkforward")
    if isinstance(wf, dict):
        wf["priceBasis"] = "daily_after_hours"
    return {"backtest": bt["priceBasis"]}


# ------------------------------------------------------------------ 성적표 민감도 진단 (2026-12-23 P1)
# 평균·중앙값·최대 기여 1종목·ex-top1 — 허수(1종목 의존)를 걷어내는 진단용 지표.
# ex-top1은 민감도 진단용이며 실현 성적 대체값이 아니다.
COST_ASSUMPTION = {"basePct": 0.30, "altPct": 0.35,
                   "note": "왕복 거래비용 — 세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p"}
SENS_DISCLAIMER = "ex-top1·중앙값은 민감도 진단용 — 실현 성적 대체값 아님."


def _entry_rule_text(track, rule):
    r = rule if isinstance(rule, dict) else {}
    if track == "A":
        return (f"익일 시가 진입 · 시초가 +5% 이상 진입 금지(+2~5%는 1/3) · 목표 +{r.get('target', 10)}% · "
                f"손절 -{r.get('stop', 5)}% · 보유 {r.get('hold', 10)}거래일")
    return (f"익일 시가 진입 · 시초가 +2% 이상 진입 금지 · 목표 +{r.get('target', 10)}% · "
            f"손절 -{r.get('stop', 7)}% · 보유 {r.get('hold', 15)}거래일")


def _cohort_entry_summary(picks, rejected):
    """신호 시점 진입 가능 N — 과열·눌림 대기·분류 확인 불가·제외를 나눠 센다."""
    if not picks:
        return None
    known = wait = unverified = excluded = ready = 0
    for p in picks:
        if not isinstance(p, dict):
            continue
        st = p.get("eligibilityStatus")
        if st is None and "entryMode" not in p and "entryOverheated" not in p:
            continue
        known += 1
        st = str(st or "")
        mode = str(p.get("entryMode") or "")
        wait_pick = (p.get("entryOverheated") is True) or bool(re.search(r"눌림|대기", mode))
        if st == "확인 불가":
            unverified += 1
        elif st == "제외":
            excluded += 1
        if wait_pick:
            wait += 1
        atr = p.get("atr")
        try:
            atr_bad = atr is not None and float(atr) > 5
        except (TypeError, ValueError):
            atr_bad = False
        if st == "통과" and p.get("entryBlockedSignal") is not True and not wait_pick and not atr_bad:
            ready += 1
    if known == 0:
        return {"eligibleN": None, "waitN": None, "unverifiedN": None, "excludedN": None,
                "readyByFilterN": None, "verificationOnly": bool(rejected),
                "knownSignalInfo": 0, "note": "신호 시점 진입 가능 정보 미보존 — 미확인"}
    eligible = 0 if rejected else ready
    bits = [f"진입 가능 {eligible}" + ("(검증 전용)" if rejected and ready > 0 else "")]
    bits.append(f"과열·눌림 대기 {wait}")
    if unverified:
        bits.append(f"분류 확인 불가 {unverified}")
    if excluded:
        bits.append(f"제외 분류 {excluded}")
    if ready and rejected:
        bits.append(f"필터 통과 {ready}")
    return {"eligibleN": eligible, "readyByFilterN": ready, "waitN": wait,
            "unverifiedN": unverified, "excludedN": excluded, "verificationOnly": bool(rejected),
            "knownSignalInfo": known, "note": " · ".join(bits)}


def _cohort_returns_from_postreview(entry, post):
    """morning.postReview(다음 거래일 확정 종가) 중 이 코호트와 코드 집합이 정확히 맞는 것만 쓴다."""
    if not isinstance(post, list) or not post:
        return None
    by_track = {}
    for it in post:
        if not isinstance(it, dict):
            continue
        tr = str(it.get("track") or "")
        code = str(it.get("code") or "").strip()
        ret = it.get("ret")
        if tr not in ("A", "B") or not re.fullmatch(r"\d{6}", code):
            continue
        if not isinstance(ret, (int, float)) or isinstance(ret, bool):
            return None
        cl = it.get("close")
        cl = float(cl) if isinstance(cl, (int, float)) and not isinstance(cl, bool) and cl > 0 else None
        by_track.setdefault(tr, {})[code] = {"ret": float(ret), "close": cl}
    out = {}
    for tk in ("A", "B"):
        picks = ((entry.get("tracks") or {}).get(tk) or {}).get("picks") or []
        if not picks:
            continue
        m = by_track.get(tk) or {}
        if set(m.keys()) != {str(p.get("code")) for p in picks}:
            return None
        out[tk] = [{"name": p.get("name"), "code": str(p.get("code")), "ret": round(m[str(p.get("code"))]["ret"], 2),
                    "close": m[str(p.get("code"))]["close"]} for p in picks]
    return out or None


def _cohort_returns_from_review(entry):
    """history 항목의 review[tk].returns(코드별 또는 숫자 배열)에서 종목별 수익률을 읽는다."""
    out = {}
    rv = entry.get("review") if isinstance(entry.get("review"), dict) else {}
    for tk in ("A", "B"):
        picks = ((entry.get("tracks") or {}).get(tk) or {}).get("picks") or []
        if not picks:
            continue
        r = rv.get(tk) if isinstance(rv.get(tk), dict) else {}
        rows = r.get("returns")
        if not isinstance(rows, list) or not rows:
            continue
        codes = [str(p.get("code")) for p in picks]
        if all(isinstance(x, dict) for x in rows):
            m = {str(x.get("code")): x.get("ret") for x in rows}
            if set(m.keys()) != set(codes) or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                      for v in m.values()):
                continue
            out[tk] = [{"name": p.get("name"), "code": str(p.get("code")), "ret": round(float(m[str(p.get("code"))]), 2)}
                       for p in picks]
        elif len(rows) == len(picks) and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in rows):
            out[tk] = [{"name": p.get("name"), "code": str(p.get("code")), "ret": round(float(x), 2)}
                       for p, x in zip(picks, rows)]
    return out or None


def _cohort_returns_from_quotes(data, entry):
    """quotes 에 이 기준일보다 뒤의 같은 날 확정종가가 모든 픽에 있을 때만 종가→종가 수익률을 계산한다."""
    d = str(entry.get("date") or "")[:10]
    quotes = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    out = {}
    eval_dates = set()
    for tk in ("A", "B"):
        picks = ((entry.get("tracks") or {}).get(tk) or {}).get("picks") or []
        if not picks:
            continue
        rows = []
        for p in picks:
            q = quotes.get(str(p.get("code") or ""))
            if not isinstance(q, dict):
                return None, None
            cd = str(q.get("close_date") or "")[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cd) or cd <= d:
                return None, None
            try:
                cp = float(q.get("close_price"))
                base = float(p.get("close"))
            except (TypeError, ValueError):
                return None, None
            if base <= 0 or cp <= 0:
                return None, None
            rows.append({"name": p.get("name"), "code": str(p.get("code")),
                         "ret": round((cp / base - 1.0) * 100.0, 2)})
            eval_dates.add(cd)
        out[tk] = rows
    if not out or len(eval_dates) != 1:
        return None, None
    return out, eval_dates.pop()


def _median(vals):
    s = sorted(vals)
    n = len(s)
    if not n:
        return None
    m = n // 2
    return float(s[m]) if n % 2 else (float(s[m - 1]) + float(s[m])) / 2.0


def _sens_stats(items):
    """평균·중앙값·최대 기여(|기여| 최대 1종목)·ex-top1(그 종목 제외 평균) — 비용 전/후(0.30·0.35%)."""
    rets = [float(x["ret"]) for x in items]
    n = len(rets)
    if not n:
        return None
    avg = sum(rets) / n
    med = _median(rets)
    contribs = [r - avg for r in rets]
    idx = max(range(n), key=lambda i: abs(contribs[i]))
    rest = [rets[i] for i in range(n) if i != idx]
    ex = (sum(rest) / len(rest)) if rest else None
    base_c, alt_c = COST_ASSUMPTION["basePct"], COST_ASSUMPTION["altPct"]
    return {
        "n": n,
        "avg": round(avg, 2),
        "median": round(med, 2),
        "avgNet30": round(avg - base_c, 2),
        "avgNet35": round(avg - alt_c, 2),
        "top": {"name": items[idx]["name"], "code": items[idx]["code"],
                "ret": round(rets[idx], 2), "contribution": round(contribs[idx], 2)},
        "topBasis": "absContribution",
        "exTop1": (round(ex, 2) if ex is not None else None),
        "exTop1Net30": (round(ex - base_c, 2) if ex is not None else None),
        "returns": [dict([("name", x["name"]), ("code", x["code"]), ("ret", round(float(x["ret"]), 2))] +
                          ([("close", x["close"])] if x.get("close") is not None else [])) for x in items],
    }


def attach_cohort_sensitivity(data):
    """history 각 기준일의 '신호 → 다음 거래일 종가' 민감도 진단을 계산한다.

    근거가 있는 항목만 계산하고 근거가 없으면 기존 값을 그대로 둔다(화면은 '미확인' 표시 — 임의로 채우지 않음).
    """
    hist = data.get("history")
    if not isinstance(hist, list):
        return {"changed": 0, "computed": []}
    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")[:10]
    post = ((data.get("morning") or {}).get("postReview")) if isinstance(data.get("morning"), dict) else None
    rejected = str((data.get("verification") or {}).get("status") or "") == "rejected"
    changed = 0
    computed = []
    for entry in hist:
        if not isinstance(entry, dict):
            continue
        d = str(entry.get("date") or "")[:10]
        prev = entry.get("sensitivity") if isinstance(entry.get("sensitivity"), dict) else None
        raw = None
        source = None
        eval_date = None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base) and base > d:
            raw = _cohort_returns_from_postreview(entry, post)
            if raw:
                source = "morning.postReview (다음 거래일 확정 종가)"
                eval_date = base
        if raw is None:
            raw = _cohort_returns_from_review(entry)
            if raw:
                source = "history.review.returns"
                ed = str(entry.get("evalDate") or "")[:10]
                if not ed:
                    # 2026-12-25: evalDate 가 비면 기준일(base=오늘)이 아니라 그 추천일의 다음 거래일로 둔다.
                    try:
                        ed = _add_business_days(d, 1) or ""
                    except Exception:
                        ed = ""
                eval_date = ed or None
        if raw is None:
            raw, ed = _cohort_returns_from_quotes(data, entry)
            if raw:
                source = "quotes.close_price (확정 종가)"
                eval_date = ed
        if raw is None:
            continue
        tracks = {}
        for tk in ("A", "B"):
            if tk not in raw:
                continue
            picks = ((entry.get("tracks") or {}).get(tk) or {}).get("picks") or []
            st = _sens_stats(raw[tk])
            if st is None:
                continue
            rule = ((entry.get("tracks") or {}).get(tk) or {}).get("rule") or {}
            st["entryRule"] = _entry_rule_text(tk, rule)
            st["entry"] = _cohort_entry_summary(picks, rejected)
            tracks[tk] = st
        if not tracks:
            continue
        ev = eval_date or ""
        pb_code = str(entry.get("priceBasis") or _entry_price_basis(d))
        if pb_code == "minute_1530":
            pb_txt = f"{d} 확정종가 → {ev} 확정종가 (종가→종가, 비용 전)"
        else:
            pb_txt = f"{d} 시간외 포함 일봉 종가 → {ev} 시간외 포함 일봉 종가 (종가→종가, 비용 전 · 정규장 확정 종가 아님)"
        sens = {
            "signalAt": (d + "T15:30:00+09:00") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else None,
            "evalAt": (ev + "T15:30:00+09:00") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ev) else None,
            "evalDate": ev or None,
            "priceBasisTag": pb_code,
            "priceBasis": pb_txt,
            "source": source,
            "scope": "추천 종목 단순 평균(체결 규칙·손절 미적용, 종가→종가) — 민감도 진단용",
            "costAssumption": dict(COST_ASSUMPTION),
            "disclaimer": SENS_DISCLAIMER,
            "topBasisNote": "최대 기여 = 평균 대비 |기여|가 가장 큰 1종목(± 모두 포함)",
            "tracks": tracks,
        }
        if prev != sens:
            changed += 1
        entry["sensitivity"] = sens
        computed.append(d)
    return {"changed": changed, "computed": computed}


# ------------------------------------------------------------------ quotes
def rebuild_quotes_detail(data):
    """picks 종가와 intraday 현재가에서 종목별 최신 시세를 다시 만듭니다.

    날짜 문자열 비교가 아니라 종목별 관측 시각(observed_at)으로 최신 여부를 정합니다.
    장중 현재가(intraday_*)와 확정 종가(close_*)는 별도 필드로 함께 보존합니다.
    """
    quotes_in = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    quotes = {}
    for code, q in quotes_in.items():
        code = str(code).strip()
        if not re.fullmatch(r"\d{6}", code):
            continue
        e = _norm_quote(q)
        if e is None:
            continue
        _recompute_quote_rep(e)
        quotes[code] = e
    before = {c: json.dumps(q, ensure_ascii=False, sort_keys=True) for c, q in quotes.items()}

    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")[:10]
    # 확정 종가 관측 시각은 기준일 15:30 KRX 정규장 마감으로 고정(meta.closeObservedAt 의 18:00 같은 시각 무시)
    close_obs = _close_obs_from_meta(meta)

    # 1) 장중 현재가 — 관측 시각이 기존 intraday_observed_at 보다 늦고 **정규장(개장~15:30) 안**일 때만 반영
    intr = data.get("intraday") if isinstance(data.get("intraday"), dict) else {}
    idate = str(intr.get("date") or "")[:10]
    iobs = parse_kst(intr.get("asOf")) or parse_kst(intr.get("observedAt"))
    if iobs is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", idate):
        iobs = parse_kst(idate, "09:30")
    if iobs and not idate:
        idate = iobs.strftime("%Y-%m-%d")
    ilabel = str(intr.get("label") or f"{idate} 장중")
    iiso = iso_kst(iobs)
    stale_ignored = 0
    outside_ignored = 0
    if iobs is not None and not _in_regular_session(iobs):
        # 시간외 단일가·NXT 등 정규장 밖 관측 — 어떤 종목도 덮지 않는다(경고용 카운트)
        n_rows = len([r for r in (intr.get("rows") or []) if isinstance(r, dict)])
        outside_ignored += n_rows if n_rows else 1
    else:
        for row in intr.get("rows") or []:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code") or "").strip()
            price = _price_num(row.get("price"))
            if not re.fullmatch(r"\d{6}", code) or price is None or iobs is None:
                continue
            e = quotes.get(code) or {}
            ex = parse_kst(e.get("intraday_observed_at"))
            if ex is not None and iobs <= ex:
                if iobs < ex:
                    stale_ignored += 1        # 역순으로 늦게 도착한 오래된 응답 — 덮어쓰지 않음
                continue
            e["intraday_price"] = price
            e["intraday_observed_at"] = iiso
            e["intraday_date"] = idate
            e["intraday_label"] = ilabel
            _recompute_quote_rep(e)
            quotes[code] = e

    # 기존 quotes 에 이미 들어가 있던 정규장 밖 intraday 관측도 대표가 되지 못하게 재계산
    for e in quotes.values():
        io = parse_kst(e.get("intraday_observed_at"))
        if io is not None and not _in_regular_session(io):
            outside_ignored += 1

    # 2) 확정 종가 — 기준일(baseDate) 종가. 관측 시각은 장 마감(15:30 KST)
    if close_obs is not None:
        label = str(meta.get("baseDateLabel") or _md_label(base)).replace("종가 기준", "").strip() or _md_label(base)
        close_label = f"{label} 장 마감 시세"
        ciso = iso_kst(close_obs)
        for track in ("A", "B"):
            for pick in (((data.get("tracks") or {}).get(track) or {}).get("picks") or []):
                if not isinstance(pick, dict):
                    continue
                code = str(pick.get("code") or "").strip()
                close = _price_num(pick.get("close"))
                if not re.fullmatch(r"\d{6}", code) or close is None:
                    continue
                e = quotes.get(code) or {}
                ex = parse_kst(e.get("close_observed_at"))
                if ex is not None and close_obs <= ex:
                    continue
                e["close_price"] = close
                e["close_observed_at"] = ciso
                e["close_date"] = base
                e["close_label"] = close_label
                _recompute_quote_rep(e)
                quotes[code] = e

    for e in quotes.values():
        io = parse_kst(e.get("intraday_observed_at"))
        if io is not None and not _in_regular_session(io) and e.get("intraday_price") is not None:
            # 정규장 밖 intraday 값은 원본 필드로만 보관하고 대표 시세에서는 제외
            e["intraday_blocked"] = True
        _recompute_quote_rep(e)

    # S01 C6 — 캐시(quotes) 나이 규칙: 기준일 대비 경과 매매거래일 기록, QUOTES_MAX_AGE_BDAYS(6) 초과 시 stale=true
    #   stale 캐시는 대표 시세로 쓰지 않고(계산 입력 금지), 화면에는 '낡은 캐시' 표시만 남긴다.
    for e in quotes.values():
        qd = str(e.get("date") or e.get("close_date") or "")[:10]
        age = _business_days_between(qd, base) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", qd) else None
        e["ageBusinessDays"] = age
        e["maxAgeBusinessDays"] = QUOTES_MAX_AGE_BDAYS
        e["stale"] = bool(age is not None and age > QUOTES_MAX_AGE_BDAYS)
        if e["stale"]:
            e["staleReason"] = f"캐시 나이 {age}거래일 > 최대 {QUOTES_MAX_AGE_BDAYS}거래일 — 대표 시세·계산 입력 사용 금지(낡은 캐시)"

    after = {c: json.dumps(q, ensure_ascii=False, sort_keys=True) for c, q in quotes.items()}
    changed_codes = sorted(c for c in quotes if before.get(c) != after.get(c))
    data["quotes"] = quotes
    return {"changed": len(changed_codes), "changed_codes": changed_codes,
            "stale_ignored": stale_ignored, "outside_ignored": outside_ignored, "codes": len(quotes)}


def rebuild_quotes(data):
    """호환용: quotes 갱신 건수(int)를 돌려줍니다."""
    return rebuild_quotes_detail(data)["changed"]


# ------------------------------------------------------------------ 08:52 동시호가 vs 확정 시초가(09:02 / 특별 개장 10:00) 분리
def _hhmm_minutes(s):
    m = re.search(r"(\d{1,2}):(\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _extract_hhmm(*vals):
    """문자열들에서 첫 HH:MM 을 찾아 두 자리로 정규화(없으면 None)."""
    for v in vals:
        m = re.search(r"(\d{1,2}):(\d{2})", str(v or ""))
        if m:
            hh, mm = int(m.group(1)), int(m.group(2))
            if 0 <= hh < 24 and 0 <= mm < 60:
                return f"{hh:02d}:{mm:02d}"
    return None


def _open_time_for(date_str):
    """그 날의 KRX 정규장 개장 시각(HH:MM) — KRX_SPECIAL_OPEN(2027-01-04 10:00) 반영."""
    return KRX_SPECIAL_OPEN.get(str(date_str or "")[:10], KRX_REGULAR_OPEN)


def _default_open_obs(date_str):
    """확정 시초가 관측 기본 시각 — 정상 거래일 09:02 · 특별 개장일은 개장 시각(10:00)."""
    ot = _open_time_for(date_str)
    return ot if ot != KRX_REGULAR_OPEN else "09:02"


def _morning_date(mo, data=None):
    """아침 점검 기준 거래일(YYYY-MM-DD) — lastRun/date/asOf, 없으면 기준일 다음 거래일."""
    for key in ("lastRun", "date", "asOf"):
        v = (mo or {}).get(key) if isinstance(mo, dict) else None
        m = re.match(r"(\d{4}-\d{2}-\d{2})", str(v or ""))
        if m:
            return m.group(1)
    base = str(((data or {}).get("meta") or {}).get("baseDate") or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        try:
            d = datetime.strptime(base, "%Y-%m-%d").date() + timedelta(days=1)
            while not _is_trading_day(d):
                d += timedelta(days=1)
            return d.isoformat()
        except Exception:
            return None
    return None


def _preopen_check(c, date=None):
    """08:52 동시호가 예상체결가로 쓸 수 있는 항목인가 — (ok, reason, is_open_confirmed).

    · 시각 임계는 그 날의 개장 시각(KRX_SPECIAL_OPEN 반영 · 2027-01-04 은 10:00) 기준.
      2027-01-04 은 개장 전(09:30~09:40 시간외 종가매매·10:00 전 동시호가) 관측을 예상체결가로 허용.
    · 타임스탬프만으로(09:02/10:00) preOpen 을 확정 시초가로 승격하지 않는다 —
      kind(open_*) · open/openPrice 필드 · '확정 시초가' 출처가 명시된 항목만 확정 시초가 로그다.
    · 확정 시초가 로그는 실제 관측 시각(09:02 / 10:00)을 보존한다.
    """
    if not isinstance(c, dict):
        return False, "형식 오류", False
    open_hhmm = _open_time_for(date)
    open_min = _hhmm_minutes(open_hhmm)
    kind = str(c.get("kind") or "").strip()
    src = str(c.get("source") or c.get("preOpenSource") or "").strip()
    at = str(c.get("preOpenObservedAt") or c.get("obsAt") or "").strip()
    open_at = _extract_hhmm(c.get("openObservedAt"), at, src, c.get("openTime"))
    open_val = c.get("open") if c.get("open") not in (None, "") else c.get("openPrice")
    has_open_val = _price_num(open_val) is not None
    is_open_kind = kind in ("open_0902", "open_0902_confirm", "open", "시초가확정", "open_confirmed")
    explicit_open_source = bool(re.search(r"확정\s*시초가|정규장\s*시초가", src)) or is_open_kind
    if explicit_open_source:
        m = _hhmm_minutes(open_at)
        if m is not None and open_min is not None and m < open_min:
            return False, f"관측 시각 {open_at} 이 개장 시각({open_hhmm}) 전 — 확정 시초가 아님", False
        return False, f"확정 시초가 로그({open_at or open_hhmm}) — 08:52 예상체결가 아님", True
    m = _hhmm_minutes(at)
    if m is not None and open_min is not None and m >= open_min:
        if has_open_val:
            return False, f"관측 시각 {at} · open 필드 있음 — 확정 시초가 로그", True
        return False, (f"관측 시각 {at} 은 개장 시각({open_hhmm}) 이후 — "
                       "타임스탬프만으로 확정 시초가 승격 금지(08:52 예상체결가도 아님)"), False
    if c.get("preOpenFallback") or c.get("fallbackFrom") or c.get("fallback") or c.get("replacedWith"):
        return False, "대체값(전일 종가·확정 시초가) 사용 금지", False
    if _price_num(c.get("preOpen")) is None:
        return False, "예상체결가 미수신", False
    return True, None, False


def normalize_morning(data, now=None):
    """morning.checks 를 08:52 동시호가 예상체결가 로그로 정규화한다.

    · 예상체결가가 없거나 개장 시각(KRX_SPECIAL_OPEN 반영) 이후 시초가로 보이면 preOpenStatus='unavailable' ·
      preOpen=None · gapPct=None · 판정 '확인 불가'로 남기고, 시초가·전일 종가로 대체하지 않는다.
    · 확정 시초가 항목은 morning.open902 로 분리(합치지 않음)하고 **실제 관측 시각(09:02 / 10:00)을 보존**한다.
    · 이동된 항목은 checks(unavailable)에 남기지 않는다 — 이중 카운트 제거.
    · S01 F1(2027-01-01): morning.sessionDate(기준 거래일) 필수 · open902 각 행에 sessionDate 부여.
      sessionDate 가 morning.sessionDate 와 다르면 sessionRole='prior' + label '직전 거래일(YYYY-MM-DD) HH:MM' 로 분리한다(값 보존).
      개장 전(08:52) 실행에서 sessionDate 없는 구버전 행은 구조적으로 직전 거래일 값이므로 직전 매매거래일로 격리한다.
    · S01 F2: checks 각 행에 track·preOpenObservedAt·source·baseDate·session 키가 없으면 null/기본값으로라도 존재하게 한다(검증은 키 존재를 요구).
    """
    mo = data.get("morning")
    if not isinstance(mo, dict):
        return {"checks": 0, "unavailable": 0, "open902": 0, "moved": 0}
    sdate = _morning_date(mo, data)
    open_hhmm = _open_time_for(sdate)
    default_obs = _default_open_obs(sdate)
    run_dt = parse_kst(mo.get("lastRun"))
    run_hhmm = run_dt.strftime("%H:%M") if run_dt else None
    _run_m, _open_m = _hhmm_minutes(run_hhmm), _hhmm_minutes(open_hhmm)
    pre_open_run = bool(_run_m is not None and _open_m is not None and _run_m < _open_m)
    prev_day = _prev_trading_day(sdate) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(sdate or "")) else ""
    mo["sessionDate"] = sdate
    if mo.get("postReview"):
        mo.setdefault("postReviewMeta", {
            "source": "네이버 금융 분봉 1분 15:30",
            "baseDate": str((data.get("meta") or {}).get("baseDate") or sdate)[:10],
            "session": "정규장 15:30", "status": "final"})
    checks = [c for c in (mo.get("checks") or []) if isinstance(c, dict)] if isinstance(mo.get("checks"), list) else []
    open902 = [c for c in (mo.get("open902") or []) if isinstance(c, dict)] if isinstance(mo.get("open902"), list) else []
    out, moved, unavail = [], 0, 0

    def _ensure_check_keys(nc, is_ok):
        if "track" not in nc:
            nc["track"] = None
        if "preOpenObservedAt" not in nc:
            nc["preOpenObservedAt"] = None
        if "source" not in nc:
            nc["source"] = None
        nc.setdefault("baseDate", sdate)
        nc.setdefault("session", "08:52 동시호가(개장 전)")
        return nc

    for c in checks:
        ok, why, is_open = _preopen_check(c, sdate)
        if ok:
            nc = dict(c)
            nc["preOpenStatus"] = "ok"
            if not nc.get("preOpenObservedAt") and not nc.get("obsAt"):
                nc["preOpenObservedAt"] = "미기재"
            nc.setdefault("source", "동시호가 예상체결")
            nc["preOpen"] = _price_num(c.get("preOpen"))
            out.append(_ensure_check_keys(nc, True))
            continue
        if is_open:
            moved += 1
            prev = _price_num(c.get("prevClose"))
            op = _price_num(c.get("open") if c.get("open") not in (None, "") else (c.get("openPrice") or c.get("preOpen")))
            obs_t = _extract_hhmm(c.get("openObservedAt"), c.get("preOpenObservedAt"), c.get("obsAt"),
                                  c.get("source"), c.get("openTime")) or default_obs
            src0 = str(c.get("source") or "").strip()
            src_out = src0 if re.search(r"시초가", src0) else f"확정 시초가({obs_t})"
            o = {k: c.get(k) for k in ("name", "code", "track", "verdictA", "verdictB", "note") if c.get(k) is not None}
            o.update(kind="open_0902", source=src_out, openObservedAt=obs_t, openTime=open_hhmm,
                     prevClose=prev, open=op, gapPct=(round((op / prev - 1) * 100, 2) if (op and prev) else None),
                     sessionDate=sdate, sessionRole="current", status="final", session="정규장 시초가",
                     baseDate=sdate, label=f"오늘 시초가({obs_t})")
            if not o.get("note"):
                o["note"] = f"확정 시초가({obs_t} 관측 · 개장 {open_hhmm})"
            open902.append(o)
            continue          # 이동된 항목은 checks(unavailable)에 남기지 않는다 — 이중 카운트 제거
        nc = dict(c)
        nc["preOpenStatus"] = "unavailable"
        nc["preOpen"] = None
        nc["gapPct"] = None
        nc["verdictA"] = "확인 불가"
        nc["verdictB"] = "확인 불가"
        base_note = str(c.get("note") or "").strip()
        # 재실행 멱등 — 이전 정규화에서 붙인 같은 안내가 있으면 걷어내고 한 번만 붙인다(노트 무한 증식 방지)
        base_note = re.sub(r"(\s*·\s*)?08:52 예상체결가 미수신\([^)]*\) — 시초가·전일 종가로 대체하지 않음",
                           "", base_note).strip(" ·")
        nc["note"] = ((base_note + " · ") if base_note else "") + \
            f"08:52 예상체결가 미수신({why}) — 시초가·전일 종가로 대체하지 않음"
        out.append(_ensure_check_keys(nc, False))
        unavail += 1
    mo["checks"] = out
    if open902:
        for o in open902:
            o.setdefault("kind", "open_0902")
            ot = _extract_hhmm(o.get("openObservedAt"), o.get("source")) or default_obs
            o["openObservedAt"] = ot
            if not str(o.get("source") or "").strip():
                o["source"] = f"확정 시초가({ot})"
            if not o.get("openTime"):
                o["openTime"] = open_hhmm
            if isinstance(o.get("open"), str):
                o["open"] = _price_num(o.get("open"))
            # S01 F1 — sessionDate 필수 · 오늘 세션과 불일치하면 '직전 거래일' 라벨 분리(값 보존)
            sd = str(o.get("sessionDate") or "")[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd):
                sd = prev_day if (pre_open_run and prev_day) else sdate
            o["sessionDate"] = sd
            o.setdefault("status", "final")
            o.setdefault("session", "정규장 시초가")
            o.setdefault("baseDate", sd)
            if sdate and sd == sdate:
                o["sessionRole"] = "current"
                o.setdefault("label", f"오늘 시초가({ot})")
            else:
                o["sessionRole"] = "prior"
                o["label"] = f"직전 거래일({sd}) {ot}"
        mo["open902"] = open902
    elif "open902" in mo:
        mo.pop("open902", None)
    return {"checks": len(out), "unavailable": unavail, "open902": len(open902), "moved": moved,
            "sessionDate": sdate, "openTime": open_hhmm}


# ------------------------------------------------------------------ manifest · 원자적 공개
def _manifest_session(data):
    """실제 데이터 관측 시각 기준 세션(close/gap/intraday)을 고른다.

    · 확정 종가는 기준일 15:30 고정 · 정규장 밖 intraday(시간외·NXT)는 세션 후보에서 제외.
    """
    meta = data.get("meta") or {}
    cands = []
    base = str(meta.get("baseDate") or "")
    close_obs = _close_obs_from_meta(meta)
    if close_obs:
        cands.append((close_obs, 2, "close", "종가 확정"))
    mo = data.get("morning") or {}
    g = parse_kst(mo.get("lastRun"))
    if g is None and mo.get("status") == "done":
        g = parse_kst(base, "08:52")
    if g:
        cands.append((g, 1, "gap", "아침 갭"))
    it = data.get("intraday") or {}
    i = parse_kst(it.get("asOf")) or parse_kst(it.get("observedAt"))
    if i and _in_regular_session(i):
        cands.append((i, 0, "intraday", "장중 점검"))
    if not cands:
        return "close", None, "종가 확정"
    dt, _, key, lab = max(cands, key=lambda c: (c[0], c[1]))
    return key, iso_kst(dt), lab


def _latest_observation(data):
    times = []
    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        t = parse_kst(base, "15:30")
        if t:
            times.append(t)
    mo = data.get("morning") or {}
    t = parse_kst(mo.get("lastRun"))
    if t:
        times.append(t)
    it = data.get("intraday") or {}
    t = parse_kst(it.get("asOf")) or parse_kst(it.get("observedAt"))
    if t:
        times.append(t)
    for q in (data.get("quotes") or {}).values():
        if isinstance(q, dict):
            t = parse_kst(q.get("observed_at"))
            if t:
                times.append(t)
    return max(times) if times else None


def _latest_price_observation(data):
    """실제 시세 관측 시각만(meta.baseDate 라벨 제외) — quotes.observed_at · intraday.asOf · morning.lastRun.

    2026-12-26 합성 리허설에서 발견: 기준일 라벨(meta.baseDate 15:30)을 관측으로 세면,
    기준일만 새 날짜로 바뀌고 시세 관측이 낡은 경우 '낡은 시세 재개 차단' 가드가 통과됐다.
    재개 가드(risk_state_freshness)는 실제 관측 시각으로 판정하고, 관측이 하나도 없을 때만 baseDate 로 대체한다.
    """
    times = []
    mo = data.get("morning") or {}
    t = parse_kst(mo.get("lastRun"))
    if t:
        times.append(t)
    it = data.get("intraday") or {}
    t = parse_kst(it.get("asOf")) or parse_kst(it.get("observedAt"))
    if t:
        times.append(t)
    for q in (data.get("quotes") or {}).values():
        if isinstance(q, dict):
            t = parse_kst(q.get("observed_at"))
            if t:
                times.append(t)
    return max(times) if times else None


def _is_trading_day(d):
    """KRX 매매거래일 여부 — 평일이면서 KRX_HOLIDAYS(휴장일)가 아닌 날."""
    return d.weekday() < 5 and d.isoformat() not in KRX_HOLIDAYS


def _calendar_out_of_range(d0, d1=None):
    """KRX 달력 버전이 커버하지 않는 연도가 범위에 있으면 경고 문자열(calendar_out_of_range), 없으면 None."""
    d1 = d1 or d0
    y0, y1 = min(d0.year, d1.year), max(d0.year, d1.year)
    bad = [y for y in range(y0, y1 + 1) if y not in KRX_CALENDAR_YEARS]
    if not bad:
        return None
    return (f"calendar_out_of_range: KRX 달력({KRX_CALENDAR_VERSION}) 범위 밖 연도 "
            f"{','.join(map(str, bad))} — 휴장일 미반영(추정), manual update 필요")


def _warn_once(warnings, msg):
    if warnings is not None and msg and msg not in warnings:
        warnings.append(msg)


def _weekdays_after(d0, d1, warnings=None):
    """d0 다음 날부터 d1 까지의 KRX 매매거래일 수(주말 · KRX_HOLIDAYS 제외)."""
    _warn_once(warnings, _calendar_out_of_range(d0, d1))
    n = 0
    d = d0 + timedelta(days=1)
    while d <= d1:
        if _is_trading_day(d):
            n += 1
        d += timedelta(days=1)
    return n


# ------------------------------------------------------------------ 규칙 상태 기계(riskState)
def _add_business_days(date_str, n, warnings=None):
    """YYYY-MM-DD 에서 KRX 매매거래일 기준 n영업일 뒤 날짜(주말 · KRX_HOLIDAYS 제외). 해석 실패 시 None."""
    try:
        d = datetime.strptime(str(date_str), "%Y-%m-%d").date()
    except Exception:
        return None
    _warn_once(warnings, _calendar_out_of_range(d, d))
    added = 0
    while added < int(n):
        d += timedelta(days=1)
        if _is_trading_day(d):
            added += 1
            _warn_once(warnings, _calendar_out_of_range(d, d))
    return d.isoformat()


def krx_calendar_info():
    """manifest · meta 에 노출하는 KRX 달력 정보(버전 · 범위 · 특별 개장)."""
    return {
        "version": KRX_CALENDAR_VERSION,
        "years": list(KRX_CALENDAR_YEARS),
        "holidaysCount": len(KRX_HOLIDAYS),
        "specialOpen": dict(KRX_SPECIAL_OPEN),
        "specialOpenNote": KRX_SPECIAL_OPEN_NOTE,
        "note": ("거래일(staleBusinessDays · 냉각 · 유지)은 주말과 KRX 휴장일을 제외한 매매거래일 기준 · "
                 "임시공휴일 등 확정되지 않은 휴장은 manual update 필요"),
    }

def _dd_pct(eq, peak):
    """고점 대비 낙폭(%) — 부동소수 경계 오차 보정(100→90.0 = 정확히 -10.0)."""
    if not peak or float(peak) <= 0:
        return 0.0
    return (float(eq) / float(peak) - 1.0) * 100.0


def _dd_le(eq, peak, threshold_pct):
    """낙폭(%)이 임계값(음수)에 '닿으면' 발동 — 엡실론(1e-9 퍼센트포인트) 포함.

    90/100-1 = -0.09999999999999998 같은 부동소수 오차로 정확히 -10.0%인 날 미발동하던 문제 수정.
    """
    return _dd_pct(eq, peak) <= float(threshold_pct) + DD_EPS_PCT


def default_risk_state(now=None, snapshot_id=None):
    now = now or datetime.now(KST)
    return {
        "schemaVersion": RISK_STATE_SCHEMA,
        "model": RISK_MODEL,
        "appliesTo": RISK_APPLIES_TO,
        "rules": dict(RISK_RULES),
        "peak_equity": None,      # 운영 고점 — 1단계(-10%) 기준 · 1단계 재개 시 현재 자산으로 리셋
        "global_peak": None,      # 전역 고점 — 2단계(-18%) 최종 차단선 · 리셋 없음
        "halt_state": "normal",   # normal | stage1 | stage2
        "halt_since": None,
        "halt_equity": None,
        "halt_reason": None,      # 2단계 중단 원인 분류: 시장 급락 | 신호 실패 | 체결·결측 | 기타
        "revalidation": None,     # 2단계 재개 전 재검증 기록 {passed, note, at}
        "resume_eligible_after": None,
        "peak_reset_count": 0,
        "last_peak_reset_at": None,
        "frac_mode": RISK_RULES["fracStartMode"],
        "frac_pct": float(RISK_RULES["fracStartPct"]),
        "segment_trades": 0,
        "segment_pf": None,
        "segment_pos_sum": 0.0,
        "segment_neg_sum": 0.0,
        "segment_started_at": None,
        "last_switch_at": None,
        "snapshot_id": snapshot_id,
        "initialized_at": iso_kst(now),
        "last_evaluated_at": iso_kst(now),
        "last_evaluation_date": None,
        "evaluated_trades": 0,
        "resume_guard": {"blocked": False, "reason": None, "required_date": None,
                          "latest_observation_at": None, "checked_at": None},
        "transitions": [],
    }


def risk_state_freshness(data, required_date):
    """낡은 시세 감지 — 최신 관측(observed_at) 날짜가 required_date 보다 이전이면 stale.

    관측 시각은 실제 시세 관측(quotes.observed_at · intraday.asOf · morning.lastRun)만 사용하고,
    그것이 전혀 없을 때만 meta.baseDate 로 대체한다(rehearsal_sim 2026-12-26 수정).
    """
    obs = _latest_price_observation(data) or _latest_observation(data)
    if obs is None:
        return {"fresh": False, "reason": "no_observation",
                "latestObservationAt": None, "latestObservationDate": None,
                "requiredDate": required_date}
    od = obs.date().isoformat()
    fresh = True
    reason = None
    if required_date and od < str(required_date):
        fresh = False
        reason = "stale_quotes"
    return {"fresh": fresh, "reason": reason, "latestObservationAt": iso_kst(obs),
            "latestObservationDate": od, "requiredDate": required_date}


def evaluate_risk_state(data, incoming=None, now=None, snapshot_id=None):
    """규칙 상태 기계 전이 · 전이 감사 로그를 계산해 data['riskState'] 에 기록한다.

    incoming(payload.riskState)은 선택이며 없으면 심박(heartbeat) 감사만 한다.
      · asOf        : 평가 기준일 YYYY-MM-DD (없으면 최신 관측일)
      · equity      : 규칙 포트폴리오 평가 자산(지수, 시작 100)
      · closedTrades: [{retPct: ...}] 새로 완료된 거래 수익률(%)
      · manualResume: 2단계(전역 고점 -18%)에서 주간 총평가가 수동 재개를 결정할 때
    전이 규칙(시뮬레이션 work/bt/sim_portfolio.py v2 + 2026-12-20 본안 비중 20% 정상 시작):
      · 정상 → 1단계: 운영 고점 대비 dd ≤ -10% (신규 진입 중단, 10영업일 뒤 재개 가능)
      · 정상/1단계 → 2단계: 전역 고점 대비 dd ≤ -18% (보유 전량 청산 · **10영업일 냉각** +
        중단 원인 분류(reasonCategory) · 재검증 통과(revalidation.passed) · 수동 해제(manualResume))
      · 1단계 재개: 10영업일 경과 + **최신 관측이 asOf 이상으로 신선할 때만** 운영 고점을 현재 자산으로 리셋
        (낡은 시세면 재개·고점 리셋을 차단하고 resume_blocked 기록)
      · 2단계 수동 재개: 냉각 10영업일 경과 · 원인 분류 · 재검증 통과 · 신선한 시세가 모두 맞아야 한다
        (아니면 resume_blocked, reason = cooldown | halt_reason_missing | revalidation_required | stale_quotes)
      · 비중: 20% 정상 비중(full)으로 시작 → 완료 20건 이상 & PF < 0.90이면 10%(low) 축소
        / 이후 PF ≥ 1.10이면 20%(full) 복귀 · 모드 전환 뒤 10거래일 유지 · 중단 재개 시 20%·표본 리셋
    """
    now = now or datetime.now(KST)
    defaults = default_risk_state(now, snapshot_id)
    cur = data.get("riskState")
    rs = deepcopy(defaults)
    legacy_model = isinstance(cur, dict) and cur.get("model") != RISK_MODEL
    if isinstance(cur, dict):
        for k, v in cur.items():
            rs[k] = deepcopy(v)
    for k, v in defaults.items():
        if k not in rs:
            rs[k] = deepcopy(v)
    if legacy_model and rs.get("peak_equity") is None and not (rs.get("transitions") or []):
        # 구버전 기본 상태(10% 시작 · low) → 본안 기본 상태(20% 정상 시작 · full)로 이전
        rs = deepcopy(defaults)
    rs["model"] = RISK_MODEL
    if rs.get("frac_mode") == "high":
        rs["frac_mode"] = RISK_FRAC_FULL
    if rs.get("frac_mode") not in (RISK_FRAC_FULL, RISK_FRAC_LOW):
        rs["frac_mode"] = RISK_RULES["fracStartMode"]
        rs["frac_pct"] = float(RISK_RULES["fracStartPct"])
    rs["rules"] = dict(RISK_RULES)
    rs["appliesTo"] = RISK_APPLIES_TO
    rs["snapshot_id"] = snapshot_id or rs.get("snapshot_id")
    rs["transitions"] = list(rs.get("transitions") or [])[-MAX_RISK_TRANSITIONS:]
    inc = incoming if isinstance(incoming, dict) else {}
    obs = _latest_observation(data)
    obs_iso = iso_kst(obs) if obs else None

    as_of = str(inc.get("asOf") or inc.get("date") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        as_of = obs.date().isoformat() if obs else None

    def emit(etype, **kw):
        ev = {"at": iso_kst(now), "snapshot_id": rs.get("snapshot_id"), "type": etype, "asOf": as_of}
        ev.update(kw)
        rs["transitions"].append(ev)

    guard_blocked, guard_reason, guard_required = False, None, None

    # --- (A) 단계 비중 히스테리시스 — 완료 거래 표본 기준
    trades = inc.get("closedTrades")
    if isinstance(trades, list) and trades:
        add_pos = add_neg = 0.0
        n_new = 0
        for tr in trades:
            if not isinstance(tr, dict):
                continue
            try:
                ret = float(tr.get("retPct"))
            except (TypeError, ValueError):
                continue
            n_new += 1
            if ret > 0:
                add_pos += ret
            elif ret < 0:
                add_neg += -ret
        if n_new:
            rs["segment_trades"] = int(rs.get("segment_trades") or 0) + n_new
            pos = float(rs.get("segment_pos_sum") or 0.0) + add_pos
            neg = float(rs.get("segment_neg_sum") or 0.0) + add_neg
            rs["segment_pos_sum"], rs["segment_neg_sum"] = round(pos, 4), round(neg, 4)
            pf = (pos / neg) if neg > 0 else (None if pos <= 0 else float("inf"))
            rs["segment_pf"] = (round(pf, 3) if (pf is not None and pf != float("inf")) else None)
            rs["evaluated_trades"] = int(rs.get("evaluated_trades") or 0) + n_new
            if not rs.get("segment_started_at"):
                rs["segment_started_at"] = as_of
            dwell_ok = True
            if rs.get("last_switch_at") and as_of:
                try:
                    d0 = datetime.strptime(str(rs["last_switch_at"]), "%Y-%m-%d").date()
                    d1 = datetime.strptime(str(as_of), "%Y-%m-%d").date()
                    dwell_ok = _weekdays_after(d0, d1) >= int(RISK_RULES["dwellDays"])
                except Exception:
                    dwell_ok = True
            if (rs["segment_trades"] >= int(RISK_RULES["minTrades"]) and dwell_ok and pf is not None):
                mode = rs.get("frac_mode") or RISK_RULES["fracStartMode"]
                if mode == RISK_FRAC_LOW and pf >= float(RISK_RULES["expandPf"]):
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracHighPct"])
                    rs["last_switch_at"] = as_of
                    emit("frac_expand", fromPct=float(RISK_RULES["fracLowPct"]), toPct=float(RISK_RULES["fracHighPct"]),
                         trades=rs["segment_trades"], pf=(round(pf, 3) if pf != float("inf") else None),
                         note="구간 PF ≥ 1.10 — 10%에서 20% 정상 비중으로 복귀")
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                elif mode == RISK_FRAC_FULL and pf < float(RISK_RULES["shrinkPf"]):
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_LOW, float(RISK_RULES["fracLowPct"])
                    rs["last_switch_at"] = as_of
                    emit("frac_shrink", fromPct=float(RISK_RULES["fracHighPct"]), toPct=float(RISK_RULES["fracLowPct"]),
                         trades=rs["segment_trades"], pf=round(pf, 3),
                         note="구간 PF < 0.90 — 20%에서 10%로 축소")
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of

    # --- (B) 자산 고점 · 중단 상태 전이 (고점 2개 분리)
    eq_in = inc.get("equity")
    has_eq = isinstance(eq_in, (int, float)) and not isinstance(eq_in, bool) and eq_in > 0
    if has_eq:
        eq = float(eq_in)
        if rs.get("peak_equity") is None:
            rs["peak_equity"] = round(eq, 4)
            rs["global_peak"] = round(eq, 4)
            emit("state_init", equity=round(eq, 4), note="운영·전역 고점을 현재 자산으로 초기화")
        else:
            rs["peak_equity"] = round(max(float(rs["peak_equity"]), eq), 4)
            rs["global_peak"] = round(max(float(rs.get("global_peak") or rs["peak_equity"]), eq), 4)
        dd_op = _dd_pct(eq, rs["peak_equity"])
        dd_g = _dd_pct(eq, rs["global_peak"])
        state = rs.get("halt_state") or "normal"

        def _to_stage1():
            due = _add_business_days(as_of, RISK_RULES["resumeCooldownDays"])
            rs["halt_state"] = "stage1"
            rs["halt_since"] = as_of
            rs["halt_equity"] = round(eq, 4)
            rs["resume_eligible_after"] = due
            emit("stage1_trigger", ddOperationalPct=round(dd_op, 2), ddGlobalPct=round(dd_g, 2),
                 equity=round(eq, 4), peak_equity=rs["peak_equity"], global_peak=rs["global_peak"],
                 resume_eligible_after=due,
                 note="운영 고점 대비 -10% — 신규 진입 중단, 기존 보유는 규칙대로 청산")

        def _to_stage2():
            due = _add_business_days(as_of, RISK_RULES["stage2MinCooldownDays"])
            rc = inc.get("reasonCategory")
            rc = rc if rc in STAGE2_REASON_CATEGORIES else None
            rs["halt_state"] = "stage2"
            rs["halt_since"] = as_of
            rs["halt_equity"] = round(eq, 4)
            rs["halt_reason"] = rc
            rs["revalidation"] = None
            rs["resume_eligible_after"] = due
            emit("stage2_trigger", ddOperationalPct=round(dd_op, 2), ddGlobalPct=round(dd_g, 2),
                 equity=round(eq, 4), peak_equity=rs["peak_equity"], global_peak=rs["global_peak"],
                 resume_eligible_after=due, halt_reason=rc,
                 note="전역 고점 대비 -18% — 전량 청산·중단, 최소 10영업일 냉각 + 원인 분류·재검증 후 수동 재개")

        if state == "normal":
            if _dd_le(eq, rs["global_peak"], RISK_RULES["ddStage2Pct"]):
                _to_stage2()
            elif _dd_le(eq, rs["peak_equity"], RISK_RULES["ddStage1Pct"]):
                _to_stage1()
        elif state == "stage1":
            if _dd_le(eq, rs["global_peak"], RISK_RULES["ddStage2Pct"]):
                _to_stage2()
            elif as_of and rs.get("resume_eligible_after") and as_of >= str(rs["resume_eligible_after"]):
                fr = risk_state_freshness(data, as_of)
                if fr["fresh"]:
                    before = float(rs["peak_equity"])
                    g_peak = float(rs.get("global_peak") or eq)
                    rs["peak_equity"] = round(eq, 4)          # 운영 고점 리셋(본안)
                    rs["global_peak"] = round(max(g_peak, eq), 4)  # 전역 고점은 리셋 없음
                    rs["peak_reset_count"] = int(rs.get("peak_reset_count") or 0) + 1
                    rs["last_peak_reset_at"] = as_of
                    rs["halt_state"] = "normal"
                    rs["halt_since"] = None
                    rs["halt_equity"] = None
                    rs["resume_eligible_after"] = None
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracStartPct"])
                    rs["last_switch_at"] = as_of
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                    emit("stage1_resume", equity=round(eq, 4), peak_equity_before=round(before, 4),
                         peak_equity_after=rs["peak_equity"], global_peak=rs["global_peak"],
                         peak_reset_count=rs["peak_reset_count"], fracResetTo=float(RISK_RULES["fracStartPct"]),
                         latest_observation_at=fr["latestObservationAt"],
                         note="10영업일 경과 + 신선한 시세 확인 — 운영 고점 리셋·20% 재개")
                else:
                    guard_blocked, guard_reason, guard_required = True, fr["reason"], as_of
                    emit("resume_blocked", reason=fr["reason"], required_as_of=as_of,
                         latest_observation_at=fr["latestObservationAt"],
                         note="낡은 시세로는 자동 재개·운영 고점 리셋을 하지 않음")
        elif state == "stage2":
            # 2단계 중단 원인 분류는 중단 뒤에도 제출되면 기록(분류 전에는 재개 불가)
            rc_in = inc.get("reasonCategory")
            if rc_in in STAGE2_REASON_CATEGORIES and not rs.get("halt_reason"):
                rs["halt_reason"] = rc_in
            if inc.get("manualResume"):
                due = rs.get("resume_eligible_after")
                block = None
                if not rs.get("halt_reason"):
                    block = "halt_reason_missing"
                elif due and as_of and as_of < str(due):
                    block = "cooldown"
                elif not isinstance(inc.get("revalidation"), dict) or inc["revalidation"].get("passed") is not True:
                    block = "revalidation_required"
                else:
                    fr = risk_state_freshness(data, as_of)
                    if not fr["fresh"]:
                        block = fr["reason"] or "stale_quotes"
                if block is None:
                    before = float(rs["peak_equity"])
                    g_peak = float(rs.get("global_peak") or eq)
                    rs["peak_equity"] = round(eq, 4)
                    rs["global_peak"] = round(max(g_peak, eq), 4)
                    rs["peak_reset_count"] = int(rs.get("peak_reset_count") or 0) + 1
                    rs["last_peak_reset_at"] = as_of
                    rv = dict(inc["revalidation"])
                    rv.setdefault("at", as_of)
                    rs["revalidation"] = rv
                    rs["halt_state"] = "normal"
                    rs["halt_since"] = None
                    rs["halt_equity"] = None
                    rs["resume_eligible_after"] = None
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracStartPct"])
                    rs["last_switch_at"] = as_of
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                    emit("stage2_manual_resume", equity=round(eq, 4), peak_equity_before=round(before, 4),
                         peak_equity_after=rs["peak_equity"], global_peak=rs["global_peak"],
                         fracResetTo=float(RISK_RULES["fracStartPct"]),
                         latest_observation_at=fr["latestObservationAt"],
                         halt_reason=rs.get("halt_reason"),
                         note="냉각 10영업일 + 원인 분류 + 재검증 통과 + 수동 재개 — 운영 고점 리셋·20% 재개")
                else:
                    guard_blocked, guard_reason, guard_required = True, block, as_of
                    emit("resume_blocked", reason=block, required_as_of=as_of,
                         required_after=due,
                         latest_observation_at=obs_iso,
                         note="2단계 재개 조건 미충족(냉각 10영업일·원인 분류·재검증·신선한 시세·수동 해제)")
            else:
                # manualResume:false/미제출 — 2단계는 자동 재개되지 않는다. UI 에 '차단 없음'이 뜨지 않도록 사유를 기록
                due = rs.get("resume_eligible_after")
                if due and as_of and as_of < str(due):
                    guard_reason = "cooldown"
                elif not rs.get("halt_reason"):
                    guard_reason = "halt_reason_missing"
                else:
                    guard_reason = "manual_resume_required"
                guard_blocked, guard_required = True, as_of

    # 2단계가 이번 평가에서 막 발동된 경우도(자동 재개 불가) 가드에 사유를 남긴다
    if rs.get("halt_state") == "stage2" and not guard_blocked:
        due = rs.get("resume_eligible_after")
        if due and as_of and as_of < str(due):
            guard_reason = "cooldown"
        elif not rs.get("halt_reason"):
            guard_reason = "halt_reason_missing"
        else:
            guard_reason = "manual_resume_required"
        guard_blocked, guard_required = True, as_of

    rs["transitions"] = rs["transitions"][-MAX_RISK_TRANSITIONS:]
    rs["resume_guard"] = {
        "blocked": bool(guard_blocked), "reason": guard_reason, "required_date": guard_required,
        "latest_observation_at": obs_iso,
        "latest_observation_date": (obs.date().isoformat() if obs else None),
        "checked_at": iso_kst(now),
    }
    rs["last_evaluated_at"] = iso_kst(now)
    rs["last_evaluation_date"] = as_of
    data["riskState"] = rs
    return {"halt_state": rs.get("halt_state"), "peak_equity": rs.get("peak_equity"),
            "global_peak": rs.get("global_peak"), "frac_pct": rs.get("frac_pct"),
            "frac_mode": rs.get("frac_mode"), "resume_blocked": bool(guard_blocked),
            "resume_block_reason": guard_reason,
            "transitions": len(rs["transitions"]), "snapshot_id": rs.get("snapshot_id")}


def build_coverage(data):
    """전체 커버리지(추천 종목 기준) — 부분 실패해도 무엇이 빠졌는지 한눈에 보이게."""
    picks = []
    for tk in ("A", "B"):
        for p in (((data.get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if isinstance(p, dict):
                picks.append((tk, p))
    quotes = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    total = len(picks)
    chart_ok = sum(1 for _, p in picks if isinstance(p.get("chart"), list) and len(p["chart"]) > 0)
    quote_ok = 0
    missing_quotes = []
    for tk, p in picks:
        code = str(p.get("code") or "")
        q = quotes.get(code) if isinstance(quotes.get(code), dict) else {}
        if _price_num(q.get("price")) is not None:
            quote_ok += 1
        else:
            missing_quotes.append({"code": code, "name": p.get("name") or code, "track": tk,
                                   "stage": "quotes", "error": "시세 누락 — 종목 유지·직전 값 보존(0원 처리 안 함)"})
    v4_ok = sum(1 for _, p in picks if isinstance(p.get("pullbackEntry"), dict)
                and isinstance(p.get("secondTakeProfit"), dict))
    fin_ok = sum(1 for _, p in picks if p.get("profitStatus") and p.get("profitStatus") not in ("미확인", "확인 불가"))
    win_ok = sum(1 for _, p in picks if isinstance(p.get("winRate1y"), dict)
                 and p["winRate1y"].get("status") == "ok")
    elig = {"passed": 0, "excluded": 0, "unverified": 0, "items": []}
    for tk, p in picks:
        el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else None
        if el is None:
            elig["unverified"] += 1
            elig["items"].append({"track": tk, "code": p.get("code"), "name": p.get("name"),
                                  "status": "확인 불가", "reasons": [], "missing": ["eligibility 미계산"]})
            continue
        st = el.get("status")
        if st == "통과":
            elig["passed"] += 1
        elif st == "제외":
            elig["excluded"] += 1
        else:
            elig["unverified"] += 1
        elig["items"].append({"track": tk, "code": p.get("code"), "name": p.get("name"),
                              "status": st, "reasons": el.get("reasons") or [], "missing": el.get("missing") or []})
    pct = lambda n: round(100.0 * n / total, 1) if total else 0.0  # noqa: E731
    overall = round(100.0 * (chart_ok + quote_ok + v4_ok) / (3 * total), 1) if total else 0.0
    cov = {
        "total": total,
        "overall": overall,
        "charts": {"ok": chart_ok, "missing": total - chart_ok, "pct": pct(chart_ok)},
        "quotes": {"ok": quote_ok, "missing": total - quote_ok, "pct": pct(quote_ok)},
        "v4": {"ok": v4_ok, "missing": total - v4_ok, "pct": pct(v4_ok)},
        "fin": {"ok": fin_ok, "pct": pct(fin_ok)},
        "winRate": {"ok": win_ok, "pct": pct(win_ok)},
        "eligibility": {"passed": elig["passed"], "excluded": elig["excluded"],
                        "unverified": elig["unverified"], "pct": pct(elig["passed"]),
                        "items": elig["items"]},
        "missingQuotes": missing_quotes,
    }
    return cov


def build_price_source(data, warnings=None):
    """기준일 종가가 네이버 분봉 15:30 정규장 확정값인지 — manifest.priceSource + 폴백 경고.

    · 기준일(picks[].close)의 봉 출처를 work/quant/data/hist_source.json 에서 읽어 픽마다 p.priceSource 로 단다.
    · 분봉 미수신 폴백(daily_afterhours_fallback)·15:30 봉 없음(minute_incomplete)·시가 대체(minute_open_first)는
      조용히 넘기지 않고 warnings 에 올린다(정규장 확정종가가 아님).
    · 분봉 보관 기간(약 6거래일) 이전 과거 봉은 prior_unconverted — 한계를 limitNote 로 표기한다.
    """
    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")[:10]
    picks = []
    for tk in ("A", "B"):
        for p in (((data.get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if isinstance(p, dict):
                picks.append((tk, p))
    MR = None
    doc, win, rule, limit, tag_notes, prior = {}, None, None, None, {}, None
    try:
        import minute_regular as MR  # noqa: F811
        doc = MR.load_source()
        win = MR.window_of(doc)
        rule, limit, tag_notes = MR.PRICE_RULE, MR.LIMIT_NOTE, MR.TAG_NOTES
        prior = doc.get("priorUnconvertedBefore")
    except Exception:
        MR = None
    tags, fallback = {}, []
    for tk, p in picks:
        code = str(p.get("code") or "")
        tag = MR.source_of(code, base, doc) if (MR is not None and base) else "unknown"
        tags[code] = tag
        p["priceSource"] = {"date": base, "tag": tag, "note": PRICE_SOURCE_TAGS.get(tag)}
        if tag in PRICE_SOURCE_WARN_TAGS:
            fallback.append({"code": code, "name": p.get("name") or code, "track": tk, "tag": tag})
    vals = set(tags.values())
    if not tags:
        base_tag = "unknown"
    elif vals == {"minute_1530"}:
        base_tag = "minute_1530"
    elif len(vals) == 1:
        base_tag = next(iter(vals))
    else:
        base_tag = "mixed"
    ps = {
        "rule": rule,
        "baseDate": base,
        "baseDateTag": base_tag,
        "baseDateTagNote": PRICE_SOURCE_TAGS.get(base_tag),
        "picks": tags,
        "fallback": fallback,
        "window": win,
        "priorUnconvertedBefore": prior,
        "limitNote": limit,
        "sourceFile": "work/quant/data/hist_source.json",
    }
    if fallback and warnings is not None:
        names = ", ".join(f"{x['name']}({x['code']})" for x in fallback[:5])
        warnings.append(f"기준일 {base} 봉 출처 확인 필요 {len(fallback)}종목 — 15:30 분봉 정규장 확정값 아님"
                        f"(폴백/미완): {names}" + (" 외" if len(fallback) > 5 else ""))
    return ps


def build_manifest(data, now=None, warnings=None, components=None, run_id=None, snapshot_id=None,
                   coverage=None, symbol_errors=None, price_source=None):
    now = now or datetime.now(KST)
    warnings = list(warnings or [])
    session, session_asof, session_label = _manifest_session(data)
    obs = _latest_observation(data)
    bdays = _weekdays_after(obs.date(), now.date(), warnings=warnings) if obs else 999
    stale = bdays >= STALE_BUSINESS_DAYS
    meta = data.get("meta") or {}
    status = "stale" if stale else ("partial" if warnings else "ok")
    try:
        import external_confirm as _xc
        _ext_conf = _xc.evaluate(str(meta.get("baseDate") or ""),
                                 [p for tk in ("A", "B") for p in (((data.get("tracks") or {}).get(tk) or {}).get("picks") or [])],
                                 os.path.join(WS, "work", "quant", "data"), now=now)
    except Exception as _e:  # noqa: BLE001
        _ext_conf = {"policy": "WARN", "label": "WARN / 임시 방어선 — 정본 전환 완료 아님",
                     "lockText": "매수 잠금 유지", "buyLock": True, "warn": True, "status": "error",
                     "detail": f"외부 확정 대조 상태 계산 실패: {type(_e).__name__}"}
    m = {
        "schemaVersion": SNAP_SCHEMA_VERSION,
        "run_id": run_id if run_id is not None else data.get("run_id"),
        "snapshot_id": snapshot_id or data.get("snapshot_id"),
        "generatedAt": iso_kst(now),
        "publisher": "tools/update_data.py",
        "tradeDate": meta.get("baseDate"),
        "baseDateLabel": meta.get("baseDateLabel"),
        "session": session,
        "sessionLabel": session_label,
        "sessionAsOf": session_asof,
        "updatedAt": meta.get("updatedAt"),
        "status": status,
        "partial": bool(warnings),
        "stale": stale,
        "staleBusinessDays": bdays,
        "staleThresholdBusinessDays": STALE_BUSINESS_DAYS,
        "krxCalendarVersion": KRX_CALENDAR_VERSION,
        "krxSpecialOpen": dict(KRX_SPECIAL_OPEN),
        "krxSpecialOpenNote": KRX_SPECIAL_OPEN_NOTE,
        "krxCalendar": krx_calendar_info(),
        "verification": {"status": VERIFY_STATUS, "banner": VERIFY_BANNER, "trackBLabel": TRACK_B_ROLE,
                         "asOf": str((data.get("verification") or {}).get("asOf") or "2026-12-22")
                         if isinstance(data.get("verification"), dict) else "2026-12-22"},
        "latestObservationAt": iso_kst(obs) if obs else None,
        "closeRule": CLOSE_RULE,
        "missingPolicy": MISSING_POLICY,
        "dataSources": list(DATA_SOURCES),
        "priceSource": price_source if price_source is not None else build_price_source(data),
        "warnings": warnings,
        "coverage": coverage if coverage is not None else build_coverage(data),
        "symbolErrors": list(symbol_errors or []),
        "components": components or {},
        "externalConfirm": _ext_conf,
        "validation": {"ok": True, "errors": []},
    }
    # 외부 확정 대조 WARN 은 manifest.externalConfirm 에 구조화하고 화면 기준 띠·verify_all G16 로그에 노출한다
    # (manifest.warnings 개수·status 의미를 바꿔 기존 경고 계약을 훼손하지 않는다).
    rs = data.get("riskState")
    if isinstance(rs, dict):
        m["riskState"] = {
            "halt_state": rs.get("halt_state"),
            "peak_equity": rs.get("peak_equity"),
            "global_peak": rs.get("global_peak"),
            "frac_pct": rs.get("frac_pct"),
            "frac_mode": rs.get("frac_mode"),
            "resume_blocked": bool((rs.get("resume_guard") or {}).get("blocked")),
            "resume_eligible_after": rs.get("resume_eligible_after"),
            "halt_reason": rs.get("halt_reason"),
            "resumeCooldownDays": (rs.get("rules") or {}).get("resumeCooldownDays"),
            "transitions": len(rs.get("transitions") or []),
            "snapshot_id": rs.get("snapshot_id"),
        }
    return m


def _parse_next_when(when, ref_date):
    """'12/22(화) 17:55' → KST datetime (기준일보다 반년 넘게 지난 날짜면 내년)."""
    m = re.match(r"\s*(\d{1,2})\s*/\s*(\d{1,2})(?:\s*\([^)]*\))?\s*(\d{1,2})\s*:\s*(\d{2})", str(when or ""))
    if not m:
        return None
    mo, da, hh, mi = (int(x) for x in m.groups())
    try:
        dt = datetime(ref_date.year, mo, da, hh, mi, tzinfo=KST)
    except ValueError:
        return None
    if (ref_date - dt).days > 183:
        try:
            dt = dt.replace(year=ref_date.year + 1)
        except ValueError:
            return None
    return dt


FRESHNESS_GRACE_MIN = 60   # nextUpdateAt 보다 만료를 최소 이만큼 뒤로 둔다(갱신 실행 중 만료 방지)


def _next_trading_day(date_str):
    """YYYY-MM-DD 다음 KRX 매매거래일(date) — 주말·KRX_HOLIDAYS 제외. 해석 실패 시 None."""
    try:
        d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date()
    except Exception:
        return None
    nd = d + timedelta(days=1)
    for _ in range(21):
        if _is_trading_day(nd):
            return nd
        nd += timedelta(days=1)
    return None


def _evening_clock(meta):
    """meta.nextRuns 의 evening(저녁 재분석) 예정 시각 → (시, 분). 없으면 17:55."""
    for r in (meta or {}).get("nextRuns") or []:
        if isinstance(r, dict) and str(r.get("id") or "") == "evening":
            m = re.search(r"(\d{1,2})\s*:\s*(\d{2})", str(r.get("when") or ""))
            if m:
                hh, mm = int(m.group(1)), int(m.group(2))
                if 0 <= hh < 24 and 0 <= mm < 60:
                    return hh, mm
    return 17, 55


def freshness_expiry(base_date, meta, next_update=None):
    """데이터 신선도 만료 시각 — 기준일 다음 KRX 거래일의 저녁 재분석 예정 시각.

    근거: 기준일 종가 데이터는 다음 거래일 장 마감(15:30)까지 신선하고, 그날 저녁 재분석(17:55)이
    새 기준일로 갈아끼우므로 그 예정 시각을 만료로 닫는다. 아침 점검(08:52)이 한 번 실패해도
    장중에 바로 만료로 뒤집히지 않는다. 단, 다음 갱신 예정(nextUpdateAt)보다는 최소 60분 뒤로 둔다.
    """
    nd = _next_trading_day(base_date)
    if nd is None:
        return None
    hh, mm = _evening_clock(meta)
    exp = datetime(nd.year, nd.month, nd.day, hh, mm, tzinfo=KST)
    if next_update is not None and exp <= next_update:
        exp = next_update + timedelta(minutes=FRESHNESS_GRACE_MIN)
    return exp


def _watched_picks(data):
    """오늘 탭이 '검사한 종목'으로 보여 주는 Track B 관측 5종목 — 관망·차단이면 빈 목록.
    app.js watchedPicks()/gateBlocked() 와 같은 규칙(지수 게이트 하회·entryBlocked·비노출)."""
    B = (data.get("tracks") or {}).get("B") or {}
    gate = ((data.get("market") or {}).get("kospiRegime") or B.get("gate"))
    if not isinstance(gate, dict) or not gate:
        return []
    if not gate.get("above20Sma") or re.search(r"관망|보류|확인 불가", str(gate.get("status") or "")):
        return []
    if B.get("entryBlocked") is True or B.get("picksExposed") is False:
        return []
    picks = [p for p in (B.get("picks") or []) if isinstance(p, dict)]
    return picks[:5]


def _pick_entry_ready(p):
    """제외 필터·과열/눌림 대기를 모두 통과한 '사전 필터상 즉시 가능' 후보인가."""
    el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else {}
    if str(el.get("status") or "") != "통과":
        return False
    if p.get("eligibilityBlocked") is True or p.get("entryBlocked") is True or p.get("heatBlocked") is True:
        return False
    atr = p.get("atr")
    try:
        if atr is not None and float(atr) > 5:
            return False
    except (TypeError, ValueError):
        pass
    pb = p.get("pullbackEntry") if isinstance(p.get("pullbackEntry"), dict) else {}
    if pb.get("overheated") is True or re.search(r"눌림|대기", str(pb.get("mode") or "")):
        return False
    return True


def build_data_quality(data):
    """축 1 — 데이터 품질: 검사한 종목의 제외 분류 확인이 끝났는가(진입 가능 여부와 별개)."""
    picks = _watched_picks(data)
    total = len(picks)
    if not total:
        return {"status": "unknown", "checked": 0, "total": 0, "label": "관찰 대상 없음(관망)"}
    checked = 0
    for p in picks:
        el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else {}
        st = str(el.get("status") or "")
        if st in ("통과", "제외") and p.get("eligibilityBlocked") is not True:
            checked += 1
    if checked == total:
        status = "ok"
    elif checked > 0:
        status = "partial"
    else:
        status = "unknown"
    label = f"데이터 검사 {checked}/{total} 완료" if checked > 0 else "데이터 검사 미완료"
    return {"status": status, "checked": checked, "total": total, "label": label}


def build_eligibility(data):
    """축 2 — 진입 가능성: 검증 전용이면 후보 0(blocked), 아니면 필터 통과 수를 따로 센다."""
    ver = data.get("verification") if isinstance(data.get("verification"), dict) else {}
    rejected = str(ver.get("status") or VERIFY_STATUS) == "rejected"
    picks = _watched_picks(data)
    total = len(picks)
    if not total:
        return {"status": "blocked", "eligibleCount": 0, "waitCount": 0, "reason": "관찰 대상 없음(관망·비노출)"}
    ready = sum(1 for p in picks if _pick_entry_ready(p))
    wait = unverified = excluded = 0
    for p in picks:
        el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else {}
        st = str(el.get("status") or "")
        pb = p.get("pullbackEntry") if isinstance(p.get("pullbackEntry"), dict) else {}
        if st == "확인 불가" or p.get("eligibilityBlocked") is True:
            unverified += 1
        elif st == "제외":
            excluded += 1
        if pb.get("overheated") is True or re.search(r"눌림|대기", str(pb.get("mode") or "")):
            wait += 1
    if rejected:
        return {"status": "blocked", "eligibleCount": 0, "waitCount": wait,
                "reason": "매수 금지 · 파이프라인 검증 전용"}
    if ready > 0:
        return {"status": "ok", "eligibleCount": ready, "waitCount": wait, "reason": f"진입 가능 {ready}개"}
    if wait > 0:
        return {"status": "wait", "eligibleCount": 0, "waitCount": wait, "reason": f"전원 과열·눌림 대기 {wait}개"}
    if unverified:
        return {"status": "blocked", "eligibleCount": 0, "waitCount": wait,
                "reason": f"분류 확인 불가 {unverified}개"}
    return {"status": "blocked", "eligibleCount": 0, "waitCount": wait,
            "reason": (f"제외 분류 {excluded}개" if excluded else "진입 가능 종목 없음")}


def build_summary(data, snapshot_id=None, manifest=None):
    """화면 요약이 읽는 상태 계약 — schemaVersion · dataVersion · asOf · nextUpdateAt · expiresAt ·
    dataQuality(축 1) · eligibility(축 2) · status · reason."""
    meta = data.get("meta") or {}
    mf = manifest if isinstance(manifest, dict) else (data.get("manifest") or {})
    sid = snapshot_id or data.get("snapshot_id") or mf.get("snapshot_id") or ""
    base = str(meta.get("baseDate") or "")[:10]
    ref = None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        try:
            ref = datetime.strptime(base, "%Y-%m-%d").replace(tzinfo=KST)
        except ValueError:
            ref = None
    if ref is None:
        ref = datetime.now(KST)
    as_of = mf.get("sessionAsOf") or ((base + "T15:30:00+09:00") if base else None)
    runs = [r for r in (meta.get("nextRuns") or [])
            if isinstance(r, dict) and r.get("when") and r.get("status") != "done"]
    whens = sorted([d for d in (_parse_next_when(r.get("when"), ref) for r in runs) if d])
    next_update = whens[0] if whens else None
    exp = freshness_expiry(base, meta, next_update) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base) else None
    ver = data.get("verification") if isinstance(data.get("verification"), dict) else {}
    status = str(ver.get("status") or VERIFY_STATUS)
    reason = ("EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용" if status == "rejected"
              else "검증 전용 화면 · 매매 판단 아님")
    return {
        "schemaVersion": SUMMARY_SCHEMA_VERSION,
        "dataVersion": str(sid),
        "asOf": as_of,
        "nextUpdateAt": iso_kst(next_update) if next_update else None,
        "expiresAt": iso_kst(exp) if exp else None,
        "expiresRule": ("만료 = 기준일 다음 KRX 거래일의 저녁 재분석 예정 시각 · "
                        f"다음 갱신 예정보다 최소 {FRESHNESS_GRACE_MIN}분 뒤"),
        "dataQuality": build_data_quality(data),
        "eligibility": build_eligibility(data),
        "status": status,
        "reason": reason,
    }


def load_pwa_manifest(path):
    pwa = {}
    try:
        with open(path, encoding="utf-8") as f:
            cur = json.load(f)
        if isinstance(cur, dict):
            pwa = {k: cur[k] for k in PWA_KEYS if k in cur}
    except Exception:
        pwa = {}
    if not pwa:
        pwa = dict(DEFAULT_PWA)
    else:
        for k, v in DEFAULT_PWA.items():
            pwa.setdefault(k, v)
    return pwa


def _atomic_tmp(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{os.path.basename(path)}.tmp-{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    return tmp


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _snapshots_dir(data_dir):
    return os.path.join(data_dir, SNAP_DIR_NAME)


def _active_path(data_dir):
    return os.path.join(_snapshots_dir(data_dir), ACTIVE_NAME)


def _read_active(data_dir):
    try:
        with open(_active_path(data_dir), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _write_active(data_dir, doc):
    p = _active_path(data_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = _atomic_tmp(p, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, p)


def _set_dir(data_dir, snapshot_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(snapshot_id))
    return os.path.join(_snapshots_dir(data_dir), safe)


def _stage_snapshot_set(data_dir, snapshot_id, texts, now):
    """버전 세트(.snapshots/{snapshot_id}/)를 먼저 통째로 쓰고 세 파일의 snapshot_id·run_id 일치를 검증."""
    sd = _set_dir(data_dir, snapshot_id)
    os.makedirs(sd, exist_ok=True)
    hashes = {}
    for nm in SNAP_FILES:
        p = os.path.join(sd, nm)
        tmp = _atomic_tmp(p, texts[nm])
        if os.path.getsize(tmp) <= 0:
            raise SnapshotError(f"임시 파일이 비었습니다: {nm}")
        os.replace(tmp, p)
        hashes[nm] = _sha256_file(p)
    set_errs = check_snapshot_set(os.path.join(sd, "data.js"))
    if set_errs:
        raise SnapshotError("버전 세트 검증 실패: " + "; ".join(set_errs[:5]))
    setdoc = {"snapshot_id": snapshot_id, "files": hashes, "stagedAt": iso_kst(now)}
    st = _atomic_tmp(os.path.join(sd, "set.json"), json.dumps(setdoc, ensure_ascii=False, indent=1) + "\n")
    os.replace(st, os.path.join(sd, "set.json"))
    return sd, hashes


def _prune_snapshots(data_dir, keep_ids=3):
    """오래된 버전 세트 폴더 정리(최신 keep_ids 개 + 활성 유지)."""
    base = _snapshots_dir(data_dir)
    try:
        names = [n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))]
    except OSError:
        return
    act = _read_active(data_dir) or {}
    keep = {re.sub(r"[^A-Za-z0-9_.-]", "_", str(act.get("snapshot_id")))} if act.get("snapshot_id") else set()
    entries = []
    for n in names:
        p = os.path.join(base, n)
        try:
            entries.append((os.path.getmtime(p), n))
        except OSError:
            continue
    entries.sort(reverse=True)
    for _, n in entries[:keep_ids]:
        keep.add(n)
    for n in names:
        if n in keep:
            continue
        try:
            for f in os.listdir(os.path.join(base, n)):
                os.remove(os.path.join(base, n, f))
            os.rmdir(os.path.join(base, n))
        except OSError:
            pass


def recover_snapshot(data_path):
    """강제 종료 등으로 루트 세 파일이 섞였을 때 단일 활성 포인터(ACTIVE.json)의 세트로 복원한다.

    반환: {recovered: bool, reason: str, snapshot_id, mismatch: [...]}.
    """
    dirn = os.path.dirname(os.path.abspath(data_path))
    act = _read_active(dirn)
    if not act or not act.get("snapshot_id"):
        return {"recovered": False, "reason": "no_active_pointer", "snapshot_id": None}
    sid = str(act["snapshot_id"])
    hashes = act.get("files") or {}
    sd = _set_dir(dirn, sid)
    for nm in SNAP_FILES:
        if not os.path.exists(os.path.join(sd, nm)):
            return {"recovered": False, "reason": f"active_set_missing:{nm}", "snapshot_id": sid}
    set_errs = check_snapshot_set(os.path.join(sd, "data.js"))
    if set_errs:
        return {"recovered": False, "reason": "active_set_invalid", "snapshot_id": sid,
                "errors": set_errs[:5]}
    mism = []
    for nm in SNAP_FILES:
        p = os.path.join(dirn, nm)
        want = hashes.get(nm)
        if not os.path.exists(p) or (want and _sha256_file(p) != want):
            mism.append(nm)
    if not mism and not check_snapshot_set(data_path):
        return {"recovered": False, "reason": "consistent", "snapshot_id": sid}
    try:
        texts = {}
        for nm in SNAP_FILES:
            with open(os.path.join(sd, nm), encoding="utf-8") as f:
                texts[nm] = f.read()
        for nm in SNAP_FILES:           # data.json → manifest.json → data.js 순
            p = os.path.join(dirn, nm)
            tmp = _atomic_tmp(p, texts[nm])
            os.replace(tmp, p)
    except Exception as e:
        return {"recovered": False, "reason": f"restore_failed:{type(e).__name__}", "snapshot_id": sid, "mismatch": mism}
    after = check_snapshot_set(data_path)
    return {"recovered": not after, "reason": "restored_from_active", "snapshot_id": sid,
            "mismatch": mism, "errors": after[:5]}


def publish_snapshot(data, data_path, header, manifest, now=None):
    """검증 통과 시에만 data.js·data.json·manifest.json 을 공개한다(2026-12-22 버전 세트 + 단일 포인터).

    순서: ① 버전 세트(.snapshots/{snapshot_id}/) 먼저 쓰고 세트 자체 검증 → ② 단일 활성 포인터(ACTIVE.json)
    원자적 전환(커밋 지점) → ③ 루트 파일 교체(data.json → manifest.json → data.js) + 파일별 해시·세트 검증.
    ③ 도중 실패하면 루트 파일 백업과 직전 활성 포인터를 되돌린다. 강제 종료되면 다음 실행·recover_snapshot()
    이 활성 포인터의 세트로 루트를 복원해 섞인 스냅샷이 화면에 나가지 않는다.
    """
    now = now or datetime.now(KST)
    dirn = os.path.dirname(os.path.abspath(data_path))
    data_json_path = os.path.join(dirn, "data.json")
    manifest_path = os.path.join(dirn, "manifest.json")
    root_paths = {"data.json": data_json_path, "manifest.json": manifest_path, "data.js": data_path}

    with snapshot_lock(data_path):
        manifest = dict(manifest)
        if manifest.get("run_id") is None or not manifest.get("snapshot_id"):
            rid, sid = _allocate_run_unlocked(data_path, now=now)
            manifest["run_id"] = manifest.get("run_id") if manifest.get("run_id") is not None else rid
            manifest["snapshot_id"] = manifest.get("snapshot_id") or sid
        try:
            run_id = int(manifest["run_id"])
        except (TypeError, ValueError):
            raise SnapshotError(f"run_id 형식 오류: {manifest.get('run_id')!r}")
        snap_id = str(manifest["snapshot_id"])

        pub_id, pub_snap = _read_published_ids(dirn)
        if pub_id and run_id < pub_id:
            raise StaleRunError(f"더 최신 스냅샷(run_id {pub_id})이 이미 공개됨 — 늦게 끝난 run {run_id} 결과는 버림")
        if run_id == pub_id and pub_snap and pub_snap != snap_id:
            raise StaleRunError(f"같은 run_id {run_id} 의 다른 스냅샷이 이미 공개됨 — 덮어쓰지 않음")

        data["snapshot_id"] = snap_id
        data["run_id"] = run_id
        data["manifest"] = manifest
        data["summary"] = build_summary(data, snap_id, manifest)
        if isinstance(data.get("riskState"), dict):
            data["riskState"]["snapshot_id"] = snap_id

        errs = validate_snapshot(data, now=now)
        if errs:
            raise SnapshotError("; ".join(errs[:8]) + (f" …외 {len(errs) - 8}건" if len(errs) > 8 else ""))
        js_text = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
        json_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        pwa = load_pwa_manifest(manifest_path)
        manifest_doc = dict(pwa)
        manifest_doc.update({k: v for k, v in manifest.items() if k not in PWA_KEYS})
        manifest_text = json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n"
        texts = {"data.js": js_text, "data.json": json_text, "manifest.json": manifest_text}

        # 쓰기 전에 생성 텍스트를 다시 파싱해 검증(임시 스냅샷 검증)
        try:
            reparsed = json.loads(json_text)
            json.loads(manifest_text)
        except Exception as e:
            raise SnapshotError(f"생성 JSON 파싱 실패: {type(e).__name__}: {e}")
        errs2 = validate_snapshot(reparsed, now=now)
        if errs2:
            raise SnapshotError("재파싱 검증 실패: " + "; ".join(errs2[:5]))
        if (reparsed.get("snapshot_id") != snap_id
                or json.loads(manifest_text).get("snapshot_id") != snap_id):
            raise SnapshotError("재파싱 snapshot_id 불일치")

        # ① 버전 세트 스테이징 + 세트 검증 (루트는 아직 안 건드림)
        try:
            _stage_snapshot_set(dirn, snap_id, texts, now)
        except Exception as e:
            if isinstance(e, SnapshotError):
                raise SnapshotError(f"스테이징 실패 — 직전 정상본 유지: {e}")
            raise SnapshotError(f"스테이징 실패 — 직전 정상본 유지: {type(e).__name__}: {e}")

        # ② 단일 활성 포인터 전환 준비(직전 포인터·루트 파일 백업)
        try:
            with open(_active_path(dirn), "rb") as f:
                prev_active_bytes = f.read()
        except OSError:
            prev_active_bytes = None
        backups = {}
        for nm in SNAP_FILES:
            p = root_paths[nm]
            try:
                with open(p, "rb") as f:
                    backups[nm] = f.read()
            except OSError:
                backups[nm] = None
        pointer = {"snapshot_id": snap_id, "run_id": run_id,
                   "files": {nm: _sha256_text(texts[nm]) for nm in SNAP_FILES},
                   "publishedAt": iso_kst(now), "tradeDate": manifest.get("tradeDate"),
                   "session": manifest.get("session")}

        replaced = []
        try:
            _write_active(dirn, pointer)          # 커밋 지점 — 단일 포인터 원자적 교체
            for nm in SNAP_FILES:                 # data.json → manifest.json → data.js
                p = root_paths[nm]
                tmp = _atomic_tmp(p, texts[nm])
                os.replace(tmp, p)
                replaced.append(nm)
                if _sha256_file(p) != pointer["files"][nm]:
                    raise SnapshotError(f"교체 후 해시 불일치: {nm}")
            set_errs = check_snapshot_set(data_path)
            if set_errs:
                raise SnapshotError("교체 후 세트 검증 실패: " + "; ".join(set_errs[:5]))
        except Exception as e:
            # ③ 교체 도중 중단 — 루트 파일을 직전 정상본으로 되돌리고 포인터도 직전으로 복원
            for nm in SNAP_FILES:
                old = backups.get(nm)
                try:
                    if old is None:
                        if os.path.exists(root_paths[nm]):
                            os.remove(root_paths[nm])
                    else:
                        bt = _atomic_tmp(root_paths[nm], old.decode("utf-8"))
                        os.replace(bt, root_paths[nm])
                except Exception:
                    pass
            try:
                if prev_active_bytes is None:
                    if os.path.exists(_active_path(dirn)):
                        os.remove(_active_path(dirn))
                else:
                    bt = _atomic_tmp(_active_path(dirn), prev_active_bytes.decode("utf-8"))
                    os.replace(bt, _active_path(dirn))
            except Exception:
                pass
            if isinstance(e, SnapshotError):
                raise SnapshotError(f"교체 중단 — 직전 정상본 복원: {e}")
            raise SnapshotError(f"교체 중단 — 직전 정상본 복원: {type(e).__name__}: {e}")
        _prune_snapshots(dirn)
    return data_json_path, manifest_path


# ------------------------------------------------------------------ 배포
def bust_cache(html_path):
    if not os.path.exists(html_path):
        return
    with open(html_path, encoding="utf-8") as f:
        html = f.read()
    for fn in ("style.css", "data.js", "app.js"):
        p = os.path.join(os.path.dirname(html_path), fn)
        if not os.path.exists(p):
            continue
        h = hashlib.md5(open(p, "rb").read()).hexdigest()[:8]
        html = re.sub(rf"{re.escape(fn)}\?v=[0-9a-fA-F]+", f"{fn}?v={h}", html)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)


def git(*args):
    return subprocess.run(["git", "-C", REPO] + list(args), text=True, capture_output=True, check=False)


def build_message(payload, data, base_changed=False):
    now = datetime.now(KST)
    na = len(((data.get("tracks") or {}).get("A") or {}).get("picks") or [])
    nb = len(((data.get("tracks") or {}).get("B") or {}).get("picks") or [])
    morning = payload.get("morning") if isinstance(payload.get("morning"), dict) else {}
    intr = payload.get("intraday") if isinstance(payload.get("intraday"), dict) else {}
    asof = str(intr.get("asOf") or "")
    tail = [f"A {na}·B {nb}종목"]
    repl = data.get("replacements")
    if base_changed and isinstance(repl, list) and repl:
        tail.append(f"교체 {len(repl)}건")

    if morning.get("statusLabel"):
        head = morning["statusLabel"]
    elif asof and not base_changed:
        head = f"{_md_label(asof[:10]).replace(' 종가 기준', '')} {asof[11:16]} 장중 점검"
    elif (data.get("meta") or {}).get("baseDateLabel"):
        head = data["meta"]["baseDateLabel"]
        if base_changed:
            tail.append("저녁 재분석")
    else:
        head = now.strftime("%m/%d %H:%M 갱신")
    return f"data: {head} — " + " · ".join(tail)


# ------------------------------------------------------------------ main
def main():
    args = [a for a in sys.argv[1:]]
    if not args or args[0].startswith("-"):
        print("usage: update_data.py payload.json [--no-push] [--no-charts] [--no-v4] [--no-recover] [--data data.js]")
        return 2
    payload_path = args[0]
    no_push = "--no-push" in args
    no_charts = "--no-charts" in args
    no_v4 = "--no-v4" in args
    no_recover = "--no-recover" in args   # 정적 마이그레이션으로 data.js 를 먼저 고친 뒤 재공개할 때만 사용
    data_path = DATA
    if "--data" in args:
        i = args.index("--data")
        if i + 1 < len(args):
            data_path = os.path.abspath(args[i + 1])
    custom_data = os.path.abspath(data_path) != os.path.abspath(DATA)

    payload = load_payload(payload_path)
    try:
        validate(payload)
    except PayloadError as e:
        print(f"[중단] payload 형식 오류: {e}")
        return 2

    # payload.classification(관리·투자경고·투자위험·정리매매 확인값) 병합 — 있으면 classification.json 에 누적
    if isinstance(payload.get("classification"), dict) and payload.get("classification"):
        try:
            import eligibility as _elig
            n_cls = _elig.merge_classification(payload["classification"])
            if n_cls:
                print(f"  · 제외 분류 확인값 {n_cls}종목 병합")
        except Exception as e:
            print(f"  ! 제외 분류 병합 실패(계속): {type(e).__name__}: {e}")

    # 0) 이번 rebuild 의 run_id·snapshot_id 를 잠금 안에서 예약(병렬 실행에서도 고유·단조 증가)
    now_run = datetime.now(KST)
    try:
        run_id, snapshot_id = allocate_run(data_path, now=now_run)
    except SnapshotError as e:
        print(f"[중단] run_id 발급 실패 — 직전 정상본 유지: {e}")
        return 3
    print(f"  · run_id {run_id} · snapshot_id {snapshot_id}")

    # 0b) 강제 종료로 루트 세 파일이 섞였으면 활성 포인터(ACTIVE.json)의 세트로 복원
    #     (--no-recover: 정적 마이그레이션으로 data.js 를 먼저 고친 재공개 전용 — 복원으로 편집을 덮지 않는다)
    if no_recover:
        print("  · 스냅샷 복원 확인 생략(--no-recover: 정적 마이그레이션 재공개)")
    else:
        try:
            rec = recover_snapshot(data_path)
            if rec.get("recovered"):
                print(f"  · 스냅샷 복원 — 활성 포인터 {rec.get('snapshot_id')} 세트로 루트 복원 "
                      f"(불일치: {', '.join(rec.get('mismatch') or [])})")
        except Exception as e:
            print(f"  ! 스냅샷 복원 확인 실패(계속): {type(e).__name__}: {e}")

    header, data = load_data(data_path)
    old_base = (data.get("meta") or {}).get("baseDate")
    new_base = ((payload.get("meta") or {}).get("baseDate")) or old_base
    base_changed = bool(new_base and new_base != old_base)

    # 1) 기준일이 바뀌면 직전 추천을 history 에 남깁니다(병합 전 상태).
    archived = archive_previous(data, new_base)

    # 2) 병합
    deep_merge(data, payload)
    # P0-2·P0-3·P0-5 정적 문안 생성·복구 — 재빌드·스냅샷 복원으로 'EXP-006 대기'·DA4 표기 누락·참고치 문구가 원복되지 않게 한다.
    try:
        for _ch in apply_static_consistency(data):
            print("  · 정적 문안 정합:", _ch)
    except Exception as _e:  # noqa: BLE001
        print(f"  ! 정적 문안 정합 실패(계속): {type(_e).__name__}: {_e}")

    # payload 가 history 배열을 통째로 줬는데 직전 기준일 항목이 빠져 있으면 방금 남긴 스냅샷을 되살립니다.
    if archived and archived.get("date") not in history_keys(data):
        data.setdefault("history", []).append(archived)
        print(f"  · payload history 에 {archived.get('date')} 가 없어 누적 스냅샷을 유지합니다")

    now = datetime.now(KST)
    data.setdefault("meta", {})
    data["meta"]["updatedAt"] = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")
    data["meta"]["updatedLabel"] = now.strftime("%Y-%m-%d %H:%M 갱신")
    data["meta"]["krxCalendar"] = krx_calendar_info()

    # 3) history 정리 — 현재 기준일 스냅샷 보장, 날짜순 정렬
    ensure_current_snapshot(data)
    sort_history(data)

    warnings = []
    components = {}
    symbol_errors = []

    # 3-0) 2026-12-25 성적표 오염 구간 분리 태그 — history 각 항목 priceBasis·ruleEpoch, backtest 고지
    components["historyBasis"] = tag_history_basis(data)
    components["performanceBasis"] = tag_performance_basis(data)

    # 3a) 이전 기준일 장중 데이터 정리 — 기준일이 지난 intraday rows 가 확정종가·화면을 오염시키지 않게 비운다
    intr_cur = data.get("intraday")
    if isinstance(intr_cur, dict) and isinstance(intr_cur.get("rows"), list) and intr_cur.get("rows"):
        idate_old = str(intr_cur.get("date") or (intr_cur.get("asOf") or ""))[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", idate_old) and new_base and idate_old < str(new_base)[:10]:
            n_old = len(intr_cur["rows"])
            intr_cur["rows"] = []
            intr_cur["status"] = "stale_cleared"
            intr_cur["note"] = (f"이전 기준일({idate_old}) 장중 데이터 {n_old}건은 현재 기준일({new_base})과 달라 정리했습니다. "
                                "장중 점검이 다시 실행되면 갱신됩니다.")
            warnings.append(f"이전 기준일({idate_old}) 장중 데이터 {n_old}건 정리 — 기준일 {new_base}와 불일치")
            print(f"  · 이전 기준일({idate_old}) 장중 데이터 {n_old}건 정리")

    # 3b) 08:52 동시호가 예상체결가 로그 정규화 — 미수신은 unavailable(대체값 금지), 확정 시초가는 open902 로 분리
    morn_comp = normalize_morning(data, now=now)
    components["morning"] = morn_comp
    if morn_comp.get("unavailable"):
        warnings.append(f"08:52 예상체결가 미수신 {morn_comp['unavailable']}종목 — 확인 불가(시초가·전일 종가로 대체하지 않음)")
    if morn_comp.get("moved"):
        warnings.append(f"확정 시초가 항목 {morn_comp['moved']}건을 morning.open902 로 분리(실제 관측 시각 보존 · 08:52 로그와 섞지 않음)")
    # 3c) S01 F3 — flow5 미수신/확인 불가를 0.0 이 아닌 null + status='unavailable' 로 정규화
    components["flow5"] = normalize_flow5(data)
    # 3d) S02 F4 — KRX [12008] 외국인계 구조화 필드가 없으면 unavailable(null) 기본값(추정치·0 채움 금지)
    components["krxForeignerSupply"] = normalize_krx_foreigner_supply(data)

    # 4) 일봉 차트
    charts_comp = {"skipped": bool(no_charts), "changed": 0, "failed": 0}
    if not no_charts:
        try:
            import add_charts
            chart_errors = []
            changed, failed = add_charts.fill(data, write=True, errors=chart_errors)
            charts_comp.update(changed=changed, failed=failed)
            for ce in chart_errors:
                ce = dict(ce)
                ce["stage"] = "chart"
                symbol_errors.append(ce)
            if failed:
                warnings.append(f"차트 미해결 {failed}건 — 직전 차트 값 유지")
            if changed or failed:
                print(f"  · chart 보충 {changed}건" + (f" · 미해결 {failed}건" if failed else ""))
        except Exception as e:
            charts_comp["error"] = f"{type(e).__name__}: {e}"
            warnings.append(f"차트 보충 실패: {type(e).__name__} — 직전 차트 값 유지")
            print(f"  ! 차트 보충 실패(계속): {type(e).__name__}: {e}")
    components["charts"] = charts_comp

    # 5) v4 지표
    v4_comp = {"skipped": bool(no_v4), "ok": None}
    if not no_v4:
        try:
            import v4_metrics
            stats = v4_metrics.attach(data, base_date=new_base, verbose=True)
            v4_comp["ok"] = True
            for ve in stats.get("errors") or []:
                ve = dict(ve)
                ve["stage"] = "v4"
                symbol_errors.append(ve)
            if stats.get("errors"):
                warnings.append(f"v4 일부 종목 미계산 {len(stats['errors'])}건 — 확인 불가 또는 직전 값 유지")
            for vw in stats.get("warnings") or []:
                if vw and vw not in warnings:
                    warnings.append(vw)
            elig = stats.get("eligibility") or {}
            if elig:
                v4_comp["eligibility"] = {k: elig.get(k) for k in ("passed", "excluded", "unverified", "removed", "entryBlocked")}
                if elig.get("removed"):
                    warnings.append(f"제외 분류로 후보 {elig['removed']}종목 제거 — TOP 5에서 제외(선별 단계 필터)")
                if elig.get("excluded"):
                    warnings.append(f"제외 분류 해당 {elig['excluded']}종목 — 후보 통과 금지(제외 대상)")
                if elig.get("unverified"):
                    warnings.append(f"제외 분류 미수신·만료 {elig['unverified']}종목 — 후보 통과 금지(확인 불가·진입 차단)")
            b = stats.get("breadth") or {}
            if b:
                print(f"  · v4 재계산 — 재무 {stats.get('fin')} · 승률 {stats.get('win')} · "
                      f"시장폭 {b.get('label')} ({b.get('short')}/{b.get('mid')}/{b.get('long')})")
        except Exception as e:
            v4_comp["ok"] = False
            v4_comp["error"] = f"{type(e).__name__}: {e}"
            warnings.append(f"v4 지표 계산 실패: {type(e).__name__} — 직전 값 유지")
            print(f"  ! v4 계산 실패(계속, 직전 값 유지): {type(e).__name__}: {e}")
            traceback.print_exc(limit=2)
    components["v4"] = v4_comp

    # 6) quotes
    qd = rebuild_quotes_detail(data)
    components["quotes"] = {"changed": qd["changed"], "staleIgnored": qd["stale_ignored"],
                            "outsideSessionIgnored": qd.get("outside_ignored", 0), "codes": qd["codes"]}
    if qd["changed"]:
        print(f"  · quotes 갱신 {qd['changed']}건")
    if qd["stale_ignored"]:
        print(f"  · 오래된 관측 시각 응답 {qd['stale_ignored']}건 무시(최신값 보호)")
    if qd.get("outside_ignored"):
        warnings.append(f"정규장(개장~15:30) 밖 장중 관측 {qd['outside_ignored']}건 무시 — "
                        "시간외·NXT 가격이 확정종가를 덮지 않음(closeRule)")
        print(f"  · 정규장 밖 장중 관측 {qd['outside_ignored']}건 차단")
    if qd.get("stale_ignored"):
        warnings.append(f"오래된 관측 시각 응답 {qd['stale_ignored']}건 무시 — 최신 시세 보호")

    components["snapshot"] = {
        "picksA": len(((data.get("tracks") or {}).get("A") or {}).get("picks") or []),
        "picksB": len(((data.get("tracks") or {}).get("B") or {}).get("picks") or []),
        "quotes": len(data.get("quotes") or {}),
        "history": len(data.get("history") or []),
    }

    # 6b-0) 기준일 종가 출처(분봉 15:30 정규장 확정 / 일봉 폴백 태그) — manifest.priceSource + 경고
    try:
        price_source = build_price_source(data, warnings)
        components["priceSource"] = {"baseDateTag": price_source.get("baseDateTag"),
                                     "fallback": len(price_source.get("fallback") or []),
                                     "window": price_source.get("window")}
    except Exception as e:
        price_source = None
        warnings.append(f"가격 출처 태그 확인 실패: {type(e).__name__} — 기준일 종가 출처 미확인")
        print(f"  ! 가격 출처 태그 확인 실패(계속): {type(e).__name__}: {e}")

    # 6b) 커버리지(전체 기준) 와 종목별 오류를 분리 기록 — 누락은 0원·종목 삭제로 바꾸지 않는다
    coverage = build_coverage(data)
    for mq in coverage.get("missingQuotes") or []:
        symbol_errors.append(mq)
    if coverage.get("missingQuotes"):
        warnings.append(f"시세 누락 {len(coverage['missingQuotes'])}종목 — 종목 유지·직전 값 보존(0원 처리 안 함)")
    if no_v4:
        # 정적 재공개(--no-v4)에서도 제외 분류 경고는 manifest 에 남긴다(커버리지 기반)
        el_cov = coverage.get("eligibility") or {}
        if el_cov.get("excluded"):
            warnings.append(f"제외 분류 해당 {el_cov['excluded']}종목 — 후보 통과 금지(제외 대상)")
        if el_cov.get("unverified"):
            warnings.append(f"제외 분류 미수신·만료 {el_cov['unverified']}종목 — 후보 통과 금지(확인 불가·진입 차단)")
    components["coverage"] = {"overall": coverage.get("overall"), "total": coverage.get("total")}

    # 6b-2) 성적표 민감도 진단(평균·중앙값·최대 기여·ex-top1) — 신호일 다음 거래일 확정종가 기준
    try:
        components["sensitivity"] = attach_cohort_sensitivity(data)
        if components["sensitivity"].get("computed"):
            print(f"  · 민감도 진단 계산 {','.join(components['sensitivity']['computed'])}")
    except Exception as e:
        warnings.append(f"민감도 진단 계산 실패: {type(e).__name__} — 직전 값 유지")
        print(f"  ! 민감도 진단 계산 실패(계속, 직전 값 유지): {type(e).__name__}: {e}")

    # 6c) 규칙 상태 기계 · 전이 감사 — 고점 2개 분리 · 단계 비중 · 낡은 시세 재개 차단
    try:
        rs_in = payload.get("riskState") if isinstance(payload.get("riskState"), dict) else None
        components["riskState"] = evaluate_risk_state(data, rs_in, now=now, snapshot_id=snapshot_id)
        if components["riskState"].get("resume_blocked"):
            warnings.append(f"규칙 상태 재개 차단({components['riskState'].get('resume_block_reason') or 'stale_quotes'}) — 직전 상태 유지")
    except Exception as e:
        warnings.append(f"riskState 평가 실패: {type(e).__name__} — 직전 상태 유지")
        print(f"  ! riskState 평가 실패(계속): {type(e).__name__}: {e}")
        traceback.print_exc(limit=2)

    # 7) manifest + 검증 + 원자적 공개
    manifest = build_manifest(data, now=now, warnings=warnings, components=components,
                              run_id=run_id, snapshot_id=snapshot_id,
                              coverage=coverage, symbol_errors=symbol_errors, price_source=price_source)
    try:
        publish_snapshot(data, data_path, header, manifest, now=now)
    except StaleRunError as e:
        print(f"[중단] 이전 run 결과 버림 — 직전 정상본 유지: {e}")
        return 4
    except SnapshotError as e:
        print(f"[중단] 스냅샷 검증 실패 — 직전 정상본 유지: {e}")
        return 3
    print(f"  · {data_path} 기록 (baseDate {data.get('meta', {}).get('baseDate')} · run_id {run_id} · snapshot_id {snapshot_id})")
    print(f"  · manifest v{manifest['schemaVersion']} · 세션 {manifest['session']} · "
          f"상태 {manifest['status']} · 커버리지 {coverage.get('overall')}%"
          + (f" · 경고 {len(manifest['warnings'])}건" if manifest["warnings"] else "")
          + (f" · 종목 오류 {len(symbol_errors)}건" if symbol_errors else ""))

    if not custom_data:
        bust_cache(os.path.join(REPO, "index.html"))
        body = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
        for m in MIRRORS:
            if os.path.isdir(os.path.dirname(m)):
                tmp = _atomic_tmp(m, body)
                os.replace(tmp, m)
                print(f"  · 미니앱 동기화 {os.path.relpath(m, WS)}")
        # data.json · manifest.json 도 같은 미니앱 폴더에 동기화(스냅샷 본체와 같은 내용)
        try:
            dj_txt = open(os.path.join(REPO, "data.json"), encoding="utf-8").read()
            mf_txt = open(os.path.join(REPO, "manifest.json"), encoding="utf-8").read()
            for base in {os.path.dirname(m) for m in MIRRORS}:
                if os.path.isdir(base):
                    for nm, txt in (("data.json", dj_txt), ("manifest.json", mf_txt)):
                        p = os.path.join(base, nm)
                        tmp = _atomic_tmp(p, txt)
                        os.replace(tmp, p)
                    print(f"  · 미니앱 동기화 {os.path.relpath(base, WS)}/data.json · manifest.json")
        except Exception as e:
            print(f"  ! 미니앱 data.json·manifest.json 동기화 실패: {type(e).__name__}: {e}")

    if no_push or custom_data:
        print("--no-push: 커밋/푸시 생략")
        return 0

    msg = build_message(payload, data, base_changed)
    r = git("add", "-A")
    if r.returncode:
        print("git add 실패:", r.stderr.strip()[:400])
        return 1
    r = git("-c", "user.name=jeonjongyeup-alt", "-c", "user.email=jeonjongyeup@gmail.com",
            "commit", "-m", msg)
    if r.returncode:
        print("git commit:", (r.stdout or r.stderr).strip()[:400])
    else:
        print(f"  · commit {msg}")
    r = git("push", "origin", "main")
    if r.returncode:
        print("PUSH FAILED:", (r.stderr or r.stdout).strip()[:600])
        return 1
    print("PUSH OK:", (r.stderr or r.stdout).strip()[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
