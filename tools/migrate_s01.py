#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S01(2027-01-01) 정적 마이그레이션 — r29(2026-12-30) 및 최근 스냅샷 r27·r28·r29 에 S01 보완 반영.

반영 항목
  F1  morning.sessionDate · open902[].sessionDate/sessionRole/label('직전 거래일(YYYY-MM-DD) HH:MM') — 값 보존, 삭제/비움 없음
  F2  morning.checks[].track · preOpenObservedAt · source (+ baseDate·session)
  F3  flow5 에 source/session/status/baseDate (숫자 없음 → null + status='unavailable' 규칙은 update_data.normalize_flow5)
  F5  market.indexSupply 구조화(source·observedAt·status·enteredBy·enteredAt·foreigner·institution·usedInCalculation·kosdaq)
  C5  픽 priceSource · market.indices · kospiRegime · tracks.B.gate 에 출처·기준일·세션·잠정/확정 필드 보완
  C6  quotes 나이(ageBusinessDays·maxAgeBusinessDays·stale) · meta.quotesCachePolicy
  → data.json · data.js · payload.json · .snapshots/{r27,r28,r29}/data.json·data.js 갱신 (manifest·snapshot_id/run_id 불변)
"""
from __future__ import annotations

import json
import os
import re
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
BACKUP_REPO = os.path.join(WS, "backups", "krx-swing-before-s01-20270101", "repo")
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402


def _read_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i = src.index("{")
    j = src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def _js_header(backup_rel):
    """data.js 의 원래 JS 헤더(배너 + window.KRX_DATA = )를 백업 원본에서 읽는다."""
    src = open(os.path.join(BACKUP_REPO, backup_rel), encoding="utf-8").read()
    return src[:src.index("{")]


def _write_data_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _write_data_js(path, header, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")


def _prev_trading_day(sdate):
    return u._prev_trading_day(sdate)


def migrate_morning(d, label=""):
    """F1·F2 — morning.sessionDate / checks 메타 / open902 sessionDate·라벨. 값은 그대로 보존."""
    mo = d.get("morning")
    if not isinstance(mo, dict):
        return []
    log = []
    base = str((d.get("meta") or {}).get("baseDate") or "")[:10]
    lr = str(mo.get("lastRun") or "")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", lr)
    sdate = m.group(1) if m else base
    mo["sessionDate"] = sdate
    if mo.get("postReview"):
        mo.setdefault("postReviewMeta", {
            "source": "네이버 금융 분봉 1분 15:30",
            "baseDate": str((d.get("meta") or {}).get("baseDate") or sdate)[:10],
            "session": "정규장 15:30", "status": "final"})
    prev_day = _prev_trading_day(sdate)

    tmap = {}
    for pr in (mo.get("postReview") or []):
        if isinstance(pr, dict) and pr.get("code") and pr.get("track"):
            tmap.setdefault(str(pr["code"]), pr["track"])
    for tk in ("A", "B"):
        for p in (((d.get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if isinstance(p, dict) and p.get("code"):
                tmap.setdefault(str(p["code"]), tk)

    for i, c in enumerate(mo.get("checks") or []):
        if not isinstance(c, dict):
            continue
        code = str(c.get("code") or "")
        if "track" not in c:
            c["track"] = tmap.get(code)
        if "preOpenObservedAt" not in c:
            # 원 로그에 개별 폴링 시각이 없어 아침 점검 실행 시각(morning.lastRun HH:MM)을 기록한다.
            hm = re.search(r"(\d{2}:\d{2})", lr)
            c["preOpenObservedAt"] = hm.group(1) if hm else None
        if "source" not in c:
            if c.get("preOpenStatus") == "unavailable":
                c["source"] = "08:52 아침 점검 — 예상체결가 미수신(대체값 없음)"
            else:
                c["source"] = "동시호가 예상체결"
        c.setdefault("baseDate", sdate)
        c.setdefault("session", "08:52 동시호가(개장 전)")
    check_codes = {str(c.get("code")) for c in (mo.get("checks") or []) if isinstance(c, dict)}
    o902_rows = [o for o in (mo.get("open902") or []) if isinstance(o, dict)]
    # 구버전 행(날짜 없음) 판별: open902 코드가 그날 아침 checks 코드와 전부 같으면 같은 세션 값(r27),
    # 하나라도 다르면 직전 거래일에서 잔존한 값(r28·r29) 으로 본다.
    same_day_set = bool(check_codes) and bool(o902_rows) and all(str(o.get("code")) in check_codes for o in o902_rows)
    for i, o in enumerate(o902_rows):
        sd = str(o.get("sessionDate") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd):
            sd = sdate if same_day_set else prev_day
        o["sessionDate"] = sd
        o.setdefault("status", "final")
        o.setdefault("session", "정규장 시초가")
        o.setdefault("baseDate", sd)
        ot = str(o.get("openObservedAt") or "09:02")
        if sd == sdate:
            o["sessionRole"] = "current"
            o.setdefault("label", f"오늘 시초가({ot})")
        else:
            o["sessionRole"] = "prior"
            o["label"] = f"직전 거래일({sd}) {ot}"
    log.append(f"{label} morning sessionDate={sdate} · checks {len(mo.get('checks') or [])} · open902 {len(mo.get('open902') or [])}")
    return log


def migrate_values(d, label=""):
    """F3·F5·C5·C6 — 수치 메타필드·지수 수급 구조화·flow5·quotes 나이."""
    log = []
    meta = d.setdefault("meta", {})
    base = str(meta.get("baseDate") or "")[:10]
    mk = d.get("market")
    if isinstance(mk, dict):
        parsed = u._parse_index_supply_sentence(mk.get("notes") or [])
        kq, qq = parsed.get("KOSPI") or {}, parsed.get("KOSDAQ") or {}
        entered_at = str(meta.get("updatedAt") or "") or "2026-12-31T07:23:05+09:00"
        common = {"source": "KRX 기준 · 연합뉴스·한국경제 (수기 문장 인용)", "observedAt": None,
                  "status": "provisional", "enteredBy": "피클(수기 문장 입력)", "enteredAt": entered_at,
                  "baseDate": base, "session": "정규장 15:30", "unit": "억원", "usedInCalculation": False}
        mk["indexSupply"] = dict(common, venue="KOSPI", foreigner=kq.get("foreigner"),
                                 institution=kq.get("institution"), individual=11404.0,
                                 kosdaq=dict(common, venue="KOSDAQ", foreigner=qq.get("foreigner"),
                                             institution=qq.get("institution"), individual=-3116.0),
                                 note="잠정(수기 인용) — KRX 확정치 대조 전 · 게이트·점수·성적 계산 입력 사용 금지(usedInCalculation=false)")
        for ix in mk.get("indices") or []:
            if isinstance(ix, dict):
                ix.setdefault("source", "index_hist.json (KOSPI/KOSDAQ 일봉 원지수 종가)")
                ix.setdefault("asOf", base)
                ix.setdefault("session", "정규장 15:30")
                ix.setdefault("status", "final")
        kr = mk.get("kospiRegime")
        if isinstance(kr, dict):
            kr.setdefault("session", "정규장 15:30")
            kr["valueStatus"] = "final"   # status 는 국면 판정 문자열(관망 등)이므로 값 상태는 valueStatus 로 분리
        log.append(f"{label} indexSupply provisional KOSPI {kq} KOSDAQ {qq}")
    tracks = d.get("tracks") if isinstance(d.get("tracks"), dict) else {}
    gb = ((tracks.get("B") or {}).get("gate"))
    if isinstance(gb, dict):
        gb.setdefault("session", "정규장 15:30")
        gb["valueStatus"] = "final"   # status 는 국면 판정 문자열(관망 등)이므로 값 상태는 valueStatus 로 분리
    for tk in ("A", "B"):
        for p in ((tracks.get(tk) or {}).get("picks") or []):
            if not isinstance(p, dict):
                continue
            psrc = p.get("priceSource")
            if isinstance(psrc, dict):
                psrc.setdefault("source", "네이버 금융 분봉 1분 15:30")
                psrc.setdefault("session", "정규장 15:30")
                psrc.setdefault("status", "final")
    fcmp = u.normalize_flow5(d)
    log.append(f"{label} flow5 normalized changed={fcmp['changed']}")
    # C6 quotes 나이
    qs = d.get("quotes")
    if isinstance(qs, dict):
        n_stale = 0
        max_age = 0
        for code, e in qs.items():
            if not isinstance(e, dict):
                continue
            qd = str(e.get("date") or e.get("close_date") or "")[:10]
            age = u._business_days_between(qd, base) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", qd) else None
            e["ageBusinessDays"] = age
            e["maxAgeBusinessDays"] = u.QUOTES_MAX_AGE_BDAYS
            e["stale"] = bool(age is not None and age > u.QUOTES_MAX_AGE_BDAYS)
            if e["stale"]:
                n_stale += 1
                e["staleReason"] = (f"캐시 나이 {age}거래일 > 최대 {u.QUOTES_MAX_AGE_BDAYS}거래일 — "
                                    "대표 시세·계산 입력 사용 금지(낡은 캐시)")
            if age is not None:
                max_age = max(max_age, age)
        meta["quotesCachePolicy"] = {
            "maxAgeBusinessDays": u.QUOTES_MAX_AGE_BDAYS,
            "rule": ("quotes(종목별 최신가)는 기준일 대비 경과 매매거래일(ageBusinessDays)을 기록한다. "
                     "최고 나이 6거래일 초과(stale=true)인 캐시는 대표 시세·수익률·점수·성적 계산 입력으로 쓰지 않고 "
                     "'낡은 캐시' 경고만 표시한다. 기준일 당일 종가는 나이 0이며, 현재 최고 나이는 6거래일 이하(경계값 허용)다."),
            "currentMaxAgeBusinessDays": max_age,
            "staleCount": n_stale,
        }
        log.append(f"{label} quotes {len(qs)} · maxAge {max_age} · stale>{u.QUOTES_MAX_AGE_BDAYS} {n_stale}")
    return log


def main():
    logs = []
    # 1) 현재 배포본 r29
    dj_path = os.path.join(REPO, "data.json")
    djs_path = os.path.join(REPO, "data.js")
    _hdr_json, d29 = _read_data(dj_path)
    header29 = _js_header("data.js")
    logs += migrate_morning(d29, "deploy-r29")
    logs += migrate_values(d29, "deploy-r29")
    _write_data_json(dj_path, d29)
    _write_data_js(djs_path, header29, d29)

    # 2) r29 스냅샷 = 배포본과 동일하게
    snap_root = os.path.join(REPO, ".snapshots")
    snap_r29 = os.path.join(snap_root, "20261231T072305-r29-55d6bf")
    if os.path.isdir(snap_r29):
        _write_data_json(os.path.join(snap_r29, "data.json"), d29)
        _write_data_js(os.path.join(snap_r29, "data.js"),
                       _js_header(".snapshots/20261231T072305-r29-55d6bf/data.js"), d29)
        logs.append("snapshot r29 synced")
    # 3) r27·r28 스냅샷 — F1·F2 (morning 메타) 만 반영
    for dname in sorted(os.listdir(snap_root)):
        if dname == "20261231T072305-r29-55d6bf":
            continue
        pj = os.path.join(snap_root, dname, "data.json")
        if not os.path.isfile(pj):
            continue
        _hdr, dd = _read_data(pj)
        logs += migrate_morning(dd, f"snapshot-{dname[:13]}")
        _write_data_json(pj, dd)
        _write_data_js(os.path.join(snap_root, dname, "data.js"),
                       _js_header(f".snapshots/{dname}/data.js"), dd)
        logs.append(f"snapshot {dname} written")

    # 4) payload.json — 다음 재빌드 소스에도 같은 구조 반영
    pp = os.path.join(REPO, "payload.json")
    if os.path.isfile(pp):
        pl = json.load(open(pp, encoding="utf-8"))
        if isinstance(pl.get("morning"), dict):
            logs += migrate_morning(pl, "payload")
        logs += migrate_values(pl, "payload")
        with open(pp, "w", encoding="utf-8") as f:
            json.dump(pl, f, ensure_ascii=False, indent=1)
        logs.append("payload.json updated")

    # 5) 검증 — migrate 후 validate_snapshot(현재 시각 기준)
    errs = u.validate_snapshot(d29)
    print("\n".join(logs))
    print("validate_snapshot errors:", len(errs))
    for e in errs[:20]:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
