#!/usr/bin/env python3
"""KRX 스윙 대시보드 data.js 갱신기.

사용법
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json --no-push
  옵션: --no-charts(일봉 보충 끄기) --no-v4(v4 지표 계산 끄기) --data 다른 data.js(시험용)

동작
 1) payload.json 을 data.js 의 window.KRX_DATA 에 깊은 병합(객체 재귀 / 배열 통째 교체)
 2) 기준일(meta.baseDate)이 바뀌면 직전 추천 TOP 5 를 history 에 '진행중' 으로 자동 누적
 3) meta.updatedAt / updatedLabel 을 현재 시각(KST)으로 갱신
 4) picks[].chart(최근 60거래일 일봉) 보충 — work/quant/data/hist 캐시 → 네이버 금융
 5) v4 지표(재무 배지·눌림 진입가·2단 익절·1년 승률·시장 폭)를 v4_metrics.py 로 재계산
 6) quotes(종목별 최신가) 재구성 — 종목별 관측 시각(observed_at) 기준.
    · 장중 현재가(intraday_*)와 확정 종가(close_*)를 따로 보관하고, 대표 최신가는 관측 시각이
      더 늦은 쪽(같은 시각이면 확정 종가)으로 정합니다.
    · 같은 날 장중 갱신(09:37 → 12:13)은 시각이 더 늦어 반영되고, 역순으로 늦게 도착한
      응답(12:13 뒤에 온 09:37)은 더 오래된 observed_at 이라 최신값을 덮지 못합니다.
 7) 스냅샷 검증(필수 필드·종목 수·중복·시각·quotes 일관성) → 통과한 경우에만 임시 파일에 쓰고
    data.js·data.json·manifest.json 을 원자적으로 교체합니다. 실패하면 직전 정상본을 유지합니다.
    manifest.json 에는 schemaVersion·tradeDate·session·generatedAt·status·partial·stale·warnings 가
    들어가고, 기존 PWA manifest 필드(name·icons·start_url …)는 그대로 보존합니다.
 8) index.html 의 ?v= 캐시 버스팅 갱신 + 미니앱(mini-apps/krx-swing/data.js) 동기화
 9) git add -A → commit → push origin main

payload 검증: intraday.rows 에 code·price 가 없거나 commonIssues/picks[].issues 형식이
깨져 있으면 빈 값으로 덮어쓰지 않도록 0 이 아닌 코드로 중단합니다.
스냅샷 검증 실패 시 코드 3, payload 형식 오류 시 코드 2 로 끝납니다.
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import traceback
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)                      # tmp/stock-deploy
WS = os.path.dirname(os.path.dirname(REPO))        # workspace root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, "data.js")
MIRRORS = [os.path.join(WS, "mini-apps", "krx-swing", "data.js"),
           os.path.join(WS, "tmp", "stockapp", "data.js")]
WEEK = "월화수목금토일"
RULES = {"A": {"target": 10, "stop": 5, "hold": 10}, "B": {"target": 10, "stop": 7, "hold": 15}}
SNAP_FIELDS = ("rank", "name", "code", "market", "sector", "close", "change", "target",
               "stop", "stop7", "stop10", "holdA", "holdB", "atr")
SNAP_SCHEMA_VERSION = 3
LOCK_NAME = ".snapshot.lock"
SEQ_NAME = ".snapshot_run_id"
REQUIRED_PICK_FIELDS = ("rank", "name", "code", "close", "change", "target", "stop", "stop7",
                        "gapBanA", "gapBanB", "holdA", "holdB", "atr")
STALE_BUSINESS_DAYS = 2
# 규칙 상태 기계(riskState) — 2026-12-20 본안(고점 2개 분리 · 20% 정상 시작 히스테리시스 · 낡은 시세 재개 차단)
RISK_STATE_SCHEMA = 1
RISK_MODEL = "split-peak-hysteresis-v2"
RISK_FRAC_FULL, RISK_FRAC_LOW = "full", "low"
RISK_RULES = {
    "operationalPeakResetOnStage1Resume": True,   # 1단계 재개 시 운영 고점을 현재 자산으로 리셋
    "globalPeakReset": False,                      # 전역 고점은 리셋하지 않음(2단계 최종 차단선)
    "ddStage1Pct": -10.0, "ddStage2Pct": -18.0, "resumeCooldownDays": 5,
    "fracLowPct": 10.0, "fracHighPct": 20.0,
    "fracStartMode": "full", "fracStartPct": 20.0,   # 본안: 20% 정상 비중으로 시작(실전 PF<0.90 시 10% 전환)
    "expandPf": 1.10, "shrinkPf": 0.90, "minTrades": 20, "dwellDays": 10,
}
MAX_RISK_TRANSITIONS = 40
PWA_KEYS = ("name", "short_name", "description", "start_url", "scope", "display", "orientation",
            "background_color", "theme_color", "lang", "icons")
DEFAULT_PWA = {
    "name": "KRX 스윙 퀀트 대시보드",
    "short_name": "KRX 스윙",
    "description": "Track A 원안 vs Track B 2년 검증 개선안 — 국내 주식 스윙 리서치 대시보드",
    "start_url": "./index.html",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait-primary",
    "background_color": "#0a0e17",
    "theme_color": "#0a0e17",
    "lang": "ko",
    "icons": [],
}


# ------------------------------------------------------------------ 파일 입출력
def load_payload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_data(path):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    i = src.index("{")
    j = src.rindex("}")
    return src[:i], json.loads(src[i:j + 1])


def dump_data(path, header, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")


def deep_merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# ------------------------------------------------------------------ 시각 helpers
def parse_kst(s, default_time=None):
    """'YYYY-MM-DD HH:MM' / ISO 문자열 / 날짜만 → KST aware datetime (실패 시 None)."""
    if s is None:
        return None
    if isinstance(s, datetime):
        return s.astimezone(KST) if s.tzinfo else s.replace(tzinfo=KST)
    txt = str(s).strip()
    if not txt:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        txt = f"{txt}T{default_time or '15:30'}:00"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", txt):
        txt = txt.replace(" ", "T") + ":00"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", txt):
        txt = txt.replace(" ", "T")
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def iso_kst(dt):
    return dt.astimezone(KST).isoformat(timespec="seconds") if dt else None


def _price_num(v):
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        n = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return int(round(n)) if abs(n - round(n)) < 1e-9 else n


def _infer_quote_time(q):
    """observed_at 이 없던 구버전 quotes 의 관측 시각을 date·label 에서 복원."""
    date = str(q.get("date") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", str(q.get("label") or ""))
    if m:
        return parse_kst(f"{date} {int(m.group(1)):02d}:{m.group(2)}")
    return parse_kst(date, "15:30" if str(q.get("source")) == "picks" else "09:30")


def _norm_quote(q):
    """기존 quotes 항목을 새 구조(관측 시각·source/session·intraday_*/close_*)로 정규화."""
    if not isinstance(q, dict):
        return None
    price = _price_num(q.get("price"))
    if price is None:
        return None
    e = dict(q)
    e["price"] = price
    src = str(q.get("source") or "").strip()
    obs = parse_kst(q.get("observed_at")) or _infer_quote_time(q)
    if obs:
        e["observed_at"] = iso_kst(obs)
    if src in ("intraday", "picks"):
        e["source"] = src
        e["session"] = "intraday" if src == "intraday" else "close"
    if src == "intraday" or e.get("intraday_price") not in (None, ""):
        if e.get("intraday_price") in (None, ""):
            e["intraday_price"] = price
        if not e.get("intraday_observed_at") and obs:
            e["intraday_observed_at"] = iso_kst(obs)
        if not e.get("intraday_date"):
            e["intraday_date"] = str(q.get("date") or "")[:10]
        if not e.get("intraday_label"):
            e["intraday_label"] = q.get("label") or ""
    if src == "picks" or e.get("close_price") not in (None, ""):
        if e.get("close_price") in (None, ""):
            e["close_price"] = price
        if not e.get("close_observed_at") and obs:
            e["close_observed_at"] = iso_kst(obs)
        if not e.get("close_date"):
            e["close_date"] = str(q.get("date") or "")[:10]
        if not e.get("close_label"):
            e["close_label"] = q.get("label") or ""
    return e


def _recompute_quote_rep(e):
    """intraday_* 와 close_* 중 관측 시각이 더 늦은 후보를 대표 최신가(price)로 고른다."""
    cands = []
    ip = _price_num(e.get("intraday_price"))
    io = parse_kst(e.get("intraday_observed_at"))
    if ip is not None and io:
        cands.append((io, 0, "intraday", ip, str(e.get("intraday_date") or e.get("date") or "")[:10],
                      e.get("intraday_label") or e.get("label") or ""))
    cp = _price_num(e.get("close_price"))
    co = parse_kst(e.get("close_observed_at"))
    if cp is not None and co:
        cands.append((co, 1, "picks", cp, str(e.get("close_date") or e.get("date") or "")[:10],
                      e.get("close_label") or e.get("label") or ""))
    if not cands:
        return
    # 관측 시각 우선, 같은 시각이면 확정 종가(1) 우선
    best = max(cands, key=lambda c: (c[0], c[1]))
    e["price"] = best[3]
    e["source"] = best[2]
    e["session"] = "intraday" if best[2] == "intraday" else "close"
    e["observed_at"] = iso_kst(best[0])
    e["date"] = best[4]
    e["label"] = best[5]


# ------------------------------------------------------------------ 검증
class PayloadError(Exception):
    pass


class SnapshotError(Exception):
    pass


class StaleRunError(SnapshotError):
    """더 최신 run_id 의 스냅샷이 이미 공개된 뒤 늦게 끝난 이전 run — 덮어쓰지 않는다."""
    pass


# ------------------------------------------------------------------ 잠금 · run_id · snapshot_id
def _lock_path(data_path):
    return os.path.join(os.path.dirname(os.path.abspath(data_path)), LOCK_NAME)


def _seq_path(data_path):
    return os.path.join(os.path.dirname(os.path.abspath(data_path)), SEQ_NAME)


@contextmanager
def snapshot_lock(data_path, timeout=60.0):
    """같은 data.js 를 쓰는 rebuild 끼리 직렬화하는 파일 잠금(fcntl.flock)."""
    lp = _lock_path(data_path)
    os.makedirs(os.path.dirname(lp), exist_ok=True)
    fh = open(lp, "a+")
    try:
        deadline = time.time() + timeout
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > deadline:
                    raise SnapshotError("스냅샷 잠금 대기 시간 초과")
                time.sleep(0.05)
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        fh.close()


def _read_published_ids(data_dir):
    """공개된 manifest.json(우선) 또는 data.js 안의 manifest 에서 (run_id, snapshot_id)."""
    mp = os.path.join(data_dir, "manifest.json")
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
        if isinstance(m, dict) and (m.get("run_id") is not None or m.get("snapshot_id")):
            rid = int(m["run_id"]) if m.get("run_id") is not None else 0
            return rid, m.get("snapshot_id")
    except Exception:
        pass
    try:
        _, d = load_data(os.path.join(data_dir, "data.js"))
        m = d.get("manifest") or {}
        rid = int(m["run_id"]) if m.get("run_id") is not None else int(d.get("run_id") or 0)
        return rid, (m.get("snapshot_id") or d.get("snapshot_id"))
    except Exception:
        pass
    return 0, None


def _allocate_run_unlocked(data_path, now=None):
    """잠금을 이미 잡은 상태에서 단조 증가 run_id 와 공통 snapshot_id 를 발급."""
    now = now or datetime.now(KST)
    d = os.path.dirname(os.path.abspath(data_path))
    seq_p = _seq_path(data_path)
    cur = 0
    try:
        with open(seq_p, encoding="utf-8") as f:
            cur = int((f.read() or "0").strip() or 0)
    except Exception:
        cur = 0
    pub_id, _ = _read_published_ids(d)
    run_id = max(cur, pub_id) + 1
    tmp = seq_p + f".tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(run_id))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, seq_p)
    snapshot_id = f"{now.strftime('%Y%m%dT%H%M%S')}-r{run_id}-{secrets.token_hex(3)}"
    return run_id, snapshot_id


def allocate_run(data_path, now=None):
    """rebuild 시작 시점에 run_id·snapshot_id 를 예약(잠금 안에서 번호만 발급)."""
    with snapshot_lock(data_path):
        return _allocate_run_unlocked(data_path, now=now)


def _valid_issues(items, where):
    if isinstance(items, dict):
        items = items.get("items")
    if not isinstance(items, list):
        raise PayloadError(f"{where} 는 배열이어야 합니다")
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not str(it.get("title") or "").strip():
            raise PayloadError(f"{where}[{i}] 에 title 이 없습니다")
        if not str(it.get("summary") or "").strip():
            print(f"  ! {where}[{i}] summary 가 비어 있습니다(계속 진행)")


def validate(payload):
    intraday = payload.get("intraday")
    if isinstance(intraday, dict):
        rows = intraday.get("rows")
        if rows is not None:
            if not isinstance(rows, list):
                raise PayloadError("intraday.rows 는 배열이어야 합니다")
            for i, row in enumerate(rows):
                if (not isinstance(row, dict) or not str(row.get("code") or "").strip()
                        or row.get("price") in (None, "", 0)
                        or (isinstance(row.get("price"), (int, float)) and row.get("price") <= 0)):
                    raise PayloadError(f"intraday.rows[{i}] 에 code·price 가 없습니다(빈 값·0원 덮어쓰기 방지)")

    if "commonIssues" in payload and payload["commonIssues"] is not None:
        _valid_issues(payload["commonIssues"], "commonIssues")

    for track in ("A", "B"):
        picks = ((payload.get("tracks") or {}).get(track) or {}).get("picks") or []
        if not isinstance(picks, list):
            raise PayloadError(f"tracks.{track}.picks 는 배열이어야 합니다")
        for i, pick in enumerate(picks):
            if not isinstance(pick, dict):
                raise PayloadError(f"tracks.{track}.picks[{i}] 형식 오류")
            for field in ("issues", "news"):
                if field in pick and pick[field]:
                    _valid_issues(pick[field], f"tracks.{track}.picks[{i}].{field}")


def validate_snapshot(data, now=None):
    """공개 전 스냅샷 검증 — 오류 메시지 목록(빈 목록이면 통과)."""
    errs = []
    now = now or datetime.now(KST)
    if not isinstance(data, dict):
        return ["data 가 객체가 아닙니다"]

    meta = data.get("meta")
    if not isinstance(meta, dict):
        errs.append("meta 없음")
    else:
        bd = str(meta.get("baseDate") or "")
        bdd = parse_kst(bd) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", bd) else None
        if bdd is None:
            errs.append(f"meta.baseDate 형식 오류: {bd!r}")
        elif bdd.date() > now.date() + timedelta(days=1):
            errs.append(f"meta.baseDate 가 미래입니다: {bd}")
        if meta.get("updatedAt"):
            ud = parse_kst(meta.get("updatedAt"))
            if ud is None:
                errs.append(f"meta.updatedAt 시각 형식 오류: {meta.get('updatedAt')!r}")
            elif ud > now + timedelta(minutes=5):
                errs.append("meta.updatedAt 가 미래 시각입니다")

    tracks = data.get("tracks")
    total_picks = 0
    if not isinstance(tracks, dict):
        errs.append("tracks 없음")
    else:
        for tk in ("A", "B"):
            tr = tracks.get(tk)
            if not isinstance(tr, dict):
                errs.append(f"tracks.{tk} 없음")
                continue
            picks = tr.get("picks")
            if not isinstance(picks, list):
                errs.append(f"tracks.{tk}.picks 배열 아님")
                continue
            if len(picks) > 5:
                errs.append(f"tracks.{tk}.picks 개수 {len(picks)} > 5")
            total_picks += len(picks)
            seen_codes, seen_ranks = set(), set()
            for i, p in enumerate(picks):
                if not isinstance(p, dict):
                    errs.append(f"tracks.{tk}.picks[{i}] 객체 아님")
                    continue
                missing = [f for f in REQUIRED_PICK_FIELDS if p.get(f) in (None, "")]
                if missing:
                    errs.append(f"tracks.{tk}.picks[{i}]({p.get('name') or '?'}) 필수 필드 누락: {','.join(missing)}")
                code = str(p.get("code") or "")
                if not re.fullmatch(r"\d{6}", code):
                    errs.append(f"tracks.{tk}.picks[{i}] 코드 오류: {code!r}")
                elif code in seen_codes:
                    errs.append(f"tracks.{tk}.picks 코드 중복: {code}")
                seen_codes.add(code)
                rank = p.get("rank")
                if rank in seen_ranks:
                    errs.append(f"tracks.{tk}.picks 순위 중복: {rank}")
                seen_ranks.add(rank)
                for f in ("close", "target", "stop", "atr"):
                    v = p.get(f)
                    if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                        errs.append(f"tracks.{tk}.picks[{i}].{f} 값 오류: {v!r}")
                cl, tg, st = p.get("close"), p.get("target"), p.get("stop")
                if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (cl, tg, st)):
                    if not (st < cl < tg):
                        errs.append(f"tracks.{tk}.picks[{i}]({p.get('name')}) 가격 순서 오류(stop<close<target)")
    if total_picks == 0:
        errs.append("전체 추천 종목이 0개입니다")

    intr = data.get("intraday")
    if isinstance(intr, dict):
        rows = intr.get("rows")
        if rows is not None and not isinstance(rows, list):
            errs.append("intraday.rows 배열 아님")
        if isinstance(rows, list):
            seen_it = set()
            for i, r in enumerate(rows):
                if not isinstance(r, dict):
                    errs.append(f"intraday.rows[{i}] 객체 아님")
                    continue
                code = str(r.get("code") or "")
                if not re.fullmatch(r"\d{6}", code):
                    errs.append(f"intraday.rows[{i}] 코드 오류: {code!r}")
                if _price_num(r.get("price")) is None:
                    errs.append(f"intraday.rows[{i}] price 오류")
                key = (code, str(r.get("track") or ""))
                if key in seen_it:
                    errs.append(f"intraday.rows 중복: {key}")
                seen_it.add(key)
        asof = parse_kst(intr.get("asOf")) if intr.get("asOf") else None
        if intr.get("asOf") and asof is None:
            errs.append(f"intraday.asOf 시각 형식 오류: {intr.get('asOf')!r}")
        if asof and asof > now + timedelta(minutes=5):
            errs.append("intraday.asOf 가 미래 시각입니다")

    quotes = data.get("quotes")
    if not isinstance(quotes, dict) or not quotes:
        errs.append("quotes 없음 또는 비어 있음")
    else:
        for code, q in quotes.items():
            if not re.fullmatch(r"\d{6}", str(code)):
                errs.append(f"quotes 키 오류: {code!r}")
                continue
            if not isinstance(q, dict):
                errs.append(f"quotes[{code}] 객체 아님")
                continue
            if _price_num(q.get("price")) is None:
                errs.append(f"quotes[{code}] price 오류")
            qd = str(q.get("date") or "")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", qd) or parse_kst(qd) is None:
                errs.append(f"quotes[{code}] date 오류: {qd!r}")
            obs = parse_kst(q.get("observed_at"))
            if obs is None:
                errs.append(f"quotes[{code}] observed_at 없음/오류")
            elif obs > now + timedelta(minutes=5):
                errs.append(f"quotes[{code}] observed_at 미래 시각")
            src = q.get("source")
            if src not in ("intraday", "picks"):
                errs.append(f"quotes[{code}] source 오류: {src!r}")
            io = parse_kst(q.get("intraday_observed_at"))
            co = parse_kst(q.get("close_observed_at"))
            if io and co and src in ("intraday", "picks"):
                win = "picks" if co >= io else "intraday"
                if src != win:
                    errs.append(f"quotes[{code}] 대표 시세 불일치(관측 시각 기준 {win} 우선, source={src})")

    hist = data.get("history")
    if hist is not None:
        if not isinstance(hist, list):
            errs.append("history 배열 아님")
        else:
            dates = []
            for i, h in enumerate(hist):
                if not isinstance(h, dict):
                    errs.append(f"history[{i}] 객체 아님")
                    continue
                d = str(h.get("date") or "")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or parse_kst(d) is None:
                    errs.append(f"history[{i}].date 오류: {d!r}")
                dates.append(d)
            if len(set(dates)) != len(dates):
                errs.append("history 날짜 중복")
            if dates != sorted(dates):
                errs.append("history 날짜 정렬 안 됨")

    # 스냅샷 세트 일관성 — data 와 내장 manifest 의 snapshot_id·run_id 가 다르면 혼합본으로 거부
    mf = data.get("manifest")
    if isinstance(mf, dict) and data.get("snapshot_id"):
        if mf.get("snapshot_id") and mf.get("snapshot_id") != data.get("snapshot_id"):
            errs.append("data 와 manifest 의 snapshot_id 불일치")
        if mf.get("run_id") is not None and data.get("run_id") is not None \
                and int(mf.get("run_id")) != int(data.get("run_id")):
            errs.append("data 와 manifest 의 run_id 불일치")

    # 규칙 상태 기계(riskState) — 필드 형식·스냅샷 일치
    rs = data.get("riskState")
    if rs is not None:
        if not isinstance(rs, dict):
            errs.append("riskState 객체 아님")
        else:
            if rs.get("halt_state") not in ("normal", "stage1", "stage2"):
                errs.append(f"riskState.halt_state 오류: {rs.get('halt_state')!r}")
            for f in ("peak_equity", "global_peak", "halt_equity"):
                v = rs.get(f)
                if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0):
                    errs.append(f"riskState.{f} 값 오류: {v!r}")
            fp = rs.get("frac_pct")
            if fp is not None and (not isinstance(fp, (int, float)) or isinstance(fp, bool) or not (0 < fp <= 100)):
                errs.append(f"riskState.frac_pct 값 오류: {fp!r}")
            fm = rs.get("frac_mode")
            if fm is not None and fm not in (RISK_FRAC_FULL, RISK_FRAC_LOW):
                errs.append(f"riskState.frac_mode 오류: {fm!r}")
            trs = rs.get("transitions")
            if trs is not None and not isinstance(trs, list):
                errs.append("riskState.transitions 배열 아님")
            elif isinstance(trs, list) and len(trs) > 60:
                errs.append("riskState.transitions 개수 초과")
            if rs.get("snapshot_id") and data.get("snapshot_id") and rs.get("snapshot_id") != data.get("snapshot_id"):
                errs.append("riskState 와 data 의 snapshot_id 불일치")
    return errs


def check_snapshot_set(data_path):
    """data.js · data.json · manifest.json 세 파일의 snapshot_id·run_id 일치 여부(불일치 오류 목록)."""
    d = os.path.dirname(os.path.abspath(data_path))
    errs = []
    _, data_js = load_data(data_path)
    try:
        data_json = json.load(open(os.path.join(d, "data.json"), encoding="utf-8"))
    except Exception as e:
        data_json = None
        errs.append(f"data.json 읽기 실패: {type(e).__name__}")
    try:
        man = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))
    except Exception as e:
        man = None
        errs.append(f"manifest.json 읽기 실패: {type(e).__name__}")
    sets = {"data.js": (data_js.get("snapshot_id"), data_js.get("run_id")),
            "data.js#manifest": ((data_js.get("manifest") or {}).get("snapshot_id"),
                                (data_js.get("manifest") or {}).get("run_id"))}
    if data_json is not None:
        sets["data.json"] = (data_json.get("snapshot_id"), data_json.get("run_id"))
    if man is not None:
        sets["manifest.json"] = (man.get("snapshot_id"), man.get("run_id"))
    snaps = {k: v for k, v in sets.items() if v[0] or v[1]}
    if snaps:
        ids = {v[0] for v in snaps.values()}
        rids = {v[1] for v in snaps.values()}
        if len(ids) > 1:
            errs.append("snapshot_id 불일치: " + ", ".join(f"{k}={v[0]}" for k, v in snaps.items()))
        if len(rids) > 1:
            errs.append("run_id 불일치: " + ", ".join(f"{k}={v[1]}" for k, v in snaps.items()))
    return errs


# ------------------------------------------------------------------ history
def _md_label(date_str):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        return f"{d.month}/{d.day}({WEEK[d.weekday()]}) 종가 기준"
    except Exception:
        return f"{date_str} 종가 기준"


def snapshot_entry(data, date, label=None):
    """현재 tracks 의 TOP 5 를 history 항목으로 만듭니다."""
    entry = {"date": date, "label": label or _md_label(date), "status": "진행중", "asOf": date,
             "tracks": {}}
    for track in ("A", "B"):
        tr = (data.get("tracks") or {}).get(track) or {}
        picks = []
        for p in tr.get("picks") or []:
            if not isinstance(p, dict):
                continue
            picks.append({k: p.get(k) for k in SNAP_FIELDS if k in p})
        rule = dict(RULES[track])
        if isinstance(tr.get("rule"), dict):
            for k in ("target", "stop", "hold"):
                if isinstance(tr["rule"].get(k), (int, float)):
                    rule[k] = tr["rule"][k]
        entry["tracks"][track] = {"label": f"Track {track}", "rule": rule, "picks": picks}
    return entry


def history_keys(data):
    hist = data.get("history")
    return {h.get("date") for h in hist if isinstance(h, dict)} if isinstance(hist, list) else set()


def archive_previous(data, new_base):
    """기준일이 바뀌면 병합 전 화면의 추천을 history 에 남깁니다(같은 날짜는 보존)."""
    old_base = (data.get("meta") or {}).get("baseDate")
    if not old_base or not new_base or old_base == new_base:
        return None
    if old_base in history_keys(data):
        return None
    if not any(((data.get("tracks") or {}).get(t) or {}).get("picks") for t in ("A", "B")):
        return None
    label = (data.get("meta") or {}).get("baseDateLabel") or _md_label(old_base)
    entry = snapshot_entry(data, old_base, label)
    data.setdefault("history", []).append(entry)
    print(f"  · history 누적 {old_base} ({label}) — {(data.get('meta') or {}).get('baseDate')} 기준 추천")
    return entry


def ensure_current_snapshot(data):
    base = (data.get("meta") or {}).get("baseDate")
    if not base or base in history_keys(data):
        return
    if not any(((data.get("tracks") or {}).get(t) or {}).get("picks") for t in ("A", "B")):
        return
    label = (data.get("meta") or {}).get("baseDateLabel") or _md_label(base)
    data.setdefault("history", []).append(snapshot_entry(data, base, label))
    print(f"  · history 에 현재 기준일 스냅샷 추가 {base}")


def sort_history(data):
    hist = data.get("history")
    if isinstance(hist, list):
        data["history"] = sorted(hist, key=lambda h: str(h.get("date") or ""))


# ------------------------------------------------------------------ quotes
def rebuild_quotes_detail(data):
    """picks 종가와 intraday 현재가에서 종목별 최신 시세를 다시 만듭니다.

    날짜 문자열 비교가 아니라 종목별 관측 시각(observed_at)으로 최신 여부를 정합니다.
    장중 현재가(intraday_*)와 확정 종가(close_*)는 별도 필드로 함께 보존합니다.
    """
    quotes_in = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    quotes = {}
    for code, q in quotes_in.items():
        code = str(code).strip()
        if not re.fullmatch(r"\d{6}", code):
            continue
        e = _norm_quote(q)
        if e is None:
            continue
        _recompute_quote_rep(e)
        quotes[code] = e
    before = {c: json.dumps(q, ensure_ascii=False, sort_keys=True) for c, q in quotes.items()}

    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")[:10]
    close_obs = parse_kst(meta.get("closeObservedAt"))
    if close_obs is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        close_obs = parse_kst(base, "15:30")

    # 1) 장중 현재가 — 관측 시각이 기존 intraday_observed_at 보다 늦을 때만 반영
    intr = data.get("intraday") if isinstance(data.get("intraday"), dict) else {}
    idate = str(intr.get("date") or "")[:10]
    iobs = parse_kst(intr.get("asOf")) or parse_kst(intr.get("observedAt"))
    if iobs is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", idate):
        iobs = parse_kst(idate, "09:30")
    if iobs and not idate:
        idate = iobs.strftime("%Y-%m-%d")
    ilabel = str(intr.get("label") or f"{idate} 장중")
    iiso = iso_kst(iobs)
    stale_ignored = 0
    for row in intr.get("rows") or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        price = _price_num(row.get("price"))
        if not re.fullmatch(r"\d{6}", code) or price is None or iobs is None:
            continue
        e = quotes.get(code) or {}
        ex = parse_kst(e.get("intraday_observed_at"))
        if ex is not None and iobs <= ex:
            if iobs < ex:
                stale_ignored += 1        # 역순으로 늦게 도착한 오래된 응답 — 덮어쓰지 않음
            continue
        e["intraday_price"] = price
        e["intraday_observed_at"] = iiso
        e["intraday_date"] = idate
        e["intraday_label"] = ilabel
        _recompute_quote_rep(e)
        quotes[code] = e

    # 2) 확정 종가 — 기준일(baseDate) 종가. 관측 시각은 장 마감(15:30 KST)
    if close_obs is not None:
        label = str(meta.get("baseDateLabel") or _md_label(base)).replace("종가 기준", "").strip() or _md_label(base)
        close_label = f"{label} 장 마감 시세"
        ciso = iso_kst(close_obs)
        for track in ("A", "B"):
            for pick in (((data.get("tracks") or {}).get(track) or {}).get("picks") or []):
                if not isinstance(pick, dict):
                    continue
                code = str(pick.get("code") or "").strip()
                close = _price_num(pick.get("close"))
                if not re.fullmatch(r"\d{6}", code) or close is None:
                    continue
                e = quotes.get(code) or {}
                ex = parse_kst(e.get("close_observed_at"))
                if ex is not None and close_obs <= ex:
                    continue
                e["close_price"] = close
                e["close_observed_at"] = ciso
                e["close_date"] = base
                e["close_label"] = close_label
                _recompute_quote_rep(e)
                quotes[code] = e

    for e in quotes.values():
        _recompute_quote_rep(e)

    after = {c: json.dumps(q, ensure_ascii=False, sort_keys=True) for c, q in quotes.items()}
    changed_codes = sorted(c for c in quotes if before.get(c) != after.get(c))
    data["quotes"] = quotes
    return {"changed": len(changed_codes), "changed_codes": changed_codes,
            "stale_ignored": stale_ignored, "codes": len(quotes)}


def rebuild_quotes(data):
    """호환용: quotes 갱신 건수(int)를 돌려줍니다."""
    return rebuild_quotes_detail(data)["changed"]


# ------------------------------------------------------------------ manifest · 원자적 공개
def _manifest_session(data):
    """실제 데이터 관측 시각 기준 세션(close/gap/intraday)을 고른다."""
    meta = data.get("meta") or {}
    cands = []
    base = str(meta.get("baseDate") or "")
    close_obs = parse_kst(meta.get("closeObservedAt"))
    if close_obs is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        close_obs = parse_kst(base, "15:30")
    if close_obs:
        cands.append((close_obs, 2, "close", "종가 확정"))
    mo = data.get("morning") or {}
    g = parse_kst(mo.get("lastRun"))
    if g is None and mo.get("status") == "done":
        g = parse_kst(base, "08:52")
    if g:
        cands.append((g, 1, "gap", "아침 갭"))
    it = data.get("intraday") or {}
    i = parse_kst(it.get("asOf")) or parse_kst(it.get("observedAt"))
    if i:
        cands.append((i, 0, "intraday", "장중 점검"))
    if not cands:
        return "close", None, "종가 확정"
    dt, _, key, lab = max(cands, key=lambda c: (c[0], c[1]))
    return key, iso_kst(dt), lab


def _latest_observation(data):
    times = []
    meta = data.get("meta") or {}
    base = str(meta.get("baseDate") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base):
        t = parse_kst(base, "15:30")
        if t:
            times.append(t)
    mo = data.get("morning") or {}
    t = parse_kst(mo.get("lastRun"))
    if t:
        times.append(t)
    it = data.get("intraday") or {}
    t = parse_kst(it.get("asOf")) or parse_kst(it.get("observedAt"))
    if t:
        times.append(t)
    for q in (data.get("quotes") or {}).values():
        if isinstance(q, dict):
            t = parse_kst(q.get("observed_at"))
            if t:
                times.append(t)
    return max(times) if times else None


def _weekdays_after(d0, d1):
    n = 0
    d = d0 + timedelta(days=1)
    while d <= d1:
        if d.weekday() < 5:
            n += 1
        d += timedelta(days=1)
    return n


# ------------------------------------------------------------------ 규칙 상태 기계(riskState)
def _add_business_days(date_str, n):
    """YYYY-MM-DD 에서 평일(월~금) 기준 n영업일 뒤 날짜. 해석 실패 시 None."""
    try:
        d = datetime.strptime(str(date_str), "%Y-%m-%d").date()
    except Exception:
        return None
    added = 0
    while added < int(n):
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d.isoformat()


def default_risk_state(now=None, snapshot_id=None):
    now = now or datetime.now(KST)
    return {
        "schemaVersion": RISK_STATE_SCHEMA,
        "model": RISK_MODEL,
        "appliesTo": "Track B 주력 후보 (페이퍼 규칙 상태 · 자동 주문 없음)",
        "rules": dict(RISK_RULES),
        "peak_equity": None,      # 운영 고점 — 1단계(-10%) 기준 · 1단계 재개 시 현재 자산으로 리셋
        "global_peak": None,      # 전역 고점 — 2단계(-18%) 최종 차단선 · 리셋 없음
        "halt_state": "normal",   # normal | stage1 | stage2
        "halt_since": None,
        "halt_equity": None,
        "resume_eligible_after": None,
        "peak_reset_count": 0,
        "last_peak_reset_at": None,
        "frac_mode": RISK_RULES["fracStartMode"],
        "frac_pct": float(RISK_RULES["fracStartPct"]),
        "segment_trades": 0,
        "segment_pf": None,
        "segment_pos_sum": 0.0,
        "segment_neg_sum": 0.0,
        "segment_started_at": None,
        "last_switch_at": None,
        "snapshot_id": snapshot_id,
        "initialized_at": iso_kst(now),
        "last_evaluated_at": iso_kst(now),
        "last_evaluation_date": None,
        "evaluated_trades": 0,
        "resume_guard": {"blocked": False, "reason": None, "required_date": None,
                          "latest_observation_at": None, "checked_at": None},
        "transitions": [],
    }


def risk_state_freshness(data, required_date):
    """낡은 시세 감지 — 최신 관측(observed_at) 날짜가 required_date 보다 이전이면 stale."""
    obs = _latest_observation(data)
    if obs is None:
        return {"fresh": False, "reason": "no_observation",
                "latestObservationAt": None, "latestObservationDate": None,
                "requiredDate": required_date}
    od = obs.date().isoformat()
    fresh = True
    reason = None
    if required_date and od < str(required_date):
        fresh = False
        reason = "stale_quotes"
    return {"fresh": fresh, "reason": reason, "latestObservationAt": iso_kst(obs),
            "latestObservationDate": od, "requiredDate": required_date}


def evaluate_risk_state(data, incoming=None, now=None, snapshot_id=None):
    """규칙 상태 기계 전이 · 전이 감사 로그를 계산해 data['riskState'] 에 기록한다.

    incoming(payload.riskState)은 선택이며 없으면 심박(heartbeat) 감사만 한다.
      · asOf        : 평가 기준일 YYYY-MM-DD (없으면 최신 관측일)
      · equity      : 규칙 포트폴리오 평가 자산(지수, 시작 100)
      · closedTrades: [{retPct: ...}] 새로 완료된 거래 수익률(%)
      · manualResume: 2단계(전역 고점 -18%)에서 주간 총평가가 수동 재개를 결정할 때
    전이 규칙(시뮬레이션 work/bt/sim_portfolio.py v2 + 2026-12-20 본안 비중 20% 정상 시작):
      · 정상 → 1단계: 운영 고점 대비 dd ≤ -10% (신규 진입 중단, 5영업일 뒤 재개 가능)
      · 정상/1단계 → 2단계: 전역 고점 대비 dd ≤ -18% (보유 전량 청산 · 수동 재개)
      · 1단계 재개: 5영업일 경과 + **최신 관측이 asOf 이상으로 신선할 때만** 운영 고점을 현재 자산으로 리셋
        (낡은 시세면 재개·고점 리셋을 차단하고 resume_blocked 기록)
      · 비중: 20% 정상 비중(full)으로 시작 → 완료 20건 이상 & PF < 0.90이면 10%(low) 축소
        / 이후 PF ≥ 1.10이면 20%(full) 복귀 · 모드 전환 뒤 10거래일 유지 · 중단 재개 시 20%·표본 리셋
    """
    now = now or datetime.now(KST)
    defaults = default_risk_state(now, snapshot_id)
    cur = data.get("riskState")
    rs = deepcopy(defaults)
    legacy_model = isinstance(cur, dict) and cur.get("model") != RISK_MODEL
    if isinstance(cur, dict):
        for k, v in cur.items():
            rs[k] = deepcopy(v)
    for k, v in defaults.items():
        if k not in rs:
            rs[k] = deepcopy(v)
    if legacy_model and rs.get("peak_equity") is None and not (rs.get("transitions") or []):
        # 구버전 기본 상태(10% 시작 · low) → 본안 기본 상태(20% 정상 시작 · full)로 이전
        rs = deepcopy(defaults)
    rs["model"] = RISK_MODEL
    if rs.get("frac_mode") == "high":
        rs["frac_mode"] = RISK_FRAC_FULL
    if rs.get("frac_mode") not in (RISK_FRAC_FULL, RISK_FRAC_LOW):
        rs["frac_mode"] = RISK_RULES["fracStartMode"]
        rs["frac_pct"] = float(RISK_RULES["fracStartPct"])
    rs["rules"] = dict(RISK_RULES)
    rs["snapshot_id"] = snapshot_id or rs.get("snapshot_id")
    rs["transitions"] = list(rs.get("transitions") or [])[-MAX_RISK_TRANSITIONS:]
    inc = incoming if isinstance(incoming, dict) else {}
    obs = _latest_observation(data)
    obs_iso = iso_kst(obs) if obs else None

    as_of = str(inc.get("asOf") or inc.get("date") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        as_of = obs.date().isoformat() if obs else None

    def emit(etype, **kw):
        ev = {"at": iso_kst(now), "snapshot_id": rs.get("snapshot_id"), "type": etype, "asOf": as_of}
        ev.update(kw)
        rs["transitions"].append(ev)

    guard_blocked, guard_reason, guard_required = False, None, None

    # --- (A) 단계 비중 히스테리시스 — 완료 거래 표본 기준
    trades = inc.get("closedTrades")
    if isinstance(trades, list) and trades:
        add_pos = add_neg = 0.0
        n_new = 0
        for tr in trades:
            if not isinstance(tr, dict):
                continue
            try:
                ret = float(tr.get("retPct"))
            except (TypeError, ValueError):
                continue
            n_new += 1
            if ret > 0:
                add_pos += ret
            elif ret < 0:
                add_neg += -ret
        if n_new:
            rs["segment_trades"] = int(rs.get("segment_trades") or 0) + n_new
            pos = float(rs.get("segment_pos_sum") or 0.0) + add_pos
            neg = float(rs.get("segment_neg_sum") or 0.0) + add_neg
            rs["segment_pos_sum"], rs["segment_neg_sum"] = round(pos, 4), round(neg, 4)
            pf = (pos / neg) if neg > 0 else (None if pos <= 0 else float("inf"))
            rs["segment_pf"] = (round(pf, 3) if (pf is not None and pf != float("inf")) else None)
            rs["evaluated_trades"] = int(rs.get("evaluated_trades") or 0) + n_new
            if not rs.get("segment_started_at"):
                rs["segment_started_at"] = as_of
            dwell_ok = True
            if rs.get("last_switch_at") and as_of:
                try:
                    d0 = datetime.strptime(str(rs["last_switch_at"]), "%Y-%m-%d").date()
                    d1 = datetime.strptime(str(as_of), "%Y-%m-%d").date()
                    dwell_ok = _weekdays_after(d0, d1) >= int(RISK_RULES["dwellDays"])
                except Exception:
                    dwell_ok = True
            if (rs["segment_trades"] >= int(RISK_RULES["minTrades"]) and dwell_ok and pf is not None):
                mode = rs.get("frac_mode") or RISK_RULES["fracStartMode"]
                if mode == RISK_FRAC_LOW and pf >= float(RISK_RULES["expandPf"]):
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracHighPct"])
                    rs["last_switch_at"] = as_of
                    emit("frac_expand", fromPct=float(RISK_RULES["fracLowPct"]), toPct=float(RISK_RULES["fracHighPct"]),
                         trades=rs["segment_trades"], pf=(round(pf, 3) if pf != float("inf") else None),
                         note="구간 PF ≥ 1.10 — 10%에서 20% 정상 비중으로 복귀")
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                elif mode == RISK_FRAC_FULL and pf < float(RISK_RULES["shrinkPf"]):
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_LOW, float(RISK_RULES["fracLowPct"])
                    rs["last_switch_at"] = as_of
                    emit("frac_shrink", fromPct=float(RISK_RULES["fracHighPct"]), toPct=float(RISK_RULES["fracLowPct"]),
                         trades=rs["segment_trades"], pf=round(pf, 3),
                         note="구간 PF < 0.90 — 20%에서 10%로 축소")
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of

    # --- (B) 자산 고점 · 중단 상태 전이 (고점 2개 분리)
    eq_in = inc.get("equity")
    has_eq = isinstance(eq_in, (int, float)) and not isinstance(eq_in, bool) and eq_in > 0
    if has_eq:
        eq = float(eq_in)
        if rs.get("peak_equity") is None:
            rs["peak_equity"] = round(eq, 4)
            rs["global_peak"] = round(eq, 4)
            emit("state_init", equity=round(eq, 4), note="운영·전역 고점을 현재 자산으로 초기화")
        else:
            rs["peak_equity"] = round(max(float(rs["peak_equity"]), eq), 4)
            rs["global_peak"] = round(max(float(rs.get("global_peak") or rs["peak_equity"]), eq), 4)
        dd_op = eq / float(rs["peak_equity"]) - 1.0
        dd_g = eq / float(rs["global_peak"]) - 1.0
        state = rs.get("halt_state") or "normal"

        def _to_stage1():
            due = _add_business_days(as_of, RISK_RULES["resumeCooldownDays"])
            rs["halt_state"] = "stage1"
            rs["halt_since"] = as_of
            rs["halt_equity"] = round(eq, 4)
            rs["resume_eligible_after"] = due
            emit("stage1_trigger", ddOperationalPct=round(dd_op * 100, 2), ddGlobalPct=round(dd_g * 100, 2),
                 equity=round(eq, 4), peak_equity=rs["peak_equity"], global_peak=rs["global_peak"],
                 resume_eligible_after=due,
                 note="운영 고점 대비 -10% — 신규 진입 중단, 기존 보유는 규칙대로 청산")

        def _to_stage2():
            rs["halt_state"] = "stage2"
            rs["halt_since"] = as_of
            rs["halt_equity"] = round(eq, 4)
            rs["resume_eligible_after"] = None
            emit("stage2_trigger", ddOperationalPct=round(dd_op * 100, 2), ddGlobalPct=round(dd_g * 100, 2),
                 equity=round(eq, 4), peak_equity=rs["peak_equity"], global_peak=rs["global_peak"],
                 note="전역 고점 대비 -18% — 전량 청산·중단, 주간 총평가에서 재개 결정")

        if state == "normal":
            if dd_g <= -0.18:
                _to_stage2()
            elif dd_op <= -0.10:
                _to_stage1()
        elif state == "stage1":
            if dd_g <= -0.18:
                _to_stage2()
            elif as_of and rs.get("resume_eligible_after") and as_of >= str(rs["resume_eligible_after"]):
                fr = risk_state_freshness(data, as_of)
                if fr["fresh"]:
                    before = float(rs["peak_equity"])
                    g_peak = float(rs.get("global_peak") or eq)
                    rs["peak_equity"] = round(eq, 4)          # 운영 고점 리셋(본안)
                    rs["global_peak"] = round(max(g_peak, eq), 4)  # 전역 고점은 리셋 없음
                    rs["peak_reset_count"] = int(rs.get("peak_reset_count") or 0) + 1
                    rs["last_peak_reset_at"] = as_of
                    rs["halt_state"] = "normal"
                    rs["halt_since"] = None
                    rs["halt_equity"] = None
                    rs["resume_eligible_after"] = None
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracStartPct"])
                    rs["last_switch_at"] = as_of
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                    emit("stage1_resume", equity=round(eq, 4), peak_equity_before=round(before, 4),
                         peak_equity_after=rs["peak_equity"], global_peak=rs["global_peak"],
                         peak_reset_count=rs["peak_reset_count"], fracResetTo=float(RISK_RULES["fracStartPct"]),
                         latest_observation_at=fr["latestObservationAt"],
                         note="5영업일 경과 + 신선한 시세 확인 — 운영 고점 리셋·20% 재개")
                else:
                    guard_blocked, guard_reason, guard_required = True, fr["reason"], as_of
                    emit("resume_blocked", reason=fr["reason"], required_as_of=as_of,
                         latest_observation_at=fr["latestObservationAt"],
                         note="낡은 시세로는 자동 재개·운영 고점 리셋을 하지 않음")
        elif state == "stage2":
            if inc.get("manualResume"):
                fr = risk_state_freshness(data, as_of)
                if fr["fresh"]:
                    before = float(rs["peak_equity"])
                    g_peak = float(rs.get("global_peak") or eq)
                    rs["peak_equity"] = round(eq, 4)
                    rs["global_peak"] = round(max(g_peak, eq), 4)
                    rs["peak_reset_count"] = int(rs.get("peak_reset_count") or 0) + 1
                    rs["last_peak_reset_at"] = as_of
                    rs["halt_state"] = "normal"
                    rs["halt_since"] = None
                    rs["halt_equity"] = None
                    rs["resume_eligible_after"] = None
                    rs["frac_mode"], rs["frac_pct"] = RISK_FRAC_FULL, float(RISK_RULES["fracStartPct"])
                    rs["last_switch_at"] = as_of
                    rs["segment_trades"], rs["segment_pf"] = 0, None
                    rs["segment_pos_sum"], rs["segment_neg_sum"] = 0.0, 0.0
                    rs["segment_started_at"] = as_of
                    emit("stage2_manual_resume", equity=round(eq, 4), peak_equity_before=round(before, 4),
                         peak_equity_after=rs["peak_equity"], global_peak=rs["global_peak"],
                         fracResetTo=float(RISK_RULES["fracStartPct"]),
                         latest_observation_at=fr["latestObservationAt"],
                         note="주간 총평가 수동 재개 + 신선한 시세 확인 — 운영 고점 리셋·20% 재개")
                else:
                    guard_blocked, guard_reason, guard_required = True, fr["reason"], as_of
                    emit("resume_blocked", reason=fr["reason"], required_as_of=as_of,
                         latest_observation_at=fr["latestObservationAt"],
                         note="낡은 시세로는 수동 재개도 반영하지 않음")

    rs["transitions"] = rs["transitions"][-MAX_RISK_TRANSITIONS:]
    rs["resume_guard"] = {
        "blocked": bool(guard_blocked), "reason": guard_reason, "required_date": guard_required,
        "latest_observation_at": obs_iso,
        "latest_observation_date": (obs.date().isoformat() if obs else None),
        "checked_at": iso_kst(now),
    }
    rs["last_evaluated_at"] = iso_kst(now)
    rs["last_evaluation_date"] = as_of
    data["riskState"] = rs
    return {"halt_state": rs.get("halt_state"), "peak_equity": rs.get("peak_equity"),
            "global_peak": rs.get("global_peak"), "frac_pct": rs.get("frac_pct"),
            "frac_mode": rs.get("frac_mode"), "resume_blocked": bool(guard_blocked),
            "transitions": len(rs["transitions"]), "snapshot_id": rs.get("snapshot_id")}


def build_coverage(data):
    """전체 커버리지(추천 종목 기준) — 부분 실패해도 무엇이 빠졌는지 한눈에 보이게."""
    picks = []
    for tk in ("A", "B"):
        for p in (((data.get("tracks") or {}).get(tk) or {}).get("picks") or []):
            if isinstance(p, dict):
                picks.append((tk, p))
    quotes = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    total = len(picks)
    chart_ok = sum(1 for _, p in picks if isinstance(p.get("chart"), list) and len(p["chart"]) > 0)
    quote_ok = 0
    missing_quotes = []
    for tk, p in picks:
        code = str(p.get("code") or "")
        q = quotes.get(code) if isinstance(quotes.get(code), dict) else {}
        if _price_num(q.get("price")) is not None:
            quote_ok += 1
        else:
            missing_quotes.append({"code": code, "name": p.get("name") or code, "track": tk,
                                   "stage": "quotes", "error": "시세 누락 — 종목 유지·직전 값 보존(0원 처리 안 함)"})
    v4_ok = sum(1 for _, p in picks if isinstance(p.get("pullbackEntry"), dict)
                and isinstance(p.get("secondTakeProfit"), dict))
    fin_ok = sum(1 for _, p in picks if p.get("profitStatus") and p.get("profitStatus") != "미확인")
    win_ok = sum(1 for _, p in picks if isinstance(p.get("winRate1y"), dict)
                 and p["winRate1y"].get("status") == "ok")
    pct = lambda n: round(100.0 * n / total, 1) if total else 0.0  # noqa: E731
    overall = round(100.0 * (chart_ok + quote_ok + v4_ok) / (3 * total), 1) if total else 0.0
    cov = {
        "total": total,
        "overall": overall,
        "charts": {"ok": chart_ok, "missing": total - chart_ok, "pct": pct(chart_ok)},
        "quotes": {"ok": quote_ok, "missing": total - quote_ok, "pct": pct(quote_ok)},
        "v4": {"ok": v4_ok, "missing": total - v4_ok, "pct": pct(v4_ok)},
        "fin": {"ok": fin_ok, "pct": pct(fin_ok)},
        "winRate": {"ok": win_ok, "pct": pct(win_ok)},
        "missingQuotes": missing_quotes,
    }
    return cov


def build_manifest(data, now=None, warnings=None, components=None, run_id=None, snapshot_id=None,
                   coverage=None, symbol_errors=None):
    now = now or datetime.now(KST)
    warnings = list(warnings or [])
    session, session_asof, session_label = _manifest_session(data)
    obs = _latest_observation(data)
    bdays = _weekdays_after(obs.date(), now.date()) if obs else 999
    stale = bdays >= STALE_BUSINESS_DAYS
    meta = data.get("meta") or {}
    status = "stale" if stale else ("partial" if warnings else "ok")
    m = {
        "schemaVersion": SNAP_SCHEMA_VERSION,
        "run_id": run_id if run_id is not None else data.get("run_id"),
        "snapshot_id": snapshot_id or data.get("snapshot_id"),
        "generatedAt": iso_kst(now),
        "publisher": "tools/update_data.py",
        "tradeDate": meta.get("baseDate"),
        "baseDateLabel": meta.get("baseDateLabel"),
        "session": session,
        "sessionLabel": session_label,
        "sessionAsOf": session_asof,
        "updatedAt": meta.get("updatedAt"),
        "status": status,
        "partial": bool(warnings),
        "stale": stale,
        "staleBusinessDays": bdays,
        "staleThresholdBusinessDays": STALE_BUSINESS_DAYS,
        "latestObservationAt": iso_kst(obs) if obs else None,
        "warnings": warnings,
        "coverage": coverage if coverage is not None else build_coverage(data),
        "symbolErrors": list(symbol_errors or []),
        "components": components or {},
        "validation": {"ok": True, "errors": []},
    }
    rs = data.get("riskState")
    if isinstance(rs, dict):
        m["riskState"] = {
            "halt_state": rs.get("halt_state"),
            "peak_equity": rs.get("peak_equity"),
            "global_peak": rs.get("global_peak"),
            "frac_pct": rs.get("frac_pct"),
            "frac_mode": rs.get("frac_mode"),
            "resume_blocked": bool((rs.get("resume_guard") or {}).get("blocked")),
            "transitions": len(rs.get("transitions") or []),
            "snapshot_id": rs.get("snapshot_id"),
        }
    return m


def load_pwa_manifest(path):
    pwa = {}
    try:
        with open(path, encoding="utf-8") as f:
            cur = json.load(f)
        if isinstance(cur, dict):
            pwa = {k: cur[k] for k in PWA_KEYS if k in cur}
    except Exception:
        pwa = {}
    if not pwa:
        pwa = dict(DEFAULT_PWA)
    else:
        for k, v in DEFAULT_PWA.items():
            pwa.setdefault(k, v)
    return pwa


def _atomic_tmp(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{os.path.basename(path)}.tmp-{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    return tmp


def publish_snapshot(data, data_path, header, manifest, now=None):
    """검증 통과 시에만 data.js·data.json·manifest.json 을 임시파일→원자적 교체로 공개.

    잠금 안에서 직전 공개본의 run_id 를 확인해 더 최신 run 이 이미 공개됐으면 StaleRunError 로 거부한다.
    교체 도중 예외가 나면 이미 바꾼 파일을 백업 내용으로 되돌려 직전 정상본을 유지한다.
    """
    now = now or datetime.now(KST)
    dirn = os.path.dirname(os.path.abspath(data_path))
    data_json_path = os.path.join(dirn, "data.json")
    manifest_path = os.path.join(dirn, "manifest.json")

    with snapshot_lock(data_path):
        manifest = dict(manifest)
        if manifest.get("run_id") is None or not manifest.get("snapshot_id"):
            rid, sid = _allocate_run_unlocked(data_path, now=now)
            manifest["run_id"] = manifest.get("run_id") if manifest.get("run_id") is not None else rid
            manifest["snapshot_id"] = manifest.get("snapshot_id") or sid
        try:
            run_id = int(manifest["run_id"])
        except (TypeError, ValueError):
            raise SnapshotError(f"run_id 형식 오류: {manifest.get('run_id')!r}")
        snap_id = str(manifest["snapshot_id"])

        pub_id, pub_snap = _read_published_ids(dirn)
        if pub_id and run_id < pub_id:
            raise StaleRunError(f"더 최신 스냅샷(run_id {pub_id})이 이미 공개됨 — 늦게 끝난 run {run_id} 결과는 버림")
        if run_id == pub_id and pub_snap and pub_snap != snap_id:
            raise StaleRunError(f"같은 run_id {run_id} 의 다른 스냅샷이 이미 공개됨 — 덮어쓰지 않음")

        data["snapshot_id"] = snap_id
        data["run_id"] = run_id
        data["manifest"] = manifest
        if isinstance(data.get("riskState"), dict):
            data["riskState"]["snapshot_id"] = snap_id

        errs = validate_snapshot(data, now=now)
        if errs:
            raise SnapshotError("; ".join(errs[:8]) + (f" …외 {len(errs) - 8}건" if len(errs) > 8 else ""))
        js_text = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
        json_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        pwa = load_pwa_manifest(manifest_path)
        manifest_doc = dict(pwa)
        manifest_doc.update({k: v for k, v in manifest.items() if k not in PWA_KEYS})
        manifest_text = json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n"

        # 쓰기 전에 생성 텍스트를 다시 파싱해 검증(임시 스냅샷 검증)
        try:
            reparsed = json.loads(json_text)
            json.loads(manifest_text)
        except Exception as e:
            raise SnapshotError(f"생성 JSON 파싱 실패: {type(e).__name__}: {e}")
        errs2 = validate_snapshot(reparsed, now=now)
        if errs2:
            raise SnapshotError("재파싱 검증 실패: " + "; ".join(errs2[:5]))
        if (reparsed.get("snapshot_id") != snap_id
                or json.loads(manifest_text).get("snapshot_id") != snap_id):
            raise SnapshotError("재파싱 snapshot_id 불일치")

        # 직전 정상본 백업(교체 도중 중단되면 되돌린다)
        targets = [data_json_path, manifest_path, data_path]
        backups = {}
        for p in targets:
            try:
                with open(p, "rb") as f:
                    backups[p] = f.read()
            except OSError:
                backups[p] = None
        tmps = []
        replaced = []
        try:
            t_js = _atomic_tmp(data_path, js_text)
            tmps.append(t_js)
            t_json = _atomic_tmp(data_json_path, json_text)
            tmps.append(t_json)
            t_man = _atomic_tmp(manifest_path, manifest_text)
            tmps.append(t_man)
            for t in tmps:
                if os.path.getsize(t) <= 0:
                    raise SnapshotError("임시 파일이 비었습니다")
            # 원자적 교체 — data.json·manifest.json 먼저, 화면이 읽는 data.js 마지막(커밋 지점)
            os.replace(t_json, data_json_path)
            tmps.remove(t_json)
            replaced.append(data_json_path)
            os.replace(t_man, manifest_path)
            tmps.remove(t_man)
            replaced.append(manifest_path)
            os.replace(t_js, data_path)
            tmps.remove(t_js)
            replaced.append(data_path)
        except Exception as e:
            # 교체 도중 중단 — 이미 바꾼 파일을 직전 정상본으로 복원
            for p in reversed(replaced):
                old = backups.get(p)
                try:
                    if old is None:
                        if os.path.exists(p):
                            os.remove(p)
                    else:
                        bt = _atomic_tmp(p, old.decode("utf-8"))
                        os.replace(bt, p)
                except Exception:
                    pass
            if isinstance(e, SnapshotError):
                raise
            raise SnapshotError(f"교체 중단 — 직전 정상본 복원: {type(e).__name__}: {e}")
        finally:
            for t in tmps:
                try:
                    os.remove(t)
                except OSError:
                    pass
    return data_json_path, manifest_path


# ------------------------------------------------------------------ 배포
def bust_cache(html_path):
    if not os.path.exists(html_path):
        return
    with open(html_path, encoding="utf-8") as f:
        html = f.read()
    for fn in ("style.css", "data.js", "app.js"):
        p = os.path.join(os.path.dirname(html_path), fn)
        if not os.path.exists(p):
            continue
        h = hashlib.md5(open(p, "rb").read()).hexdigest()[:8]
        html = re.sub(rf"{re.escape(fn)}\?v=[0-9a-fA-F]+", f"{fn}?v={h}", html)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)


def git(*args):
    return subprocess.run(["git", "-C", REPO] + list(args), text=True, capture_output=True, check=False)


def build_message(payload, data, base_changed=False):
    now = datetime.now(KST)
    na = len(((data.get("tracks") or {}).get("A") or {}).get("picks") or [])
    nb = len(((data.get("tracks") or {}).get("B") or {}).get("picks") or [])
    morning = payload.get("morning") if isinstance(payload.get("morning"), dict) else {}
    intr = payload.get("intraday") if isinstance(payload.get("intraday"), dict) else {}
    asof = str(intr.get("asOf") or "")
    tail = [f"A {na}·B {nb}종목"]
    repl = data.get("replacements")
    if base_changed and isinstance(repl, list) and repl:
        tail.append(f"교체 {len(repl)}건")

    if morning.get("statusLabel"):
        head = morning["statusLabel"]
    elif asof and not base_changed:
        head = f"{_md_label(asof[:10]).replace(' 종가 기준', '')} {asof[11:16]} 장중 점검"
    elif (data.get("meta") or {}).get("baseDateLabel"):
        head = data["meta"]["baseDateLabel"]
        if base_changed:
            tail.append("저녁 재분석")
    else:
        head = now.strftime("%m/%d %H:%M 갱신")
    return f"data: {head} — " + " · ".join(tail)


# ------------------------------------------------------------------ main
def main():
    args = [a for a in sys.argv[1:]]
    if not args or args[0].startswith("-"):
        print("usage: update_data.py payload.json [--no-push] [--no-charts] [--no-v4] [--data data.js]")
        return 2
    payload_path = args[0]
    no_push = "--no-push" in args
    no_charts = "--no-charts" in args
    no_v4 = "--no-v4" in args
    data_path = DATA
    if "--data" in args:
        i = args.index("--data")
        if i + 1 < len(args):
            data_path = os.path.abspath(args[i + 1])
    custom_data = os.path.abspath(data_path) != os.path.abspath(DATA)

    payload = load_payload(payload_path)
    try:
        validate(payload)
    except PayloadError as e:
        print(f"[중단] payload 형식 오류: {e}")
        return 2

    # 0) 이번 rebuild 의 run_id·snapshot_id 를 잠금 안에서 예약(병렬 실행에서도 고유·단조 증가)
    now_run = datetime.now(KST)
    try:
        run_id, snapshot_id = allocate_run(data_path, now=now_run)
    except SnapshotError as e:
        print(f"[중단] run_id 발급 실패 — 직전 정상본 유지: {e}")
        return 3
    print(f"  · run_id {run_id} · snapshot_id {snapshot_id}")

    header, data = load_data(data_path)
    old_base = (data.get("meta") or {}).get("baseDate")
    new_base = ((payload.get("meta") or {}).get("baseDate")) or old_base
    base_changed = bool(new_base and new_base != old_base)

    # 1) 기준일이 바뀌면 직전 추천을 history 에 남깁니다(병합 전 상태).
    archived = archive_previous(data, new_base)

    # 2) 병합
    deep_merge(data, payload)

    # payload 가 history 배열을 통째로 줬는데 직전 기준일 항목이 빠져 있으면 방금 남긴 스냅샷을 되살립니다.
    if archived and archived.get("date") not in history_keys(data):
        data.setdefault("history", []).append(archived)
        print(f"  · payload history 에 {archived.get('date')} 가 없어 누적 스냅샷을 유지합니다")

    now = datetime.now(KST)
    data.setdefault("meta", {})
    data["meta"]["updatedAt"] = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")
    data["meta"]["updatedLabel"] = now.strftime("%Y-%m-%d %H:%M 갱신")

    # 3) history 정리 — 현재 기준일 스냅샷 보장, 날짜순 정렬
    ensure_current_snapshot(data)
    sort_history(data)

    warnings = []
    components = {}
    symbol_errors = []

    # 4) 일봉 차트
    charts_comp = {"skipped": bool(no_charts), "changed": 0, "failed": 0}
    if not no_charts:
        try:
            import add_charts
            chart_errors = []
            changed, failed = add_charts.fill(data, write=True, errors=chart_errors)
            charts_comp.update(changed=changed, failed=failed)
            for ce in chart_errors:
                ce = dict(ce)
                ce["stage"] = "chart"
                symbol_errors.append(ce)
            if failed:
                warnings.append(f"차트 미해결 {failed}건 — 직전 차트 값 유지")
            if changed or failed:
                print(f"  · chart 보충 {changed}건" + (f" · 미해결 {failed}건" if failed else ""))
        except Exception as e:
            charts_comp["error"] = f"{type(e).__name__}: {e}"
            warnings.append(f"차트 보충 실패: {type(e).__name__} — 직전 차트 값 유지")
            print(f"  ! 차트 보충 실패(계속): {type(e).__name__}: {e}")
    components["charts"] = charts_comp

    # 5) v4 지표
    v4_comp = {"skipped": bool(no_v4), "ok": None}
    if not no_v4:
        try:
            import v4_metrics
            stats = v4_metrics.attach(data, base_date=new_base, verbose=True)
            v4_comp["ok"] = True
            for ve in stats.get("errors") or []:
                ve = dict(ve)
                ve["stage"] = "v4"
                symbol_errors.append(ve)
            if stats.get("errors"):
                warnings.append(f"v4 일부 종목 미계산 {len(stats['errors'])}건 — 직전 값 유지")
            b = stats.get("breadth") or {}
            if b:
                print(f"  · v4 재계산 — 재무 {stats.get('fin')} · 승률 {stats.get('win')} · "
                      f"시장폭 {b.get('label')} ({b.get('short')}/{b.get('mid')}/{b.get('long')})")
        except Exception as e:
            v4_comp["ok"] = False
            v4_comp["error"] = f"{type(e).__name__}: {e}"
            warnings.append(f"v4 지표 계산 실패: {type(e).__name__} — 직전 값 유지")
            print(f"  ! v4 계산 실패(계속, 직전 값 유지): {type(e).__name__}: {e}")
            traceback.print_exc(limit=2)
    components["v4"] = v4_comp

    # 6) quotes
    qd = rebuild_quotes_detail(data)
    components["quotes"] = {"changed": qd["changed"], "staleIgnored": qd["stale_ignored"],
                            "codes": qd["codes"]}
    if qd["changed"]:
        print(f"  · quotes 갱신 {qd['changed']}건")
    if qd["stale_ignored"]:
        print(f"  · 오래된 관측 시각 응답 {qd['stale_ignored']}건 무시(최신값 보호)")

    components["snapshot"] = {
        "picksA": len(((data.get("tracks") or {}).get("A") or {}).get("picks") or []),
        "picksB": len(((data.get("tracks") or {}).get("B") or {}).get("picks") or []),
        "quotes": len(data.get("quotes") or {}),
        "history": len(data.get("history") or []),
    }

    # 6b) 커버리지(전체 기준) 와 종목별 오류를 분리 기록 — 누락은 0원·종목 삭제로 바꾸지 않는다
    coverage = build_coverage(data)
    for mq in coverage.get("missingQuotes") or []:
        symbol_errors.append(mq)
    if coverage.get("missingQuotes"):
        warnings.append(f"시세 누락 {len(coverage['missingQuotes'])}종목 — 종목 유지·직전 값 보존(0원 처리 안 함)")
    components["coverage"] = {"overall": coverage.get("overall"), "total": coverage.get("total")}

    # 6c) 규칙 상태 기계 · 전이 감사 — 고점 2개 분리 · 단계 비중 · 낡은 시세 재개 차단
    try:
        rs_in = payload.get("riskState") if isinstance(payload.get("riskState"), dict) else None
        components["riskState"] = evaluate_risk_state(data, rs_in, now=now, snapshot_id=snapshot_id)
        if components["riskState"].get("resume_blocked"):
            warnings.append("낡은 시세 — 규칙 상태 자동 재개·운영 고점 리셋 차단됨")
    except Exception as e:
        warnings.append(f"riskState 평가 실패: {type(e).__name__} — 직전 상태 유지")
        print(f"  ! riskState 평가 실패(계속): {type(e).__name__}: {e}")
        traceback.print_exc(limit=2)

    # 7) manifest + 검증 + 원자적 공개
    manifest = build_manifest(data, now=now, warnings=warnings, components=components,
                              run_id=run_id, snapshot_id=snapshot_id,
                              coverage=coverage, symbol_errors=symbol_errors)
    try:
        publish_snapshot(data, data_path, header, manifest, now=now)
    except StaleRunError as e:
        print(f"[중단] 이전 run 결과 버림 — 직전 정상본 유지: {e}")
        return 4
    except SnapshotError as e:
        print(f"[중단] 스냅샷 검증 실패 — 직전 정상본 유지: {e}")
        return 3
    print(f"  · {data_path} 기록 (baseDate {data.get('meta', {}).get('baseDate')} · run_id {run_id} · snapshot_id {snapshot_id})")
    print(f"  · manifest v{manifest['schemaVersion']} · 세션 {manifest['session']} · "
          f"상태 {manifest['status']} · 커버리지 {coverage.get('overall')}%"
          + (f" · 경고 {len(manifest['warnings'])}건" if manifest["warnings"] else "")
          + (f" · 종목 오류 {len(symbol_errors)}건" if symbol_errors else ""))

    if not custom_data:
        bust_cache(os.path.join(REPO, "index.html"))
        body = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
        for m in MIRRORS:
            if os.path.isdir(os.path.dirname(m)):
                tmp = _atomic_tmp(m, body)
                os.replace(tmp, m)
                print(f"  · 미니앱 동기화 {os.path.relpath(m, WS)}")
        # data.json · manifest.json 도 같은 미니앱 폴더에 동기화(스냅샷 본체와 같은 내용)
        try:
            dj_txt = open(os.path.join(REPO, "data.json"), encoding="utf-8").read()
            mf_txt = open(os.path.join(REPO, "manifest.json"), encoding="utf-8").read()
            for base in {os.path.dirname(m) for m in MIRRORS}:
                if os.path.isdir(base):
                    for nm, txt in (("data.json", dj_txt), ("manifest.json", mf_txt)):
                        p = os.path.join(base, nm)
                        tmp = _atomic_tmp(p, txt)
                        os.replace(tmp, p)
                    print(f"  · 미니앱 동기화 {os.path.relpath(base, WS)}/data.json · manifest.json")
        except Exception as e:
            print(f"  ! 미니앱 data.json·manifest.json 동기화 실패: {type(e).__name__}: {e}")

    if no_push or custom_data:
        print("--no-push: 커밋/푸시 생략")
        return 0

    msg = build_message(payload, data, base_changed)
    r = git("add", "-A")
    if r.returncode:
        print("git add 실패:", r.stderr.strip()[:400])
        return 1
    r = git("-c", "user.name=jeonjongyeup-alt", "-c", "user.email=jeonjongyeup@gmail.com",
            "commit", "-m", msg)
    if r.returncode:
        print("git commit:", (r.stdout or r.stderr).strip()[:400])
    else:
        print(f"  · commit {msg}")
    r = git("push", "origin", "main")
    if r.returncode:
        print("PUSH FAILED:", (r.stderr or r.stdout).strip()[:600])
        return 1
    print("PUSH OK:", (r.stderr or r.stdout).strip()[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
