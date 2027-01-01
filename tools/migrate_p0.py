#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0(2027-01-01) 정적 마이그레이션 — r29 배포본·스냅샷·payload 에 P0-2·P0-3·P0-4·P0-5 반영.

반영 대상
  · tmp/stock-deploy/data.json · data.js
  · tmp/stock-deploy/.snapshots/20261231T072305-r29-55d6bf/data.json · data.js
  · tmp/stock-deploy/payload.json (다음 재빌드 소스)
  · mini-apps/krx-swing · krx-swing-share 는 별도 sync 도구로 파생 동기화

원칙
  · update_data.apply_static_consistency() 한 곳에서 생성한다(재빌드 시에도 같은 함수가 복구).
  · snapshot_id · run_id · meta.updatedAt · history 수치 · picks 수치는 건드리지 않는다.
  · shadow001_ledger.jsonl · experiments_chain.jsonl 은 읽지도 쓰지도 않는다(불변).
  · 외부 확정 대조는 임시 방어선 WARN 상태를 manifest.externalConfirm 에 기록한다(정본 전환 완료 아님).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
sys.path.insert(0, TOOLS)
import external_confirm as xc  # noqa: E402
import update_data as u  # noqa: E402

KST = u.KST
DATA_DIR = os.path.join(WS, "work", "quant", "data")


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


def apply_p0(d, label=""):
    changes = u.apply_static_consistency(d)
    logs = [f"{label}: {c}" for c in changes]
    mf = d.get("manifest")
    if isinstance(mf, dict):
        picks = [p for tk in ("A", "B") for p in (((d.get("tracks") or {}).get(tk) or {}).get("picks") or [])]
        ext = xc.evaluate(str((d.get("meta") or {}).get("baseDate") or ""), picks, DATA_DIR, now=datetime.now(KST))
        mf["externalConfirm"] = ext
        # 외부 확정 대조 WARN 은 manifest.externalConfirm 구조화 필드로만 둔다(manifest.warnings 계약 유지).
        warns = [w for w in (mf.get("warnings") or []) if not str(w).startswith("외부 확정 시세 대조 ")]
        if warns != (mf.get("warnings") or []):
            logs.append(f"{label}: manifest.warnings 에서 외부 확정 대조 문구 제거(구조화 필드로 이동)")
        mf["warnings"] = warns
        logs.append(f"{label}: manifest.externalConfirm = {ext.get('status')} ({ext.get('label')})")
    return logs


def main():
    logs = []
    dj_path = os.path.join(REPO, "data.json")
    djs_path = os.path.join(REPO, "data.js")
    _hdr, d = _read_data(dj_path)
    header, _ = _read_data(djs_path)
    before = (d.get("snapshot_id"), d.get("run_id"), (d.get("meta") or {}).get("updatedAt"))
    logs += apply_p0(d, "deploy")
    after = (d.get("snapshot_id"), d.get("run_id"), (d.get("meta") or {}).get("updatedAt"))
    if before != after:
        raise SystemExit(f"snapshot_id/run_id/updatedAt 변경됨: {before} → {after}")
    _write_data_json(dj_path, d)
    _write_data_js(djs_path, header, d)

    snap_r29 = os.path.join(REPO, ".snapshots", "20261231T072305-r29-55d6bf")
    if os.path.isdir(snap_r29):
        s_hdr, _ = _read_data(os.path.join(snap_r29, "data.js"))
        _write_data_json(os.path.join(snap_r29, "data.json"), d)
        _write_data_js(os.path.join(snap_r29, "data.js"), s_hdr, d)
        logs.append("snapshot r29 synced (data.json · data.js)")
    else:
        logs.append("snapshot r29 없음 — 건너뜀")

    pp = os.path.join(REPO, "payload.json")
    if os.path.isfile(pp):
        pl = json.load(open(pp, encoding="utf-8"))
        logs += apply_p0(pl, "payload")
        with open(pp, "w", encoding="utf-8") as f:
            json.dump(pl, f, ensure_ascii=False, indent=1)
    else:
        logs.append("payload.json 없음 — 건너뜀")

    errs = u.validate_snapshot(d)
    print("\n".join(logs) if logs else "(변경 없음)")
    print("validate_snapshot errors:", len(errs))
    for e in errs[:20]:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
