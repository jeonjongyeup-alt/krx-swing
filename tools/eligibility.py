#!/usr/bin/env python3
"""제외 필터 · 분류 미수신(확인 불가) 판정 — 2026-12-22 인스팅트 3대 안전장치 ①.

원칙: 제외 분류를 받지 못했으면 후보로 통과시키지 않는다(확인 불가).
  · 통과   = 필수 분류가 모두 수신됐고, 제외 사유가 하나도 없음
  · 제외   = ETF·ETN·스팩·리츠·우선주 · 거래정지 · 관리종목 · 투자경고 · 투자위험 · 정리매매 중 하나
  · 확인 불가 = 필수 분류(endType·tradable·marketStatus·managed·investmentWarning·investmentRisk·delisting) 중 미수신 존재

자료원
  · work/quant/data/universe_raw.json : 네이버 금융 시가총액 목록 스냅샷(endType·tradable·status) — 2026-12-07 기준
  · work/quant/data/classification.json : 관리종목·투자경고·투자위험·정리매매 확인값(선택).
      형식 {"asOf":"YYYY-MM-DD","source":"...","items":{"005930":{"managed":false,"investmentWarning":false,
            "investmentRisk":false,"delisting":false,"asOf":"YYYY-MM-DD","source":"KRX/DART 확인"}}}
      payload.classification 을 update_data.py 가 이 파일에 병합합니다.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
UNIVERSE_PATH = os.path.join(WS, "work", "quant", "data", "universe_raw.json")
CLASS_PATH = os.path.join(WS, "work", "quant", "data", "classification.json")

REQUIRED_EXTRA = ("managed", "investmentWarning", "investmentRisk", "delisting")
EXTRA_LABELS = {
    "managed": "관리종목", "investmentWarning": "투자경고", "investmentRisk": "투자위험",
    "delisting": "정리매매",
}
RE_PREF = re.compile(r"(우|우B|우C|[1-9]우B?)$")
RE_ETF_NAME = re.compile(r"(ETF|ETN)", re.IGNORECASE)
RE_SPAC = re.compile(r"스팩")
RE_REIT = re.compile(r"(리츠|REIT)", re.IGNORECASE)


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, (dict, list)) else default
    except Exception:
        return default


def load_universe(path=None):
    """universe_raw.json → {code: {name, market, endType, tradable, status, asOf}}"""
    rows = _read_json(path or UNIVERSE_PATH, [])
    out = {}
    for r in rows if isinstance(rows, list) else []:
        code = str(r.get("code") or "").strip()
        if not re.fullmatch(r"\d{6}", code):
            continue
        as_of = str(r.get("traded") or "")[:10] or None
        out[code] = dict(name=r.get("name") or "", market=r.get("market") or "",
                         endType=r.get("endType"), tradable=r.get("tradable"),
                         status=r.get("status"), asOf=as_of)
    return out


def load_classification(path=None):
    """classification.json → (items dict, meta dict)"""
    d = _read_json(path or CLASS_PATH, {})
    if isinstance(d, dict) and isinstance(d.get("items"), dict):
        return d["items"], {"asOf": d.get("asOf"), "source": d.get("source")}
    if isinstance(d, dict):
        return {k: v for k, v in d.items() if isinstance(v, dict) and re.fullmatch(r"\d{6}", str(k))}, {}
    return {}, {}


def merge_classification(payload_cls, path=None):
    """payload.classification 을 classification.json 에 병합(원자적 쓰기). 병합 건수 반환."""
    p = path or CLASS_PATH
    if not isinstance(payload_cls, dict) or not payload_cls:
        return 0
    items_in = payload_cls.get("items") if isinstance(payload_cls.get("items"), dict) else payload_cls
    meta_in = {"asOf": payload_cls.get("asOf"), "source": payload_cls.get("source")} \
        if isinstance(payload_cls.get("items"), dict) else {}
    cur_items, cur_meta = load_classification(p)
    n = 0
    for code, rec in (items_in or {}).items():
        code = str(code).strip()
        if not re.fullmatch(r"\d{6}", code) or not isinstance(rec, dict):
            continue
        cur_items[code] = rec
        n += 1
    if not n:
        return 0
    doc = {"asOf": meta_in.get("asOf") or cur_meta.get("asOf") or datetime.now(KST).strftime("%Y-%m-%d"),
           "source": meta_in.get("source") or cur_meta.get("source") or "payload.classification",
           "items": cur_items}
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + f".tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    return n


def name_exclusions(name):
    """이름만으로 확실한 제외 사유(보수적)."""
    s = str(name or "").strip()
    out = []
    if not s:
        return out
    if RE_ETF_NAME.search(s):
        out.append("이름에 ETF/ETN — ETF·ETN 제외")
    if RE_SPAC.search(s):
        out.append("이름에 스팩 — 스팩 제외")
    if RE_REIT.search(s):
        out.append("이름에 리츠/REIT — 리츠 제외")
    if RE_PREF.search(s):
        out.append("이름이 우선주 형태 — 우선주 제외")
    return out


def classify_pick(pick, universe=None, extra=None):
    """pick(dict: name, code) → eligibility dict."""
    code = str((pick or {}).get("code") or "").strip()
    name = str((pick or {}).get("name") or "").strip()
    universe = universe if universe is not None else {}
    items = extra if extra is not None else load_classification()[0]
    u = universe.get(code) if isinstance(universe, dict) else None
    x = items.get(code) if isinstance(items, dict) and isinstance(items.get(code), dict) else {}

    reasons, missing = [], []
    checks = {}

    # 1) 이름 기반(자료원이 없어도 확실한 것만)
    nres = name_exclusions(name)
    checks["nameRule"] = "제외: " + "; ".join(nres) if nres else "해당 없음"
    reasons.extend(nres)

    # 2) 스냅샷 분류(endType·tradable·marketStatus)
    if u is None:
        missing.extend(["endType", "tradable", "marketStatus"])
        checks["universe"] = "미수신(유니버스 스냅샷에 코드 없음)"
    else:
        et = u.get("endType")
        if et in (None, ""):
            missing.append("endType")
        else:
            checks["endType"] = et
            if str(et).lower() in ("etf", "etn"):
                reasons.append(f"endType={et} — ETF·ETN 제외")
            elif str(et).lower() not in ("stock",):
                missing.append("endType")
        tr = u.get("tradable")
        if tr in (None, ""):
            missing.append("tradable")
        else:
            checks["tradable"] = tr
            if str(tr).lower() in ("halt", "halted", "suspended"):
                reasons.append(f"tradable={tr} — 거래정지 제외")
        st = u.get("status")
        if st in (None, ""):
            missing.append("marketStatus")
        else:
            checks["marketStatus"] = st
            stu = str(st).upper()
            if re.search(r"HALT|SUSP|STOP|정지", stu):
                reasons.append(f"marketStatus={st} — 거래정지 제외")
            elif stu not in ("OPEN", "CLOSE"):
                missing.append("marketStatus")
        checks["universeAsOf"] = u.get("asOf")

    # 3) 관리·투자경고·투자위험·정리매매(확인값이 있어야만 판정)
    for key in REQUIRED_EXTRA:
        v = x.get(key)
        if isinstance(v, bool):
            checks[key] = v
            if v:
                reasons.append(f"{EXTRA_LABELS[key]} — 제외")
        else:
            checks[key] = None
            missing.append(key)

    if reasons:
        status = "제외"
    elif missing:
        status = "확인 불가"
    else:
        status = "통과"

    as_of = x.get("asOf") or (u or {}).get("asOf") or None
    source = x.get("source") or ("네이버 금융 시가총액 목록 스냅샷" if u else None)
    return dict(status=status, excluded=(status == "제외"), reasons=reasons, missing=sorted(set(missing)),
                checks=checks, asOf=as_of, source=source,
                rule="분류 미수신이면 통과 금지(확인 불가) · ETF/ETN/스팩/리츠/우선주/거래정지/관리/투자경고·위험/정리매매 제외")


def attach_eligibility(data, universe=None, extra=None, verbose=False):
    """data.tracks.A/B.picks[].eligibility 를 계산해 기록. 요약 dict 반환."""
    universe = universe if universe is not None else load_universe()
    items = extra if extra is not None else load_classification()[0]
    summary = {"passed": 0, "excluded": 0, "unverified": 0, "items": []}
    for tk in ("A", "B"):
        tr = (data.get("tracks") or {}).get(tk) or {}
        for p in tr.get("picks") or []:
            if not isinstance(p, dict):
                continue
            e = classify_pick(p, universe, items)
            p["eligibility"] = e
            if e["status"] == "통과":
                summary["passed"] += 1
            elif e["status"] == "제외":
                summary["excluded"] += 1
            else:
                summary["unverified"] += 1
            summary["items"].append({"track": tk, "code": p.get("code"), "name": p.get("name"),
                                     "status": e["status"], "reasons": e["reasons"], "missing": e["missing"]})
            if verbose:
                print(f"  · {tk} {p.get('name') or p.get('code')} 분류 {e['status']}"
                      + (f" ({'; '.join(e['reasons'])})" if e["reasons"] else "")
                      + (f" · 미수신 {','.join(e['missing'])}" if e["missing"] else ""))
    return summary
