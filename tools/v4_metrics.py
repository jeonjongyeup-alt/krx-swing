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

_hist_memo = {}


# ---------------------------------------------------------------- 일봉 캐시
def hist(code):
    """work/quant/data/hist/{code}.csv.gz → dict(dates, o, h, l, c, v) 또는 None."""
    if code in _hist_memo:
        return _hist_memo[code]
    p = os.path.join(HIST_DIR, f"{code}.csv.gz")
    out = None
    if os.path.exists(p):
        try:
            dates, o, h, l, c, v = [], [], [], [], [], []
            with gzip.open(p, "rt", encoding="utf-8-sig") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    col = ln.split("|") if "|" in ln else ln.split(",")
                    if len(col) < 6:
                        continue
                    d = str(col[0]).strip()
                    if not re.fullmatch(r"\d{8}", d):
                        continue
                    try:
                        dates.append(f"{d[:4]}-{d[4:6]}-{d[6:]}")
                        o.append(float(col[1]))
                        h.append(float(col[2]))
                        l.append(float(col[3]))
                        c.append(float(col[4]))
                        v.append(float(col[5]))
                    except ValueError:
                        continue
            if c:
                out = dict(dates=dates, o=o, h=h, l=l, c=c, v=v)
        except Exception:
            out = None
    _hist_memo[code] = out
    return out


def hist_until(code, base_date):
    """base_date(YYYY-MM-DD) 이하 봉만 잘라서 돌려줍니다."""
    h = hist(code)
    if not h:
        return None
    if not base_date:
        return h
    keep = [i for i, d in enumerate(h["dates"]) if d <= base_date]
    if not keep:
        return None
    k = keep[-1] + 1
    return {key: h[key][:k] for key in ("dates", "o", "h", "l", "c", "v")}


def sma(vals, n):
    vals = vals[-n:]
    return sum(vals) / len(vals) if vals else None


def series_for(code, base_date, close):
    """지표 계산용 일봉. 캐시 마지막 종가가 pick.close 와 다르면 네이버로 보충을 시도합니다."""
    h = hist_until(code, base_date)
    if not h:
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
                h = dict(dates=[r[0] for r in fresh], o=[r[1] for r in fresh], h=[r[2] for r in fresh],
                         l=[r[3] for r in fresh], c=[r[4] for r in fresh], v=[r[5] for r in fresh])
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
    이탈 시 청산. 같은 날 목표·손절 동시 도달 시 손절 우선. 비용은 왕복 COST(%) 차감."""
    if not h or len(h["c"]) < 30:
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
                      f"· 목표 +10% / 손절 -{stop}% / 보유 {hold}거래일 · 왕복비용 {COST:.2f}% 차감"))


# ---------------------------------------------------------------- 시장 폭
def breadth(base_date=None):
    codes = sorted(x[:-7] for x in os.listdir(HIST_DIR) if x.endswith(".csv.gz")) if os.path.isdir(HIST_DIR) else []
    a20 = a60 = a200 = n = 0
    last_dates = {}
    for code in codes:
        h = hist(code)
        if not h or len(h["c"]) < 200:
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
    """Track B 신호 태그 — `C + KOSPI 20일선 상회 필터 (모의 관찰)`.

    필수: 최근 20거래일 내 매집봉(경과일 1~10/11~20일) + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑.
    RSI(14)는 제외 조건에서 빼고 **가점/참고 태그**(<30 가점 · 30~35 참고)로만 기록합니다.
    """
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
    return dict(elapsedDays=elapsed, elapsedBand=band,
                accumBarsLast20=[h["dates"][t] for t in acc_days],
                rsi14=(round(rsi, 1) if rsi is not None else None), rsiGrade=rsi_grade,
                rsiRole=rsi_role, rsiBonus=rsi_bonus,
                cmf20=(round(cmf, 3) if cmf is not None else None), cmfPositive=bool(cmf is not None and cmf > 0),
                atr14Pct=(round(atrp, 2) if atrp is not None else None),
                tv20Eok=tv_eok, tv20Band=tv_band, passed=passed, failed=failed,
                rule=("Track B = C(매집봉 20일 이력 · CMF(20)>0 · ATR(14)≤5% · 거래대금 100억↑) + KOSPI 20일선 상회 필터 · "
                      "매집봉=거래량 20일 평균 2.0배↑·양봉·종가 상위 30% 이내 · 경과일 1~10/11~20 · "
                      "RSI(14)는 가점/참고 태그(<30 가점 · 30~35 참고 · 제외 조건 아님) · "
                      "거래대금 100억 미만 제외·100~500억 우선·500억 초과 허용(구간 태그 분리)"))


# ---------------------------------------------------------------- 시장 국면 게이트 (KOSPI 20일선)
TRACK_B_MODE = "모의 관찰"
TRACK_B_SIGNAL_NAME = "C + KOSPI 20일선 상회 필터 (모의 관찰)"
TRACK_B_RULE = {
    "target": 10, "stop": 7, "hold": 15, "gapBan": 2, "gapPartial": None,
    "atrFilter": 5,
    "valueFilter": "100억↑ (100~500억 우선 · 500억 초과 허용 · 구간 태그 분리)",
    "signal": ("매집봉(최근 20거래일 · 거래량 2.0배↑ · 양봉 · 종가 상위 30%) + CMF(20)>0 + ATR(14)≤5% "
               "+ 20일 평균 거래대금 100억↑"),
    "rsi": "가점·참고 태그 (RSI(14)<30 가점 · 30~35 참고 · 필수/제외 조건 아님)",
    "gate": "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 신규 진입 · 하회 시 관망(신규 진입 보류)",
}
TRACK_B_RULE_TEXT = (
    "Track B = C + KOSPI 20일선 상회 필터 (모의 관찰) / 목표 +10%(1차 +5% 절반 익절 → 잔여 본절 종가) / "
    "손절 -7% / 보유 15거래일 / 시초가 +2%↑ 전면 진입 금지 / "
    "필수: 매집봉(최근 20거래일 · 거래량 2.0배↑ · 양봉 · 종가 상위 30%) + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑ / "
    "RSI(14)<30·30~35는 가점·참고 태그(제외 조건 아님) / "
    "KOSPI 종가 > 20SMA일 때만 신규 진입, 하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지) / "
    "TOP 5는 4축 점수 → 20일 평균 거래대금 → 종목코드 순으로 선별")
TRACK_B_MODE_NOTE = (
    "C(매집봉+CMF>0 · 20일 거래대금 100억↑ · ATR(14)≤5%)에 KOSPI 20일선 상회 필터를 붙인 새 기준을 "
    "모의 관찰로 기록합니다 · 2027-01-04(월) 10:00 개장(1시간 연기) 재개 후 적용 · "
    "현재 TOP 픽은 2026-12-07 기존 기준 스냅샷 · 자동 주문 없음")
TRACK_B_HISTORY_NOTE = (
    "정직한 이력: C·100억↑·ATR≤5%는 2년(2024-11~2026-11) n=9,618 · 승률 59.1% · 평균 +0.44% · PF 1.170"
    "(왕복 0.30% 차감)이지만 2025 PF 1.319 → 2026 0.995 → 2026-07~11 PF 0.342로 약세 구간이 무너졌습니다. "
    "같은 C 조합의 국면 분리: KOSPI 20일선 상회 PF 1.243 vs 하회 0.882 — 상회에서만 진입하는 국면 필터를 붙여 모의 관찰합니다.")
TRACK_B_SELECTION = {
    "topN": 5,
    "sort": "4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑",
    "sortKeys": ["score.total", "value20", "code"],
    "note": ("하루 중앙값 18건(최대 81건) 규모의 점수 풀에서 동점·정렬 규칙(4축 점수 → 20일 평균 거래대금 → 종목코드)에 따른 "
             "TOP 5 선별 · 500억 초과는 허용하되 구간 태그로 분리 집계"),
}

KOSPI_GATE_RULE = ("KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · "
                   "하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지)")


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
                     + ("Track B 신규 진입 허용(모의 관찰 기록)" if above
                        else "관망(신규 진입 보류) · 모의 관찰 기록은 유지")))
    return out


def apply_track_b_profile(data, regime=None):
    """Track B 를 `C + KOSPI 20일선 상회 필터 (모의 관찰)` 구조로 갱신하고 국면 게이트를 채웁니다."""
    if not isinstance(data, dict):
        return None
    base_date = (data.get("meta") or {}).get("baseDate")
    regime = regime or kospi_regime(base_date)
    data.setdefault("market", {})["kospiRegime"] = dict(regime)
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
    stats = dict(fin=0, pullback=0, win=0, errors=[])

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
            if track == "B":
                pick["trackBSignal"] = signal_tags(h) if h else None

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

    # 4) 제외 분류(eligibility) — 분류 미수신이면 통과 금지(확인 불가)
    try:
        import eligibility
        stats["eligibility"] = eligibility.attach_eligibility(data, verbose=verbose)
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
    # 5) Track B 구조 — C + KOSPI 20일선 상회 필터 (모의 관찰) · 시장 국면 게이트
    try:
        regime = apply_track_b_profile(data)
        stats["kospiRegime"] = regime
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
