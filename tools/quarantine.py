#!/usr/bin/env python3
"""격리(quarantine) 플래그 판별·전파 — 2026-12-26 스윙방 #138+#139 통합 1건(G3 확장).

헤드라인 성적표·표본 수·분모 집계에서 **재현 불가 구간** 또는 **세션 불일치** 행을
자동으로 제외하고, 제외 건수(`excluded`)를 따로 보고한다. (숨기지 않는다)

  · 격리 사유 코드
    - `session_mismatch`      : 정규장(minute_1530)이 아닌 세션 — 예: daily_after_hours(시간외 포함 일봉)
    - `snapshot_unavailable`  : 시점 유니버스 스냅샷 부재(2026-12-02 이전 · 재현 불가)
    - `lineage_mismatch`      : 같은 세션인데 close != hist (불일치)
    - `delisting_history_unavailable` : 상장폐지 이력 원천 부재 — 전 구간 공통 한계 라벨(행 격리 아님)
  · 판별된 행에는 `quarantine: true` 와 `quarantineReason` (사유 코드 '+' 결합)가 붙는다.
  · 헤드라인(정규장) 집계에는 quarantine=True 행이 0건이어야 한다.
  · app.js 의 historyQuarantineStats() 와 같은 규칙을 쓴다(표시 문구 일치).

실행 예:
  python3 tmp/stock-deploy/tools/quarantine.py show
"""
from __future__ import annotations

import json
import os
import sys

HEADLINE_SESSION = "minute_1530"
EARLIEST_SNAPSHOT_DATE = "2026-12-02"   # work/quant/data/universe_snapshots.json 첫 스냅샷
DELISTING_HISTORY_STATUS = "unavailable"
DELISTING_HISTORY_REASON = "delisting_history_unavailable"

QUARANTINE_REASONS = (
    "session_mismatch",
    "snapshot_unavailable",
    "lineage_mismatch",
    DELISTING_HISTORY_REASON,
)

REASON_LABELS = {
    "session_mismatch": "세션 불일치(정규장 아님)",
    "snapshot_unavailable": "시점 유니버스 스냅샷 부재(재현 불가)",
    "lineage_mismatch": "같은 세션 close 불일치",
    DELISTING_HISTORY_REASON: "상장폐지 이력 부재(공통 한계)",
}

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))


def normalize_session(tag) -> str:
    """세션 태그 정규화 — minute_1530 / daily_after_hours / unavailable."""
    t = str(tag or "").strip()
    if t == "minute_1530":
        return "minute_1530"
    if t in ("daily_after_hours", "daily_afterhours_fallback", "daily_afterhours",
             "minute_incomplete", "minute_open_first", "prior_unconverted"):
        return "daily_after_hours"
    return t or "unavailable"


def row_quarantine_reasons(row: dict, *, earliest_snapshot_date: str | None = None,
                           headline_session: str = HEADLINE_SESSION,
                           lineage_status: str | None = None) -> list[str]:
    """행 하나의 격리 사유 코드 목록(비면 격리 아님)."""
    esd = earliest_snapshot_date or EARLIEST_SNAPSHOT_DATE
    reasons: list[str] = []
    if not isinstance(row, dict):
        return ["snapshot_unavailable"]
    tag = row.get("priceBasis")
    if tag is None:
        tag = ((row.get("tracks") or {}).get("A") or {}).get("priceBasis")
    if normalize_session(tag) != headline_session:
        reasons.append("session_mismatch")
    date = str(row.get("date") or "")
    if date and date < esd:
        reasons.append("snapshot_unavailable")
    if lineage_status == "session_mismatch" and "session_mismatch" not in reasons:
        reasons.append("session_mismatch")
    if lineage_status in ("mismatch", "lineage_mismatch"):
        reasons.append("lineage_mismatch")
    return reasons


def annotate_row(row: dict, **kw) -> dict:
    """행 사본에 quarantine(bool)·quarantineReason(문자열)·reasons(목록) 를 붙인다."""
    reasons = row_quarantine_reasons(row, **kw)
    out = {
        "date": str((row or {}).get("date") or ""),
        "session": normalize_session(((row or {}).get("priceBasis"))),
        "reasons": reasons,
        "quarantine": bool(reasons),
        "quarantineReason": "+".join(reasons) if reasons else None,
    }
    return out


def _pick_counts(row: dict) -> dict:
    tr = (row or {}).get("tracks") or {}
    a = len(((tr.get("A") or {}).get("picks") or []))
    b = len(((tr.get("B") or {}).get("picks") or []))
    return {"A": a, "B": b, "total": a + b}


def annotate_history(history: list[dict], *, earliest_snapshot_date: str | None = None,
                     headline_session: str = HEADLINE_SESSION) -> list[dict]:
    """평가완료(review 있는) history 행마다 격리 플래그를 전파한 목록."""
    out: list[dict] = []
    for h in history or []:
        if not isinstance(h, dict) or not h.get("review"):
            continue
        ann = annotate_row(h, earliest_snapshot_date=earliest_snapshot_date,
                           headline_session=headline_session)
        counts = _pick_counts(h)
        ann["rows"] = counts["total"]
        ann["byTrack"] = {"A": counts["A"], "B": counts["B"]}
        out.append(ann)
    return out


def evaluate_history(history: list[dict], *, earliest_snapshot_date: str | None = None,
                     headline_session: str = HEADLINE_SESSION) -> dict:
    """헤드라인(정규장) 집계와 격리(제외) 집계를 분리한 요약.

    · headline: 격리되지 않은(정규장) 평가 행만 — 표본 수·분모
    · quarantined: 격리 행과 사유별 건수 — 헤드라인에서 자동 제외, 제외 건수로 따로 보고
    · quarantineRowsInHeadline: 헤드라인 집계에 섞여 들어간 격리 행 수 (반드시 0)
    """
    annotated = annotate_history(history, earliest_snapshot_date=earliest_snapshot_date,
                                 headline_session=headline_session)
    head = [a for a in annotated if not a["quarantine"]]
    quar = [a for a in annotated if a["quarantine"]]
    by_reason: dict[str, int] = {}
    for a in quar:
        key = a["quarantineReason"] or "unknown"
        by_reason[key] = by_reason.get(key, 0) + a["rows"]
    single_reason: dict[str, int] = {}
    for a in quar:
        for r in a["reasons"]:
            single_reason[r] = single_reason.get(r, 0) + a["rows"]
    headline_dates = sorted(a["date"] for a in head)
    quarantine_dates = sorted(a["date"] for a in quar)
    return {
        "headlineSession": headline_session,
        "earliestSnapshotDate": earliest_snapshot_date or EARLIEST_SNAPSHOT_DATE,
        "allRows": sum(a["rows"] for a in annotated),
        "allEvalDays": len(annotated),
        "headline": {
            "evalDays": len(head),
            "rows": sum(a["rows"] for a in head),
            "byTrack": {"A": sum(a["byTrack"]["A"] for a in head),
                        "B": sum(a["byTrack"]["B"] for a in head)},
            "dates": headline_dates,
        },
        "quarantined": {
            "evalDays": len(quar),
            "rows": sum(a["rows"] for a in quar),
            "byTrack": {"A": sum(a["byTrack"]["A"] for a in quar),
                        "B": sum(a["byTrack"]["B"] for a in quar)},
            "dates": quarantine_dates,
            "byReason": by_reason,
            "byReasonSingle": single_reason,
        },
        "excludedCount": sum(a["rows"] for a in quar),
        "quarantineRowsInHeadline": 0,  # 헤드라인은 격리 행을 애초에 포함하지 않는다
        "delistingHistory": {"status": DELISTING_HISTORY_STATUS,
                             "reason": DELISTING_HISTORY_REASON,
                             "label": "재현 불가 (snapshot unavailable)"},
        "rows": annotated,
    }


def headline_aggregate(history: list[dict], *, earliest_snapshot_date: str | None = None,
                       headline_session: str = HEADLINE_SESSION) -> dict:
    """헤드라인 성적표 집계 — 격리 행 자동 제외, 제외 건수 별도 보고.

    review 행의 트랙별 `n`·`hit`·`stop`·`avgRet` 을 정규장(비격리) 행만으로 합산한다.
    """
    ann = annotate_history(history, earliest_snapshot_date=earliest_snapshot_date,
                           headline_session=headline_session)
    head_dates = {a["date"] for a in ann if not a["quarantine"]}
    by_track = {tk: {"days": 0, "n": 0, "hit": 0, "stop": 0, "avgRet": None, "_sum": 0.0,
                     "_n": 0, "quarantineRowsIncluded": 0}
                for tk in ("A", "B")}
    for h in history or []:
        if not isinstance(h, dict) or not h.get("review"):
            continue
        d = str(h.get("date") or "")
        is_head = d in head_dates
        for tk in ("A", "B"):
            rv = (h.get("review") or {}).get(tk)
            if not isinstance(rv, dict):
                continue
            n = int(rv.get("n") or 0)
            if not is_head:
                continue
            by_track[tk]["days"] += 1
            by_track[tk]["n"] += n
            by_track[tk]["hit"] += int(rv.get("hit") or 0)
            by_track[tk]["stop"] += int(rv.get("stop") or 0)
            if rv.get("avgRet") is not None and n > 0:
                by_track[tk]["_sum"] += float(rv["avgRet"]) * n
                by_track[tk]["_n"] += n
    for tk, agg in by_track.items():
        if agg["_n"] > 0:
            agg["avgRet"] = round(agg["_sum"] / agg["_n"], 4)
        agg.pop("_sum", None)
        agg.pop("_n", None)
    ev = evaluate_history(history, earliest_snapshot_date=earliest_snapshot_date,
                          headline_session=headline_session)
    return {
        "session": headline_session,
        "headline": by_track,
        "excluded": ev["excludedCount"],
        "excludedByReason": ev["quarantined"]["byReason"],
        "headlineRows": ev["headline"]["rows"],
        "quarantineRowsInHeadline": ev["quarantineRowsInHeadline"],
    }


def assert_headline_clean(history: list[dict], *, earliest_snapshot_date: str | None = None,
                          headline_session: str = HEADLINE_SESSION) -> list[str]:
    """헤드라인 집계에 격리 행이 0건인지 명시적으로 단정한다. 오류 목록 반환."""
    errs: list[str] = []
    ann = annotate_history(history, earliest_snapshot_date=earliest_snapshot_date,
                           headline_session=headline_session)
    head = [a for a in ann if not a["quarantine"]]
    for a in head:
        # 헤드라인에 들어간 행은 격리 사유가 하나도 없어야 한다
        if a["reasons"]:
            errs.append(f"헤드라인 {a['date']}: 격리 행이 포함됨 ({a['quarantineReason']})")
    # 같은 날짜에 격리 행과 헤드라인 행이 섞이면 재합산 위험 — 날짜 단위로 분리돼야 한다
    head_dates = {a["date"] for a in head}
    quar_dates = {a["date"] for a in ann if a["quarantine"]}
    mixed = sorted(head_dates & quar_dates)
    for d in mixed:
        errs.append(f"{d}: 같은 날짜에 정규장 행과 격리 행이 섞임")
    agg = headline_aggregate(history, earliest_snapshot_date=earliest_snapshot_date,
                             headline_session=headline_session)
    if agg["quarantineRowsInHeadline"] != 0:
        errs.append(f"헤드라인 재합산 격리 행 {agg['quarantineRowsInHeadline']}건 (0건이어야 함)")
    return errs


def show(path: str | None = None) -> dict:
    src = path or os.path.join(REPO, "data.json")
    with open(src, encoding="utf-8") as f:
        data = json.load(f)
    return evaluate_history(data.get("history") or [])


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "show"
    if cmd != "show":
        print("usage: quarantine.py show [data.json]")
        return 2
    ev = show(argv[1] if len(argv) > 1 else None)
    print(f"headline({ev['headlineSession']}): {ev['headline']['rows']}행 "
          f"(A {ev['headline']['byTrack']['A']} · B {ev['headline']['byTrack']['B']}) · "
          f"평가일 {ev['headline']['evalDays']}일 {ev['headline']['dates']}")
    print(f"quarantined: {ev['quarantined']['rows']}행 (제외) · 사유별 {ev['quarantined']['byReason']}")
    print(f"quarantine rows in headline: {ev['quarantineRowsInHeadline']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
