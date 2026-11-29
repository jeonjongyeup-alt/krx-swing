# data.js 갱신 규약 (자동 분석 → 대시보드)

대시보드 화면은 **`data.js` 하나만** 읽습니다. 자동 분석(아침 08:52 / 저녁 17:55 / 주간 총평)이
아래 `payload.json` 을 만들어 한 줄로 반영하면 GitHub Pages에 바로 반영됩니다.

```bash
# payload 는 임시 경로(/tmp) 말고 저장소 안에 쓰십시오. 이 환경의 /tmp 는 명령마다 비워집니다.
python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json
# 내부 동작: data.js 병합 → meta 시간 갱신 → tmp/stockapp/data.js 동기화 → git commit → git push origin main
```

`payload*.json` 은 `.gitignore` 에 있어 저장소에는 올라가지 않습니다. 확인만 하고 싶으면 `--no-push` 를 붙이십시오.

- 병합은 **깊은 병합**(객체), **배열은 통째 교체**입니다. 즉 `picks` 를 5개로 새로 주면 기존 5개를 대체합니다.
- `meta.updatedAt`/`updatedLabel` 은 자동으로 현재 시각(KST)으로 채워집니다.
- 실패하면 0이 아닌 코드로 끝납니다. 실패 시 `git -C tmp/stock-deploy status` 로 상태를 확인하세요.

## 값 규칙

| 규칙 | 내용 |
|---|---|
| 금액 | 원 단위 정수 (예: `221000`) |
| 비율 | 퍼센트 숫자 (예: `2.55` = +2.55%, `-0.224`) |
| 판정 문자열 | `진입 가능` / `축소(1/3)` / `진입 금지` / `목표 도달(+10%)` / `손절(-5%)` / `손절(-7%)` / `보유 중` / `만기 청산` |
| 계산값 | `target`=기준가×1.10, `stop`=기준가×0.95, `stop7`=×0.93, `stop10`=×0.90, `gapBanA`=×1.05, `gapBanB`=×1.02 — 반올림한 정수 |

## 1) 저녁 재분석 (평일 17:55) — 두 트랙 TOP 5

```json
{
  "meta": {
    "baseDate": "2026-11-30",
    "baseDateLabel": "11/30(월) 종가 기준",
    "nextRuns": [
      {"id": "morning", "label": "아침 시초가 갭 점검", "when": "12/01(화) 08:52", "status": "pending"},
      {"id": "evening", "label": "저녁 퀀트 재분석", "when": "12/01(화) 17:55", "status": "pending"},
      {"id": "weekly", "label": "주간 A/B 성적 총평가", "when": "12/04(금) 19:00", "status": "pending"}
    ]
  },
  "trackA": null,
  "tracks": {
    "A": {
      "status": "active",
      "statusLabel": "11/30 종가 기준 TOP 5 확정",
      "asOf": "2026-11-30",
      "source": "downloads/krx-swing-quant-top5-2026-11-30.md",
      "picks": [
        {
          "rank": 1, "name": "종목명", "code": "000000", "market": "KOSPI",
          "sector": "업종", "close": 10000, "change": 1.23,
          "target": 11000, "stop": 9500, "stop7": 9300, "stop10": 9000,
          "gapBanA": 10500, "gapBanB": 10200,
          "holdA": "10거래일", "holdB": "15거래일",
          "atr": 4.2, "mcap": 12000, "value20": 210.5,
          "score": {"a1": 10, "a2": 12, "a3": 9, "a4": 8, "total": 39},
          "signals": 9,
          "oos": {"hit": 35.0, "ev": 0.8, "pf": 1.2},
          "summary": "한 줄 논지",
          "reasons": ["근거 1", "근거 2"],
          "risks": ["리스크 1", "리스크 2"],
          "invalidation": ["시초가 10,500원 이상이면 진입 금지"],
          "split": [{"step": "1차", "weight": "1/2", "when": "시초가 10,200원 이하"},
                    {"step": "2차", "weight": "1/2", "when": "당일 눌림"}]
        }
      ]
    },
    "B": {
      "status": "active",
      "statusLabel": "11/30 종가 기준 TOP 5 확정",
      "eta": "12/01(화) 08:52 시초가 갭 점검 예정",
      "etaNote": "ATR 5% 초과·거래대금 100~500억 필터를 적용한 결과입니다.",
      "picks": [
        {
          "rank": 1, "name": "종목명", "code": "000000", "market": "KOSDAQ",
          "sector": "업종", "close": 10000, "change": -0.50,
          "target": 11000, "stop": 9500, "stop7": 9300, "stop10": 9000,
          "gapBanA": 10500, "gapBanB": 10200,
          "holdA": "15거래일", "holdB": "15거래일",
          "atr": 3.1, "mcap": 8000, "value20": 150.0,
          "score": {"a1": 14, "a2": 8, "a3": 6, "a4": 10, "total": 38},
          "signals": 7, "oos": {"hit": 40.0, "ev": 1.1, "pf": 1.3},
          "summary": "한 줄 논지", "reasons": ["근거"], "risks": ["리스크"],
          "invalidation": ["시초가 +2% 이상이면 진입 금지"],
          "split": [{"step": "1차", "weight": "1/2", "when": "-2~0% 갭에서만"}]
        }
      ]
    }
  }
}
```

- Track B 카드 문구는 `tracks.B.eta`/`etaNote` 로 바뀝니다. picks 가 채워지면 ‘Track B · TOP 5’ 영역은
  동일한 아코디언으로 렌더됩니다(현재 화면은 A 탭 하단 안내 카드).
- `trackA: null` 처럼 `null` 을 주면 해당 키를 지우지 않고 그대로 둡니다(키를 유지하려면 payload에서 빼세요).

## 2) 아침 갭 점검 (평일 08:52)

```json
{
  "morning": {
    "status": "done",
    "statusLabel": "11/30(월) 08:52 점검 완료",
    "lastRun": "2026-11-30 08:52",
    "note": "코스피 시초가 +1.2% 출발. Track A 3종목 진입 가능, Track B 1종목만 가능.",
    "checks": [
      {"name": "셀트리온", "code": "068270", "prevClose": 221000, "preOpen": 223500,
       "gapPct": 1.13, "verdictA": "진입 가능", "verdictB": "진입 가능", "note": "눌림 대기"},
      {"name": "RFHIC", "code": "218410", "prevClose": 66400, "preOpen": 70500,
       "gapPct": 6.17, "verdictA": "진입 금지", "verdictB": "진입 금지", "note": "+5% 초과"}
    ]
  }
}
```

`checks` 가 비어 있으면 화면은 ‘11/27 종가 기준 금지선’ 표를 그대로 보여 줍니다(현재 상태).

## 3) 사후 성적 (저녁 재분석이 함께 갱신)

```json
{
  "morning": {
    "postReview": [
      {"name": "셀트리온", "base": 221000, "open": 223500, "high": 226000, "low": 219000,
       "close": 224500, "ret": 1.58, "verdict": "보유 중",
       "reason": "시초가 갭 +1.1%로 정상 진입, 기관 순매수 지속"}
    ]
  }
}
```

`postReview` 가 있으면 사후 성적 표가 실제 값으로 채워지고, `reason` 은 종목명 아래 작은 글씨로 표시됩니다.

## 4) 주간 총평 (12/04 19:00, 일회성)

```json
{
  "weekly": {
    "date": "2026-12-04",
    "note": "이번 주 결론: Track A 3승 7패 · Track B 4승 5패, 손절 회피 효과 확인.",
    "rows": [
      {"item": "진입 가능 종목", "a": "12건", "b": "7건"},
      {"item": "익절(+10%)", "a": "1건", "b": "1건"},
      {"item": "평균 기대값", "a": "-0.31%", "b": "+0.44%"}
    ]
  }
}
```

`weekly` 가 있으면 ‘원칙·일정’ 탭 맨 위에 주간 비교 카드가 생깁니다.

## 5) 백테스트 수치를 새로 검증했을 때

`backtest.rows`(5행), `backtest.improvements`, `backtest.monthly` 를 통째로 교체하면
표·막대차트·월별 곡선이 함께 갱신됩니다. 차트는 `monthly` 25개 항목을 그대로 그리므로
월 개수가 달라져도 동작합니다.

## 되돌리기

```bash
git -C tmp/stock-deploy log --oneline -5          # 최근 갱신 확인
git -C tmp/stock-deploy revert <commit>           # 잘못된 갱신 되돌리기
git -C tmp/stock-deploy push origin main
```
