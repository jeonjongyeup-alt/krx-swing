#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S04(2027-01-01) 정적 마이그레이션 — #264 방장님 확정 #146 사전 등록 메타를 summary 에 반영.

반영 대상
  · tmp/stock-deploy/data.json · data.js
  · tmp/stock-deploy/.snapshots/20261231T072305-r29-55d6bf/data.json · data.js
  · tmp/stock-deploy/payload.json (다음 재빌드 소스)
  · mini-apps/krx-swing · krx-swing-share 는 별도 sync 도구로 파생 동기화

원칙
  · observationLog 요약만 observation_log.build_summary(실측 기록, baseDate)로 재생성한다.
  · snapshot_id · run_id · meta.updatedAt · picks · 기존 S01/S02 필드는 건드리지 않는다.
  · observation_log.jsonl(기록 파일)은 쓰지 않는다(0바이트·0건 유지).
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


def apply_s04(d, label=""):
    base = str((d.get("meta") or {}).get("baseDate") or "")[:10]
    recs = ol.load_records(ol.default_path())
    obs = ol.build_summary(recs, base)
    d["observationLog"] = obs
    return f"{label} observationLog meta 갱신 — 기록 {len(recs)}건 · 확정 {ol.PREREG_CONFIRMED_AT_KST} {ol.PREREG_CONFIRMED_BY}"


def main():
    logs = []
    recs = ol.load_records(ol.default_path())
    if recs:
        raise SystemExit(f"관찰 기록이 {len(recs)}건 있음 — 0건(관찰 시작 아님)이어야 함")

    # 1) 배포본
    dj_path = os.path.join(REPO, "data.json")
    djs_path = os.path.join(REPO, "data.js")
    _hdr, d = _read_data(dj_path)
    header, _ = _read_data(djs_path)
    before = (d.get("snapshot_id"), d.get("run_id"), (d.get("meta") or {}).get("updatedAt"))
    logs.append(apply_s04(d, "deploy"))
    after = (d.get("snapshot_id"), d.get("run_id"), (d.get("meta") or {}).get("updatedAt"))
    if before != after:
        raise SystemExit(f"snapshot_id/run_id/updatedAt 변경됨: {before} → {after}")
    _write_data_json(dj_path, d)
    _write_data_js(djs_path, header, d)

    # 2) r29 스냅샷
    snap_r29 = os.path.join(REPO, ".snapshots", "20261231T072305-r29-55d6bf")
    if os.path.isdir(snap_r29):
        s_hdr, _ = _read_data(os.path.join(snap_r29, "data.js"))
        logs.append(apply_s04(d, "snapshot-r29"))
        _write_data_json(os.path.join(snap_r29, "data.json"), d)
        _write_data_js(os.path.join(snap_r29, "data.js"), s_hdr, d)
    else:
        logs.append("snapshot r29 없음 — 건너뜀")

    # 3) payload.json
    pp = os.path.join(REPO, "payload.json")
    if os.path.isfile(pp):
        pl = json.load(open(pp, encoding="utf-8"))
        logs.append(apply_s04(pl, "payload"))
        with open(pp, "w", encoding="utf-8") as f:
            json.dump(pl, f, ensure_ascii=False, indent=1)

    errs = u.validate_snapshot(d)
    print("\n".join(logs))
    print("validate_snapshot errors:", len(errs))
    for e in errs[:20]:
        print("  -", e)
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
