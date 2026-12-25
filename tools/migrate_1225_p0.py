#!/usr/bin/env python3
"""2026-12-25 P0 정리 마이그레이션 (멱등) — 성적표 오염 구간 태그 · 오래된 intraday quotes 정리 · weekly 구버전 표시.

data.js 만 고치고 공개(스냅샷·manifest·data.json·미니앱 미러)는 update_data.py 가 한다:
  python3 tmp/stock-deploy/tools/migrate_1225_p0.py
  python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload_empty_1222.json --no-recover

바꾸는 것
  1) history 각 기준일·tracks·review 에 priceBasis(minute_1530 | daily_after_hours | mixed) · ruleEpoch(legacy | verify_1222) 태그.
     - 11/27~12/22 기록은 시간외 단일가가 섞인 네이버 일봉 종가 기준(오염 구간 — 12/21·12/22 review 포함)
     - 12/23 기준일부터 정규장 15:30 분봉 확정 종가 기준(data 실측: pick.close = hist 분봉 종가 일치)
  2) backtest(2년·워크포워드·비용 스트레스) '시간외 포함 일봉 기준' 고지 필드.
  3) quotes — 기준일(2026-12-24) 이전 장중(intraday) 관측만 남은 오래된 시세 27건 제거(12/01~12/10, 049630 포함).
     ※ 개인 보유 목록(krx-holdings-v1)은 이 스크립트가 건드리지 않는다(브라우저 localStorage · 서버 전송 없음).
  4) weekly — 2026-12-04 옛 주간 총평(구 규칙·시간외 포함 일봉 기준)을 stale=true 로 표시(화면 비노출).
"""
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import update_data as u  # noqa: E402

PATH = os.path.join(REPO, "data.js")

WEEKLY_STALE_NOTE = (
    "이 주간 총평은 2026-12-04(금) 기준 일회성 기록으로, 2026-12-22 개편 전 구 규칙과 "
    "시간외 단일가 포함 일봉 기준으로 계산된 옛 값입니다. 현재 판정·성적에 쓰지 마세요(화면 비노출).")


def clean_stale_intraday_quotes(data):
    """기준일 이전 장중(intraday) 관측이 대표 시세인 오래된 quotes 제거 — 확정 종가 필드가 함께 있어도 대표 가격이 옛 장중가면 제거한다."""
    base = str((data.get("meta") or {}).get("baseDate") or "")[:10]
    quotes = data.get("quotes")
    if not isinstance(quotes, dict) or not base:
        return {"removed": [], "skipped": []}
    removed, skipped = [], []
    for code in list(quotes.keys()):
        q = quotes[code]
        if not isinstance(q, dict):
            continue
        if str(q.get("source") or "") != "intraday":
            continue
        d = str(q.get("intraday_date") or q.get("date") or q.get("observed_at") or "")[:10]
        if not d or d >= base:
            continue
        removed.append({"code": code, "date": d, "price": q.get("price"), "label": q.get("label"),
                        "had_close": q.get("close_price")})
        quotes.pop(code, None)
    return {"removed": removed, "skipped": skipped}


def mark_weekly_stale(data):
    wk = data.get("weekly")
    if not isinstance(wk, dict):
        return False
    if wk.get("stale") is True and wk.get("staleNote") == WEEKLY_STALE_NOTE:
        return False
    wk["stale"] = True
    wk["staleLabel"] = "구버전 — 2026-12-04 이후 갱신 없음 · 구 규칙·시간외 포함 일봉 기준"
    wk["staleNote"] = WEEKLY_STALE_NOTE
    return True


def migrate(data):
    info = {}
    info["historyBasis"] = u.tag_history_basis(data)
    info["performanceBasis"] = u.tag_performance_basis(data)
    q = clean_stale_intraday_quotes(data)
    info["quotesRemoved"] = len(q["removed"])
    info["quotesSkipped"] = q["skipped"]
    info["weeklyStale"] = mark_weekly_stale(data)
    info["_removedQuotes"] = q["removed"]
    return info


def main():
    header, data = u.load_data(PATH)
    info = migrate(data)
    with open(PATH, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
    removed = info.pop("_removedQuotes")
    print("migrated", PATH, json.dumps(info, ensure_ascii=False))
    for x in removed:
        print(f"  removed quote {x['code']} {x['date']} {x['price']} ({x['label']})")


if __name__ == "__main__":
    main()
