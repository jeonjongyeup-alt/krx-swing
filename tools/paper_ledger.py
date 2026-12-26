#!/usr/bin/env python3
"""비용 포함 종이 거래 장부(paper trading ledger) — 2026-12-26 스윙방 승인 ②.

KIS(한투) API 연결 전에도 실전 대비 슬리피지·수수료·세금 오차 표본을 쌓기 위한
가벼운 JSONL 장부와 집계 도우미. 기존 추천·평가 기록(data.js history)과 섞지 않는다.

  · 파일: work/quant/data/paper_ledger.jsonl (한 줄 = 거래 1건, JSON)
  · 처음에는 빈 장부(0건)다 — 가짜 거래를 지어내지 않는다.
  · 기본 비용 가정: 왕복 0.30% · 민감도 0.35% · 스트레스 0.50% · 2배 스트레스 0.60%
  · 필드: 진입일 · 진입기준가(09:02 시초가 또는 unavailable) · 청산일 · 사유 ·
          순수익률 · 실측 슬리피지 메모 · 진입가 출처시각(entryPriceSourceAt) ·
          호가(bid/ask) · 거래가능(tradable) · 정지·잠김 상태(haltOrLockStatus) ·
          미체결 사유(unfilledReason) · 체결비율(fillRatio 0~1) ·
          비용 분해(costBreakdown: feePct/taxPct/spreadPct/slippagePct)
  · 미래 정보 차단: 계산 시각(calcTime) < 진입 시각(entryTime) 엄격 부등호(같음 '=' 저장 거부),
    신호일 < 진입일, 진입가 출처시각 <= 진입 시각
  · 2026-12-26 #138+#139 통합 2건: calcTime < entryTime 엄격화 · 체결 필드 확장 ·
    비용 상승 시 거래 선택 불변성(동일 거래 집합) + 0.50/0.60% 양(+) 부호 유지 검사

실행:
  python3 tmp/stock-deploy/tools/paper_ledger.py init        # 빈 장부 생성(있으면 유지)
  python3 tmp/stock-deploy/tools/paper_ledger.py summary     # 집계 (0건이면 n=0)
  python3 tmp/stock-deploy/tools/paper_ledger.py list
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = "paper-ledger-v1"

# 왕복 비용 가정(%p)
COST_BASE_PCT = 0.30
COST_SENSITIVITY_PCT = 0.35
COST_STRESS_PCT = 0.50
COST_STRESS_2X_PCT = 0.60
DEFAULT_COSTS = {
    "base": COST_BASE_PCT,
    "sensitivity": COST_SENSITIVITY_PCT,
    "stress": COST_STRESS_PCT,
    "stress_2x": COST_STRESS_2X_PCT,
}

ENTRY_BASIS_OPEN_0902 = "09:02_open"
ENTRY_BASIS_UNAVAILABLE = "unavailable"
EXIT_REASONS = ("target", "stop", "hold", "stage1_halt", "stage2_halt", "manual", "unavailable")
HALT_OR_LOCK_STATUSES = ("정상", "거래정지", "상한가잠김", "하한가잠김", "거래중지", "확인 불가")
STATUSES = ("open", "closed", "unavailable", "unfilled")

# 기본 비용 분해(왕복 0.30%p) — 세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p
COST_BREAKDOWN_KEYS = ("feePct", "taxPct", "spreadPct", "slippagePct")
DEFAULT_COST_BREAKDOWN = {"feePct": 0.03, "taxPct": 0.20, "spreadPct": 0.0, "slippagePct": 0.07}

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
LEDGER_NOTE = "KIS 연결 전 종이 거래 표본 — data.js 추천/성적표와 분리(합산 금지). 가짜 거래 금지."


class PaperLedgerError(ValueError):
    """장부 규칙 위반 (미래 정보 · 필수 필드 누락 · 형식 오류)."""


def default_ledger_path() -> str:
    return os.environ.get("KRX_PAPER_LEDGER") or os.path.join(WS, "work", "quant", "data", "paper_ledger.jsonl")


# ---------------------------------------------------------------------------
# 비용 헬퍼
# ---------------------------------------------------------------------------
def net_return_pct(gross_pct: float, cost_pct: float = COST_BASE_PCT) -> float:
    """총수익률(%)에서 왕복 비용(%p)을 뺀 순수익률(%)."""
    return round(float(gross_pct) - float(cost_pct), 4)


def cost_scenarios(gross_pct: float) -> dict:
    """같은 총수익률에 대한 4단계 비용별 순수익률.

    기본 0.30% · 민감도 0.35% · 스트레스 0.50% · 2배 스트레스 0.60%.
    """
    return {
        "grossPct": round(float(gross_pct), 4),
        "base": net_return_pct(gross_pct, COST_BASE_PCT),
        "sensitivity": net_return_pct(gross_pct, COST_SENSITIVITY_PCT),
        "stress": net_return_pct(gross_pct, COST_STRESS_PCT),
        "stress_2x": net_return_pct(gross_pct, COST_STRESS_2X_PCT),
    }


def stress_positive(gross_pct: float) -> dict:
    """비용 2배 민감도 게이트 — 0.50% · 0.60% 스트레스에서도 기대값이 양(+)인가."""
    sc = cost_scenarios(gross_pct)
    return {
        "pass": bool(sc["stress"] > 0 and sc["stress_2x"] > 0),
        "stress_0_50": sc["stress"],
        "stress_0_60": sc["stress_2x"],
    }


def cost_selection_invariance(entries: list[dict], threshold_pct: float = 0.0) -> dict:
    """비용 상승 시 거래 선택 불변성 — 단계별 '선택되는 거래 집합'이 같은지 확인.

    선택 규칙: 청산 거래 중 순수익률(netReturnPct) > threshold_pct 인 거래.
    비용이 0.30 → 0.35 → 0.50 → 0.60% 로 올라도 같은 거래가 선택돼야 한다.
    임계 근처 거래가 비용 가정에 따라 들고 나면 `changed` 에 남고 invariant=False.
    """
    closed = [(str(r.get("id") or f"row{i}"), float(r["grossReturnPct"]))
              for i, r in enumerate(entries or [])
              if isinstance(r, dict) and r.get("status") == "closed"
              and r.get("grossReturnPct") is not None]
    sets: dict[str, list[str]] = {}
    for name, c in DEFAULT_COSTS.items():
        sets[name] = sorted(rid for rid, g in closed if net_return_pct(g, c) > threshold_pct)
    base = sets["base"]
    changed = sorted({rid for name, ids in sets.items() for rid in set(base) ^ set(ids)})
    return {
        "invariant": all(ids == base for ids in sets.values()),
        "sets": sets,
        "changed": changed,
        "thresholdPct": threshold_pct,
        "closedCount": len(closed),
    }


def cost_sign_gate(entries: list[dict]) -> dict:
    """실장부의 0.50% · 0.60% 스트레스 순수익률 부호(양+) 유지 검사.

    청산 표본이 없으면 ok=None(확인 대상 없음) — 0건을 통과로 지어내지 않는다.
    """
    closed = [r for r in (entries or []) if isinstance(r, dict) and r.get("status") == "closed"
              and r.get("grossReturnPct") is not None]
    if not closed:
        return {"ok": None, "n": 0, "stress_0_50": None, "stress_0_60": None,
                "note": "청산 표본 0건 — 부호 확인 대상 없음"}
    a50 = [net_return_pct(r["grossReturnPct"], COST_STRESS_PCT) for r in closed]
    a60 = [net_return_pct(r["grossReturnPct"], COST_STRESS_2X_PCT) for r in closed]
    m50 = round(sum(a50) / len(a50), 4)
    m60 = round(sum(a60) / len(a60), 4)
    return {"ok": bool(m50 > 0 and m60 > 0), "n": len(closed),
            "stress_0_50": m50, "stress_0_60": m60,
            "note": "청산 표본 평균 순수익률 — 0.50%·0.60% 모두 양(+)이어야 통과"}


# ---------------------------------------------------------------------------
# 미래 정보 차단 가드
# ---------------------------------------------------------------------------
def _parse_iso(s) -> datetime | None:
    if not s:
        return None
    t = str(s).strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(t)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt


def check_calc_lt_entry(calc_time, entry_time) -> tuple[bool, str]:
    """계산 시각 < 진입 시각 — 엄격 부등호(같음 '=' 도 거부, 미래 정보 차단)."""
    c, e = _parse_iso(calc_time), _parse_iso(entry_time)
    if c is None or e is None:
        return False, "calcTime/entryTime 형식을 읽을 수 없음"
    if c == e:
        return False, f"미래 정보 차단 위반: 계산 시각 == 진입 시각({entry_time}) — 같음도 저장 거부"
    if c > e:
        return False, f"미래 정보 차단 위반: 계산 시각 {calc_time} > 진입 시각 {entry_time}"
    return True, "ok"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ---------------------------------------------------------------------------
# 레코드 스키마 · 검증
# ---------------------------------------------------------------------------
REQUIRED_FIELDS = (
    "id", "track", "code", "name", "signalDate", "calcTime",
    "entryDate", "entryTime", "entryRefBasis", "entryRefPrice",
    "entryPriceSourceAt", "bid", "ask", "tradable", "haltOrLockStatus",
    "unfilledReason", "fillRatio", "costBreakdown",
)


def make_entry(*, track: str, code: str, name: str, signal_date: str, calc_time: str,
               entry_date: str, entry_time: str, entry_ref_price=None,
               entry_ref_basis: str | None = None, memo: str = "",
               entry_price_source_at: str | None = None, bid=None, ask=None,
               tradable: bool | None = None, halt_or_lock_status: str | None = None,
               unfilled_reason: str | None = None, fill_ratio: float | None = None,
               cost_breakdown: dict | None = None) -> dict:
    """새 종이 거래 레코드(열린 상태) 생성.

    값이 없는 원천(호가·거래가능 여부·정지 사유)은 지어내지 않고 null / '확인 불가'로 둔다.
    """
    if entry_ref_basis is None:
        entry_ref_basis = ENTRY_BASIS_OPEN_0902 if entry_ref_price is not None else ENTRY_BASIS_UNAVAILABLE
    if halt_or_lock_status is None:
        halt_or_lock_status = "정상" if tradable is True else "확인 불가"
    if fill_ratio is None:
        fill_ratio = 1.0 if entry_ref_price is not None else None
    if cost_breakdown is None:
        cost_breakdown = dict(DEFAULT_COST_BREAKDOWN)
    rec = {
        "schemaVersion": SCHEMA_VERSION,
        "id": f"PT-{entry_date.replace('-', '')}-{track}-{code}",
        "track": str(track),
        "code": str(code),
        "name": str(name),
        "signalDate": str(signal_date),
        "calcTime": str(calc_time),
        "entryDate": str(entry_date),
        "entryTime": str(entry_time),
        "entryRefBasis": entry_ref_basis,
        "entryRefPrice": None if entry_ref_price is None else float(entry_ref_price),
        "entryPriceSourceAt": str(entry_price_source_at or entry_time),
        "bid": None if bid is None else float(bid),
        "ask": None if ask is None else float(ask),
        "tradable": tradable,
        "haltOrLockStatus": str(halt_or_lock_status),
        "unfilledReason": unfilled_reason,
        "fillRatio": None if fill_ratio is None else float(fill_ratio),
        "costBreakdown": {k: float(cost_breakdown.get(k, 0.0)) for k in COST_BREAKDOWN_KEYS},
        "exitDate": None,
        "exitPrice": None,
        "exitReason": None,
        "grossReturnPct": None,
        "costPct": COST_BASE_PCT,
        "netReturnPct": None,
        "slippageMemo": str(memo or ""),
        "status": "open",
        "createdAt": datetime.now(KST).isoformat(timespec="seconds"),
    }
    errs = validate_entry(rec)
    if errs:
        raise PaperLedgerError("; ".join(errs))
    return rec


def validate_entry(rec: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(rec, dict):
        return ["레코드가 dict 아님"]
    for k in REQUIRED_FIELDS:
        if k not in rec:
            errs.append(f"필수 필드 누락: {k}")
    if errs:
        return errs
    if rec.get("track") not in ("A", "B"):
        errs.append(f"track 은 A/B 만: {rec.get('track')!r}")
    if rec.get("entryRefBasis") not in (ENTRY_BASIS_OPEN_0902, ENTRY_BASIS_UNAVAILABLE):
        errs.append(f"entryRefBasis 는 {ENTRY_BASIS_OPEN_0902}/{ENTRY_BASIS_UNAVAILABLE} 만: {rec.get('entryRefBasis')!r}")
    pr = rec.get("entryRefPrice")
    if rec.get("entryRefBasis") == ENTRY_BASIS_UNAVAILABLE:
        if pr is not None:
            errs.append("entryRefBasis=unavailable 이면 entryRefPrice 는 null 이어야 함(추정 대체 금지)")
    else:
        if not isinstance(pr, (int, float)) or pr <= 0:
            errs.append("entryRefBasis=09:02_open 이면 entryRefPrice 는 양수여야 함")
    sd, ed = str(rec.get("signalDate") or ""), str(rec.get("entryDate") or "")
    if not (len(sd) == 10 and len(ed) == 10):
        errs.append("signalDate/entryDate 는 YYYY-MM-DD")
    elif not (sd < ed):
        errs.append(f"신호일({sd}) < 진입일({ed}) 이어야 함(익일 진입)")
    ok, why = check_calc_lt_entry(rec.get("calcTime"), rec.get("entryTime"))
    if not ok:
        errs.append(why)
    if rec.get("status") not in STATUSES:
        errs.append(f"status 허용값 아님: {rec.get('status')!r}")
    # 진입가 출처 시각 <= 진입 시각 (가격 관측이 진입보다 늦을 수 없다)
    eps, ent = _parse_iso(rec.get("entryPriceSourceAt")), _parse_iso(rec.get("entryTime"))
    if eps is None:
        errs.append("entryPriceSourceAt 형식을 읽을 수 없음")
    elif ent is not None and eps > ent:
        errs.append(f"entryPriceSourceAt {rec.get('entryPriceSourceAt')} > entryTime {rec.get('entryTime')}")
    # 호가 — 없으면 null 허용, 있으면 양수 · ask >= bid
    bid, ask = rec.get("bid"), rec.get("ask")
    if bid is not None and (not _num(bid) or bid <= 0):
        errs.append("bid 는 양수 또는 null")
    if ask is not None and (not _num(ask) or ask <= 0):
        errs.append("ask 는 양수 또는 null")
    if _num(bid) and _num(ask) and ask < bid:
        errs.append(f"ask({ask}) < bid({bid}) — 호가 순서 오류")
    tr = rec.get("tradable")
    if tr is not None and not isinstance(tr, bool):
        errs.append("tradable 은 true/false/null 만")
    if rec.get("haltOrLockStatus") not in HALT_OR_LOCK_STATUSES:
        errs.append(f"haltOrLockStatus 허용값 아님: {rec.get('haltOrLockStatus')!r}")
    fr = rec.get("fillRatio")
    if fr is not None:
        if not _num(fr) or fr < 0 or fr > 1:
            errs.append(f"fillRatio 는 0~1 또는 null: {fr!r}")
        elif fr == 0 and not str(rec.get("unfilledReason") or "").strip():
            errs.append("fillRatio=0 이면 unfilledReason 이 필요")
        elif tr is False and fr > 0:
            errs.append("tradable=false 인데 fillRatio > 0")
    if rec.get("status") == "unfilled" and not str(rec.get("unfilledReason") or "").strip():
        errs.append("status=unfilled 이면 unfilledReason 이 필요")
    cb = rec.get("costBreakdown")
    if not isinstance(cb, dict) or any(k not in cb for k in COST_BREAKDOWN_KEYS):
        errs.append(f"costBreakdown 에 {COST_BREAKDOWN_KEYS} 가 모두 있어야 함")
    else:
        vals = []
        for k in COST_BREAKDOWN_KEYS:
            v = cb.get(k)
            if not _num(v) or v < 0:
                errs.append(f"costBreakdown.{k} 는 0 이상 숫자")
            else:
                vals.append(float(v))
        if len(vals) == len(COST_BREAKDOWN_KEYS):
            tot = round(sum(vals), 6)
            cp = round(float(rec.get("costPct", COST_BASE_PCT)), 6)
            if abs(tot - cp) > 1e-6:
                errs.append(f"costBreakdown 합 {tot} ≠ costPct {cp}")
    if rec.get("exitDate") is not None and str(rec["exitDate"]) < ed:
        errs.append("청산일 < 진입일")
    if rec.get("status") == "closed":
        if rec.get("exitReason") not in EXIT_REASONS:
            errs.append(f"exitReason 허용값 아님: {rec.get('exitReason')!r}")
        if rec.get("netReturnPct") is None and rec.get("entryRefPrice") is not None:
            errs.append("closed 인데 netReturnPct 없음")
    return errs


# ---------------------------------------------------------------------------
# 파일 입출력 (JSONL)
# ---------------------------------------------------------------------------
def init_ledger(path: str | None = None, overwrite: bool = False) -> str:
    """빈 장부(0건) 생성 — 이미 있으면 건드리지 않는다(가짜 거래 금지)."""
    path = path or default_ledger_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if overwrite or not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("")
    return path


def load_ledger(path: str | None = None) -> list[dict]:
    path = path or default_ledger_path()
    if not os.path.exists(path):
        return []
    out: list[dict] = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except json.JSONDecodeError as e:
                raise PaperLedgerError(f"{path}:{i} JSON 오류 — {e}")
            out.append(rec)
    return out


def _write_all(path: str, entries: list[dict]) -> None:
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        for r in entries:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def append_entry(rec: dict, path: str | None = None) -> dict:
    """검증 통과한 레코드만 추가한다(중복 id 거부)."""
    path = path or default_ledger_path()
    errs = validate_entry(rec)
    if errs:
        raise PaperLedgerError("; ".join(errs))
    entries = load_ledger(path)
    if any(e.get("id") == rec.get("id") for e in entries):
        raise PaperLedgerError(f"중복 id: {rec.get('id')}")
    entries.append(rec)
    _write_all(path, entries)
    return rec


def close_entry(entry_id: str, *, exit_date: str, exit_price=None, exit_reason: str,
                slippage_memo: str = "", path: str | None = None) -> dict:
    """열린 거래를 청산하고 순수익률(기본 0.30% 차감)을 기록한다."""
    path = path or default_ledger_path()
    entries = load_ledger(path)
    for r in entries:
        if r.get("id") != entry_id:
            continue
        if r.get("status") == "closed":
            raise PaperLedgerError(f"이미 청산된 거래: {entry_id}")
        r["exitDate"] = str(exit_date)
        r["exitReason"] = str(exit_reason)
        r["exitPrice"] = None if exit_price is None else float(exit_price)
        if slippage_memo:
            r["slippageMemo"] = str(slippage_memo)
        ref = r.get("entryRefPrice")
        if ref is not None and r.get("exitPrice") is not None:
            gross = (float(r["exitPrice"]) / float(ref) - 1.0) * 100.0
            r["grossReturnPct"] = round(gross, 4)
            r["netReturnPct"] = net_return_pct(gross, r.get("costPct", COST_BASE_PCT))
            r["status"] = "closed"
        else:
            # 기준가/청산가 미수신은 'unavailable' — 수익률을 지어내지 않는다
            r["grossReturnPct"] = None
            r["netReturnPct"] = None
            r["exitReason"] = exit_reason or "unavailable"
            r["status"] = "unavailable"
        r["closedAt"] = datetime.now(KST).isoformat(timespec="seconds")
        errs = validate_entry(r)
        if errs:
            raise PaperLedgerError("; ".join(errs))
        _write_all(path, entries)
        return r
    raise PaperLedgerError(f"거래 없음: {entry_id}")


# ---------------------------------------------------------------------------
# 집계
# ---------------------------------------------------------------------------
def _pf(wins_sum: float, losses_sum: float) -> float | None:
    if losses_sum <= 0:
        return None if wins_sum <= 0 else float("inf")
    return round(wins_sum / losses_sum, 3)


def aggregate(entries: list[dict], cost_pct: float = COST_BASE_PCT) -> dict:
    """장부 집계 — 청산 거래의 수익률 분포와 비용 4단계 시나리오."""
    closed = [r for r in entries if r.get("status") == "closed" and r.get("grossReturnPct") is not None]
    open_n = sum(1 for r in entries if r.get("status") == "open")
    unavail = sum(1 for r in entries if r.get("status") == "unavailable")
    out = {"n": len(entries), "closed": len(closed), "open": open_n, "unavailable": unavail,
           "costPct": cost_pct, "avgNetPct": None, "winRatePct": None, "pf": None,
           "slippageMemoCount": sum(1 for r in entries if str(r.get("slippageMemo") or "").strip()),
           "costSelectionInvariance": cost_selection_invariance(entries),
           "costSignGate": cost_sign_gate(entries),
           "byCost": {}}
    if not closed:
        return out
    nets = [net_return_pct(r["grossReturnPct"], cost_pct) for r in closed]
    out["avgNetPct"] = round(sum(nets) / len(nets), 4)
    out["winRatePct"] = round(100.0 * sum(1 for v in nets if v > 0) / len(nets), 1)
    out["pf"] = _pf(sum(v for v in nets if v > 0), abs(sum(v for v in nets if v < 0)))
    for name, c in DEFAULT_COSTS.items():
        vals = [net_return_pct(r["grossReturnPct"], c) for r in closed]
        out["byCost"][name] = {
            "costPct": c,
            "avgNetPct": round(sum(vals) / len(vals), 4),
            "positive": bool(sum(vals) > 0),
            "pf": _pf(sum(v for v in vals if v > 0), abs(sum(v for v in vals if v < 0))),
        }
    return out


def reconcile(entries: list[dict], *, history: list[dict] | None = None,
              as_of: str | None = None) -> dict:
    """일일 대사 — 종이 장부 ↔ 추천 기록(data.history) · 수익률 재계산 · 중복/고아 거래 검사.

    · 빈 장부(0건)도 PASS — '거래 없음'을 오류로 만들지 않는다(가짜 거래 금지).
    · 각 레코드 validate_entry 규칙 위반 · 중복 id · 청산 수익률 재계산(gross/net) 불일치 ·
      진입일이 기준일 as_of 이후(미래 거래) · history 가 있으면 신호일 기록/종목 대조(고아 거래 탐지).
    · 반환 {ok, n, empty, closed, open, unavailable, issues[], warnings[], checked{}}
    """
    issues: list[str] = []
    warnings: list[str] = []
    entries = entries if isinstance(entries, list) else []
    hist = None
    if history is not None:
        hist = [h for h in history if isinstance(h, dict)]
    seen: set[str] = set()
    dup_count = 0
    linked = 0
    for i, r in enumerate(entries, 1):
        if not isinstance(r, dict):
            issues.append(f"#{i}: 레코드가 dict 아님")
            continue
        rid = str(r.get("id") or f"#{i}")
        for e in validate_entry(r):
            issues.append(f"{rid}: {e}")
        if r.get("id") in seen:
            dup_count += 1
            issues.append(f"{rid}: 중복 id")
        seen.add(r.get("id"))
        st = r.get("status")
        if st == "closed":
            ref, ex = r.get("entryRefPrice"), r.get("exitPrice")
            gp = r.get("grossReturnPct")
            if _num(ref) and _num(ex) and ref > 0 and gp is not None:
                calc = round((float(ex) / float(ref) - 1.0) * 100.0, 4)
                if abs(calc - float(gp)) > 0.05:
                    issues.append(f"{rid}: grossReturnPct {gp} ≠ 재계산 {calc} (청산가/기준가 불일치)")
            if gp is not None and r.get("netReturnPct") is not None:
                want = net_return_pct(float(gp), float(r.get("costPct", COST_BASE_PCT)))
                if abs(want - float(r["netReturnPct"])) > 0.05:
                    issues.append(f"{rid}: netReturnPct {r['netReturnPct']} ≠ 재계산 {want} (비용 반영 불일치)")
        ed = str(r.get("entryDate") or "")
        if as_of and ed and st in ("open", "closed") and ed > str(as_of):
            issues.append(f"{rid}: 진입일 {ed} 이 기준일 {as_of} 이후(미래 거래)")
        if hist is not None:
            sd = str(r.get("signalDate") or "")
            hit = None
            for h in hist:
                if str(h.get("date") or "") == sd:
                    hit = h
                    break
            if hit is None:
                issues.append(f"{rid}: 신호일 {sd} 기록이 history 에 없음(고아 거래)")
            else:
                linked += 1
                tk, code = str(r.get("track") or ""), str(r.get("code") or "")
                picks = (((hit.get("tracks") or {}).get(tk) or {}).get("picks") or [])
                codes = {str(p.get("code")) for p in picks if isinstance(p, dict)}
                if code not in codes:
                    issues.append(f"{rid}: history {sd} Track {tk} 추천에 {code} 없음(불일치)")
        if st == "open" and as_of and ed and ed < str(as_of):
            warnings.append(f"{rid}: 진입일 {ed} · 기준일 {as_of} — 청산 기록 없음(계속 보유 중)")
    agg = aggregate(entries)
    if agg["n"] != len(entries):
        issues.append(f"집계 건수 {agg['n']} ≠ 장부 {len(entries)}건")
    return {
        "ok": not issues,
        "n": len(entries),
        "empty": len(entries) == 0,
        "closed": agg.get("closed", 0),
        "open": agg.get("open", 0),
        "unavailable": agg.get("unavailable", 0),
        "issues": issues,
        "warnings": warnings,
        "checked": {"duplicates": dup_count, "historyLinked": linked if hist is not None else None,
                    "historyProvided": hist is not None, "asOf": as_of},
        "note": "빈 장부 0건 PASS(가짜 거래 없음)" if not entries else ("대사 PASS" if not issues else "대사 불일치"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="비용 포함 종이 거래 장부")
    ap.add_argument("cmd", choices=["init", "summary", "list", "reconcile"])
    ap.add_argument("--file", default=None)
    ap.add_argument("--history", default=None, help="대사용 data.json 경로(선택)")
    ap.add_argument("--as-of", default=None, help="대사 기준일 YYYY-MM-DD(선택)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    path = a.file or default_ledger_path()
    if a.cmd == "init":
        init_ledger(path)
        print(f"paper ledger ready: {path} — {len(load_ledger(path))}건 (빈 장부로 시작 · 가짜 거래 없음)")
        return 0
    if a.cmd == "list":
        entries = load_ledger(path)
        if a.json:
            print(json.dumps(entries, ensure_ascii=False))
        else:
            for r in entries:
                print(f"{r.get('id')} · {r.get('name')} · 진입 {r.get('entryDate')} {r.get('entryRefPrice', 'unavailable')} · {r.get('status')}")
            print(f"total {len(entries)}건")
        return 0
    if a.cmd == "reconcile":
        entries = load_ledger(path)
        history = None
        if a.history:
            dj = json.load(open(a.history, encoding="utf-8"))
            history = dj.get("history") if isinstance(dj, dict) else dj
        rec = reconcile(entries, history=history, as_of=a.as_of)
        if a.json:
            print(json.dumps(rec, ensure_ascii=False))
        else:
            tag = "PASS" if rec["ok"] else "FAIL"
            print(f"[{tag}] paper ledger reconcile — n={rec['n']} (청산 {rec['closed']} · 열림 {rec['open']} · 확인 불가 {rec['unavailable']}) · {rec['note']}")
            for x in rec["issues"][:10]:
                print("  - " + x)
            for x in rec["warnings"][:5]:
                print("  ! " + x)
        return 0 if rec["ok"] else 1
    entries = load_ledger(path)
    agg = aggregate(entries)
    if a.json:
        print(json.dumps(agg, ensure_ascii=False))
    else:
        print(f"paper ledger n={agg['n']} (청산 {agg['closed']} · 열림 {agg['open']} · 확인 불가 {agg['unavailable']})")
        if agg["closed"]:
            print(f"  평균 순수익률 {agg['avgNetPct']}% · 승률 {agg['winRatePct']}% · PF {agg['pf']}")
            for k, v in agg["byCost"].items():
                print(f"  비용 {v['costPct']}% → 평균 {v['avgNetPct']}% (양수 {v['positive']})")
        else:
            print("  청산 표본 없음 — 0건 기준 (가짜 거래 금지)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
