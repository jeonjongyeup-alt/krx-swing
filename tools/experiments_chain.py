#!/usr/bin/env python3
"""실험별 append-only 해시 체인 (G12) — 2026-12-26 스윙방 #150 ②.

`experiments.md` 전체를 동결하지 않는다 — 새 실험은 **뒤에 append** 한다.
각 실험 항목(EXP-001~008 · OBS-001~002)을 한 줄 JSONL로 체인에 묶어
`prevHash` = 직전 항목의 `entryHash`, `entryHash` = 항목 본문(entryHash 제외)의
정규화 JSON SHA-256 으로 기록한다. 과거 항목이 1바이트라도 바뀌면
`verify_chain()` 이 즉시 FAIL(자기 해시 불일치 + 다음 항목 prevHash 절단)로 탐지한다.

  · 파일: work/quant/data/experiments_chain.jsonl (한 줄 = 실험 1건)
  · 필드: seq · id · version · status · summary · codeCommit · snapshotId ·
          recordedAt(KST +09:00) · prevHash · entryHash
  · 새 실험 추가는 `append_experiment(path, ...)` — 기존 줄은 절대 수정하지 않는다.
  · `verify_against_records(entries, parsed)` — experiments.md(G3 파서)의 기각·보류·동결 ID 와 교차 대조.

실행:
  python3 tmp/stock-deploy/tools/experiments_chain.py verify
  python3 tmp/stock-deploy/tools/experiments_chain.py list
  python3 tmp/stock-deploy/tools/experiments_chain.py append --id EXP-009 --status pending --summary "..." --commit <hash> --snapshot <id>
종료코드: 0 = 체인 정상, 1 = 변조·불일치(FAIL).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = "experiments-chain-v1"
GENESIS_PREV = "0" * 64
STATUSES = ("rejected", "pending", "frozen", "adopted", "retired")
STATUS_WORD = {"rejected": "기각", "pending": "보류", "frozen": "동결", "adopted": "채택", "retired": "종료"}
REQUIRED_FIELDS = ("seq", "id", "version", "status", "summary", "codeCommit", "snapshotId",
                   "recordedAt", "prevHash", "entryHash")
ID_RE = re.compile(r"^(EXP|OBS)-\d{3}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
DEFAULT_CHAIN_PATH = os.path.join(WS, "work", "quant", "data", "experiments_chain.jsonl")


class ChainError(ValueError):
    """해시 체인 규칙 위반(변조·중복·형식)."""


def canonical_json(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "entryHash"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_entry_hash(entry: dict) -> str:
    return hashlib.sha256(canonical_json(entry).encode("utf-8")).hexdigest()


def _now_kst(recorded_at: str | None = None) -> str:
    if recorded_at:
        dt = datetime.fromisoformat(str(recorded_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST).isoformat(timespec="seconds")
    return datetime.now(KST).isoformat(timespec="seconds")


def make_entry(*, seq: int, id: str, status: str, summary: str, version: int = 1,
               code_commit: str, snapshot_id: str, recorded_at: str | None = None,
               prev_hash: str) -> dict:
    """체인 항목 1건 생성(entryHash 계산 포함). 규칙 위반 시 ChainError."""
    if not ID_RE.fullmatch(str(id)):
        raise ChainError(f"id 형식 오류: {id!r} (EXP-NNN / OBS-NNN)")
    if status not in STATUSES:
        raise ChainError(f"status 허용값 아님: {status!r} (허용 {STATUSES})")
    if not str(summary or "").strip():
        raise ChainError("summary 비어 있음")
    if not HASH_RE.fullmatch(str(prev_hash)):
        raise ChainError(f"prevHash 형식 오류: {prev_hash!r}")
    rec = {
        "schemaVersion": SCHEMA_VERSION,
        "seq": int(seq),
        "id": str(id),
        "version": int(version),
        "status": str(status),
        "summary": str(summary),
        "codeCommit": str(code_commit),
        "snapshotId": str(snapshot_id),
        "recordedAt": _now_kst(recorded_at),
        "prevHash": str(prev_hash),
    }
    rec["entryHash"] = compute_entry_hash(rec)
    return rec


def build_chain(specs: list[dict], *, code_commit: str, snapshot_id: str,
                recorded_at: str | None = None) -> list[dict]:
    """초기 체인 생성 — specs 순서대로 prevHash 를 이어 붙인다."""
    out: list[dict] = []
    prev = GENESIS_PREV
    for i, sp in enumerate(specs, 1):
        rec = make_entry(seq=i, id=sp["id"], status=sp["status"], summary=sp["summary"],
                         version=int(sp.get("version", 1)), code_commit=code_commit,
                         snapshot_id=snapshot_id, recorded_at=recorded_at, prev_hash=prev)
        out.append(rec)
        prev = rec["entryHash"]
    return out


def verify_chain(entries: list[dict]) -> list[str]:
    """체인 전체 검증 — 변조·절단·재정렬·중복·필수 필드 누락을 오류 목록으로 반환."""
    errs: list[str] = []
    if not isinstance(entries, list) or not entries:
        return ["체인이 비어 있음"]
    seen_ids: set[str] = set()
    seen_versions: dict[str, int] = {}
    prev_hash = GENESIS_PREV
    for i, e in enumerate(entries, 1):
        tag = f"#{i}"
        if not isinstance(e, dict):
            errs.append(f"{tag}: 항목이 dict 아님")
            prev_hash = None
            continue
        eid = e.get("id")
        if eid:
            tag = f"#{i} {eid}"
        for f in REQUIRED_FIELDS:
            if f not in e or e.get(f) in (None, ""):
                errs.append(f"{tag}: 필수 필드 누락 — {f}")
        eid = str(eid or "")
        if eid and not ID_RE.fullmatch(eid):
            errs.append(f"{tag}: id 형식 오류 {eid!r}")
        ver = e.get("version")
        if isinstance(ver, int):
            if eid in seen_versions:
                if ver <= seen_versions[eid]:
                    errs.append(f"{tag}: version {ver} 이 기존 v{seen_versions[eid]} 보다 높지 않음 (중복·역행)")
            seen_versions[eid] = max(seen_versions.get(eid, 0), ver)
        seen_ids.add(eid)
        if e.get("seq") != i:
            errs.append(f"{tag}: seq {e.get('seq')!r} ≠ 순번 {i} (절단·재정렬 의심)")
        if e.get("version") is not None and (not isinstance(e.get("version"), int) or e["version"] < 1):
            errs.append(f"{tag}: version {e.get('version')!r} 오류")
        if e.get("status") not in STATUSES:
            errs.append(f"{tag}: status 허용값 아님 {e.get('status')!r}")
        if e.get("recordedAt"):
            try:
                dt = datetime.fromisoformat(str(e["recordedAt"]))
                if dt.utcoffset() != timedelta(hours=9):
                    errs.append(f"{tag}: recordedAt KST(+09:00) 아님 {e['recordedAt']!r}")
            except ValueError:
                errs.append(f"{tag}: recordedAt 형식 오류 {e['recordedAt']!r}")
        if prev_hash is not None and e.get("prevHash") != prev_hash:
            errs.append(f"{tag}: prevHash 절단 — 직전 entryHash {str(prev_hash)[:12]}… ≠ {str(e.get('prevHash'))[:12]}… (과거 항목 변조)")
        want = compute_entry_hash(e)
        if e.get("entryHash") != want:
            errs.append(f"{tag}: entryHash 불일치 — 기록 {str(e.get('entryHash'))[:12]}… ≠ 재계산 {want[:12]}… (내용 변조)")
        prev_hash = e.get("entryHash")
    return errs


def chain_head(entries: list[dict]) -> str | None:
    if not entries:
        return None
    return entries[-1].get("entryHash") if isinstance(entries[-1], dict) else None


def dump_line(entry: dict) -> str:
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def write_chain(entries: list[dict], path: str | None = None) -> str:
    path = path or DEFAULT_CHAIN_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    errs = verify_chain(entries)
    if errs:
        raise ChainError("; ".join(errs[:5]))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(dump_line(e) + "\n")
    os.replace(tmp, path)
    return path


def load_chain(path: str | None = None) -> list[dict]:
    path = path or DEFAULT_CHAIN_PATH
    if not os.path.exists(path):
        raise ChainError(f"체인 파일 없음: {path}")
    out: list[dict] = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except json.JSONDecodeError as e:
                raise ChainError(f"{path}:{i} JSON 오류 — {e}") from e
            if not isinstance(rec, dict):
                raise ChainError(f"{path}:{i} 항목이 dict 아님")
            out.append(rec)
    return out


def append_experiment(path: str | None, *, id: str, status: str, summary: str, version: int = 1,
                      code_commit: str, snapshot_id: str, recorded_at: str | None = None) -> dict:
    """기존 줄은 건드리지 않고 체인 끝에 새 실험 1건을 append."""
    path = path or DEFAULT_CHAIN_PATH
    entries = load_chain(path)
    errs = verify_chain(entries)
    if errs:
        raise ChainError("기존 체인이 이미 변조됨 — append 거부: " + "; ".join(errs[:3]))
    if any(e.get("id") == id for e in entries):
        prev_ver = max(int(e.get("version") or 0) for e in entries if e.get("id") == id)
        if int(version) <= prev_ver:
            raise ChainError(f"{id} 는 이미 v{prev_ver} 로 체인에 있음 — 새 항목은 version {prev_ver + 1} 이상으로 append")
    prev = chain_head(entries) or GENESIS_PREV
    rec = make_entry(seq=len(entries) + 1, id=id, status=status, summary=summary, version=version,
                     code_commit=code_commit, snapshot_id=snapshot_id, recorded_at=recorded_at,
                     prev_hash=prev)
    with open(path, "a", encoding="utf-8") as f:
        f.write(dump_line(rec) + "\n")
    back = load_chain(path)
    errs2 = verify_chain(back)
    if errs2:
        raise ChainError("append 뒤 체인 검증 실패: " + "; ".join(errs2[:3]))
    return rec


def verify_append_only(prefix: list[dict], full: list[dict]) -> list[str]:
    """기존 prefix 가 full 의 앞부분과 1바이트도 다르지 않은지 확인(append-only 규칙)."""
    errs: list[str] = []
    if len(full) < len(prefix):
        return [f"항목 수 감소 — 기존 {len(prefix)} → {len(full)} (삭제·절단)"]
    for i, (a, b) in enumerate(zip(prefix, full), 1):
        if a != b:
            errs.append(f"#{i} {a.get('id')}: 기존 항목 변경 감지(1바이트 이상 차이) — append-only 위반")
    return errs


def verify_against_records(entries: list[dict], parsed: dict | None = None, md_text: str | None = None) -> list[str]:
    """experiments.md 파싱 결과(G3)와 체인의 id·status 교차 대조.

    체인은 append-only 라 같은 id 의 과거 version(pending 등록 → 최종 판정)이 모두 남는다.
    따라서 판정 대조는 id 별 **최신 version** 의 status 를 experiments.md 최종 판정과 비교한다.
    """
    errs: list[str] = []
    if parsed:
        rejected = set(parsed.get("rejectedIds") or [])
        pending = set(parsed.get("pendingIds") or [])
        adopted = set(parsed.get("adoptedIds") or [])
        frozen = set(parsed.get("frozenIds") or [])
        latest: dict[str, dict] = {}
        for e in entries:
            eid = e.get("id")
            if not eid:
                continue
            try:
                ver = int(e.get("version", 1))
            except (TypeError, ValueError):
                ver = 1
            cur = latest.get(eid)
            if cur is None or ver >= int(cur.get("version", 1) or 1):
                latest[eid] = e
        for eid, e in latest.items():
            st = e.get("status")
            if eid in rejected and st != "rejected":
                errs.append(f"{eid}: experiments.md 는 기각인데 체인 최신 status={st}")
            elif eid in pending and st != "pending":
                errs.append(f"{eid}: experiments.md 는 보류인데 체인 최신 status={st}")
            elif eid in adopted and st != "adopted":
                errs.append(f"{eid}: experiments.md 는 통과(채택 후보)인데 체인 최신 status={st}")
            elif eid in frozen and st != "frozen":
                errs.append(f"{eid}: experiments.md 는 동결 관찰인데 체인 최신 status={st}")
            elif eid not in rejected and eid not in pending and eid not in adopted and eid not in frozen and md_text is not None:
                # G3 파서가 잡지 않는 항목 — experiments.md 본문 근거 확인
                word = STATUS_WORD.get(st or "", "")
                if eid not in md_text:
                    errs.append(f"{eid}: experiments.md 에 없음 — 체인 항목의 근거 없음")
                elif word and not _status_word_near(md_text, eid, word):
                    errs.append(f"{eid}: experiments.md 본문에서 '{word}' 근거를 찾지 못함 (status={st})")
    return errs


def _status_word_near(text: str, eid: str, word: str, window: int = 1200) -> bool:
    start = 0
    while True:
        i = text.find(eid, start)
        if i < 0:
            return False
        if word in text[max(0, i - window): i + window]:
            return True
        start = i + len(eid)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="실험별 append-only 해시 체인(G12)")
    ap.add_argument("cmd", choices=["verify", "list", "append"])
    ap.add_argument("--file", default=DEFAULT_CHAIN_PATH)
    ap.add_argument("--id", default=None)
    ap.add_argument("--status", default=None)
    ap.add_argument("--summary", default=None)
    ap.add_argument("--version", type=int, default=1)
    ap.add_argument("--commit", default=None)
    ap.add_argument("--snapshot", default=None)
    ap.add_argument("--recorded-at", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "append":
        if not (a.id and a.status and a.summary and a.commit and a.snapshot):
            print("❌ append 에는 --id --status --summary --commit --snapshot 이 필요합니다")
            return 2
        try:
            rec = append_experiment(a.file, id=a.id, status=a.status, summary=a.summary, version=a.version,
                                    code_commit=a.commit, snapshot_id=a.snapshot, recorded_at=a.recorded_at)
        except ChainError as e:
            print(f"[FAIL] append 거부 — {e}")
            return 1
        print(f"[OK] append #{rec['seq']} {rec['id']} ({rec['status']}) entryHash {rec['entryHash'][:12]}…")
        return 0
    try:
        entries = load_chain(a.file)
    except ChainError as e:
        print(f"[FAIL] {e}")
        return 1
    if a.cmd == "list":
        for e in entries:
            print(f"#{e.get('seq')} {e.get('id')} v{e.get('version')} · {e.get('status')} · {e.get('summary')} · {str(e.get('entryHash'))[:12]}…")
        print(f"head {chain_head(entries)} · {len(entries)}건")
        return 0
    errs = verify_chain(entries)
    if a.json:
        print(json.dumps({"ok": not errs, "errs": errs, "n": len(entries), "head": chain_head(entries)},
                         ensure_ascii=False, indent=1))
    else:
        print(("[PASS] " if not errs else "[FAIL] ") + f"experiments_chain {len(entries)}건 · head {str(chain_head(entries))[:12]}…" +
              ((" — " + " / ".join(errs[:5])) if errs else ""))
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
