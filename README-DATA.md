# data.js 갱신 규약 (자동 분석 → 대시보드)

대시보드 화면은 **`data.js` 하나만** 읽습니다. 자동 분석(아침 08:52 / 장중 09:30·14:30 / 저녁 17:55 / 주간 총평)이
아래 `payload.json` 을 만들어 한 줄로 반영하면 GitHub Pages에 바로 반영됩니다.

```bash
# payload 는 임시 경로(/tmp) 말고 저장소 안에 쓰십시오. 이 환경의 /tmp 는 명령마다 비워집니다.
python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload.json
# 내부 동작: data.js 병합 → picks 일봉(chart) 자동 보충 → meta 시간 갱신 → tmp/stockapp/data.js 동기화
#            → index.html 의 ?v= 캐시 버스팅 갱신 → git commit → git push origin main
```

- 기준일(`meta.baseDate`)이 바뀌면 직전 추천이 `history`(성적표)에 **자동 누적**되고, `quotes`(종목별 최신가)도 매번 다시 만들어집니다. 둘 다 payload 에 넣지 않아도 됩니다(아래 7절).
`payload*.json` 은 `.gitignore` 에 있어 저장소에는 올라가지 않습니다. 확인만 하고 싶으면 `--no-push` 를 붙이십시오.

- 병합은 **깊은 병합**(객체), **배열은 통째 교체**입니다. 즉 `picks` 를 5개로 새로 주면 기존 5개를 대체합니다.
- `picks` 에 **`chart`(최근 60거래일 일봉)를 넣지 않아도** `update_data.py` 가 `work/quant/data/hist/{코드}.csv.gz`
  캐시에서 자동으로 채웁니다(캐시가 없으면 네이버 금융 일봉 API 조회). `--no-charts` 로 끌 수 있습니다.
- `meta.updatedAt`/`updatedLabel` 은 자동으로 현재 시각(KST)으로 채워집니다.
- `index.html` 의 `data.js?v=` · `app.js?v=` · `style.css?v=` 는 **파일 내용 해시로 자동 갱신**됩니다(10분 캐시 문제 없음).
  코드를 배포할 때는 `python3 tmp/stock-deploy/tools/publish.py` 를 쓰면 복사·캐시버스팅·commit·push 를 한 번에 합니다.
- 실패하면 0이 아닌 코드로 끝납니다. 실패 시 `git -C tmp/stock-deploy status` 로 상태를 확인하세요.

## 값 규칙

| 규칙 | 내용 |
|---|---|
| 금액 | 원 단위 정수 (예: `221000`) |
| 비율 | 퍼센트 숫자 (예: `2.55` = +2.55%, `-0.224`) |
| 판정 문자열 | `진입 가능` / `축소(1/3)` / `진입 금지` / `목표 도달(+10%)` / `손절(-5%)` / `손절(-7%)` / `보유 중` / `만기 청산` |
| 계산값 | `target`=기준가×1.10, `stop`=기준가×0.95, `stop7`=×0.93, `stop10`=×0.90, `gapBanA`=×1.05, `gapBanB`=×1.02 — 반올림한 정수 |
| 일봉 | `chart`: `[["YYYY-MM-DD", 시가, 고가, 저가, 종가, 거래량], …]` **최근 60거래일**(오래된 → 최신). 마지막 행의 종가는 `close` 와 같아야 합니다 |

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
                    {"step": "2차", "weight": "1/2", "when": "당일 눌림"}],
          "chart": [["2026-09-01", 9800, 9950, 9750, 9900, 312000],
                    ["2026-09-02", 9900, 10100, 9850, 10050, 288000],
                    "… 60행 …",
                    ["2026-11-27", 9900, 10050, 9850, 10000, 401000]]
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
- `null` 을 값으로 주면 그 키가 `null` 이 됩니다. 기존 값을 그대로 두려면 그 키를 payload 에서 빼십시오(깊은 병합).
- **`chart` 는 직접 만들지 않아도 됩니다.** payload 의 picks 에 `chart` 가 없거나 마지막 날짜가 캐시보다 오래되면
  `update_data.py` 가 아래 순서로 다시 채웁니다.
  1. `work/quant/data/hist/{종목코드}.csv.gz` (백테스트 원본 캐시 · `YYYYMMDD|시|고|저|종|거래량`)
  2. 없으면 네이버 금융 일봉 API(`fchart.stock.naver.com/sise.nhn`) → 일별 시세 페이지(`finance.naver.com/item/sise_day.naver`)
     — 2026-11-29 확인: 두 경로 모두 같은 값을 돌려주며, 일별 시세 HTML 페이지만 이 환경에서 410 을 돌려주기도 하므로 API 를 먼저 쓴다.
  수동으로 채우거나 확인만 할 때:
  ```bash
  python3 tmp/stock-deploy/tools/add_charts.py tmp/stock-deploy/payload.json --write   # payload 파일
  python3 tmp/stock-deploy/tools/add_charts.py --data tmp/stock-deploy/data.js --write  # data.js 직접
  ```
  성공하면 종목별 `봉 수 · 기간 · 마지막 종가` 를 출력합니다. 마지막 종가가 picks 의 `close` 와 다르면
  조회 날짜나 종목코드를 먼저 확인하세요(지난 캐시면 `--force`).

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

## 3) 장중 현재가 점검 (평일 09:30 · 14:30)

`오늘의 스윙` 탭 맨 위 **⏱️ 장중 현재가 점검** 카드가 `intraday` 를 그립니다. 세션마다 `rows` 를 통째로 교체하세요.

```json
{
  "intraday": {
    "asOf": "2026-11-30 09:30",
    "date": "2026-11-30",
    "label": "11/30(월) 09:30 장중",
    "status": "open",
    "note": "장중 현재가는 지연 시세일 수 있습니다.",
    "rows": [
      {"code": "068270", "name": "셀트리온", "track": "A",
       "base": 221000, "price": 224500, "ret": 1.58, "baseRet": 1.58,
       "dayHigh": 226000, "dayLow": 219000,
       "goal": 243100, "stop": 209950, "state": "정상 범위", "note": ""}
    ]
  }
}
```

| 필드 | 뜻 |
|---|---|
| `asOf` | 점검 시각 `YYYY-MM-DD HH:MM` (카드 우측 상단에 그대로 표시) |
| `date` | 점검 기준일. `meta.baseDate` 와 다르면 앱이 ‘이후 새 종가 반영됨’ 안내를 붙입니다 |
| `base` / `price` | 추천 기준가(추천일 종가) / 장중 현재가 — 원 단위 정수 |
| `ret` | 전일 종가 대비 등락률(%), `baseRet` | `base` 대비 수익률(%). `baseRet` 를 빼면 앱이 계산합니다 |
| `dayHigh`/`dayLow` | 당일 고가·저가 (없으면 빼도 됨) |
| `goal` / `stop` | 목표가(+10%) / 손절가 (A -5%, B -7%) |
| `state` | `정상 범위` / `목표 도달(+10%)` / `손절 터치(-5%)` / `손절 터치(-7%)` / `급등(+7%)` / `급락(-7%)` / `장 마감` |

- `rows` 항목에 `code`·`price` 가 없으면 `update_data.py` 가 오류로 멈춥니다(빈 값 덮어쓰기 방지).
- 장 마감 뒤에는 마지막 종가로 `state`를 `장 마감` 으로 두고 남겨 두면 됩니다. 다음 09:30 실행이 새 값으로 교체합니다.
- 알림은 목표 도달 · 손절 터치 · ±7% 급등락일 때만 보내고, 특이 이탈이 없으면 대시보드만 갱신하고 `[silent]` 로 끝냅니다.

## 4) 사후 성적 (저녁 재분석이 함께 갱신)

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

## 5) 주간 총평 (12/04 19:00, 일회성)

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

## 6) 백테스트 수치를 새로 검증했을 때

`backtest.rows`(5행), `backtest.improvements`, `backtest.monthly` 를 통째로 교체하면
표·막대차트·월별 곡선이 함께 갱신됩니다. 차트는 `monthly` 25개 항목을 그대로 그리므로
월 개수가 달라져도 동작합니다.

## 7) 성적표(history) · 최신 시세(quotes) · 한 줄 요약(oneLiner) — v3

### history — 과거 추천 스냅샷 (자동 누적)
`update_data.py` 가 아래 시점에 자동으로 채웁니다. **직접 쓰지 않아도 됩니다.**

- `meta.baseDate` 가 바뀌는 payload(저녁 재분석)를 반영하면, **병합 전** 화면에 있던 그 기준일의 Track A/B TOP 5 가
  `history` 에 `status: "진행중"` 으로 남습니다.
- 같은 날짜가 이미 있으면 **그대로 둡니다**(나중에 채운 판정·리뷰를 덮어쓰지 않음, 중복 병합 없음).
- 현재 `meta.baseDate` 스냅샷이 없으면(첫 실행·수동 복구) 현재 picks 로 하나 넣습니다.
- 저장 전에 날짜 오름차순으로 정렬합니다.

```json
"history": [
  {
    "date": "2026-11-27",
    "label": "11/27(금) 종가 기준",
    "status": "진행중",
    "asOf": "2026-11-27",
    "tracks": {
      "A": {"label": "Track A", "rule": {"target": 10, "stop": 5, "hold": 10},
            "picks": [{"rank": 1, "name": "셀트리온", "code": "068270", "market": "KOSPI",
                       "sector": "바이오시밀러·신약", "close": 221000, "change": 2.55,
                       "target": 243100, "stop": 209950, "stop7": 205530, "stop10": 198900,
                       "holdA": "10거래일", "holdB": "15~20거래일", "atr": 3.7}]},
      "B": {"label": "Track B", "rule": {}, "picks": []}
    },
    "review": {"A": {"n": 5, "hit": 1, "stop": 1, "avgRet": 1.24, "note": "판정 메모"},
               "B": {"n": 5, "hit": 2, "stop": 0, "avgRet": 2.10, "note": ""}}
  }
]
```

| 필드 | 뜻 |
|---|---|
| `date` / `label` | 추천 기준일(그날 종가 기준 TOP 5) / 화면 표시용 라벨 |
| `status` | `진행중` / `완료` — 화면 배지 |
| `tracks.A.B.picks` | 스냅샷. 근거·리스크·차트는 저장하지 않습니다(`rank, name, code, market, sector, close, change, target, stop, stop7, stop10, holdA, holdB, atr`만) |
| `review` | (선택) 확정 판정. 있으면 잠정 판정 대신 이 값(적중 `hit`, `stop`, 평균 `avgRet`, 건수 `n`)을 씁니다 |

화면 ‘📅 성적표’ 탭은 `history` 의 각 추천을 **현재가(`quotes`)** 와 비교해 목표 도달·손절·진행중을 잠정 판정하고,
Track A vs Track B 누적 적중률·평균 수익률을 비교합니다. 저녁 재분석이 확정 판정을 남길 때는
해당 날짜 항목의 `review` 를 채워 `history` 배열 전체를 payload 에 넣으십시오(배열은 통째 교체, 기존 날짜 항목은 보존).

### quotes — 종목코드별 최신가
`update_data.py` 가 매 갱신마다 `tracks.*.picks[].close`(기준일 종가)와 `intraday.rows[].price`(장중)에서 다시 만듭니다.
💼 내 보유와 📅 성적표의 현재가가 이 맵을 가장 먼저 봅니다(없으면 intraday → morning → picks 순).

```json
"quotes": {"068270": {"price": 221000, "date": "2026-11-27", "label": "11/27(금) 장 마감 시세", "source": "intraday"}}
```

`source` 는 `picks` 또는 `intraday`. 더 새로운 날짜가 아니면 덮어쓰지 않습니다.
장 마감 뒤에도 마지막 체결가를 유지하므로 보유 종목 수익률은 ‘최신 확인 가격’ 기준으로 계산됩니다.

### oneLiner — 초보자용 한 줄 요약
`market.oneLiner` 한 문장. 없으면 앱이 시장 국면·지수에서 자동 생성합니다. 아침/저녁 payload 에 함께 넣으면 좋습니다.

```json
{"market": {"oneLiner": "반등 1일차 — 추세 추종은 아직 이릅니다. 시초가 +5% 넘는 종목은 사지 말고, 들어가더라도 1/3만."}}
```

### 화면별 저장 위치 (서버 전송 없음)

| 화면 | 읽는 데이터 | 쓰기(localStorage) |
|---|---|---|
| 오늘 한 줄 배너 | `market.oneLiner` | 상단 💡 요약 토글 → `krx-oneliner-v1` (`0`=끔, 기본 ON) |
| 💼 내 보유 | `quotes` → `intraday` → `morning` → `picks` | `krx-holdings-v1` (이 기기만) |
| 💰 투입금 계산기 | picks 의 `close`·`target`·`stop`/`stop7` | `krx-budget-v1` (만원 단위, 기본 200) |
| 📅 성적표 | `history` + `quotes` | 선택 기준일 `krx-history-date-v1` |

## 되돌리기

```bash
git -C tmp/stock-deploy log --oneline -5          # 최근 갱신 확인
git -C tmp/stock-deploy revert <commit>           # 잘못된 갱신 되돌리기
git -C tmp/stock-deploy push origin main
```
