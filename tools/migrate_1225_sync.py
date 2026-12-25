#!/usr/bin/env python3
"""2026-12-25 스윙보드 괴리 점검 — 12/24 기준 데이터 정합성 정리 마이그레이션 (멱등).

data.js 만 고치고 공개(스냅샷·manifest·data.json·미니앱 미러)는 update_data.py 가 한다:
  python3 tmp/stock-deploy/tools/migrate_1225_sync.py
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload_empty_1222.json --no-v4 --no-charts --no-push --no-recover

바꾸는 것
  1) tracks.B.statusLabel / baseStatusLabel — 12/21 라벨 잔재를 12/24 라벨(payload 값)로 정정.
  2) history 12/22 — evalDate 누락(민감도 evalDate 가 12/24 로 잘못 찍힘) → 2026-12-23.
     history 12/23 — evalDate 2026-12-24 명시.
     이후 attach_cohort_sensitivity() 로 민감도 메타 재계산.
  3) quotes — 12/23 추천 중 12/24 재추천에서 빠진 8종목의 시세가 12/23 리포트(시간외 17:57 값) 그대로
     '12/23 장 마감 시세'로 남아 있어, 정본 12/24 15:30 정규장 확정종가로 갱신.
"""
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402

PATH = os.path.join(REPO, "data.js")
PAYLOAD = os.path.join(REPO, "payload.json")

LABEL_B = "12/24 종가 기준 TOP 5 확정(C + KOSPI 20SMA 상회 · 모의 관찰)"
# 정본 downloads/krx-swing-quant-top5-2026-12-24.md §2 — 12/24 15:30 KRX 정규장 확정종가
CLOSE_1224 = {
    "211270": 13950,   # AP위성
    "038500": 7180,    # 삼표시멘트
    "006040": 40500,   # 동원산업
    "010130": 981000,  # 고려아연
    "003550": 108100,  # LG
    "375500": 51200,   # DL이앤씨
    "001450": 45150,   # 현대해상
    "204320": 46200,   # HL만도
}
CLOSE_LABEL = "12/24(목) 장 마감 시세"
CLOSE_OBS = "2026-12-24T15:30:00+09:00"


def _quote(price):
    return {
        "close_price": price,
        "close_observed_at": CLOSE_OBS,
        "close_date": "2026-12-24",
        "close_label": CLOSE_LABEL,
        "price": price,
        "source": "picks",
        "session": "close",
        "observed_at": CLOSE_OBS,
        "date": "2026-12-24",
        "label": CLOSE_LABEL,
    }


def migrate(data):
    info = {"labelB": False, "eval_1222": False, "eval_1223": False, "quotes": 0}
    # 1) Track B 상태 라벨
    try:
        with open(PAYLOAD, encoding="utf-8") as f:
            want_label = ((json.load(f).get("tracks") or {}).get("B") or {}).get("statusLabel") or LABEL_B
    except Exception:
        want_label = LABEL_B
    B = (data.get("tracks") or {}).get("B")
    if isinstance(B, dict):
        if B.get("baseStatusLabel") != want_label or B.get("statusLabel") != want_label:
            info["labelB"] = True
        B["baseStatusLabel"] = want_label
        if not str(B.get("statusLabel") or "").startswith("관망"):
            B["statusLabel"] = want_label

    # 2) history 평가일 메타
    for entry in data.get("history") or []:
        if not isinstance(entry, dict):
            continue
        d = str(entry.get("date") or "")[:10]
        if d == "2026-12-22" and entry.get("evalDate") != "2026-12-23":
            entry["evalDate"] = "2026-12-23"
            info["eval_1222"] = True
        elif d == "2026-12-23" and entry.get("evalDate") != "2026-12-24":
            entry["evalDate"] = "2026-12-24"
            info["eval_1223"] = True

    # 3) quotes — 12/23 추천 중 빠진 종목의 12/24 확정종가
    quotes = data.get("quotes")
    if not isinstance(quotes, dict):
        quotes = {}
        data["quotes"] = quotes
    for code, price in CLOSE_1224.items():
        cur = quotes.get(code) or {}
        if cur.get("close_price") == price and str(cur.get("close_date")) == "2026-12-24":
            continue
        quotes[code] = _quote(price)
        info["quotes"] += 1

    # 4) 민감도 메타 재계산(수정한 evalDate 반영)
    u.attach_cohort_sensitivity(data)
    return info


def main():
    header, data = u.load_data(PATH)
    info = migrate(data)
    with open(PATH, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
    print("migrated", PATH, json.dumps(info, ensure_ascii=False))
    for h in data.get("history") or []:
        if h.get("date") in ("2026-12-21", "2026-12-22", "2026-12-23"):
            s = h.get("sensitivity") or {}
            print(" ", h["date"], "evalDate", h.get("evalDate"), "sens", s.get("evalDate"), s.get("priceBasis"))
    print(" B.statusLabel:", ((data.get("tracks") or {}).get("B") or {}).get("statusLabel"))


if __name__ == "__main__":
    main()
