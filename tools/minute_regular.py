#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""네이버 분봉 1분 → KRX 15:30 정규장 OHLCV 수집·적용기 (2026-12-25 전환).

배경 (2026-12-24 저녁 실측)
  - 네이버 금융 일봉(fchart `timeframe=day` / api.finance.naver.com `siseJson.naver`)의 **시가만**
    KRX 09:00 정규장 시가와 같고, **종가·고가·저가·거래량은 당일 시간외 단일가(15:40~) 체결을 포함**한다.
    (예: 2026-12-23 삼성전자 정규장 확정종가 180,800 vs 네이버 일봉 종가 182,300)
  - 정규장 확정 종가는 네이버 분봉(1분)의 15:30 가격이다. 이 모듈은 hist 캐시 봉을 아래처럼 만든다.
      · 시가   = 네이버 일봉 시가 (= 정규장 시가 — 출처: 일봉의 시가 필드만 사용)
      · 고가/저가 = 분봉 09:00~15:30 최고/최저 (정규장 시가 포함)
      · 종가   = 분봉 15:30 가격
      · 거래량 = 분봉 15:30 누적거래량 (정규장)
  - 분봉 보관 기간은 롤링 약 6거래일 고정이다(count 파라미터와 무관). 그 밖의 과거 봉은 손대지 않는다.

안전장치 (조용한 시간외 값 혼입 금지)
  - 분봉 응답에 그 날 15:30 봉이 없으면(미수신·중간에 끊김) 그 날 봉을 덮어쓰지 않는다 → `minute_incomplete`.
  - 분봉 조회가 실패했고 그 날 봉이 이전에 분봉으로 검증된 적이 없으면, 일봉(시간외 포함) 값이 그대로 남는다.
    → `daily_afterhours_fallback` 태그를 hist_source.json 에 남기고 호출자가 경고하게 한다.
  - 이미 분봉으로 검증된 봉(`minute_1530`)은 재조회가 실패해도 태그·값을 유지한다.
  - 일봉 시가가 없어 분봉 첫 체결가로 시가를 채운 봉은 `minute_open_first` 로 태그하고 경고 대상에 넣는다.
  - 분봉 보관 기간 이전 봉은 `prior_unconverted`(한계 표기) — 네이버 일봉 그대로.

캐시
  - work/quant/data/minute_regular/{code}.json  : {YYYYMMDD: [first, high, low, last, vol, last_hm(, nBars)]}
  - work/quant/data/hist_source.json            : 날짜별 태그 예외 목록(fallback/incomplete/openFirst/missing)
"""
import gzip
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)                      # tmp/stock-deploy
WS = os.path.dirname(os.path.dirname(REPO))        # workspace root
QDATA = os.path.join(WS, "work", "quant", "data")
HIST_DIR = os.path.join(QDATA, "hist")
MIN_DIR = os.path.join(QDATA, "minute_regular")
SRC_PATH = os.path.join(QDATA, "hist_source.json")

UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126 Mobile Safari/537.36")
MINUTE_URL = ("https://fchart.stock.naver.com/sise.nhn?symbol={code}"
              "&timeframe=minute&count=600&requestType=0")
REG_START = "0900"
REG_END = "1530"
MINUTE_START_PREFIX = "0900"   # 분봉 정규장 시작(HHMM)
MINUTE_END_PREFIX = "1530"     # 분봉 정규장 종료(HHMM)

# ---- 봉 출처 태그 -------------------------------------------------------------
TAG_MINUTE = "minute_1530"                 # 분봉 15:30 정규장 확정 OHLCV (정상)
TAG_OPEN_FIRST = "minute_open_first"       # 일봉 시가 없음 → 분봉 첫 체결가로 시가 대체 (경고 대상)
TAG_FALLBACK = "daily_afterhours_fallback"  # 분봉 미수신 → 일봉(시간외 포함) 값 그대로 (경고 대상)
TAG_INCOMPLETE = "minute_incomplete"       # 분봉은 있으나 15:30 봉이 없어 덮지 않음 (경고 대상)
TAG_PRIOR = "prior_unconverted"            # 분봉 보관 기간 이전 — 일봉 그대로 (한계 표기)
TAG_MISSING = "missing"                    # 그 날 봉 자체가 없음
TAG_UNKNOWN = "unknown"
WARN_TAGS = (TAG_FALLBACK, TAG_INCOMPLETE, TAG_OPEN_FIRST)
TAG_NOTES = {
    TAG_MINUTE: "네이버 분봉 15:30 정규장 확정 OHLCV",
    TAG_OPEN_FIRST: "일봉 시가 없음 — 분봉 첫 체결가로 시가 대체(정규장 시가와 다를 수 있음)",
    TAG_FALLBACK: "분봉 미수신 — 네이버 일봉(시간외 단일가 포함) 값 그대로, 정규장 확정종가 아님",
    TAG_INCOMPLETE: "분봉 응답에 15:30 봉이 없어 덮어쓰지 않음 — 기존 값 유지",
    TAG_PRIOR: "분봉 보관 기간(약 6거래일) 이전 — 네이버 일봉 그대로(시간외 단일가 포함, 한계)",
    TAG_MISSING: "그 날 봉 없음",
    TAG_UNKNOWN: "출처 태그 이력 없음",
}
PRICE_RULE = ("확정 종가 = 네이버 분봉 1분 15:30 정규장 가격 · 고가/저가 = 분봉 09:00~15:30 최고/최저"
              "(정규장 시가 포함) · 시가 = 네이버 일봉 시가(정규장 시가) · 거래량 = 분봉 15:30 누적거래량(정규장)"
              " — 시간외 단일가(15:40~)·일봉 종가 혼입 금지")
LIMIT_NOTE = ("네이버 분봉 보관 기간(약 6거래일 롤링) 이전 봉은 네이버 일봉 그대로"
              "(시간외 단일가 포함) — 장기 이평·지표에 소폭 혼입 잔존")
SOURCE_RULE = ("minute_1530(정상) | daily_afterhours_fallback(분봉 미수신 → 일봉 시간외 값 폴백) | "
               "minute_incomplete(15:30 봉 없음 → 덮지 않음) | minute_open_first(일봉 시가 없어 분봉 첫가로 대체) | "
               "prior_unconverted(분봉 보관 기간 이전)")
SOURCE_SCHEMA_VERSION = 1


# ------------------------------------------------------------------ 날짜 helpers
def ymd(s):
    """'YYYYMMDD' / 'YYYY-MM-DD' → 'YYYYMMDD' (형식 오류면 '')."""
    s = str(s or "").strip()
    if re.fullmatch(r"\d{8}", s):
        return s
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    return f"{m.group(1)}{m.group(2)}{m.group(3)}" if m else ""


def iso(ymd_str):
    s = ymd(ymd_str)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s else None


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


# ------------------------------------------------------------------ 분봉 파싱
def parse_minute_items(items):
    """네이버 분봉 item 목록 → 정규장(09:00~15:30) 일별 OHLCV.

    item 형식: 'YYYYMMDDHHMM|null|null|null|가격|누적거래량'
    반환: {YYYYMMDD: [first, high, low, last, vol, last_hm(, n)]} (날짜 오름차순)
      · high/low = 분봉 가격의 최고/최저 (정규장 시가는 호출부에서 합산)
      · last     = 15:30 까지 마지막 분봉 가격, last_hm = 그 분봉 시각(HHMM)
      · vol      = last_hm 분봉의 누적거래량(정규장 누적)
      · 15:30 봉이 없으면 last_hm != '1530' → 호출부가 불완전으로 판정한다.
    """
    days = {}
    for it in items or []:
        p = str(it).split("|")
        if len(p) < 6:
            continue
        ts, px, vol = p[0], p[4], p[5]
        if len(ts) < 12:
            continue
        if px in ("null", "", "None") or vol in ("null", "", "None"):
            continue
        d, hm = ts[:8], ts[8:12]
        if not re.fullmatch(r"\d{8}", d):
            continue
        if not (REG_START <= hm <= REG_END):
            continue
        try:
            px = float(px)
            vol = float(vol)
        except (TypeError, ValueError):
            continue
        if px <= 0 or vol < 0:
            continue
        r = days.get(d)
        if r is None:
            days[d] = {"first": px, "high": px, "low": px, "last": px, "last_hm": hm, "vol": vol, "n": 1}
        else:
            r["high"] = max(r["high"], px)
            r["low"] = min(r["low"], px)
            r["n"] += 1
            if hm >= r["last_hm"]:
                r["last"], r["last_hm"], r["vol"] = px, hm, vol
    out = {}
    for d in sorted(days):
        r = days[d]
        out[d] = [r["first"], r["high"], r["low"], r["last"], int(round(r["vol"])), r["last_hm"], r["n"]]
    return out


def fetch_minute_items(code, retries=3, timeout=30.0):
    """네이버 fchart 분봉 원본 item 목록. 실패 시 None."""
    for attempt in range(max(1, int(retries))):
        try:
            url = MINUTE_URL.format(code=str(code))
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.naver.com/"})
            raw = urllib.request.urlopen(req, timeout=timeout).read().decode("euc-kr", "replace")
            return re.findall(r'<item data="([^"]+)"', raw)
        except Exception:
            if attempt + 1 < int(retries):
                time.sleep(1.2 * (attempt + 1))
    return None


# ------------------------------------------------------------------ 분봉 캐시
def _min_path(code, min_dir=None):
    return os.path.join(min_dir or MIN_DIR, f"{code}.json")


def cached_days(code, min_dir=None):
    """minute_regular/{code}.json → {YYYYMMDD: [...]} (없으면 None)."""
    p = _min_path(code, min_dir)
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("days"), dict):
            d = d["days"]
        return d if isinstance(d, dict) and d else None
    except Exception:
        return None


def save_days(code, days, min_dir=None):
    p = _min_path(code, min_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + f".tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(days, f, ensure_ascii=False)
    os.replace(tmp, p)


def refresh_bars(code, retries=3, timeout=30.0, min_dir=None, items=None):
    """네이버 분봉 조회 → 정규장 일별 bars. 성공 시 캐시에 합쳐 저장(롤링으로 밀려난 이전 날짜 보존).

    반환 (days_or_None, status) — status: 'fetched' | 'empty' | 'failed'
    (실패·빈 응답이면 기존 캐시가 있으면 그것을, 없으면 None 을 돌려준다.)
    """
    if items is None:
        items = fetch_minute_items(code, retries=retries, timeout=timeout)
    if items is None:
        return cached_days(code, min_dir), "failed"
    days = parse_minute_items(items)
    if not days:
        return cached_days(code, min_dir), "empty"
    old = cached_days(code, min_dir) or {}
    merged = dict(old)
    merged.update(days)
    try:
        save_days(code, merged, min_dir)
    except Exception:
        pass
    return merged, "fetched"


# ------------------------------------------------------------------ 봉 적용
def _row_num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def is_complete_bar(bar):
    """분봉 집계가 정규장 15:30 봉까지 닿았는가."""
    return bool(bar) and len(bar) >= 6 and str(bar[5]) == REG_END


def regular_row_from_daily(row, bar):
    """기존 일봉 row([date,o,h,l,c,v]) + 분봉 bar → (new_row, tag).

    시가 = 기존 일봉 시가(정규장 시가; 없으면 분봉 첫 체결가 → minute_open_first).
    고가/저가 = 분봉 09:00~15:30 최고/최저 (정규장 시가 포함) · 종가 = 분봉 15:30 · 거래량 = 분봉 15:30 누적.
    """
    d = ymd(row[0]) if row else ""
    op = _row_num(row[1]) if row else None
    if op is not None and op > 0:
        hi = max(float(bar[1]), op)
        lo = min(float(bar[2]), op)
        tag = TAG_MINUTE
    else:
        op = float(bar[0])
        hi = max(float(bar[1]), op)
        lo = min(float(bar[2]), op)
        tag = TAG_OPEN_FIRST
    new_row = [d, int(round(op)), int(round(hi)), int(round(lo)),
               int(round(float(bar[3]))), int(round(float(bar[4])))]
    return new_row, tag


def _row_same(a, b):
    try:
        return [str(x) for x in a[:6]] == [str(x) for x in b[:6]]
    except Exception:
        return False


def apply_minute_rows(rows, bars, code=None, prev_doc=None, dates=None):
    """hist rows 에 분봉 정규장 OHLCV 를 적용한다(순수 함수 — 파일 입출력 없음).

    rows  : [[YYYYMMDD, o, h, l, c, v], ...]
    bars  : {YYYYMMDD: [first, high, low, last, vol, last_hm(, n)]}  (parse_minute_items 결과)
    dates : 적용할 날짜 목록(없으면 bars 의 날짜 전체)
    반환  : (new_rows, results, changed_count)
      results 항목: {"date", "tag", "action"}
        action: updated | same | created | kept_daily(일봉 값 그대로·폴백) | kept_incomplete |
                kept_prev(이미 분봉 검증된 봉 유지) | none
    """
    rows = [list(r) for r in rows]
    bars = bars or {}
    idx = {str(r[0]): i for i, r in enumerate(rows)}
    use_dates = sorted(ymd(d) for d in dates) if dates else sorted(bars.keys())
    results = []
    changed = 0
    for d in use_dates:
        if not d:
            continue
        bar = bars.get(d)
        i = idx.get(d)
        prev_tag = source_of(code, d, prev_doc) if (code and prev_doc) else TAG_UNKNOWN
        if is_complete_bar(bar):
            if i is None:
                new_row, tag = regular_row_from_daily([d, 0, 0, 0, 0, 0], bar)
                rows.append(new_row)
                rows.sort(key=lambda r: str(r[0]))
                idx = {str(r[0]): k for k, r in enumerate(rows)}
                changed += 1
                results.append({"date": d, "tag": tag, "action": "created"})
                continue
            new_row, tag = regular_row_from_daily(rows[i], bar)
            if _row_same(rows[i], new_row):
                results.append({"date": d, "tag": tag, "action": "same"})
            else:
                rows[i] = new_row
                changed += 1
                results.append({"date": d, "tag": tag, "action": "updated"})
            continue
        # ---- 분봉 15:30 봉이 없음(미수신·끊김) → 덮어쓰지 않는다 ----
        if i is None:
            results.append({"date": d, "tag": TAG_MISSING, "action": "none"})
        elif prev_tag == TAG_MINUTE:
            results.append({"date": d, "tag": TAG_MINUTE, "action": "kept_prev"})
        elif bar is not None:
            results.append({"date": d, "tag": TAG_INCOMPLETE, "action": "kept_incomplete"})
        else:
            results.append({"date": d, "tag": TAG_FALLBACK, "action": "kept_daily"})
    return rows, results, changed


# ------------------------------------------------------------------ hist_source.json
_SOURCE_MEMO = {"path": None, "mtime": None, "doc": None}


def load_source(path=None):
    """hist_source.json → dict (없으면 빈 골격). 파일 mtime 으로 메모."""
    p = path or SRC_PATH
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {"schemaVersion": SOURCE_SCHEMA_VERSION, "rule": SOURCE_RULE, "days": {}}
    m = _SOURCE_MEMO
    if m["path"] == p and m["mtime"] == mt and isinstance(m["doc"], dict):
        return m["doc"]
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("days", {})
            m["path"], m["mtime"], m["doc"] = p, mt, d
            return d
    except Exception:
        pass
    return {"schemaVersion": SOURCE_SCHEMA_VERSION, "rule": SOURCE_RULE, "days": {}}


def save_source(doc, path=None):
    """hist_source.json 원자적 기록 — window/priorUnconvertedBefore 를 days 에서 다시 계산한다."""
    p = path or SRC_PATH
    doc = dict(doc or {})
    doc["schemaVersion"] = SOURCE_SCHEMA_VERSION
    doc["rule"] = SOURCE_RULE
    doc["priceRule"] = PRICE_RULE
    doc["limitNote"] = LIMIT_NOTE
    doc["updatedAt"] = now_iso()
    days = doc.get("days") if isinstance(doc.get("days"), dict) else {}
    doc["days"] = {k: days[k] for k in sorted(days)}
    if doc["days"]:
        ks = sorted(doc["days"])
        doc["window"] = {"from": iso(ks[0]), "to": iso(ks[-1]), "days": ks}
        doc["priorUnconvertedBefore"] = iso(ks[0])
    else:
        doc["window"] = None
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + f".tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    try:
        _SOURCE_MEMO.update({"path": p, "mtime": os.path.getmtime(p), "doc": doc})
    except OSError:
        pass
    return doc


def record_day_codes(doc, date, rows_by_code, total=None, merge=False):
    """{code: result} → hist_source.json day 항목(코드 목록 포함).

    merge=True 면 같은 날 기존 목록을 보존하고 이번에 처리한 코드만 갱신한다(--codes 부분 실행용).
    """
    d = ymd(date)
    days = doc.setdefault("days", {})
    keys = ("minute_1530", "fallback", "incomplete", "openFirst", "missing", "keptPrev")
    prev = days.get(d) if (merge and isinstance(days.get(d), dict)) else None
    lists = {k: list((prev or {}).get(k) or []) for k in keys}
    changed_codes = {str(c) for c in (rows_by_code or {}).keys()}
    for k in keys:
        if lists[k]:
            lists[k] = [c for c in lists[k] if c not in changed_codes]
    for code, r in sorted((rows_by_code or {}).items()):
        t = r.get("tag")
        act = r.get("action")
        c = str(code)
        if t == TAG_MINUTE:
            lists["minute_1530"].append(c)
            if act == "kept_prev":
                lists["keptPrev"].append(c)
        elif t == TAG_FALLBACK:
            lists["fallback"].append(c)
        elif t == TAG_INCOMPLETE:
            lists["incomplete"].append(c)
        elif t == TAG_OPEN_FIRST:
            lists["openFirst"].append(c)
        elif t == TAG_MISSING:
            lists["missing"].append(c)
    ent = {"checkedAt": now_iso()}
    for k in keys:
        ent[k] = sorted(set(lists[k]))
    ent["total"] = int(total if total is not None else
                      len(ent["minute_1530"]) + len(ent["fallback"]) + len(ent["incomplete"])
                      + len(ent["openFirst"]) + len(ent["missing"]))
    days[d] = ent
    return ent


def source_of(code, date, doc=None):
    """(code, YYYYMMDD|YYYY-MM-DD) → 봉 출처 태그."""
    if doc is None:
        doc = load_source()
    d = ymd(date)
    days = (doc or {}).get("days") if isinstance(doc, dict) else None
    days = days if isinstance(days, dict) else {}
    ent = days.get(d)
    if isinstance(ent, dict):
        c = str(code)
        if c in (ent.get("fallback") or []):
            return TAG_FALLBACK
        if c in (ent.get("incomplete") or []):
            return TAG_INCOMPLETE
        if c in (ent.get("openFirst") or []):
            return TAG_OPEN_FIRST
        if c in (ent.get("missing") or []):
            return TAG_MISSING
        if "minute_1530" in ent:
            return TAG_MINUTE if c in (ent.get("minute_1530") or []) else TAG_UNKNOWN
        return TAG_MINUTE        # 구버전(목록 없이 개수만) 호환 — 예외 목록에 없으면 정상
    if days and d and d < min(days):
        return TAG_PRIOR
    return TAG_UNKNOWN


def window_of(doc=None):
    """hist_source.json 의 window({from,to,days}) 또는 None."""
    if doc is None:
        doc = load_source()
    if isinstance(doc, dict) and isinstance(doc.get("window"), dict):
        return dict(doc["window"])
    days = (doc or {}).get("days") if isinstance(doc, dict) else None
    if isinstance(days, dict) and days:
        ks = sorted(days)
        return {"from": iso(ks[0]), "to": iso(ks[-1]), "days": ks}
    return None


# ------------------------------------------------------------------ hist 파일 읽기/쓰기
def read_hist_rows(path):
    """csv.gz → [[date, o, h, l, c, v], ...] (문자열 그대로, 7열 표시가 있으면 유지)."""
    rows = []
    try:
        with gzip.open(path, "rt", encoding="utf-8-sig") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                col = ln.split("|") if "|" in ln else ln.split(",")
                if len(col) < 6:
                    continue
                rows.append([c.strip() for c in col])
    except Exception:
        return None
    return rows


def write_hist_rows(path, rows):
    tmp = path + f".tmp-{os.getpid()}"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        f.write("\n".join("|".join(str(c) for c in r) for r in rows) + "\n")
    os.replace(tmp, path)


def apply_bars_to_chart(rows, bars):
    """차트용 일봉 rows([[YYYY-MM-DD, o, h, l, c, v], ...])의 최근 봉을 분봉 정규장 OHLCV 로 보정.

    · 분봉 15:30 봉이 있는 날만 덮는다(시가 = 일봉 시가; 일봉 시가가 0/없으면 분봉 첫 체결가).
    · 분봉이 없는 날(보관 기간 이전·미수신)은 일봉 그대로 둔다.
    """
    bars = bars or {}
    out = []
    for r in rows or []:
        b = bars.get(ymd(r[0]))
        if is_complete_bar(b):
            op = _row_num(r[1])
            if op is None or op <= 0:
                op = float(b[0])
            hi = max(float(b[1]), op)
            lo = min(float(b[2]), op)
            out.append([r[0], int(round(op)), int(round(hi)), int(round(lo)),
                        int(round(float(b[3]))), int(round(float(b[4])))])
        else:
            out.append(list(r))
    return out
