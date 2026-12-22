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

# ---- 신선도 만료 기준(2026-12-22 감사 반영) — 낡은 분류는 통과 금지(확인 불가로 강등) ----
CLASS_MAX_AGE_DAYS = 7       # classification.json asOf 경과 달력일 한도(초과·미기재 → 확인 불가)
UNIVERSE_MAX_AGE_DAYS = 7    # universe_raw.json(시가총액·endType·tradable) asOf 경과 달력일 한도
FRESHNESS_RULE = (f"분류·유니버스 asOf 경과 {CLASS_MAX_AGE_DAYS}일(달력일) 초과 또는 미기재 시 만료 → 확인 불가(통과 금지)")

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


def _age_days(as_of, today):
    """as_of(YYYY-MM-DD) → today 경과 달력일. 해석 실패 시 None."""
    try:
        d0 = datetime.strptime(str(as_of)[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(str(today)[:10], "%Y-%m-%d").date()
        return (d1 - d0).days
    except Exception:
        return None


def classify_pick(pick, universe=None, extra=None, today=None):
    """pick(dict: name, code) → eligibility dict.

    · 분류 미수신·만료는 확인 불가(통과 금지) · 제외 사유가 하나라도 있으면 제외.
    · today(YYYY-MM-DD)는 신선도 경과 일수 계산 기준일(기본 오늘 KST).
    """
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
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

    # 2) 스냅샷 분류(endType·tradable·marketStatus) + 신선도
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
        uas = u.get("asOf")
        if not uas:
            missing.append("universeAsOf")
            checks["universeFresh"] = "미기재"
        else:
            age = _age_days(uas, today)
            if age is None or age < -1:
                missing.append("universeAsOf")
                checks["universeFresh"] = f"형식 오류({uas})"
            elif age > UNIVERSE_MAX_AGE_DAYS:
                missing.append("universeExpired")
                checks["universeFresh"] = f"만료 — {age}일 경과 > {UNIVERSE_MAX_AGE_DAYS}일"
            else:
                checks["universeFresh"] = f"신선 — {age}일 경과"

    # 3) 관리·투자경고·투자위험·정리매매(확인값이 있어야만 판정) + 신선도
    for key in REQUIRED_EXTRA:
        v = x.get(key)
        if isinstance(v, bool):
            checks[key] = v
            if v:
                reasons.append(f"{EXTRA_LABELS[key]} — 제외")
        else:
            checks[key] = None
            missing.append(key)
    if x:
        cas = x.get("asOf")
        if not cas:
            missing.append("classificationAsOf")
            checks["classificationFresh"] = "미기재"
        else:
            age = _age_days(cas, today)
            if age is None or age < -1:
                missing.append("classificationAsOf")
                checks["classificationFresh"] = f"형식 오류({cas})"
            elif age > CLASS_MAX_AGE_DAYS:
                missing.append("classificationExpired")
                checks["classificationFresh"] = f"만료 — {age}일 경과 > {CLASS_MAX_AGE_DAYS}일"
            else:
                checks["classificationFresh"] = f"신선 — {age}일 경과"

    if reasons:
        status = "제외"
    elif missing:
        status = "확인 불가"
    else:
        status = "통과"

    as_of = x.get("asOf") or (u or {}).get("asOf") or None
    source = x.get("source") or ("네이버 금융 시가총액 목록 스냅샷" if u else None)
    return dict(status=status, excluded=(status == "제외"), reasons=reasons, missing=sorted(set(missing)),
                checks=checks, asOf=as_of, source=source, today=today,
                maxAgeDays={"classification": CLASS_MAX_AGE_DAYS, "universe": UNIVERSE_MAX_AGE_DAYS},
                rule=("분류 미수신·만료(7일 초과)면 통과 금지(확인 불가) · "
                      "ETF/ETN/스팩/리츠/우선주/거래정지/관리/투자경고·위험/정리매매 제외"))


def enforce_eligibility(data, verbose=False):
    """제외/확인 불가 판정을 후보 선별·진입 차단 단계에 실제 반영한다(2026-12-22 감사 G-03).

    · 제외 판정 종목 → tracks[tk].picks 에서 제거(TOP 5 1순위로 남지 않음) · 제거 기록은 tracks[tk].excludedByEligibility / data.eligibilityFilter
    · 확인 불가 종목 → picks 에 남기되 entryBlocked=true(진입 차단 · 후보 통과 금지)
    · 통과 종목 → 이전 eligibilityBlocked/entryBlocked 표시 제거
    """
    removed = []
    for tk in ("A", "B"):
        tr = (data.get("tracks") or {}).get(tk) or {}
        picks = tr.get("picks")
        if not isinstance(picks, list):
            continue
        kept = []
        for p in picks:
            if not isinstance(p, dict):
                continue
            el = p.get("eligibility") if isinstance(p.get("eligibility"), dict) else {}
            st = el.get("status")
            if st == "제외":
                removed.append({"track": tk, "rank": p.get("rank"), "code": p.get("code"),
                                "name": p.get("name"), "reasons": el.get("reasons") or []})
                tr.setdefault("excludedByEligibility", []).append({
                    "rank": p.get("rank"), "code": p.get("code"), "name": p.get("name"),
                    "reasons": el.get("reasons") or [], "rule": "제외 분류 — 후보 선별 단계에서 제거"})
                if verbose:
                    print(f"  · {tk} {p.get('name') or p.get('code')} 제외 분류 → 후보에서 제거")
                continue
            if st == "확인 불가":
                p["entryBlocked"] = True
                p["eligibilityBlocked"] = True
                p["entryBlockedReason"] = "제외 분류 확인 불가(또는 만료) — 후보 통과 금지(진입 차단)"
            else:
                if p.get("eligibilityBlocked"):
                    p.pop("entryBlocked", None)
                    p.pop("entryBlockedReason", None)
                    p.pop("eligibilityBlocked", None)
            kept.append(p)
        if len(kept) != len(picks):
            for i, p in enumerate(kept, 1):
                p["rank"] = i
            tr["picks"] = kept
    if removed:
        ef = data.get("eligibilityFilter") if isinstance(data.get("eligibilityFilter"), dict) else {}
        prev = ef.get("removed") if isinstance(ef.get("removed"), list) else []
        ef.update(asOf=datetime.now(KST).strftime("%Y-%m-%d"), removed=prev + removed,
                  rule=("제외 판정 종목은 후보 TOP 5에서 제거(순위 재번호) · 확인 불가 종목은 entryBlocked=true로 진입 차단 · "
                        + FRESHNESS_RULE))
        data["eligibilityFilter"] = ef
    return removed


def attach_eligibility(data, universe=None, extra=None, verbose=False, today=None):
    """data.tracks.A/B.picks[].eligibility 를 계산해 기록 → enforce_eligibility 로 제외/진입 차단 반영. 요약 dict 반환."""
    universe = universe if universe is not None else load_universe()
    items = extra if extra is not None else load_classification()[0]
    summary = {"passed": 0, "excluded": 0, "unverified": 0, "removed": 0, "entryBlocked": 0, "items": []}
    for tk in ("A", "B"):
        tr = (data.get("tracks") or {}).get(tk) or {}
        for p in tr.get("picks") or []:
            if not isinstance(p, dict):
                continue
            e = classify_pick(p, universe, items, today=today)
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
    removed = enforce_eligibility(data, verbose=verbose)
    summary["removed"] = len(removed)
    summary["entryBlocked"] = sum(1 for tk in ("A", "B")
                                  for p in ((data.get("tracks") or {}).get(tk) or {}).get("picks") or []
                                  if isinstance(p, dict) and p.get("entryBlocked") is True
                                  and p.get("eligibilityBlocked") is True)
    return summary
