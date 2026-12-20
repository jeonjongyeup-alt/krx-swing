#!/usr/bin/env python3
"""v4 지표 자동 계산기 — 재무 배지 · 눌림 진입가 · 2단 익절 · 1년 승률 · 시장 폭.

update_data.py 가 병합 직후 attach(data) 를 호출합니다(payload 에 없어도 됨, 계산값이 우선).
단독 실행으로 확인·기록할 수 있습니다.

  python3 tmp/stock-deploy/tools/v4_metrics.py --data tmp/stock-deploy/data.js          # 확인만
  python3 tmp/stock-deploy/tools/v4_metrics.py --data tmp/stock-deploy/data.js --write  # data.js 갱신
  python3 tmp/stock-deploy/tools/v4_metrics.py --payload tmp/stock-deploy/payload.json --write

계산 규칙(README-DATA.md 10절)
 - profitStatus: 네이버 금융 분기 실적의 확정치(isConsensus=N)만 사용. 영업·순이익 모두 +면 흑자,
   모두 -면 적자, 부호가 갈리면 혼조, 조회 실패면 직전 값 유지(없으면 미확인).
 - pullbackEntry: 당일 등락 +5% 이상 또는 20일선 이격 +8% 이상이면 '눌림 대기'(종가 -5~-8% 구간,
   5·20일선이 구간에 붙어 있으면 구간에 포함), 아니면 '즉시·분할 가능' + 추격 상한(A +3% · B +2%).
 - firstTakeProfit = 매수 계획가(눌림이면 구간 상단) × 1.05, secondTakeProfit = target(+10%).
 - winRate1y: 최근 251거래일 일봉으로 종가 진입·단일 포지션 회전 시뮬레이션(같은 날 목표·손절 동시
   도달 시 손절 우선, 표본 3회 미만이면 '데이터 부족').
 - market.breadth: 일봉 200개 이상 종목의 종가가 20/60/200일 단순이평 위인 비율.
 - 재무 조회 실패는 직전 값을 유지하고, 1년 시뮬레이션 실패는 직전 승률을 유지합니다(계산 실패가
   대시보드 갱신 자체를 막지는 않습니다).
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
FIN_CACHE = os.path.join(TOOLS, ".v4_fin_cache.json")
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Mobile Safari/537.36"
COST = 0.23          # 왕복 거래비용(%)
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


def profit(code, cache, state):
    """(status, note, detail) — 실패하면 (None, None, None) 로 직전 값 유지."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    hit = cache.get(code) or {}
    if hit.get("day") == today and hit.get("status") not in (None, "미확인"):
        return hit.get("status"), hit.get("note"), hit.get("detail")

    if state["fails"] < 3:
        try:
            status, note, detail = _fetch_fin(code)
            state["ok"] += 1
            state["fails"] = 0
            if status:
                cache[code] = dict(day=today, status=status, note=note, detail=detail)
                return status, note, detail
        except Exception as e:
            state["fails"] += 1
            if state["verbose"]:
                print(f"  ! 재무 조회 실패 {code}: {type(e).__name__}")
    if hit.get("status"):
        if state["verbose"]:
            print(f"  · 재무 직전 값 유지 {code} ({hit.get('status')} / {hit.get('note')})")
        return hit.get("status"), hit.get("note"), hit.get("detail")
    return None, None, None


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
    """종가 진입 · 단일 포지션 회전. 같은 날 목표·손절 동시 도달 시 손절 우선."""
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
        t5 = entry * 1.05
        hit5 = False
        j = i + 1
        end = min(N - 1, i + hold)
        done = False
        while j <= end:
            if h["h"][j] >= t5:
                hit5 = True
            if h["l"][j] <= stp:
                rets.append(-stop)
                losssum += -stop
                trades += 1
                holds += j - i
                done = True
                break
            if h["h"][j] >= tgt:
                rets.append(10.0)
                winsum += 10.0
                wins += 1
                trades += 1
                holds += j - i
                done = True
                break
            j += 1
        if not done:
            last = min(N - 1, i + hold)
            r = (h["c"][last] / entry - 1) * 100
            rets.append(r)
            trades += 1
            holds += last - i
            j = last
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
    return dict(status="ok",
                start=h["dates"][start], end=h["dates"][-1], bars=N - start,
                trades=trades, wins=wins, winRate=round(100 * wins / trades, 1),
                hit5Pct=round(100 * hits5 / trades, 1), avgHold=round(holds / trades, 1),
                payoff=round(payoff, 2) if payoff is not None else None,
                ev=round(sum(rets) / trades - COST, 2),
                rule=f"종가 진입 · 목표 +10% / 손절 -{stop}% / 보유 {hold}거래일")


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


# ---------------------------------------------------------------- attach
def _rule_vals(track_obj, track):
    rule = (track_obj or {}).get("rule") or {}
    stop = rule.get("stop") if isinstance(rule.get("stop"), (int, float)) else STOP_DAYS[track][0]
    hold = rule.get("hold") if isinstance(rule.get("hold"), (int, float)) else STOP_DAYS[track][1]
    return float(stop), int(hold)


def attach(data, base_date=None, verbose=True):
    """data(dict) 의 picks[].profitStatus/…/winRate1y 와 market.breadth 를 계산해 덮어씁니다."""
    if not isinstance(data, dict):
        return {}
    base_date = base_date or (data.get("meta") or {}).get("baseDate")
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

            # 1) 재무 배지
            status, note, detail = profit(code, cache, state)
            if status:
                pick["profitStatus"] = status
                if note:
                    pick["profitNote"] = note
                pick["profitDetail"] = detail
                stats["fin"] += 1
            else:
                stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                        "error": "재무 조회 실패 — 직전 배지 유지"})

            # 2) 진입 구간 · 2단 익절
            h = series_for(code, base_date, close)
            if h is None:
                stats["errors"].append({"code": code, "name": pick.get("name") or code,
                                        "error": "일봉 캐시 없음 — 눌림 구간은 종가 기준·승률 직전 값 유지"})
            pb = pullback(close, pick.get("change"), track, h)
            pick["pullbackEntry"] = pb
            stats["pullback"] += 1

            basis = pb["basis"]
            pick["firstTakeProfit"] = dict(price=int(round(basis * 1.05)), pct=5.0, basis=basis,
                                           weight="절반",
                                           note=f"매수 계획가 {basis:,}원 × 1.05 — 도달 시 절반 익절")
            target = pick.get("target")
            second = int(round(float(target))) if target else int(round(close * 1.10))
            pick["secondTakeProfit"] = dict(price=second, pct=10.0, basis=int(round(close)),
                                            note="기존 목표가(+10%) 유지")

            # 3) 최근 1년 승률
            if h:
                wr = winrate(h, stop, hold, base_date)
                if wr and wr.get("status") == "ok":
                    pick["winRate1y"] = wr
                    stats["win"] += 1
                elif wr and wr.get("status") == "데이터 부족" and not pick.get("winRate1y"):
                    pick["winRate1y"] = wr
            if verbose:
                print(f"  · {track} {pick.get('name') or code}({code}) "
                      f"{pick.get('profitStatus', '미확인')} | {pb['mode']} "
                      f"{pb.get('zoneLow') or pb.get('chaseCap')} | 1차 {pick['firstTakeProfit']['price']:,} "
                      f"| 승률 {(pick.get('winRate1y') or {}).get('winRate', '-')}")

    _save_fin_cache(cache)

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
