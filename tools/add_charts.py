#!/usr/bin/env python3
"""picks[].chart(최근 60거래일 일봉) 채우기·검증기.

사용법
  python3 tmp/stock-deploy/tools/add_charts.py tmp/stock-deploy/payload.json          # 확인만
  python3 tmp/stock-deploy/tools/add_charts.py tmp/stock-deploy/payload.json --write  # payload 파일에 기록
  python3 tmp/stock-deploy/tools/add_charts.py --data tmp/stock-deploy/data.js --write # data.js 직접
  옵션: --force(마지막 종가가 picks.close 와 달라도 기록)  --days 60  --no-naver

동작
  tracks.A/B 의 각 pick 에 대해
   1) work/quant/data/hist/{코드}.csv.gz 캐시(마지막 60행)를 먼저 씁니다.
   2) 캐시가 없거나 마지막 종가가 pick.close 와 다르면 네이버 금융 일봉(fchart → siseJson)을 조회합니다.
      · 2026-12-25 전환: 일봉 종가는 시간외 단일가 포함이라 최근 봉(약 6거래일)은
        네이버 분봉 15:30 정규장 OHLCV(tools/minute_regular.py)로 덮어 씁니다.
   3) 마지막 봉 종가가 pick.close 와 같을 때만 기록합니다(다르면 `--force` 없이는 건드리지 않음).
  성공하면 종목별 '봉 수 · 기간 · 마지막 종가' 를 출력합니다.

캐시 형식: `YYYYMMDD|시가|고가|저가|종가|거래량` (쉼표 구분도 허용)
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
REPO = os.path.dirname(TOOLS)                       # tmp/stock-deploy
WS = os.path.dirname(os.path.dirname(REPO))         # workspace root
HIST = os.path.join(WS, "work", "quant", "data", "hist")
HEADER_END = " * ============================================================ */\n"
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Mobile Safari/537.36"


def _int(x):
    try:
        return int(round(float(str(x).replace(",", "").strip())))
    except Exception:
        return None


def _date(s):
    s = str(s).strip()
    m = re.fullmatch(r"(\d{4})[-./]?(\d{2})[-./]?(\d{2})", s)
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def cached_chart(code, days=60):
    """work/quant/data/hist/{code}.csv.gz → [[날짜, 시, 고, 저, 종, 거래량], ...]"""
    p = os.path.join(HIST, f"{code}.csv.gz")
    if not os.path.exists(p):
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8-sig") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
        out = []
        for ln in lines[-days:]:
            c = ln.split("|") if "|" in ln else ln.split(",")
            if len(c) < 6:
                continue
            d = _date(c[0])
            o, h, l, cl, v = (_int(c[i]) for i in range(1, 6))
            if not d or None in (o, h, l, cl, v):
                continue
            out.append([d, o, h, l, cl, v])
        return out or None
    except Exception:
        return None


def _naver_daily_chart(code, days=60):
    """네이버 금융 일봉 원본. fchart(1차) → siseJson(2차). 실패하면 None.

    주의: 일봉 종가·고가·저가·거래량은 당일 시간외 단일가(15:40~)를 포함한다.
    정규장 확정 OHLCV 가 필요한 곳은 `naver_chart()` 를 쓴다.
    """
    # 1) fchart.stock.naver.com — 최근 일봉을 오래된 → 최신 순으로 돌려줍니다.
    try:
        url = ("https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day"
               "&count=%d&requestType=0" % (code, days + 5))
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("euc-kr", "ignore")
        out = []
        for m in re.finditer(r'<item data="([^"]+)"', raw):
            c = m.group(1).split("|")
            if len(c) < 6:
                continue
            d = _date(c[0])
            o, h, l, cl, v = (_int(c[i]) for i in range(1, 6))
            if not d or None in (o, h, l, cl, v):
                continue
            out.append([d, o, h, l, cl, v])
        if out:
            out.sort(key=lambda r: r[0])
            return out[-days:]
    except Exception:
        pass

    # 2) api.finance.naver.com/siseJson.naver — 달력일 범위로 조회
    try:
        end = datetime.now(KST)
        start = end - timedelta(days=days * 2 + 15)
        url = ("https://api.finance.naver.com/siseJson.naver?symbol=%s&requestType=1"
               "&startTime=%s&endTime=%s&timeframe=day"
               % (code, start.strftime("%Y%m%d"), end.strftime("%Y%m%d")))
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", "ignore")
        body = raw[raw.index("["):]
        rows = json.loads(body.replace("'", '"'))
        out = []
        for row in rows[1:]:
            d = _date(row[0])
            o, h, l, cl, v = (_int(row[i]) for i in range(1, 6))
            if not d or None in (o, h, l, cl, v):
                continue
            out.append([d, o, h, l, cl, v])
        return out[-days:] if out else None
    except Exception:
        return None


def naver_chart(code, days=60):
    """네이버 일봉(60일) + 최근 봉 분봉 15:30 정규장 OHLCV 보정 (2026-12-25 전환).

    · 일봉의 시가는 정규장 시가와 같으므로 시가는 일봉 값, 고가·저가·종가·거래량은
      분봉 09:00~15:30 의 최고·최저·15:30 가격·15:30 누적거래량으로 덮는다(분봉이 있는 날만).
    · 분봉 조회 실패 시 일봉 그대로 돌려준다 — 그러면 마지막 종가가 정규장 pick.close 와 달라져
      chart_for 가 '종가 불일치'로 기록을 보류한다(조용히 시간외 종가 차트를 쓰지 않음).
    """
    out = _naver_daily_chart(code, days)
    if not out:
        return None
    try:
        import minute_regular as MR
        bars, _status = MR.refresh_bars(code)
        if bars:
            out = MR.apply_bars_to_chart(out, bars)
    except Exception:
        pass
    return out


def chart_for(code, close, days=60, no_naver=False):
    """캐시 → (필요 시) 네이버. (chart, source) 또는 (None, 사유)"""
    cached = cached_chart(code, days)
    if cached and close is not None and cached[-1][4] == int(close):
        return cached, "cache"
    if no_naver:
        if cached:
            return cached, "cache(종가 불일치)"
        return None, "캐시 없음(네이버 조회 꺼짐)"
    fresh = naver_chart(code, days)
    if fresh:
        if close is None or fresh[-1][4] == int(close):
            return fresh, "naver"
        if cached:
            return cached, "cache(종가 불일치)"
        return fresh, "naver(종가 불일치)"
    if cached:
        return cached, "cache(종가 불일치)"
    return None, "조회 실패"


def load_payload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i = src.index("{")
    j = src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def dump_payload(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def dump_data(path, header, obj):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(obj, ensure_ascii=False, indent=2) + ";\n")


def fill(obj, write=False, force=False, days=60, no_naver=False, errors=None):
    """payload/data.js 객체의 모든 pick 에 chart 를 채웁니다. 채운 개수를 돌려줍니다.

    errors(list) 를 주면 종목별 미해결 사유를 {"code","name","error"} 로 모아 줍니다.
    미해결 종목은 삭제하지 않고 직전 chart(있으면)를 그대로 둡니다.
    """
    changed = failed = 0
    for key in ("A", "B"):
        tr = (obj.get("tracks") or {}).get(key) or {}
        for pick in tr.get("picks") or []:
            code = str(pick.get("code") or "").strip()
            if not code:
                continue
            close = _int(pick.get("close")) if pick.get("close") is not None else None
            chart, source = chart_for(code, close, days, no_naver)
            name = pick.get("name") or code
            if not chart:
                print(f"  ! {name}({code}) 차트 없음 — {source}")
                failed += 1
                if errors is not None:
                    errors.append({"code": code, "name": name, "error": f"차트 없음 — {source} · 직전 차트 유지"})
                continue
            last = chart[-1]
            match = close is not None and last[4] == close
            span = f"{chart[0][0]}~{last[0]}"
            if not match:
                print(f"  ! {name}({code}) 마지막 종가 {last[4]:,} ≠ picks.close "
                      f"{close:,} ({source}) — 기록 {'강제' if force else '보류(--force)'}")
                if not force:
                    failed += 1
                    if errors is not None:
                        errors.append({"code": code, "name": name,
                                       "error": f"마지막 종가 불일치({source}) — 직전 차트 유지"})
                    continue
            if pick.get("chart") != chart:
                changed += 1
                if write:
                    pick["chart"] = chart
            print(f"  · {name}({code}) {len(chart)}봉 · {span} · 마지막 {last[4]:,}원 [{source}]")
    return changed, failed


def main():
    ap = argparse.ArgumentParser(description="picks[].chart(최근 60거래일 일봉) 채우기")
    ap.add_argument("path", nargs="?", help="payload.json 경로")
    ap.add_argument("--data", help="data.js 경로(payload 대신)")
    ap.add_argument("--write", action="store_true", help="파일을 실제로 수정")
    ap.add_argument("--force", action="store_true", help="마지막 종가가 close 와 달라도 기록")
    ap.add_argument("--days", type=int, default=60, help="채울 거래일 수(기본 60)")
    ap.add_argument("--no-naver", action="store_true", help="네이버 조회 없이 캐시만 사용")
    a = ap.parse_args()

    if not a.path and not a.data:
        ap.error("payload.json 경로 또는 --data data.js 를 지정하세요")

    if a.data:
        header, obj = load_data(a.data)
        target = a.data
    else:
        obj = load_payload(a.path)
        header = None
        target = a.path

    print(f"[add_charts] {target} · 최근 {a.days}거래일" + ("" if a.write else " (확인만 — --write 없음)"))
    changed, failed = fill(obj, write=a.write, force=a.force, days=a.days, no_naver=a.no_naver)
    if a.write and a.data:
        dump_data(a.data, header, obj)
        print(f"  → {a.data} 기록 완료")
    elif a.write:
        dump_payload(a.path, obj)
        print(f"  → {a.path} 기록 완료")

    label = "기록" if a.write else "기록 예정"
    print(f"[add_charts] {label} {changed}건 · 미해결 {failed}건")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
