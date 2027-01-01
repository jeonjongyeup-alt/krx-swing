#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S02(2027-01-01) 정적 마이그레이션 — r29(2026-12-30) 및 r29 스냅샷·payload 에 S02 항목 반영.

반영 항목
  F6  market.indexBasis = { text: "원지수 종가 · 배당락 조정 없음 (TR 미사용)", totalReturn: false, dividendAdjusted: false, ... }
  F4  picks[].krxForeignerSupply = { source, asOf: null, status: "unavailable", foreigner: null,
                                     otherForeigner: null, foreignerTotal: null, usedInCalculation: false, ... }
      (KRX [12008] 미연결 — 추정치·0 채움 없음. 기존 flow5 는 건드리지 않는다.)
  #146 data.observationLog = 관찰 로그 4건 요약(기록 0건 · 관찰 전용 · 실규칙 미변경 · 계산 입력 미사용)

→ data.json · data.js · payload.json · .snapshots/{r29}/data.json·data.js 갱신
  (manifest.json · snapshot_id · run_id · meta.updatedAt 불변)
"""
from __future__ import annotations

import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
sys.path.insert(0, TOOLS)
import observation_log as ol  # noqa: E402
import update_data as u  # noqa: E402


def _read_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i = src.index("{")
    j = src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def _write_data_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _write_data_js(path, header, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")


def apply_s02(d, label=""):
    log = []
    base = str((d.get("meta") or {}).get("baseDate") or "")[:10]
    flow_before = json.dumps([p.get("flow5") for tk in ("A", "B")
                              for p in ((d.get("tracks") or {}).get(tk) or {}).get("picks") or []],
                             ensure_ascii=False, sort_keys=True)
    # F4 — KRX [12008] 외국인계 별도 구조화 필드
    n_kx = 0
    for tk in ("A", "B"):
        for p in (((d.get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if not isinstance(p, dict):
                continue
            if not isinstance(p.get("krxForeignerSupply"), dict):
                p["krxForeignerSupply"] = u.default_krx_foreigner_supply(base)
                n_kx += 1
    # F6 — 지수 기준 문안
    mk = d.get("market")
    ib_set = False
    if isinstance(mk, dict):
        ib = mk.get("indexBasis") if isinstance(mk.get("indexBasis"), dict) else {}
        ib.update({
            "text": u.INDEX_BASIS_TEXT,
            "source": ib.get("source") or u.INDEX_BASIS_SOURCE,
            "totalReturn": False,
            "dividendAdjusted": False,
            "note": ib.get("note") or "20SMA·지수 등락은 원지수 종가 기준 — 배당락·총수익률(TR) 조정 계수 미적용",
        })
        mk["indexBasis"] = ib
        ib_set = True
    # #146 — 관찰 로그 4건 요약(기록 파일 실측 기준 · 현재 0건)
    recs = ol.load_records(ol.default_path())
    obs = ol.build_summary(recs, base)
    d["observationLog"] = obs
    flow_after = json.dumps([p.get("flow5") for tk in ("A", "B")
                             for p in ((d.get("tracks") or {}).get(tk) or {}).get("picks") or []],
                            ensure_ascii=False, sort_keys=True)
    if flow_before != flow_after:
        raise SystemExit("flow5 가 변경됨 — 금지")
    log.append(f"{label} krxForeignerSupply 추가 {n_kx} · indexBasis {ib_set} · observationLog 4건(기록 {len(recs)}건)")
    return log


def main():
    logs = []
    # 1) 현재 배포본 r29
    dj_path = os.path.join(REPO, "data.json")
    djs_path = os.path.join(REPO, "data.js")
    _hdr_json, d29 = _read_data(dj_path)
    header29, _d29js = _read_data(djs_path)
    before = (d29.get("snapshot_id"), d29.get("run_id"), (d29.get("meta") or {}).get("updatedAt"))
    logs += apply_s02(d29, "deploy-r29")
    after = (d29.get("snapshot_id"), d29.get("run_id"), (d29.get("meta") or {}).get("updatedAt"))
    if before != after:
        raise SystemExit(f"snapshot_id/run_id/updatedAt 변경됨: {before} → {after}")
    _write_data_json(dj_path, d29)
    _write_data_js(djs_path, header29, d29)

    # 2) r29 스냅샷 = 배포본과 동일하게
    snap_root = os.path.join(REPO, ".snapshots")
    snap_r29 = os.path.join(snap_root, "20261231T072305-r29-55d6bf")
    if os.path.isdir(snap_r29):
        s_hdr, _ = _read_data(os.path.join(snap_r29, "data.js"))
        _write_data_json(os.path.join(snap_r29, "data.json"), d29)
        _write_data_js(os.path.join(snap_r29, "data.js"), s_hdr, d29)
        logs.append("snapshot r29 synced")
    else:
        logs.append("snapshot r29 없음 — 건너뜀")

    # 3) payload.json — 다음 재빌드 소스에도 같은 구조 반영
    pp = os.path.join(REPO, "payload.json")
    if os.path.isfile(pp):
        pl = json.load(open(pp, encoding="utf-8"))
        logs += apply_s02(pl, "payload")
        with open(pp, "w", encoding="utf-8") as f:
            json.dump(pl, f, ensure_ascii=False, indent=1)
        logs.append("payload.json updated")

    # 4) 검증
    errs = u.validate_snapshot(d29)
    print("\n".join(logs))
    print("validate_snapshot errors:", len(errs))
    for e in errs[:20]:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
