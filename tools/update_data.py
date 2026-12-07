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
 6) quotes(종목별 최신가)를 picks 종가·intraday 현재가에서 다시 만듦(더 새로운 날짜만)
 7) index.html 의 ?v= 캐시 버스팅 갱신 + 미니앱(mini-apps/krx-swing/data.js) 동기화
 8) git add -A → commit → push origin main

payload 검증: intraday.rows 에 code·price 가 없거나 commonIssues/picks[].issues 형식이
깨져 있으면 빈 값으로 덮어쓰지 않도록 0 이 아닌 코드로 중단합니다.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import traceback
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


# ------------------------------------------------------------------ 검증
class PayloadError(Exception):
    pass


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
                if not isinstance(row, dict) or not str(row.get("code") or "").strip() \
                        or row.get("price") in (None, "", 0):
                    raise PayloadError(f"intraday.rows[{i}] 에 code·price 가 없습니다(빈 값 덮어쓰기 방지)")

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
def _date_of(quote):
    d = (quote or {}).get("date")
    return str(d)[:10] if d else ""


def rebuild_quotes(data):
    """picks 종가와 intraday 현재가에서 종목별 최신가를 다시 만듭니다(더 새로운 날짜만)."""
    quotes = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    base = (data.get("meta") or {}).get("baseDate")
    changed = 0

    intr = data.get("intraday") if isinstance(data.get("intraday"), dict) else {}
    idate = str(intr.get("date") or (intr.get("asOf") or ""))[:10]
    for row in intr.get("rows") or []:
        if not isinstance(row, dict):
            continue
        code, price = str(row.get("code") or "").strip(), row.get("price")
        if not code or price in (None, "", 0):
            continue
        cur = quotes.get(code) or {}
        if idate and idate > _date_of(cur):
            quotes[code] = {"price": price, "date": idate,
                            "label": intr.get("label") or f"{idate} 장중", "source": "intraday"}
            changed += 1

    if base:
        label = (data.get("meta") or {}).get("baseDateLabel") or _md_label(base)
        label = label.replace("종가 기준", "").strip() or _md_label(base)
        for track in ("A", "B"):
            for pick in (((data.get("tracks") or {}).get(track) or {}).get("picks") or []):
                if not isinstance(pick, dict):
                    continue
                code, close = str(pick.get("code") or "").strip(), pick.get("close")
                if not code or not close:
                    continue
                cur = quotes.get(code) or {}
                if base >= _date_of(cur):
                    new = {"price": close, "date": base,
                           "label": f"{label} 장 마감 시세", "source": "picks"}
                    if cur != new:
                        changed += 1
                    quotes[code] = new
    data["quotes"] = quotes
    return changed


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

    # 4) 일봉 차트
    if not no_charts:
        try:
            import add_charts
            changed, failed = add_charts.fill(data, write=True)
            if changed or failed:
                print(f"  · chart 보충 {changed}건" + (f" · 미해결 {failed}건" if failed else ""))
        except Exception as e:
            print(f"  ! 차트 보충 실패(계속): {type(e).__name__}: {e}")

    # 5) v4 지표
    if not no_v4:
        try:
            import v4_metrics
            stats = v4_metrics.attach(data, base_date=new_base, verbose=True)
            b = stats.get("breadth") or {}
            if b:
                print(f"  · v4 재계산 — 재무 {stats.get('fin')} · 승률 {stats.get('win')} · "
                      f"시장폭 {b.get('label')} ({b.get('short')}/{b.get('mid')}/{b.get('long')})")
        except Exception as e:
            print(f"  ! v4 계산 실패(계속, 직전 값 유지): {type(e).__name__}: {e}")
            traceback.print_exc(limit=2)

    # 6) quotes
    q = rebuild_quotes(data)
    if q:
        print(f"  · quotes 갱신 {q}건")

    # 7) 기록
    dump_data(data_path, header, data)
    print(f"  · {data_path} 기록 (baseDate {data.get('meta', {}).get('baseDate')})")

    if not custom_data:
        bust_cache(os.path.join(REPO, "index.html"))
        body = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
        for m in MIRRORS:
            if os.path.isdir(os.path.dirname(m)):
                with open(m, "w", encoding="utf-8") as f:
                    f.write(body)
                print(f"  · 미니앱 동기화 {os.path.relpath(m, WS)}")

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
