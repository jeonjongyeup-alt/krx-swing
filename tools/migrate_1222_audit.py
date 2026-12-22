#!/usr/bin/env python3
"""2026-12-22 3차(감사 반영) 정적 마이그레이션 — data.js.

v4 재무 네트워크 조회는 하지 않고, 감사 P0·P1 TOP 5 반영에 필요한 정적 필드만 갱신합니다.
  · verification — `[매수 금지 · 파이프라인 검증 전용]` · EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006 대기
  · tracks.B.role/roleLabel/roleNote → "관찰 트랙 (EXP-001 기각)" · entryBlocked/picksExposed(국면 게이트) · ruleText/modeNote/historyNote
  · principles — 매수 금지 원칙 추가 · 구버전 문구(장중 이탈 모순 · 11/30·12/04 일정 · 주력 후보) 정리
  · backtest.portfolioSim.rules.halt — 10거래일 냉각·원인 분류·재검증·수동 해제(현행 규칙)
  · intraday — 2026-12-10 이전 기준 장중 데이터 9행 정리(기준일 불일치)
  · eligibility 재계산(신선도 7일 만료 반영) · 제외/확인 불가 후보 필터(entryBlocked)

실행 뒤 `update_data.py payload_empty_1222.json --no-v4 --no-charts --no-recover` 로
스냅샷/manifest/riskState/캐시버스팅과 미니앱 미러를 다시 공개합니다.
"""
import copy
import json
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import v4_metrics as V  # noqa: E402
import eligibility as ELIG  # noqa: E402

VERIFY_RULE = {
    "id": "verification", "name": "매수 금지 · 파이프라인 검증 전용 (EXP-001 기각)",
    "short": "[매수 금지 · 파이프라인 검증 전용] EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006 대기",
    "value": "[매수 금지 · 파이프라인 검증 전용]",
    "desc": ("experiments.md(2026-12-22 확정): EXP-001 Track B C · EXP-002 시장폭 보조 게이트 · EXP-003 단기 반전 · "
             "EXP-004 상대강도 · EXP-005 신고가 돌파가 모두 기각됐고, OBS-001·OBS-002는 2027 미사용 구간 동결 관찰, "
             "EXP-006(실적공시 후 표류 · PEAD · OpenDART 연결 후)은 대기입니다. 새 신호 가설이 기준선 A(같은 날짜·같은 건수 "
             "무작위 · 95백분위)를 통과하기 전까지 이 대시보드는 매수 추천이 아니라 데이터 파이프라인·잠정치 격리·"
             "모의 기록 규격 검증 전용입니다."),
    "status": "매수 금지", "scope": "공통",
}
INTEGRITY_RULE = {
    "id": "integrity", "name": "일봉·시세 무결성 · 시간외 가격 차단",
    "short": "hist 무결성(음수/0·중복·역순·잠정치) · 15:30 확정종가 교차검증 · 시간외·NXT 차단",
    "value": "정규장(개장~15:30) 밖 가격 무시 · picks.close ↔ hist 15:30 종가 검증",
    "desc": ("일봉 hist 로더가 음수/0 가격·중복 날짜·날짜 역순·잠정치 봉(표시 P · 장중 진행 봉)을 검증·경고·정리하고, "
             "무결성 오류는 확인 불가(신호 계산 중단)로 둡니다. 정규장(개장~15:30 · 2027-01-04은 10:00 개장) 밖의 "
             "intraday 가격(시간외 단일가·NXT)은 대표 시세를 덮지 못하며, picks.close 가 hist 15:30 확정종가와 "
             "0.5% 넘게 다르면 공개 검증에서 차단합니다."),
    "status": "적용 중", "scope": "공통",
}
BUY_VERIFY = {
    "title": "매수 금지 · 파이프라인 검증 전용 (2026-12-22 사용자 확정)",
    "body": ("Track B C는 무작위 기준선 A 대조에서 5개 구간 전부 무작위 이하로 기각(EXP-001 · 매수 금지)됐습니다. "
             "EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006(OpenDART PEAD) 대기. 새 신호 가설이 기준선 A 95백분위를 "
             "통과하기 전까지 이 화면의 수치는 매수 판단이 아니라 데이터 파이프라인·잠정치 격리·모의 기록 검증용입니다."),
}
BUY_STOP_FIX = {
    "title": "손절이 먼저 · 1차 +5% 뒤 잔여는 본절",
    "body": ("Track A -5%, Track B -7%(ATR 1.0~1.2배). 원 손절선(-5%/-7%)은 장중 이탈 시 청산합니다. "
             "단, 1차 +5% 절반 익절 후 잔여 절반의 손절선은 본절 상향(종가 기준 · 버퍼 0% 기본, -1% 설정값)이라 "
             "장중 터치가 아니라 종가가 본절 아래로 내려가면 그 종가에 청산합니다 — -7% 유지보다 실측 PF·승률이 높습니다."),
}
BUY_REGIME = {
    "title": "시장 국면 필터 · KOSPI 20일선 (관찰 트랙 · EXP-001 기각)",
    "body": ("Track B는 KOSPI 종가가 20일 단순이동평균(20SMA) 위일 때만 신규 진입 후보를 표시하고, 하회하거나 확인할 수 없으면 "
             "관망(신규 진입 보류)으로 자동 표시하며 TOP 5를 노출하지 않습니다(모의 관찰 기록은 data.js에 보관). "
             "RSI(14)는 필수 제외 조건이 아니라 가점·참고 태그입니다(<30 가점 · 30~35 참고). "
             "단, Track B 자체는 EXP-001 기각으로 매수 금지 — 파이프라인 검증 전용입니다."),
}
SCHEDULE = [
    {"time": "평일 08:52", "name": "아침 시초가 갭 점검",
     "body": ("[매수 금지 · 파이프라인 검증 전용] 두 트랙 TOP 5의 예상체결가·갭·진입 가능 여부, 밤사이 공시·미국 증시 변수 점검 · "
              "미수신은 확인 불가(대체 금지) · 확정 시초가는 관측 시각(09:02 / 2027-01-04 10:00) 보존해 별도 로그"),
     "status": "실행 중"},
    {"time": "평일 09:30 · 12:10 · 14:30", "name": "장중 현재가 점검",
     "body": ("추천 종목 장중 현재가·수익률·목표/손절 도달 여부 확인 · 정규장(개장~15:30) 밖 시간외·NXT 가격은 무시하고 "
              "확정종가를 덮지 않음"),
     "status": "일시정지 (paused)"},
    {"time": "평일 17:55", "name": "저녁 퀀트 재분석",
     "body": ("당일 15:30 KRX 정규장 확정 종가 기준 Track A·B 모의 기록 재추출 + 직전 추천 사후 성적·부진 원인 · "
              "제외 분류는 7일 만료·미수신 시 확인 불가"),
     "status": "실행 중"},
    {"time": "주간 (자동 예약 없음)", "name": "주간 A/B 총평가",
     "body": "주간 성적 비교는 필요할 때 수동 실행합니다 — 현재 자동 예약 작업이 없습니다.", "status": "수동"},
]
CHK_VERIFY = ("매수 판단 전: [매수 금지 · 파이프라인 검증 전용] — Track B는 새 신호 가설이 기준선 A 95백분위를 "
              "통과하기 전까지 매수하지 않습니다.")
NEW_HALT = ("1단계(운영 고점 -10%): 신규 진입 중단·기존 보유는 규칙대로 청산, 발동일로부터 10거래일 경과 후 재개"
            "(운영 고점 리셋) / 2단계(전역 고점 -18%): 보유 전량 그날 종가 청산, 최소 10거래일 냉각 + "
            "원인 분류(시장 급락/신호 실패/체결·결측/기타) + 재검증 통과 + 수동 해제(manualResume) + 신선한 시세가 "
            "모두 맞아야 재개합니다(거래일은 KRX 휴장일 제외).")


def migrate(data):
    base_date = (data.get("meta") or {}).get("baseDate")
    meta = data.setdefault("meta", {})
    meta["subtitle"] = "Track A(비교 관찰군) vs Track B(관찰 트랙 · EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용)"

    # 1) Track B 구조 · 검증 배너 · 역할 라벨
    regime = V.apply_track_b_profile(data)

    # 2) principles 정리
    p = data.setdefault("principles", {})
    rr = [copy.deepcopy(r) for r in (p.get("riskRules") or []) if isinstance(r, dict)]
    for r in rr:
        rid = r.get("id")
        if rid == "staging":
            r["desc"] = r.get("desc", "").replace("Track B 주력 후보 단독 기준", "Track B 관찰 트랙 (EXP-001 기각) 단독 기준")
        elif rid == "mode":
            r["name"] = "Track B 운용 모드 · 관찰 트랙 (EXP-001 기각 · 매수 금지)"
            r["short"] = "모의 관찰 · 매수 금지 (EXP-001 기각 · 파이프라인 검증 전용)"
            r["value"] = "모의 관찰 · 매수 금지 · 자동 주문 없음"
            r["desc"] = ("Track B는 관찰 트랙 (EXP-001 기각) — 매수 금지 · 파이프라인 검증 전용입니다. "
                         "`C + KOSPI 20일선 상회 필터 (모의 관찰)` 구조로 신호·가격·판정을 모의 기록만 하며, "
                         "실전 자금·자동 주문은 없습니다. 2027-01-04(월)은 증시 개장식으로 10:00 개장(1시간 연기)입니다. "
                         "정직한 이력: C·100억↑·ATR≤5%는 2년 n=9,618·승률 59.1%·평균 +0.44%·PF 1.170(왕복 0.30% 차감)이지만 "
                         "2025 PF 1.319 → 2026 0.995 → 2026-07~11 PF 0.342 약세 → 무작위 기준선 A 대조에서 5개 구간 전부 "
                         "무작위 이하로 기각(EXP-001 · 매수 금지)됐습니다.")
            r["status"] = "매수 금지"
        elif rid == "eligibility":
            r["short"] = "제외 분류(7일 만료·미수신 확인 불가) · 제외는 후보 제거 · 확인 불가는 entryBlocked"
            r["value"] = "분류 미수신·7일 초과 만료 시 통과 금지 · 제외 판정은 TOP 5에서 제거"
            r["desc"] = ("ETF·ETN·스팩·리츠·우선주, 관리종목·투자경고·투자위험·거래정지·정리매매는 후보에서 제외합니다. "
                         "제외 판정 종목은 후보 선별 단계에서 TOP 5에서 실제로 제거(순위 재번호)되고, 제외 분류를 받지 못했거나 "
                         "classification.json·유니버스 asOf가 7일을 넘겨 만료된 종목은 통과시키지 않고 ‘확인 불가’로 두며 "
                         "entryBlocked(진입 차단)를 붙입니다.")
        elif rid == "regimeGate":
            r["short"] = "KOSPI > 20SMA만 진입 · 하회 시 관망(신규 진입 보류 · TOP 5 비노출)"
            r["value"] = "상회: 진입 허용 / 하회·확인 불가: 관망(신규 진입 보류 · TOP 5 비노출)"
            r["desc"] = ("KOSPI 종합지수 종가가 20일 단순이동평균(20SMA) 위일 때만 Track B 신규 진입 후보를 표시합니다. "
                         "하회하면 자동으로 `관망(신규 진입 보류)` 상태로 TOP 5를 노출하지 않으며 모의 관찰 기록은 data.js에 "
                         "보관합니다. KOSPI 일봉이 부족하면 `확인 불가(신규 진입 보류)`로 두고 역시 TOP 5를 노출하지 않습니다.")
        elif rid == "time":
            r["short"] = "08:52 예상체결 · 확정 시초가(09:02/특별 개장 10:00) · 15:30 정규장 종가"
            r["desc"] = ("08:52는 동시호가 예상체결가 기준 사전 판정(미수신은 unavailable, 시초가·전일 종가로 대체 금지), "
                         "확정 시초가는 별도 로그(open902)로 분리하고 실제 관측 시각(09:02 / 2027-01-04 10:00)을 보존합니다. "
                         "시각 임계는 KRX_SPECIAL_OPEN(2027-01-04 10:00 개장)을 반영하고, 타임스탬프만으로 확정 시초가로 "
                         "승격하지 않습니다. 저녁 재분석은 15:30 KRX 정규장 확정 종가로 고정하며 정규장 밖 시간외·NXT 가격은 "
                         "대표 시세를 덮지 못합니다.")
    have = {r.get("id") for r in rr}
    pre = []
    if "verification" not in have:
        pre.append(copy.deepcopy(VERIFY_RULE))
    if "integrity" not in have:
        pre.append(copy.deepcopy(INTEGRITY_RULE))
    p["riskRules"] = pre + rr

    buys = [copy.deepcopy(b) for b in (p.get("buys") or []) if isinstance(b, dict)]
    for b in buys:
        title = str(b.get("title") or "")
        if title.startswith("손절이 먼저"):
            b.update(copy.deepcopy(BUY_STOP_FIX))
        elif title.startswith("시장 국면 필터"):
            b.update(copy.deepcopy(BUY_REGIME))
    if not any("파이프라인 검증 전용" in str(b.get("title") or "") for b in buys):
        buys = [copy.deepcopy(BUY_VERIFY)] + buys
    p["buys"] = buys
    p["schedule"] = copy.deepcopy(SCHEDULE)
    chk = [x for x in (p.get("checklist") or []) if isinstance(x, str)]
    if not any("매수 금지" in x for x in chk):
        chk = [CHK_VERIFY] + chk
    p["checklist"] = chk

    # 3) backtest.portfolioSim.rules.halt — 구버전(5거래일 · 창 종료까지 중단) 정정
    ps = ((data.get("backtest") or {}).get("portfolioSim") or {})
    if isinstance(ps.get("rules"), dict):
        ps["rules"]["halt"] = NEW_HALT

    # 4) 2026-12-10 이전 기준 장중 데이터 정리(기준일 불일치 · 이전 추천 9행)
    old_rows = len(((data.get("intraday") or {}).get("rows")) or [])
    data["intraday"] = {
        "asOf": None, "date": None, "label": "", "status": "paused",
        "note": ("장중 점검은 현재 일시정지 상태입니다. 2026-12-10 이전 추천 기준 장중 데이터 "
                 f"{old_rows}행은 현재 기준일({base_date})과 달라 정리했습니다. 장중 점검이 다시 실행되면 갱신됩니다."),
        "rows": [],
    }

    # 5) 제외 분류 재계산(7일 신선도 만료 반영) — 제외는 후보 제거 · 확인 불가는 entryBlocked
    elig = ELIG.attach_eligibility(data, verbose=True)
    V.apply_verification(data)
    # apply_verification 뒤에도 게이트/역할 일관성 유지
    tr = (data.get("tracks") or {}).get("B") or {}
    return {
        "trackBSignal": None,
        "kospiRegime": {k: regime.get(k) for k in ("asOf", "close", "sma20", "above20Sma", "status")},
        "trackB_role": tr.get("roleLabel"), "verification": (data.get("verification") or {}).get("banner"),
        "eligibility": {k: elig.get(k) for k in ("passed", "excluded", "unverified", "removed", "entryBlocked")},
        "intraday_cleared": old_rows,
    }


def main():
    path = os.path.join(REPO, "data.js")
    header, data = V.load_data(path)
    info = migrate(data)
    with open(path, "w", encoding="utf-8") as f:
        f.write(header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n")
    print("migrated", path, json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
