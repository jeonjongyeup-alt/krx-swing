#!/usr/bin/env python3
"""OpenDART 공시·재무 as-of 누수 방지 헬퍼 — 2026-12-26 스윙방 #138+#139 통합 3건(G5 확장).

공시/재무 입력은 **접수시각(filedAt) 이전 판본만** 신호 시각(signalAt)에 쓸 수 있다.
정정공시(amended)가 나중에 접수돼 과거 신호를 소급해 바꾸는 누수(소급 누수)를 차단한다.

레코드 필드:
  · receiptNo   : OpenDART 접수번호 14자리 (YYYYMMDD + 6자리 일련번호),앞 8자리 == filedAt 날짜(KST)
  · filedAt     : 접수시각 ISO-8601 (타임존 포함)
  · isAmendment : 정정공시 여부(bool)
  · vintage     : "original" | "amended"  (isAmendment 와 일치해야 한다)

규칙:
  R1. 필수 필드 존재 · 형식
  R2. receiptNo 앞 8자리 == filedAt 의 KST 날짜
  R3. isAmendment == (vintage == "amended")
  R4. filedAt <= signalAt  — 접수시각 이전 판본만 허용(늦게 접수된 정정공시는 소급 누수 → 차단)
  R5. signalAt 필수(없으면 판정 불가 → 차단)

실행:
  python3 tmp/stock-deploy/tools/opendart_asof.py selftest
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
RECEIPT_NO_RE = re.compile(r"^\d{14}$")
VINTAGES = ("original", "amended")


def parse_iso(s) -> datetime | None:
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


def _filed_date_kst(filed_dt: datetime) -> str:
    return filed_dt.astimezone(KST).strftime("%Y%m%d")


def validate_disclosure(rec: dict, *, signal_at) -> list[str]:
    """공시 레코드 1건의 as-of 검증 — 오류 목록(빈 목록 = 신호 시각에 사용 가능)."""
    errs: list[str] = []
    if not isinstance(rec, dict):
        return ["공시 레코드가 dict 아님"]
    for k in ("receiptNo", "filedAt", "isAmendment", "vintage"):
        if k not in rec:
            errs.append(f"필수 필드 누락: {k}")
    if errs:
        return errs
    rno = str(rec.get("receiptNo") or "")
    if not RECEIPT_NO_RE.fullmatch(rno):
        errs.append(f"receiptNo 형식 오류(14자리 숫자): {rno!r}")
    filed = parse_iso(rec.get("filedAt"))
    if filed is None:
        errs.append(f"filedAt 형식 오류: {rec.get('filedAt')!r}")
    elif RECEIPT_NO_RE.fullmatch(rno) and rno[:8] != _filed_date_kst(filed):
        errs.append(f"receiptNo 날짜({rno[:8]}) != filedAt 날짜({_filed_date_kst(filed)})")
    ia, vin = rec.get("isAmendment"), rec.get("vintage")
    if not isinstance(ia, bool):
        errs.append("isAmendment 은 bool 이어야 함")
    if vin not in VINTAGES:
        errs.append(f"vintage 는 {VINTAGES} 만: {vin!r}")
    if isinstance(ia, bool) and vin in VINTAGES and ia != (vin == "amended"):
        errs.append(f"isAmendment({ia}) 와 vintage({vin}) 불일치")
    sig = parse_iso(signal_at)
    if sig is None:
        errs.append(f"signalAt 없음/형식 오류: {signal_at!r}")
    elif filed is not None and filed > sig:
        kind = "정정공시 소급 누수" if vin == "amended" else "접수 전 공시 누수"
        errs.append(f"{kind}: filedAt {rec.get('filedAt')} > signalAt {signal_at} "
                    f"(receiptNo {rno})")
    return errs


def is_allowed_asof(rec: dict, signal_at) -> bool:
    return not validate_disclosure(rec, signal_at=signal_at)


def filter_asof(disclosures: list[dict], signal_at) -> list[dict]:
    """신호 시각에 쓸 수 있는 공시만 추린다 — 늦게 접수된 정정공시는 빠진다."""
    return [r for r in (disclosures or []) if is_allowed_asof(r, signal_at)]


def asof_self_check() -> list[str]:
    """G5 내장 자체검증 — 대표 누수 시나리오 6종이 의도대로 차단/허용되는지 확인."""
    sig = "2026-12-23T15:30:00+09:00"
    errs: list[str] = []
    orig = {"receiptNo": "20261217900689", "filedAt": "2026-12-17T18:30:00+09:00",
            "isAmendment": False, "vintage": "original"}
    amend_ok = {"receiptNo": "20261222000123", "filedAt": "2026-12-22T09:10:00+09:00",
                "isAmendment": True, "vintage": "amended"}
    amend_late = {"receiptNo": "20261224000456", "filedAt": "2026-12-24T08:00:00+09:00",
                  "isAmendment": True, "vintage": "amended"}
    if not is_allowed_asof(orig, sig):
        errs.append("원공시(접수 이전)가 허용되지 않음")
    if not is_allowed_asof(amend_ok, sig):
        errs.append("signalAt 이전 접수 정정공시가 허용되지 않음")
    if is_allowed_asof(amend_late, sig):
        errs.append("signalAt 이후 접수 정정공시(소급 누수)가 차단되지 않음")
    if not any("소급 누수" in e for e in validate_disclosure(amend_late, signal_at=sig)):
        errs.append("소급 누수 사유 문구 없음")
    bad_flag = dict(amend_ok, isAmendment=False)
    if is_allowed_asof(bad_flag, sig):
        errs.append("isAmendment/vintage 불일치가 차단되지 않음")
    bad_no = dict(orig, receiptNo="20261218000689")
    if is_allowed_asof(bad_no, sig):
        errs.append("receiptNo 날짜 != filedAt 날짜가 차단되지 않음")
    if len(filter_asof([orig, amend_ok, amend_late], sig)) != 2:
        errs.append("filter_asof 결과가 2건이 아님")
    return errs


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] != "selftest":
        print("usage: opendart_asof.py selftest")
        return 2
    errs = asof_self_check()
    print(f"opendart_asof selftest: {'PASS' if not errs else 'FAIL'}")
    for e in errs:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
