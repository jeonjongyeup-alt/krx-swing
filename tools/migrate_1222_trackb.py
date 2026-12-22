#!/usr/bin/env python3
"""2026-12-22 2차 정적 마이그레이션 — Track B `C + KOSPI 20일선 상회 필터 (모의 관찰)` 전환.

v4(네트워크 재무 조회)는 건드리지 않고, hist 캐시·KOSPI 지수 캐시로 계산 가능한 필드만 갱신합니다.
  · tracks.B.mode / modeNote / historyNote / signalName / rule / ruleText / gate / selection / roleNote
  · market.kospiRegime   (KOSPI 종가 vs 20일 단순이동평균 · 하회 시 관망(신규 진입 보류))
  · principles.riskRules / buys   (Track B 신호 · 국면 필터 · TOP 5 선별 · 모의 관찰 · PF 0.342 이력)
  · tracks.B.picks[].trackBSignal  (RSI 는 가점/참고 태그 · 필수는 매집봉+CMF>0+ATR≤5%+거래대금 100억↑)

실행 뒤 `update_data.py payload_empty_1222.json --no-v4 --no-charts --no-recover` 로
스냅샷/manifest(KRX 달력 · 2027-01-04 10:00 특별 개장 포함)·riskState·캐시버스팅을 다시 공개합니다.
"""
import copy
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import v4_metrics as V  # noqa: E402

RISK_RULES = [
    {"id": "sector", "name": "동일 섹터 최대 2종목", "short": "동일 섹터 ≤2", "value": "최대 2종목",
     "desc": "같은 섹터 추천은 2종목까지 — 섹터 쏠림 방지(2026-12-07부터 적용). 포트폴리오 재실험은 섹터 데이터가 없어 미적용(같은 시장 프록시만 민감도로 확인).",
     "status": "적용 중", "scope": "Track B"},
    {"id": "maxpos", "name": "동시 보유 종목 수 상한", "short": "동시 보유 ≤4종목", "value": "최대 4종목",
     "desc": "신규 매수 포함 동시 보유는 4종목까지. 종목당 자본은 20% 정상 비중(실전 PF < 0.90 시 10% 축소) 이내 — 총 투입 최대 80%.",
     "status": "잠정 기준", "scope": "Track B"},
    {"id": "cash", "name": "현금 비중 하한", "short": "현금 ≥20%", "value": "20% 이상",
     "desc": "항상 자본의 20% 이상은 현금으로 남깁니다. 4종목 × 20% = 최대 80% 투입.",
     "status": "잠정 기준", "scope": "Track B"},
    {"id": "halt_stage1", "name": "중단 1단계 · 운영 고점 대비 -10%", "short": "1단계 운영 고점 -10% 신규 중단", "value": "운영 고점 대비 -10%",
     "desc": "운영 고점(1단계 전용 · 재개 시 현재 자산으로 리셋) 대비 -10%에 닿으면 신규 진입만 멈추고 기존 보유는 규칙대로 청산합니다. 발동일부터 10거래일 경과 후 재개하며, 재개 시 운영 고점을 현재 자산으로 리셋합니다(거래일은 KRX 휴장일 제외).",
     "status": "합의 반영", "scope": "Track B"},
    {"id": "halt_stage2", "name": "중단 2단계 · 전역 고점 대비 -18%", "short": "2단계 전역 고점 -18% · 냉각 10거래일", "value": "전역 고점 대비 -18%",
     "desc": "전역 고점(리셋 없음) 대비 -18%는 최종 차단선입니다. 1단계 재개로 운영 고점이 리셋돼도 이 선은 내려가지 않습니다. 발동 시 보유 전량을 그날 종가에 청산하고 중단하며, 최소 10거래일 냉각 + 중단 원인 분류(시장 급락/신호 실패/체결·결측/기타) + 재검증 통과 + 수동 해제(manualResume)를 모두 만족해야 재개합니다.",
     "status": "합의 반영", "scope": "Track B"},
    {"id": "staging", "name": "단계적 비중 · 20% 정상 시작",
     "short": "비중 20% 정상 (PF<0.90 & 20건↑ → 10% 축소 / PF≥1.10 → 20% 복귀)",
     "value": "20% 정상 시작 · 종료 20건↑ & PF < 0.90 → 10% 축소 / PF ≥ 1.10 → 20% 복귀",
     "desc": "20% 정상 비중으로 시작합니다. 현재 구간 완료(종료) 거래 20건 이상에서 PF < 0.90이면 10%로 축소하고, 이후 PF ≥ 1.10이면 20%로 복귀합니다. 0.90~1.10은 그대로 유지(완충), 모드 전환 뒤 최소 10거래일 유지, 중단 재개 시 20%·표본 리셋. 기존 'PF < 1.00 중단' 조건을 대체합니다. — 리셋 O · 2×2 실측 +71.47% / MDD -10.55% 본안 · Track B 주력 후보 단독 기준(Track A 모의 기록 분리).",
     "status": "합의 반영", "scope": "Track B"},
    {"id": "cost", "name": "왕복 거래비용 0.30%", "short": "비용 0.30% (0.35% 민감도)", "value": "왕복 0.30% 차감 · 0.35% 민감도",
     "desc": "백테스트·1년 승률·실전 성적표 손익에서 왕복 거래비용 0.30%를 차감합니다 — 매도 세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p. 0.35% 민감도를 함께 기록합니다. MTS 수수료(0.12%×2)면 명목비용만 0.44%로 전제가 깨지므로 수수료 전제를 병기합니다.",
     "status": "적용 중", "scope": "공통"},
    {"id": "breakeven", "name": "1차 +5% 절반 익절 후 잔여 본절 상향", "short": "반익절 후 잔여 본절(종가)", "value": "본절 0% (종가 기준) · -1% 버퍼 설정값",
     "desc": "1차 +5% 도달 시 절반을 익절하고, 잔여 절반의 손절선을 매수단가(본절)로 상향합니다. 장중 터치가 아니라 종가가 본절 아래로 내려가면 그 종가에 청산하며, 기본 버퍼 0%, -1% 버퍼를 설정값으로 둡니다. -7%를 그대로 두지 않는 이유: +5% 절반 익절 뒤 잔여를 -7%에 두면 합계가 -1%(비용 전)로 이긴 거래가 순손실로 끝날 수 있기 때문 — 실측(2026-12-22)에서도 본절 상향이 -7% 유지보다 PF·승률이 높았습니다.",
     "status": "합의 반영", "scope": "Track B"},
    {"id": "staged", "name": "2회 분할 매수 50%+50%", "short": "2차는 -3~4% 눌림 지지", "value": "2차: -3~4% 눌림·지지 확인 시 · 손절선 이탈 시 금지",
     "desc": "1차 진입 뒤 -3~4% 눌림 또는 주요 지지 확인 시 2차 50%를 넣습니다. 종가가 손절선을 이탈하면 2차 진입 금지, 갭상승 추격 물타기 금지. 잔여 손절선은 1차 본절 상향 규칙을 따릅니다.",
     "status": "합의 반영", "scope": "공통"},
    {"id": "mode", "name": "Track B 운용 모드 · 모의 관찰", "short": "모의 관찰 (2027-01-04 10:00 개장 후 재개)",
     "value": "모의 관찰 · 자동 주문 없음",
     "desc": "Track B는 2027-01-04(월) 10:00 개장(증시 개장식 1시간 연기)부터 `C + KOSPI 20일선 상회 필터 (모의 관찰)` 구조로 재개합니다. 실전 자금·자동 주문 없이 신호·가격·판정을 기록만 합니다. 정직한 이력: C·100억↑·ATR≤5%는 2년(2024-11~2026-11) n=9,618·승률 59.1%·평균 +0.44%·PF 1.170(왕복 0.30% 차감)이지만 2025 PF 1.319 → 2026 0.995 → 2026-07~11 PF 0.342로 약세 구간이 무너졌습니다.",
     "status": "모의 관찰", "scope": "Track B"},
    {"id": "signal", "name": "Track B 신호 — C (매집봉 · CMF · ATR · 거래대금)",
     "short": "매집봉 20일 이력 · CMF20>0 · ATR≤5% · 거래대금 100억↑ (RSI는 가점/참고)",
     "value": "필수 4종: 매집봉 · CMF(20)>0 · ATR(14)≤5% · 20일 평균 거래대금 100억↑",
     "desc": "매집봉 = 거래량 20일 평균 2.0배↑ · 양봉 · 종가가 고가 대비 상위 30% 이내 — 최근 20거래일 내 이력으로 보고 경과일(1~10일/11~20일)을 태그합니다. 필수 신호는 매집봉 + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑이고, RSI(14)는 필수·제외 조건에서 빼서 가점·참고 태그로만 남깁니다(RSI<30 가점 · 30~35 참고 · 35 이상은 참고 없음). 2년 실측(2024-11~2026-11·500거래일): n=9,618 · 승률 59.1% · 평균 +0.44% · PF 1.170 · 빈 날 3.4% · 하루 중앙값 18건.",
     "status": "모의 관찰", "scope": "Track B"},
    {"id": "regimeGate", "name": "시장 국면 게이트 · KOSPI 20일선", "short": "KOSPI > 20SMA만 진입 · 하회 시 관망(신규 진입 보류)",
     "value": "상회: 진입 허용 / 하회: 관망(신규 진입 보류)",
     "desc": "KOSPI 종합지수 종가가 20일 단순이동평균(20SMA) 위일 때만 Track B 신규 진입을 허용합니다. 하회하면 자동으로 `관망(신규 진입 보류)`으로 표시하며 모의 관찰 기록은 유지합니다. 국면 분리 실측: C·100억↑·ATR≤5%는 KOSPI 20일선 상회 PF 1.243(7,863건) vs 하회 PF 0.882(1,755건) — 상회에서만 돈을 법니다. KOSPI 일봉이 부족하면 `확인 불가(신규 진입 보류)`로 둡니다.",
     "status": "모의 관찰", "scope": "Track B"},
    {"id": "liquidity", "name": "거래대금 하한 · 구간 태그", "short": "100억 미만 제외 · 100~500억 우선 · 500억 초과 허용",
     "value": "100억↑ 필수 · 100~500억 우선 · 500억 초과 허용(태그 분리)",
     "desc": "20일 평균 거래대금 100억 원 미만은 제외하고 100~500억 구간을 우선합니다. 500억 초과는 허용하되 구간 태그를 붙여 분리 집계합니다. 2년 실측: C·100억↑·ATR≤5%는 하루 중앙값 18건의 점수 풀(총 10,877건·빈 날 3.4%)이므로 상위 N 선별이 필요합니다.",
     "status": "모의 관찰", "scope": "Track B"},
    {"id": "topn", "name": "상위 N 선별 · TOP 5", "short": "동점·정렬: 4축 점수 → 20일 평균 거래대금 → 종목코드",
     "value": "TOP 5 (4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑)",
     "desc": "새 Track B 기준은 하루 중앙값 18건(최대 81건) 규모의 점수 풀이라 후보 목록이 아니라 상위 N 선별이 필요합니다. 동점·정렬 규칙(4축 점수 내림차순 → 20일 평균 거래대금 내림차순 → 종목코드 오름차순, 결측은 맨 뒤)에 따른 TOP 5를 선별합니다. 같은 입력이면 항상 같은 종목이 뽑히는 결정적 정렬입니다.",
     "status": "모의 관찰", "scope": "Track B"},
    {"id": "eligibility", "name": "공통 제외 필터", "short": "ETF·ETN·스팩·리츠·우선주·관리·경고·정지 등 · 분류 미수신 통과 금지",
     "value": "제외 분류 미수신 시 통과 금지(확인 불가)",
     "desc": "ETF·ETN·스팩·리츠·우선주, 관리종목·투자경고·투자위험·거래정지·정리매매는 후보에서 제외합니다. 제외 분류를 받지 못한 종목은 통과시키지 않고 ‘확인 불가’로 표시합니다. (관리·경고 분류는 무료 소스에서 수집 불가 — classification.json 확인값이 들어오기 전까지 확인 불가)",
     "status": "적용 중", "scope": "공통"},
    {"id": "time", "name": "시간 기준 분리", "short": "08:52 예상체결 · 09:02 시초가 · 15:30 정규장 종가", "value": "15:30 KRX 정규장 확정종가 고정",
     "desc": "08:52는 동시호가 예상체결가 기준 사전 판정(미수신은 unavailable, 09:02 시초가·전일 종가로 대체 금지), 09:02는 시초가 확정 재확인 로그로 분리합니다. 저녁 재분석은 15:30 KRX 정규장 확정 종가로 고정합니다. 2027-01-04(월)은 증시 개장식으로 정규장 10:00 개장(1시간 연기 · 15:30 마감)입니다.",
     "status": "적용 중", "scope": "공통"},
    {"id": "tiebreak", "name": "동점 보조 정렬 고정", "short": "동점: 점수→거래대금→종목코드", "value": "4축 점수↓ → 거래대금↓ → 종목코드↑",
     "desc": "후보가 여럿이면 4축 점수 내림차순 → 20일 평균 거래대금 내림차순 → 종목코드 오름차순으로 고정합니다. 결측값은 항상 맨 뒤. 같은 입력이면 항상 같은 종목이 뽑히는 결정적 정렬입니다.",
     "status": "합의 반영", "scope": "Track B"},
]

BUYS = [
    {"title": "분할매수로 진입 (50%+50%)",
     "body": "2회 분할: 1차 진입 뒤 -3~4% 눌림 또는 주요 지지 확인 시 2차 50%. 종가가 손절선을 이탈하면 2차 진입 금지 · 갭상승 추격 물타기·3차 물타기 금지. Track A는 +2~5% 갭이면 1/3만."},
    {"title": "손절이 먼저 · 1차 +5% 뒤 잔여는 본절",
     "body": "Track A -5%, Track B -7%(ATR 1.0~1.2배). 장중 이탈 시 종가 확인 없이 청산. 1차 +5% 절반 익절 후 잔여 절반 손절선은 본절 상향(종가 기준 · 버퍼 0% 기본, -1% 설정값) — -7% 유지보다 실측 PF·승률이 높습니다."},
    {"title": "추격매수 금지",
     "body": "Track A 시초가 +5%↑, Track B +2%↑면 그날은 진입하지 않습니다. +2~5% 갭 구간이 2년 검증에서 가장 나빴습니다(-0.803%)."},
    {"title": "목표는 +10%, 1차 +5% 절반 익절",
     "body": "1차 +5% 도달 시 절반 익절, 2차 최종 목표 +10%(15거래일 내). 도달 확률은 3~5할의 비대칭 베팅이지 확정이 아닙니다."},
    {"title": "시장 국면 필터 · KOSPI 20일선 (모의 관찰)",
     "body": "Track B는 KOSPI 종가가 20일 단순이동평균(20SMA) 위일 때만 신규 진입하고, 하회하면 관망(신규 진입 보류)으로 자동 표시합니다(모의 관찰 기록은 유지). RSI(14)는 필수 제외 조건이 아니라 가점·참고 태그입니다(<30 가점 · 30~35 참고)."},
    {"title": "고변동·박한 유동성 배제 · 비용 0.30%",
     "body": "ATR 5% 초과 제외, 20일 평균 거래대금 100억 원 미만 제외(Track B는 100~500억 우선·500억 초과 허용·구간 태그 분리). 왕복 거래비용 0.30% 차감(세금 0.20% + 비대면 HTS 0.015%×2 + 슬리피지 0.07%p · 0.35% 민감도 병기). 2년 실측 C·100억↑·ATR≤5%: n=9,618 · PF 1.170 · 하루 중앙값 18건 → 4축 점수 → 거래대금 → 종목코드 순 TOP 5 선별."},
    {"title": "공시·분류 크로스체크 (미수신은 확인 불가)",
     "body": "매수 전 유상증자·CB/BW·최대주주 변경·거래정지 공시와 제외 분류(ETF·ETN·스팩·리츠·우선주·관리·투자경고/위험·정리매매)를 확인합니다. 확인하지 못한 분류·수치는 후보로 통과시키지 않고 ‘확인 불가’로 남깁니다."},
]

TRACK_B_ROLE_NOTE = (
    "Track B = C(매집봉+CMF>0 · 거래대금 100억↑ · ATR≤5%) + KOSPI 20일선 상회 필터 · 모의 관찰 — "
    "2년 PF 1.170(n=9,618)이지만 2026-07~11 PF 0.342 약세 이력이 있어 상회 국면에서만 진입하는 필터를 붙였습니다. "
    "Track A 4축 점수는 보조 참고 기록입니다."
)


def migrate(data):
    base_date = (data.get("meta") or {}).get("baseDate")
    p = data.setdefault("principles", {})
    p["riskRules"] = copy.deepcopy(RISK_RULES)
    p["buys"] = copy.deepcopy(BUYS)
    tr = data.setdefault("tracks", {})
    regime = V.apply_track_b_profile(data)
    n_sig = 0
    b = tr.get("B") if isinstance(tr.get("B"), dict) else None
    if b is not None:
        b["name"] = "C + KOSPI 20일선 상회 필터 (모의 관찰)"
        b["roleLabel"] = "주력 후보"
        b["role"] = "주력 후보"
        b["roleNote"] = TRACK_B_ROLE_NOTE
        for pick in b.get("picks") or []:
            if not isinstance(pick, dict):
                continue
            code = str(pick.get("code") or "")
            close = pick.get("close")
            try:
                h = V.series_for(code, base_date, int(round(float(close)))) if close else None
            except Exception as e:  # noqa: BLE001
                print("  ! trackBSignal 실패", code, type(e).__name__, e)
                h = None
            if h:
                pick["trackBSignal"] = V.signal_tags(h)
                n_sig += 1
    return {"trackBSignal": n_sig, "kospiRegime": {k: regime.get(k) for k in
                                                      ("asOf", "close", "sma20", "above20Sma", "status")}}


def main():
    path = os.path.join(REPO, "data.js")
    header, data = V.load_data(path)
    info = migrate(data)
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
    print("migrated", path, json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
