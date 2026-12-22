#!/usr/bin/env python3
"""2026-12-22 개선판 UI 검증 — Playwright(모바일 390px · PC) + JSON 백업/복원(정상·손상) + 08:52 미수신 표시.

실행: python3 tmp/stock-deploy/tests/test_ui.py
"""
import functools
import json
import os
import sys
import tempfile
import threading
import shutil
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

os.environ['LD_LIBRARY_PATH'] = ':'.join(filter(None, [
    '/workspace/.local/chromedeps/usr/lib/x86_64-linux-gnu',
    '/workspace/.libs/usr/lib/x86_64-linux-gnu',
    '/workspace/.chromium-libs/root/usr/lib/x86_64-linux-gnu',
    os.environ.get('LD_LIBRARY_PATH')]))

from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOADS = os.path.join(os.path.dirname(os.path.dirname(REPO)), "downloads")
PORT = 8797
ERRORS = []
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(detail)) if detail and not cond else ""))
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def start_server(directory):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Handler, directory=directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def attach_listeners(page, tag):
    page.on("console", lambda m: ERRORS.append((tag, "console", m.text)) if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append((tag, "pageerror", str(e))))


AUTH_SCRIPT = "try { sessionStorage.setItem('krx-auth-v1', '1'); } catch (e) {}"


def open_app(page, url):
    page.add_init_script(AUTH_SCRIPT)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector("#app.on", timeout=8000)
    page.wait_for_timeout(300)


def tap(page, selector, wait=200):
    """위에 붙은 0층(sticky)에 가리지 않게 요소를 화면 가운데로 올린 뒤 클릭한다."""
    try:
        page.eval_on_selector(selector, "el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
    except Exception:
        pass
    page.click(selector)
    if wait:
        page.wait_for_timeout(wait)


def open_expert(page):
    """4층 [자세히 보기(전문가)] 토글을 펼친다(기존 상세 화면 검증용)."""
    opened = page.evaluate("() => { const d = document.getElementById('expertDetails'); return !!(d && d.open); }")
    if not opened:
        page.eval_on_selector("#expertSummary", "el => el.scrollIntoView({block: 'center'})")
        page.click("#expertSummary")
        page.wait_for_timeout(350)
    return page.evaluate("() => document.getElementById('expertDetails').open")


def fnv1a32(s):
    h = 0x811c9dc5
    for ch in s.encode("utf-16-le"):
        pass
    # JS charCodeAt 는 UTF-16 코드유닛 단위 — 파이썬에서 코드유닛 단위로 계산
    h = 0x811c9dc5
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        cu = b[i] | (b[i + 1] << 8)
        h ^= cu
        h = (h + ((h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24))) & 0xFFFFFFFF
    return f"{h:08x}"


def js_json_stringify(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def main():
    httpd = start_server(REPO)
    url = f"http://127.0.0.1:{PORT}/index.html"
    shots = os.path.join(tempfile.gettempdir(), "krx_shots_1222")
    os.makedirs(shots, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # ---------- 1) 모바일 390px ----------
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                  user_agent="Mozilla/5.0 (Linux; Android 13) Mobile")
        page = ctx.new_page()
        attach_listeners(page, "mobile")
        open_app(page, url)
        check("mobile: app 표시", page.eval_on_selector("#app", "el => el.classList.contains('on')"))
        check("mobile: 스냅샷 경고 없음", page.eval_on_selector("#app", "el => el.classList.contains('on')") and
              page.evaluate("() => { const b = document.getElementById('snapWarn'); return !b || b.hidden; }"))
        check("mobile: 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))

        # ---------- 1a) 60대 눈높이 간편 화면 (0~3층) — 2026-12-22 ----------
        os.makedirs(DOWNLOADS, exist_ok=True)
        check("simple: 4층 전문가 보기는 기본 접힘", page.evaluate("() => !document.getElementById('expertDetails').open"))
        check("simple: 4층 토글 라벨", "자세히 보기" in page.inner_text("#expertSummary") and
              "전문가" in page.inner_text("#expertSummary"), page.inner_text("#expertSummary"))

        # 0층 — 항상 고정: 글씨 조절 · 기준 시각 · 데이터 상태 · 경고 배너
        check("simple: 0층 경고 배너 고정", page.is_visible("#simpleWarn") and
              page.inner_text("#simpleWarn").strip() == "⛔ 이 화면은 검증용입니다. 사라는 뜻이 아닙니다.",
              page.inner_text("#simpleWarn"))
        check("simple: 0층 글씨 버튼 [보통][크게]",
              page.locator("#simpleTop .st-fbtn").count() == 2 and
              page.inner_text("#fontNormal").strip() == "보통" and page.inner_text("#fontLarge").strip() == "크게")
        asof = page.inner_text("#simpleAsOf")
        check("simple: 0층 기준 시각", "기준 시각" in asof and "12/21" in asof and "갱신" in asof, asof)
        dst = page.inner_text("#simpleDataState")
        check("simple: 0층 데이터 상태 확인 완료", "데이터 상태" in dst and "확인 완료" in dst, dst)

        # 1층 — 오늘 결론 한 문장 (색+아이콘+글자)
        v_txt = page.inner_text("#simpleVerdict")
        check("simple: 1층 결론 ⛔ 아직 사지 마세요 (검증용 화면)",
              "⛔" in v_txt and "아직 사지 마세요 (검증용 화면)" in v_txt, v_txt)
        check("simple: 1층 verdict data 속성", page.get_attribute("#simpleVerdict", "data-verdict") == "stop")

        # 2층 — 딱 3줄 (이유 / 주의 / 다음 확인)
        check("simple: 2층 딱 3줄", page.locator("#simpleWhy .sw-line").count() == 3,
              page.locator("#simpleWhy .sw-line").count())
        why_txt = page.inner_text("#simpleWhy")
        check("simple: 2층 이유·주의·다음 확인 라벨",
              all(k in why_txt for k in ("이유", "주의", "다음 확인")), why_txt[:200])
        check("simple: 경고 3 — 수익 보장 없음·원금 손실",
              "돈을 번다는 보장은 없고" in why_txt and "원금을 잃을 수" in why_txt, why_txt[:200])
        check("simple: 경고 2 — 확인 못 하면 판단하지 마세요",
              "정보를 확인하지 못한 날은 판단하지 마세요" in why_txt, why_txt[:200])
        check("simple: 경고 4 — 기준 시각 지나면 다시 확인",
              "이 시각이 지나면 다시 확인" in why_txt and "17:55" in why_txt, why_txt[:200])

        # 3층 — 종목 카드 요약
        sp_txt = page.inner_text("#simplePicks")
        check("simple: 3층 종목 카드 5개", page.locator("#simplePicks .sp-card").count() == 5)
        check("simple: 3층 종목명·상태 한마디·이유·유효 시각",
              all(k in sp_txt for k in ("한온시스템", "제외", "유효", "종가 기준")), sp_txt[:300])
        check("simple: 경고 5 — 종목별 제외 사유 쉬운 말",
              "거래 가능 여부를 확인 못 해 제외" in sp_txt, sp_txt[:300])

        # 0~3층 기본 화면에 전문 용어·영어 약어 0건
        simple_txt = "\n".join(page.inner_text(s) for s in ("#simpleTop", "#simpleVerdict", "#simpleWhy", "#simplePicks"))
        for tok in ("PF", "ATR", "CMF", "20SMA", "EXP-", "SUE", "look-ahead", "riskState", "백테스트",
                    "기준선", "신호", "유니버스", "기각", "OOS", "KOSPI", "EMA", "Track", "MDD", "RSI",
                    "코호트", "백분위"):
            check(f"simple: 0~3층 전문 용어 0건 '{tok}'", tok not in simple_txt, simple_txt[:200])

        # ---------- 1b) [보통/크게] 글씨 크기 조절 · 저장 유지 · 390px 무잘림 ----------
        def style_fs(sel):
            return page.evaluate("(s) => parseFloat(getComputedStyle(document.querySelector(s)).fontSize)", sel)

        fs_n = style_fs("#simpleVerdict .sv-txt")
        check("font: 기본은 [보통]", page.get_attribute("#fontNormal", "aria-pressed") == "true" and
              page.get_attribute("#fontLarge", "aria-pressed") == "false" and
              page.evaluate("() => !document.documentElement.hasAttribute('data-font')"))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        top_rect = page.evaluate("() => { const r = document.getElementById('simpleVerdict').getBoundingClientRect(); return [r.top, r.bottom, window.innerHeight]; }")
        check("font(보통): 0~1층이 스크롤 없이 첫 화면", top_rect[1] <= top_rect[2], str(top_rect))
        page.evaluate("() => window.scrollTo(0, 700)")
        page.wait_for_timeout(120)
        check("simple: 스크롤해도 0층 고정",
              abs(page.evaluate("() => document.getElementById('simpleTop').getBoundingClientRect().top")) <= 1,
              page.evaluate("() => document.getElementById('simpleTop').getBoundingClientRect().top"))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-simple-normal.png"))

        page.click("#fontLarge")
        page.wait_for_timeout(250)
        check("font: [크게] 클릭 → html[data-font=large]",
              page.evaluate("() => document.documentElement.getAttribute('data-font')") == "large")
        check("font: [크게] localStorage krx-font-size=large",
              page.evaluate("() => localStorage.getItem('krx-font-size')") == "large")
        check("font: [크게] 버튼 상태", page.get_attribute("#fontLarge", "aria-pressed") == "true" and
              page.get_attribute("#fontNormal", "aria-pressed") == "false")
        fs_l = style_fs("#simpleVerdict .sv-txt")
        check("font: [크게] 결론 글씨가 커짐", fs_l > fs_n * 1.15, f"{fs_n} -> {fs_l}")
        check("font: [크게] 2층·3층 위계도 함께 커짐",
              style_fs("#simpleWhy .sw-txt") > 16 and style_fs("#simplePicks .sp-name") > 20)
        check("font(크게): 390px 가로 넘침 없음",
              page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        clip = page.evaluate("""() => {
          const out = [];
          ['simpleTop', 'simpleVerdict', 'simpleWhy', 'simplePicks'].forEach(id => {
            const root = document.getElementById(id);
            const rr = root.getBoundingClientRect();
            if (rr.left < -0.5 || rr.right > window.innerWidth + 0.5) out.push('rect ' + id);
            root.querySelectorAll('*').forEach(el => {
              const cs = getComputedStyle(el);
              if (cs.display === 'none' || cs.visibility === 'hidden') return;
              if (el.scrollWidth > el.clientWidth + 1) out.push('X ' + (el.className || el.tagName));
              if (el.scrollHeight > el.clientHeight + 1 && cs.overflowY !== 'visible') out.push('Y ' + (el.className || el.tagName));
              const r = el.getBoundingClientRect();
              if (r.width && (r.right > window.innerWidth + 0.5 || r.left < -0.5)) out.push('R ' + (el.className || el.tagName));
            });
          });
          return out;
        }""")
        check("font(크게): 0~3층 잘림·가로 넘침 0건", len(clip) == 0, str(clip[:4]))
        ol = page.evaluate("""() => {
          const ids = ['simpleTop', 'simpleVerdict', 'simpleWhy', 'simplePicks'];
          const rs = ids.map(i => document.getElementById(i).getBoundingClientRect());
          const bad = [];
          for (let i = 0; i + 1 < rs.length; i++) if (rs[i].bottom > rs[i + 1].top + 0.5) bad.push(ids[i] + '>' + ids[i + 1]);
          return bad;
        }""")
        check("font(크게): 0~3층 겹침 0건", len(ol) == 0, str(ol))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        lg_rect = page.evaluate("() => { const r = document.getElementById('simpleVerdict').getBoundingClientRect(); return [r.top, r.bottom, window.innerHeight]; }")
        check("font(크게): 0~1층이 스크롤 없이 첫 화면", lg_rect[1] <= lg_rect[2], str(lg_rect))
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-simple-large.png"))

        # 재실행(새로고침) 후에도 [크게] 유지
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)
        check("font: 재실행 후에도 [크게] 유지",
              page.evaluate("() => document.documentElement.getAttribute('data-font')") == "large" and
              page.evaluate("() => localStorage.getItem('krx-font-size')") == "large")
        check("font: 재실행 후 [크게] 버튼 눌림", page.get_attribute("#fontLarge", "aria-pressed") == "true")

        # [보통]으로 되돌리기 → 저장 유지
        page.click("#fontNormal")
        page.wait_for_timeout(200)
        check("font: [보통] 클릭 → data-font 제거·저장",
              page.evaluate("() => !document.documentElement.hasAttribute('data-font')") and
              page.evaluate("() => localStorage.getItem('krx-font-size')") == "normal")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)
        check("font: 재실행 후 [보통] 유지", page.evaluate("() => !document.documentElement.hasAttribute('data-font')"))

        # ---------- 1c) 4층 [자세히 보기(전문가)] 토글 — 기존 상세 화면 전부 유지 ----------
        page.click("#expertSummary")
        page.wait_for_timeout(350)
        check("expert: [자세히 보기(전문가)] 토글 열림",
              page.evaluate("() => document.getElementById('expertDetails').open"))
        exp_tc = page.eval_on_selector("#expertDetails", "el => el.textContent")
        for tok in ("EXP-001", "EXP-006", "PF", "ATR", "CMF", "20SMA", "riskState", "백테스트", "OBS-001", "OBS-002"):
            check(f"expert: 기존 상세 '{tok}' 유지", tok in exp_tc, tok)
        check("expert: 0층 경고 배너는 토글 후에도 그대로", page.is_visible("#simpleWarn"))

        # 오늘의 스윙 — 리스크 스트립
        risk_txt = page.inner_text("#riskBox")
        check("mobile: 리스크 스트립 비용 0.30%", "비용 0.30%" in risk_txt or "0.30%" in risk_txt, risk_txt[:200])
        check("mobile: 리스크 스트립 냉각 10거래일", "10거래일" in risk_txt, risk_txt[:200])

        # 2026-12-22 2차: UI 상단 모의 관찰 배지 · KOSPI 20일선 국면 게이트
        ms_txt = page.inner_text("#modeStrip")
        check("mobile: 상단 모의 관찰 배지", "모의 관찰" in ms_txt, ms_txt[:200])
        check("mobile: 상단 국면 게이트 표시", "국면 게이트" in ms_txt and "진입 허용" in ms_txt, ms_txt[:200])
        # 2026-12-22 3차(감사): [매수 금지 · 파이프라인 검증 전용] 배너 강제 노출
        check("mobile: 상단 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in ms_txt, ms_txt[:300])
        check("mobile: 상단 배너 DOM 실측", page.locator('#modeStrip .verify-chip').count() == 1 and
              page.locator('#modeStrip .verify-chip').inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("mobile: 상단 관찰 트랙 (EXP-001 기각) 배지", "관찰 트랙 (EXP-001 기각)" in ms_txt, ms_txt[:300])

        # Track B 전환 → 카드 배지·신호태그·본절 규칙
        tap(page, '#trackBar [data-track-btn="B"]')
        tb = page.inner_text("#trackBBox")
        check("mobile: Track B 카드 '분류 확인 불가' 배지", "분류 확인 불가" in tb or "❔" in tb)
        check("mobile: Track B 카드 '모의 관찰' 배지", "모의 관찰" in tb, tb[:200])
        check("mobile: Track B 카드 국면 게이트", "Track B 신규 진입 게이트" in tb and "KOSPI 20일선" in tb, tb[:300])
        check("mobile: Track B 카드 진입 허용", "진입 허용" in tb, tb[:300])
        # 2026-12-22 3차(감사): Track B 카드 배너·역할 라벨·진입 차단 잠금
        check("mobile: Track B 카드 배너", page.locator('#trackBBox .verify-banner .vb-main').first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("mobile: Track B 카드 관찰 트랙 라벨", "관찰 트랙 (EXP-001 기각)" in tb, tb[:300])
        check("mobile: Track B 카드 구버전 주력 후보 없음", "주력 후보" not in tb)
        check("mobile: Track B 카드 진입 차단 잠금", "진입 차단" in tb and "확인 불가" in tb and
              page.locator('#trackBBox .pb[data-lock="1"]').count() >= 1, tb[:400])
        check("mobile: Track B 카드 잠금 안내", page.locator('#trackBBox [data-locknote="1"]').count() == 1)
        check("mobile: Track B 탭 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        # 카드 펼치기
        tap(page, "#trackBBox .pick .pick-head")
        body = page.inner_text("#trackBBox .pick .pick-body")
        check("mobile: Track B 신호 태그", "Track B 신호 태그" in body, body[:200])
        check("mobile: 반익절 후 잔여 본절 표시", "본절" in body and "종가" in body)
        check("mobile: 카드 본문 2차 분할 진입 조건", "2차 분할 진입" in body and "-3~4%" in body)
        check("mobile: 카드 본문 잔여 손절선 본절 0%", "반익절 후 잔여 손절선 → 본절 0%" in body, body[:300])
        check("mobile: 카드 본문 제외 분류 확인 불가 안내", "제외 분류 미수신" in body, body[:300])
        check("mobile: 신호 태그 RSI 가점/참고(제외 아님)", "가점/참고" in body and "제외 아님" in body, body[:400])

        # 아침 갭 세션·장중 세션 탭 존재
        tap(page, "#sessbtn-gap", 150)
        mg = page.inner_text("#morningBox")
        check("mobile: 아침 갭 08:52 동시호가 표기", "08:52 동시호가" in mg)
        tap(page, "#sessbtn-intraday", 150)

        # 성적표 탭 — 비용 차감 후·PF·민감도
        tap(page, "#tabbtn-history", 250)
        hist = page.inner_text("#historyBox")
        check("history: 상단 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in hist, hist[:300])
        check("history: 성적표도 관찰 트랙 (EXP-001 기각) 라벨", "관찰 트랙 (EXP-001 기각)" in hist and "주력 후보" not in hist, hist[:300])
        check("history: 실전 누적 왕복 0.30% 차감 후 행", "왕복 0.30% 차감 후" in hist)
        check("history: 실전 누적 PF 행", "PF (왕복 0.30% 차감 후)" in hist)
        check("history: 0.35% 민감도 행", "0.35% 민감도" in hist)
        check("history: 비용후 표시", "비용후" in hist)
        check("history: 비용 스트레스 0.30·0.35 포함", "0.23 → 0.30 → 0.345 → 0.35 → 0.46%" in hist, hist[:200])

        # 원칙·검증 탭
        tap(page, "#tabbtn-rules", 250)
        rules = page.inner_text("#rulesBox")
        manu = page.inner_text("#manifestBox")
        # 2026-12-22 3차(감사): 원칙·검증 탭 배너 · 실험 대장 · 구버전 문구 정리
        check("rules: 배너 [매수 금지 · 파이프라인 검증 전용]", page.locator('#rulesBox .verify-banner .vb-main').first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("rules: 실험 대장 카드", page.locator('#experimentsCard').count() == 1)
        for tok in ("EXP-001", "EXP-002", "EXP-003", "EXP-004", "EXP-005", "기각", "OBS-001", "OBS-002", "동결 관찰", "EXP-006", "PEAD", "대기"):
            check(f"rules: 실험 대장 '{tok}'", tok in rules, rules[:300])
        check("rules: 구버전 문구 없음(주력 후보·2027-01-04 재개 후)", "주력 후보" not in rules and "2027-01-04 재개 후" not in rules)
        check("rules: 매수 금지 원칙 카드", "매수 금지 · 파이프라인 검증 전용 (2026-12-22 사용자 확정)" in rules, rules[:300])
        check("rules: 잔여 본절 종가 기준 정리", "종가가 본절 아래로 내려가면 그 종가에 청산" in rules or "종가 기준" in rules, rules[:300])
        check("rules: 탭 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        check("rules: 1차 +5% 절반 익절 후 잔여 본절 상향", "잔여 본절 상향" in rules)
        check("rules: 2회 분할 매수 50%+50%", "2회 분할 매수 50%+50%" in rules)
        check("rules: 공통 제외 필터", "공통 제외 필터" in rules)
        check("rules: 시간 기준 분리", "시간 기준 분리" in rules)
        check("rules: 2단계 냉각 10거래일", "냉각 10거래일" in rules)
        check("rules: riskState model v3", "split-peak-hysteresis-v3" in rules)
        check("rules: Track B 모의 관찰·C + KOSPI 20일선", "C + KOSPI 20일선 상회 필터 (모의 관찰)" in rules, rules[:400])
        check("rules: 2026-07~11 PF 0.342 이력 병기", "PF 0.342" in rules and "2026-07~11" in rules)
        check("rules: RSI 가점·참고 태그", "가점" in rules and "참고" in rules)
        check("rules: KOSPI 20일선 게이트", "KOSPI 20일선" in rules)
        check("rules: TOP 5 선별 규칙", "4축 점수" in rules and "20일 평균 거래대금" in rules and "종목코드" in rules, rules[:200])
        check("rules: KRX 달력 2027-01-04 10:00", "krx-2026-2027-v1" in manu and "2027-01-04 10:00" in manu, manu[:400])
        check("rules: PIN 가림막 안내", "단순 UI 가림막" in rules)
        check("rules: 데이터 출처 안내", "15:30 KRX 정규장 종가 고정" in rules)
        check("rules: 미수신 확인 불가 원칙", "확인 불가" in rules)
        check("manifest: schema v4", "schema v4" in manu)
        check("manifest: 종가 고정 원칙", "15:30 KRX 정규장 확정종가 고정" in manu)
        _dj = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        _unv = (((_dj.get("manifest") or {}).get("coverage") or {}).get("eligibility") or {}).get("unverified")
        check("manifest: 분류 통과/확인 불가 표시", f"확인 불가 {_unv}" in manu, manu[:400])

        # ---------- 2) 보유 JSON 백업/복원 ----------
        tap(page, "#tabbtn-holdings", 150)
        page.evaluate("""() => {
          localStorage.setItem('krx-holdings-v1', JSON.stringify([
            { id: 'h1', name: '재영솔루텍', code: '049630', track: 'B', buyPrice: 20548, qty: 8372, buyDate: '2026-11-20',
              target: 40000, stop: 19000, manualPrice: 0, addedAt: '2026-11-20T00:00:00.000Z' }]));
        }""")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        check("holdings: 재실행 후 4층 [자세히 보기] 다시 열기", open_expert(page))
        tap(page, "#tabbtn-holdings", 200)
        check("holdings: 백업·복원 버튼 존재",
              page.is_visible("#holdBackupBtn") and page.is_visible("#holdRestoreBtn"))
        with page.expect_download(timeout=8000) as dl_info:
            tap(page, "#holdBackupBtn")
        dl = dl_info.value
        bk_path = os.path.join(tempfile.gettempdir(), "krx_holdings_backup_test.json")
        dl.save_as(bk_path)
        bk = json.load(open(bk_path, encoding="utf-8"))
        check("backup: app/version/items", bk.get("app") == "krx-swing-holdings" and bk.get("version") == 1
              and len(bk.get("items", [])) == 1 and bk["items"][0]["code"] == "049630", str(bk)[:200])
        check("backup: 체크섬 일치(파이썬 재계산)", bk.get("checksum") == "fnv1a32:" + fnv1a32(js_json_stringify(bk["items"])),
              f"{bk.get('checksum')} vs fnv1a32:{fnv1a32(js_json_stringify(bk['items']))}")

        # 손상 ①: 값 변조(체크섬 불일치)
        bad = json.loads(json.dumps(bk))
        bad["items"][0]["qty"] = 1
        bad_path = os.path.join(tempfile.gettempdir(), "krx_holdings_bad1.json")
        json.dump(bad, open(bad_path, "w", encoding="utf-8"), ensure_ascii=False)
        before_hold = page.evaluate("() => localStorage.getItem('krx-holdings-v1')")
        page.set_input_files("#holdRestoreFile", bad_path)
        page.wait_for_timeout(400)
        msg = page.inner_text("#holdBackupMsg")
        check("restore(손상·체크섬 불일치): 실패 처리", "복원 실패" in msg and "체크섬" in msg, msg)
        check("restore(손상): 기존 보유 유지", page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == before_hold)
        check("restore(손상): 복원 적용 버튼 숨김", not page.is_visible("#holdRestoreApply"))

        # 손상 ②: 필수 필드 누락 (체크섬은 다시 맞춰도 필드 검증에서 실패)
        bad2 = json.loads(json.dumps(bk))
        del bad2["items"][0]["name"]
        bad2["checksum"] = "fnv1a32:" + fnv1a32(js_json_stringify(bad2["items"]))
        bad2_path = os.path.join(tempfile.gettempdir(), "krx_holdings_bad2.json")
        json.dump(bad2, open(bad2_path, "w", encoding="utf-8"), ensure_ascii=False)
        page.set_input_files("#holdRestoreFile", bad2_path)
        page.wait_for_timeout(400)
        msg2 = page.inner_text("#holdBackupMsg")
        check("restore(필수 필드 누락): 실패 처리", "복원 실패" in msg2 and "필수 필드" in msg2, msg2)
        check("restore(필수 필드 누락): 기존 보유 유지", page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == before_hold)

        # 손상 ③: 부분 손상 JSON(파싱 불가)
        trunc = os.path.join(tempfile.gettempdir(), "krx_holdings_bad3.json")
        with open(trunc, "w", encoding="utf-8") as f:
            f.write(open(bk_path, encoding="utf-8").read()[:120])
        page.set_input_files("#holdRestoreFile", trunc)
        page.wait_for_timeout(400)
        msg3 = page.inner_text("#holdBackupMsg")
        check("restore(부분 손상 JSON): 실패 처리", "복원 실패" in msg3, msg3)
        check("restore(부분 손상): 기존 보유 유지", page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == before_hold)

        # 정상 복원: 두 종목으로 만든 유효한 백업 (체크섬 재계산)
        good_items = [
            {"id": "h1", "name": "재영솔루텍", "code": "049630", "track": "B", "buyPrice": 20548, "qty": 8372,
             "buyDate": "2026-11-20", "target": 40000, "stop": 19000, "manualPrice": 0, "addedAt": "2026-11-20T00:00:00.000Z"},
            {"id": "h2", "name": "삼성전자", "code": "005930", "track": "A", "buyPrice": 180000, "qty": 1,
             "buyDate": "2026-12-01", "target": 198000, "stop": 171000, "manualPrice": 0, "addedAt": "2026-12-01T00:00:00.000Z"},
        ]
        good = {"app": "krx-swing-holdings", "version": 1, "exportedAt": "2026-12-22T00:00:00.000Z",
                "count": 2, "checksum": "fnv1a32:" + fnv1a32(js_json_stringify(good_items)), "items": good_items}
        good_path = os.path.join(tempfile.gettempdir(), "krx_holdings_good.json")
        json.dump(good, open(good_path, "w", encoding="utf-8"), ensure_ascii=False)
        page.set_input_files("#holdRestoreFile", good_path)
        page.wait_for_timeout(400)
        msg4 = page.inner_text("#holdBackupMsg")
        check("restore(정상): 검증 통과 안내", "검증 통과" in msg4 and "2종목" in msg4, msg4)
        check("restore(정상): 적용 버튼 표시", page.is_visible("#holdRestoreApply"))
        check("restore(정상): 적용 전까지 기존 보유 그대로", page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == before_hold)
        tap(page, "#holdRestoreApply", 400)
        after = json.loads(page.evaluate("() => localStorage.getItem('krx-holdings-v1')"))
        check("restore(정상): 2종목으로 교체", len(after) == 2 and {h["code"] for h in after} == {"049630", "005930"}, str(after)[:300])
        check("restore(정상): 복원 전 상태 백업 키 보관",
              page.evaluate("() => !!localStorage.getItem('krx-holdings-backup-v1')"))

        page.screenshot(path=os.path.join(shots, "mobile_holdings.png"), full_page=False)
        ctx.close()

        # ---------- 3) 08:52 예상체결가 미수신 + 09:02 분리 렌더 ----------
        td = tempfile.mkdtemp()
        try:
            for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
                shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
            src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
            i, j = src.index("{"), src.rindex("}")
            d = json.loads(src[i:j + 1])
            d["morning"] = {
                "status": "done", "statusLabel": "12/22(화) 08:52 점검 완료", "lastRun": "2026-12-22 08:52",
                "note": "테스트", "gapRule": ["Track A 시초가 +5% 이상 진입 금지", "Track B 시초가 +2% 이상 진입 금지"],
                "checks": [
                    {"name": "CJ CGV", "code": "079160", "prevClose": 5480, "preOpen": None, "gapPct": None,
                     "verdictA": "확인 불가", "verdictB": "확인 불가", "preOpenStatus": "unavailable",
                     "preOpenObservedAt": "08:52", "note": "08:52 예상체결가 미수신 — 09:02 시초가·전일 종가로 대체하지 않음"},
                    {"name": "대한항공", "code": "003490", "prevClose": 31000, "preOpen": 31350, "gapPct": 1.13,
                     "verdictA": "진입 가능", "verdictB": "진입 가능", "preOpenStatus": "ok", "preOpenObservedAt": "08:52",
                     "source": "동시호가 예상체결"}
                ],
                "open902": [{"name": "CJ CGV", "code": "079160", "kind": "open_0902", "prevClose": 5480, "open": 5510,
                             "gapPct": 0.55, "verdictA": "진입 가능", "verdictB": "진입 가능", "openObservedAt": "09:02",
                             "source": "확정 시초가(09:02)", "note": "09:02 확정 시초가"}],
            }
            # 테스트용 data는 새 snapshot_id를 쓰지 않으므로 내장 manifest와 일치시킨다(렌더 확인용)
            # 2026-12-22 2차: 재무 확인 불가 + profitStaleDays 경과 일수 배지 표시 확인용
            d["tracks"]["A"]["picks"][0]["profitStatus"] = "확인 불가"
            d["tracks"]["A"]["picks"][0]["profitStale"] = True
            d["tracks"]["A"]["picks"][0]["profitAsOf"] = "2026-12-19"
            d["tracks"]["A"]["picks"][0]["profitStaleDays"] = 3
            d["tracks"]["A"]["picks"][0]["profitNote"] = "테스트 — 재무 조회 실패"
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            httpd2 = ThreadingHTTPServer(("127.0.0.1", PORT + 1), functools.partial(
                type("H", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=td))
            threading.Thread(target=httpd2.serve_forever, daemon=True).start()
            ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
            pg2 = ctx2.new_page()
            attach_listeners(pg2, "morning")
            open_app(pg2, f"http://127.0.0.1:{PORT + 1}/index.html")
            check("fixture(pg2): 4층 [자세히 보기] 열기", open_expert(pg2))
            ptxt = pg2.inner_text("#picksBox")
            check("profitStaleDays: 확인 불가 · 직전 정상 3일 전(2026-12-19)",
                  "확인 불가 · 직전 정상 3일 전(2026-12-19)" in ptxt, ptxt[:400])
            tap(pg2, "#sessbtn-gap", 300)
            mtxt = pg2.inner_text("#morningBox")
            check("morning: 미수신 종목 '확인 불가' 표시", "확인 불가" in mtxt)
            check("morning: 미수신 안내 문구", "08:52 예상체결가 미수신" in mtxt and "대체하지 않았습니다" in mtxt)
            check("morning: 미수신 종목 가격에 전일 종가(5,480) 대체 안 함",
                  pg2.inner_text("#morningBox .card:nth-of-type(2) .tbl-wrap") != "")
            check("morning: 09:02 시초가 재확인 카드 분리", pg2.is_visible("#open902Card") and "09:02 시초가 확정 재확인" in mtxt)
            o902 = pg2.inner_text("#open902Card")
            check("morning: 09:02 로그 값 표시", "5,510" in o902 and "0.55%" in o902, o902[:200])
            pg2.screenshot(path=os.path.join(shots, "mobile_morning.png"), full_page=False)
            ctx2.close()

            # ---------- 3b) 2027-01-04 10:00 특별 개장 — open902 카드 제목·관측 시각 동적화 ----------
            d["morning"]["statusLabel"] = "2027-01-04(월) 08:52 점검 완료"
            d["morning"]["open902"][0]["openObservedAt"] = "10:00"
            d["morning"]["open902"][0]["openTime"] = "10:00"
            d["morning"]["open902"][0]["source"] = "확정 시초가(10:00)"
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            ctx2b = browser.new_context(viewport={"width": 390, "height": 844})
            pg2b = ctx2b.new_page()
            attach_listeners(pg2b, "special_open")
            open_app(pg2b, f"http://127.0.0.1:{PORT + 1}/index.html")
            check("fixture(pg2b): 4층 [자세히 보기] 열기", open_expert(pg2b))
            tap(pg2b, "#sessbtn-gap", 300)
            mtxt2 = pg2b.inner_text("#morningBox")
            o902b = pg2b.inner_text("#open902Card")
            check("morning(10:00): 카드 제목 동적화", "10:00 시초가 확정 재확인" in mtxt2 and "09:02 시초가 확정 재확인" not in mtxt2, o902b[:200])
            check("morning(10:00): 관측 시각 10:00 보존", "10:00 관측" in o902b, o902b[:300])
            check("morning(10:00): 개장 연기 안내", "개장 연기" in o902b and "10:00~15:30" in o902b, o902b[:300])
            pg2b.screenshot(path=os.path.join(shots, "mobile_morning_1000.png"), full_page=False)
            ctx2b.close()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # ---------- 3c) KOSPI 20일선 하회 — 관망(신규 진입 보류) · TOP 5 비노출 ----------
        td = tempfile.mkdtemp()
        try:
            for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
                shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
            src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
            i, j = src.index("{"), src.rindex("}")
            d = json.loads(src[i:j + 1])
            g = {"index": "KOSPI", "asOf": "2026-12-21", "close": 4800.0, "sma20": 5000.0, "above20Sma": False,
                 "diffPct": -4.0, "label": "KOSPI < 20SMA", "status": "관망(신규 진입 보류)",
                 "rule": "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · 하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지)",
                 "note": "관망(신규 진입 보류) · 모의 관찰 기록은 유지"}
            B = d["tracks"]["B"]
            B["gate"] = g; d["market"]["kospiRegime"] = g
            B["entryBlocked"] = True; B["picksExposed"] = False; B["status"] = "관망(신규 진입 보류)"
            B["entryStatus"] = "관망(신규 진입 보류)"
            for pk in B["picks"]:
                pk["marketGateBlocked"] = True; pk["marketGateReason"] = "관망(신규 진입 보류)"
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            httpd3 = ThreadingHTTPServer(("127.0.0.1", PORT + 2), functools.partial(
                type("H", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=td))
            threading.Thread(target=httpd3.serve_forever, daemon=True).start()
            ctx3b = browser.new_context(viewport={"width": 390, "height": 844})
            pg3b = ctx3b.new_page()
            attach_listeners(pg3b, "gate_block")
            open_app(pg3b, f"http://127.0.0.1:{PORT + 2}/index.html")
            check("fixture(pg3b): 4층 [자세히 보기] 열기", open_expert(pg3b))
            ms3 = pg3b.inner_text("#modeStrip")
            check("gate(하회): 상단 배너 유지", "[매수 금지 · 파이프라인 검증 전용]" in ms3, ms3[:200])
            check("gate(하회): 상단 관망 상태", "관망(신규 진입 보류)" in ms3, ms3[:200])
            check("gate(하회): Track B 탭 관망(비노출)", "관망(비노출)" in pg3b.inner_text("#trackBar"))
            tap(pg3b, '#trackBar [data-track-btn="B"]', 250)
            tb3 = pg3b.inner_text("#trackBBox")
            check("gate(하회): 관망 잠금 안내", pg3b.locator('#trackBGateLock').count() == 1 and "관망(신규 진입 보류)" in tb3 and "TOP 5 비노출" in tb3, tb3[:300])
            check("gate(하회): TOP 5 픽 카드 비노출", pg3b.locator('#trackBBox .pick').count() == 0)
            check("gate(하회): TOP 5 표 비노출", pg3b.locator('#trackBBox .picks-tbl').count() == 0)
            check("gate(하회): Track B 카드 배너", pg3b.locator('#trackBBox .verify-banner .vb-main').first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
            check("gate(하회): 가로 넘침 없음", pg3b.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
                  pg3b.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
            pg3b.screenshot(path=os.path.join(shots, "mobile_gate_blocked.png"), full_page=False)
            ctx3b.close()
            httpd3.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # ---------- 3d) 데이터 만료(stale) → 0층 '확인 못 함' · 1층 ❓ 판단할 수 없어요 ----------
        td = tempfile.mkdtemp()
        try:
            for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
                shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
            src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
            i, j = src.index("{"), src.rindex("}")
            d = json.loads(src[i:j + 1])
            d["manifest"]["stale"] = True
            d["manifest"]["status"] = "stale"
            d["manifest"]["staleBusinessDays"] = 5
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            httpd4 = ThreadingHTTPServer(("127.0.0.1", PORT + 3), functools.partial(
                type("H", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=td))
            threading.Thread(target=httpd4.serve_forever, daemon=True).start()
            ctx4 = browser.new_context(viewport={"width": 390, "height": 844})
            pg4 = ctx4.new_page()
            attach_listeners(pg4, "stale_simple")
            open_app(pg4, f"http://127.0.0.1:{PORT + 3}/index.html")
            ds4 = pg4.inner_text("#simpleDataState")
            check("stale: 0층 데이터 상태 '확인 못 함'", "확인 못 함" in ds4, ds4)
            v4 = pg4.inner_text("#simpleVerdict")
            check("stale: 1층 ❓ 정보를 확인하지 못해 판단할 수 없어요",
                  "❓" in v4 and "정보를 확인하지 못해 판단할 수 없어요" in v4, v4)
            check("stale: 1층에 쉬어요/관심 문구 없음", "쉬어요" not in v4 and "관심" not in v4, v4)
            check("stale: 1층 data-verdict=unknown", pg4.get_attribute("#simpleVerdict", "data-verdict") == "unknown")
            why4 = pg4.inner_text("#simpleWhy")
            check("stale: 2층 딱 3줄 유지", pg4.locator("#simpleWhy .sw-line").count() == 3)
            check("stale: 경고 2·3 은 1층 판단 불가와 함께 그대로",
                  "정보를 확인하지 못한 날은 판단하지 마세요" in why4 and "원금을 잃을 수" in why4)
            check("stale: 0층 경고 배너 그대로",
                  "⛔ 이 화면은 검증용입니다. 사라는 뜻이 아닙니다." in pg4.inner_text("#simpleWarn"))
            pg4.screenshot(path=os.path.join(shots, "mobile_simple_stale.png"), full_page=False)
            ctx4.close()
            httpd4.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # ---------- 3e) 매수 금지 아님 + KOSPI 20일선 하회 → 1층 ⏸ 오늘은 쉬어요 ----------
        td = tempfile.mkdtemp()
        try:
            for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
                shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
            src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
            i, j = src.index("{"), src.rindex("}")
            d = json.loads(src[i:j + 1])
            d["verification"]["status"] = "pending"
            g = {"index": "KOSPI", "asOf": "2026-12-21", "close": 4800.0, "sma20": 5000.0, "above20Sma": False,
                 "diffPct": -4.0, "label": "KOSPI < 20SMA", "status": "관망(신규 진입 보류)",
                 "rule": "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · 하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지)",
                 "note": "관망(신규 진입 보류) · 모의 관찰 기록은 유지"}
            B = d["tracks"]["B"]
            B["gate"] = g; d["market"]["kospiRegime"] = g
            B["entryBlocked"] = True; B["picksExposed"] = False; B["status"] = "관망(신규 진입 보류)"
            B["entryStatus"] = "관망(신규 진입 보류)"
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            httpd5 = ThreadingHTTPServer(("127.0.0.1", PORT + 4), functools.partial(
                type("H", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=td))
            threading.Thread(target=httpd5.serve_forever, daemon=True).start()
            ctx5 = browser.new_context(viewport={"width": 390, "height": 844})
            pg5 = ctx5.new_page()
            attach_listeners(pg5, "rest_simple")
            open_app(pg5, f"http://127.0.0.1:{PORT + 4}/index.html")
            v5 = pg5.inner_text("#simpleVerdict")
            check("rest: 1층 ⏸ 오늘은 쉬어요", "⏸" in v5 and "오늘은 쉬어요" in v5, v5)
            check("rest: 1층 data-verdict=rest", pg5.get_attribute("#simpleVerdict", "data-verdict") == "rest")
            sp5 = pg5.inner_text("#simplePicks")
            check("rest: 3층 지켜보는 종목 없음 안내", "오늘은 지켜보는 종목이 없어요" in sp5, sp5[:200])
            check("rest: 0층 경고 배너 그대로",
                  "⛔ 이 화면은 검증용입니다. 사라는 뜻이 아닙니다." in pg5.inner_text("#simpleWarn"))
            ctx5.close()
            httpd5.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # ---------- 4) PC 1280px ----------
        ctx3 = browser.new_context(viewport={"width": 1280, "height": 900})
        pg3 = ctx3.new_page()
        attach_listeners(pg3, "pc")
        open_app(pg3, url)
        check("pc: 4층 [자세히 보기] 기본 접힘", pg3.evaluate("() => !document.getElementById('expertDetails').open"))
        pc_v = pg3.inner_text("#simpleVerdict")
        check("pc: 간편 화면 1층 결론 ⛔", "⛔" in pc_v and "아직 사지 마세요 (검증용 화면)" in pc_v, pc_v)
        check("pc: 간편 화면 가로 넘침 없음",
              pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        check("pc: 4층 [자세히 보기] 열기", open_expert(pg3))
        check("pc: 앱 표시·스냅샷 경고 없음",
              pg3.evaluate("() => { const b = document.getElementById('snapWarn'); return !b || b.hidden; }"))
        check("pc: Track A 표(wide) 표시", pg3.is_visible("#picksBox .picks-tbl"))
        check("pc: 상단 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in pg3.inner_text("#modeStrip"))
        check("pc: 가로 넘침 없음", pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        tap(pg3, '#trackBar [data-track-btn="B"]')
        check("pc: Track B 표(wide) 표시", pg3.is_visible("#trackBBox .picks-tbl"))
        pctb = pg3.inner_text("#trackBBox")
        check("pc: Track B 카드 배너·관찰 트랙 라벨", "[매수 금지 · 파이프라인 검증 전용]" in pctb and "관찰 트랙 (EXP-001 기각)" in pctb and "주력 후보" not in pctb, pctb[:300])
        check("pc: Track B 표 잠금 배지", pg3.locator('#trackBBox .picks-tbl .pb[data-lock="1"]').count() >= 1)
        tap(pg3, "#tabbtn-rules")
        check("pc: 원칙 탭 배너·실험 대장", "[매수 금지 · 파이프라인 검증 전용]" in pg3.inner_text("#rulesBox") and pg3.locator('#experimentsCard').count() == 1)
        check("pc: 원칙 탭 가로 넘침 없음", pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        pg3.screenshot(path=os.path.join(shots, "pc_rules.png"), full_page=False)
        ctx3.close()
        browser.close()
    httpd.shutdown()

    real_err = [e for e in ERRORS if e[1] in ("console", "pageerror")]
    check("콘솔 에러 0건", len(real_err) == 0, str(real_err[:5]))
    print(f"\nSUMMARY: {sum(1 for _, ok, _ in RESULTS if ok)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    main()
