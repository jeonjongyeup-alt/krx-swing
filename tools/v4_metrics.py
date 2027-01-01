#!/usr/bin/env python3
"""v4 지표 자동 계산기 — 재무 배지 · 눌림 진입가 · 2단 익절 · 1년 승률 · 시장 폭 · Track B 신호 태그 · 제외 분류.

update_data.py 가 병합 직후 attach(data) 를 호출합니다(payload 에 없어도 됨, 계산값이 우선).
단독 실행으로 확인·기록할 수 있습니다.

  python3 tmp/stock-deploy/tools/v4_metrics.py --data tmp/stock-deploy/data.js          # 확인만
  python3 tmp/stock-deploy/tools/v4_metrics.py --data tmp/stock-deploy/data.js --write  # data.js 갱신
  python3 tmp/stock-deploy/tools/v4_metrics.py --payload tmp/stock-deploy/payload.json --write

계산 규칙(README-DATA.md 10절 · 2026-12-22 개선판)
 - 비용: 왕복 COST = 0.30% (세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p). 0.35% 민감도 병기,
   수수료 전제(MTS 0.12%면 명목비용만 0.44%)를 함께 표기합니다.
 - profitStatus: 네이버 금융 분기 실적의 확정치(isConsensus=N)만 사용. 영업·순이익 모두 +면 흑자,
   모두 -면 적자, 부호가 갈리면 혼조. **조회 실패 시 직전 캐시를 현재값처럼 쓰지 않고 "확인 불가"**
   (profitStale=true · profitAsOf=직전 확인일 · profitStaleDays=조회일 기준 경과 일수 · profitNote 에 직전 확인값을 참고로만 표기).
 - pullbackEntry: 당일 등락 +5% 이상 또는 20일선 이격 +8% 이상이면 '눌림 대기'(종가 -5~-8% 구간,
   5·20일선이 구간에 붙어 있으면 구간에 포함), 아니면 '즉시·분할 가능' + 추격 상한(A +3% · B +2%).
 - firstTakeProfit = 매수 계획가(눌림이면 구간 상단) × 1.05. 도달 시 절반 익절, 잔여 절반 손절선은
   **본절 상향**(종가가 매수단가 ±버퍼 아래로 내려가면 그 종가에 청산 · 기본 버퍼 0%, -1% 설정 가능).
 - stagedEntry: 2회 분할 매수 50%+50% — 2차는 -3~4% 눌림·지지 확인 시, 손절선 이탈 시 2차 진입 금지.
 - winRate1y: 최근 251거래일 일봉으로 종가 진입·단일 포지션 회전(1차 +5% 절반 익절 → 잔여 본절 종가,
   같은 날 목표·손절 동시 도달 시 손절 우선, 표본 3회 미만이면 '데이터 부족').
 - trackBSignal(Track B = C + KOSPI 20일선 상회 필터 · 모의 관찰): 최근 20거래일 내 매집봉(경과일 1~10/11~20 태그)
   + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑ 이 필수. **RSI(14)는 제외 조건이 아닌 가점/참고 태그**
   (<30 가점 · 30~35 참고). 거래대금 100~500억 우선 · 500억 초과 허용(구간 태그 분리).
 - kospiRegime / tracks.B.gate: **시장 국면 게이트** — KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 신규 진입 허용,
   하회 시 `관망(신규 진입 보류)`(모의 관찰 기록은 유지). 자료 부족은 `확인 불가(신규 진입 보류)`.
 - eligibility: 제외 분류(ETF/ETN/스팩/리츠/우선주/거래정지/관리/투자경고·위험/정리매매) · **분류 미수신이면 통과 금지(확인 불가)**.
 - market.breadth: 일봉 200개 이상 종목의 종가가 20/60/200일 단순이평 위인 비율.
 - 1년 시뮬레이션 실패는 직전 승률을 유지합니다(계산 실패가 대시보드 갱신 자체를 막지는 않습니다).
"""
import argparse
import gzip
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
HIST_DIR = os.path.join(WS, "work", "quant", "data", "hist")
INDEX_HIST = os.path.join(WS, "work", "quant", "data", "index_hist.json")
KOSPI_SMA_WINDOW = 20
FIN_CACHE = os.path.join(TOOLS, ".v4_fin_cache.json")
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Mobile Safari/537.36"
COST = 0.30          # 왕복 거래비용 기본값(%) — 세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p
COST_SENSITIVITY = (0.23, 0.30, 0.35)   # 0.23% = 명목비용(세금+수수료), 0.35% = 슬리피지 0.12%p 민감도
COST_BREAKDOWN = dict(taxPct=0.20, commissionEachWayPct=0.015, slippagePct=0.07, totalPct=0.30,
                      note="세금 0.20%(매도) + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p = 0.30%. "
                           "MTS 수수료(0.12%×2)면 명목비용만 0.44%로 전제가 깨짐 — 수수료 전제를 함께 표기.")
BREAKEVEN_EXIT_BASIS = "close"   # 1차 +5% 절반 익절 후 잔여 절반 손절: 종가 기준 본절 이탈
BREAKEVEN_BUFFER_PCT = 0.0        # 0% = 본절, -1 = -1% 버퍼(설정값 · 0%가 기본, 실측상 양자는 동률)
BREAKEVEN_BUFFER_OPTIONS = (0.0, -1.0)
TP1_PCT = 5.0
STOP_DAYS = {"A": (5, 10), "B": (7, 15)}   # (손절 %, 보유 거래일)
# ---- hist 무결성 · 잠정치 · 확정종가 교차검증 (2026-12-22 감사 반영) ----
HIST_SUSPECT_VOL_MULT = 3.0      # 마지막 봉 잠정치 의심: 거래량 ≥ 직전 20봉 평균의 3.0배
HIST_SUSPECT_WICK_PCT = 2.0      #   + (고가−종가)/종가 ≥ 2.0%
HIST_CLOSE_MISMATCH_PCT = 0.5    # picks.close ↔ hist 확정종가 허용 오차(%)
HIST_MARKER_VALUES = ("p", "p*", "provisional", "잠정", "true", "1", "y", "yes")
HIST_REGULAR_CLOSE_MIN = 15 * 60 + 30   # KRX 정규장 마감 15:30 (잠정치 진행 봉 판정)

# ---- 매수 금지 · 파이프라인 검증 전용 (2026-12-22 사용자 확정 · EXP-001 기각) ----
VERIFY_BANNER = "[매수 금지 · 파이프라인 검증 전용]"
VERIFY_STATUS = "rejected"
TRACK_B_ROLE = "관찰 트랙 (EXP-001 기각)"
VERIFY_SUMMARY = (
    "Track B C(매집봉 20일 + CMF(20)>0 + ATR≤5% + 100억↑)는 무작위 기준선 A 대조에서 5개 구간 전부 "
    "무작위 이하로 기각(EXP-001 · 매수 금지)되었습니다. 새 신호 가설이 기준선 A를 통과하기 전까지 이 대시보드는 "
    "매수 추천이 아니라 데이터 파이프라인·잠정치 격리·모의 기록 규격 검증 전용입니다.")
TRACK_B_ROLE_NOTE = (
    "EXP-001 무작위 기준선 A 대조(5개 구간 전부 무작위 이하 · 2년 1.170 vs 1.273)에서 기각된 관찰 트랙입니다. "
    "새 신호 가설이 기준선 A 95백분위를 통과할 때까지 매수 금지 — 데이터 파이프라인·잠정치 격리·모의 기록 규격 검증 전용입니다. "
    "Track A 4축 점수는 보조 참고 기록입니다.")
TRACK_A_ROLE_NOTE = (
    "원안(4축 합산) 기준을 비교·관찰하기 위한 기록 트랙 — 2년 OOS PF 0.93 · MDD -50.9%. "
    "관찰 대상은 Track B(EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용)입니다.")
VERIFY_REJECTED = [
    {"id": "EXP-001", "hypothesis": "Track B C (매집봉 20일 + CMF(20)>0 + ATR≤5% + 100억↑)",
     "source": "기존 개선안",
     "result": "V2 출구 5개 구간 전부 무작위 이하 (2년 1.170 vs 1.273 · 0.0백분위 · 2025 1.5백분위 · 2026 0.0백분위)",
     "verdict": "기각 (매수 금지)", "report": "baseline-random-check-2026-12-22.md"},
    {"id": "EXP-002", "hypothesis": "일별 시장폭(t-1) ≥50% 보조 게이트 · 5일 기울기 · 지수-시장폭 괴리",
     "source": "2026 전체 리뷰(수정)",
     "result": "미래정보 제거 시 PF 1.531/0.320 증발 (2026 0.933 vs 1.078 역전 · 2년 +0.025 비유의 · 괴리 상관 +0.002)",
     "verdict": "기각 (참고 지표만)", "report": "breadth-pit-check-2026-12-22.md"},
    {"id": "EXP-003", "hypothesis": "단기 고유수익률 반전 (20일 초과수익률 Q1)",
     "source": "@뮤즈 #93",
     "result": "고정 10일 2년 평균 4.5% · PF 74.5%, Q4 최고로 비단조, 2026 1~11 0.0%",
     "verdict": "기각", "report": "new-hypotheses-check-2026-12-22.md"},
    {"id": "EXP-004", "hypothesis": "시장 대비 상대강도 (20일 초과수익률 Q5)",
     "source": "@인스팅트 #91",
     "result": "2년 PF 1.0%, 2026 전 구간 0.0% (05~11 −4.76% vs 무작위 −3.06%)",
     "verdict": "기각", "report": "new-hypotheses-check-2026-12-22.md"},
    {"id": "EXP-005", "hypothesis": "20일 신고가 돌파 + 거래대금 확장",
     "source": "@인스팅트 #91",
     "result": "2년 평균 50.0% · PF 1.0%, 2026 1~11 0.0%, 약한 확장 S1 최고(비단조)",
     "verdict": "기각", "report": "new-hypotheses-check-2026-12-22.md"},
    # 2026-12-25 정합: experiments.md(2026-12-22 실측 확정) 기준 EXP-006은 기각 — pending 아님
    {"id": "EXP-006", "hypothesis": "실적공시 후 표류 (PEAD · OpenDART 실측)",
     "source": "OpenDART 실측(2026-12-22)",
     "result": "코호트 A(잠정실적) n=147 평균 -0.451% · PF 0.904 · 13.0백분위 / 코호트 B(정기보고서) n=177 평균 -1.507% · PF 0.569 · 5.5백분위 — 기준선 A 95백분위 미달 · @0.50%에서도 음(-)",
     "verdict": "기각 (코호트 A·B 모두)", "report": "exp006-pead-check-2026-12-22.md"},
]
VERIFY_FROZEN = [
    {"id": "OBS-001", "definition": "20일 시장조정 초과수익률 Q4 (고정 10일)", "status": "동결 관찰",
     "rule": "2027 미사용 구간에서만 기록, 중간 임계값 변경 시 즉시 자격 소멸"},
    {"id": "OBS-002", "definition": "20일 시장조정 초과수익률 Q1 + V2 출구", "status": "동결 관찰",
     "rule": "사후 출구 선택 위험이 있어 승격 근거 아님, 2027 미사용 구간에서만 기록"},
]
VERIFY_PENDING = [
    {"id": "EXP-007", "name": "수급 / 공매도 단일 팩터 (KIS 연결 후)", "status": "보류",
     "note": "한투 비대면 계좌 개설·KIS API 발급 이후 별도 사전 등록, EXP-006과 합치지 않음"},
]
VERIFY_OHLCV = "OHLCV 결론: 단일 가격·거래량 지표 기반 변형 탐색은 다중검정 방지 차원에서 2026-12-22 공식 종료."

_hist_memo = {}


def _minute_source(code, date_ymd):
    """hist 봉 출처 태그(minute_regular.hist_source.json) — 없으면 'unknown'."""
    d = str(date_ymd or "").replace("-", "")
    if not re.fullmatch(r"\d{8}", d):
        return "unknown"
    try:
        import minute_regular as MR
        return MR.source_of(code, d)
    except Exception:
        return "unknown"


def _in_progress_bar(date_str, now=None):
    """오늘(KST) 15:30 전 진행 중인 일봉 봉인가 — 잠정치."""
    now = now or datetime.now(KST)
    if str(date_str) != now.date().isoformat():
        return False
    return (now.hour * 60 + now.minute) < HIST_REGULAR_CLOSE_MIN


def verification_profile():
    """data.verification — experiments.md(2026-12-22 확정) 기준 매수 금지 · 파이프라인 검증 전용 상태."""
    return {
        "status": VERIFY_STATUS, "banner": VERIFY_BANNER, "trackBLabel": TRACK_B_ROLE,
        "asOf": "2026-12-22", "decidedBy": "2026-12-22 사용자 확정",
        "summary": VERIFY_SUMMARY,
        "rejected": [dict(x) for x in VERIFY_REJECTED],
        "frozen": [dict(x) for x in VERIFY_FROZEN],
        "pending": [dict(x) for x in VERIFY_PENDING],
        "ohlcvConclusion": VERIFY_OHLCV,
        "source": "documents/krx-swing/experiments.md",
        "rule": ("새 신호 가설이 기준선 A(같은 날짜·같은 건수 무작위 · 95백분위)를 통과하기 전까지 매수 금지 · "
                 "파이프라인 검증 전용"),
    }


def apply_verification(data):
    """data.verification 과 Track B 역할 라벨('관찰 트랙 (EXP-001 기각)')을 강제로 세팅한다."""
    if not isinstance(data, dict):
        return None
    data["verification"] = verification_profile()
    tr = data.setdefault("tracks", {})
    b = tr.get("B") if isinstance(tr.get("B"), dict) else None
    if b is not None:
        b["role"] = TRACK_B_ROLE
        b["roleLabel"] = TRACK_B_ROLE
        b["roleNote"] = TRACK_B_ROLE_NOTE
        b["verification"] = {"status": VERIFY_STATUS, "banner": VERIFY_BANNER}
    a = tr.get("A") if isinstance(tr.get("A"), dict) else None
    if a is not None:
        a["roleNote"] = TRACK_A_ROLE_NOTE
    rs = data.get("riskState")
    if isinstance(rs, dict):
        rs["appliesTo"] = "Track B 관찰 트랙 (EXP-001 기각) 단독 기준 (Track A 모의 기록 분리 · 페이퍼 규칙 상태 · 자동 주문 없음)"
    data.setdefault("meta", {})["verification"] = {"status": VERIFY_STATUS, "banner": VERIFY_BANNER,
                                                    "trackBLabel": TRACK_B_ROLE}
    return data["verification"]


# ---------------------------------------------------------------- 일봉 캐시
def hist(code, now=None):
    """work/quant/data/hist/{code}.csv.gz → dict(dates, o, h, l, c, v, valid, issues, ...) 또는 None.

    무결성 검증(2026-12-22 감사 반영):
      · 가격(시·고·저·종) ≤ 0 · 비유한 · 고가<저가 같은 비정상 봉 → 제외 + issue, 해당 파일은 valid=False(확인 불가)
      · 같은 날짜 중복 → 마지막 봉만 유지(issue) · 날짜 역순 → 오름차순 정렬(issue)
      · 잠정치 봉(7열 표시 P · 오늘(KST) 15:30 전 진행 봉) → 계산에서 격리(provisional) + issue
      · 잠정치 의심(마지막 봉 거래량 ≥ 3.0×직전 20봉 평균 & (고가−종가)/종가 ≥ 2.0%) → suspectLast 경고
    """
    if now is None and code in _hist_memo:
        return _hist_memo[code]
    p = os.path.join(HIST_DIR, f"{code}.csv.gz")
    out = None
    if os.path.exists(p):
        try:
            issues = []
            seen, order = {}, []
            with gzip.open(p, "rt", encoding="utf-8-sig") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    col = ln.split("|") if "|" in ln else ln.split(",")
                    if len(col) < 6:
                        continue
                    col = [str(x).strip() for x in col]
                    d = col[0]
                    if not re.fullmatch(r"\d{8}", d):
                        continue
                    ds = f"{d[:4]}-{d[4:6]}-{d[6:]}"
                    try:
                        vals = [float(col[i]) for i in range(1, 6)]
                    except ValueError:
                        issues.append(f"숫자 아님: {ds}")
                        continue
                    marker = len(col) >= 7 and col[6].lower() in HIST_MARKER_VALUES
                    if ds in seen:
                        issues.append(f"중복 날짜 {ds} — 마지막 봉만 유지(중복 봉 제거)")
                        order.remove(ds)
                    seen[ds] = (vals, marker)
                    order.append(ds)
            dates_sorted = sorted(order)
            if order != dates_sorted:
                issues.append("날짜 역순 — 오름차순 정렬")
            dates, o, h, l, c, v = [], [], [], [], [], []
            provisional, invalid = [], []
            for ds in dates_sorted:
                vals, marker = seen[ds]
                oo, hh, ll, cc, vv = vals
                finite = all(x == x and x not in (float("inf"), float("-inf")) for x in vals)
                if (not finite) or oo <= 0 or hh <= 0 or ll <= 0 or cc <= 0 or vv < 0 or hh < ll:
                    invalid.append(ds)
                    issues.append(f"비정상 가격 {ds} (시 {oo:g} · 고 {hh:g} · 저 {ll:g} · 종 {cc:g}) — 봉 제외")
                    continue
                if marker or _in_progress_bar(ds, now):
                    provisional.append(ds)
                    issues.append(f"잠정치 봉 격리 {ds}" + ("(표시 P)" if marker else "(장중 진행 봉)"))
                    continue
                dates.append(ds); o.append(oo); h.append(hh); l.append(ll); c.append(cc); v.append(vv)
            valid = bool(c) and not invalid
            if not c:
                issues.append("유효한 일봉 없음")
            suspect, suspect_reason, suspect_suppressed = False, None, None
            last_source = _minute_source(code, dates[-1] if dates else "")
            if len(c) >= 22:
                avg20 = sum(v[-21:-1]) / 20.0
                wick = (h[-1] - c[-1]) / c[-1] * 100.0 if c[-1] > 0 else 0.0
                if avg20 > 0 and v[-1] >= HIST_SUSPECT_VOL_MULT * avg20 and wick >= HIST_SUSPECT_WICK_PCT:
                    reason = (f"마지막 봉({dates[-1]}) 잠정치 의심 — 거래량 {v[-1] / avg20:.1f}배 · "
                              f"(고가−종가)/종가 {wick:.1f}%")
                    if last_source == "minute_1530":
                        # 15:30 분봉 정규장 확정으로 검증된 봉 — 큰 거래량·윗꼬리는 실제 마감 수치(잠정치 아님)
                        suspect_suppressed = reason + " · 15:30 분봉 정규장 확정으로 확인(잠정치 아님)"
                    else:
                        suspect = True
                        suspect_reason = reason
                        issues.append(suspect_reason + " · 확정 전 수치일 수 있음")
            out = dict(dates=dates, o=o, h=h, l=l, c=c, v=v, valid=valid, issues=issues,
                       repaired=any(("중복" in x or "역순" in x or "비정상 가격" in x) for x in issues),
                       provisional=provisional, invalid=invalid,
                       suspectLast=suspect, suspectReason=suspect_reason,
                       suspectSuppressed=suspect_suppressed, lastBarSource=last_source)
        except Exception:
            out = None
    if now is None:
        _hist_memo[code] = out
    return out


def hist_until(code, base_date):
    """base_date(YYYY-MM-DD) 이하 봉만 잘라서 돌려줍니다(무결성 메타 유지)."""
    h = hist(code)
    if not h:
        return None
    if not base_date:
        return h
    keep = [i for i, d in enumerate(h["dates"]) if d <= base_date]
    if not keep:
        return None
    k = keep[-1] + 1
    out = {key: h[key][:k] for key in ("dates", "o", "h", "l", "c", "v")}
    for key in ("valid", "issues", "repaired", "provisional", "invalid", "suspectLast", "suspectReason",
                "suspectSuppressed", "lastBarSource"):
        if key in h:
            out[key] = h[key]
    return out


def sma(vals, n):
    vals = vals[-n:]
    return sum(vals) / len(vals) if vals else None


def series_for(code, base_date, close):
    """지표 계산용 일봉. 캐시 마지막 종가가 pick.close 와 다르면 네이버로 보충을 시도합니다.

    · 보충 실패·불일치 시 낡은 hist 종가를 경고 없이 쓰지 않는다 — closeMismatch 를 남기고 valid=False(확인 불가).
    """
    h = hist_until(code, base_date)
    if not h or not h.get("c"):
        return None
    if close is not None and h["c"][-1] != close:
        try:
            import add_charts
            fresh = add_charts.naver_chart(code, 70)
        except Exception:
            fresh = None
        if fresh:
            if base_date:
                fresh = [r for r in fresh if r[0] <= base_date]
            if fresh and fresh[-1][4] == close:
                return dict(dates=[r[0] for r in fresh], o=[r[1] for r in fresh], h=[r[2] for r in fresh],
                            l=[r[3] for r in fresh], c=[r[4] for r in fresh], v=[r[5] for r in fresh],
                            valid=True, issues=list(h.get("issues") or []), repaired=False, provisional=[],
                            invalid=[], suspectLast=False, suspectReason=None)
        hc = h["c"][-1]
        diff = (float(close) / hc - 1.0) * 100.0 if hc else None
        h["closeMismatch"] = {
            "pickClose": close, "histClose": hc, "histDate": h["dates"][-1],
            "diffPct": (round(diff, 2) if diff is not None else None),
            "refetch": "실패(네이버 보충 불가)" if not fresh else "보충값도 pick.close와 불일치",
            "rule": "15:30 KRX 정규장 확정종가 교차검증",
        }
        h["valid"] = False
        h["issues"] = list(h.get("issues") or []) + [
            f"picks.close {float(close):,.0f} ≠ hist {h['dates'][-1]} 확정종가 {hc:,.0f}"
            + (f" ({diff:+.2f}%)" if diff is not None else "") + " — 확정종가 교차검증 실패"]
    return h


# ---------------------------------------------------------------- 재무 실적
def _num(x):
    try:
        s = str(x).replace(",", "").strip()
        if not s or s in ("-", "N/A", "None"):
            return None
        return float(s)
    except Exception:
        return None


def _load_fin_cache():
    try:
        with open(FIN_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_fin_cache(cache):
    try:
        with open(FIN_CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _fetch_fin(code):
    """네이버 금융 분기 실적 → (status, note, detail). 확정치가 없으면 연간으로 한 번 더 시도."""
    for kind, url in (
        ("분기", "https://m.stock.naver.com/api/stock/%s/finance/quarter" % code),
        ("연간", "https://m.stock.naver.com/api/stock/%s/finance/annual" % code),
    ):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://m.stock.naver.com/"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        info = (d or {}).get("financeInfo") or {}
        titles = [t for t in (info.get("trTitleList") or []) if str(t.get("isConsensus", "")).upper() == "N"]
        titles = [t for t in titles if t.get("key")]
        if not titles:
            continue
        last = sorted(titles, key=lambda t: str(t["key"]))[-1]
        key, title = str(last["key"]), str(last.get("title") or "")
        cols = {}
        for row in info.get("rowList") or []:
            cell = (row.get("columns") or {}).get(key) or {}
            cols[str(row.get("title") or "")] = _num(cell.get("value"))
        op = cols.get("영업이익")
        net = cols.get("당기순이익")
        if net is None:
            net = cols.get("순이익")
        if op is None and net is None:
            continue
        if op is not None and net is not None:
            status = "흑자" if (op > 0 and net > 0) else ("적자" if (op < 0 and net < 0) else "혼조")
        elif op is not None:
            status = "흑자" if op > 0 else "적자"
        else:
            status = "흑자" if net > 0 else "적자"
        period = title.rstrip(".").replace(".", ".", 1)
        parts = [f"{period} 영업이익 {op:+,.0f}억" if op is not None else f"{period} 영업이익 미공개",
                 f"순이익 {net:+,.0f}억" if net is not None else "순이익 미공개"]
        return status, " · ".join(parts), dict(period=period, op=op, net=net, kind=kind,
                                               source="네이버 금융 %s 실적" % kind)
    return None, None, None


def stale_days(as_of, today=None):
    """직전 확인일(YYYY-MM-DD)부터 조회일(YYYY-MM-DD)까지 경과 일수(정수). 음수는 0, 해석 불가면 None."""
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    try:
        d0 = datetime.strptime(str(as_of)[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(str(today)[:10], "%Y-%m-%d").date()
        return max(0, (d1 - d0).days)
    except Exception:
        return None


def profit(code, cache, state, today=None):
    """(status, note, detail) — 조회 실패 시 직전 캐시를 현재값처럼 쓰지 않고 '확인 불가'로 분리.

    실패해도 직전 캐시(status·day)는 지우지 않고 detail.stale=True · detail.asOf(직전 확인일) ·
    detail.staleDays(조회일 기준 경과 일수, 정수)로만 남깁니다.
    """
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    hit = cache.get(code) or {}
    if hit.get("day") == today and hit.get("status") not in (None, "미확인", "확인 불가"):
        det = dict(hit.get("detail") or {})
        det.update(stale=False, asOf=hit.get("day"), staleDays=0)
        return hit.get("status"), hit.get("note"), det

    err = None
    if state["fails"] < 3:
        try:
            status, note, detail = _fetch_fin(code)
            state["ok"] += 1
            state["fails"] = 0
            if status:
                det = dict(detail or {})
                det.update(stale=False, asOf=today, staleDays=0)
                cache[code] = dict(day=today, status=status, note=note, detail=det)
                return status, note, det
            err = "확정 실적 없음"
        except Exception as e:
            state["fails"] += 1
            err = type(e).__name__
            if state["verbose"]:
                print(f"  ! 재무 조회 실패 {code}: {type(e).__name__}")
    else:
        err = "연속 실패로 조회 생략"

    # 실패: 직전 캐시는 참고(as-of)로만 분리하고 현재값으로 대체하지 않는다
    prev_status, prev_day = hit.get("status"), hit.get("day")
    prev_norm = prev_status not in (None, "미확인", "확인 불가") and bool(prev_day)
    sd = stale_days(prev_day, today) if prev_norm else None
    if prev_status:
        note = (f"재무 조회 실패({err}) — 확인 불가 · 직전 확인 {prev_day or '—'}: {prev_status}"
                + (f" ({hit.get('note')})" if hit.get("note") else ""))
    else:
        note = f"재무 조회 실패({err}) — 확인 불가"
    detail = dict(stale=True, asOf=prev_day if prev_norm else None, previousStatus=prev_status,
                  previousNote=hit.get("note"), error=err, source="재무 조회 실패 — 확인 불가",
                  staleDays=sd, previousNormalAsOf=(prev_day if prev_norm else None))
    if state["verbose"]:
        print(f"  · 재무 확인 불가 {code}: {note}")
    return "확인 불가", note, detail


# ---------------------------------------------------------------- 진입 구간
def pullback(close, change, track, h):
    ma5 = sma(h["c"], 5) if h and h["c"] else None
    ma20 = sma(h["c"], 20) if h and h["c"] else None
    if change is None and h and len(h["c"]) >= 2 and h["c"][-2]:
        change = (h["c"][-1] / h["c"][-2] - 1) * 100
    change = float(change or 0.0)
    dev20 = (close / ma20 - 1) * 100 if ma20 else None
    overheated = change >= 5.0 or (dev20 is not None and dev20 >= 8.0)

    if overheated:
        lo = int(round(close * 0.92))
        hi = int(round(close * 0.95))
        reasons = []
        if change >= 5.0:
            reasons.append(f"당일 {change:+.1f}% 급등")
        if dev20 is not None and dev20 >= 8.0:
            reasons.append(f"20일선 이격 +{dev20:.1f}%")
        used = {}
        for label, ma in (("5일선", ma5), ("20일선", ma20)):
            if not ma:
                continue
            m = int(round(ma))
            if lo <= m <= hi:
                used[label] = m
            elif hi < m <= hi * 1.02:      # 구간 위에 살짝 붙은 이평선은 구간 안으로 끌어옵니다
                hi = m
                used[label] = m
            elif lo * 0.98 <= m < lo:
                lo = m
                used[label] = m
        for label, m in used.items():
            reasons.append(f"{label} {m:,}원 포함")
        return dict(mode="눌림 대기", overheated=True, reason=" · ".join(reasons) or "단기 과열",
                    basis=hi, zoneLow=lo, zoneHigh=hi, chaseCap=None,
                    note=f"종가 -5~-8%({lo:,}~{hi:,}원)",
                    ma5=int(round(ma5)) if ma5 else None, ma20=int(round(ma20)) if ma20 else None,
                    dev20=round(dev20, 1) if dev20 is not None else None)

    cap_pct = 3 if track == "A" else 2
    cap = int(round(close * (1 + cap_pct / 100)))
    return dict(mode="즉시·분할 가능", overheated=False,
                reason="과열 아님(당일 등락·20일선 이격 기준 통과)", basis=int(round(close)),
                zoneLow=None, zoneHigh=None, chaseCap=cap, note=f"추격 상한 {cap:,}원(+{cap_pct}%)",
                ma5=int(round(ma5)) if ma5 else None, ma20=int(round(ma20)) if ma20 else None,
                dev20=round(dev20, 1) if dev20 is not None else None)


# ---------------------------------------------------------------- 1년 승률
def winrate(h, stop, hold, base_date=None):
    """종가 진입 · 단일 포지션 회전. 1차 +5% 절반 익절 → 잔여 절반은 종가 본절(BREAKEVEN_BUFFER_PCT)
    이탈 시 청산. 같은 날 목표·손절 동시 도달 시 손절 우선. 비용은 왕복 COST(%) 차감.
    무결성 오류(valid=False) 일봉은 계산하지 않고 None(직전 값 유지)."""
    if not h or h.get("valid") is False or len(h.get("c") or []) < 30:
        return None
    N = len(h["c"])
    start = max(20, N - 251)
    trades = wins = hits5 = 0
    holds = 0
    winsum = losssum = 0.0
    rets = []
    i = start
    while i < N - 1:
        entry = h["c"][i]
        if entry <= 0:
            i += 1
            continue
        tgt = entry * 1.10
        stp = entry * (1 - stop / 100)
        t5 = entry * (1 + TP1_PCT / 100)
        be = entry * (1 - BREAKEVEN_BUFFER_PCT / 100.0)
        hit5 = False
        j = i + 1
        end = min(N - 1, i + hold)
        done = False
        r = None
        while j <= end:
            hi, lo, cl = h["h"][j], h["l"][j], h["c"][j]
            if not hit5:
                if lo <= stp:
                    r, done = -stop, True
                    break
                if hi >= tgt:
                    r, done = 10.0, True
                    break
                if hi >= t5:
                    hit5 = True
                    if cl < be:          # +5% 닿은 날 종가가 이미 본절 아래 → 잔여 절반 그 종가에 청산
                        r, done = 0.5 * TP1_PCT + 0.5 * (cl / entry - 1) * 100, True
                        break
            else:
                if lo <= stp:
                    r, done = 0.5 * TP1_PCT + 0.5 * (-stop), True
                    break
                if hi >= tgt:
                    r, done = 0.5 * TP1_PCT + 0.5 * 10.0, True
                    break
                if cl < be:
                    r, done = 0.5 * TP1_PCT + 0.5 * (cl / entry - 1) * 100, True
                    break
            j += 1
        if not done:
            j = end
            cl = h["c"][j]
            if hit5:
                r = 0.5 * TP1_PCT + 0.5 * (cl / entry - 1) * 100
            else:
                r = (cl / entry - 1) * 100
        rets.append(r)
        trades += 1
        holds += j - i
        if r > 0:
            winsum += r
            wins += 1
        else:
            losssum += r
        if hit5:
            hits5 += 1
        i = j + 1

    if trades < 3:
        return dict(status="데이터 부족", trades=trades)
    losses = trades - wins
    payoff = (winsum / wins) / abs(losssum / losses) if wins and losses and losssum else None
    mean = sum(rets) / trades
    return dict(status="ok",
                start=h["dates"][start], end=h["dates"][-1], bars=N - start,
                trades=trades, wins=wins, winRate=round(100 * wins / trades, 1),
                hit5Pct=round(100 * hits5 / trades, 1), avgHold=round(holds / trades, 1),
                payoff=round(payoff, 2) if payoff is not None else None,
                ev=round(mean - COST, 2), evAt35=round(mean - 0.35, 2), costPct=COST,
                rule=(f"종가 진입 · 1차 +{TP1_PCT:.0f}% 절반 익절 후 잔여 본절(종가, 버퍼 {BREAKEVEN_BUFFER_PCT:.0f}%) "
                      f"· 목표 +10% / 손절 -{stop}% / 보유 {hold}거래일 · 왕복비용 {COST:.2f}% 차감"),
                priceBasis="daily_after_hours",
                priceBasisNote="네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가 아님(최근 12/16~12/30 10거래일만 분봉 정규장)")


# ---------------------------------------------------------------- 시장 폭
def breadth(base_date=None):
    codes = sorted(x[:-7] for x in os.listdir(HIST_DIR) if x.endswith(".csv.gz")) if os.path.isdir(HIST_DIR) else []
    a20 = a60 = a200 = n = 0
    last_dates = {}
    for code in codes:
        h = hist(code)
        if not h or h.get("valid") is False or len(h["c"]) < 200:
            continue
        last_dates[h["dates"][-1]] = last_dates.get(h["dates"][-1], 0) + 1
        c = h["c"]
        n += 1
        if c[-1] > sma(c, 20):
            a20 += 1
        if c[-1] > sma(c, 60):
            a60 += 1
        if c[-1] > sma(c, 200):
            a200 += 1
    if not n:
        return None
    asof = max(last_dates, key=last_dates.get)
    short, mid, long_ = 100 * a20 / n, 100 * a60 / n, 100 * a200 / n
    if short >= 60 and mid >= 50:
        label, tone = "상승 우위", "good"
    elif short <= 35 or (mid <= 30 and long_ <= 25):
        label, tone = "보수적", "bad"
    else:
        label, tone = "중립", "warn"
    return dict(asOf=asof, universe=n, short=round(short, 1), mid=round(mid, 1), long=round(long_, 1),
                above20=a20, above60=a60, above200=a200, label=label, tone=tone,
                note=f"{asof} 종가 기준 · 일봉 200개 이상 {n}종목의 단순이평 위 비율입니다.",
                rule="20일선 60%↑ & 60일선 50%↑ = 상승 우위 / 20일선 35%↓·60일선 30%↓ = 보수적 / 그 외 중립")


# ---------------------------------------------------------------- Track B 신호 태그(정량 · 시차)
def _rsi14(c):
    n = len(c)
    if n < 20:
        return None
    d = [c[i] - c[i - 1] for i in range(1, n)]
    up = [max(x, 0.0) for x in d]
    dn = [max(-x, 0.0) for x in d]
    au = sum(up[:14]) / 14.0
    ad = sum(dn[:14]) / 14.0
    for k in range(14, len(d)):
        au = (au * 13 + up[k]) / 14.0
        ad = (ad * 13 + dn[k]) / 14.0
    if ad == 0:
        return 100.0 if au > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + au / ad)


def _cmf20(h):
    hh, ll, c, v = h["h"][-20:], h["l"][-20:], h["c"][-20:], h["v"][-20:]
    if len(c) < 20 or sum(v) <= 0:
        return None
    num = 0.0
    for i in range(20):
        rng = hh[i] - ll[i]
        mfm = 0.0 if rng == 0 else ((c[i] - ll[i]) - (hh[i] - c[i])) / rng
        num += mfm * v[i]
    return num / sum(v)


def _atr14pct(h):
    hh, ll, c = h["h"], h["l"], h["c"]
    n = len(c)
    if n < 20 or c[-1] <= 0:
        return None
    tr = [max(hh[0] - ll[0], abs(hh[0] - ll[0]))]
    for i in range(1, n):
        tr.append(max(hh[i] - ll[i], abs(hh[i] - c[i - 1]), abs(ll[i] - c[i - 1])))
    a = sum(tr[:14]) / 14.0
    for i in range(14, n):
        a = (a * 13 + tr[i]) / 14.0
    return a / c[-1] * 100.0


def signal_tags(h):
    """Track B 신호 태그 — `C + KOSPI 20일선 상회 필터 (모의 관찰 · EXP-001 기각 · 매수 금지)`.

    필수: 최근 20거래일 내 매집봉(경과일 1~10/11~20일) + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑.
    RSI(14)는 제외 조건에서 빼고 **가점/참고 태그**(<30 가점 · 30~35 참고)로만 기록합니다.
    무결성 오류(valid=False) 일봉은 계산을 중단하고 status='확인 불가'로 돌려줍니다.
    """
    base_rule = ("Track B = C(매집봉 20일 이력 · CMF(20)>0 · ATR(14)≤5% · 거래대금 100억↑) + KOSPI 20일선 상회 필터 · "
                 "관찰 트랙 (EXP-001 기각) · 매수 금지 · 파이프라인 검증 전용 · "
                 "매집봉=거래량 20일 평균 2.0배↑·양봉·종가 상위 30% 이내 · 경과일 1~10/11~20 · "
                 "RSI(14)는 가점/참고 태그(<30 가점 · 30~35 참고 · 제외 조건 아님) · "
                 "거래대금 100억 미만 제외·100~500억 우선·500억 초과 허용(구간 태그 분리)")
    if h is not None and h.get("valid") is False:
        return dict(status="확인 불가", passed=[], failed=[], issues=list(h.get("issues") or []),
                    integrity="error", note="일봉 무결성 오류 — 신호 계산 중단(확인 불가)", rule=base_rule)
    if not h or len(h["c"]) < 25:
        return None
    o, hh, ll, c, v = h["o"], h["h"], h["l"], h["c"], h["v"]
    n = len(c)
    # 매집봉: 거래량 ≥ 2.0×직전 20거래일 평균 · 양봉 · 종가가 레인지 상위 30% 이내(고가−종가 ≤ 0.30×(고가−저가))
    acc_days = []
    for t in range(max(20, n - 20), n):
        avg_prev = sum(v[t - 20:t]) / 20.0
        rng = hh[t] - ll[t]
        pos_ok = rng > 0 and (hh[t] - c[t]) <= 0.30 * rng
        if avg_prev > 0 and v[t] >= 2.0 * avg_prev and c[t] > o[t] and pos_ok:
            acc_days.append(t)
    elapsed = None
    band = None
    if acc_days:
        last = acc_days[-1]
        el = (n - 1) - last
        if 1 <= el <= 20:
            elapsed = el
            band = "1~10일" if el <= 10 else "11~20일"
    rsi = _rsi14(c)
    cmf = _cmf20(h)
    atrp = _atr14pct(h)
    tv20 = sum(c[-20:][i] * v[-20:][i] for i in range(20)) / 20.0 if len(c) >= 20 else None
    tv_eok = round(tv20 / 1e8, 1) if tv20 is not None else None
    if tv20 is None:
        tv_band = "확인 불가"
    elif tv20 < 100e8:
        tv_band = "100억 미만(제외)"
    elif tv20 <= 500e8:
        tv_band = "100~500억(우선)"
    else:
        tv_band = "500억 초과(허용)"
    # RSI(14) — 필수/제외 조건이 아니라 가점·참고 태그
    if rsi is None:
        rsi_grade, rsi_role, rsi_bonus = "확인 불가", "—", False
    elif rsi < 30:
        rsi_grade, rsi_role, rsi_bonus = "가점(RSI<30)", "가점", True
    elif rsi < 35:
        rsi_grade, rsi_role, rsi_bonus = "참고(RSI 30~35)", "참고", False
    else:
        rsi_grade, rsi_role, rsi_bonus = "참고 없음(RSI≥35)", "없음", False
    passed, failed = [], []
    def chk(label, ok):
        (passed if ok else failed).append(label)
    chk("매집봉 경과일 1~20", elapsed is not None)
    chk("CMF(20)>0", cmf is not None and cmf > 0)
    chk("ATR(14)≤5%", atrp is not None and atrp <= 5.0)
    chk("거래대금 100억↑", tv20 is not None and tv20 >= 100e8)
    warn = bool(h.get("suspectLast") or h.get("repaired") or h.get("provisional"))
    return dict(elapsedDays=elapsed, elapsedBand=band,
                accumBarsLast20=[h["dates"][t] for t in acc_days],
                rsi14=(round(rsi, 1) if rsi is not None else None), rsiGrade=rsi_grade,
                rsiRole=rsi_role, rsiBonus=rsi_bonus,
                cmf20=(round(cmf, 3) if cmf is not None else None), cmfPositive=bool(cmf is not None and cmf > 0),
                atr14Pct=(round(atrp, 2) if atrp is not None else None),
                tv20Eok=tv_eok, tv20Band=tv_band, passed=passed, failed=failed,
                status=("주의" if warn else "ok"),
                integrity={"status": ("warning" if warn else "ok"), "issues": list(h.get("issues") or []),
                           "suspectLast": bool(h.get("suspectLast")), "suspectReason": h.get("suspectReason"),
                           "provisional": list(h.get("provisional") or []), "repaired": bool(h.get("repaired"))},
                rule=base_rule)


# ---------------------------------------------------------------- 시장 국면 게이트 (KOSPI 20일선)
TRACK_B_MODE = "모의 관찰"
TRACK_B_SIGNAL_NAME = "C + KOSPI 20일선 상회 필터 (모의 관찰 · EXP-001 기각 · 매수 금지)"
TRACK_B_RULE = {
    "target": 10, "stop": 7, "hold": 15, "gapBan": 2, "gapPartial": None,
    "atrFilter": 5,
    "verification": "EXP-001 기각 (매수 금지) · 파이프라인 검증 전용 — 새 신호 가설이 기준선 A 95백분위를 통과하기 전까지 매수 추천 아님",
    "valueFilter": "100억↑ (100~500억 우선 · 500억 초과 허용 · 구간 태그 분리)",
    "signal": ("매집봉(최근 20거래일 · 거래량 2.0배↑ · 양봉 · 종가 상위 30%) + CMF(20)>0 + ATR(14)≤5% "
               "+ 20일 평균 거래대금 100억↑"),
    "rsi": "가점·참고 태그 (RSI(14)<30 가점 · 30~35 참고 · 필수/제외 조건 아님)",
    "gate": "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 신규 진입 · 하회 시 관망(신규 진입 보류 · TOP 5 비노출)",
}
TRACK_B_RULE_TEXT = (
    "Track B = C + KOSPI 20일선 상회 필터 (모의 관찰 · EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용) / "
    "목표 +10%(1차 +5% 절반 익절 → 잔여 본절 종가) / "
    "손절 -7% / 보유 15거래일 / 시초가 +2%↑ 전면 진입 금지 / "
    "필수: 매집봉(최근 20거래일 · 거래량 2.0배↑ · 양봉 · 종가 상위 30%) + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑ / "
    "RSI(14)<30·30~35는 가점·참고 태그(제외 조건 아님) / "
    "KOSPI 종가 > 20SMA일 때만 신규 진입, 하회 시 관망(신규 진입 보류 · 신규 진입 TOP 5 비노출 · 모의 관찰 기록은 보관) / "
    "TOP 5는 4축 점수 → 20일 평균 거래대금 → 종목코드 순으로 선별")
TRACK_B_MODE_NOTE = (
    "Track B는 관찰 트랙 (EXP-001 기각) — 매수 금지 · 파이프라인 검증 전용입니다. "
    "C(매집봉+CMF>0 · 20일 거래대금 100억↑ · ATR(14)≤5%) + KOSPI 20일선 상회 필터를 모의 기록으로만 추적합니다 · "
    "2027-01-04(월) 10:00 개장(1시간 연기) · TOP 픽은 기준일 종가 기준 재계산 · 자동 주문 없음")
TRACK_B_HISTORY_NOTE = (
    "정직한 이력: C·100억↑·ATR≤5%는 2년(2024-11~2026-11) n=9,618 · 승률 59.1% · 평균 +0.44% · PF 1.170"
    "(왕복 0.30% 차감)이지만 2025 PF 1.319 → 2026 0.995 → 2026-07~11 PF 0.342로 약세 구간이 무너졌습니다. "
    "2026-12-22 무작위 기준선 A 대조에서 5개 구간 전부 무작위 이하로 기각(EXP-001 · 매수 금지) — "
    "파이프라인 검증 전용 관찰 트랙입니다.")
TRACK_B_SELECTION = {
    "topN": 5,
    "sort": "4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑",
    "sortKeys": ["score.total", "value20", "code"],
    "note": ("하루 중앙값 18건(최대 81건) 규모의 점수 풀에서 동점·정렬 규칙(4축 점수 → 20일 평균 거래대금 → 종목코드)에 따른 "
             "TOP 5 선별 · 500억 초과는 허용하되 구간 태그로 분리 집계"),
}

KOSPI_GATE_RULE = ("KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · "
                   "하회 시 관망(신규 진입 보류 · 신규 진입 TOP 5 비노출 · 모의 관찰 기록은 유지)")


def _gate_blocked(g):
    """시장 국면 게이트로 Track B 신규 진입이 막혔는가 — 상회(True)가 아니면 막힘(관망·확인 불가)."""
    if not isinstance(g, dict):
        return True
    if g.get("above20Sma") is not True:
        return True
    st = str(g.get("status") or "")
    return ("관망" in st) or ("보류" in st) or ("확인 불가" in st)


def kospi_regime(base_date=None, rows=None, index_path=None, window=KOSPI_SMA_WINDOW):
    """KOSPI 종가 vs 20일 단순이동평균 — Track B 시장 국면 게이트.

    · above20Sma True  → status "진입 허용"
    · above20Sma False → status "관망(신규 진입 보류)"
    · 자료 부족        → status "확인 불가(신규 진입 보류)" (추정 금지)
    """
    if rows is None:
        try:
            with open(index_path or INDEX_HIST, encoding="utf-8") as f:
                doc = json.load(f)
            rows = doc.get("KOSPI") if isinstance(doc, dict) else None
        except Exception:
            rows = None
    use = []
    for r in rows or []:
        try:
            ds = str(r[0])
            if len(ds) == 8 and ds.isdigit():
                ds = f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}"
            c = float(r[4])
        except Exception:
            continue
        if base_date and ds > str(base_date)[:10]:
            continue
        if c > 0:
            use.append((ds, c))
    out = {"index": "KOSPI", "window": window, "rule": KOSPI_GATE_RULE,
           "source": "work/quant/data/index_hist.json (KOSPI 일봉)"}
    if len(use) < window:
        out.update(asOf=use[-1][0] if use else None, close=round(use[-1][1], 2) if use else None,
                   sma20=None, above20Sma=None, diffPct=None, label="확인 불가",
                   status="확인 불가(신규 진입 보류)",
                   note="KOSPI 20일선 계산에 필요한 일봉이 부족합니다 — 확인 불가로 두고 신규 진입을 보류합니다.")
        return out
    asof, close = use[-1]
    sma20 = sum(c for _, c in use[-window:]) / float(window)
    above = close > sma20
    diff = (close / sma20 - 1) * 100 if sma20 else None
    out.update(asOf=asof, close=round(close, 2), sma20=round(sma20, 2), above20Sma=above,
               diffPct=(round(diff, 2) if diff is not None else None),
               label=("KOSPI 20일선 상회" if above else "KOSPI 20일선 하회"),
               status=("진입 허용" if above else "관망(신규 진입 보류)"),
               note=(f"{asof} KOSPI 종가 {close:,.2f} {'>' if above else '≤'} 20SMA {sma20:,.2f} "
                     f"({diff:+.2f}%) — "
                     + ("게이트 상회 — 모의 관찰 기록만 · 검증 전용(매수 금지)" if above
                        else "관망(신규 진입 보류) · 모의 관찰 기록은 유지")))
    return out


def apply_track_b_profile(data, regime=None):
    """Track B 를 `C + KOSPI 20일선 상회 필터 (모의 관찰 · EXP-001 기각)` 구조로 갱신하고 국면 게이트를 채웁니다.

    · 게이트 하회/확인 불가 → entryBlocked=True · entryStatus='관망(신규 진입 보류)' · picksExposed=False (UI TOP 5 비노출)
    · 게이트 상회 → entryBlocked=False · picksExposed=True · status='active'
    · 항상 apply_verification() 으로 [매수 금지 · 파이프라인 검증 전용] 배너·역할 라벨을 강제한다.
    """
    if not isinstance(data, dict):
        return None
    base_date = (data.get("meta") or {}).get("baseDate")
    regime = regime or kospi_regime(base_date)
    data.setdefault("market", {})["kospiRegime"] = dict(regime)
    blocked = _gate_blocked(regime)
    tr = (data.get("tracks") or {}).get("B")
    if isinstance(tr, dict):
        tr["mode"] = TRACK_B_MODE
        tr["modeLabel"] = TRACK_B_MODE
        tr["modeNote"] = TRACK_B_MODE_NOTE
        tr["historyNote"] = TRACK_B_HISTORY_NOTE
        tr["signalName"] = TRACK_B_SIGNAL_NAME
        tr["rule"] = dict(TRACK_B_RULE)
        tr["ruleText"] = TRACK_B_RULE_TEXT
        tr["gate"] = dict(regime)
        tr["selection"] = dict(TRACK_B_SELECTION)
        # 2026-12-25: payload 가 새 기준일 statusLabel 을 넣으면 baseStatusLabel 도 함께 갱신한다.
        # (기존: baseStatusLabel 이 처음 생긴 12/21 값에 고정돼 12/24 화면에도 12/21 라벨이 남던 버그)
        cur_label = tr.get("statusLabel")
        if isinstance(cur_label, str) and cur_label.strip() and not cur_label.startswith("관망"):
            if cur_label != tr.get("baseStatusLabel"):
                tr["baseStatusLabel"] = cur_label
        elif "baseStatusLabel" not in tr and cur_label:
            tr["baseStatusLabel"] = cur_label
        tr["entryBlocked"] = bool(blocked)
        # 2026-12-25: 게이트 상회를 '진입 허용'으로만 표기하면 [매수 금지] 배너와 충돌해 오해를 준다 —
        # 게이트 객체(gate.status)는 기존 로직·테스트 호환을 위해 그대로 두고 entryStatus 표기만 명확화한다.
        tr["entryStatus"] = (str(regime.get("status") or "관망(신규 진입 보류)") if blocked
                             else "국면 게이트 상회 · 검증 전용(매수 금지)")
        tr["picksExposed"] = not blocked
        if blocked:
            tr["status"] = "관망(신규 진입 보류)"
            tr["statusLabel"] = "관망(신규 진입 보류) · 신규 진입 TOP 5 비노출(모의 관찰 기록은 보관)"
        else:
            tr["status"] = "active"
            if tr.get("baseStatusLabel"):
                tr["statusLabel"] = tr["baseStatusLabel"]
        for p in tr.get("picks") or []:
            if not isinstance(p, dict):
                continue
            if blocked:
                p["marketGateBlocked"] = True
                p["marketGateReason"] = tr["entryStatus"]
            else:
                p.pop("marketGateBlocked", None)
                p.pop("marketGateReason", None)
    apply_verification(data)
    return regime


# ---------------------------------------------------------------- attach
def _rule_vals(track_obj, track):
    rule = (track_obj or {}).get("rule") or {}
    stop = rule.get("stop") if isinstance(rule.get("stop"), (int, float)) else STOP_DAYS[track][0]
    hold = rule.get("hold") if isinstance(rule.get("hold"), (int, float)) else STOP_DAYS[track][1]
    return float(stop), int(hold)


def attach(data, base_date=None, verbose=True, today=None):
    """data(dict) 의 picks[].profitStatus/…/winRate1y/trackBSignal/eligibility, market.breadth·kospiRegime,
    tracks.B.mode·gate·rule·selection 을 계산해 덮어씁니다. today(YYYY-MM-DD)는 경과 일수 계산 기준일."""
    if not isinstance(data, dict):
        return {}
    base_date = base_date or (data.get("meta") or {}).get("baseDate")
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    cache = _load_fin_cache()
    state = dict(ok=0, fails=0, verbose=verbose)
    stats = dict(fin=0, pullback=0, win=0, errors=[], warnings=[])

    for track in ("A", "B"):
        tr = (data.get("tracks") or {}).get(track) or {}
        picks = tr.get("picks") or []
        stop, hold = _rule_vals(tr, track)
        for pick in picks:
            code = str(pick.get("code") or "").strip()
            close = pick.get("close")
            if not code or not close:
                continue
            try:
                close = int(round(float(close)))
            except Exception:
                continue

            # 1) 재무 배지 — 조회 실패면 '확인 불가'(직전 캐시를 현재값처럼 쓰지 않음 · as-of · 경과 일수 분리)
            status, note, detail = profit(code, cache, state, today=today)
            if status:
                pick["profitStatus"] = status
                if note:
                    pick["profitNote"] = note
                pick["profitDetail"] = detail
                pick["profitStale"] = bool((detail or {}).get("stale"))
                pick["profitAsOf"] = (detail or {}).get("asOf")
                sd = (detail or {}).get("staleDays")
                if pick["profitStale"] and sd is not None:
                    pick["profitStaleDays"] = int(sd)   # 조회일 기준 경과 일수(정수) — 확인 불가는 유지
                else:
                    pick.pop("profitStaleDays", None)
                if status == "확인 불가" or pick["profitStale"]:
                    stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                            "error": "재무 조회 실패 — 확인 불가(직전 값 대체 안 함)"})
                else:
                    stats["fin"] += 1
            else:
                pick["profitStatus"] = "확인 불가"
                pick["profitStale"] = True
                pick["profitNote"] = "재무 실적 없음 — 확인 불가"
                pick.pop("profitStaleDays", None)
                stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                        "error": "재무 조회 실패 — 확인 불가"})

            # 2) 진입 구간 · 2단 익절 · 반익절 후 잔여 본절 · 2회 분할 진입
            h = series_for(code, base_date, close)
            if h is None:
                stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                        "error": "일봉 캐시 없음 — 눌림 구간은 종가 기준·승률 직전 값 유지"})
            elif h.get("valid") is False:
                # 무결성 오류(음수/0 가격 · picks.close ↔ 15:30 확정종가 불일치 · 보충 실패) → 계산 중단(확인 불가)
                issues = list(h.get("issues") or []) or ["일봉 무결성 오류"]
                stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                        "error": "일봉 무결성 오류 — 확인 불가(" + "; ".join(issues[:2]) + ")"})
                pick["dataIntegrity"] = {"status": "확인 불가", "issues": issues,
                                         "closeMismatch": h.get("closeMismatch"),
                                         "source": "hist 무결성 / 15:30 확정종가 교차검증"}
                if track == "B":
                    pick["trackBSignal"] = signal_tags(h)   # status '확인 불가' 마커
                h = None
            else:
                issues = list(h.get("issues") or [])
                if issues:
                    stats["warnings"].append(f"{track} {pick.get('name') or code}({code}) 일봉 무결성: "
                                              + "; ".join(issues[:2]))
                if h.get("suspectLast") or h.get("repaired") or h.get("provisional"):
                    pick["dataIntegrity"] = {
                        "status": "주의", "issues": issues, "suspectLast": bool(h.get("suspectLast")),
                        "suspectReason": h.get("suspectReason"),
                        "provisional": list(h.get("provisional") or []), "repaired": bool(h.get("repaired")),
                        "rule": "hist 무결성 검증 — 잠정치 봉 격리·의심 경고 · 중복/역순 정리"}
                else:
                    pick["dataIntegrity"] = {"status": "정상", "issues": [],
                                             "rule": "hist 무결성 검증 — 확정봉·15:30 종가 확인"}
                pick["dataIntegrity"]["lastBarSource"] = h.get("lastBarSource")
                if h.get("suspectSuppressed"):
                    # 15:30 분봉 정규장 확정으로 검증된 봉 — 잠정치 의심 경고를 억제하고 근거만 남긴다
                    pick["dataIntegrity"]["suppressedNote"] = h.get("suspectSuppressed")
            pb = pullback(close, pick.get("change"), track, h)
            pick["pullbackEntry"] = pb
            stats["pullback"] += 1

            basis = pb["basis"]
            tp1_price = int(round(basis * (1 + TP1_PCT / 100.0)))
            be_price = int(round(basis * (1 - BREAKEVEN_BUFFER_PCT / 100.0)))
            pick["firstTakeProfit"] = dict(
                price=tp1_price, pct=TP1_PCT, basis=basis, weight="절반",
                note=(f"매수 계획가 {basis:,}원 × 1.05 — 도달 시 절반 익절 · 잔여 절반 손절선은 본절 "
                      f"{BREAKEVEN_BUFFER_PCT:+.0f}% 선({be_price:,}원) 상향(종가 기준)"),
                remainingStop=dict(mode="breakeven_close", exitBasis=BREAKEVEN_EXIT_BASIS,
                                   bufferPct=BREAKEVEN_BUFFER_PCT, price=be_price,
                                   options=list(BREAKEVEN_BUFFER_OPTIONS),
                                   note=(f"1차 +{TP1_PCT:.0f}% 절반 익절 후 잔여 절반은 종가가 본절 "
                                         f"{BREAKEVEN_BUFFER_PCT:+.0f}% 아래로 내려가면 그 종가에 청산 "
                                         f"(장중 터치 아님 · 기존 -{stop:.0f}% 유지보다 실측 우위)")))
            target = pick.get("target")
            second = int(round(float(target))) if target else int(round(close * 1.10))
            pick["secondTakeProfit"] = dict(price=second, pct=10.0, basis=int(round(close)),
                                            note="기존 목표가(+10%) 유지 · 1차 익절 후 잔여 절반의 목표")
            pick["stagedEntry"] = dict(
                legs=[{"step": "1차", "weight": "50%", "when": "시초가 진입(진입 금지선 미만)"},
                      {"step": "2차", "weight": "50%",
                       "when": "-3~4% 눌림 또는 주요 지지 확인 시(손절선 이탈 시 2차 진입 금지 · 갭상승 추격 물타기 금지)"}],
                secondZoneLow=int(round(basis * 0.96)), secondZoneHigh=int(round(basis * 0.97)),
                forbidIf="종가가 손절선(-{:.0f}%) 아래로 이탈하면 2차 진입 금지".format(stop),
                rule="2회 분할 매수 50%+50% · 2차 진입 조건 -3~4% 눌림 지지 · 손절선 이탈 시 금지")
            if track == "B" and h is not None:
                pick["trackBSignal"] = signal_tags(h)

            # 3) 최근 1년 승률 (1차 +5% 절반 익절 + 잔여 본절 종가 · 왕복비용 COST 차감)
            if h:
                wr = winrate(h, stop, hold, base_date)
                if wr and wr.get("status") == "ok":
                    pick["winRate1y"] = wr
                    stats["win"] += 1
                elif wr and wr.get("status") == "데이터 부족" and not pick.get("winRate1y"):
                    pick["winRate1y"] = wr
            if verbose:
                ts = pick.get("trackBSignal") or {}
                print(f"  · {track} {pick.get('name') or code}({code}) "
                      f"{pick.get('profitStatus', '미확인')} | {pb['mode']} "
                      f"{pb.get('zoneLow') or pb.get('chaseCap')} | 1차 {pick['firstTakeProfit']['price']:,} "
                      f"| 승률 {(pick.get('winRate1y') or {}).get('winRate', '-')}"
                      + (f" | 신호 경과 {ts.get('elapsedDays')}일·{ts.get('rsiGrade')}" if ts else ""))

    _save_fin_cache(cache)

    # 4) 제외 분류(eligibility) — 분류 미수신·만료(7일 초과)면 통과 금지(확인 불가) · 제외는 후보에서 제거
    try:
        import eligibility
        stats["eligibility"] = eligibility.attach_eligibility(data, verbose=verbose, today=today)
        if stats["eligibility"].get("removed"):
            stats["warnings"].append(f"제외 분류로 후보 {stats['eligibility']['removed']}종목 제거 — TOP 5에서 제외(선별 단계 필터)")
        if stats["eligibility"].get("entryBlocked"):
            stats["warnings"].append(f"제외 분류 확인 불가 {stats['eligibility']['entryBlocked']}종목 — "
                                      "entryBlocked(진입 차단·후보 통과 금지)")
    except Exception as e:
        stats["errors"].append({"error": f"제외 분류 판정 실패: {type(e).__name__}: {e}"})
        if verbose:
            print(f"  ! 제외 분류 판정 실패: {type(e).__name__}: {e}")

    try:
        b = breadth(base_date)
        if b:
            data.setdefault("market", {})["breadth"] = b
            stats["breadth"] = b
            if verbose:
                print(f"  · 시장 폭 {b['label']} — 20일선 {b['short']}% · 60일선 {b['mid']}% · "
                      f"200일선 {b['long']}% ({b['universe']}종목, {b['asOf']})")
    except Exception as e:
        if verbose:
            print(f"  ! 시장 폭 계산 실패: {type(e).__name__}: {e}")
    # 5) Track B 구조 — C + KOSPI 20일선 상회 필터 (관찰 트랙 · EXP-001 기각 · 매수 금지) · 시장 국면 게이트
    try:
        regime = apply_track_b_profile(data)
        stats["kospiRegime"] = regime
        if _gate_blocked(regime):
            stats["warnings"].append(f"시장 국면 게이트 {regime.get('status')} — Track B 신규 진입 TOP 5 비노출(모의 관찰 기록은 보관)")
        if verbose:
            print(f"  · KOSPI 국면 {regime.get('label')} — {regime.get('status')} "
                  f"(종가 {regime.get('close')} / 20SMA {regime.get('sma20')} · {regime.get('asOf')})")
    except Exception as e:
        stats["errors"].append({"error": f"KOSPI 국면 게이트 실패: {type(e).__name__}: {e}"})
        if verbose:
            print(f"  ! KOSPI 국면 게이트 실패: {type(e).__name__}: {e}")
    return stats


# ---------------------------------------------------------------- CLI
def load_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i, j = src.index("{"), src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def main():
    ap = argparse.ArgumentParser(description="v4 지표(재무·눌림·익절·승률·시장폭) 계산")
    ap.add_argument("--data", help="data.js 경로")
    ap.add_argument("--payload", help="payload.json 경로")
    ap.add_argument("--write", action="store_true", help="계산 결과를 파일에 기록")
    ap.add_argument("--base", help="기준일 YYYY-MM-DD (기본 meta.baseDate)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    if not a.data and not a.payload:
        ap.error("--data data.js 또는 --payload payload.json 을 지정하세요")

    if a.data:
        header, data = load_data(a.data)
        base = a.base or (data.get("meta") or {}).get("baseDate")
        attach(data, base, verbose=not a.quiet)
        if a.write:
            with open(a.data, "w", encoding="utf-8") as f:
                f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
            print(f"  → {a.data} 기록 완료")
    else:
        with open(a.payload, encoding="utf-8") as f:
            data = json.load(f)
        base = a.base or (data.get("meta") or {}).get("baseDate")
        attach(data, base, verbose=not a.quiet)
        if a.write:
            with open(a.payload, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"  → {a.payload} 기록 완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
