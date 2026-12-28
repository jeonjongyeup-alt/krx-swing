#!/usr/bin/env python3
"""스윙보드 자동 정합성 게이트 (2026-12-26 — 승인 ③④ 및 ①②⑤⑥ 보강).

한 번에 실행:  python3 tmp/stock-deploy/tools/verify_all.py

검사 항목
  G1  스냅샷·매니페스트 정합 — data.json/data.js/manifest.json snapshot_id·run_id 일치, 검증 상태
  G2  데이터 계보(close == hist) — 동일 소스·동일 세션(minute_1530 vs daily_after_hours)일 때만 비교 통과,
      서로 다른 세션은 비교하지 않고 명시적 경고/분리 + 정규장 헤드라인에 타 세션 행 재합산 0건 단정(assert)
  G3  다중 검정 기록 검사 — experiments.md 실험 등록부 파싱(시도한 가설 수·기각 사유·통과율 분모·누락 ID)
      + data.json verification 과 교차 일치 + 격리(quarantine) 행 헤드라인 집계 0건 단정(제외 건수 별도)
  G4  비용 2배 민감도 헬퍼 — 왕복 0.30/0.35/0.50/0.60% 시나리오와 '0.50·0.60% 양(+)' 게이트
      + 비용 상승 시 거래 선택 불변성(동일 거래 집합) + 스트레스 부호 유지
  G5  미래 정보 차단 — 계산 시각 < 진입 시각(엄격) · 기준일 > 평가일 금지(history evalDate)
      + OpenDART as-of(filedAt ≤ signalAt · 정정공시 소급 누수 차단) 헬퍼 자체검증
  G6  TRUTH.md 커밋 해시 낡음 경고 — 기준 커밋 해시 vs git HEAD(불일치 시 '낡음 경고 (STALE)'),
      parent 커밋·manifest snapshot_id/run_id 병행 검증
  G7  유니버스 스냅샷 레지스트리(universeSnapshotId · fullHash 64자 · 스키마 필드) 검증 —
      스냅샷 없는 시점은 '재현 불가 (snapshot unavailable)'
  G8  종이 거래 장부(paper ledger) 검증 — 레코드 규칙 위반 0, 가짜 거래 없음(빈 장부 = 0건 허용)
  G9  프라이버시 — 공유 미니앱·배포 자산에 개인 보유(049630·재영 등)·PIN·개인정보 0건
  G10 배포 지문 + gateRunId 연결 — gate_manifest.json 생성/대조(웹·개인·공유 미니앱 SHA-256,
      파생 동기화 재계산 일치, snapshot_id/run_id 결속) — 옛 파일/게이트 전 원본 차단
  G11 원천-파생 신선도 게이트 (fail-closed) — 파생 sourceSnapshotId·baseDate·generatedAt(KST +09:00 명시)·
      KRX 거래일 달력(hd·휴장일·범위)을 원천 manifest.json·hist_source.json 과 대조 · 어긋나면 계산·검증 차단
  G12 실험별 append-only 해시 체인 — experiments_chain.jsonl(EXP-001~011 · OBS-001~002) SHA-256 체인
      verify_chain(과거 1바이트 변조 탐지) + experiments.md 파싱(G3)과 교차 일치
  G13 안전장치 합성 리허설 6종(격리 실행) — -10%/-18% 중단 전이 · G11 fail-closed · 중복 신호 멱등 ·
      체인 변조 탐지 · heartbeat 누락/지연 · 종이장부 대사 불일치 · 실전 발동 0회 = 미검증 라벨 근거
  G14 수집 성공 생존 신호(heartbeat) — hist_source updatedAt·기준일 checkedAt·manifest generatedAt(KST) ·
      장 마감 후 수집 · 게시 순서 · 지연 임계(staleThresholdBusinessDays) 차단

종료코드: 0 = 전체 통과, 1 = 실패 또는 낡음 경고(STALE) 존재.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import experiments_chain as ec  # noqa: E402
import freshness_gate as fg  # noqa: E402
import opendart_asof as oda  # noqa: E402
import paper_ledger as pl  # noqa: E402
import quarantine as qa  # noqa: E402
import rehearsal_sim as rsim  # noqa: E402
import sync_miniapp as sm  # noqa: E402
import sync_share_miniapp as ss  # noqa: E402
import universe_snapshot as us  # noqa: E402

KST = timezone(timedelta(hours=9))
STALE_MARK = "낡음 경고 (STALE)"
GATE_MANIFEST_NAME = "gate_manifest.json"
GATE_VERSION = "gates-14"
GATE_RUN_ID_RE = re.compile(r"^gr-\d{8}T\d{6}Z-[0-9a-f]{8}$")
WEB_ASSET_FILES = ("app.js", "style.css", "index.html", "data.js", "data.json", "manifest.json")

PRIVACY_SHARE_TOKENS = ("049630", "재영", "전종엽", "계산동", "4793-1703", "010-4793",
                        "balllol", "jeonjongyeup", "API_KEY")
PRIVACY_PIN_RE = re.compile(r"(?<!\d)0813(?!\d)")
PRIVACY_DEPLOY_FILES = ("data.js", "data.json", "manifest.json", "app.js", "index.html", "style.css")


# ---------------------------------------------------------------------------
# G2 데이터 계보
# ---------------------------------------------------------------------------
def normalize_session(tag: str | None) -> str:
    return qa.normalize_session(tag)


def lineage_compare(pick_close, hist_close, pick_source_tag, hist_session_tag) -> dict:
    """close == hist 비교 게이트.

    같은 세션(예: 둘 다 minute_1530)일 때만 수치 비교를 통과시킨다.
    서로 다른 세션(minute_1530 vs daily_after_hours)은 비교 자체를 보류하고 경고/분리한다.
    """
    ps, hs = normalize_session(pick_source_tag), normalize_session(hist_session_tag)
    base = {"pickSource": str(pick_source_tag), "histSession": str(hist_session_tag),
            "pickClose": pick_close, "histClose": hist_close}
    if ps != hs:
        return {**base, "status": "session_mismatch", "pass": False, "warning":
                f"서로 다른 세션 비교 금지 — pick {ps} vs hist {hs} · 경고/분리(비교 보류)"}
    if pick_close is None or hist_close is None or float(pick_close) != float(hist_close):
        return {**base, "status": "mismatch", "pass": False, "warning":
                f"같은 세션({ps})인데 close 불일치: pick {pick_close} ≠ hist {hist_close}"}
    return {**base, "status": "match", "pass": True, "warning": ""}


def hist_close_of(data_dir: str, code: str, yyyymmdd: str):
    path = os.path.join(data_dir, "hist", f"{code}.csv.gz")
    if not os.path.exists(path):
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split("|")
            if parts and parts[0] == yyyymmdd and len(parts) >= 5:
                try:
                    return float(parts[4])
                except ValueError:
                    return None
    return None


def hist_session_of(hist_source: dict, code: str, yyyymmdd: str) -> str:
    day = ((hist_source.get("days") or {}).get(yyyymmdd) or {})
    if code in (day.get("minute_1530") or []):
        return "minute_1530"
    for k in ("fallback", "incomplete", "openFirst"):
        if code in (day.get(k) or []):
            return "daily_after_hours"
    if code in (day.get("keptPrev") or []):
        return "minute_1530"
    return "unavailable"


# ---------------------------------------------------------------------------
# G3 다중 검정 기록(experiments.md)
# ---------------------------------------------------------------------------
def parse_experiments_md(text: str, docs_dir: str | None = None) -> dict:
    """experiments.md 실험 등록부를 파싱해 시도 수·기각·보류·통과(채택 후보)·동결·통과율 분모를 집계.

    파싱 대상: 표 행(EXP-NNN), ### EXP-NNN 절, ## 사전 등록 — EXP-NNN 절,
    #### EXP-NNN 최종 판정 절(EXP-008~011 본문 형식 포함 — 2026-12-28 정합화).
    """
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "issues": ["experiments.md 가 비어 있음"], "ids": {},
                "attempted": 0, "rejectedIds": [], "pendingIds": [], "adoptedIds": [], "frozenIds": [],
                "missingIds": [], "denominator": 0, "passRatePct": 0.0}
    exp: dict[str, dict] = {}
    obs: dict[str, dict] = {}
    issues: list[str] = []
    lines = text.splitlines()
    cur_heading: str | None = None
    for ln in lines:
        s = ln.strip()
        if s.startswith("## "):
            m_reg = re.match(r"^##\s+.*?`(EXP-\d{3})`(.*)$", s)
            if m_reg:
                eid, rest = m_reg.group(1), m_reg.group(2)
                cur_heading = eid
                rec = exp.setdefault(eid, {"id": eid})
                rec.setdefault("headings", []).append(rest)
            else:
                cur_heading = None
            continue
        m = re.match(r"^###\s+`(EXP-\d{3})`(.*)$", s)
        if m:
            eid, rest = m.group(1), m.group(2)
            cur_heading = eid
            rec = exp.setdefault(eid, {"id": eid})
            rec.setdefault("headings", []).append(rest)
            if "기각" in rest:
                rec["verdict"] = rec.get("verdict") or "기각"
            if "보류" in rest or "pending" in rest.lower():
                rec["pending"] = True
            rm = re.search(r"[A-Za-z0-9_\-/\.]+\.md", rest)
            if rm:
                rec["report"] = os.path.basename(rm.group(0))
            continue
        mf = re.match(r"^####\s+(EXP-\d{3})\s+최종\s*판정(.*)$", s)
        if mf:
            eid, rest = mf.group(1), mf.group(2)
            cur_heading = eid
            rec = exp.setdefault(eid, {"id": eid})
            rec.setdefault("headings", []).append(rest)
            rec["finalHeading"] = rest
            continue
        if s.startswith("### ") or s.startswith("#### "):
            cur_heading = None
            continue
        if cur_heading:
            rec = exp.setdefault(cur_heading, {"id": cur_heading})
            rec.setdefault("body", []).append(s)
            if "핵심 결과" in s or "실측" in s:
                rec["result"] = (rec.get("result", "") + " " + re.sub(r"\*\*|`", "", s)).strip()
            rm = re.search(r"[A-Za-z0-9_\-/\.]+\.md", s)
            if rm and ("보고서" in s or not rec.get("report")):
                rec["report"] = os.path.basename(rm.group(0))
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not cells:
            continue
        idm = re.match(r"^`?(EXP-\d{3})`?$", cells[0])
        if idm:
            eid = idm.group(1)
            rec = exp.setdefault(eid, {"id": eid})
            rec["row"] = cells
            if len(cells) >= 5:
                rec["hypothesis"] = cells[1]
                rec["source"] = cells[2]
                rec["result"] = cells[3]
                rec["verdict"] = re.sub(r"\*", "", cells[4]).strip()
            if len(cells) >= 6:
                rec["report"] = os.path.basename(re.sub(r"[`*\s]", "", cells[5])) or rec.get("report")
            if "기각" in (rec.get("verdict") or ""):
                rec["rejected"] = True
            continue
        ido = re.match(r"^`?(OBS-\d{3})`?$", cells[0])
        if ido:
            oid = ido.group(1)
            rec = obs.setdefault(oid, {"id": oid, "row": cells})
            if len(cells) >= 3:
                rec["definition"] = cells[1]
                rec["status"] = re.sub(r"\*", "", cells[2]).strip()
                rec["rule"] = cells[3] if len(cells) >= 4 else ""

    # 상태 판정 — 최종 판정 머리글(EXP-008~011 본문 형식)의 선두 판정을 우선한다.
    # (EXP-010 처럼 '**통과(채택 후보)** · ... G 기각' 에 기각 단어가 함께 있어도 선두 '통과'를 따른다)
    for eid, rec in exp.items():
        fh = str(rec.get("finalHeading") or "")
        lead = re.sub(r"^[\s—\-–*]+", "", fh)
        if fh:
            if lead.startswith("통과"):
                rec["adopted"] = True
                rec["rejected"] = False
                rec["pending"] = False
            elif lead.startswith("기각"):
                rec["rejected"] = True
                rec["pending"] = False
        txt = " ".join(rec.get("headings") or []) + " " + str(rec.get("verdict") or "")
        if not rec.get("adopted") and not rec.get("rejected") and "기각" in txt:
            rec["rejected"] = True
            rec["pending"] = False
        if rec.get("adopted"):
            rec["status"] = "adopted"
        elif rec.get("pending") and not rec.get("rejected"):
            rec["status"] = "pending"
        elif rec.get("rejected"):
            rec["status"] = "rejected"
        else:
            rec["status"] = "unknown"
        if rec["status"] == "rejected":
            if not str(rec.get("result") or "").strip():
                issues.append(f"{eid}: 기각 사유(result) 없음")
            rep = str(rec.get("report") or "").strip()
            if not rep:
                issues.append(f"{eid}: 보고서 파일 없음")
            elif docs_dir and not os.path.exists(os.path.join(docs_dir, rep)):
                issues.append(f"{eid}: 보고서 파일이 실제로 없음 — {rep}")
        elif rec["status"] == "adopted":
            rep = str(rec.get("report") or "").strip()
            if rep and docs_dir and not os.path.exists(os.path.join(docs_dir, rep)):
                issues.append(f"{eid}: 보고서 파일이 실제로 없음 — {rep}")
        elif rec["status"] == "pending":
            if not (rec.get("headings") or rec.get("row")):
                issues.append(f"{eid}: 보류 사유/비고 없음")
        else:
            issues.append(f"{eid}: 판정(기각/보류/통과) 불명")

    def _gaps(ids: list[str], prefix: str) -> list[str]:
        nums = sorted(int(re.search(r"(\d{3})$", i).group(1)) for i in ids if re.search(r"(\d{3})$", i))
        if not nums:
            return []
        miss = []
        for n in range(1, max(nums) + 1):
            if n not in nums:
                miss.append(f"{prefix}-{n:03d}")
        return miss

    exp_ids = sorted(exp)
    obs_ids = sorted(obs)
    missing = _gaps(exp_ids, "EXP") + _gaps(obs_ids, "OBS")
    for m in missing:
        issues.append(f"누락 ID: {m}")
    rejected_ids = [i for i in exp_ids if exp[i].get("status") == "rejected"]
    pending_ids = [i for i in exp_ids if exp[i].get("status") == "pending"]
    adopted_ids = [i for i in exp_ids if exp[i].get("status") == "adopted"]
    attempted = len(exp_ids)
    denominator = attempted  # 통과율 분모 = 사전 등록한 시도 가설 전부(기각·보류·통과 포함)
    pass_rate = round(100.0 * len(adopted_ids) / attempted, 1) if attempted else 0.0
    return {
        "ok": not issues and attempted > 0,
        "issues": issues,
        "expIds": exp_ids,
        "obsIds": obs_ids,
        "rejectedIds": rejected_ids,
        "pendingIds": pending_ids,
        "adoptedIds": adopted_ids,
        "frozenIds": obs_ids,
        "missingIds": missing,
        "attempted": attempted,
        "registered": attempted,
        "rejected": len(rejected_ids),
        "pending": len(pending_ids),
        "adopted": len(adopted_ids),
        "frozen": len(obs_ids),
        "denominator": denominator,
        "passRatePct": pass_rate,
        "ohlcvClosed": ("OHLCV" in text and "종료" in text),
        "ids": exp,
        "observations": obs,
    }


def cross_check_experiments_registry(parsed: dict, verification: dict) -> list[str]:
    """experiments.md 와 data.json verification 대장 교차 일치 검사.

    data.json verification 은 2026-12-22 확정된 이력 대장(수정 금지)이라 EXP-001~007 + OBS-001~002 만 담는다.
    따라서 verification 에 실린 ID 는 experiments.md 판정과 일치해야 하고, EXP-008~011 등 그 뒤 등록된 실험은
    G3 파서(통과율 분모) · G12 해시 체인 · 보고서 파일 존재로 별도 검증한다.
    """
    errs: list[str] = []
    rej = sorted(str(x.get("id")) for x in (verification.get("rejected") or []) if x.get("id"))
    pnd = sorted(str(x.get("id")) for x in (verification.get("pending") or []) if x.get("id"))
    frz = sorted(str(x.get("id")) for x in (verification.get("frozen") or []) if x.get("id"))
    p_rej = set(parsed.get("rejectedIds") or [])
    p_pnd = set(parsed.get("pendingIds") or [])
    p_frz = set(parsed.get("frozenIds") or [])
    for i in rej:
        if i not in p_rej:
            errs.append(f"rejected 불일치: data={i} 인데 experiments.md 는 기각 아님")
    for i in pnd:
        if i not in p_pnd:
            errs.append(f"pending 불일치: data={i} 인데 experiments.md 는 보류 아님")
    for i in frz:
        if i not in p_frz:
            errs.append(f"frozen 불일치: data={i} 인데 experiments.md 는 동결 아님")
    return errs


# ---------------------------------------------------------------------------
# G4 비용 2배 민감도
# ---------------------------------------------------------------------------
def cost_sensitivity_gate(sample_gross: float = 1.0, entries: list[dict] | None = None) -> dict:
    """비용 헬퍼 자체 점검 — 0.30/0.35/0.50/0.60% 순으로 순수익률이 단조 감소해야 한다.

    추가로 비용 상승 시 거래 선택 불변성(동일 거래 집합)과 0.50/0.60% 부호 유지를 점검한다.
    """
    sc = pl.cost_scenarios(sample_gross)
    order = [sc["base"], sc["sensitivity"], sc["stress"], sc["stress_2x"]]
    ok = all(order[i] > order[i + 1] for i in range(3))
    ok = ok and abs(sc["base"] - (sample_gross - 0.30)) < 1e-9
    ok = ok and abs(sc["stress_2x"] - (sample_gross - 0.60)) < 1e-9
    sp = pl.stress_positive(sample_gross)
    inv = pl.cost_selection_invariance(entries or [])
    sign = pl.cost_sign_gate(entries or [])
    return {"ok": ok, "scenarios": sc, "stressPositiveSample": sp,
            "selectionInvariance": inv, "stressSign": sign,
            "thresholds": [pl.COST_BASE_PCT, pl.COST_SENSITIVITY_PCT, pl.COST_STRESS_PCT, pl.COST_STRESS_2X_PCT]}


# ---------------------------------------------------------------------------
# G5 미래 정보 차단
# ---------------------------------------------------------------------------
def check_eval_dates(history: list[dict]) -> list[str]:
    """기준일(date) > 평가일(evalDate) 금지 — 평가는 기준일 다음 거래일 이후여야 한다."""
    errs: list[str] = []
    for h in history or []:
        d, ev = str(h.get("date") or ""), str(h.get("evalDate") or "")
        if ev and d and not (ev > d):
            errs.append(f"history {d}: 평가일 {ev} 가 기준일과 같거나 이전(미래 정보 차단 위반)")
        sens = h.get("sensitivity") or {}
        sev = str(sens.get("evalDate") or "")
        if sev and d and not (sev > d):
            errs.append(f"history {d} sensitivity: 평가일 {sev} 가 기준일과 같거나 이전")
        for budget_key in ("baseDate",):
            pass
    return errs


def check_runtime_order(manifest: dict, summary: dict) -> list[str]:
    """관측 시각(asOf/sessionAsOf) ≤ 생성 시각(generatedAt) — 계산이 관측보다 앞서지 않는다."""
    errs: list[str] = []

    def parse(s):
        try:
            return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except Exception:
            return None

    gen = parse(manifest.get("generatedAt"))
    for label, val in (("manifest.sessionAsOf", manifest.get("sessionAsOf")),
                       ("manifest.latestObservationAt", manifest.get("latestObservationAt")),
                       ("summary.asOf", summary.get("asOf"))):
        t = parse(val)
        if gen and t and t > gen:
            errs.append(f"{label} {val} > generatedAt {manifest.get('generatedAt')} (계산 시각 < 관측 시각)")
    return errs


# ---------------------------------------------------------------------------
# G6 TRUTH.md 낡음 경고
# ---------------------------------------------------------------------------
def _git(repo: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=15)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip()


def parse_truth_md(text: str) -> dict:
    out = {"commit": None, "runId": None, "snapshotId": None}
    m = re.search(r"기준 커밋 해시[^`\n]*`([0-9a-fA-F]{7,40})`", text or "")
    if m:
        out["commit"] = m.group(1).lower()
    m = re.search(r"run_id\s*[:：]\s*`?(\d+)`?", text or "")
    if m:
        out["runId"] = int(m.group(1))
    m = re.search(r"snapshot_id\s*[:：]\s*`?([A-Za-z0-9\-]+)`?", text or "")
    if m:
        out["snapshotId"] = m.group(1)
    return out


def truth_staleness(truth_text: str, *, head_full: str | None, parent_full: str | None,
                    manifest: dict | None = None) -> dict:
    """TRUTH.md 기준 커밋 해시 vs git HEAD · 직전(parent) · manifest snapshot/run 병행 검증.

    self-referential 한계 대응: TRUTH.md 가 (레포 밖!) 문서라 커밋 후 해시를 적을 수 있지만,
    레포 안에 들어가는 경우 자기 커밋 해시를 담을 수 없으므로 parent 커밋 기여를 허용하고
    manifest 의 snapshot_id·run_id 로도 병행 확인한다.
    """
    t = parse_truth_md(truth_text)
    res = {"status": "ok", "stale": False, "truthCommit": t["commit"], "headCommit": head_full,
           "parentCommit": parent_full, "snapshotId": t["snapshotId"], "runId": t["runId"],
           "snapshotMatch": None, "runMatch": None, "message": ""}
    if manifest:
        if t["snapshotId"] is not None:
            res["snapshotMatch"] = (t["snapshotId"] == manifest.get("snapshot_id"))
        if t["runId"] is not None:
            res["runMatch"] = (t["runId"] == manifest.get("run_id"))
    if not t["commit"]:
        res.update(status="stale", stale=True, message=f"{STALE_MARK}: TRUTH.md 에 '기준 커밋 해시'가 없음")
        return res
    if not head_full:
        res.update(status="unreadable", stale=True, message=f"{STALE_MARK}: git HEAD 를 읽을 수 없음")
        return res
    hf = head_full.lower()
    pf = (parent_full or "").lower()
    if hf.startswith(t["commit"]) or t["commit"].startswith(hf[:len(t["commit"])]):
        res["status"] = "ok"
    elif pf and (pf.startswith(t["commit"]) or t["commit"].startswith(pf[:len(t["commit"])])):
        res["status"] = "ok_parent"
        res["message"] = f"TRUTH.md 기준 커밋 {t['commit']} = HEAD^ (문서 커밋만 뒤따름) — 최신 코드 커밋과 일치"
    else:
        res["status"] = "stale"
        res["stale"] = True
        res["message"] = (f"{STALE_MARK}: TRUTH.md 기준 커밋 해시 {t['commit']} ≠ 현재 HEAD "
                          f"{(head_full or '')[:7]} — TRUTH.md 를 최신 커밋·스냅샷으로 갱신 필요")
    # snapshot_id·run_id 병행 검증
    if manifest and (res["snapshotMatch"] is False or res["runMatch"] is False):
        res["stale"] = True
        if res["status"] == "ok":
            res["status"] = "stale"
        extra = []
        if res["snapshotMatch"] is False:
            extra.append(f"snapshot_id {t['snapshotId']} ≠ manifest {manifest.get('snapshot_id')}")
        if res["runMatch"] is False:
            extra.append(f"run_id {t['runId']} ≠ manifest {manifest.get('run_id')}")
        res["message"] = ((res["message"] + " · ") if res["message"] else "") + \
            f"{STALE_MARK}: TRUTH.md " + " / ".join(extra)
    return res


# ---------------------------------------------------------------------------
# G9 프라이버시
# ---------------------------------------------------------------------------
def privacy_scan(paths: list[str]) -> list[str]:
    """토큰 목록으로 개인정보·PIN·개인 보유 종목 누출 검사(위반 목록 반환)."""
    bad: list[str] = []
    for p in paths:
        if not os.path.exists(p) or os.path.isdir(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        for tok in PRIVACY_SHARE_TOKENS:
            if tok in text:
                bad.append(f"{os.path.relpath(p, WS)}: '{tok}' 발견")
        if PRIVACY_PIN_RE.search(text):
            bad.append(f"{os.path.relpath(p, WS)}: PIN 평문 '0813' 발견")
    return bad


# ---------------------------------------------------------------------------
# G10 배포 지문 · gateRunId 연결
# ---------------------------------------------------------------------------
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def fingerprint_web(deploy: str) -> dict:
    out = {}
    for name in WEB_ASSET_FILES:
        p = os.path.join(deploy, name)
        if os.path.exists(p):
            out[name] = {"sha256": sha256_file(p), "bytes": os.path.getsize(p)}
        else:
            out[name] = {"sha256": None, "bytes": None, "missing": True}
    return out


def fingerprint_dir(directory: str) -> dict:
    out = {}
    if not os.path.isdir(directory):
        return out
    for name in sorted(os.listdir(directory)):
        if name.startswith("."):
            continue
        p = os.path.join(directory, name)
        if os.path.isfile(p):
            out[name] = {"sha256": sha256_file(p), "bytes": os.path.getsize(p)}
    return out


def check_miniapp_sync(web_dir: str, personal_dir: str, share_dir: str) -> dict:
    """개인·공유 미니앱이 웹 배포본에서 파생된 그대로인지 재계산 대조한다."""
    mismatches: list[str] = []
    checked = 0

    def eq(label: str, actual, expected) -> None:
        nonlocal checked
        checked += 1
        if actual != expected:
            mismatches.append(label)

    def read_opt(path):
        try:
            return _read_text(path)
        except OSError:
            return None

    def read_bin_opt(path):
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError:
            return None

    web_app = read_opt(os.path.join(web_dir, "app.js"))
    web_idx = read_opt(os.path.join(web_dir, "index.html"))
    try:
        exp_p_app = sm.build_app_js(web_app)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        exp_p_app = f"__build_error__{e}"
        mismatches.append(f"personal/app.js: 빌드 오류 {e}")
    try:
        exp_p_idx = sm.build_index_html(web_idx)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        exp_p_idx = f"__build_error__{e}"
        mismatches.append(f"personal/index.html: 빌드 오류 {e}")
    p_app = read_opt(os.path.join(personal_dir, "app.js"))
    p_idx = read_opt(os.path.join(personal_dir, "index.html"))
    eq("personal/app.js", p_app, exp_p_app)
    eq("personal/index.html", p_idx, exp_p_idx)
    for name in ("style.css", "data.js", "data.json", "manifest.json"):
        eq(f"personal/{name}", read_bin_opt(os.path.join(personal_dir, name)),
           read_bin_opt(os.path.join(web_dir, name)))
    for name in ("icon.svg", "icon-192.png", "icon-512.png"):
        eq(f"personal/{name}", read_bin_opt(os.path.join(personal_dir, name)),
           read_bin_opt(os.path.join(web_dir, name)))
    # 공유용은 "실제 개인 미니앱 파일"에서 파생돼야 한다
    try:
        exp_s_app = ss.build_app_js(p_app or "")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        exp_s_app = f"__build_error__{e}"
        mismatches.append(f"share/app.js: 빌드 오류 {e}")
    try:
        exp_s_idx = ss.build_index_html(p_idx or "")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        exp_s_idx = f"__build_error__{e}"
        mismatches.append(f"share/index.html: 빌드 오류 {e}")
    p_css = read_opt(os.path.join(personal_dir, "style.css")) or ""
    exp_s_css = p_css if ".share-notice" in p_css else p_css.rstrip() + "\n" + ss.SHARE_CSS
    try:
        exp_s_data, _removed = ss.build_data_js(read_opt(os.path.join(personal_dir, "data.js")) or "")
    except (Exception, SystemExit) as e:  # noqa: BLE001
        exp_s_data = f"__build_error__{e}"
        mismatches.append(f"share/data.js: 빌드 오류 {e}")
    eq("share/app.js", read_opt(os.path.join(share_dir, "app.js")), exp_s_app)
    eq("share/index.html", read_opt(os.path.join(share_dir, "index.html")), exp_s_idx)
    eq("share/style.css", read_opt(os.path.join(share_dir, "style.css")), exp_s_css)
    eq("share/data.js", read_opt(os.path.join(share_dir, "data.js")), exp_s_data)
    for name in ("icon.svg", "icon-192.png", "icon-512.png"):
        eq(f"share/{name}", read_bin_opt(os.path.join(share_dir, name)),
           read_bin_opt(os.path.join(personal_dir, name)))
    return {"ok": not mismatches, "checked": checked, "mismatches": mismatches[:30]}


def _fingerprint_digest(web: dict, personal: dict, share: dict) -> str:
    blob = json.dumps({"web": web, "personal": personal, "share": share},
                      sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def build_gate_manifest(repo: str = REPO, workspace: str = WS, now: datetime | None = None) -> dict:
    """배포 자산 SHA-256 지문 + 파생 동기화 + gateRunId(gr-<UTC>-<hash8>) 를 담은 레코드 생성."""
    deploy = repo
    personal = os.path.join(workspace, "mini-apps", "krx-swing")
    share = os.path.join(workspace, "mini-apps", "krx-swing-share")
    web = fingerprint_web(deploy)
    pers = fingerprint_dir(personal)
    shr = fingerprint_dir(share)
    digest = _fingerprint_digest(web, pers, shr)
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    gate_run_id = f"gr-{ts.strftime('%Y%m%dT%H%M%SZ')}-{digest[:8]}"
    mj = json.load(open(os.path.join(deploy, "manifest.json"), encoding="utf-8"))
    dj = json.load(open(os.path.join(deploy, "data.json"), encoding="utf-8"))
    return {
        "schemaVersion": "gate-manifest-v1",
        "gateVersion": GATE_VERSION,
        "gateRunId": gate_run_id,
        "generatedAt": ts.isoformat(timespec="seconds"),
        "fingerprintDigest": digest,
        "bound": {"snapshot_id": mj.get("snapshot_id"), "run_id": mj.get("run_id"),
                  "dataVersion": (dj.get("summary") or {}).get("dataVersion"),
                  "tradeDate": mj.get("tradeDate")},
        "assets": {"web": web, "personal": pers, "share": shr},
        "sync": check_miniapp_sync(deploy, personal, share),
    }


def write_gate_manifest(manifest: dict, path: str | None = None) -> str:
    path = path or os.path.join(REPO, GATE_MANIFEST_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)
    return path


def verify_gate_manifest(manifest: dict, repo: str = REPO, workspace: str = WS) -> list[str]:
    """기록된 gate_manifest 를 현재 디스크와 다시 대조 — 불일치 목록 반환."""
    errs: list[str] = []
    if not isinstance(manifest, dict):
        return ["gate_manifest 가 dict 아님"]
    if manifest.get("schemaVersion") != "gate-manifest-v1":
        errs.append(f"gate_manifest schemaVersion 오류: {manifest.get('schemaVersion')!r}")
    gid = str(manifest.get("gateRunId") or "")
    if not GATE_RUN_ID_RE.fullmatch(gid):
        errs.append(f"gateRunId 형식 오류: {gid!r}")
    current = build_gate_manifest(repo, workspace)
    assets = manifest.get("assets") or {}
    for scope in ("web", "personal", "share"):
        rec = assets.get(scope) or {}
        cur = current["assets"].get(scope) or {}
        if set(rec) != set(cur):
            errs.append(f"{scope} 자산 목록 불일치 — 기록 {len(rec)} vs 현재 {len(cur)}")
        for name, meta in rec.items():
            cm = cur.get(name)
            if not cm or (meta or {}).get("sha256") != cm.get("sha256"):
                errs.append(f"{scope}/{name}: 지문 불일치(옛 파일·변조 가능)")
    digest = _fingerprint_digest(assets.get("web") or {}, assets.get("personal") or {},
                                 assets.get("share") or {})
    if manifest.get("fingerprintDigest") != digest:
        errs.append("fingerprintDigest 불일치")
    if not gid.endswith("-" + digest[:8]):
        errs.append("gateRunId 해시8 이 지문 요약과 불일치")
    if not (manifest.get("sync") or {}).get("ok"):
        errs.append("개인·공유 미니앱 동기화 재계산 불일치: " +
                   " / ".join((manifest.get("sync") or {}).get("mismatches") or [])[:5])
    if not current["sync"]["ok"]:
        errs.append("현재 개인·공유 미니앱 동기화 불일치: " + " / ".join(current["sync"]["mismatches"][:5]))
    for k in ("snapshot_id", "run_id", "dataVersion", "tradeDate"):
        if (manifest.get("bound") or {}).get(k) != current["bound"].get(k):
            errs.append(f"bound.{k} 불일치 — 기록 {(manifest.get('bound') or {}).get(k)!r} vs 현재 {current['bound'].get(k)!r}")
    return errs


# ---------------------------------------------------------------------------
# 통합 실행
# ---------------------------------------------------------------------------
def _load_js(path: str) -> dict:
    text = open(path, encoding="utf-8").read()
    m = re.search(r"window\.KRX_DATA\s*=\s*", text)
    if not m:
        raise ValueError("window.KRX_DATA 없음")
    return json.loads(text[m.end():].strip().rstrip(";"))


def run_all(*, repo: str = REPO, workspace: str = WS, use_git: bool = True) -> dict:
    """모든 게이트 실행 → {"gates": [...], "ok": bool, "stale": bool, "counts": {...}}."""
    gates: list[dict] = []
    data_dir = os.path.join(workspace, "work", "quant", "data")
    docs_dir = os.path.join(workspace, "documents", "krx-swing")
    deploy = os.path.join(repo)
    share = os.path.join(workspace, "mini-apps", "krx-swing-share")

    def add(gid: str, name: str, ok: bool, detail: str = "", stale: bool = False):
        gates.append({"id": gid, "name": name, "ok": bool(ok), "stale": bool(stale), "detail": detail})

    dj = json.load(open(os.path.join(deploy, "data.json"), encoding="utf-8"))
    mj = json.load(open(os.path.join(deploy, "manifest.json"), encoding="utf-8"))
    sjs = _load_js(os.path.join(deploy, "data.js"))
    meta, summary, verification = dj.get("meta") or {}, dj.get("summary") or {}, dj.get("verification") or {}
    base_date = str(meta.get("baseDate") or mj.get("tradeDate") or "")
    reg = None
    try:
        reg = us.load_registry(None, data_dir)
    except Exception:  # noqa: BLE001
        reg = None
    earliest_snap = (((reg or {}).get("coverage") or {}).get("firstAvailableDate")
                     or qa.EARLIEST_SNAPSHOT_DATE)
    history_rows = dj.get("history") or []

    # ---- G1 스냅샷·매니페스트 정합
    g1 = []
    if not (dj.get("snapshot_id") == mj.get("snapshot_id") == sjs.get("snapshot_id") == summary.get("dataVersion")):
        g1.append("snapshot_id 불일치: data.json/manifest.json/data.js/summary")
    if not (dj.get("run_id") == mj.get("run_id") == sjs.get("run_id")):
        g1.append("run_id 불일치")
    if str(mj.get("tradeDate") or "") != base_date:
        g1.append(f"baseDate {base_date} ≠ manifest.tradeDate {mj.get('tradeDate')}")
    ps = mj.get("priceSource") or {}
    if ps.get("baseDateTag") != "minute_1530":
        g1.append(f"manifest.priceSource.baseDateTag = {ps.get('baseDateTag')!r} (minute_1530 아님)")
    picks = []
    for tr in ("A", "B"):
        picks += [("A" if tr == "A" else "B", p) for p in ((dj.get("tracks") or {}).get(tr) or {}).get("picks") or []]
    if len(picks) != 10:
        g1.append(f"픽 수 {len(picks)} ≠ 10 (A 5 + B 5 유지)")
    if not (mj.get("validation") or {}).get("ok"):
        g1.append("manifest.validation.ok != true")
    if str(verification.get("status") or "") != "rejected":
        g1.append(f"verification.status = {verification.get('status')!r} (rejected 아님)")
    add("G1", "스냅샷·매니페스트 정합 (snapshot_id·run_id·픽 10·검증 상태)", not g1, " / ".join(g1))

    # ---- G2 데이터 계보(close == hist) — 동일 세션일 때만 비교 통과
    g2_fail, g2_warn, g2_ok = [], [], 0
    hist_source = {}
    hs_path = os.path.join(data_dir, "hist_source.json")
    if os.path.exists(hs_path):
        hist_source = json.load(open(hs_path, encoding="utf-8"))
    ymd = base_date.replace("-", "")
    pick_tags = ps.get("picks") or {}
    for tr, p in picks:
        code = str(p.get("code"))
        pq = p.get("priceSource")
        ptag = ((pq.get("tag") if isinstance(pq, dict) else pq) or "").strip() or pick_tags.get(code) or ps.get("baseDateTag") or "unavailable"
        htag = hist_session_of(hist_source, code, ymd)
        hclose = hist_close_of(data_dir, code, ymd)
        r = lineage_compare(p.get("close"), hclose, ptag, htag)
        if r["status"] == "match":
            g2_ok += 1
        elif r["status"] == "session_mismatch":
            g2_warn.append(f"{code}: {r['warning']}")
        else:
            g2_fail.append(f"{code}: {r['warning']}")
    # history 오염 구간은 비교하지 않고 태그로 분리돼 있어야 한다
    for h in dj.get("history") or []:
        if h.get("review") and not h.get("priceBasis"):
            g2_fail.append(f"history {h.get('date')}: priceBasis 태그 없음(세션 분리 불가)")
    for tr in ("A", "B"):
        for p in ((dj.get("tracks") or {}).get(tr) or {}).get("picks") or []:
            if not p.get("priceSource"):
                g2_fail.append(f"pick {p.get('code')}: priceSource 태그 없음")
    # (2026-12-26 #138+#139 5건) 정규장 헤드라인 숫자에 다른 세션 행이 재합산 0건인지 명시 단정
    qeval = qa.evaluate_history(history_rows, earliest_snapshot_date=earliest_snap)
    headline_foreign = qeval["quarantineRowsInHeadline"]
    if headline_foreign != 0:
        g2_fail.append(f"정규장 헤드라인 숫자에 타 세션 행 재합산 {headline_foreign}건 (0건이어야 함)")
    for d in qeval["quarantined"]["dates"]:
        if d in qeval["headline"]["dates"]:
            g2_fail.append(f"{d}: 정규장 헤드라인과 격리 행이 같은 날짜에 혼재")
    g2_summary = (f"일치 {g2_ok}/10 · 세션 불일치 경고 {len(g2_warn)} · 불일치 {len(g2_fail)} · "
                  f"정규장 헤드라인 재합산 타 세션 {headline_foreign}건 (격리 제외 {qeval['excludedCount']}행)")
    if g2_warn:
        add("G2", "데이터 계보(close == hist · 동일 세션만 비교 · 정규장 헤드라인 타 세션 재합산 0건)", False,
            g2_summary + " — " + " / ".join(g2_warn[:5] + g2_fail[:5]))
    else:
        add("G2", "데이터 계보(close == hist · 동일 세션만 비교 · 정규장 헤드라인 타 세션 재합산 0건)", not g2_fail,
            g2_summary + ((" — " + " / ".join(g2_fail[:5])) if g2_fail else ""))

    # ---- G3 다중 검정 기록 검사
    exp_path = os.path.join(docs_dir, "experiments.md")
    exp_text = open(exp_path, encoding="utf-8").read() if os.path.exists(exp_path) else ""
    parsed = parse_experiments_md(exp_text, docs_dir)
    g3_errs = list(parsed.get("issues") or [])
    if not parsed.get("ok") and not g3_errs:
        g3_errs.append("등록부 파싱 실패")
    g3_errs += cross_check_experiments_registry(parsed, verification)
    if not parsed.get("ohlcvClosed"):
        g3_errs.append("OHLCV 결론(공식 종료) 문구 없음")
    # (1건 G3 확장) 격리(quarantine) 행은 헤드라인 집계에서 자동 제외 — 격리 행 0건 단정
    g3_errs += qa.assert_headline_clean(history_rows, earliest_snapshot_date=earliest_snap)
    qagg = qa.headline_aggregate(history_rows, earliest_snapshot_date=earliest_snap)
    if qagg["quarantineRowsInHeadline"] != 0:
        g3_errs.append(f"헤드라인 집계에 격리 행 {qagg['quarantineRowsInHeadline']}건")
    g3_detail = (f"시도 {parsed.get('attempted')} · 기각 {parsed.get('rejected')} · 보류 {parsed.get('pending')} · 통과 {parsed.get('adopted')} · "
                 f"동결 {parsed.get('frozen')} · 통과율 분모 {parsed.get('denominator')} · 통과율 {parsed.get('passRatePct')}% · "
                 f"누락 ID {len(parsed.get('missingIds') or [])} · "
                 f"격리(quarantine) 제외 {qeval['excludedCount']}행 "
                 f"[정규장 헤드라인 {qeval['headline']['rows']}행 (A {qeval['headline']['byTrack']['A']} · B {qeval['headline']['byTrack']['B']} · 평가일 {qeval['headline']['evalDays']}일) · "
                 f"격리 행 헤드라인 포함 0건 · 사유 {qeval['quarantined']['byReason']}]")
    add("G3", "다중 검정 기록 검사 (experiments.md 등록부 · 통과율 분모 · 누락 ID 0 · 격리 헤드라인 0건)", not g3_errs,
        g3_detail + ((" — " + " / ".join(g3_errs[:5])) if g3_errs else ""))

    # ---- G4 비용 2배 민감도
    cost_ledger = []
    try:
        cost_ledger = pl.load_ledger(os.path.join(data_dir, "paper_ledger.jsonl"))
    except Exception:  # noqa: BLE001
        cost_ledger = []
    csg = cost_sensitivity_gate(1.0, cost_ledger)
    g4_errs = [] if csg["ok"] else ["비용 시나리오 단조성/값 불일치"]
    inv, sign = csg["selectionInvariance"], csg["stressSign"]
    if not inv["invariant"]:
        g4_errs.append(f"비용 상승 시 거래 선택 불변성 위반 — 같은 거래 집합 아님: {inv['changed']}")
    if sign["ok"] is False:
        g4_errs.append(f"0.50/0.60% 스트레스 양(+) 부호 유지 실패: {sign['stress_0_50']}% / {sign['stress_0_60']}%")
    # 실측 history 민감도: 비용 0.30% > 0.35% 순수익률이어야 한다
    for h in dj.get("history") or []:
        sens = h.get("sensitivity") or {}
        for tk in ("A", "B"):
            t = ((sens.get("tracks") or {}).get(tk)) or {}
            if t.get("avg") is not None and t.get("avgNet30") is not None and t.get("avgNet35") is not None:
                if not (t["avgNet30"] > t["avgNet35"]):
                    g4_errs.append(f"history {h.get('date')} {tk}: 0.30% 순수익률이 0.35%보다 낮음")
    add("G4", "비용 포함 2배 민감도 (0.30/0.35/0.50/0.60% · 거래 선택 불변성 · 0.50/0.60% 양(+) 유지)", not g4_errs,
        f"시나리오 {csg['scenarios']} · 1% 예시 stress(+)={csg['stressPositiveSample']['pass']} · "
        f"거래 선택 불변성(동일 거래 집합) {inv['invariant']} (청산 {inv['closedCount']}건) · "
        f"0.50/0.60% 부호 유지 {sign['ok']} ({sign['note']})" +
        ((" — " + " / ".join(g4_errs[:3])) if g4_errs else ""))

    # ---- G5 미래 정보 차단
    g5_errs = check_eval_dates(dj.get("history") or []) + check_runtime_order(mj, summary)
    for h in dj.get("history") or []:
        sens = h.get("sensitivity") or {}
        sa, ea = sens.get("signalAt"), sens.get("evalAt")
        if sa and ea:
            try:
                if datetime.fromisoformat(sa) > datetime.fromisoformat(ea):
                    g5_errs.append(f"history {h.get('date')}: signalAt > evalAt")
            except Exception:
                pass
    asof_errs = oda.asof_self_check()
    g5_errs += asof_errs
    add("G5", "미래 정보 차단 (계산 시각 < 진입 시각 · 기준일 > 평가일 금지 · OpenDART as-of)", not g5_errs,
        "history evalDate·sensitivity signalAt/evalAt·generatedAt 순서 확인 · "
        f"OpenDART as-of(filedAt ≤ signalAt · 정정공시 소급 누수 차단) 자체검증 {'PASS' if not asof_errs else 'FAIL'}" +
        ((" — " + " / ".join(g5_errs[:5])) if g5_errs else ""))

    # ---- G6 TRUTH.md 낡음 경고
    truth_path = os.path.join(docs_dir, "TRUTH.md")
    truth_text = open(truth_path, encoding="utf-8").read() if os.path.exists(truth_path) else ""
    head = parent = None
    if use_git:
        head = _git(repo, "rev-parse", "HEAD")
        parent = _git(repo, "rev-parse", "HEAD~1")
    tr = truth_staleness(truth_text, head_full=head, parent_full=parent, manifest=mj)
    add("G6", "TRUTH.md 커밋 해시 낡음 경고 (STALE)", not tr["stale"], tr["message"] or
        f"기준 커밋 {tr['truthCommit']} = HEAD {(head or '')[:7]} · snapshot_id/run_id 일치 {tr['snapshotMatch']}/{tr['runMatch']}",
        stale=tr["stale"])

    # ---- G7 유니버스 스냅샷 레지스트리
    g7_errs = []
    try:
        if reg is None:
            reg = us.load_registry(None, data_dir)
        g7_errs = us.validate_registry(reg, data_dir)
    except Exception as e:  # noqa: BLE001
        g7_errs = [f"레지스트리 로드 실패: {e}"]
    g7_detail = ""
    if reg:
        hit = us.lookup(reg, base_date)
        if hit.get("status") != "available":
            g7_errs.append(f"기준일 {base_date} 스냅샷 없음")
        un = us.lookup(reg, "2026-11-30") if reg.get("availableDates") and reg["availableDates"][0] > "2026-11-30" else None
        if un is not None and un.get("label") != us.UNAVAILABLE_LABEL:
            g7_errs.append("스냅샷 없는 시점이 '재현 불가 (snapshot unavailable)' 로 표기되지 않음")
        fh = str(hit.get("fullHash") or "")
        g7_detail = (f"스냅샷 {len(reg.get('availableDates') or [])}개({reg['coverage']['firstAvailableDate']}~{reg['coverage']['lastAvailableDate']}) · "
                     f"기준일 {base_date} → {hit.get('universeSnapshotId')} (fullHash {len(fh)}자 · {fh[:12]}…) · "
                     f"스키마 필드 {len(us.SCHEMA_FIELDS)}종(원천 없는 값 null/unavailable) · 이전 구간 '{us.UNAVAILABLE_LABEL}'")
    add("G7", "유니버스 스냅샷 식별자(universeSnapshotId · fullHash 64자 · 스키마 필드) · 상장폐지 이력 보존 틀", not g7_errs,
        g7_detail + ((" — " + " / ".join(g7_errs[:5])) if g7_errs else ""))

    # ---- G8 종이 거래 장부
    g8_errs = []
    ledger_path = os.path.join(data_dir, "paper_ledger.jsonl")
    if not os.path.exists(ledger_path):
        g8_errs.append(f"장부 파일 없음: {ledger_path}")
    entries = []
    try:
        entries = pl.load_ledger(ledger_path)
        for r in entries:
            g8_errs += [f"{r.get('id')}: {e}" for e in pl.validate_entry(r)]
    except Exception as e:  # noqa: BLE001
        g8_errs.append(str(e))
    agg = pl.aggregate(entries)
    try:
        rec_res = pl.reconcile(entries, history=dj.get("history") or [], as_of=base_date)
        if not rec_res.get("ok"):
            g8_errs.append("일일 대사(reconcile) 불일치: " + " / ".join((rec_res.get("issues") or [])[:3]))
    except Exception as e:  # noqa: BLE001
        rec_res = {"ok": False, "issues": [str(e)], "n": len(entries), "note": "대사 실패"}
        g8_errs.append(f"일일 대사(reconcile) 실패: {e}")
    add("G8", "종이 거래 장부(paper ledger) — 비용 포함 · 레코드 규칙 · 가짜 거래 0 · 일일 대사(reconcile)", not g8_errs,
        f"n={agg['n']} (청산 {agg['closed']} · 열림 {agg['open']}) · 비용 {pl.COST_BASE_PCT}/{pl.COST_SENSITIVITY_PCT}/{pl.COST_STRESS_PCT}/{pl.COST_STRESS_2X_PCT}% · "
        f"reconcile {'PASS' if rec_res.get('ok') else 'FAIL'} ({rec_res.get('note', '')})" +
        ((" — " + " / ".join(g8_errs[:5])) if g8_errs else ""))

    # ---- G9 프라이버시
    share_files = []
    if os.path.isdir(share):
        share_files = [os.path.join(share, f) for f in os.listdir(share)
                       if os.path.isfile(os.path.join(share, f)) and not f.startswith(".")]
    deploy_files = [os.path.join(deploy, f) for f in PRIVACY_DEPLOY_FILES]
    priv = privacy_scan(share_files) + privacy_scan(deploy_files)
    add("G9", "프라이버시 — 공유 미니앱·배포 자산 개인정보/개인 보유/PIN 0건", not priv,
        f"검사 {len(share_files) + len(deploy_files)}파일" + ((" — " + " / ".join(priv[:5])) if priv else ""))

    # ---- G10 배포 지문 + gateRunId 연결
    g10_errs = []
    gate_manifest = None
    try:
        gate_manifest = build_gate_manifest(repo, workspace)
        gm_path = write_gate_manifest(gate_manifest, os.path.join(repo, GATE_MANIFEST_NAME))
        with open(gm_path, encoding="utf-8") as f:
            gm_back = json.load(f)
        if gm_back.get("gateRunId") != gate_manifest.get("gateRunId"):
            g10_errs.append("gate_manifest.json 되읽기 불일치")
        g10_errs += verify_gate_manifest(gm_back, repo, workspace)
    except Exception as e:  # noqa: BLE001
        g10_errs.append(f"gate_manifest 생성/검증 실패: {e}")
    gm_detail = ""
    if gate_manifest:
        na = sum(len(v) for v in (gate_manifest.get("assets") or {}).values())
        sync = gate_manifest.get("sync") or {}
        gm_detail = (f"gateRunId {gate_manifest['gateRunId']} · 자산 지문 {na}파일 "
                     f"(웹 {len(gate_manifest['assets']['web'])} · 개인 {len(gate_manifest['assets']['personal'])} · 공유 {len(gate_manifest['assets']['share'])}) · "
                     f"동기화 재계산 {sync.get('checked', 0)}항목 일치 {sync.get('ok')} · "
                     f"결속 snapshot {gate_manifest['bound'].get('snapshot_id')} / run {gate_manifest['bound'].get('run_id')}")
    add("G10", "배포 지문 + gateRunId 연결 (gate_manifest.json · 웹/개인/공유 SHA-256 · 옛 원본 차단)", not g10_errs,
        gm_detail + ((" — " + " / ".join(g10_errs[:5])) if g10_errs else ""))

    # ---- G11 원천-파생 신선도 게이트 (fail-closed)
    now_kst = datetime.now(KST)
    fgr: dict = {}
    try:
        fgr = fg.validate_deployed(deploy, data_dir, now=now_kst)
    except Exception as e:  # noqa: BLE001
        fgr = {"ok": False, "blocked": True, "reasons": ["error"],
               "detail": f"신선도 검증 실패(fail-closed): {type(e).__name__}: {e}"}
    g11_errs = [] if fgr.get("ok") else [fgr.get("detail") or "신선도 차단"]
    add("G11", "원천-파생 신선도 게이트 (sourceSnapshotId·baseDate·generatedAt KST·KRX 거래일 달력 · fail-closed)", not g11_errs,
        fgr.get("detail", "") + ((" — " + " / ".join(g11_errs[:5])) if g11_errs else ""))

    # ---- G12 실험별 append-only 해시 체인
    g12_errs: list[str] = []
    chain_entries: list[dict] = []
    chain_ids: list[str] = []
    chain_path = os.path.join(data_dir, "experiments_chain.jsonl")
    try:
        chain_entries = ec.load_chain(chain_path)
        g12_errs += ec.verify_chain(chain_entries)
        g12_errs += ec.verify_against_records(chain_entries, parsed, exp_text)
        chain_ids = [str(e.get("id")) for e in chain_entries]
        need_ids = [f"EXP-{i:03d}" for i in range(1, 12)] + ["OBS-001", "OBS-002"]
        miss_ids = [x for x in need_ids if x not in chain_ids]
        if miss_ids:
            g12_errs.append("체인 누락 ID: " + ", ".join(miss_ids))
    except Exception as e:  # noqa: BLE001
        g12_errs.append(f"해시 체인 로드/검증 실패: {e}")

    def _chain_span(prefix: str) -> str:
        nums = sorted({int(x.rsplit("-", 1)[1]) for x in chain_ids if x.startswith(prefix + "-") and x.rsplit("-", 1)[1].isdigit()})
        if not nums:
            return f"{prefix} 없음"
        if nums == list(range(min(nums), max(nums) + 1)):
            return f"{prefix}-{min(nums):03d}~{max(nums):03d}"
        return ", ".join(f"{prefix}-{n:03d}" for n in nums)

    g12_detail = (f"체인 {len(chain_entries)}건 ({_chain_span('EXP')} · {_chain_span('OBS')}) · head {str(ec.chain_head(chain_entries) or '—')[:12]}… · "
                  f"prevHash 연결 · SHA-256 64자 · append-only · experiments.md 교차 일치 · 과거 1바이트 변조 탐지")
    add("G12", "실험별 append-only 해시 체인 (experiments_chain.jsonl · verify_chain · 변조 탐지)", not g12_errs,
        g12_detail + ((" — " + " / ".join(g12_errs[:5])) if g12_errs else ""))

    # ---- G13 안전장치 합성 리허설 6종 (격리 실행) · 실전 발동 라벨
    try:
        rh = rsim.run_all()
    except Exception as e:  # noqa: BLE001
        rh = {"ok": False, "passed": 0, "total": 6, "detail": f"리허설 실행 실패: {type(e).__name__}: {e}"}
    real_rs = dj.get("riskState") if isinstance(dj.get("riskState"), dict) else {}
    live_tr = real_rs.get("transitions") if isinstance(real_rs.get("transitions"), list) else []
    live_s1 = sum(1 for x in live_tr if isinstance(x, dict) and x.get("type") == "stage1_trigger")
    live_s2 = sum(1 for x in live_tr if isinstance(x, dict) and x.get("type") == "stage2_trigger")
    live_total = live_s1 + live_s2
    live_label = ("실전 발동 0회 = 미검증" if live_total == 0
                  else f"실전 발동 {live_total}회 (1단계 {live_s1} · 2단계 {live_s2})")
    g13_errs = [] if rh.get("ok") else [rh.get("detail") or "합성 리허설 실패"]
    add("G13", "안전장치 합성 리허설 6종 (격리 실행) · 실전 발동 0회 = 미검증 라벨 근거", not g13_errs,
        f"{rh.get('detail', '')} · 실제 riskState {real_rs.get('halt_state') or '—'} · {live_label} (전이 {len(live_tr)}건)" +
        ((" — " + " / ".join(g13_errs[:5])) if g13_errs else ""))

    # ---- G14 수집 성공 생존 신호(heartbeat)
    try:
        _mj_hb, _hs_hb = fg.load_deployed_inputs(deploy, data_dir)
        hb = fg.check_heartbeat(_mj_hb, _hs_hb, now=now_kst)
    except Exception as e:  # noqa: BLE001
        hb = {"ok": False, "detail": f"heartbeat 입력 읽기 실패(fail-closed): {type(e).__name__}: {e}"}
    g14_errs = [] if hb.get("ok") else [hb.get("detail") or "heartbeat 차단"]
    add("G14", "수집 성공 생존 신호 heartbeat (마지막 수집·checkedAt·게시 KST · 지연 임계)", not g14_errs,
        hb.get("detail", "") + ((" — " + " / ".join(g14_errs[:5])) if g14_errs else ""))

    stale_any = any(g["stale"] for g in gates)
    ok_any = all(g["ok"] for g in gates)
    return {"gates": gates, "ok": ok_any, "stale": stale_any,
            "counts": {"passed": sum(1 for g in gates if g["ok"]), "total": len(gates),
                       "stale": sum(1 for g in gates if g["stale"])},
            "experiments": {k: v for k, v in parsed.items() if k not in ("ids", "observations")},
            "truth": tr, "universe": {"snapshots": (reg or {}).get("availableDates")},
            "quarantine": {k: v for k, v in qeval.items() if k != "rows"},
            "gateManifest": {"gateRunId": (gate_manifest or {}).get("gateRunId"),
                             "gateVersion": (gate_manifest or {}).get("gateVersion"),
                             "fingerprintDigest": (gate_manifest or {}).get("fingerprintDigest"),
                             "syncOk": ((gate_manifest or {}).get("sync") or {}).get("ok")},
            "paperLedger": agg,
            "freshness": fgr, "heartbeat": hb, "rehearsal": rh,
            "experimentsChain": {"n": len(chain_entries), "head": ec.chain_head(chain_entries)},
            "liveHaltLabel": live_label}


def print_report(res: dict) -> None:
    for g in res["gates"]:
        tag = "STALE" if g["stale"] else ("PASS" if g["ok"] else "FAIL")
        print(f"[{tag}] {g['id']} {g['name']}")
        if g["detail"]:
            print(f"       {g['detail']}")
        if g["stale"] and STALE_MARK not in g["detail"]:
            print(f"       {STALE_MARK}")
    c = res["counts"]
    print(f"\n===== verify_all {c['passed']}/{c['total']} PASS · STALE {c['stale']} → {'OK' if res['ok'] and not res['stale'] else 'BLOCKED'} =====")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="스윙보드 자동 정합성 게이트")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--workspace", default=WS)
    ap.add_argument("--no-git", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = run_all(repo=a.repo, workspace=a.workspace, use_git=not a.no_git)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    else:
        print_report(res)
    return 0 if (res["ok"] and not res["stale"]) else 1


if __name__ == "__main__":
    sys.exit(main())
