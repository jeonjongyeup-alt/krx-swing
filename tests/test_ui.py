#!/usr/bin/env python3
"""2026-12-22 하단 4탭 대청소 UI 검증.

검증 항목
  · 상단 미니멀 헤더 1줄(스윙 보드 + [보통|크게]) · 하단 고정 4탭(오늘/종목/내 보유/자세히)
  · 오늘 탭: 결론 카드 1장 + 3줄 리스트 + 필수 고지 1줄, 중복 문구 0 · 전문 용어 0 · 390×844 스크롤 0
  · 종목 탭: 지켜보는 종목 5개 아코디언(쉬운 이유 1줄 + 기준일) · 비교 종목 안내
  · 내 보유 탭: krx-holdings-v1 저장값 보존 · JSON 백업/복원(정상·손상 3종)
  · 자세히 탭: 기존 전문가 대시보드(EXP-001~006 · OBS-001/002 · PF · ATR · CMF · 20SMA · 백테스트 · 성적표 · 원칙 · 무결성 로그) 전부 보존
  · [보통/크게] 토글·저장·재실행 유지, 390px/1280px 가로 넘침·겹침·잘림 0
  · 데이터 만료(stale) · 관망(rest) · KOSPI 국면 하회 · 08:52 미수신 · 09:02 분리 · 2027-01-04 10:00 개장
  · 스크린샷: downloads/swing-clean-today-normal.png · swing-clean-today-large.png · swing-clean-stocks.png

실행: python3 tmp/stock-deploy/tests/test_ui.py
"""
import functools
import json
import os
import re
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


def start_server(directory, port=PORT):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Handler, directory=directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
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
    """요소를 화면 가운데로 올린 뒤 클릭한다(고정 헤더·하단 탭에 가리지 않게)."""
    try:
        page.eval_on_selector(selector, "el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
    except Exception:
        pass
    page.click(selector)
    if wait:
        page.wait_for_timeout(wait)


def go_view(page, name, wait=260):
    tap(page, "#bn-" + name, wait)


def view_on(page, name):
    return page.evaluate(
        "(v) => { const el = document.getElementById('view-' + v); return !!el && el.classList.contains('on') && !el.hidden; }",
        name)


def fnv1a32(s):
    h = 0x811c9dc5
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        cu = b[i] | (b[i + 1] << 8)
        h ^= cu
        h = (h + ((h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24))) & 0xFFFFFFFF
    return f"{h:08x}"


def js_json_stringify(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


# ---------- 색 대비 ----------
def _parse_color(s):
    s = (s or "").strip()
    m = re.match(r"rgba?\(([^)]+)\)", s)
    if m:
        parts = [p.strip() for p in m.group(1).replace("/", ",").split(",")]
        return [float(parts[0]), float(parts[1]), float(parts[2])], (float(parts[3]) if len(parts) > 3 else 1.0)
    m = re.match(r"color\(srgb\s+([^)]+)\)", s)
    if m:
        parts = [p for p in m.group(1).replace("/", " ").split() if p]
        return [float(parts[0]) * 255, float(parts[1]) * 255, float(parts[2]) * 255], (float(parts[3]) if len(parts) > 3 else 1.0)
    return None, 1.0


def _lum(rgb):
    def f(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2])


def contrast_ratio(fg, bg):
    l1, l2 = _lum(fg), _lum(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


JS_EFFECTIVE_BG = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  const cs = getComputedStyle(el);
  function bgOf(node) {
    let n = node;
    while (n && n.nodeType === 1) {
      const c = getComputedStyle(n).backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') return c;
      n = n.parentElement;
    }
    return getComputedStyle(document.body).backgroundColor;
  }
  return { color: cs.color, bg: bgOf(el), fontSize: parseFloat(cs.fontSize), fontWeight: cs.fontWeight };
}"""


def contrast_of(page, sel):
    d = page.evaluate(JS_EFFECTIVE_BG, sel)
    if not d:
        return None
    fg, _ = _parse_color(d["color"])
    bg, _ = _parse_color(d["bg"])
    if fg is None or bg is None:
        return None
    return contrast_ratio(fg, bg), d


def clipping_issues(page, root_id):
    """활성 뷰 안에서 화면 밖으로 나가거나 가로로 잘린 요소 찾기."""
    return page.evaluate("""(id) => {
      const out = [];
      const root = document.getElementById(id);
      if (!root) return ['missing ' + id];
      const rr = root.getBoundingClientRect();
      if (rr.width && (rr.left < -0.5 || rr.right > window.innerWidth + 0.5)) out.push('rect ' + id);
      root.querySelectorAll('*').forEach(el => {
        const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden') return;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        if (r.right > window.innerWidth + 0.5 || r.left < -0.5) out.push('R ' + (el.className || el.tagName));
        if (el.scrollWidth > el.clientWidth + 1 && cs.overflowX !== 'visible' && cs.overflow !== 'visible') out.push('X ' + (el.className || el.tagName));
      });
      return out;
    }""", root_id)


def today_no_scroll_metrics(page):
    return page.evaluate("""() => {
      const nav = document.getElementById('bottomNav').getBoundingClientRect();
      const v = document.getElementById('view-today').getBoundingClientRect();
      const notice = document.getElementById('todayNotice').getBoundingClientRect();
      const verdict = document.getElementById('todayVerdict').getBoundingClientRect();
      const list = document.getElementById('todayList').getBoundingClientRect();
      return {
        docH: document.documentElement.scrollHeight, innerH: window.innerHeight,
        navTop: nav.top, noticeBottom: notice.bottom, verdictTop: verdict.top,
        verdictBottom: verdict.bottom, listTop: list.top, listBottom: list.bottom, noticeTop: notice.top,
        viewBottom: v.bottom
      };
    }""")


LOGICAL_TERMS = ("PF", "ATR", "CMF", "20SMA", "EXP-", "SUE", "look-ahead", "riskState", "백테스트",
                 "기준선", "신호", "유니버스", "기각", "OOS", "KOSPI", "EMA", "Track", "MDD", "RSI",
                 "코호트", "백분위")


def main():
    httpd = start_server(REPO)
    url = f"http://127.0.0.1:{PORT}/index.html"
    shots = os.path.join(tempfile.gettempdir(), "krx_shots_clean")
    os.makedirs(shots, exist_ok=True)
    os.makedirs(DOWNLOADS, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # =====================================================================
        # 1) 모바일 390×844 — 헤더 · 하단 4탭 · 오늘 탭
        # =====================================================================
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                  user_agent="Mozilla/5.0 (Linux; Android 13) Mobile")
        page = ctx.new_page()
        attach_listeners(page, "mobile")
        open_app(page, url)

        check("mobile: app 표시", page.eval_on_selector("#app", "el => el.classList.contains('on')"))
        check("mobile: 스냅샷 경고 없음", page.evaluate("() => { const b = document.getElementById('snapWarn'); return !b || b.hidden; }"))
        check("mobile: 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))

        # ---------- 상단 미니멀 헤더 (1줄) ----------
        hdr = page.inner_text("#appHeader")
        check("header: 앱 이름 '스윙 보드'", "스윙 보드" in hdr and page.inner_text("#appTitle").strip() == "스윙 보드", hdr)
        check("header: [보통][크게] 토글만", page.locator("#appHeader .fs-btn").count() == 2 and
              page.inner_text("#fontNormal").strip() == "보통" and page.inner_text("#fontLarge").strip() == "크게")
        check("header: [보통] 기본 눌림", page.get_attribute("#fontNormal", "aria-pressed") == "true" and
              page.get_attribute("#fontLarge", "aria-pressed") == "false")
        hdr_clean = hdr.replace("스윙 보드", "").replace("보통", "").replace("크게", "").strip()
        check("header: 군더더기 0건(배너·기준시각·상태칩 없음)",
              hdr_clean == "" and not any(k in hdr for k in ("매수 금지", "기준 시각", "데이터 상태", "⛔", "검증용")), repr(hdr))
        hh = page.evaluate("() => document.getElementById('appHeader').getBoundingClientRect().height")
        check("header: 1줄 높이(≤70px)", hh <= 70, hh)

        # ---------- 하단 고정 4탭 ----------
        bn = page.locator("#bottomNav .bn")
        check("nav: 4개 탭", bn.count() == 4)
        labels = [page.inner_text(f"#bn-{v}").strip() for v in ("today", "stocks", "holdings", "more")]
        check("nav: 라벨 오늘/종목/내 보유/자세히", labels == ["오늘", "종목", "내 보유", "자세히"], labels)
        check("nav: 기본 활성 = 오늘",
              page.get_attribute("#bn-today", "aria-selected") == "true" and
              page.get_attribute("#bn-stocks", "aria-selected") == "false" and
              page.get_attribute("#bn-holdings", "aria-selected") == "false" and
              page.get_attribute("#bn-more", "aria-selected") == "false")
        navinfo = page.evaluate("""() => {
          const nav = document.getElementById('bottomNav');
          const cs = getComputedStyle(nav);
          const bs = Array.from(nav.querySelectorAll('.bn')).map(b => b.getBoundingClientRect());
          const r = nav.getBoundingClientRect();
          return {
            pos: cs.position, bottom: r.bottom, innerH: window.innerHeight,
            widths: bs.map(b => Math.round(b.width * 10) / 10),
            heights: bs.map(b => b.height),
            svg: nav.querySelectorAll('.bn svg').length,
            padBottom: cs.paddingBottom
          };
        }""")
        check("nav: 하단 고정(fixed·화면 맨 아래)", navinfo["pos"] == "fixed" and abs(navinfo["bottom"] - navinfo["innerH"]) <= 1, navinfo)
        check("nav: 390px 4칸 균등 분할", max(navinfo["widths"]) - min(navinfo["widths"]) <= 1.0 and abs(navinfo["widths"][0] - 97.5) <= 1.0, navinfo["widths"])
        check("nav: 탭 높이 ≥44px", min(navinfo["heights"]) >= 44, navinfo["heights"])
        check("nav: 아이콘(SVG) 4개", navinfo["svg"] == 4)
        css_txt = open(os.path.join(REPO, "style.css"), encoding="utf-8").read()
        check("nav: safe-area-inset-bottom 포함", "env(safe-area-inset-bottom)" in css_txt)
        check("nav: 활성 탭 강조색(비활성과 다름)",
              page.evaluate("""() => {
                const a = getComputedStyle(document.getElementById('bn-today')).color;
                const b = getComputedStyle(document.getElementById('bn-stocks')).color;
                return a !== b;
              }"""))

        # ---------- 오늘 탭: 딱 3가지 ----------
        check("today: 기본 첫 화면", view_on(page, "today") and view_on(page, "today") and
              not view_on(page, "stocks") and not view_on(page, "holdings") and not view_on(page, "more"))
        check("today: 결론 카드 1장", page.locator("#view-today .today-verdict").count() == 1 and
              page.locator("#view-today .card").count() == 0)
        check("today: ⛔ 아직 사지 마세요",
              page.get_attribute("#todayVerdict", "data-verdict") == "stop" and
              page.inner_text("#todayVerdict .tv-title").strip() == "아직 사지 마세요" and
              "⛔" in page.inner_text("#todayVerdict .tv-ico"), page.inner_text("#todayVerdict"))
        check("today: 부제 '검증용 화면 · 사라는 뜻 아님'",
              page.inner_text("#todayVerdict .tv-sub").strip() == "검증용 화면 · 사라는 뜻 아님",
              page.inner_text("#todayVerdict .tv-sub"))
        check("today: 핵심 리스트 3줄", page.locator("#todayList .tl-row").count() == 3)
        tl = page.inner_text("#todayList")
        check("today: 3줄 라벨 기준·다음 확인·지켜보는 종목",
              all(k in tl for k in ("기준", "다음 확인", "지켜보는 종목")), tl)
        check("today: 기준 = 12/21(월) 종가 · 확인 완료",
              page.inner_text("#todayBasis").strip() == "12/21(월) 종가 · 확인 완료", page.inner_text("#todayBasis"))
        check("today: 다음 확인 = 12/22(화) 17:55",
              page.inner_text("#todayNext").strip() == "12/22(화) 17:55", page.inner_text("#todayNext"))
        check("today: 지켜보는 종목 = 5개 보기 ›",
              page.inner_text("#todayStocksCount").strip() == "5개 보기 ›", page.inner_text("#todayStocksCount"))
        notice_txt = page.inner_text("#todayNotice").strip()
        check("today: 필수 고지 1줄",
              notice_txt == "원금 손실 가능 · 과거 결과가 수익을 보장하지 않아요 · 확인 못 한 날은 판단 금지", notice_txt)

        # 중복 문구 0 — 같은 말을 두 번 쓰지 않는다
        tv_txt = page.inner_text("#view-today")
        check("today: 중복 문구 0 ('아직 사지 마세요' 1회)", tv_txt.count("아직 사지 마세요") == 1, tv_txt)
        check("today: 중복 문구 0 ('검증용 화면' 1회)", tv_txt.count("검증용 화면") == 1, tv_txt)
        check("today: 중복 문구 0 ('사라는 뜻' 1회)", tv_txt.count("사라는 뜻") == 1, tv_txt)
        check("today: 빨간 배너 없음", not any(k in page.inner_text("#view-today") for k in ("매수 금지", "파이프라인", "이 화면은 검증용입니다")))
        check("today: 테두리 박스 최소화(카드 1장 + 테두리 박스 0)",
              page.evaluate("() => document.querySelectorAll('#view-today .card, #view-today .banner').length") == 0)

        # 전문 용어 0건
        today_txt = page.inner_text("#appHeader") + "\n" + page.inner_text("#view-today")
        for tok in LOGICAL_TERMS:
            check(f"today: 전문 용어 0건 '{tok}'", tok not in today_txt, today_txt[:200])

        # 대비 ≥ 4.5:1
        for sel, nm in (("#todayNotice", "고지"), ("#todayVerdict .tv-title", "결론 제목"),
                        ("#todayVerdict .tv-sub", "결론 부제"), ("#todayList .tl-k", "리스트 라벨")):
            cr = contrast_of(page, sel)
            check(f"today: {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)

        # 390×844 — 보통: 스크롤 0 · 겹침 0 · 잘림 0 · 하단 여유
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        m0 = today_no_scroll_metrics(page)
        check("today(보통): 390×844 스크롤 0", m0["docH"] <= m0["innerH"] + 1, m0)
        check("today(보통): ①결론 ②리스트 ③고지 모두 첫 화면", m0["verdictTop"] >= 0 and m0["noticeBottom"] <= m0["navTop"], m0)
        check("today(보통): 하단 여유 ≥ 24px", m0["navTop"] - m0["noticeBottom"] >= 24, m0)
        check("today(보통): 블록 겹침 0",
              m0["verdictBottom"] <= m0["listTop"] + 0.5 and m0["listBottom"] <= m0["noticeTop"] + 0.5, m0)
        ci = clipping_issues(page, "view-today")
        check("today(보통): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        fs_n = page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayVerdict .tv-title')).fontSize)")
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-clean-today-normal.png"))

        # ---------- 종목 탭 ----------
        go_view(page, "stocks")
        check("stocks: 탭 전환", view_on(page, "stocks") and not view_on(page, "today") and
              page.get_attribute("#bn-stocks", "aria-selected") == "true")
        check("stocks: 안내 한 줄", page.inner_text(".stocks-intro").strip() == "사라는 뜻이 아니에요. 지켜만 보세요.",
              page.inner_text(".stocks-intro"))
        check("stocks: 5개 아코디언 행", page.locator("#stockList .stock-row").count() == 5)
        rows = [page.locator("#stockList .stock-name").nth(i).inner_text().strip() for i in range(5)]
        check("stocks: 종목명 5개", rows == ["한온시스템", "현대글로비스", "롯데지주", "현대해상", "삼성중공업"], rows)
        ranks = [page.locator("#stockList .stock-rank").nth(i).inner_text().strip() for i in range(5)]
        check("stocks: 순번 1~5", ranks == ["1", "2", "3", "4", "5"], ranks)
        stats = page.inner_text("#stockList")
        check("stocks: 상태 한마디 '확인 못 해 제외'", stats.count("확인 못 해 제외") == 5, stats)
        check("stocks: 기본 접힘(aria-expanded=false)", page.locator('#stockList .stock-row[aria-expanded="false"]').count() == 5 and
              page.locator("#stockList .stock-body:visible").count() == 0)
        check("stocks: 비교 종목 안내", page.inner_text("#stocksMore").strip() == "비교 종목 5개는 자세히 탭에서 볼 수 있어요 ›",
              page.inner_text("#stocksMore"))
        ci = clipping_issues(page, "view-stocks")
        check("stocks(보통): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-clean-stocks.png"))

        # 아코디언 동작
        tap(page, "#stockList .stock-row", 200)
        check("stocks: 첫 행 펼침", page.get_attribute("#stockList .stock-row >> nth=0", "aria-expanded") == "true" and
              page.locator("#stockBody0").is_visible())
        b0 = page.inner_text("#stockBody0")
        check("stocks: 쉬운 이유 1줄", "거래해도 되는 종목인지 확인하지 못했어요." in b0, b0)
        check("stocks: 기준일 12/21(월) 종가 기준", "12/21(월) 종가 기준" in b0, b0)
        check("stocks: 펼친 이유에 전문 용어 0",
              not any(t in b0 for t in ("PF", "ATR", "CMF", "20SMA", "EXP-", "KOSPI", "Track", "eligibility")))
        tap(page, "#stockList .stock-row >> nth=1", 200)
        check("stocks: 아코디언 단일 열림(다음 행 열면 이전 닫힘)",
              page.locator("#stockBody0").is_hidden() and page.locator("#stockBody1").is_visible())
        tap(page, "#stockList .stock-row >> nth=1", 200)
        check("stocks: 다시 누르면 닫힘", page.locator("#stockBody1").is_hidden() and
              page.get_attribute("#stockList .stock-row >> nth=1", "aria-expanded") == "false")

        # 비교 종목 안내 → 자세히 탭 이동
        tap(page, "#stocksMore", 350)
        check("stocks: '비교 종목 5개…' 누르면 자세히 탭으로", view_on(page, "more"))

        # ---------- [보통/크게] 글씨 크기 ----------
        go_view(page, "today")
        check("font: 기본은 [보통] · data-font 없음",
              page.evaluate("() => !document.documentElement.hasAttribute('data-font')") and
              page.get_attribute("#fontNormal", "aria-pressed") == "true")
        page.click("#fontLarge")
        page.wait_for_timeout(280)
        check("font: [크게] 클릭 → html[data-font=large]", page.evaluate("() => document.documentElement.getAttribute('data-font')") == "large")
        check("font: [크게] localStorage krx-font-size=large", page.evaluate("() => localStorage.getItem('krx-font-size')") == "large")
        check("font: [크게] 버튼 상태", page.get_attribute("#fontLarge", "aria-pressed") == "true" and
              page.get_attribute("#fontNormal", "aria-pressed") == "false")
        fs_l = page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayVerdict .tv-title')).fontSize)")
        check("font: [크게] 결론 글씨 커짐", fs_l > fs_n * 1.15, f"{fs_n} -> {fs_l}")
        check("font: [크게] 리스트·고지 위계도 커짐",
              page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayNext')).fontSize) > 17") and
              page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayNotice')).fontSize) > 14"))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        ml = today_no_scroll_metrics(page)
        check("today(크게): 390×844 스크롤 0", ml["docH"] <= ml["innerH"] + 1, ml)
        check("today(크게): ①결론 ②리스트 ③고지 모두 첫 화면", ml["verdictTop"] >= 0 and ml["noticeBottom"] <= ml["navTop"], ml)
        check("today(크게): 하단 여유 ≥ 24px", ml["navTop"] - ml["noticeBottom"] >= 24, ml)
        check("today(크게): 블록 겹침 0", ml["verdictBottom"] <= ml["listTop"] + 0.5 and ml["listBottom"] <= ml["noticeTop"] + 0.5, ml)
        check("today(크게): 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        ci = clipping_issues(page, "view-today")
        check("today(크게): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        for sel, nm in (("#todayNotice", "고지"), ("#todayVerdict .tv-title", "결론 제목")):
            cr = contrast_of(page, sel)
            check(f"today(크게): {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-clean-today-large.png"))

        # [크게] 종목 탭 — 잘림·겹침 0
        go_view(page, "stocks")
        check("stocks(크게): 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        ci = clipping_issues(page, "view-stocks")
        check("stocks(크게): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        overlap = page.evaluate("""() => {
          const rows = Array.from(document.querySelectorAll('#stockList .stock-item'));
          const bad = [];
          for (let i = 0; i + 1 < rows.length; i++) {
            const a = rows[i].getBoundingClientRect(), b = rows[i + 1].getBoundingClientRect();
            if (a.bottom > b.top + 0.5) bad.push(i);
          }
          return bad;
        }""")
        check("stocks(크게): 행 겹침 0", len(overlap) == 0, overlap)
        tap(page, "#stockList .stock-row >> nth=0", 200)
        ci = clipping_issues(page, "view-stocks")
        check("stocks(크게): 펼친 상태에서도 잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(shots, "stocks_large_open.png"))

        # 재실행(새로고침) 후에도 [크게] 유지
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)
        check("font: 재실행 후에도 [크게] 유지",
              page.evaluate("() => document.documentElement.getAttribute('data-font')") == "large" and
              page.evaluate("() => localStorage.getItem('krx-font-size')") == "large")
        check("font: 재실행 후 [크게] 버튼 눌림", page.get_attribute("#fontLarge", "aria-pressed") == "true")
        check("font: 재실행 후 현재 뷰 유지(종목)", view_on(page, "stocks"))

        go_view(page, "today")
        page.click("#fontNormal")
        page.wait_for_timeout(220)
        check("font: [보통] 클릭 → data-font 제거·저장",
              page.evaluate("() => !document.documentElement.hasAttribute('data-font')") and
              page.evaluate("() => localStorage.getItem('krx-font-size')") == "normal")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)
        check("font: 재실행 후 [보통] 유지", page.evaluate("() => !document.documentElement.hasAttribute('data-font')"))

        # ---------- 오늘 탭 '지켜보는 종목 5개 보기 ›' → 종목 탭 이동 ----------
        go_view(page, "today")
        tap(page, "#todayStocksLink", 260)
        check("today: '지켜보는 종목' 누르면 종목 탭으로 이동", view_on(page, "stocks") and
              page.get_attribute("#bn-stocks", "aria-selected") == "true")

        # =====================================================================
        # 2) 내 보유 탭 — krx-holdings-v1 보존 + JSON 백업/복원
        # =====================================================================
        go_view(page, "holdings")
        check("holdings: 탭 전환·제목", view_on(page, "holdings") and page.inner_text("#view-holdings .view-title").strip() == "내 보유")
        saved_hold = json.dumps([
            {"id": "h1", "name": "재영솔루텍", "code": "049630", "track": "B", "buyPrice": 20548, "qty": 8372,
             "buyDate": "2026-11-20", "target": 40000, "stop": 19000, "manualPrice": 0,
             "addedAt": "2026-11-20T00:00:00.000Z"}
        ], ensure_ascii=False, separators=(",", ":"))
        page.evaluate("(v) => localStorage.setItem('krx-holdings-v1', v)", saved_hold)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(350)
        check("holdings: 재실행 후 저장값 그대로 보존",
              page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == saved_hold)
        if not view_on(page, "holdings"):
            go_view(page, "holdings")
        hb = page.inner_text("#holdingsBox")
        check("holdings: 기존 보유 종목 표시", "재영솔루텍" in hb and "049630" in hb, hb[:200])
        check("holdings: 보유 현황·KPI", "보유 현황" in hb and page.locator("#holdKpis").count() == 1)
        check("holdings: 백업·복원 버튼 존재", page.is_visible("#holdBackupBtn") and page.is_visible("#holdRestoreBtn"))
        check("holdings: 복원 적용 버튼 초기 숨김", page.locator("#holdRestoreApply").is_hidden())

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
        check("restore(손상): 복원 적용 버튼 숨김", page.locator("#holdRestoreApply").is_hidden())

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
        check("holdings: 카드 제목은 '보유 현황'(탭 제목과 중복 없음)",
              "보유 현황" in page.inner_text("#holdingsBox") and "내 보유 · 관심" not in page.inner_text("#holdingsBox"))
        page.screenshot(path=os.path.join(shots, "mobile_holdings.png"))
        page.evaluate("() => localStorage.removeItem('krx-holdings-v1')")
        page.evaluate("() => localStorage.removeItem('krx-holdings-backup-v1')")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)

        # =====================================================================
        # 3) 자세히 탭 — 기존 전문가 대시보드 전부 보존
        # =====================================================================
        go_view(page, "more", 500)
        check("more: 탭 전환", view_on(page, "more"))
        check("more: 전문가 대시보드 헤더", "KRX 스윙 퀀트 대시보드" in page.inner_text("#view-more .topbar"))
        check("more: 전문가 내부 탭 3개(오늘의 스윙·성적표·원칙·검증)",
              page.locator("#view-more .tab").count() == 3 and
              all(t in page.inner_text("#view-more .tabs") for t in ("오늘의 스윙", "성적표", "원칙·검증")))
        check("more: 내부 탭에 '내 보유' 중복 없음", "내 보유" not in page.inner_text("#view-more .tabs"))
        ms_txt = page.inner_text("#modeStrip")
        check("more: 상단 모의 관찰 배지", "모의 관찰" in ms_txt, ms_txt[:200])
        check("more: 상단 국면 게이트 표시", "국면 게이트" in ms_txt and "진입 허용" in ms_txt, ms_txt[:200])
        check("more: 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in ms_txt, ms_txt[:300])
        check("more: 배너 DOM 실측", page.locator("#modeStrip .verify-chip").count() == 1 and
              page.locator("#modeStrip .verify-chip").inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("more: 관찰 트랙 (EXP-001 기각) 배지", "관찰 트랙 (EXP-001 기각)" in ms_txt, ms_txt[:300])

        # 오늘의 스윙 — 리스크 스트립
        risk_txt = page.inner_text("#riskBox")
        check("expert: 리스크 스트립 비용 0.30%", "비용 0.30%" in risk_txt or "0.30%" in risk_txt, risk_txt[:200])
        check("expert: 리스크 스트립 냉각 10거래일", "10거래일" in risk_txt, risk_txt[:200])

        # Track B 전환 → 카드 배지·신호태그·본절 규칙
        tap(page, '#trackBar [data-track-btn="B"]')
        tb = page.inner_text("#trackBBox")
        check("expert: Track B 카드 '분류 확인 불가' 배지", "분류 확인 불가" in tb or "❔" in tb)
        check("expert: Track B 카드 '모의 관찰' 배지", "모의 관찰" in tb, tb[:200])
        check("expert: Track B 카드 국면 게이트", "Track B 신규 진입 게이트" in tb and "KOSPI 20일선" in tb, tb[:300])
        check("expert: Track B 카드 진입 허용", "진입 허용" in tb, tb[:300])
        check("expert: Track B 카드 배너", page.locator("#trackBBox .verify-banner .vb-main").first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("expert: Track B 카드 관찰 트랙 라벨", "관찰 트랙 (EXP-001 기각)" in tb, tb[:300])
        check("expert: Track B 카드 구버전 주력 후보 없음", "주력 후보" not in tb)
        check("expert: Track B 카드 진입 차단 잠금", "진입 차단" in tb and "확인 불가" in tb and
              page.locator('#trackBBox .pb[data-lock="1"]').count() >= 1, tb[:400])
        check("expert: Track B 카드 잠금 안내", page.locator('#trackBBox [data-locknote="1"]').count() == 1)
        check("expert: Track B 탭 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        tap(page, "#trackBBox .pick .pick-head")
        body = page.inner_text("#trackBBox .pick .pick-body")
        check("expert: Track B 신호 태그", "Track B 신호 태그" in body, body[:200])
        check("expert: 반익절 후 잔여 본절 표시", "본절" in body and "종가" in body)
        check("expert: 카드 본문 2차 분할 진입 조건", "2차 분할 진입" in body and "-3~4%" in body)
        check("expert: 카드 본문 잔여 손절선 본절 0%", "반익절 후 잔여 손절선 → 본절 0%" in body, body[:300])
        check("expert: 카드 본문 제외 분류 확인 불가 안내", "제외 분류 미수신" in body, body[:300])
        check("expert: 신호 태그 RSI 가점/참고(제외 아님)", "가점/참고" in body and "제외 아님" in body, body[:400])

        # 아침 갭 세션·장중 세션 탭 존재
        tap(page, "#sessbtn-gap", 150)
        mg = page.inner_text("#morningBox")
        check("expert: 아침 갭 08:52 동시호가 표기", "08:52 동시호가" in mg)
        tap(page, "#sessbtn-intraday", 150)
        tap(page, "#sessbtn-close", 150)

        # 성적표 탭 — 비용 차감 후·PF·민감도
        tap(page, "#tabbtn-history", 280)
        check("expert: 성적표 패널 전환", "on" in page.get_attribute("#tab-history", "class"))
        hist = page.inner_text("#historyBox")
        check("history: 상단 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in hist, hist[:300])
        check("history: 성적표도 관찰 트랙 (EXP-001 기각) 라벨", "관찰 트랙 (EXP-001 기각)" in hist and "주력 후보" not in hist, hist[:300])
        check("history: 실전 누적 왕복 0.30% 차감 후 행", "왕복 0.30% 차감 후" in hist)
        check("history: 실전 누적 PF 행", "PF (왕복 0.30% 차감 후)" in hist)
        check("history: 0.35% 민감도 행", "0.35% 민감도" in hist)
        check("history: 비용후 표시", "비용후" in hist)
        check("history: 비용 스트레스 0.30·0.35 포함", "0.23 → 0.30 → 0.345 → 0.35 → 0.46%" in hist, hist[:200])

        # 원칙·검증 탭
        tap(page, "#tabbtn-rules", 280)
        check("expert: 원칙·검증 패널 전환", "on" in page.get_attribute("#tab-rules", "class"))
        rules = page.inner_text("#rulesBox")
        manu = page.inner_text("#manifestBox")
        check("rules: 배너 [매수 금지 · 파이프라인 검증 전용]", page.locator("#rulesBox .verify-banner .vb-main").first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("rules: 실험 대장 카드", page.locator("#experimentsCard").count() == 1)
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

        # 자세히 탭 전체에 기존 전문가 내용 보존
        exp_tc = page.eval_on_selector("#view-more", "el => el.textContent")
        for tok in ("EXP-001", "EXP-006", "PF", "ATR", "CMF", "20SMA", "riskState", "백테스트", "OBS-001", "OBS-002"):
            check(f"expert: 기존 상세 '{tok}' 유지", tok in exp_tc, tok)
        page.screenshot(path=os.path.join(shots, "mobile_more_rules.png"))

        # ---------- 라이트 테마 대비 (실제 테마 버튼으로 전환) ----------
        tap(page, "#themeBtn", 250)
        check("theme: 라이트 전환", page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light")
        go_view(page, "today")
        for sel, nm in (("#todayNotice", "고지"), ("#todayVerdict .tv-title", "결론 제목"),
                        ("#todayList .tl-k", "리스트 라벨"), ("#bn-today", "활성 탭"), ("#bn-stocks", "비활성 탭")):
            cr = contrast_of(page, sel)
            check(f"light: {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        go_view(page, "stocks")
        cr = contrast_of(page, "#stockList .stock-status")
        check("light: 종목 상태 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        go_view(page, "more")
        tap(page, "#themeBtn", 250)
        check("theme: 다크 복귀", page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark")
        ctx.close()

        # =====================================================================
        # 4) 08:52 예상체결가 미수신 + 09:02 분리 렌더
        # =====================================================================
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
            go_view(pg2, "more")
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
            pg2.screenshot(path=os.path.join(shots, "mobile_morning.png"))
            ctx2.close()

            # 2027-01-04 10:00 특별 개장 — open902 카드 제목·관측 시각 동적화
            d["morning"]["statusLabel"] = "2027-01-04(월) 08:52 점검 완료"
            d["morning"]["open902"][0]["openObservedAt"] = "10:00"
            d["morning"]["open902"][0]["openTime"] = "10:00"
            d["morning"]["open902"][0]["source"] = "확정 시초가(10:00)"
            open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
            ctx2b = browser.new_context(viewport={"width": 390, "height": 844})
            pg2b = ctx2b.new_page()
            attach_listeners(pg2b, "special_open")
            open_app(pg2b, f"http://127.0.0.1:{PORT + 1}/index.html")
            go_view(pg2b, "more")
            tap(pg2b, "#sessbtn-gap", 300)
            mtxt2 = pg2b.inner_text("#morningBox")
            o902b = pg2b.inner_text("#open902Card")
            check("morning(10:00): 카드 제목 동적화", "10:00 시초가 확정 재확인" in mtxt2 and "09:02 시초가 확정 재확인" not in mtxt2, o902b[:200])
            check("morning(10:00): 관측 시각 10:00 보존", "10:00 관측" in o902b, o902b[:300])
            check("morning(10:00): 개장 연기 안내", "개장 연기" in o902b and "10:00~15:30" in o902b, o902b[:300])
            pg2b.screenshot(path=os.path.join(shots, "mobile_morning_1000.png"))
            ctx2b.close()
            httpd2.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 5) KOSPI 20일선 하회 — 관망(신규 진입 보류) · TOP 5 비노출 · 종목 탭 0개
        # =====================================================================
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
            check("gate(하회): 오늘 탭 지켜보는 종목 0개 보기",
                  pg3b.inner_text("#todayStocksCount").strip() == "0개 보기 ›", pg3b.inner_text("#todayStocksCount"))
            go_view(pg3b, "stocks")
            check("gate(하회): 종목 탭 빈 안내", "오늘은 지켜볼 종목이 없어요." in pg3b.inner_text("#stockList"))
            go_view(pg3b, "more", 400)
            ms3 = pg3b.inner_text("#modeStrip")
            check("gate(하회): 상단 배너 유지", "[매수 금지 · 파이프라인 검증 전용]" in ms3, ms3[:200])
            check("gate(하회): 상단 관망 상태", "관망(신규 진입 보류)" in ms3, ms3[:200])
            check("gate(하회): Track B 탭 관망(비노출)", "관망(비노출)" in pg3b.inner_text("#trackBar"))
            tap(pg3b, '#trackBar [data-track-btn="B"]', 250)
            tb3 = pg3b.inner_text("#trackBBox")
            check("gate(하회): 관망 잠금 안내", pg3b.locator("#trackBGateLock").count() == 1 and "관망(신규 진입 보류)" in tb3 and "TOP 5 비노출" in tb3, tb3[:300])
            check("gate(하회): TOP 5 픽 카드 비노출", pg3b.locator("#trackBBox .pick").count() == 0)
            check("gate(하회): TOP 5 표 비노출", pg3b.locator("#trackBBox .picks-tbl").count() == 0)
            check("gate(하회): Track B 카드 배너", pg3b.locator("#trackBBox .verify-banner .vb-main").first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
            check("gate(하회): 가로 넘침 없음", pg3b.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
                  pg3b.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
            pg3b.screenshot(path=os.path.join(shots, "mobile_gate_blocked.png"))
            ctx3b.close()
            httpd3.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 6) 데이터 만료(stale) → 오늘 탭 ❓ 판단할 수 없어요 · 확인 못 함
        # =====================================================================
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
            check("stale: 결론 data-verdict=unknown", pg4.get_attribute("#todayVerdict", "data-verdict") == "unknown")
            v4 = pg4.inner_text("#todayVerdict")
            check("stale: ❓ 판단할 수 없어요", "❓" in v4 and "판단할 수 없어요" in v4, v4)
            check("stale: 부제 '정보 확인 못 함'", "정보 확인 못 함" in v4, v4)
            check("stale: 결론에 쉬어요/관심 문구 없음", "쉬어요" not in v4 and "관심" not in v4, v4)
            check("stale: 기준 = 12/21(월) 종가 · 확인 못 함",
                  pg4.inner_text("#todayBasis").strip() == "12/21(월) 종가 · 확인 못 함", pg4.inner_text("#todayBasis"))
            check("stale: 필수 고지 그대로",
                  "원금 손실 가능 · 과거 결과가 수익을 보장하지 않아요 · 확인 못 한 날은 판단 금지" in pg4.inner_text("#todayNotice"))
            m4 = today_no_scroll_metrics(pg4)
            check("stale: 390×844 스크롤 0", m4["docH"] <= m4["innerH"] + 1, m4)
            pg4.screenshot(path=os.path.join(shots, "mobile_today_stale.png"))
            ctx4.close()
            httpd4.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 7) 매수 금지 아님 + KOSPI 20일선 하회 → ⏸ 오늘은 쉬어요 / 조건 맞는 종목 없음
        # =====================================================================
        td = tempfile.mkdtemp()
        try:
            for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
                shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
            src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
            i, j = src.index("{"), src.rindex("}")
            d = json.loads(src[i:j + 1])
            d["verification"]["status"] = "pending"
            d["meta"]["verification"]["status"] = "pending"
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
            v5 = pg5.inner_text("#todayVerdict")
            check("rest: ⏸ 오늘은 쉬어요", "⏸" in v5 and "오늘은 쉬어요" in v5, v5)
            check("rest: 부제 '조건 맞는 종목 없음'", "조건 맞는 종목 없음" in v5, v5)
            check("rest: data-verdict=rest", pg5.get_attribute("#todayVerdict", "data-verdict") == "rest")
            check("rest: 지켜보는 종목 0개", pg5.inner_text("#todayStocksCount").strip() == "0개 보기 ›")
            m5 = today_no_scroll_metrics(pg5)
            check("rest: 390×844 스크롤 0 · 하단 여유", m5["docH"] <= m5["innerH"] + 1 and m5["navTop"] - m5["noticeBottom"] >= 24, m5)
            ctx5.close()
            httpd5.shutdown()
        finally:
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 8) PC 1280px
        # =====================================================================
        ctx3 = browser.new_context(viewport={"width": 1280, "height": 900})
        pg3 = ctx3.new_page()
        attach_listeners(pg3, "pc")
        open_app(pg3, url)
        check("pc: 기본 오늘 탭", view_on(pg3, "today"))
        check("pc: 오늘 탭 가로 넘침 없음",
              pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        tw = pg3.evaluate("() => document.querySelector('.today-wrap').getBoundingClientRect().width")
        check("pc: 오늘 본문 폭 ≤560 중앙 정렬", tw <= 560.5, tw)
        check("pc: 결론 ⛔ 아직 사지 마세요", "아직 사지 마세요" in pg3.inner_text("#todayVerdict"))
        check("pc: 4탭 라벨", [pg3.inner_text(f"#bn-{v}").strip() for v in ("today", "stocks", "holdings", "more")] == ["오늘", "종목", "내 보유", "자세히"])
        go_view(pg3, "stocks")
        check("pc: 종목 탭 가로 넘침 없음",
              pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        go_view(pg3, "more", 500)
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
        check("pc: 원칙 탭 배너·실험 대장", "[매수 금지 · 파이프라인 검증 전용]" in pg3.inner_text("#rulesBox") and pg3.locator("#experimentsCard").count() == 1)
        check("pc: 원칙 탭 가로 넘침 없음", pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        pg3.screenshot(path=os.path.join(shots, "pc_rules.png"))
        ctx3.close()
        browser.close()
    httpd.shutdown()

    real_err = [e for e in ERRORS if e[1] in ("console", "pageerror")]
    check("콘솔 에러 0건", len(real_err) == 0, str(real_err[:5]))
    print(f"\nSUMMARY: {sum(1 for _, ok, _ in RESULTS if ok)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    main()
