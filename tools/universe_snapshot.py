#!/usr/bin/env python3
"""시점 기준 유니버스 스냅샷 식별자(universeSnapshotId) · 상장폐지/거래정지 이력 보존 틀.

2026-12-26 스윙방 승인 ① — 생존 편향 차단을 위한 최소 골격.

  · 입력: work/quant/data/universe_raw*.json (네이버 금융 시가총액 목록 스냅샷)
  · 출력: work/quant/data/universe_snapshots.json (기계용 레지스트리)
  · universeSnapshotId = "us1-<YYYYMMDD>-<구성 종목 해시 12자>" (표시용)
  · 레지스트리에는 전체 64자 SHA-256 해시(`fullHash`)를 함께 저장한다(표시 ID 앞 12자와 일치 검증).
  · 스키마(universe-snapshot-v2) 필드: effectiveFrom·effectiveTo·listedDate·delistedDate·
    haltReason·priceAdjustFactor·source·collectedAt·calendarVersion — 원천에 값이 없으면
    지어내지 않고 null + `unavailableFields` 로 정직하게 표기한다.
  · 스냅샷이 없는 시점은 절대 가짜 구성 종목으로 채우지 않고
    `재현 불가 (snapshot unavailable)` 로 표시한다.
  · 상장폐지 이력은 로컬에 원천 목록이 없으므로 `재현 불가 (snapshot unavailable)` 로 유지한다.

실행:
  python3 tmp/stock-deploy/tools/universe_snapshot.py build     # 레지스트리 생성
  python3 tmp/stock-deploy/tools/universe_snapshot.py check     # 검증 (종료코드 0/1)
  python3 tmp/stock-deploy/tools/universe_snapshot.py lookup 2026-12-24
  python3 tmp/stock-deploy/tools/universe_snapshot.py lookup 2026-11-30
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

SCHEMA_VERSION = "universe-snapshot-v2"
REGISTRY_NAME = "universe_snapshots.json"
UNAVAILABLE_LABEL = "재현 불가 (snapshot unavailable)"
DEFAULT_CALENDAR_VERSION = None   # manifest.json 의 krxCalendarVersion 이 있을 때만 채운다
SCHEMA_FIELDS = ("effectiveFrom", "effectiveTo", "listedDate", "delistedDate",
                 "haltReason", "priceAdjustFactor", "source", "collectedAt", "calendarVersion")
KST = timezone(timedelta(hours=9))

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))


def default_data_dir() -> str:
    return os.environ.get("KRX_QUANT_DATA") or os.path.join(WS, "work", "quant", "data")


def default_registry_path(data_dir: str | None = None) -> str:
    return os.path.join(data_dir or default_data_dir(), REGISTRY_NAME)


# ---------------------------------------------------------------------------
# 순수 함수 — 해시 · 정규화
# ---------------------------------------------------------------------------
def constituent_hash(rows: list[dict]) -> str:
    """구성 종목 해시(sha256). 종목코드·시장·상품유형·거래가능 상태·상태만 포함한다.

    가격(close)·비율(ratio)·시총(mv)처럼 매일 달라지는 값은 넣지 않는다 —
    같은 구성 종목이면 같은 해시가 나와야 시점 비교가 가능하다.
    """
    lines = []
    for r in rows:
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        lines.append("|".join([
            code,
            str(r.get("market") or ""),
            str(r.get("endType") or ""),
            str(r.get("tradable") or ""),
            str(r.get("status") or ""),
        ]))
    lines.sort()
    h = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    return "sha256:" + h


def make_universe_snapshot_id(effective_date: str, c_hash: str) -> str:
    """us1-YYYYMMDD-<구성 해시 앞 12자> — 시점과 구성을 함께 식별한다."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(effective_date or "")):
        raise ValueError(f"effective_date 형식 오류: {effective_date!r}")
    hexpart = str(c_hash).split(":", 1)[-1]
    if len(hexpart) < 12:
        raise ValueError("constituent hash too short")
    return "us1-" + effective_date.replace("-", "") + "-" + hexpart[:12]


def _max_traded(rows: list[dict]) -> str | None:
    vals = [str(r.get("traded") or "") for r in rows if r.get("traded")]
    return max(vals) if vals else None


def effective_date_of(rows: list[dict], source_file: str = "") -> str:
    """유효일 = 스냅샷 응답의 최대 traded 일자. 없으면 파일명 _MMDD 로 보정(연도는 2026)."""
    mt = _max_traded(rows)
    if mt and re.match(r"\d{4}-\d{2}-\d{2}", mt):
        return mt[:10]
    m = re.search(r"_(\d{2})(\d{2})\.json$", source_file or "")
    if m:
        return f"2026-{m.group(1)}-{m.group(2)}"
    raise ValueError("유효일을 판정할 수 없는 스냅샷 (traded·파일명 모두 없음)")


def full_hash_of(c_hash: str) -> str:
    """constituentHash('sha256:<64hex>') 에서 전체 64자 SHA-256 해시(hex)만 꺼낸다."""
    hexpart = str(c_hash).split(":", 1)[-1].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", hexpart):
        raise ValueError(f"전체 SHA-256 해시(64자) 형식 오류: {c_hash!r}")
    return hexpart


def _collected_at(source_file: str) -> str | None:
    """수집 시각 — 원본 파일이 실제로 있으면 파일 mtime(KST)을 쓰고, 없으면 null(추정 금지)."""
    try:
        if source_file and os.path.exists(source_file):
            ts = datetime.fromtimestamp(os.path.getmtime(source_file), tz=KST)
            return ts.isoformat(timespec="seconds")
    except OSError:
        return None
    return None


def manifest_calendar_version(repo: str | None = None) -> str | None:
    """tmp/stock-deploy/manifest.json 의 krxCalendarVersion (없으면 null)."""
    path = os.path.join(repo or REPO, "manifest.json")
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
        v = m.get("krxCalendarVersion") or (m.get("krxCalendar") or {}).get("version")
        return str(v) if v else None
    except Exception:  # noqa: BLE001
        return None


def build_snapshot_entry(rows: list[dict], source_file: str,
                         calendar_version: str | None = DEFAULT_CALENDAR_VERSION) -> dict:
    """universe_raw 목록 → 시점 스냅샷 메타 엔트리."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("빈 유니버스 스냅샷은 등록하지 않는다")
    eff = effective_date_of(rows, source_file)
    c_hash = constituent_hash(rows)
    full_hash = full_hash_of(c_hash)
    stocks = [r for r in rows if r.get("endType") == "stock"]
    halt = [r for r in rows if r.get("tradable") == "halt"]
    stopped = [r for r in rows if r.get("tradable") in ("stop", "stopped")]
    tradable = [r for r in rows if r.get("tradable") == "tradable"]
    # 원천(universe_raw)에 없는 필드는 지어내지 않고 null — 스키마 필드는 항상 키를 둔다
    unavailable_fields = ["effectiveTo", "listedDate", "delistedDate", "haltReason", "priceAdjustFactor"]
    if _collected_at(source_file) is None:
        unavailable_fields.append("collectedAt")
    if not calendar_version:
        unavailable_fields.append("calendarVersion")
    return {
        "universeSnapshotId": make_universe_snapshot_id(eff, c_hash),
        "fullHash": full_hash,
        "effectiveDate": eff,
        "effectiveFrom": eff,
        "effectiveTo": None,
        "listedDate": None,
        "delistedDate": None,
        "haltReason": None,
        "priceAdjustFactor": None,
        "status": "available",
        "sourcePublishedAt": _max_traded(rows),
        "sourceFile": os.path.basename(source_file),
        "source": "네이버 금융 시가총액 목록 스냅샷(work/quant/data/universe_raw*.json)",
        "collectedAt": _collected_at(source_file),
        "collectedAtBasis": "원본 파일 mtime(KST) · 파일이 없으면 null",
        "calendarVersion": calendar_version,
        "calendarVersionBasis": "tmp/stock-deploy/manifest.json krxCalendarVersion" if calendar_version else "원천 없음 — null",
        "unavailableFields": unavailable_fields,
        "unavailableLabel": UNAVAILABLE_LABEL,
        "constituentCount": len(rows),
        "stockCount": len(stocks),
        "etfCount": sum(1 for r in rows if r.get("endType") == "etf"),
        "etnCount": sum(1 for r in rows if r.get("endType") == "etn"),
        "tradableCount": len(tradable),
        "tradingHaltCount": len(halt),
        "stoppedCount": len(stopped),
        "constituentHash": c_hash,
        "suspensionHistory": {
            "asOf": eff,
            "count": len(halt) + len(stopped),
            "items": [
                {"code": str(r.get("code")), "name": str(r.get("name") or ""),
                 "tradable": str(r.get("tradable") or "")}
                for r in sorted(halt + stopped, key=lambda x: str(x.get("code")))
            ],
            "note": "스냅샷 시점의 거래정지(halt)·거래중지(stop) 종목 — 시점별 파일로 누적 보존해야 이력이 된다 (원천에 정지 사유가 없어 haltReason 은 null)",
        },
        "delistingHistory": {
            "status": "unavailable",
            "label": UNAVAILABLE_LABEL,
            "note": "로컬에 상장폐지 종목 원천 목록이 없어 상장폐지 이력은 복원 불가 — 생존 편향 라벨 유지",
        },
    }


def unavailable_entry(effective_date: str, reason: str | None = None) -> dict:
    """스냅샷이 없는 시점의 정직한 표기 — 가짜 구성 종목을 만들지 않는다."""
    return {
        "effectiveDate": effective_date,
        "status": "unavailable",
        "universeSnapshotId": None,
        "label": UNAVAILABLE_LABEL,
        "reason": reason or "해당 시점 universe_raw 스냅샷 파일 없음 — 가짜 구성 종목으로 채우지 않음",
    }


# ---------------------------------------------------------------------------
# 레지스트리 생성 · 검증 · 조회
# ---------------------------------------------------------------------------
def _candidate_files(data_dir: str) -> list[str]:
    files = sorted(glob.glob(os.path.join(data_dir, "universe_raw*.json")))
    # 대표 파일(universe_raw_YYYYMMDD.json) 우선, universe_raw.json 은 최신 별칭으로 둔다
    named = [f for f in files if re.search(r"universe_raw_\d{4}\.json$", f)]
    plain = [f for f in files if os.path.basename(f) == "universe_raw.json"]
    return named + plain


def build_registry(data_dir: str | None = None, now: datetime | None = None) -> dict:
    data_dir = data_dir or default_data_dir()
    cal_ver = manifest_calendar_version()
    by_date: dict[str, dict] = {}
    aliases: list[str] = []
    for path in _candidate_files(data_dir):
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
        entry = build_snapshot_entry(rows, path, calendar_version=cal_ver)
        eff = entry["effectiveDate"]
        if eff in by_date:
            # 같은 유효일이면 먼저(_YYYYMMDD 파일) 등록을 유지하고 별칭만 기록
            if entry["universeSnapshotId"] != by_date[eff]["universeSnapshotId"]:
                raise ValueError(f"같은 유효일 {eff} 의 구성 해시가 다름: {os.path.basename(path)}")
            aliases.append(os.path.basename(path))
            continue
        by_date[eff] = entry
    if not by_date:
        raise ValueError(f"유니버스 스냅샷 파일이 없습니다: {data_dir}")
    dates = sorted(by_date)
    generated = (now or datetime.now(KST)).isoformat(timespec="seconds")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": generated,
        "registryNote": "시점 기준 유니버스 식별자 색인 — 스냅샷이 없는 시점은 '재현 불가 (snapshot unavailable)' 로만 표기한다",
        "availableDates": dates,
        "snapshots": {d: by_date[d] for d in dates},
        "coverage": {
            "firstAvailableDate": dates[0],
            "lastAvailableDate": dates[-1],
            "unavailableBefore": dates[0],
            "unavailableLabel": UNAVAILABLE_LABEL,
            "delistingHistoryStatus": "unavailable",
            "delistingHistoryLabel": UNAVAILABLE_LABEL,
            "note": f"{dates[0]} 이전 구간과 상장폐지 이력은 스냅샷 원천이 없어 복원할 수 없음(가짜 데이터 금지)",
        },
        "aliasFiles": aliases,
    }


def write_registry(registry: dict, out_path: str | None = None) -> str:
    out_path = out_path or default_registry_path()
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(registry, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, out_path)
    return out_path


def load_registry(path: str | None = None, data_dir: str | None = None) -> dict:
    path = path or default_registry_path(data_dir)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def lookup(registry: dict, effective_date: str) -> dict:
    """시점 조회 — 있으면 스냅샷 엔트리, 없으면 '재현 불가' 엔트리(가짜 금지)."""
    snaps = registry.get("snapshots") or {}
    if effective_date in snaps:
        return snaps[effective_date]
    return unavailable_entry(effective_date)


def validate_registry(registry: dict, data_dir: str | None = None, recompute: bool = True) -> list[str]:
    """레지스트리 검증 — 오류 목록(빈 목록 = 통과)."""
    errors: list[str] = []
    if not isinstance(registry, dict):
        return ["registry 가 dict 아님"]
    if registry.get("schemaVersion") != SCHEMA_VERSION:
        errors.append(f"schemaVersion 기대 {SCHEMA_VERSION} 실제 {registry.get('schemaVersion')!r}")
    snaps = registry.get("snapshots")
    if not isinstance(snaps, dict) or not snaps:
        errors.append("snapshots 비어 있음")
        return errors
    cov = registry.get("coverage") or {}
    if cov.get("unavailableLabel") != UNAVAILABLE_LABEL:
        errors.append("coverage.unavailableLabel 이 '재현 불가 (snapshot unavailable)' 가 아님")
    if cov.get("delistingHistoryLabel") != UNAVAILABLE_LABEL:
        errors.append("delistingHistoryLabel 이 '재현 불가 (snapshot unavailable)' 가 아님")
    dates = sorted(snaps)
    if registry.get("availableDates") != dates:
        errors.append("availableDates 가 snapshots 키와 불일치")
    if cov.get("firstAvailableDate") != dates[0] or cov.get("lastAvailableDate") != dates[-1]:
        errors.append("coverage 첫/끝 날짜 불일치")
    seen_ids: set[str] = set()
    for d in dates:
        e = snaps[d]
        if e.get("status") != "available":
            errors.append(f"{d}: status 가 available 아님")
        if e.get("effectiveDate") != d:
            errors.append(f"{d}: effectiveDate 불일치({e.get('effectiveDate')})")
        usid = e.get("universeSnapshotId")
        if not re.fullmatch(r"us1-\d{8}-[0-9a-f]{12}", str(usid or "")):
            errors.append(f"{d}: universeSnapshotId 형식 오류 {usid!r}")
        if usid in seen_ids:
            errors.append(f"{d}: universeSnapshotId 중복 {usid}")
        seen_ids.add(usid)
        for k in ("sourcePublishedAt", "constituentCount", "stockCount", "tradableCount",
                  "tradingHaltCount", "constituentHash"):
            if e.get(k) in (None, "", 0) and k != "tradingHaltCount":
                errors.append(f"{d}: 필드 {k} 누락")
        if not str(e.get("constituentHash", "")).startswith("sha256:"):
            errors.append(f"{d}: constituentHash 형식 오류")
        # fullHash(64자) — 표시 ID 12자와 같은 해시여야 한다
        fh = e.get("fullHash")
        if not isinstance(fh, str) or not re.fullmatch(r"[0-9a-f]{64}", fh):
            errors.append(f"{d}: fullHash(64자 SHA-256) 누락 또는 형식 오류")
        else:
            if isinstance(e.get("constituentHash"), str) and e["constituentHash"] != "sha256:" + fh:
                errors.append(f"{d}: fullHash 가 constituentHash 와 불일치")
            if re.fullmatch(r"us1-\d{8}-[0-9a-f]{12}", str(usid or "")) and not str(usid).endswith(fh[:12]):
                errors.append(f"{d}: universeSnapshotId 12자가 fullHash 앞 12자와 불일치")
        # 스키마 필드 — 원천에 없으면 null 로 정직하게 두되 키는 반드시 있어야 한다
        for k in SCHEMA_FIELDS:
            if k not in e:
                errors.append(f"{d}: 스키마 필드 {k} 누락")
        if e.get("effectiveFrom") != e.get("effectiveDate"):
            errors.append(f"{d}: effectiveFrom 이 effectiveDate 와 불일치")
        for dk in ("effectiveTo", "listedDate", "delistedDate", "haltReason", "priceAdjustFactor"):
            v = e.get(dk)
            if v is not None and not isinstance(v, str):
                errors.append(f"{d}: {dk} 는 문자열 또는 null")
            if dk in ("listedDate", "delistedDate") and v is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                errors.append(f"{d}: {dk} 날짜 형식 오류")
        uf = e.get("unavailableFields")
        if not isinstance(uf, list):
            errors.append(f"{d}: unavailableFields 목록 누락")
        else:
            for dk in ("effectiveTo", "listedDate", "delistedDate", "haltReason", "priceAdjustFactor"):
                if e.get(dk) is None and dk not in uf:
                    errors.append(f"{d}: null 필드 {dk} 가 unavailableFields 에 없음")
                if e.get(dk) is not None and dk in uf:
                    errors.append(f"{d}: 값이 있는 {dk} 가 unavailableFields 에 있음")
        if e.get("collectedAt") is not None and not isinstance(e.get("collectedAt"), str):
            errors.append(f"{d}: collectedAt 은 ISO 문자열 또는 null")
        if e.get("calendarVersion") is not None and not isinstance(e.get("calendarVersion"), str):
            errors.append(f"{d}: calendarVersion 은 문자열 또는 null")
        if e.get("universeSnapshotId") and isinstance(e.get("constituentHash"), str):
            want = make_universe_snapshot_id(d, e["constituentHash"])
            if usid != want:
                errors.append(f"{d}: universeSnapshotId 가 구성 해시와 불일치({usid} ≠ {want})")
        dh = e.get("delistingHistory") or {}
        if dh.get("status") != "unavailable" or dh.get("label") != UNAVAILABLE_LABEL:
            errors.append(f"{d}: delistingHistory 는 '재현 불가 (snapshot unavailable)' 로만 표기해야 함")
        sh = e.get("suspensionHistory") or {}
        if sh.get("count") != len(sh.get("items") or []):
            errors.append(f"{d}: suspensionHistory count 불일치")
        if recompute and data_dir:
            src = os.path.join(data_dir, str(e.get("sourceFile") or ""))
            if not os.path.exists(src):
                errors.append(f"{d}: 원천 파일 없음 {e.get('sourceFile')}")
            else:
                with open(src, encoding="utf-8") as f:
                    rows = json.load(f)
                if constituent_hash(rows) != e.get("constituentHash"):
                    errors.append(f"{d}: 원천 파일과 constituentHash 불일치")
                if len(rows) != e.get("constituentCount"):
                    errors.append(f"{d}: 원천 파일과 constituentCount 불일치")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="시점 기준 유니버스 스냅샷 레지스트리")
    ap.add_argument("cmd", choices=["build", "check", "lookup"])
    ap.add_argument("date", nargs="?", help="lookup 대상 YYYY-MM-DD")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        reg = build_registry(a.data_dir)
        out = write_registry(reg, a.out or default_registry_path(a.data_dir))
        print(f"written {out} — snapshots {len(reg['availableDates'])}개 ({reg['availableDates'][0]} ~ {reg['availableDates'][-1]})")
        for d in reg["availableDates"]:
            e = reg["snapshots"][d]
            print(f"  {d}  {e['universeSnapshotId']}  구성 {e['constituentCount']} (보통주 {e['stockCount']} · 정지 {e['tradingHaltCount']})")
        return 0
    if a.cmd == "check":
        reg = load_registry(a.out, a.data_dir)
        errs = validate_registry(reg, a.data_dir or default_data_dir())
        print(f"universe registry check: {'PASS' if not errs else 'FAIL'} ({len(reg.get('snapshots') or {})} snapshots)")
        for e in errs:
            print("  -", e)
        return 0 if not errs else 1
    # lookup
    if not a.date:
        ap.error("lookup 에 날짜(YYYY-MM-DD)가 필요합니다")
    reg = load_registry(a.out, a.data_dir)
    res = lookup(reg, a.date)
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    elif res.get("status") == "available":
        print(f"{a.date}: {res['universeSnapshotId']} · 구성 {res['constituentCount']} · 원천 공개시각 {res['sourcePublishedAt']}")
    else:
        print(f"{a.date}: {res['label']} — {res['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
