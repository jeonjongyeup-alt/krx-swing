#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""외부 확정 시세 대조 정책 (P0-4 · 감사 CD7 보강).

외부 확정 시세 파일 `work/quant/data/krx_confirm_<YYYYMMDD>.json` 이 있으면 픽 종목 종가(clpr)를
자동 대조한다. 없거나 공식 게시가 지연되면 **실패 정책은 WARN** 이다:
  · 기본값: `WARN / 임시 방어선 — 정본 전환 완료 아님` · `매수 잠금 유지`
  · 이 대조는 임시 방어선이며 공공데이터포털 정본 전환(DA1)을 완료한 것이 아니다.
  · 파일이 없거나 게시 기한(기준일+1일 13:00 KST · 공공데이터포털 갱신 규칙)을 지났으면
    WARN 상태로 남기고 G16 은 통과하되, 화면(기준 띠)·로그·verify_all 결과에 WARN 문구를 강제 노출한다.
  · 파일이 있는데 값이 불일치하면 WARN 이 아니라 FAIL(불일치 오류)이다.
  · 매수 잠금은 externalConfirm.buyLock = True 로 항상 유지한다(검증 전용 상태).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

POLICY = "WARN"
WARN_LABEL = "WARN / 임시 방어선 — 정본 전환 완료 아님"
LOCK_TEXT = "매수 잠금 유지"
FILE_PREFIX = "krx_confirm_"
OFFICIAL_ARRIVAL_HHMM = "13:00"


def confirm_filename(base_date: str) -> str:
    return f"{FILE_PREFIX}{str(base_date).replace('-', '')}.json"


def expected_publish_kst(base_date: str) -> str | None:
    """공식 시세 게시 하한: 기준일(신호일)+1일 13:00 KST (공식 갱신 규칙 · calendar day +1)."""
    try:
        d = datetime.strptime(str(base_date)[:10], "%Y-%m-%d").replace(tzinfo=KST)
    except Exception:  # noqa: BLE001
        return None
    p = (d + timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    return p.isoformat(timespec="seconds")


def evaluate(base_date: str, picks: list[dict], data_dir: str, now: datetime | None = None,
             exists: bool | None = None, raw: dict | list | None = None) -> dict:
    """외부 확정 시세 대조 상태를 계산한다(파일 읽기는 data_dir 기준).

    반환: {policy, label, lockText, buyLock, status, warn, fail, matched, total, file, fileExists,
           expectedPublishKst, detail}
    status: confirmed | missing | delayed | mismatch | error
    """
    import json
    import os

    now = (now or datetime.now(KST)).astimezone(KST)
    fname = confirm_filename(base_date)
    path = os.path.join(data_dir, fname) if data_dir else fname
    exp = expected_publish_kst(base_date)
    total = len(picks)
    codes = {str((p or {}).get("code")): p for p in picks if isinstance(p, dict)}

    out = {
        "policy": POLICY, "label": WARN_LABEL, "lockText": LOCK_TEXT, "buyLock": True,
        "status": "missing", "warn": True, "fail": False, "matched": 0, "total": total,
        "file": fname, "fileExists": False, "expectedPublishKst": exp,
        "note": "외부 확정 시세 대조는 임시 방어선이다 — 공공데이터포털 정본 전환 완료가 아니다.",
    }

    if exists is None:
        exists = bool(path) and os.path.exists(path)
    out["fileExists"] = bool(exists)

    if not exists:
        delayed = False
        if exp:
            try:
                delayed = now >= datetime.fromisoformat(exp)
            except Exception:  # noqa: BLE001
                delayed = False
        out["status"] = "delayed" if delayed else "missing"
        why = (f"공식 게시 지연(기한 {exp} 경과 · 현재 {now.isoformat(timespec='seconds')})" if delayed
               else f"외부 확정 시세 파일 없음(게시 기한 {exp} 이전)")
        out["detail"] = (f"{WARN_LABEL} · {LOCK_TEXT} · {why} · 파일 {fname} — "
                         "임시 방어선이며 정본 전환 완료 아님(로컬 정규장 15:30 재확인만 유효)")
        return out

    # 파일이 있으면 자동 대조
    try:
        if raw is None:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        erows = raw if isinstance(raw, list) else ((raw or {}).get("rows") or [])
        emap = {str(x.get("code")): x for x in erows if isinstance(x, dict)}
        matched = 0
        mism = []
        for code, p in codes.items():
            e = emap.get(code)
            try:
                ok = e is not None and e.get("clpr") is not None and abs(float(e.get("clpr")) - float(p.get("close"))) < 0.01
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                matched += 1
            else:
                mism.append(code)
        out["matched"] = matched
        if total and matched == total:
            out["status"] = "confirmed"
            out["warn"] = False
            out["fail"] = False
            out["detail"] = (f"외부 확정 소스 clpr 종가 대조 {matched}/{total} 일치"
                             "(거래량·거래대금은 세션 정의 불일치로 비교 제외) — "
                             f"임시 방어선(정본 전환 완료 아님) · {LOCK_TEXT}")
        else:
            out["status"] = "mismatch"
            out["warn"] = True
            out["fail"] = True
            out["detail"] = (f"외부 확정 소스 clpr 종가 대조 {matched}/{total} 불일치(코드 {', '.join(mism[:5])}) — "
                             f"{WARN_LABEL}")
        return out
    except Exception as e:  # noqa: BLE001
        out["status"] = "error"
        out["warn"] = True
        out["fail"] = True
        out["detail"] = f"외부 확정 소스 파일 오류: {type(e).__name__}: {e}"
        return out
