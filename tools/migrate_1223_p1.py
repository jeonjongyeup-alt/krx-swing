#!/usr/bin/env python3
"""2026-12-23 P1 3종(두 축 분리 · 성적표 민감도 · 만료/갱신 시각 분리) 데이터 마이그레이션.

data.js 만 고치고, 공개는 update_data.py 가 한다(요약·민감도·스냅샷 재생성).
  1) history 12/21 기준일 픽에 신호 시점 진입 가능 정보(제외 분류·과열/눌림 대기)를 12/21 스냅샷
     (커밋 00d0829 data.json)에서 그대로 옮겨 적는다 — 사후 정보 아님, 그날 화면 값.
  2) history 12/22 기준일 픽에 현재(12/22 종가) 진입 가능 정보를 적는다 — 다음 거래일 평가용.
  3) history 12/21 에 12/22 확정종가 기준 리뷰(종가→종가, 비용 전)와 종목별 수익률(morning.postReview
     12/22 확정 종가)을 넣는다. 평균·중앙값·ex-top1은 update_data.py 가 계산한다.
멱등: 여러 번 돌려도 같은 결과.
"""
import copy
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402

PATH = os.path.join(REPO, "data.js")

# 12/21 종가 스냅샷(00d0829 data.json)의 픽별 신호 시점 상태 — 제외 분류 확인 불가 · 과열/눌림 대기
SIGNAL_1221 = {
    "005500": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "073490": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "032190": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "032620": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "181710": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "018880": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "086280": {"eligibilityStatus": "확인 불가", "entryMode": "즉시·분할 가능", "entryOverheated": False, "entryBlockedSignal": True},
    "004990": {"eligibilityStatus": "확인 불가", "entryMode": "즉시·분할 가능", "entryOverheated": False, "entryBlockedSignal": True},
    "001450": {"eligibilityStatus": "확인 불가", "entryMode": "눌림 대기", "entryOverheated": True, "entryBlockedSignal": True},
    "010140": {"eligibilityStatus": "확인 불가", "entryMode": "즉시·분할 가능", "entryOverheated": False, "entryBlockedSignal": True},
}

# 12/21 추천 → 12/22 확정종가 종목별 수익률(morning.postReview 12/22 확정 종가 · 종가→종가 · 비용 전)
RETURNS_1222 = {
    "A": [("005500", "삼진제약", -10.13, 20400), ("073490", "LIG아큐버", -2.11, 51000),
          ("032190", "다우데이타", -1.96, 25050), ("032620", "GC메디아이", -4.72, 4340),
          ("181710", "NHN", -1.81, 70400)],
    "B": [("018880", "한온시스템", -2.65, 3675), ("086280", "현대글로비스", -0.22, 225500),
          ("004990", "롯데지주", 6.73, 26950), ("001450", "현대해상", -0.88, 44850),
          ("010140", "삼성중공업", -0.68, 15950)],
}
AVG_1222 = {"A": -4.15, "B": 0.46}
NOTE_1222 = {
    "A": ("12/22 확정종가 기준(종가→종가, 비용 전 · 익일 시가 진입 미적용) 평균 -4.15%. "
          "장중 -5% 터치 2종목(삼진제약·다우데이타), 종가 기준 손절 이탈은 삼진제약 1종목. "
          "삼진제약(-10.13%) 1종목이 평균을 끌어내렸고, 제외 평균(ex-top1) -2.65% · 중앙값 -2.11%."),
    "B": ("12/22 확정종가 기준(종가→종가, 비용 전 · 익일 시가 진입 미적용) 평균 +0.46%. "
          "롯데지주(+6.73%) 1종목 의존 — 제외 평균(ex-top1) -1.11%(마이너스 전환) · 중앙값 -0.68%."),
}


def _cur_signal_map(data):
    """현재(12/22) tracks 픽의 진입 가능 정보."""
    out = {}
    for track in ("A", "B"):
        for p in ((data.get("tracks") or {}).get(track) or {}).get("picks") or []:
            if isinstance(p, dict) and p.get("code"):
                out[str(p["code"])] = u._snap_entry_signals(p)
    return out


def migrate(data):
    info = {"history_1221": 0, "history_1222": 0, "review_1221": False}
    hist = data.get("history")
    if not isinstance(hist, list):
        return info
    cur_map = _cur_signal_map(data)
    for entry in hist:
        if not isinstance(entry, dict):
            continue
        d = str(entry.get("date") or "")[:10]
        if d not in ("2026-12-21", "2026-12-22"):
            continue
        sig_map = SIGNAL_1221 if d == "2026-12-21" else cur_map
        for track in ("A", "B"):
            for p in ((entry.get("tracks") or {}).get(track) or {}).get("picks") or []:
                if not isinstance(p, dict):
                    continue
                sig = sig_map.get(str(p.get("code") or ""))
                if sig:
                    p.update(copy.deepcopy(sig))
        info["history_1221" if d == "2026-12-21" else "history_1222"] += 1
        if d != "2026-12-21":
            continue
        entry["evalDate"] = "2026-12-22"
        rv = entry.get("review") if isinstance(entry.get("review"), dict) else {}
        for tk in ("A", "B"):
            rows = [{"code": c, "name": n, "ret": r, "close": cl} for c, n, r, cl in RETURNS_1222[tk]]
            old = rv.get(tk) if isinstance(rv.get(tk), dict) else {}
            new = {
                "n": len(rows),
                "hit": 0,
                "stop": (1 if tk == "A" else 0),
                "avgRet": AVG_1222[tk],
                "returns": rows,
                "note": NOTE_1222[tk],
            }
            if old != new:
                info["review_1221"] = True
            rv[tk] = new
        entry["review"] = rv
    return info


def main():
    header, data = u.load_data(PATH)
    info = migrate(data)
    u.attach_cohort_sensitivity(data)
    with open(PATH, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
    print("migrated", PATH, json.dumps(info, ensure_ascii=False))
    for h in data.get("history") or []:
        if h.get("date") in ("2026-12-21", "2026-12-22"):
            s = h.get("sensitivity")
            print(" ", h["date"], "review" if h.get("review") else "-",
                  "sensitivity", bool(s), (list((s or {}).get("tracks", {}).keys()) if s else None))


if __name__ == "__main__":
    main()
