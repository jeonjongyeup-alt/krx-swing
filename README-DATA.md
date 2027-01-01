# data.js 갱신 규약 (자동 분석 → 대시보드)

대시보드 화면은 **`data.js` 하나만** 읽습니다. 자동 분석(아침 08:52 / 장중 09:30·12:10·14:30 — 현재 일시정지 / 저녁 17:55 / 주간 총평 — 수동)이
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
  ※ 2026-12-25부터 **최근 거래일 봉(약 6거래일)은 네이버 분봉 15:30 정규장 OHLCV로 보정**합니다(§18).
  네이버 일봉 종가는 시간외 단일가 포함이라 그대로 쓰면 정규장 `picks.close` 와 어긋납니다.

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

`weekly` 가 있으면 ‘원칙·일정’ 탭 맨 위에 주간 비교 카드가 생깁니다. **2026-12-25 기준 `weekly` 는 2026-12-04 일회성 기록**(구 규칙·시간외 포함 일봉 기준)이라 `stale:true` · `staleLabel` · `staleNote` 를 달고 **화면에는 내보내지 않습니다**(`app.js` 는 `wk.stale` 이면 카드를 그리지 않음). 새 주간 총평을 넣을 때는 `stale` 을 지우면 됩니다.

## 6) 백테스트 수치를 새로 검증했을 때

`backtest.rows`(5행), `backtest.improvements`, `backtest.monthly` 를 통째로 교체하면
표·막대차트·월별 곡선이 함께 갱신됩니다. 차트는 `monthly` 25개 항목을 그대로 그리므로
월 개수가 달라져도 동작합니다.

### `backtest.walkforward` · `backtest.costStress` · `backtest.aux` (2026-12-20 2차 보강)
`성적표` 탭 통일 성적표의 워크포워드·비용 스트레스 행이 이 값을 그립니다.

```json
"backtest": {
  "walkforward": {
    "method": "6개월 × 4구간 · 파라미터 고정(2년 검증값 그대로) · 구간별 종료 거래 기준 PF",
    "asOf": "2026-11-27",
    "windows": [
      {"no": 1, "label": "1구간", "start": "2024-11-08", "end": "2025-05-16", "latest": false,
       "A": {"n": 4112, "pf": 0.89, "hit": 23.4, "stop": 55.8, "win": 37.0, "ev": -0.356},
       "B": {"n": 318, "pf": 1.20, "hit": 32.7, "stop": 37.4, "win": 49.7, "ev": 0.611}}
    ],
    "count": 4,
    "pfGt1": {"A": 1, "B": 3},
    "majority": {"A": false, "B": true},
    "latest": {"A": {"pf": 0.74, "label": "4구간"}, "B": {"pf": 0.84, "label": "4구간"}}
  },
  "costStress": [
    {"mult": 1.0, "costPct": 0.23, "label": "기본 0.23%", "A": {"n": 17798, "pf": 0.93, "ev": -0.224, "win": 36.0}, "B": {"n": 1348, "pf": 1.31, "ev": 0.993, "win": 49.0}},
    {"mult": 1.5, "costPct": 0.345, "label": "1.5배 0.345%", "A": {"pf": 0.90}, "B": {"pf": 1.27}},
    {"mult": 2.0, "costPct": 0.46, "label": "2배 0.46%", "A": {"pf": 0.86}, "B": {"pf": 1.23}}
  ],
  "aux": {"A": {"avgHold": 4.2, "payoff": 1.63, "maxConsecLoss": 44},
           "B": {"avgHold": 7.7, "payoff": 1.33, "maxConsecLoss": 21}}
}
```

- `walkforward.windows[].latest=true` 인 구간이 최근 구간이며 화면에 `(최근)`으로 분리 표기됩니다. `pfGt1` 은 PF>1 구간 수, `majority` 는 과반 충족 여부입니다.
- `costStress` 는 왕복비용 0.23% 기준 결과를 1.5배(0.345%)·2배(0.46%)로 올렸을 때의 PF 입니다.
- 실측 스크립트: `work/bt/walkforward_stress.py` (원본 `work/bt/data/sig.npz` · 엔진 `work/bt/bt2v.py`). 2년 전체 재계산값이 기존 행(PF 0.93 / 1.31, n 17798 / 1348)과 일치하는지 먼저 확인합니다.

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
| `priceBasis` · `priceBasisLabel` | (2026-12-25) 기준가·평가의 가격 기준 — `minute_1530`(정규장 15:30 분봉 확정) · `daily_after_hours`(시간외 단일가 포함 일봉 · 오염 구간) · `mixed`. 11/27~12/22 기록은 `daily_after_hours`, 12/23~ `minute_1530` (`update_data.tag_history_basis()` 가 날짜 규칙으로 매 실행 태깅) |
| `ruleEpoch` · `ruleEpochLabel` | (2026-12-25) 규칙 시기 — `legacy`(2026-12-22 개편 전 구 규칙) · `verify_1222`(검증 전용 개편 이후 — Track B C+KOSPI 20일선 · 모의 관찰). 11/27~12/7 `legacy`, 12/21~ `verify_1222` |
| `tracks.A.B.priceBasis` · `review.priceBasis` | 같은 값이 트랙·확정 판정에도 복사됩니다(구간별 집계용) |
| `tracks.A.B.picks` | 스냅샷. 근거·리스크·차트는 저장하지 않습니다(`rank, name, code, market, sector, close, change, target, stop, stop7, stop10, holdA, holdB, atr`만) |
| `review` | (선택) 확정 판정. 있으면 잠정 판정 대신 이 값(적중 `hit`, `stop`, 평균 `avgRet`, 건수 `n`)을 씁니다 |

> 성적표 화면은 이 태그로 **정규장 15:30 분봉 기준 구간(12/23~)** 과 **시간외 포함 일봉 기준(오염 구간 · 11/30~12/22)** 을 나눠 표시하고 두 구간을 합산하지 않습니다. 선택한 기준일이 오염 구간이면 상단에 경고 배지가 붙습니다.

화면 ‘📅 성적표’ 탭은 `history` 의 각 추천을 **현재가(`quotes`)** 와 비교해 목표 도달·손절·진행중을 잠정 판정하고,
Track A vs Track B 누적 적중률·평균 수익률을 비교합니다. 저녁 재분석이 확정 판정을 남길 때는
해당 날짜 항목의 `review` 를 채워 `history` 배열 전체를 payload 에 넣으십시오(배열은 통째 교체, 기존 날짜 항목은 보존).

### quotes — 종목코드별 최신가 (2026-12-20: observed_at 기준으로 변경)
`update_data.py` 가 매 갱신마다 `tracks.*.picks[].close`(확정 종가)와 `intraday.rows[].price`(장중 현재가)에서 다시 만듭니다.
💼 내 보유와 📅 성적표의 현재가가 이 맵을 가장 먼저 봅니다(없으면 intraday → morning → picks 순).

```json
"quotes": {
  "024110": {
    "price": 19470, "date": "2026-12-10", "label": "12/10(목) 12:13 장중",
    "source": "intraday", "session": "intraday", "observed_at": "2026-12-10T12:13:00+09:00",
    "intraday_price": 19470, "intraday_observed_at": "2026-12-10T12:13:00+09:00",
    "intraday_date": "2026-12-10", "intraday_label": "12/10(목) 12:13 장중",
    "close_price": 18990, "close_observed_at": "2026-12-07T15:30:00+09:00",
    "close_date": "2026-12-07", "close_label": "12/7(월) 장 마감 시세"
  }
}
```

- **날짜 문자열 비교가 아니라 종목별 `observed_at`(관측 시각, KST ISO) 기준**으로 최신을 가립니다.
  같은 날 장중에 09:37 → 12:13 으로 갱신되면 시각이 더 늦으므로 반영되고, 역순으로 늦게 도착한 09:37 응답은
  더 오래된 `observed_at` 이라 최신값을 덮지 못합니다(같은 시각 재시도는 무시 = idempotent).
- 장중 현재가(`intraday_*`)와 확정 종가(`close_*`)는 별도 필드로 함께 보관합니다.
  확정 종가의 관측 시각은 기준일 장 마감 15:30 KST 이므로, 같은 날 장중가(예: 14:38)보다 늦어
  저녁 재분석이 들어오면 대표 최신가(`price`)가 확정 종가로 전환되고, 다음 날 장중 점검(09:35)이 오면 다시 장중가로 바뀝니다.
- 대표 필드(`price`·`date`·`label`·`source`·`session`·`observed_at`)는 두 후보 중 관측 시각이 더 늦은 쪽이며(같은 시각이면 확정 종가),
  기존 UI 호환을 위해 그대로 유지합니다. `source` 는 `picks` 또는 `intraday`.
- 구버전 quotes `observed_at` 이 없으면 `date` 와 `label` 의 `HH:MM` 에서 복원합니다.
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

## 8) 오늘 제외(탈락)·교체 종목 — `replacements`

`오늘의 스윙` 첫 화면(시장 공통 이슈 바로 아래)의 **🔄 오늘 제외(탈락)·교체 종목** 카드가 이 값을 그립니다.
저녁 재분석이 **직전 추천에서 뺀 종목과 뺀 사유, 대신 넣은 신규 종목**을 남깁니다.

```json
{
  "replacementsAsOf": "2026-11-30",
  "replacements": [
    {
      "track": "A",
      "droppedName": "RFHIC", "droppedCode": "218410",
      "verdict": "목표 도달(+10%)", "droppedPct": 9.34,
      "reason": "목표가 73,040원 달성(장중 73,500원)과 20EMA 이격 +28.6% 단기 과열 — 추격 진입 여지가 없어 제외",
      "addedName": "쏠리드", "addedCode": "050890",
      "addedClose": 10040, "addedChange": 6.7, "addedTarget": 11044,
      "addedMarket": "KOSDAQ", "addedSector": "통신장비(DAS)",
      "addedReason": "4축 56점(전 종목 1위)·신호 13개. 스페이스X 미국 기지국 DAS 수혜 보도로 통신장비 업종 +6.3% 동반"
    }
  ]
}
```

| 필드 | 뜻 |
|---|---|
| `track` | `A` / `B` — 어느 트랙에서 뺐는지 |
| `droppedName` / `droppedCode` | 제외한 종목명 / 6자리 코드 |
| `verdict` | 제외 직전 판정 문자열 — `목표 도달(+10%)` / `진입 금지` / `보유 중` / `손절(-5%)` / `손절(-7%)` / `만기 청산` |
| `droppedPct` | 제외 직전 거래일 등락률(%) — 화면에 `판정 · 당일`로 표시 |
| `reason` | **탈락 사유**(한두 문장, 숫자 근거 포함) |
| `addedName` / `addedCode` | 대체 신규 종목명 / 코드 |
| `addedClose` / `addedChange` / `addedTarget` | 신규 종목 종가 · 등락률 · 목표가(+10%) |
| `addedMarket` / `addedSector` | (선택) 시장 · 업종 |
| `addedReason` | 신규 편입 사유(한두 문장) |

- 배열은 **통째 교체**입니다. 그날 교체가 없으면 `"replacements": []` 로 주면 카드가 사라집니다.
- `replacementsAsOf` 는 기준일(`YYYY-MM-DD`). 생략하면 `meta.baseDate` 를 씁니다.
- `{asOf, label, rows:[…]}` 객체 형태도 화면이 받습니다.
- 화면 옆 숫자 판정은 `verdict`·`droppedPct`, 아래 카드/표의 사유는 `reason`·`addedReason` 을 그대로 출력합니다.

## 9) 주요 이슈 · 뉴스 — `commonIssues` + `picks[].issues`

| 위치 | 화면 | 필드 |
|---|---|---|
| 공통 이슈 | `오늘의 스윙` 첫 화면 **📰 시장 공통 이슈** 카드 | 루트 `commonIssues` |
| 종목별 이슈 | 종목을 눌렀을 때 열리는 상세(요약 아래 · 일봉 차트 위) **📰 종목 주요 이슈 · 뉴스** | 각 pick 의 `issues` |

```json
{
  "commonIssues": [
    {"date": "2026-11-30", "time": "12:16", "cat": "수급", "impact": "호재",
     "title": "외국인 코스피 +2조 8,791억 원 순매수 — 8/14 이후 최대, 12:16 매수 사이드카",
     "summary": "삼성전자·SK하이닉스 등 반도체 대형주에 집중됐습니다. 매수 폭이 대형주에 쏠려 중소형·바이오는 소외됐습니다."},
    {"date": "2026-11-26", "cat": "금리", "impact": "주의",
     "title": "한국은행 기준금리 3.25% 인상 (11/26, 올해 세 번째)",
     "summary": "성장주에는 부담, 은행·보험에는 운용수익 개선 재료로 갈렸습니다."}
  ],
  "tracks": {"A": {"picks": [
    {"rank": 4, "name": "쏠리드", "code": "050890",
     "issues": [{"date": "2026-11-30", "impact": "호재", "title": "스페이스X 8만 곳 기지국 구축 보도 → 통신장비 +6.3%",
                 "summary": "북미 DAS 수주 기대(한국투자증권)로 업종이 동반 강세였습니다. 업종 재료라 다음 날 갭 관리가 핵심입니다."}]}
  ]}}
}
```

| 필드 | 뜻 |
|---|---|
| `date` / `time` | 소식 기준일 `YYYY-MM-DD` / 시각 `HH:MM`(없으면 빈 문자열) |
| `cat` | (공통 전용) `정책` / `수급` / `금리` / `실적` / `해외` 등 자유 문자열 — 칩으로 표시 |
| `impact` | `호재`(빨강) / `주의`(노랑) / `참고`(파랑) — 그 밖의 문자열은 파랑 |
| `title` | 한 줄 헤드라인(굵게) |
| `summary` | 한두 문장 해설(선택이지만 넣는 것을 권장) |

- `commonIssues` 는 배열, 또는 `{asOf, items:[…]}` 객체. 배열은 통째 교체 — 그날 뉴스가 비면 `[]` 로 카드를 숨깁니다.
- `picks[].issues` 의 별칭으로 `picks[].news` 도 받습니다(둘 중 하나만). 없거나 빈 배열이면 그 종목 상세에 블록이 뜨지 않습니다.
- **종목별 이슈는 그날 추천(top picks)에 남은 종목만** 씁니다. 탈락 종목의 뉴스는 `replacements[].reason` 에 적습니다.
- `update_data.py` 가 형식을 검증합니다(`title`/`summary` 누락, 배열 아님 → 0 이 아닌 코드로 중단).

## 10) v4 — 재무 배지 · 진입 구간 · 1년 승률 · 시장 폭 (자동 계산)

아래 6개 필드는 **`update_data.py` 가 매 실행에서 `tools/v4_metrics.py` 로 실데이터(네이버 금융 분기/연간 실적 + `work/quant/data/hist` 일봉)에서 다시 계산해 덮어씁니다.** payload 에 넣지 않아도 되고, 넣어도 계산값이 우선합니다(`--no-v4` 로 끄기).

| 위치 | 화면 |
|---|---|
| `picks[].profitStatus` · `profitNote` | 종목명 옆 `✅ 흑자` / `⚠️ 적자` / `⚪ 혼조` 배지(마우스를 올리면 근거 기간·금액) |
| `picks[].pullbackEntry` | 종목 상세 맨 위 **매수 진입 구간** (눌림 대기 / 즉시·분할 가능) |
| `picks[].firstTakeProfit` · `secondTakeProfit` | 같은 박스의 **1차 절반 익절(+5%)** · **2차 최종 목표(+10%)**, 요약표의 `1차 +5%`·`2차 +10%` 열 |
| `picks[].winRate1y` | 상세 **📊 최근 1년 승률** (승률·횟수·손익비·평균 보유·+5% 도달) |
| `market.breadth` | 시장 국면 카드의 **🟢/🟡/🔴 온도 + 20/60/200일선 위 비율 칩** |

```json
{
  "market": {"breadth": {"asOf": "2026-11-30", "universe": 1202,
    "short": 70.1, "mid": 30.9, "long": 18.6,
    "above20": 843, "above60": 372, "above200": 224,
    "label": "보수적", "tone": "bad", "note": "…", "rule": "…"}},
  "tracks": {"A": {"picks": [{
    "name": "에스에이엠티", "code": "031330",
    "profitStatus": "흑자", "profitNote": "2026.3Q 영업이익 +863억 · 순이익 +716억",
    "profitDetail": {"period": "2026.3Q", "op": 863, "net": 716, "kind": "분기", "source": "네이버 금융 분기 실적"},
    "pullbackEntry": {"mode": "눌림 대기", "overheated": true, "reason": "당일 +5.6% 급등",
      "basis": 6990, "zoneLow": 6760, "zoneHigh": 6990, "chaseCap": null,
      "note": "종가 -8~-5%(6,760~6,990원)", "ma5": 6990, "ma20": 7160, "dev20": 2.7},
    "firstTakeProfit": {"price": 7330, "pct": 5.0, "basis": 6990, "weight": "절반", "note": "…"},
    "secondTakeProfit": {"price": 8085, "pct": 10.0, "basis": 7350, "note": "…"},
    "winRate1y": {"status": "ok", "start": "2025-11-20", "end": "2026-11-30",
      "trades": 65, "wins": 29, "winRate": 44.6, "hit5Pct": 53.8, "avgHold": 2.9,
      "payoff": 1.94, "ev": 1.52, "rule": "종가 진입 · 목표 +10% / 손절 -5% / 보유 10거래일"}
  }]}}
}
```

**계산 규칙**

- `profitStatus`: 네이버 금융 분기 실적의 **확정치만**(`isConsensus=Y` 제외) 사용. 영업이익·순이익 모두 +면 `흑자`, 모두 -면 `적자`, 부호가 갈리면 `혼조`(예: 영업흑자·순손실). **조회 실패 시에는 `확인 불가`로 두고 직전 캐시를 현재값처럼 쓰지 않습니다** — `profitStale:true` · `profitAsOf`(직전 정상 확인일) · `profitStaleDays`(조회일 기준 경과 일수, 정수 · 직전 정상 확인일이 없으면 없음). 카드 배지는 `확인 불가 · 직전 정상 3일 전(2026-12-19)`처럼 표시합니다.
- `pullbackEntry`: 당일 등락 `+5%` 이상이거나 20일선 이격 `+8%` 이상이면 **눌림 대기**(종가 -5~-8%, 5일선·20일선이 그 안에 있으면 구간에 포함), 아니면 **즉시·분할 가능** + 추격 상한(A +3% · B +2%).
- `firstTakeProfit` = 매수 계획가(눌림이면 구간 상단) × 1.05, `secondTakeProfit` = 기존 `target`(+10%) 그대로.
- `winRate1y`: 최근 251거래일 일봉으로 종가 진입·단일 포지션 회전 시뮬레이션. 같은 날 고가·저가가 목표와 손절을 모두 건드리면 **손절 우선**(보수적). 표본 3회 미만이면 `status:"데이터 부족"` 으로 승률을 표시하지 않습니다. **2026-12-25: `priceBasis:"daily_after_hours"` · `priceBasisNote`** — 251거래일 중 12/16~12/24 7거래일만 분봉 정규장(15:30)이고 나머지는 네이버 일봉(시간외 단일가 포함) 기준입니다. 화면 📊 최근 1년 승률 아래에 이 고지를 표시합니다.
- `backtest.priceBasis` · `priceBasisLabel` · `priceBasisNote` · `backtest.walkforward.priceBasis`: (2026-12-25) 2년 백테스트(500거래일)·워크포워드·비용 스트레스는 **전 구간 네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가 아님(정규장 보정 0/500거래일)**. 화면 카드 제목·표 머리·고지에 표시합니다.
- `market.breadth`: 일봉 200개 이상 있는 종목 전체(현재 1,202종목) 종가가 20/60/200일 단순이평 위인 비율. 🟢 20일선 60%↑ & 60일선 50%↑ / 🔴 20일선 35%↓·60일선 30%↓·200일선 25%↓ / 그 외 🟡.
- 재무 조회가 실패하면 **직전 값을 유지**하고, 1년 시뮬레이션이 실패하면 직전 승률 값을 유지합니다(좋은 값을 `미확인`·`데이터 부족` 으로 덮지 않음).

## 11) 스냅샷 검증 · manifest.json · 원자적 공개 (2026-12-22: 스냅샷 세트·포인터 구조)

`update_data.py` 는 병합·차트·v4·quotes 계산이 끝난 뒤 **스냅샷 세트를 스테이징·검증**하고, 통과한 경우에만 공개합니다.
검증에 실패하면 0이 아닌 코드(3)로 끝나고 **직전 정상본을 그대로 유지**합니다(payload 형식 오류는 코드 2).

### 공개 순서(원자성 개런티 · 2026-12-22)
1. `.snapshots/{snapshot_id}/` 에 `data.js` · `data.json` · `manifest.json` 세트를 쓰고 `check_snapshot_set` 로 세트 내부 `snapshot_id`·`run_id`·해시를 검증합니다.
2. `.snapshots/ACTIVE.json` **단일 포인터**를 임시 파일 → `os.replace` 로 원자 전환합니다(커밋 지점). 포인터에는 세트 파일별 SHA-256 이 들어 있습니다.
3. 루트 `data.json` → `manifest.json` → `data.js` 순서로 바꾸고 파일별 SHA-256·세트 검증을 다시 합니다. 하나라도 어곳나면 직전 백업과 포인터로 되돌립니다(`SnapshotError: 교체 중단 — 직전 정상본 복원`).
4. 다음 `update_data.py` 실행은 맨 먼저 `recover_snapshot()`을 호출해, 강제 종료로 루트 세 파일이 섮여 있으면 `ACTIVE.json`의 세트로 복원합니다(섮인 스냅샷 0건).
5. `_read_published_ids` · `allocate_run` 은 `.snapshots/ACTIVE.json`을 우선으로 읽습니다. 세트는 최근 3개까지 보관(`.snapshots/`는 `.gitignore`).

### 공통 스냅샷 ID · 동시 실행 방어
- `data.js` 최상위 · `data.json` 최상위 · `manifest.json` 모두에 **`snapshot_id`** 와 **`run_id`** 가 들어가고, `data.js`/`data.json` 의 `manifest` 안에도 같은 값이 들어갑니다.
- `run_id` 는 단조 증가 정수입니다. rebuild 시작 때 `.snapshot.lock`(`fcntl.flock`) 안에서 번호를 발급받고(시퀀스 파일 `.snapshot_run_id`), 공개 직전 잠금 안에서 공개된 `manifest.json` 의 `run_id` 와 비교합니다.
  - 이미 더 큰 `run_id` 가 공개돼 있으면 늦게 끝난 이전 run 은 `StaleRunError` 로 버리고 **종료 코드 4**로 끝납니다(최신 스냅샷 보호).
  - 같은 `run_id` 인데 다른 `snapshot_id` 인 경우도 덮어쓰지 않습니다.
- 교체 도중 예외가 나면 이미 바꾼 파일을 백업 내용으로 되돌려 직전 정상본을 복원합니다. `data.json` → `manifest.json` → `data.js` 순서로 바꾸며 `data.js` 가 마지막 커밋 지점입니다.
- 화면(`app.js`)은 `data.js` 최상위와 내장 `manifest` 의 `snapshot_id`·`run_id` 가 다르면(혼합본) 렌더하지 않고, localStorage `krx-lastgood-v1` 의 직전 정상본으로 대체하거나 경고 배너만 띄웁니다. `manifest.json` 이 더 새 스냅샷이면 혼합하지 않고 현재 정상본을 유지하며 경고합니다.
- 세 파일의 ID 일치는 `update_data.check_snapshot_set(data_path)` 로 확인할 수 있습니다.

### 검증 항목
- `meta.baseDate`(YYYY-MM-DD)·`meta.updatedAt`(ISO) 존재·형식, 미래 시각 금지
- `tracks.A/B.picks`: 배열 길이 0~5(전체 1개 이상), 종목코드 6자리·트랙 내 중복 금지, 순위 중복 금지,
  필수 필드(`rank,name,code,close,change,target,stop,stop7,gapBanA,gapBanB,holdA,holdB,atr`)와 가격 순서(stop<close<target)
- `quotes`: 키 6자리, `price>0`, `date`·`observed_at` 형식, `source` ∈ {intraday, picks}, 두 후보의 관측 시각과 대표 `source` 일치
- `intraday.rows`: `code`·`price` 존재(0원·음수 거부), `(code, track)` 중복 금지, `asOf` 시각 형식
- `history`: 날짜 형식·중복 금지·오름차순 정렬
- `data` 와 내장 `manifest` 의 `snapshot_id`·`run_id` 일치

### manifest.json (스키마 버전 4)
기존 PWA manifest 필드(`name`·`icons`·`start_url`… )는 **그대로 보존**하고, 아래 스냅샷 필드를 함께 담습니다.
같은 내용이 `data.js`/`data.json` 의 `manifest` 키에도 들어가 대시보드 ‘원칙·검증’ 탭 `📦 데이터 스냅샷 manifest` 카드와
푸터에 표시됩니다.

| 필드 | 뜻 |
|---|---|
| `schemaVersion` | 스냅샷 manifest 스키마 버전(현재 4) |
| `run_id` · `snapshot_id` | 단조 증가 실행 번호 · 이 스냅샷 세트의 공통 식별자 |
| `tradeDate` · `baseDateLabel` | 추천 기준일(종가 기준)과 표시 라벨 |
| `session` · `sessionLabel` · `sessionAsOf` | 실제 관측 시각 기준 최신 세션 `close`(종가 확정) / `gap`(아침 갭) / `intraday`(장중 점검) |
| `generatedAt` | 이 스냅샷을 생성한 시각(KST ISO) |
| `status` | `ok` / `partial`(비핵심 단계 부분 실패) / `stale`(지연) |
| `partial` · `warnings[]` | 차트 미해결·v4 계산 실패 등 부분 실패 내역(직전 값은 유지한 채 공개) |
| `coverage` | **전체 커버리지 기준**: `overall`(차트·시세·v4 3항목 평균 %) · `total`(추천 종목 수) · `charts`{ok,missing,pct} · `quotes`{ok,missing,pct} · `v4`{ok,missing,pct} · `fin`{ok,pct} · `winRate`{ok,pct} · `missingQuotes[]` |
| `symbolErrors[]` | **종목별 오류**(`code`·`name`·`stage`=chart/quotes/v4·`error`) — `coverage` 와 분리 기록. 누락이어도 종목 삭제·0원 처리 없이 직전 값을 유지합니다 |
| `stale` · `staleBusinessDays` · `staleThresholdBusinessDays` | 최신 관측 이후 경과 **KRX 매매거래일**(주말 + `KRX_HOLIDAYS` 제외). 기준 2거래일 이상이면 `stale: true`. 달력 범위(2026~2027) 밖 연도가 걸리면 추정하지 않고 `warnings`에 `calendar_out_of_range`를 남깁니다(manual update 필요). |
| `krxCalendarVersion` · `krxSpecialOpen` · `krxSpecialOpenNote` · `krxCalendar` | KRX 달력 버전(`krx-2026-2027-v1`) · 특별 개장 `{ "2027-01-04": "10:00" }`(증시 개장식 1시간 연기, 정규장 10:00~15:30) · 안내 문구 · 요약 메타(같은 내용이 `data.meta.krxCalendar`에도 있음) |
| `latestObservationAt` | quotes·intraday·morning·종가 중 가장 늦은 관측 시각 |
| `closeRule` | `15:30 KRX 정규장 확정종가 고정(시간외 단일가·대체거래소 가격 혼입 금지)` — 종가 기준 원칙 |
| `missingPolicy` | `미수신·오류 수치는 추정하지 않고 '확인 불가'로 표기(직전 값을 현재값처럼 쓰지 않음)` |
| `dataSources[]` | 데이터 출처 목록(로컬 캐시 일봉·네이버 금융 분기/연간 확정치·장중 시세·유니버스 스냅샷 등) |
| `priceSource` | 기준일 종가의 봉 출처 — `{rule, baseDate, baseDateTag, baseDateTagNote, picks{코드:태그}, fallback[], window{from,to,days}, priorUnconvertedBefore, limitNote, sourceFile}`. `baseDateTag`가 `minute_1530`이면 전 픽이 분봉 15:30 정규장 확정치. `daily_afterhours_fallback`·`minute_incomplete`·`minute_open_first`는 `warnings`에 경고로 올라오고 픽마다 `priceSource` 가 붙습니다(§18) |
| `components` | `snapshot` · `quotes` · `charts` · `v4`(eligibility 통과/제외/확인 불가 포함) · `morning`(checks/unavailable/open902/moved) · `coverage` · `riskState` · `recovery` 상태 |
| `coverage.eligibility` | `{passed, excluded, unverified, pct, items[]}` — 제외 분류 통과/제외/확인 불가 수. `overall`(차트·시세·v4 평균)에는 넣지 않고 별도 표기 |
| `validation` | 공개 전 검증 통과 여부 |

### 자동 테스트
```bash
python3 tmp/stock-deploy/tests/test_pipeline.py -v   # 59개 (2026-12-22 2차 추가: KRX 휴장일 달력·profitStaleDays·KOSPI 20일선 게이트·RSI 가점 태그 12개)
python3 tmp/stock-deploy/tests/test_ui.py              # Playwright 66개 (모바일 390px · PC · 콘솔 에러 0 · JSON 백업/복원 · 2차 배지·게이트)
```
① 같은 날 장중 갱신 ② 역순 재시도 응답(오래된 응답 재도착) ③ 부분 실패/검증 실패 시 직전 정상본 유지 ④ 장 마감 전후 전환 ⑤ 공통 snapshot_id·run_id / 교체 중단 복원 / 이전 run 덮어쓰기 방어 / 두 rebuild 동시 실행 / 일부 종목 누락(coverage·symbolErrors) / snapshot_id 불일치 ⑥ 동점 보조 정렬 고정 ⑦ 고점 2개 분리 · 2단계 -18% 냉각 10거래일 ⑧ 규칙 상태 기계(낡은 시세 재개 차단, 히스테리시스, 구버전 상태 이전) ⑨ **실패 주입**: ① 오래된 재무 캐시 → `확인 불가` · `profitStale` · `profitAsOf` ② 누락된 제외 분류 → `확인 불가`(통과 금지) ③ 08:52 예상체결가 미수신 → `unavailable`·대체값 금지·`open902` 분리 ④ 루트 교체 중 강제 종료 → 활성 포인터 세트 복원·섮인 스냅샷 0건.

## 12) 규칙 상태 기계 · 전이 감사 — `riskState` (2026-12-22 개선판 · model `split-peak-hysteresis-v3`, schema 2)

`tools/update_data.py`의 `evaluate_risk_state()`가 스냅샷을 만들 때마다 `data.riskState`를 갱신합니다(페이퍼 규칙 상태 · 자동 주문 없음). **Track B 관찰 트랙 (EXP-001 기각) 단독 기준(Track A 모의 기록 분리)**을 `appliesTo`에 명시합니다. 낙폭 비교는 퍼센트 계산 + `1e-9`%p 엡실론이라 `100→90.0`(-10.0%)·`1000→820.0`(-18.0%) 경계에서도 정확히 발동합니다. 2단계에서는 `manualResume` 없이도 `resume_guard.blocked=true` + 사유(`cooldown`/`halt_reason_missing`/`manual_resume_required`)를 기록합니다.

| 필드 | 뜻 |
|---|---|
| `peak_equity` | **운영 고점** — 1단계(-10%) 판정 기준. 1단계 재개 시 현재 자산으로 리셋(리셋 횟수 `peak_reset_count`). |
| `global_peak` | **전역 고점** — 2단계(-18%) 최종 차단선 기준. **리셋하지 않음.** |
| `halt_state` · `halt_since` · `halt_equity` · `resume_eligible_after` | `normal` / `stage1`(신규 진입 중단, **10거래일** 냉각 뒤 재개 가능) / `stage2`(전량 청산·중단, **최소 10거래일** 냉각 + 원인 분류·재검증·수동 해제). |
| `halt_reason` · `revalidation` | 2단계 중단 원인 분류(`시장 급락` / `신호 실패` / `체결·결측` / `기타`) · 재개 전 재검증 기록(`{passed, note, at}`) |
| `rules.resumeCooldownDays` | `10` (1단계 재개·2단계 냉각 공통). `stage2MinCooldownDays: 10` · `stage2RequiresHaltReason/Revalidation/ManualResume: true` · `appliesTo` · `costPct: 0.30` · `costSensitivityPct:[0.23,0.35]` · `breakevenAfterTp1` · `stagedEntry` |
| `frac_mode` · `frac_pct` · `segment_trades` · `segment_pf` | 단계 비중. **20% 정상 비중(`full`)으로 시작**해 완료(종료) 20건 이상 & PF < 0.90이면 10%(`low`)로 축소, 이후 PF ≥ 1.10이면 20%로 복귀(0.90~1.10 유지 · 전환 후 최소 10거래일 유지 · 재개 시 20% 리셋). |
| `snapshot_id` | 이 상태가 속한 스냅샷 ID — `data.js` · `data.json` · `manifest.json` 공통 ID 와 같아야 하며 다르면 게시 검증에서 거부됩니다. |
| `resume_guard` | `{blocked, reason, required_date, latest_observation_at}` — 최신 관측이 기준일보다 낡았으면 재개·운영 고점 리셋을 차단하고 `resume_blocked` 전이를 남깁니다(`stale_quotes`). 2단계 재개는 `cooldown` · `halt_reason_missing` · `revalidation_required` · `stale_quotes` 중 미충족 사유를 기록합니다. |
| `transitions[]` | 상태 전이 감사 로그(최근 40건): `state_init` · `stage1_trigger` · `stage1_resume` · `stage2_trigger` · `stage2_manual_resume` · `resume_blocked` · `frac_expand` · `frac_shrink`. |

`payload.riskState`로 평가 입력을 넘길 수 있습니다(선택): `{asOf:"YYYY-MM-DD", equity:지수(시작 100), closedTrades:[{retPct}], manualResume:true, reasonCategory:"시장 급락", revalidation:{passed:true, note:"..."}}`. 2단계 수동 재개는 **냉각 10거래일 경과 + `halt_reason` 분류 + `revalidation.passed===true` + 신선한 시세 + `manualResume`**을 모두 만족해야 반영됩니다. 초기 상태는 고점 `null`(미개시), `halt_state:"normal"`, `frac_mode:"full"` · `frac_pct:20`, `resumeCooldownDays:10`입니다. Track B는 **관찰 트랙 (EXP-001 기각) · 매수 금지 · 파이프라인 검증 전용**입니다.

### `backtest.portfolioSim` — 2×2 · 민감도 · 동점 통계 (2026-12-20)

`work/bt/sim_portfolio.py v2` · `work/bt/out/sim_portfolio_v2.json`의 실측값을 그대로 옮깁니다: `grid2x2`(리셋 O/X × 절반 비중 O/X, 2년·최근 6개월) · `sensitivity`(1단계 -8/-10/-12% × 재개 3/5/10일 9조합) · `tieBreakStats`(점수 동률·경계 4·5위 처리) · `tieBreakComparison`(새 키 vs 기존 키) · `limits`(2단계 발동 0회·섹터 미적용 등). **본안(`consensus:"reset_full"`) = 리셋 O · 20% 고정 시작(실전 PF < 0.90 & 종료 20건 이상 시 10% 전환 → PF ≥ 1.10 시 20% 복귀) · 2×2 실측 +71.47% / MDD -10.55%**(리셋 O·20% 고정 칸 기준, 실전 전환 규칙은 그 칸에 포함되지 않은 안전장치). 화면은 `성적표` 탭의 `#portfolioSimCard`, `원칙·검증` 탭의 리스크 규칙 카드에 표시됩니다.

### 미니앱 미러 동기화
```bash
python3 tmp/stock-deploy/tools/sync_miniapp.py   # 배포본 → mini-apps/krx-swing (PIN·data-wide·제목 등 미니앱 변형 유지)
mini-app update <id> --file mini-apps/krx-swing/index.html --seen <marker>
```
`update_data.py`가 data.js · data.json · manifest.json을 `mini-apps/krx-swing/`까지 같은 내용으로 복사합니다. 미니앱 플랫폼은 css/js/png/svg 등만 업로드하므로 data.json · manifest.json은 폴더 미러에만 있고 페이지는 `data.js`(내장 manifest 포함)를 읽습니다.

## 13) 2026-12-22 개선판 — 필드 · payload 추가 사항

### 비용 · 손절 · 냉각
- `tools/v4_metrics.py`: `COST = 0.30` (세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p), `COST_SENSITIVITY = (0.23, 0.30, 0.35)`, `COST_BREAKDOWN`, `TP1_PCT = 5.0`, `BREAKEVEN_EXIT_BASIS = "close"`, `BREAKEVEN_BUFFER_PCT = 0.0`, `BREAKEVEN_BUFFER_OPTIONS = (0.0, -1.0)`. `winrate()`는 1차 +5% 절반 익절 → 잔여 종가 본절 이탈 버퍼 손절 규칙으로 계산합니다.
- `backtest.costStress`에 `costPct 0.30`(A PF 0.909 · B PF 1.287 · ev B 0.923) · `0.35`(A PF 0.895 · B PF 1.269 · ev B 0.873) 행 추가. 2년 백테스트 표는 0.23% 기준값을 유지하고 라벨에 현행 가정을 병기합니다.

### 픽 새 필드
| 필드 | 뜻 |
|---|---|
| `firstTakeProfit.remainingStop` | `{mode:"breakeven_close", exitBasis:"close", bufferPct:0, price:계획가, options:[0,-1], note}` — 1차 +5% 절반 익절 후 잔여 절반 손절선(종가 본절 이탈) |
| `stagedEntry` | `{legs:[{step:"1차",weight:"50%"}, {step:"2차",weight:"50%",when:"-3~4% 눌림·지지 확인, 손절선 이탈 시 금지"}], secondZoneLow:계획가×0.96, secondZoneHigh:계획가×0.97, forbidIf, rule}` |
| `trackBSignal` | Track B 픽만 (`C + KOSPI 20일선 상회 필터 · 모의 관찰`): `{elapsedDays(1~20), elapsedBand("1~10일"/"11~20일"), accumBarsLast20[], rsi14, rsiGrade("가점(RSI<30)"/"참고(RSI 30~35)"/"참고 없음(RSI≥35)"), rsiRole("가점"/"참고"/"없음"), rsiBonus, cmf20, cmfPositive, atr14Pct, tv20Eok, tv20Band("100억 미만(제외)"/"100~500억(우선)"/"500억 초과(허용)"), passed[], failed[], rule}` — 필수 4종은 매집봉 경과일 1~20 · CMF(20)>0 · ATR(14)≤5% · 거래대금 100억↑, **RSI(14)는 passed/failed에서 빠지고 가점·참고 태그로만 기록** |
| `profitStale` · `profitAsOf` · `profitStaleDays` | 재무 조회 실패 시 `profitStatus:"확인 불가"` + 직전 정상 확인일(`profitAsOf`) + 조회일 기준 경과 일수(`profitStaleDays`, 정수) · 직전 값을 현값처럼 다루지 않음을 표시 |
| `tracks.B.mode` · `modeNote` · `historyNote` · `signalName` | `"모의 관찰"` 운용 모드 · 모드 설명 · 정직한 이력(2026-07~11 PF 0.342) · 신호 이름 |
| `tracks.B.gate` · `market.kospiRegime` | KOSPI 시장 국면 게이트 `{index:"KOSPI", asOf, close, sma20, above20Sma, diffPct, label, status, rule, note, source}` — `above20Sma`면 `status:"진입 허용"`, 하회면 `"관망(신규 진입 보류)"`(모의 관찰 기록은 유지), 자료 부족은 `"확인 불가(신규 진입 보류)"`. `work/quant/data/index_hist.json` KOSPI 일봉으로 `v4_metrics.kospi_regime()`가 계산 |
| `tracks.B.selection` | `{topN:5, sort:"4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑", sortKeys:[...], note}` — 하루 중앙값 18건(최대 81건) 점수 풀에서 TOP 5 선별 규칙 |
| `eligibility` | `{status:"통과"|"제외"|"확인 불가", excluded, reasons[], missing[], checks{nameRule,endType,tradable,marketStatus,managed,investmentWarning,investmentRisk,delisting,universeAsOf}, asOf, source, rule}` |

### `classification.json` (선택) — 제외 분류 확인값
`work/quant/data/classification.json`: `{"asOf":"YYYY-MM-DD","source":"...","items":{"005930":{"managed":false,"investmentWarning":false,"investmentRisk":false,"delisting":false,"asOf":"...","source":"..."}}}`. payload에 `classification` 객체를 넣어도 `update_data.eligibility.merge_classification()`이 누적합니다. 넣지 않으면 모든 후보가 `확인 불가`(통과 금지)로 표시되고 `manifest.warnings`·`coverage.eligibility.unverified`에 기록됩니다.

### `morning` — 08:52 로그 정규화
- `morning.checks[]`: `preOpenStatus`("ok"|"unavailable") · `preOpenObservedAt` · `source`. 예상체결가 없거나 09시 이후 값이면 `preOpen:null` · `gapPct:null` · `verdictA/B:"확인 불가"`. 대체값 필드를 가진 항목도 `unavailable` 처리.
- `morning.open902[]`: `kind:"open_0902"` · `source:"확정 시초가(09:02)"` · `openObservedAt:"09:02"` · `open` · `gapPct` — 08:52 로그와 합치지 않음(화면 별도 카드).

### 보유 JSON 백업/복원 (화면 전용 · 저장소 밖)
- 백업 파일: `{app:"krx-swing-holdings", version:1, exportedAt, count, checksum:"fnv1a32:...", items:[{id,name,code,track,buyPrice,qty,buyDate,target,stop,manualPrice,addedAt}]}`. 체크섬은 `items`의 `JSON.stringify` 결과에 대한 FNV-1a 32bit(전용 구현 — 미니앱은 SHA-256 모듈을 상단과 함께 제거하므로 sha256 을 재사용하지 않음).
- 복원: 버전·필수 필드(name·code 6자리·buyPrice>0·qty>0·buyDate)·count·체크섬 검증 → 통과 시에만 ‘복원 적용’ 버튼 표시(이미 적용 전 확인) → 기존 보유는 `krx-holdings-backup-v1`에 보관 후 교체. 손상·부분 손상이면 기존 `krx-holdings-v1` 유지.

## 14) 2026-12-22 2차 — KRX 휴장일 달력 · profitStaleDays · Track B `모의 관찰` 전환

실측 보고서 `documents/krx-swing/matrix-2026-12-22.md` 반영분.

### KRX 휴장일 달력 (`tools/update_data.py`)
- 버전: `KRX_CALENDAR_VERSION = "krx-2026-2027-v1"` · 범위 `KRX_CALENDAR_YEARS = (2026, 2027)`.
- `KRX_HOLIDAYS`: 2026-12-25(성탄절) · 2026-12-31(연말 휴장 · KRX 2026-12-17 안내) · 2027-01-01(신정) + 2027년 법정 공휴일·대체공휴일 (설날 연휴 2/6~8 · 대체 2/9 · 삼일절 3/1 · 노동절 대체 5/3 · 어린이날 5/5 · 부처님오신날 5/13 · 현충일 6/6 · 제헌절 대체 7/19 · 광복절 대체 8/16 · 추석 연휴 9/14~16 · 개천절 대체 10/4 · 한글날 대체 10/11 · 성탄절 대체 12/27 등 — 우주항공청 2027년 월력요항 기준).
- 2026년은 판정에 필요한 연말 구간(12-25·12-31)만 수록. 임시공휴일·선거일·2027-12-31 연말 휴장(관례상 휴장, 공고 전)처럼 확정되지 않은 휴장은 세트에 넣지 않았고 바꿀 때 **manual update 필요**.
- `KRX_SPECIAL_OPEN = {"2027-01-04": "10:00"}` — 증시 개장식 1시간 연기(정규장 10:00~15:30). `manifest.krxSpecialOpen` · `data.meta.krxCalendar.specialOpen`에 노출.
- `_weekdays_after(d0, d1, warnings=None)` / `_add_business_days(date_str, n, warnings=None)`: 주말과 `KRX_HOLIDAYS`를 건너뜁니다. 예) 2026-12-30 관측 → 2027-01-01 `staleBusinessDays` 0 · 2027-01-04 1 · 2027-01-05 2(`stale`), `_add_business_days("2026-12-30", 1) = "2027-01-04"`.
- 범위 밖 연도가 범위에 들어가면 임의 추정 대신 `calendar_out_of_range: KRX 달력(krx-2026-2027-v1) 범위 밖 연도 … — 휴장일 미반영(추정), manual update 필요` 경고를 `manifest.warnings`에 남깁니다.
- `update_data.py ... --no-recover`: 정적 마이그레이션(`tools/migrate_1222_trackb.py`)으로 `data.js`를 먼저 고친 뒤 재공개할 때만 쓰는 옵션(활성 포인터로 되돌리는 `recover_snapshot`을 건넌다).

### `profitStaleDays`
- `v4_metrics.profit(code, cache, state, today=None)` → 실패 시 `detail.staleDays`(직전 정상 `asOf`부터 `today`까지 경과 일수, 정수, 음수는 0 · 직전 정상 없으면 `None`).
- `v4_metrics.attach(data, base_date=None, verbose=True, today=None)` → 픽의 `profitStaleDays`에 기록(확인 불가일 때만, 정상이면 삭제). `profitStatus`는 계속 `"확인 불가"`.
- UI(`app.js` `profitBadge`): `확인 불가 · 직전 정상 N일 전(YYYY-MM-DD)` — 표(compact)에서는 ⚠ 아이콘만, title에 상세.

### Track B — `C + KOSPI 20일선 상회 필터 (모의 관찰)`
- `v4_metrics.signal_tags(h)`: 필수 4종 `매집봉 경과일 1~20` · `CMF(20)>0` · `ATR(14)≤5%` · `거래대금 100억↑`만 `passed/failed`에 넣고, RSI(14)는 `rsiGrade/rsiRole/rsiBonus` 태그로만 남깁니다(가점(RSI<30) · 참고(RSI 30~35) · 참고 없음(RSI≥35)).
- `v4_metrics.kospi_regime(base_date=None, rows=None, index_path=None, window=20)`: KOSPI 종가 vs 20일 단순이동평균 (`work/quant/data/index_hist.json`). `above20Sma=True` → `status:"진입 허용"` / `False` → `"관망(신규 진입 보류)"` / 자료 부족 → `"확인 불가(신규 진입 보류)"`.
- `v4_metrics.apply_track_b_profile(data, regime=None)`: `market.kospiRegime`과 `tracks.B`의 `mode("모의 관찰") · modeNote · historyNote · signalName · rule · ruleText · gate · selection`을 채웁니다. `attach()`가 매 실행마다 호출.
- `tracks.B.rule`: `{target:10, stop:7, hold:15, gapBan:2, atrFilter:5, valueFilter:"100억↑ (100~500억 우선 · 500억 초과 허용 · 구간 태그 분리)", signal:"매집봉… + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑", rsi:"가점·참고 태그 (RSI(14)<30 가점 · 30~35 참고 · 필수/제외 조건 아님)", gate:"KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 신규 진입 · 하회 시 관망(신규 진입 보류)"}`.
- `tracks.B.selection`: `{topN:5, sort:"4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑", sortKeys:["score.total","value20","code"], note}` — 하루 중앙값 18건(최대 81건) 점수 풀의 TOP 5 선별 규칙.
- `tracks.B.historyNote`: 2년 n=9,618 · 승률 59.1% · 평균 +0.44% · PF 1.170(왕복 0.30% 차감) · **2026-07~11 PF 0.342** · 상회 PF 1.243 vs 하회 0.882.
- UI: 상단 모드 스트립(`#modeStrip` — `모의 관찰` 배지 + 국면 게이트 상태), Track B 카드 머리 `모의 관찰` 배지 + `Track B 신규 진입 게이트 · KOSPI 20일선` 박스, 시장 국면 카드 게이트 박스, `원칙·검증` 탭 규칙 카드·비교표·manifest 카드(KRX 달력) 갱신.
- 정적 마이그레이션: `python3 tmp/stock-deploy/tools/migrate_1222_trackb.py` → `python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload_empty_1222.json --no-v4 --no-charts --no-recover`.

### 남은 한계
- KOSPI 국면 게이트는 `work/quant/data/index_hist.json`(2026-12-07까지)에 의존 — 일봉 캐시가 갱신되지 않으면 낡은 지수로 판정되므로 일일 파이프라인에서 index_hist 갱신이 필요합니다.
- 관리종목·투자경고·투자위험·정리매매 분류는 무료 소스에서 수집 불가(HTTP 403) → `eligibility`는 계속 `확인 불가`(KRX KIND·data.krx.co.kr 연동 또는 `classification.json` 확인값 필요).
- 15:30 이후 NXT(대체거래소) 가격 혼입 차단은 데이터 수집단 전제이며 이 저장소 코드만으로 강제되지 않습니다(종가 고정 원칙만 표시).
- 임시공휴일·선거일·2027-12-31 연말 휴장은 KRX 달력에 미반영 — 지정·공고 시 `KRX_HOLIDAYS` 갱신(manual update) 필요.

## 15) 2026-12-22 3차 — 전면 감사 P0·P1 TOP 5 반영 (매수 금지 · 파이프라인 검증 전용)

- `data.verification` = `{status:"rejected", banner:"[매수 금지 · 파이프라인 검증 전용]", trackBLabel:"관찰 트랙 (EXP-001 기각)", asOf:"2026-12-22", summary, rejected:[EXP-001~006], frozen:[OBS-001, OBS-002], pending:[EXP-007 KIS 보류], ohlcvConclusion, source:"documents/krx-swing/experiments.md", rule}` — `v4_metrics.apply_verification(data)`가 모든 실행에서 강제로 세팅하고 `tracks.B.role/roleLabel = "관찰 트랙 (EXP-001 기각)"`도 함께 맞춥니다. **2026-12-25: experiments.md(2026-12-22 실측 기각)와 정합 — EXP-006(OpenDART PEAD)을 pending → rejected 로 옮기고 pending 은 EXP-007 만 남깁니다.** `tracks.B.entryStatus`(게이트 상회)는 `"국면 게이트 상회 · 검증 전용(매수 금지)"` 로 표기합니다(`gate.status:"진입 허용"` 는 로직·테스트 호환으로 유지, 화면은 `진입 허용(검증 전용 · 매수 금지 · 모의 관찰 기록)` 처럼 함께 표시).
- `validate_snapshot` 신규 거부 항목: `verification.banner` 누락·불일치, `tracks.B.roleLabel`이 구버전 `주력 후보`, `tracks.B.entryBlocked`↔국면 게이트 불일치, `meta.closeObservedAt`≠기준일 15:30, `picks.close`↔hist 15:30 확정종가 불일치(>0.5% · ≥15%는 `비정상 급등(시간외·NXT 가격 혼입 의심)`), `intraday` 기준일 < `baseDate` 또는 `intraday.asOf`가 정규장 밖인데 rows 존재, `quotes.source=="intraday"`가 정규장 밖 관측을 대표, `morning.open902.openObservedAt` HH:MM 누락 또는 개장 시각보다 이름.
- `v4_metrics.hist` 반환에 `valid · issues · repaired · provisional · invalid · suspectLast · suspectReason` 추가: 음수/0 가격 → 봉 제외 + `valid=false`(신호 `확인 불가` · 승률 `None`), 중복 날짜 → 마지막 봉만 유지, 날짜 역순 → 오름차순 정렬, 7열 `P`/장중 진행 봉 → 잠정치 격리, 마지막 봉 거래량 ≥ 3.0×직전 20봉 평균 & (고가−종가)/종가 ≥ 2.0% → `suspectLast` 경고(`trackBSignal.status="주의"`). `series_for` 불일치 시 `closeMismatch` + `valid=false` → `pick.dataIntegrity={status:"확인 불가", issues}` · B `trackBSignal.status="확인 불가"`.
- `eligibility.classify_pick(pick, universe=None, extra=None, today=None)`: `CLASS_MAX_AGE_DAYS = UNIVERSE_MAX_AGE_DAYS = 7`(달력일, `asOf` 미기재·미래·형식 오류·7일 초과 → `확인 불가` + `missing`에 `classificationExpired`/`classificationAsOf`/`universeExpired`/`universeAsOf`). `enforce_eligibility(data)`: `제외` 픽은 `tracks.*.picks`에서 제거(순위 재번호 · `excludedByEligibility` · `data.eligibilityFilter.removed`에 누적), `확인 불가` 픽은 `entryBlocked=true · eligibilityBlocked=true · entryBlockedReason` — `attach_eligibility(..., today=None)` 반환에 `removed · entryBlocked` 추가.
- `apply_track_b_profile`: 국면 게이트 하회·확인 불가 시 `tracks.B.entryBlocked=true · picksExposed=false · status="관망(신규 진입 보류)" · statusLabel="관망(신규 진입 보류) · 신규 진입 TOP 5 비노출(모의 관찰 기록은 보관)"`, 픽에 `marketGateBlocked` 표시(픽 목록 자체는 보관 · 상회 복귀 시 플래그 해제). UI `renderTrackB`는 `gateBlocked(gate)`면 `.picks-tbl`·`.pick` 카드를 그리지 않고 `#trackBGateLock` 관망 안내만 표시.
- `update_data.normalize_morning`: 확정 시초가로 판별된 항목은 `checks`에서 빼고 `morning.open902`로만 이동(이중 카운트 없음 · `openObservedAt`/`source` 실제값 보존 · `openTime` 기록 · `comp.moved`). `KRX_SPECIAL_OPEN`(2027-01-04 `10:00`) 반영으로 동시호가 임계와 `open902` 카드 제목(`10:00 시초가 확정 재확인`)을 동적화.
- 정적 마이그레이션: `python3 tmp/stock-deploy/tools/migrate_1222_audit.py` → `python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload_empty_1222.json --no-v4 --no-charts --no-push --no-recover` (스냅샷·manifest·미니앱 미러 갱신) → `python3 tmp/stock-deploy/tools/sync_miniapp.py`.
- 테스트: `tests/test_pipeline.py` **94개** · `tests/test_ui.py` **112개** (Playwright 390px/1280px).

### 남은 한계 (3차 기준)
- `classification.json`·`universe_raw.json`(asOf 2026-12-07)가 7일을 넘겨 만료 → 현재 전 종목 `확인 불가` + `entryBlocked`(진입 차단) 상태. 신선한 분류·유니버스 원문이 들어와야 `통과`로 풀립니다.
- 2단계 수동 재개 직후 전역 고점을 리셋하지 않으므로, 전역 고점이 리셋되지 않은 상태에서 같은 자산이면 즉시 2단계 판정이 다시 나올 수 있습니다(정책 미변경).
- `hist` 잠정치 '의심' 플래그는 경고만 남기고 마지막 봉을 계산에 사용합니다(확정 전 수치면 다음 실행에서 자동 교정).
- 장중 현재가 점검(09:30·12:10·14:30)은 일시정지 상태이며 `intraday`는 비어 있습니다.

## 16) 2026-12-23 P1 3종 — 두 축 분리 · 성적표 민감도 · nextUpdateAt/expiresAt 분리

- `summary` 필드(매 `update_data.py` 실행마다 `build_summary()`가 새로 생성):
  - `nextUpdateAt`: 다음 자동 점검 예정 시각(`meta.nextRuns` 중 가장 이른 미완료 항목, 예 `2026-12-23T08:52:00+09:00`)
  - `expiresAt`: 데이터 신선도 만료 시각 = **기준일의 다음 KRX 매매거래일 저녁 재분석 예정 시각(17:55)**. 단 `nextUpdateAt`보다 최소 60분 뒤(`FRESHNESS_GRACE_MIN`). 근거: 기준일 종가 데이터는 다음 거래일 장 마감(15:30)까지 신선하고, 아침 점검(08:52)이 1회 실패해도 장중에 바로 만료로 뒤집히지 않음. `expiresRule`에 같은 설명을 저장.
  - `dataQuality`: `{status:"ok"|"partial"|"unknown", checked, total, label}` — 오늘 탭이 검사하는 Track B 관측 5종목의 제외 분류 확인이 끝났는가(진입 가능 여부와 다른 축).
  - `eligibility`: `{status:"blocked"|"wait"|"ok", eligibleCount, waitCount, reason}` — 검증 전용이면 `eligibleCount:0 · status:"blocked" · reason:"매수 금지 · 파이프라인 검증 전용"`. 아니면 필터(제외 분류·과열·눌림 대기·ATR>5%) 통과 수.
  - 화면: `#todayExam`은 두 축에서 파생 (`"데이터 검사 5/5 완료 · 진입 후보 0개"`). 진입 후보 0일 때 `"통과"` 단독 문구는 쓰지 않음. `nextUpdateAt`만 지나고 `expiresAt` 전이면 상태 4곳이 `data-state="delay"`(갱신 지연) · `#todayNext`는 `"HH:MM · 갱신 지연(신선도 유지)"` · `expiresAt`까지 지나면 4곳 동시 `expired`(만료).
- `history[]` 각 항목:
  - 픽에 신호 시점 진입 가능 필드 `entryMode`(즉시·분할 가능 / 눌림 대기) · `entryOverheated` · `eligibilityStatus` · `entryBlockedSignal`을 `snapshot_entry()`가 자동 기록.
  - `sensitivity`: `attach_cohort_sensitivity()`가 매 실행마다 계산 — 근거는 `morning.postReview`(다음 거래일 확정 종가) → `history.review.returns` → `quotes.close_price` 순. 근거가 없으면 만들지 않고 기존 값을 보존(화면 `미확인`).
  - 각 트랙: `avg · median · top{name,code,ret,contribution} · exTop1 · avgNet30 · avgNet35 · returns[] · entryRule · entry{eligibleN,waitN,unverifiedN,note}`. `top`은 평균 대비 |기여|가 가장 큰 1종목. `disclaimer` = `"ex-top1·중앙값은 민감도 진단용 — 실현 성적 대체값 아님."`
  - 정적 마이그레이션: `python3 tmp/stock-deploy/tools/migrate_1223_p1.py` → `python3 tmp/stock-deploy/tools/update_data.py tmp/stock-deploy/payload_empty_1222.json --no-v4 --no-charts --no-push --no-recover` → `python3 tmp/stock-deploy/tools/sync_miniapp.py`.
- 테스트: `tests/test_pipeline.py` **103개** · `tests/test_ui.py` **526개** (Playwright 390px/1280px).

## 되돌리기

```bash
git -C tmp/stock-deploy log --oneline -5          # 최근 갱신 확인
git -C tmp/stock-deploy revert <commit>           # 잘못된 갱신 되돌리기
git -C tmp/stock-deploy push origin main
```

## 17) 2026-12-25 — 종목·성적표 괴리 정리 · 12/24 정합성 (run_id 21 재공개)

### 원인
- **미니앱 실서비스 미동기화**: `update_data.py` 의 `MIRRORS` 는 로컬 소스 폴더(`mini-apps/krx-swing/data.js`·`data.json`·`manifest.json`)만 갱신하고 `mini-app update`(업로드)는 하지 않는다. 마지막 업로드가 12/23 09:23(`14661f9`)이라 개인·공유 미니앱 모두 r17(`2026-12-22` 기준, 12/23 09:07) 데이터를 계속 서빙 → 만료 표시, 종목 탭(12/22 Track B 5)과 성적표(12/22 A+B 10종목이 0.00%·비용후 -0.30%)가 어긋남. 12/23 저녁(r18)·12/24 아침(r19)·12/24 저녁(r20) 3회 반영 누락.
- **웹(r20) 내부**: 종목 탭이 Track B 5종목(`검사한 종목`, 가나다순)만 표시하고 Track A 는 `자세히 → 비교 종목 5개`에 숨어 있음 · 성적표 기본 선택이 최신 기준일(12/24, 평가 전)이라 현재 추천 종목이 0.00%/-0.30%·진행중으로 보임 · `tracks.B.statusLabel`/`baseStatusLabel` 이 `12/21 종가 기준 TOP 5 재계산…` 로 고정(`apply_track_b_profile` 이 `baseStatusLabel` 을 갱신하지 않아 payload 라벨이 덮임) · `attach_cohort_sensitivity` 가 `evalDate` 없는 과거 review 에 오늘(`baseDate`)을 평가일로 붙여 history 12/22 민감도 `evalDate: 2026-12-24` · 12/23 추천 중 빠진 8종목 `quotes` 가 12/23 17:57 수집값(시간외) 그대로 `12/23 장 마감 시세` 로 잔존.

### 변경
- `app.js` · `index.html` · `style.css`
  - 종목 탭 = **`2026-12-24(목) 기준 · 검증용 추천 목록`** — `Track A TOP 5`(비교 관찰군 · 손절 -5%) / `Track B TOP 5`(관찰 트랙 · 손절 -7%) 분리. 각 행에 `신규/유지` 배지(직전 기준일 history 픽과 종목코드 비교), `기준가 12/24 종가 (+등락률)`, `다음 거래일 12/28(월) 확인` 표시. 펼치면 기준가·목표·손절·다음 거래일 08:52·시초가 금지가(20,895원(+5%) 등)·기준일. Track A 전용 상태 문구(`simplePickStatusA/WhyA`)로 ATR 5% 초과 `출렁임 커서 제외`(Track B 필터 문구) 오용 제거.
  - 성적표 = 기본 선택을 **직전 평가 완료 기준일(12/23 → 12/24)** 로. 헤더 `📅 직전 추천(12/23(수) → 12/24(목)) 성적` + 역할 안내(`지금 기준 12/24 추천 목록은 종목 탭`) · 표 제목 `12/23(수) 추천 종목 → 12/24(목) 확정종가 기준 성적`. 평가 전 기준일(12/24)은 수익률 `—`·판정 `평가 전`·KPI `—`(0.00%/-0.30% 오해 제거)과 안내 문구. KPI Track B 역할 배지 줄바꿈(390px 7px 넘침 수정).
  - 라벨: 오늘 탭 링크 `검증용 추천 목록 10종목 보기 ›` · `자세히 → 비교 종목 5개` → `Track A·B 상세 카드`(점수·근거·교체 이력·종목 조회).
- `tools/v4_metrics.py`: `apply_track_b_profile` 이 새 기준일 `statusLabel`(관망 라벨 제외)을 받으면 `baseStatusLabel` 도 갱신.
- `tools/update_data.py`: `attach_cohort_sensitivity` 의 review 경로에서 `evalDate` 가 비면 `base`(오늘) 대신 `_add_business_days(date, 1)`(다음 거래일) 사용.
- `tools/migrate_1225_sync.py`(신규): B 라벨 12/24 정정 · history 12/22 `evalDate=2026-12-23` · 12/23 `evalDate=2026-12-24` · 12/23 추천 중 빠진 8종목 quotes → 12/24 15:30 정규장 확정종가(정본 §2: AP위성 13,950 · 삼표시멘트 7,180 · 동원산업 40,500 · 고려아연 981,000 · LG 108,100 · DL이앤씨 51,200 · 현대해상 45,150 · HL만도 46,200).
- 재공개: `python3 tools/migrate_1225_sync.py` → `python3 tools/update_data.py payload_empty_1222.json --no-v4 --no-charts --no-push --no-recover` → **run_id 21 · snapshot_id `20261225T104401-r21-38e849`** · `baseDate` 2026-12-24 유지 · `expiresAt` 2026-12-28 17:55.
- 미니앱: `tools/sync_miniapp.py` → `mini-app update` 개인 `07d1b026-487a-4f8b-b247-59bb234c3f49` · 공유 `4371e02d-3ac3-4b74-9979-e1b670cae753`(공유용 빌드: 제목·`#shareNotice`·`fetchManifestCheck` 비활성·`quotes[049630]` 제거 유지). 두 앱의 `krx-lastgood-v1`(r17, 12/22 스냅샷) 캐시 값 제거 — 열면 새 스냅샷으로 다시 저장.
- 검증: `python3 tests/verify_1225_sync.py` **326/326 PASS** (웹·개인 미니앱·공유 미니앱, 390×844 다크/라이트·크게, 가로 넘침 0, 콘솔 에러 0). 스크린샷 `downloads/swing-1225-*.png`.
- 기존 테스트: `tests/test_pipeline.py` 7건 실패는 이번 변경 전(HEAD)과 동일(12/24 데이터로 바뀐 뒤의 픽스처 날짜·값 어긋남). `tests/test_ui.py` 는 이전 60대 4탭 구설계(종목 5개) 기준이어서 새 설계로 미갱신.
- **남은 일**: 아침·저녁 스케줄 `action.md` 에 미니앱 업로드(`mini-app list` 로 seen 확인 → `mini-app update`) 단계가 없어 12/28 실행에서 같은 누락이 재발할 수 있음.


## 18) 2026-12-25 — 가격 수집 전환: 네이버 일봉 → 네이버 분봉 15:30 정규장 OHLCV

### 배경
- 2026-12-24 저녁 실측: 네이버 금융 일봉(fchart `timeframe=day` · `api.finance.naver.com/siseJson.naver`)의 **시가만** KRX 09:00 정규장 시가와 같고 **종가·고가·저가·거래량은 당일 시간외 단일가(15:40~) 체결을 포함**한다(예: 12/23 삼성전자 정규장 180,800 vs 일봉 182,300). 정규장 확정 종가는 네이버 분봉 1분의 15:30 가격이다.
- 12/24 저녁에는 12/16~12/24 7거래일 중 유니버스 후보 1,268종목만 일회성 스크립트(`fetch_minute_1224.py`·`apply_regular_1224.py`)로 복원했다. 이번 작업으로 **자동 수집 파이프라인 자체를 분봉 15:30 정규장 기준으로 전환**했다.

### 변경 (코드만 — data.js·미니앱 데이터 무변경, run_id 21 유지)
- `tools/minute_regular.py`(신규): 네이버 분봉 `timeframe=minute` item 파싱 → 정규장(09:00~15:30) 일별 bars, hist 봉 덮어쓰기(순수 함수), `work/quant/data/hist_source.json` 태그 관리.
  - 봉 공식: **시가=네이버 일봉 시가 · 고가/저가=분봉 09:00~15:30 최고/최저(정규장 시가 포함) · 종가=분봉 15:30 · 거래량=분봉 15:30 누적거래량**.
  - 캐시: `work/quant/data/minute_regular/{코드}.json`(기존 `minute_1224/` 복사 + 라이브 재조회 병합 — 분봉 창이 롤링으로 밀려나도 12/16 보존).
- `tools/add_charts.py`: `naver_chart()` 가 일봉(60일) 위에 최근 봉을 분봉 정규장 OHLCV로 덮는다(`_naver_daily_chart` 분리). 분봉 조회 실패 시 일봉 그대로 → 종가 불일치로 차트 기록 보류(조용히 시간외 종가 차트를 쓰지 않음).
- `tools/v4_metrics.py`: `hist()` 에 `lastBarSource`·`suspectSuppressed` 추가. 마지막 봉이 `minute_1530`(분봉 15:30 정규장 확정)이면 '잠정치 의심'(거래량 3배↑·윗꼬리 2%↑) 경고를 억제하고 근거만 `dataIntegrity.suppressedNote`에 남긴다 → 12/24 비에이치(090460, +22.76%·거래량 26배) 오경보 해소. 분봉 태그가 없는 봉은 종전대로 경고.
- `tools/update_data.py`: `build_price_source()` — 기준일 픽의 봉 출처를 `pick.priceSource`·`manifest.priceSource` 로 기록. `daily_afterhours_fallback`·`minute_incomplete`·`minute_open_first` 는 `manifest.warnings` 경고. `DATA_SOURCES` 문구 갱신. `normalize_morning()` 노트 멱등화(재실행마다 `08:52 예상체결가 미수신…` 안내가 덧붙던 버그 수정).
- `work/quant/fetch_incr.py`(재작성): 일일 증분 수집 = 일봉 append(새 날짜) + 분봉 15:30 정규장 덮어쓰기 + 태그·경고(종료 코드 5) + index_hist 갱신. `--dry-run`·`--skip-daily`·`--dates`·`--codes`.
- `work/quant/apply_regular_minute.py`(신규): hist 에 분봉 정규장 OHLCV (재)적용/검증 CLI. `--dry-run`·`--compare-daily`(네이버 일봉 시간외 종가 대조).

### 봉 출처 태그 (`work/quant/data/hist_source.json`)
| 태그 | 의미 | 동작 |
|---|---|---|
| `minute_1530` | 분봉 15:30 정규장 확정 OHLCV | 정상 |
| `daily_afterhours_fallback` | 분봉 조회 실패·미수신 | 기존 일봉 값 유지 + **경고** |
| `minute_incomplete` | 분봉에 15:30 봉 없음(중간에 끊김) | 덮지 않음 + **경고** |
| `minute_open_first` | 일봉 시가가 없어 분봉 첫 체결가로 시가 대체 | **경고** |
| `prior_unconverted` | 분봉 보관 기간(약 6거래일) 이전 | 손대지 않음 · 한계 표기(limitNote) |

- 이미 `minute_1530` 으로 검증된 봉은 재조회가 실패해도 유지(`keptPrev`).
- 날짜별 `days[YYYYMMDD]` 에 `minute_1530`/`fallback`/`incomplete`/`openFirst`/`missing`/`keptPrev` 코드 목록, `window{from,to,days}`, `priorUnconvertedBefore`, `limitNote` 저장.

### 2026-12-24 실측 검증 (라이브 재조회 · 1,348 hist 종목)
- 분봉 15:30 정규장: **1,342종목 minute_1530** (유니버스 후보 1,267 = 12/24 복원분과 **차이 0행 same**, 나머지 75 = 유니버스 밖 우선주·ETF 등이던 봉을 정규장으로 교정).
- `hist종가 = 분봉 15:30` **1,342/1,342 · 불일치 0** / 네이버 일봉(시간외) 종가 ≠ 정규장 **1,156종목** / 우연 일치 186 / **시간외 혼입(hist=일봉≠분봉) 0건**.
- 폴백 3(000490·020560·348370 — 12/24 무거래 0원 봉), 15:30 봉 없음 3(003800·03473K·054800 — 15:18~15:19 마지막 체결, 값 유지·경고).
- dry-run 재발행(로컬 사본 · `--no-push`)에서 `manifest.priceSource.baseDateTag = minute_1530`, `warnings` 에서 비에이치 잠정치 경고 사라짐(잔여: 12/24 08:52 예상체결가 미수신 10종목). data.js `pick.close` 10종목 ↔ hist 불일치 0, `validate_snapshot` 오류 0.
- **run 21 대비 차이(사유 명시)**: 유니버스 밖 75종목의 12/16~12/24 봉이 정규장으로 교정되면서 `market.breadth` 가 above20 789→788 · above60 702→700 · above200 336→335 (64.9/57.8/27.7% → 64.9/57.6/27.6%) 로 아주 조금 바뀐다(다음 rebuild 때 반영). 추천 10종목·지수·성적표·quotes 는 불변.
- 실제 `fetch_incr.py` 전체 실행(12/25): 1,348종목 · 일봉 새 봉 0 · 분봉 변경 0행 · 실패 0 · 148초(일봉+분봉 2요청/종목, workers 14). 태그 경고 142행(7거래일 합계, 대부분 무거래 저유동 종목 · 유니버스 후보는 극소수).

### 테스트
- `tests/test_pipeline.py` **103/103** (12/24 데이터로 바뀐 뒤 실패하던 7건을 픽스처 기준 동적 기대로 정리).
- `tests/test_minute_regular.py`(신규) **17/17** — 분봉 파싱(정규장만·15:30 누적), 봉 덮어쓰기, incomplete 시 미덮기, 이전 검증 봉 유지, fallback 태그, `hist_source.json`, 잠정치 경고 억제, `manifest.priceSource` 경고, `naver_chart` 보정, `normalize_morning` 멱등.
- `tests/verify_1225_sync.py` **326/326**.

### 한계
- 네이버 분봉 API는 `count` 와 무관하게 **최근 약 6거래일(롤링)** 만 돌려준다 → 그 이전 봉은 네이버 일봉 그대로(시간외 포함, `prior_unconverted · limitNote`). 하루라도 수집을 건너뛰면 그 전날은 되돌릴 수 없어, 매 거래일 저녁 반드시 수집해야 한다(캐시 `minute_regular/` 는 만료 전에 받아 둔 날짜를 보존).
- 15:30 봉이 없는 저유동 종목은 덮지 않고 `minute_incomplete` 경고(47건 중 43건은 값이 같음 · 4건만 일봉 값과 차이).
- `hist_source.json` 은 sweep 실행 시점 기준이다 — 12/16 은 79종목(구 12/24 복원 대상 밖)이 fallback.

## 19) 2026-12-25 (2차) — 성적표 오염 구간 분리 태그 · EXP-006 기각 정합 · 구버전 문구 정리

`documents/system-audit-2026-12-25.md` 우선순위 1~3 실행분(사용자 승인 "1~3번 문제여부 확인 후 바로 진행해요").

### 배경
- 12/24 데이터가 10:44(r21)에 발행된 뒤 12:21 커밋 `83c448b`(분봉 15:30 정규장 전환)가 들어와, 다음 3건이 화면에 그대로 남아 있었다 — `manifest.priceSource` 없음 · 비에이치(090460) '잠정치 의심' 오경보 · `morning.checks[].note`의 "08:52 예상체결가 미수신…" 3중 반복.
- `history` 11일치 중 평가 79행(평가 완료 8일)이 두 가격 기준을 섞고 있었다 — **11/27~12/22 기록(평가 59행 + 12/21·12/22 review 20행 = 79행)은 시간외 단일가가 섞인 네이버 일봉 종가**, **12/23~ 정규장 15:30 분봉 확정 종가**(data 실측: 12/23·12/24 `pick.close` = hist 분봉 종가 일치, 12/21·12/22는 불일치). 11/27~12/7 Track B 는 2026-12-22 개편 전 구 규칙 픽.
- `verification.pending` EXP-006 이 `experiments.md`(2026-12-22 실측 기각)와 어긋났고, `tracks.B.entryStatus="진입 허용"` 이 `[매수 금지]` 배너와 병기돼 충돌로 보였다.
- `weekly` 가 2026-12-04 옛 주간 총평(구 규칙·시간외 포함 일봉 기준)으로 고정 노출, `quotes` 58개 중 27개(12/01~12/10 장중가 · `049630` 포함)가 오래된 값으로 남아 있었다.

### 변경
- `tools/update_data.py`: `tag_history_basis()` · `tag_performance_basis()` — 매 실행마다 `history[]` 각 항목·`tracks.A/B`·`review` 에 `priceBasis`(`minute_1530` | `daily_after_hours` | `mixed`) · `ruleEpoch`(`legacy` | `verify_1222`) · 라벨을 단다(`PRICE_BASIS_MINUTE_FROM="2026-12-23"` · `RULE_EPOCH_VERIFY_FROM="2026-12-21"`). `backtest` · `walkforward` 에 `priceBasis="daily_after_hours"` · `priceBasisLabel` · `priceBasisNote`. `attach_cohort_sensitivity()` 는 `history[].priceBasis` 가 `daily_after_hours` 면 `sensitivity.priceBasis` 문구를 `"{d} 시간외 포함 일봉 종가 → {ev} 시간외 포함 일봉 종가 (… · 정규장 확정 종가 아님)"` 으로 쓰고 `priceBasisTag` 를 남긴다.
- `tools/v4_metrics.py`: EXP-006 을 `pending` → `rejected` 로 옮김(pending 은 EXP-007 만). `tracks.B.entryStatus`(게이트 상회) = `"국면 게이트 상회 · 검증 전용(매수 금지)"` (`gate.status` 는 로직·테스트 호환으로 `"진입 허용"` 유지). `winRate1y.priceBasis="daily_after_hours"` · `priceBasisNote` 추가.
- `tools/migrate_1225_p0.py`(신규, 1회성·멱등): 위 태그 + 오래된 `source:intraday` quotes 27건 제거(12/01~12/10 — 대표가 장중가면 `close_price` 가 함께 있어도 제거) + `weekly.stale=true` · `staleLabel` · `staleNote`.
- `tools/sync_share_miniapp.py`(신규): 개인 미니앱 → 공유용 미니앱 빌드(제목·공지·`fetchManifestCheck` 비활성·`quotes[049630]` 제거·개인정보 0건 확인).
- `app.js` · `index.html`(무변경) : 성적표 기준 배지(`#histBasisPill`·`#histEpochPill`·`#histBasisWarn`) · 실전 누적을 **정규장 15:30 분봉(12/23~)** / **시간외 포함 일봉(오염 구간 · 11/30~12/22)** 두 그룹으로 분리(합산 안 함, PF 는 종목별 수익률 근거가 모든 추천에 있는 날만) · 2년 백테스트·워크포워드·1년 승률·통일 성적표에 `⚠ 시간외 포함 일봉 기준 — 정규장 15:30 확정 종가 아님` 고지(`#btBasisWarn`) · 게이트 표시 `진입 허용(검증 전용 · 매수 금지 · 모의 관찰 기록)` · `weekly.stale` 비노출 · EXP-006 fallback 정합 · 오염 구간 표 제목·셀 라벨을 `시간외 포함 일봉 종가` 로.
- `README.md`: EXP-001~006 기각 · EXP-007 보류.
- 재빌드: `python3 tools/update_data.py payload_empty_1222.json --no-recover` → **run_id 22 · snapshot_id `20261225T205916-r22-794511`** (baseDate 2026-12-24 유지).
- 테스트: `tests/test_pipeline.py` **108/108** · `tests/test_minute_regular.py` **17/17** · `tests/verify_1225_sync.py` **338/338**(웹·개인·공유, 12/22 오염 배지·분리 누적·고지 12검사 추가).

### 실측 확인 (r22)
- `manifest.priceSource.baseDateTag = minute_1530` (고유 9종목 = 10픽, 전부 `minute_1530`) · `pick.priceSource` 10/10 · `manifest.warnings` 1건(08:52 예상체결가 미수신 10종목)만.
- `dataIntegrity` 10종목 전부 `정상` — 비에이치 `suppressedNote`(15:30 분봉 정규장 확정으로 확인 · 잠정치 아님).
- `morning.checks[].note` "08:52 예상체결가 미수신" **1회**(3중 반복 해소).
- `verification.rejected` EXP-001~006 · `pending` EXP-007 만 · `entryStatus` = `국면 게이트 상회 · 검증 전용(매수 금지)`.
- `quotes` 58 → **31**(모두 `picks` 종가 · 12/21·12/22·12/24) · `049630` 없음 · 공유용 `049630`/`재영솔루텍` 0건.
- history 태그: `daily_after_hours` 9일(11/27~12/22) · `minute_1530` 2일(12/23·12/24) / `legacy` 7일(11/27~12/7) · `verify_1222` 4일(12/21~12/24).

### 한계
- 12/21·12/22 review 의 종목별 수익률 숫자 자체는 다시 계산하지 못했다(그날의 네이버 일봉이 hist 분봉으로 덮여 원본 대조 불가) — 태그·문구로 구간만 분리했다.
- `quotes` 에서 뺀 27건은 최신 시세로 대체된 것이 아니라 `확인 불가` 다(장중 현재가 점검은 paused · 개인 보유 `049630` 은 보유 탭에서 `시세 없음 · 직접 입력`으로 표시).
- 2년 백테스트·워크포워드·1년 승률은 여전히 **시간외 포함 일봉** 값이다 — 정규장 기준 재검증은 분봉 데이터가 쌓여야 한다(정규장 보정 7거래일 / 500거래일).

## 20) 2026-12-26 — 스윙방 승인 6건 일괄 구현 (역할 재정의 · 자동 게이트 9종 · 유니버스/장부 틀 · 전 화면 기준 띠)

2026-12-26 09:45 스윙방 새벽 회의(`#133~#136`) 승인 6건("다 진행해요")을 r22(`e705aec`) 위에 구현했다. **데이터(data.js·data.json·manifest.json)·픽 10종목·기존 규칙은 변경하지 않았다**(run_id 22 유지).

### ① 유니버스 스냅샷 식별자 · 상장폐지/거래정지 이력 보존 틀 — `tools/universe_snapshot.py`
- `work/quant/data/universe_raw*.json` → `work/quant/data/universe_snapshots.json` 레지스트리.
- `universeSnapshotId = us1-<YYYYMMDD>-<구성 종목 해시 12자>` (코드·시장·상품유형·거래가능·상태만 해시 — 가격 등 일변동 값 제외).
- 스냅샷 5개: `2026-12-02` `us1-20261202-01eacf3bd1cd` · `12-07` `us1-20261207-3f5bd1198e53` · `12-22` `us1-20261222-d0b462bac59d` · `12-23` `us1-20261223-631d0490cd2d` · `12-24` `us1-20261224-7eb12999b36b`(구성 4,345 · 보통주 2,777 · 거래정지 120).
- 스냅샷이 없는 `2026-12-02` 이전 구간과 상장폐지 이력은 가짜로 채우지 않고 **`재현 불가 (snapshot unavailable)`** 로만 표기한다(`lookup()` · `delistingHistory`).
- 실행: `python3 tools/universe_snapshot.py build | check | lookup YYYY-MM-DD`.

### ② 비용 포함 종이 거래 장부(paper trading) — `tools/paper_ledger.py`
- 장부 파일 `work/quant/data/paper_ledger.jsonl` 은 **빈 장부(0건)** 로 초기화(가짜 거래 금지). 기존 추천·성적표(`data.js history`)와 분리(합산 금지).
- 비용 가정: 왕복 **0.30%** 기본 · **0.35%** 민감도 · **0.50%** 스트레스 · **0.60%** 2배 스트레스.
- 필드: `signalDate` · `calcTime` · `entryDate` · `entryTime` · `entryRefBasis`(`09:02_open` | `unavailable`) · `entryRefPrice`(unavailable 이면 null) · `exitDate` · `exitPrice` · `exitReason` · `grossReturnPct` · `netReturnPct` · `slippageMemo` · `status`.
- 미래 정보 차단 가드: `calcTime ≤ entryTime`, `signalDate < entryDate`, `exitDate ≥ entryDate` — 위반 레코드는 저장 거부.
- 호환 진입점 `work/quant/paper_ledger.py` · 실행: `python3 tools/paper_ledger.py init | summary | list`.

### ③ 자동 게이트 확장 — `tools/verify_all.py` (G1~G9) + `tests/test_gates.py`
| 게이트 | 내용 |
|---|---|
| G1 | snapshot_id/run_id/data.js·manifest·summary 일치 · 픽 10(A5+B5) · `baseDateTag = minute_1530` · validation.ok · verification rejected |
| G2 | `close == hist`: **동일 소스·동일 세션(minute_1530 vs daily_after_hours)일 때만 비교 통과** — 다른 세션은 `session_mismatch` 경고/분리(비교 보류) · history `priceBasis` 태그 누락 0 |
| G3 | `experiments.md` 파싱: 시도 7 · 기각 6(사유·보고서 존재) · 보류 1 · 동결 2 · **통과율 분모 7**(통과율 0.0%) · 누락/중복 ID 0 · data.json verification 교차 일치 |
| G4 | 비용 2배 민감도 헬퍼(`paper_ledger.cost_scenarios`) 0.30→0.35→0.50→0.60 단조 · 0.50/0.60% 양(+) 게이트 · 실측 민감도 avgNet30 > avgNet35 |
| G5 | 미래 정보 차단: history `evalDate > date`(기준일 > 평가일 금지) · sensitivity `signalAt ≤ evalAt` · `sessionAsOf/latestObservationAt/summary.asOf ≤ generatedAt` |
| G6 | `TRUTH.md` 기준 커밋 해시 vs `git rev-parse HEAD` — 불일치 시 **`낡음 경고 (STALE)`** (HEAD^·manifest snapshot_id/run_id 병행 검증) |
| G7 | 유니버스 스냅샷 레지스트리 검증 · 스냅샷 없는 시점 `재현 불가 (snapshot unavailable)` |
| G8 | 종이 거래 장부 레코드 규칙 위반 0 · 가짜 거래 0(빈 장부 n=0 허용) |
| G9 | 프라이버시 — 공유 미니앱 전 파일 + 웹 배포 자산 6파일에 개인 보유·PIN 평문(`0813`)·개인정보 0건 |

- 실행: `python3 tmp/stock-deploy/tools/verify_all.py` (실패 또는 STALE 존재 시 종료코드 1) · `--json` 지원.
- G6 self-reference: `TRUTH.md` 는 git 레포 밖 문서라 커밋 후 최신 해시를 적으면 HEAD 와 일치한다. 레포 안으로 옮기는 경우 자기 커밋 해시를 담을 수 없어 HEAD^ 일치를 허용하고 snapshot_id/run_id 로 병행 검증한다.

### ④ TRUTH.md 낡음 경고 — G6
- `기준 커밋 해시`(문서 상단) 와 현재 HEAD 가 다르면 `낡음 경고 (STALE): TRUTH.md 기준 커밋 해시 … ≠ 현재 HEAD …` 출력. snapshot_id·run_id 가 manifest 와 다를 때도 STALE.

### ⑤ 역할 재정의 + OpenDART 축 이동
- `TRUTH.md`·`experiments.md`·앱 문구: 공식 역할 = **'수익 신호기'가 아닌 '손실 방지 · 후보 압축기'**. OHLCV 단일 지표 `EXP-001~006` 6연속 기각 후 다음 신규 가설 축은 **`OpenDART` 공시·재무 중심**, `EXP-007`(수급/공매도)은 KIS 연결 후.
- **불변**: `매수 금지 · 파이프라인 검증 전용` · 하루 10종목(A 5 + B 5).

### ⑥ 전 화면 공통 기준 띠 — `index.html` · `app.js` · `style.css` → 개인·공유 미니앱 동기화
- 헤더 아래 `#truthStrip` 이 모든 탭(오늘·종목·내 보유·자세히 허브/상세) 상단에 표시:
  - `#tsBanner`: `매수 금지 · 검증 전용 (손실 방지 · 후보 압축기)`
  - `#tsMeta`: `기준시각 2026-12-24 15:30 KST` · `세션 minute_1530 정규장` · `출처 네이버 분봉 15:30 정규장 OHLCV` · `표본 n=89행 (A 45 · B 44 · 정규장 10 · daily_after_hours 시간외 포함 일봉 79)` · `스냅샷 20261225T205916-r22-794511`
- 표본 n 은 `history[]` 의 평가완료(`review` 존재) 행에서 계산(하드코딩 아님). 라이트/다크 대비 ≥4.5:1, `[보통/크게]` 양쪽에서 가로 넘침·잘림 0.
- 기존 상세 배너 `[매수 금지 · 파이프라인 검증 전용]` 은 그대로 유지.

### 테스트 · 검증
- `tests/test_pipeline.py` **108/108** · `tests/test_minute_regular.py` **17/17** · `tests/test_gates.py` **48/48** (신규)
- `tests/verify_1225_sync.py` **338/338** · `tests/verify_1226_banner.py` **205/205** (신규 — 3개 앱 × 4탭+상세 × 다크/라이트/[크게])
- `tools/verify_all.py` **9/9 PASS**
- 스크린샷: `downloads/swing-1226-{web,personal,share}-*.png`

## 21) 2026-12-26 (2차) — 스윙방 #138+#139 통합 7건 패치 (격리 전파 · 장부 엄밀화 · OpenDART as-of · fullHash · G2/G10 · 기준 띠 분리)

2026-12-26 10:16 스윙방 교차 점검(`#138 @뮤즈` + `#139 @인스팅트`)의 통합 7건 전부를 `659ec00` 위에 구현했다. **데이터(data.js·data.json·manifest.json)·픽 10종목·`snapshot_id 20261225T205916-r22-794511`·`baseDate 2026-12-24` 수치는 변경하지 않았다**(run_id 22 유지).

### ① 격리(`quarantine`) 플래그 전파 — `tools/quarantine.py` + G3 확장
- `row_quarantine_reasons()` · `annotate_history()` · `evaluate_history()` · `headline_aggregate()` · `assert_headline_clean()`.
- 사유 코드: `session_mismatch`(정규장 minute_1530 아님) · `snapshot_unavailable`(시점 유니버스 스냅샷 부재 = `2026-12-02` 이전 · 재현 불가) · `delisting_history_unavailable`(상장폐지 이력 원천 부재 — 전 구간 공통 한계 라벨).
- 실측: 평가완료 9일 = **헤드라인(정규장) 10행 (A 5 · B 5 · 평가일 1일 `2026-12-23`)** + **격리(제외) 79행 (A 40 · B 39)** — `session_mismatch` 59행 + `session_mismatch+snapshot_unavailable` 20행.
- 헤드라인 성적표·표본 수·분모 집계에서 격리 행 자동 제외(`headlineRowsInHeadline 0건`), 제외 건수는 별도 보고. `app.js historyQuarantineStats()` 가 같은 규칙을 쓴다.
- G3: `격리(quarantine) 제외 79행 [정규장 헤드라인 10행 · 격리 행 헤드라인 포함 0건]`, 같은 날짜 혼재 0건 단정.

### ② 종이 거래 장부 엄밀화 — `tools/paper_ledger.py`
- 시간 불변식 **`calcTime < entryTime`** 엄격 부등호(`check_calc_lt_entry`) — 같음 `=` 저장 거부.
- 필드 추가: `entryPriceSourceAt`(≤ entryTime) · `bid` · `ask`(ask ≥ bid) · `tradable`(bool/null) · `haltOrLockStatus`(정상/거래정지/상한가잠김/하한가잠김/거래중지/확인 불가) · `unfilledReason` · `fillRatio`(0~1) · `costBreakdown`(`feePct` 0.03 · `taxPct` 0.20 · `spreadPct` 0.00 · `slippagePct` 0.07 = 0.30%).
- 원천에 없는 값(호가·거래가능·정지 사유)은 `null` / `확인 불가` — 지어내지 않는다. 빈 장부 0건 원칙 유지(가짜 거래 금지).
- G4 보강: `cost_selection_invariance()` — 비용 0.30/0.35/0.50/0.60% 상승 시 **선택되는 거래 집합(순수익률 > 0) 불변** 검사(동일 거래 집합) + `cost_sign_gate()` — **0.50%·0.60% 양(+) 부호 유지** 검사. 청산 표본 0건이면 `None`(확인 대상 없음 — 통과로 지어내지 않음).

### ③ OpenDART as-of 누수 방지 — `tools/opendart_asof.py` + G5 확장
- 레코드 필드 `receiptNo`(접수번호 14자리, 앞 8자리 == filedAt 날짜) · `filedAt`(접수시각) · `isAmendment`(bool) · `vintage`(`original`/`amended`).
- 규칙: **`filedAt <= signalAt`** — 접수시각 이전 판본만 허용, 늦게 접수된 정정공시(`amended`)의 **소급 누수 차단**. `isAmendment` ↔ `vintage` 일치, `signalAt` 필수.
- `validate_disclosure()` · `is_allowed_asof()` · `filter_asof()` · `asof_self_check()`(6종 시나리오). G5 실행 시 자체검증 PASS + `evalDate > date` 등 기존 검사 유지.

### ④ `universeSnapshotId` 해시·스키마 보강 — `tools/universe_snapshot.py` (schema `universe-snapshot-v2`)
- 표시용 12자 ID `us1-YYYYMMDD-<12자>` 유지 + 레지스트리에 **`fullHash` 64자 SHA-256** 동시 저장 (`constituentHash = "sha256:" + fullHash`, ID 12자 == fullHash 앞 12자 검증).
- 스키마 필드: `effectiveFrom` · `effectiveTo` · `listedDate` · `delistedDate` · `haltReason` · `priceAdjustFactor` · `source` · `collectedAt` · `calendarVersion`.
- 원천에 없는 값은 `null` + `unavailableFields` 로 정직 표기 — `effectiveTo/listedDate/delistedDate/haltReason/priceAdjustFactor` = null(원천 없음) · `collectedAt` = 원본 파일 mtime(KST) · `calendarVersion` = `manifest.krxCalendarVersion`(`krx-2026-2027-v1`).
- 레지스트리 재빌드: `work/quant/data/universe_snapshots.json` (5개 스냅샷 · 12-24 `us1-20261224-7eb12999b36b` · fullHash `7eb12999b36b55f29af38a54ebedf0a8f374b6a569f4738b9522d88cf8852e19`…).

### ⑤ G2 재합산 차단 게이트 강화 — `tools/verify_all.py` G2
- `session_mismatch` 경고·분리만 내지 않고 **정규장 헤드라인 숫자에 `daily_after_hours` 등 타 세션 행 재합산 0건**을 명시 단정(assert) — 같은 날짜 정규장/격리 혼재도 차단.
- 상세: `일치 10/10 · 세션 불일치 경고 0 · 불일치 0 · 정규장 헤드라인 재합산 타 세션 0건 (격리 제외 79행)`.

### ⑥ 배포 지문 + `gateRunId` 연결 (신규 G10) — `gate_manifest.json`
- `verify_all.py` 실행 시 `gate_manifest.json`(git ignore · 실행 산출물) 생성·대조: `gateRunId = gr-<UTCtimestamp>-<hash8>` · `gateVersion = gates-10` · `bound {snapshot_id, run_id, dataVersion, tradeDate}` · `fingerprintDigest`.
- 자산 SHA-256 22파일: 웹 6(`app.js·style.css·index.html·data.js·data.json·manifest.json`) · 개인 미니앱 9 · 공유 미니앱 7. 개인·공유 미니앱은 `sync_miniapp`/`sync_share_miniapp` 파생 규칙을 재계산해 16항목 일치(옛 파일·게이트 전 원본 차단) 검증.
- 실행 결과: **10/10 PASS · STALE 0** (G10 `gateRunId gr-… · 자산 지문 22파일 · 동기화 재계산 16항목 일치 True`).

### ⑦ 전 화면 공통 배너(`#truthStrip`) 표기 명확화 — `app.js` · `style.css` → 개인·공유 미니앱 동기화
- 큰 `n=89` 를 먼저 보이지 않게 제거하고, **데이터 행 수 분리 표기를 앞에** 배치:
  - `기준일 2026-12-24` · `기준시각 2026-12-24 15:30 KST` · `세션 minute_1530 정규장` · `출처 네이버 분봉 15:30 정규장 OHLCV`
  - **`데이터 행 수 정규장 10행 / 시간외 79행 (합산 해석 금지 · 데이터 행 수)`**
  - `성과 표본(독립) 정규장 평가일 1일(2026-12-23) · 10종목 (A 5 · B 5)`
  - `제외(격리) 79행 — 시간외 세션 79 · 스냅샷 부재(재현 불가) 20`
  - `스냅샷 20261225T205916-r22-794511`
- 성과 표본 수(독립 표본 = 평가일 1일)와 단순 데이터 행 수를 구분. 웹·개인·공유 미니앱 전 탭 라이트/다크/`[보통/크게]` 넘침·잘림 0 (Playwright 277/277).

### 테스트 · 검증 (7건 반영 후)
- `tests/test_pipeline.py` **108/108** · `tests/test_minute_regular.py` **17/17** · `tests/test_gates.py` **48/48** · `tests/test_patch_7.py` **43/43** (신규)
- `tests/verify_1225_sync.py` **338/338** · `tests/verify_1226_banner.py` **277/277** (205 → 277, 분리 표기·격리 검사 추가)
- 합계 **831/831 PASS** · `tools/verify_all.py` **10/10 PASS · STALE 0** · `universe_snapshot.py check` PASS(5 snapshots) · `opendart_asof.py selftest` PASS · `quarantine.py show` 헤드라인 10행 / 격리 79행

---

## 22) 2026-12-26 (3차) — 스윙방 #150 4건 구현 · 합성 리허설 (G11~G14 · gates-14)

### ① 독립 거래일 수 · 최대 동시보유 · 평균 노출 일치 비교 라벨 — `app.js` · `style.css` → 개인·공유 미니앱 동기화
- 성적표 탭 `scorecardCard` 안에 `#sampleBasisBox` (`#sampleBasisTable`) 추가: 표본 구분 · **독립 거래일 수** · **거래 건수** · **최대 동시보유**.
  - 실전 누적 · 정규장 15:30: 독립 거래일 수 **1일**(평가일 2026-12-24) · 거래 건수 **10건** · 최대 동시보유 **확인 불가**
  - 실전 누적 · 시간외 포함 일봉(오염 구간): 독립 거래일 수 **8일** · 거래 건수 **79건** · 최대 동시보유 **확인 불가**
  - 2년 백테스트(500거래일 창): 독립 거래일 수 **확인 불가** · 거래 건수 A 17,798건 · B 1,348건 · 최대 동시보유 **확인 불가**
  - 최대 동시보유는 실측 보유 원장이 없어 **확인 불가**(규칙 상한 4종목) — 미제공 수치를 지어내지 않는다.
  - **`평균 노출 일치 비교`** 라벨: EXP-008 변동성 타게팅(A1)은 평균 노출 일치 고정 비중 대조 대비 전부 열위로 기각 · 실전 누적 동일기간 벤치마크 수치는 확인 불가(미측정).
- `data.js`·추천 10종목·정규장 10행 / 시간외 79행 분리 표기·기존 성적 수치는 무변경.

### ② 실험별 append-only 해시 체인 (G12) — `tools/experiments_chain.py` · `work/quant/data/experiments_chain.jsonl`
- `EXP-001`~`EXP-008` + `OBS-001`·`OBS-002` 10건을 체인 등록: `seq · id · version · status · summary · codeCommit(b91193d) · snapshotId(20261225T205916-r22-794511) · recordedAt(KST) · prevHash · entryHash(SHA-256)`.
- `entryHash` = 항목(entryHash 제외) 정규화 JSON SHA-256, `prevHash` = 직전 `entryHash`(첫 항목은 64자 0). 과거 항목 1바이트 변조 → `verify_chain()` 즉시 FAIL(자기 해시 불일치·다음 항목 prevHash 절단).
- `append_experiment()` 는 기존 줄을 수정하지 않고 뒤에만 append(같은 id 는 version 을 올려 새 항목). 변조된 체인에는 append 거부. `verify_against_records()` 로 experiments.md(G3 파서)와 id·status 교차 대조(EXP-008 은 본문 근거 확인).
- `tools/paper_ledger.py` 에 `reconcile(entries, history=..., as_of=...)` 일일 대사 헬퍼 추가(빈 장부 0건 PASS · gross/net 재계산 불일치 · 고아 거래 · 중복 id · 미래 거래 탐지) → G8 에서 호출.

### ③ 원천-파생 신선도 게이트 (G11 · fail-closed) — `tools/freshness_gate.py`
- 파생 레코드(`sourceSnapshotId` · `baseDate` · `generatedAt` · KRX 달력)를 원천 `manifest.json` · `hist_source.json` 과 대조.
- `generatedAt` 은 **+09:00 KST 명시만** 허용(UTC `Z`/`+00:00` · 오프셋 없음 거부). `baseDate`·`source baseDate`·`hist_source.window.days` 는 KRX 매매거래일(주말·휴장일·달력 범위 밖 차단 · 2027-01-04 특별 개장 10:00 인식). 달력 메타(버전·연도·휴장일 수 26) 위변조 차단.
- 불일치·누락·휴장일·시간대 오류·파생이 원천보다 낡음·경과 매매거래일 초과(staleThresholdBusinessDays) 시 차단 + 사유 코드 반환. history date/evalDate 도 매매거래일·evalDate ≤ baseDate 검사.
- **G14 heartbeat** (`check_heartbeat`): `hist_source.updatedAt` · 기준일 `checkedAt` · `manifest.generatedAt` KST · 장 마감(15:30) 후 수집 · 게시 ≥ 수집 · 미래 시각 아님 · 지연 매매거래일 ≤ 허용.

### ④ 「실전 발동 0회 = 미검증」 라벨 + 합성 장애 리허설 6종 (G13) — `tools/rehearsal_sim.py`
- UI: 실제 `riskState.transitions` 의 `stage1_trigger`/`stage2_trigger` 횟수가 0이면 오늘 탭 리스크 띠(`#riskLiveLabel` · halt_stage1/2 항목)와 `#riskStateCard` (`#haltLiveBadge` · "안전장치 실전 발동 횟수 0회")에 **`실전 발동 0회 = 미검증`**. 0회가 아니면 실전 발동 N회 표시.
- `rehearsal_sim.py` 는 임시 디렉토리·합성 입력·mock 브로커/신호 저장소만 사용(실데이터·실규칙 파일·주문 경로 0건 접촉):
  - (a) `-10.0%`(90/100) 1단계 중단(신규 진입 차단·보유 유지) → `-18.0%`(82/100) 2단계 전량 청산(mock 보유 0) · 1단계 10거래일 재개(운영 고점만 리셋) · 2단계 manualResume 없이 자동 재개 금지 · 1단계 낡은 시세 재개 차단
  - (b) 낡은 스냅샷 · 파생 < 원천 · hist_source 창 어긋남 · 휴장일(12-25) · 주말(12-26) · UTC/오프셋 없음 · 필수 필드 누락 · 경과 초과 · 달력 메타 변조 · history 휴장일 평가일 → G11 fail-closed 차단
  - (c) 동일 신호 2·3회 입력 → 멱등 무시(줄 수 1) · 같은 키 다른 내용 → 충돌 거부(덮어쓰지 않음)
  - (d) 체인 과거 1글자 변조 → entryHash 불일치 · entryHash 재계산 변조 → 다음 prevHash 절단 · 변조 체인 append 거부 · 정상 append 시 기존 prefix 불변
  - (e) heartbeat 누락 · UTC · 4거래일 지연 · 수집 0건 · 창 어긋남 · 장 전 수집 → G14 차단
  - (f) 빈 장부 0건 PASS · 정상 1건 PASS · grossReturnPct 변조 · 고아 거래 · 중복 id · 미래 거래 → reconcile 탐지

### 리허설에서 실제 발견·수정한 문제점
1. **낡은 시세 재개 차단 우회 빈틈** — `risk_state_freshness` 가 `meta.baseDate` 라벨(15:30)을 관측 시각으로 세어, 기준일만 새 날짜이고 시세 관측이 낡으면 1단계 재개·운영 고점 리셋이 통과되던 문제 → `_latest_price_observation`(실제 시세 관측: quotes.observed_at · intraday.asOf · morning.lastRun) 우선, 관측이 없을 때만 baseDate 대체로 수정(`tools/update_data.py`). 기존 RiskStateMachineTest·AuditRiskBoundaryTest 13/13 유지.
2. **같은 실험 새 version append 거부 모순** — `append_experiment` 가 오류 메시지("version 으로 새 항목 append")와 달리 같은 id 를 무조건 거부 · `verify_chain` 도 중복 id 로 판정 → 같은 id 는 version 이 증가할 때만 허용, 같은 (id, version) 중복은 거부하도록 수정(`tools/experiments_chain.py`).
3. **hist_source window.days 날짜 형식 불일치** — `hist_source.json` 의 `window.days` 는 `20261224`(YYYYMMDD) 인데 G11 이 `YYYY-MM-DD` 로만 비교해 실제 배포본이 첫 실행에서 차단됨 → `norm_day()` 정규화 추가(`tools/freshness_gate.py`).
4. **리허설 검증 기대 오류** — 내용만 1글자 변조하면 저장된 entryHash 는 그대로라 "prevHash 절단"은 일어나지 않고 entryHash 불일치로 잡힘 → 링크 절단 검증은 entryHash 재계산 변조 케이스를 따로 추가.

### 게이트 · 테스트 (반영 후)
- `tools/verify_all.py` **G1~G14 (gates-14) 14/14 PASS · STALE 0** · G8 에 reconcile PASS 추가
- `tests/test_g11_g14.py` 38/38 (신규) · `test_pipeline.py` 108/108 · `test_minute_regular.py` 17/17 · `test_gates.py` 48/48 · `test_patch_7.py` 43/43
- `tests/verify_1225_sync.py` 338/338 · `tests/verify_1226_banner.py` 277/277 · `tests/verify_1226_g150_labels.py` 48/48 (신규 · 웹/개인/공유)

---

## 21) S01(2027-01-01) — 기준일 가드 · 수치 메타 · 재계산 게이트 G15~G17 · 아침 서브셋

### F1 open902 기준일(`sessionDate`) 가드
- `morning.sessionDate` = `morning.lastRun` 날짜(아침 점검이 가리키는 기준 거래일). `morning.open902[]` 각 행에 `sessionDate` · `sessionRole`(`current`/`prior`) · `label` 을 기록합니다.
- `sessionDate == morning.sessionDate` 인 행만 '오늘 시초가(09:02)'입니다. 다르면(과거 거래일) **값을 비우거나 지우지 않고** `sessionRole="prior"` · `label="직전 거래일(YYYY-MM-DD) 09:02"` 로 분리합니다.
- 08:52 실행(개장 전)의 open902 는 구조적으로 전일 값입니다(r28). r29(12/31 07:23 복구, 기준일 12/30)에 남아 있던 12/29 값 10건은 `sessionDate="2026-12-29"` · `prior` 로 격리했습니다. r27의 같은 날 값 10건은 `current` 입니다.
- 프런트: `morningSessionDate()` · `open902IsToday()` · `open902Label()` 로 아코디언 라벨과 `#open902Card` 제목을 분기합니다(불일치 → "직전 거래일(YYYY-MM-DD) 09:02 · 과거 로그", "오늘 시초가" 금지).
- `open902`는 **표시 전용**(진입가·점수·성적 계산 입력 0건)입니다.

### F2 morning.checks 메타 키
- 각 checks 행에 `track` · `preOpenObservedAt` · `source` 키가 반드시 있어야 합니다(null 값 허용, 키 누락 금지). `baseDate` · `session` 도 기록합니다. `normalize_morning` 은 키가 없으면 null 로라도 존재하게 하고, `validate_snapshot` · `verify_all` G16 은 키 누락을 실패로 처리합니다(r27·r28·r29 + 배포본 검사).

### F3 flow5 미수신 — `null` + `status:"unavailable"`
- `flow5 = {fr, orq, lastFr, lastOr, asOf, status, source, session, baseDate}`. 확인 불가·미수신이면 숫자 0.0 대신 `fr/orq/lastFr/lastOr = null` · `asOf:"확인 불가"` · `status:"unavailable"`; 숫자 값은 `status:"provisional"`(근사치). `normalize_flow5` 가 강제하고, `validate_snapshot` 은 `unavailable` 인데 숫자가 있으면(0.0 포함) 거부합니다.
- 소비 코드: `build_payload_*.py::_flow5_txt` 은 `status/asOf` 를 읽고, UI `flow5View(fl)` 는 `unavailable`/`확인 불가`/null 이면 `"확인 불가"` 를 렌더합니다(0으로 렌더 금지 · `수급(최근 5거래일)` 행).

### F5 지수 수급 구조화 — `market.indexSupply`
- 필드: `source · observedAt · status("provisional"|"final") · enteredBy · enteredAt · baseDate · session("정규장 15:30") · unit · foreigner · institution · individual · usedInCalculation · kosdaq{...}`.
- 12/30 값은 수기 문장 인용 잠정치: KOSPI 외국인 −2,460억·기관 −9,193억 · KOSDAQ 외국인 +801억·기관 +2,134억 `status:"provisional"` · `observedAt:null`(원 조회시각 미기록) · `usedInCalculation:false`.
- **잠정 가드**: `status=="provisional"` 이면 `usedInCalculation` 은 반드시 `false` 여야 하고, `market.kospiRegime`·`tracks.B.gate` 등 게이트/점수/성적 입력에 수급 키가 있으면 거부합니다(#227·#230 합의). 수기 `market.notes` 문장과 구조화 값이 0.05억 초과로 다르면 충돌로 실패합니다.

### F7 재계산 게이트 G15~G17 (`verify_all.py` · `gates-17`)
- **G15**: 내부 `work/quant/data/index_hist.json`(원지수 종가 · 배당락 조정 없음)로 KOSPI 20SMA 를 재계산해 게시값과 0.01p 이내 일치 확인(외부 API 미사용 · fail-closed 보호). 코스닥 20SMA·종가, `above20Sma`·`diffPct`, `tracks.B.gate` 일치, `market.indexSupply` 구조화·잠정 가드·수기 문장 대조 포함.
- **G16(내부 일관성 · 로컬 정규장 15:30 재확인)**: 픽 10종 `close` 가 `minute_1530` 인지 — `priceSource.tag/date`, `hist_source` minute_1530 목록(폴백·봉없음 목록 미포함), hist 종가, 로컬 `minute_regular/{code}.json` 15:30 봉 가격 `last_hm=="1530"` 일치를 재확인. 외부 KRX 확정 소스 미연결 시 범위를 **"로컬 정규장 15:30 재확인"**으로 정직 표기. 외부 공공데이터포털 `clpr` 연결 시에도 **종가만 대조하고 거래량·거래대금은 비교 제외**(전 세션 합산).
- **G17**: 픽 10종 점수 입력 결측 0(`factors`·`ind` null 없음), `score = a1+a2+a3+a4` = `ranked_1230.json` = `factors·volume` 재계산 일치, **44~46점 구간 10종목 전수 재계산 일치**. 수급(`flow5`)·잠정 `indexSupply` 는 입력에 없음. **거래대금 세션 정의**: `tval20 = 20거래일 종가×거래량 평균`이며 최근 10거래일은 정규장 `minute_1530` 거래량, 이전 10거래일은 네이버 일봉(시간외 포함) 거래량 — 혼합이므로 공공데이터포털의 전 세션 합산 거래대금과 직접 비교하지 않는다.

### F8 아침(08:52) 서브셋 · 로그 보존
- `verify_all.py --profile morning` = G11(원천-파생 신선도)·G14(수집 heartbeat)를 제외한 **15게이트 서브셋**(G1~G10·G12·G13·G15~G17). 이유: 두 게이트는 기준일 15:30 종가 확정·그날 수집 완료를 전제로 하므로 08:52 아침에는 구조적으로 STALE 이 될 수 있음. 종가 확정 후 `--profile full`(17게이트)로 다시 검증합니다.
- `--log-dir DIR`: 요약+게이트별 결과를 `verify_all_<profile>_<UTC>_<gateRunId>.log/.json` 으로 보존(gateRunId·타임스탬프·exit code 포함). 아침·저녁 action.md 가 이 명령을 호출합니다.

### C6 quotes 캐시 최고 나이 규칙
- quotes 각 항목에 `ageBusinessDays`(기준일 대비 경과 매매거래일) · `maxAgeBusinessDays`(6) · `stale` 을 기록합니다. **6거래일 초과(stale=true)** 캐시는 대표 시세·수익률·점수·성적 계산 입력으로 쓰지 않고 '낡은 캐시' 경고만 표시합니다. 기준일 당일 종가는 나이 0, 12/30 기준 최고 나이 6거래일(경계값 허용)·초과 0건입니다. 같은 규칙을 `meta.quotesCachePolicy` 에 요약합니다.

### 12/30 `minute_1530` 폴백 3건 · 봉없음 5건 (상세 표는 S01 증거 패키지)
- 폴백 3(000490 대동 · 020560 아시아나항공 · 348370 엔켐): 거래정지(무거래)로 분봉 15:30 봉이 없어 `daily_afterhours_fallback` — 기존 일봉 값 그대로(종가 3,790 / 8,550 / 6,710 · 거래량 0 · O/H/L 0).
- 봉없음 5(000157 두산2우B · 052400 코나아이 · 087010 펩트론 · 261780 아리바이오랩 · 377450 리파인): 분봉이 15:15~15:19 에 끊겨 15:30 봉이 없으므로 `minute_incomplete` — 덮지 않고 기존 일봉(시간외 포함) 값을 유지.
- 정본 확정종가 재확인은 2027-01-04(월) 13:00 이후 공공데이터포털 `clpr` 로 한다(12/30분 미게시).

---

## 23) S02(2027-01-01) — 배당락 기준 문안(F6) · KRX [12008] 외국인계 구조화(F4) · #146 관찰 로그 4건 · 표기 보완

### F6 — 지수 20SMA 기준 문안: `원지수 종가 · 배당락 조정 없음` (TR 미사용)
- `data.json` `market.indexBasis = { text: "원지수 종가 · 배당락 조정 없음 (TR 미사용)", source: "index_hist.json 원지수 OHLCV (KOSPI/KOSDAQ 일봉)", totalReturn: false, dividendAdjusted: false, note }`.
- 정본 문서(`documents/krx-swing/TRUTH.md` §3)와 보드 UI 안내 문구에 같은 기준을 명시합니다 — `app.js` `indexBasisText()` · `regimeGateHtml()` 의 `지수 기준: …` 줄 · `#marketBox` 의 `#indexBasisNote` 줄 · 검사 기준 `regimeGate` 설명.
- `validate_snapshot` 과 `verify_all` **G15** 가 문안·`totalReturn:false`·`dividendAdjusted:false` 를 검사합니다(문구·플래그가 바뀌면 FAIL). `index_hist.json` 은 조정 계수·TR 필드가 없는 원지수 OHLCV 그대로입니다.

### F4 — KRX [12008] 외국인계(외국인 + 기타외국인) 수급 구조화 준비
- 기존 `picks[].flow5`(네이버 종목 추세 근사치 · `provisional`)는 **그대로 유지**하고, 별도 필드 `picks[].krxForeignerSupply` 를 추가했습니다.
  - 스키마: `{ source, asOf, status: "provisional"|"final"|"unavailable", foreigner, otherForeigner, foreignerTotal, unit: "억원", usedInCalculation, requestedBaseDate, note }`
  - 현재 KRX [12008] 미연결 → 픽 10/10 **`status:"unavailable"` · `asOf:null` · `foreigner/otherForeigner/foreignerTotal = null` · `usedInCalculation:false`** (추정치·0 채움 없음).
- 입력 검증 가드(`update_data._krx_foreigner_errors` · `normalize_krx_foreigner_supply` · `verify_all` G17):
  - `unavailable` 인데 숫자(0.0 포함)가 있으면 거부(null만 허용)
  - `provisional`/`final` 이면 숫자 3종 + `foreignerTotal == foreigner + otherForeigner` + `asOf(YYYY-MM-DD)` 필수
  - `provisional` 은 `usedInCalculation:false` 강제(계산·게이트 입력 금지), `usedInCalculation:true` 자체를 거부
  - 점수 입력은 `factors·volume` 만(G17 기존 재계산 유지) · 게이트(`market.kospiRegime`·`tracks.B.gate`)에 KRX 외국인계 키 금지
- UI: 종목 아코디언에 `KRX 외국인계(12008)` 행을 추가 — `unavailable` 이면 `확인 불가 — KRX [12008] 미연결(추정치 없음)`, `provisional` 이면 값 + `잠정 · 계산 미입력` 표기.
- 생성기: `work/quant/build_payload_1230.py` 의 `KRX_FOREIGNER_UNAVAILABLE` (미연결 기본값), 정적 마이그레이션 `tools/migrate_s02.py`.

### #146 관찰 로그 4건 — 관찰 전용 · 실규칙 미변경 · 계산 입력 미사용
- `work/quant/data/observation_log.jsonl`(append-only JSONL · 현재 **0건 / 0바이트**, 가짜 기록 없음) + `data.json` `observationLog` 요약 구조 + `tools/observation_log.py` + `tools/migrate_s02.py`.
- 4건(정본 문안 `TRUTH.md` §9 · `bravelog-full-review-2026-12-26.md` §4):
  1. `badNewsFilter` — OpenDART 악재 공시 필터: `기준만` vs `기준+필터` 종이장부 병행 기록 · `arms:["기준만","기준+필터"]` · 제외분 사후 반등 포함 · 사건 100건 안팎 전 판정 보류(정확한 임계는 합의에 없어 `미확인` 병기) · 공시 as-of(`filedAt ≤ signalAt`) 검증 · `events:0` · `verdict:"보류"`.
  2. `postExitTracking` — 청산 후 가격 추적(`48h / 5·10·15거래일`): 관찰 전용 · `windows:["48h","5d","10d","15d"]` · 지표 `returnPct·mfePct·maePct·additionalDeclinePct`(추가 하락 동시 기록) · 규칙 입력과 분리 · `records:0`.
  3. `consecutiveStopBrake` — 연속 손절 브레이크 + 쿨다운: **후보 보관만**(`status:"candidate_only"` · `appliedToRules:false`) · 임계 N·M 은 결과 보기 전 고정(아직 정해지지 않아 `null`·`미확인`) · `firedCount:0` → **`발동 0회 = 시험 안 됨`**.
  4. `kisHygieneChecklist` — KIS 연결 전 보안·전환 위생 체크리스트 3항목: ① 페이퍼↔모의/실전 전환은 설정 UI 클릭이 아니라 코드·커밋·게이트 통과로만 ② API 키는 서버 `.env` 에만 · GitHub 금지 · IP 화이트리스트 · 출금 권한 OFF ③ 모의투자 계좌로 페이퍼와 체결 괴리 실측(장부 슬리피지 표본 0건 채우기). 현재 `connected:false` · 3항목 전부 `done:false`(KIS 미연결 대기).
- 검증·표시: `validate_snapshot`·`verify_all` **G8**(요약 구조·기록 파일 실측 개수 일치·관찰 전용/실규칙 미변경) · **G17**(관찰 로그 계산 입력 미사용 `usedInCalculation:false`) · UI 「연구 현황」 탭 `#observationLogCard`/`#observationLogBox` (`app.js renderObservationLog()`). 집계 수치는 기록 파일 실측에서만 계산합니다(지어낸 숫자 차단).

### 보완 표기 (@인스팅트 #252 · @뮤즈 #253 수용)
- **G16** 이름/설명을 **`픽 종목 종가 minute_1530 내부 일관성(로컬 정규장 15:30 재확인) · 메타 일치 (거래량·거래대금 제외 · morning 메타 키 존재)`** 로 정정했습니다(외부 KRX 확정 소스 미연결 범위를 '내부 일관성'으로 정확히 표기).
- **C5 기준표** 표기: **키 존재 100%(188/188) / 값 유효 1건 미확인(`indexSupply.observedAt = null`)** — `indexSupply` 188개 필드는 모드 존재하나 원 조회시각 1건은 값 `null`(미확인)로 병기합니다. (S01 잔여 4건은 S02 로 해결되지 않았으며 분리 유지: C1 3회 연속 · C4 아침 3거래일 연속 · C3 9종목 외부 정본 · C5 `indexSupply.observedAt = null`.)

### `test_pipeline.py` 1건 원인 · 수정
- `test_validate_rejects_missing_banner_and_old_role` 의 마지막 단언(`d4["tracks"]["B"]["entryBlocked"]=True` → `entryBlocked 불일치` 오류 기대)이 `False is not true` 로 실패한 원인은 **검증 버그가 아니라 테스트가 라이브 데이터 방향을 가정한 구버전 기대값**이었습니다. 12/29 까지는 KOSPI 20SMA **상회**(`above20Sma:true` → `entryBlocked:false`)여서 `True` 가 불일치였지만, 기준일 12/30 r29 는 **하회**(`above20Sma:false` → `entryBlocked:true`)라 `True` 가 정상 일치가 됐습니다.
- `validate_snapshot` 은 `bool(entryBlocked) != gateBlocked` 를 정확히 검사합니다. 테스트는 게이트 '상회(진입 허용)' 상태를 합성해 불일치(상회+True / 하회+False) 양방향을 검사하도록 데이터 방향과 무관하게 고쳤습니다(검증 규칙 자체는 변경 없음).

### 검증
- `verify_all --profile full`: **G1~G17 17/17 PASS · STALE 0 · exit 0** (`gates-17` 그대로, 게이트 수 17 유지)
- `verify_all --profile morning`: **15/15 PASS · STALE 0 · exit 0**
- `tests/test_s02_fixes.py` (신규) · `test_s01_fixes.py` 17/17 · `test_gates.py` 48/48 · `test_minute_regular.py` 17/17
- UI headless(Chromium 390×844): F4 KRX 외국인계 `확인 불가`, F6 기준 문안, #146 관찰 로그 카드 표시 · 콘솔 오류 0건

---

## 24) S04(2027-01-01) — #146 사전 등록 메타 확정 반영 · SHADOW-001 v3 읽기 전용 감사

### #146 방장님 확정 사전 등록 메타 (`2027-01-01 KST` · 확정자: `방장님` · 스윙방 #264)
- `data.json` `observationLog.preregistration = { status:"confirmed", confirmedAtKst:"2027-01-01", confirmedBy:"방장님", appliedToRules:false, source, note }` — 관찰 시작 전 고정(사후 변경 금지) · 실규칙 미적용 · 기록 0건 유지.
- `OBS146-1` `badNewsFilter`: `targetEvents:100` · `verdictRule:"정확히 100건 도달 시 1회 판정(중간 판정 금지)"` · `asOfRequiresKst:true`(filedAt·signalAt 모두 KST 명시 필수, 시간대 누락 기록은 판정 제외) · `classificationListVersion:"bad-news-classification-v1@2027-01-01"` · `classificationListRule:"분류 목록 버전 고정 · 미등재=미분류 · 소급 적용 금지"` · `classificationListBackfillAllowed:false`.
- `OBS146-2` `postExitTracking`: `window48hBasis:"달력시간(KST)"` · `mfeMaeBasePrice:"청산가"` (+ 5·10·15거래일 종가 지표 병행).
- `OBS146-3` `consecutiveStopBrake`: `thresholds:{"consecutiveStops":3,"cooldownTradingDays":5}` · `thresholdsStatus:"confirmed"` · `status:"candidate_only"` · `appliedToRules:false` · `firedCount:0` → `"발동 0회 = 시험 안 됨"` (실규칙 미적용).
- `work/quant/data/observation_log.jsonl` 은 **0바이트·0건 유지**(관찰 시작 아님 · 가짜 기록 없음).
- 반영: `tools/observation_log.py`(상수·`build_summary`·`summary_errors` · 기록 검증의 KST 명시 가드) · `tools/migrate_s04.py`(data.json·data.js·r29 스냅샷·payload) · `app.js renderObservationLog()` · `validate_snapshot`·`verify_all` G8·G17 동일 가드.
- UI: 연구 현황 `#146 관찰 로그 4건` 표에 확정 규칙(100건 1회 판정·분류 목록 버전·48h 달력시간 KST·MFE/MAE 청산가·N=3/M=5)과 `사전 등록 확정 2027-01-01 KST · 확정자 방장님` 표기.

### SHADOW-001 v3 읽기 전용 감사 (원장 변경 0)
- `verify-config` PASS(`2605bc77…`) · `verify-ledger` PASS(1건 · head `32a84dd2…`) · `status`: 2027-01 waiting baseline 1행(관측치 0, baseline 제외).
- `shadow001_ledger.jsonl` 1행 1,361바이트 `waiting` · SHA-256 `d664681066992384ef841e1bc510d9556e95e0b1f83d514e33ce89e83530731c` — 작업 시작·종료 동일(쓰기 0).
- `T+2 시가·소급 금지` 합성 단위 검증: 신호일 `2026-12-30` → 공식 시세 도착 하한 `2026-12-31T13:00+09:00`; 실제 지연 케이스(2027-01-01 13:41까지 `totalCount=0`, 대조군 20261229=2884)에서 다음 확인 `2027-01-04 13:30` 수신 가정 시 `2027-01-04` 개장 `10:00`은 이미 지난 시가라 **거부**(`공식 시세 도착 전 체결 소급 금지`)되고, 다음 거래일 `2027-01-05 09:00` 시가만 허용. `T+1`(`2026-12-31`)·당일(`2026-12-30`)·도착 하한 이전 수신도 모두 거부. waiting 행을 최종 signal 로 한 fill append 도 거부.
