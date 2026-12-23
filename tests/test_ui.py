#!/usr/bin/env python3
"""2026-12-22 스윙 보드 A안 최종 3차 마감 UI 검증.

검증 항목
  · 상단 미니멀 헤더 1줄(스윙 보드 + [보통|크게]) · 하단 고정 4탭(오늘/종목/내 보유/자세히)
  · 오늘 탭: 중립 결론 카드(⏸ 오늘 새로 볼 종목은 없어요) + 필수 고지 2줄 + 4줄 리스트
             (가격 날짜 12/21(월) 종가 (확인됨) · 검사 결과 5개 모두 확인 못 해 제외 · 다음 확인 · 검사한 종목 5개 (모두 제외) ›)
  · 종목 탭: 검사한 종목 5개 (모두 제외) — 순번 0 · 가나다순 · 아코디언(쉬운 이유 1줄 + 전일 종가·등락률 + 오늘 시초가(09:02) 갭 + 기준일) · 비교 종목 5개 (모두 제외) 보기 ›
  · 종목 아코디언 가격: 전일 종가·등락률 / 오늘 시초가·갭% / 미수신 '확인 불가' / 관측 시각 09:07 라벨 / 만료·미확인 시 '(만료)'(미확인) + 기준일 병기
  · 자세히 탭: 2중 탭 0 (내부 탭 3개 제거) → 같은 껍데기 메뉴 5줄 허브 + 상세(← 자세히 고정 · 스크롤 복원 · history 뒤로가기)
  · 상세 상단 1줄 고지(성적표·지난 검사 기록): 과거 결과는 앞으로의 수익을 보장하지 않아요 · 투자 자문 아님
  · 데이터 상태 3분리: 확인 완료 / 만료(다음 확인 시각 경과) / 미확인(schemaVersion·dataVersion 불일치 · 구형 캐시)
  · 4곳(가격 날짜·검사 결과·다음 확인·데이터 상태 꼬리표) 동시 전환 (17:54 / 18:00 / schemaVersion 불일치 / summary 누락 / 시계 되감김)
  · 기존 전문가 대시보드 전부 보존(성적표·지난 검사 기록·검사 기준·데이터 상태·비교 종목 5개)
  · 내 보유 탭: krx-holdings-v1 저장값 보존 · JSON 백업/복원(정상·손상 3종)
  · [보통/크게] 토글·저장·재실행 유지, 390px/1280px 가로 넘침·겹침·잘림 0
  · 데이터 만료(stale) · KOSPI 국면 하회 · 08:52 미수신 · 09:02 분리 · 2027-01-04 10:00 개장
  · 스크린샷: downloads/swing-final-today-normal.png · swing-final-today-large.png ·
              swing-final-stocks.png · swing-final-more.png ·
              swing-stocks-open-normal.png · swing-stocks-open-large.png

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


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_server(directory, port=PORT):
    handler = functools.partial(QuietHandler, directory=directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def attach_listeners(page, tag):
    page.on("console", lambda m: ERRORS.append((tag, "console", m.text)) if m.type == "error" else None)
    page.on("pageerror", lambda e: ERRORS.append((tag, "pageerror", str(e))))


AUTH_SCRIPT = "try { sessionStorage.setItem('krx-auth-v1', '1'); } catch (e) {}"
OPEN_CLOCK = None   # main() 에서 '다음 갱신 예정 직전'(ok 상태) 시각으로 설정 — 실제 시계와 무관하게 결정론적


def open_app(page, url):
    page.add_init_script(AUTH_SCRIPT)
    if OPEN_CLOCK:
        page.clock.install(time=OPEN_CLOCK)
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


def detail_open(page, pid=None):
    vis = page.evaluate("() => { const d = document.getElementById('moreDetail'); return !!d && !d.hidden; }")
    if not vis or not pid:
        return vis
    return page.evaluate("(p) => { const el = document.getElementById('mpanel-' + p); return !!el && !el.hidden; }", pid)


def txt(page, sel):
    return " ".join(page.inner_text(sel).split())


def four_state(page):
    """4곳(가격 날짜·검사 결과·다음 확인·데이터 상태 꼬리표)의 텍스트와 data-state를 한 번에 읽는다."""
    return page.evaluate("""() => {
      const out = {};
      ['todayPriceDate', 'todayExam', 'todayNext', 'dataStateChip'].forEach(id => {
        const el = document.getElementById(id);
        out[id] = el ? { text: (el.textContent || '').replace(/\\s+/g, ' ').trim(), state: el.getAttribute('data-state') } : null;
      });
      return out;
    }""")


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


def pct_txt(v):
    """app.js pct() 와 같은 표기(+ 유무, 소수 2자리)."""
    if v is None:
        return ""
    v = float(v)
    return ("+" if v > 0 else "") + f"{v:.2f}%"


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
        scrollW: document.documentElement.scrollWidth,
        navTop: nav.top, noticeBottom: notice.bottom, verdictTop: verdict.top,
        verdictBottom: verdict.bottom, listTop: list.top, listBottom: list.bottom, noticeTop: notice.top,
        viewBottom: v.bottom
      };
    }""")


LOGICAL_TERMS = ("PF", "ATR", "CMF", "20SMA", "EXP-", "SUE", "look-ahead", "riskState", "백테스트",
                 "기준선", "신호", "유니버스", "기각", "OOS", "KOSPI", "EMA", "Track", "MDD", "RSI",
                 "코호트", "백분위")


def make_data_dir(mutate):
    """data.js 사본을 변형해 임시 서버 디렉터리를 만든다 → (td, httpd, url)."""
    td = tempfile.mkdtemp()
    for fn in ("index.html", "style.css", "app.js", "data.js", "manifest.json", "icon.svg"):
        shutil.copyfile(os.path.join(REPO, fn), os.path.join(td, fn))
    src = open(os.path.join(td, "data.js"), encoding="utf-8").read()
    i, j = src.index("{"), src.rindex("}")
    d = json.loads(src[i:j + 1])
    mutate(d)
    open(os.path.join(td, "data.js"), "w", encoding="utf-8").write(src[:i] + json.dumps(d, ensure_ascii=False) + ";\n")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=td))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/index.html"
    return td, httpd, url


def main():
    httpd = start_server(REPO)
    url = f"http://127.0.0.1:{PORT}/index.html"
    from datetime import datetime as _dt, timedelta as _td
    _src = open(os.path.join(REPO, "data.js"), encoding="utf-8").read()
    _i, _j = _src.index("{"), _src.rindex("}")
    _D = json.loads(_src[_i:_j + 1])
    BASE_DAY = _D["meta"]["baseDate"]
    BASE_MD = _D["meta"]["baseDateLabel"].replace(" 종가 기준", "")
    _runs = _D["meta"].get("nextRuns") or []
    _pending_runs = [r for r in _runs if r.get("status") != "done"]
    NEXT_WHEN = (_pending_runs[0] if _pending_runs else _runs[0])["when"]
    SNAP_ID = _D["snapshot_id"]
    BASE_TS = BASE_DAY + " 15:30"
    ASOF_TS = str(_D.get("summary", {}).get("asOf") or _D["meta"].get("updatedAt") or BASE_TS).replace("T", " ")[:16]
    UPDATED_TS = _D["meta"]["updatedAt"][:16].replace("T", " ")
    _exp = _dt.fromisoformat(_D["summary"]["expiresAt"])
    _nxt = _dt.fromisoformat(_D["summary"]["nextUpdateAt"])
    OK_CLOCK = (_nxt - _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    DELAY_CLOCK = (_nxt + _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    EXPIRE_CLOCK = (_exp + _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    BEFORE_CLOCK = (_exp - _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    MID_CLOCK = (_nxt + _td(hours=1)).strftime("%Y-%m-%dT%H:%M:%S+09:00")
    NEXT_UPDATE = _D["summary"]["nextUpdateAt"]
    NEXT_HHMM = _dt.fromisoformat(NEXT_UPDATE).strftime("%H:%M")
    DELAY_NEXT = NEXT_HHMM + " · 갱신 지연(신선도 유지)"
    _dq = _D["summary"]["dataQuality"]
    _el = _D["summary"]["eligibility"]
    EXAMP = f"데이터 검사 {_dq['checked']}/{_dq['total']} 완료 · 진입 후보 {_el['eligibleCount']}개"
    global OPEN_CLOCK
    OPEN_CLOCK = OK_CLOCK
    shots = os.path.join(tempfile.gettempdir(), "krx_shots_final")
    os.makedirs(shots, exist_ok=True)
    os.makedirs(DOWNLOADS, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # =====================================================================
        # 1) 모바일 390×844 — 헤더 · 하단 4탭 · 오늘 탭 (중립 문구)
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

        # ---------- 오늘 탭: 중립 결론 + 고지 2줄 + 리스트 4줄 ----------
        check("today: 기본 첫 화면", view_on(page, "today") and not view_on(page, "stocks") and
              not view_on(page, "holdings") and not view_on(page, "more"))
        check("today: 결론 카드 1장", page.locator("#view-today .today-verdict").count() == 1 and
              page.locator("#view-today .card").count() == 0)
        check("today: 결론 data-verdict=none", page.get_attribute("#todayVerdict", "data-verdict") == "none",
              page.get_attribute("#todayVerdict", "data-verdict"))
        check("today: ⏸ 오늘 새로 볼 종목은 없어요",
              page.inner_text("#todayVerdict .tv-title").strip() == "오늘 새로 볼 종목은 없어요" and
              "⏸" in page.inner_text("#todayVerdict .tv-ico"), txt(page, "#todayVerdict"))
        check("today: 부제 '검증용 화면 · 가진 종목 팔라는 뜻 아님'",
              page.inner_text("#todayVerdict .tv-sub").strip() == "검증용 화면 · 가진 종목 팔라는 뜻 아님",
              page.inner_text("#todayVerdict .tv-sub"))
        tv_all = txt(page, "#view-today")
        for bad in ("아직 사지 마세요", "사지 마세요", "매수하세요", "매도하세요", "지금 사세요", "내일 오를", "상승 예상"):
            check(f"today: 매매 지시·예측 문구 없음 '{bad}'", bad not in tv_all, bad)

        check("today: 고지 2줄", page.locator("#todayNotice p").count() == 2)
        check("today: 고지 1문장", page.inner_text("#todayNotice .tn-1").strip() == "투자 자문이 아니며 최종 판단은 본인 책임이에요. 원금을 잃을 수 있어요.",
              page.inner_text("#todayNotice .tn-1"))
        check("today: 고지 2문장", page.inner_text("#todayNotice .tn-2").strip() == "과거 결과가 수익을 보장하지 않아요 · 확인 못 한 날은 판단 금지",
              page.inner_text("#todayNotice .tn-2"))

        check("today: 리스트 4줄(가격 날짜·검사 결과·다음 확인·검사한 종목)", page.locator("#todayList .tl-row").count() == 4)
        tl = txt(page, "#todayList")
        check("today: 4줄 라벨", all(k in tl for k in ("가격 날짜", "검사 결과", "다음 확인", "검사한 종목")), tl)
        check(f"today: 가격 날짜 = {BASE_MD} 종가 (확인됨)",
              page.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (확인됨)", page.inner_text("#todayPriceDate"))
        check(f"today: 검사 결과 = {EXAMP}",
              page.inner_text("#todayExam").strip() == EXAMP, page.inner_text("#todayExam"))
        check(f"today: 다음 확인 = {NEXT_WHEN}",
              page.inner_text("#todayNext").strip() == NEXT_WHEN, page.inner_text("#todayNext"))
        # 2026-12-23 P1 — 데이터 품질·진입 가능 두 축 분리: 진입 후보 0개일 때 '통과' 단독 문구 금지
        check("today(P1): #todayExam 에 '통과' 단독 문구 없음", "통과" not in page.inner_text("#todayExam"), page.inner_text("#todayExam"))
        check("today(P1): '5개 모두 통과' 미노출", "5개 모두 통과" not in tv_all, tv_all[:200])
        check("today(P1): 두 축 파생 문구", "데이터 검사" in EXAMP and "진입 후보 0개" in EXAMP, EXAMP)
        _sm = page.evaluate("() => window.KRX_DATA.summary")
        check("today(P1): summary.dataQuality·eligibility 분리 저장",
              isinstance(_sm.get("dataQuality"), dict) and isinstance(_sm.get("eligibility"), dict) and
              _sm["dataQuality"].get("status") == "ok" and _sm["eligibility"].get("eligibleCount") == 0 and
              _sm["dataQuality"].get("checked") == _sm["dataQuality"].get("total") == 5, _sm.get("dataQuality"))
        check("today(P1): nextUpdateAt·expiresAt 분리(만료가 갱신보다 뒤)",
              bool(_sm.get("nextUpdateAt")) and bool(_sm.get("expiresAt")) and
              _sm["nextUpdateAt"] != _sm["expiresAt"] and _sm["expiresAt"] > _sm["nextUpdateAt"],
              (_sm.get("nextUpdateAt"), _sm.get("expiresAt")))
        check("today: 검사한 종목 링크 = '검사한 종목 5개 ›'",
              txt(page, "#todayStocksLink") == "검사한 종목 5개 ›", txt(page, "#todayStocksLink"))

        check("today: 중복 문구 0 ('오늘 새로 볼 종목은 없어요' 1회)", tv_all.count("오늘 새로 볼 종목은 없어요") == 1, tv_all)
        check("today: 중복 문구 0 ('검증용 화면' 1회)", tv_all.count("검증용 화면") == 1, tv_all)
        check("today: 빨간 배너 없음", not any(k in tv_all for k in ("매수 금지", "파이프라인", "이 화면은 검증용입니다")))
        check("today: 테두리 박스 최소화(카드 1장 + 테두리 박스 0)",
              page.evaluate("() => document.querySelectorAll('#view-today .card, #view-today .banner').length") == 0)

        # 전문 용어 0건
        today_txt = page.inner_text("#appHeader") + "\n" + page.inner_text("#view-today")
        for tok in LOGICAL_TERMS:
            check(f"today: 전문 용어 0건 '{tok}'", tok not in today_txt, today_txt[:200])

        # 대비 ≥ 4.5:1
        for sel, nm in (("#todayNotice .tn-1", "고지 1줄"), ("#todayNotice .tn-2", "고지 2줄"),
                        ("#todayVerdict .tv-title", "결론 제목"), ("#todayVerdict .tv-sub", "결론 부제"),
                        ("#todayList .tl-k", "리스트 라벨"), ("#todayPriceDate", "가격 날짜 값")):
            cr = contrast_of(page, sel)
            check(f"today: {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)

        # 390×844 — 보통: 스크롤 0 · 겹침 0 · 잘림 0 · 하단 여유
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        m0 = today_no_scroll_metrics(page)
        check("today(보통): 390×844 스크롤 0", m0["docH"] <= m0["innerH"] + 1, m0)
        check("today(보통): 결론·고지·리스트 모두 첫 화면", m0["verdictTop"] >= 0 and m0["listBottom"] <= m0["navTop"], m0)
        check("today(보통): 하단 여유 ≥ 24px", m0["navTop"] - m0["listBottom"] >= 24, m0)
        check("today(보통): 블록 겹침 0",
              m0["verdictBottom"] <= m0["noticeTop"] + 0.5 and m0["noticeBottom"] <= m0["listTop"] + 0.5, m0)
        ci = clipping_issues(page, "view-today")
        check("today(보통): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        fs_n = page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayVerdict .tv-title')).fontSize)")
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-final-today-normal.png"))
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-p1-today-normal.png"))

        # ---------- 종목 탭: 검사한 종목 5개 (가나다순 · 순번 0) ----------
        go_view(page, "stocks")
        check("stocks: 탭 전환", view_on(page, "stocks") and not view_on(page, "today") and
              page.get_attribute("#bn-stocks", "aria-selected") == "true")
        check("stocks: 제목 '검사한 종목 5개'",
              page.inner_text("#stocksTitle").strip() == "검사한 종목 5개", page.inner_text("#stocksTitle"))
        check("stocks: 안내 한 줄", "사라는 뜻이 아니에요" in page.inner_text("#stocksIntro"),
              page.inner_text("#stocksIntro"))
        check("stocks: 5개 아코디언 행", page.locator("#stockList .stock-row").count() == 5)
        rows = [page.locator("#stockList .stock-name").nth(i).inner_text().strip() for i in range(5)]
        exp_rows = page.evaluate("() => (window.KRX_DATA.tracks.B.picks || []).map(p => p.name).sort((a, b) => a.localeCompare(b, 'ko'))")
        check(f"stocks: 가나다순({', '.join(exp_rows)})", rows == exp_rows, rows)
        check("stocks: 순번 요소 0", page.locator("#stockList .stock-rank").count() == 0)
        row_texts = [txt(page, f"#stockList .stock-item >> nth={i}") for i in range(5)]
        check("stocks: 행에 순번 숫자 없음",
              all(not re.match(r"^\s*\d\s", t) for t in row_texts), row_texts[:2])
        stats = page.inner_text("#stockList")
        check("stocks: 상태 한마디(통과 — 지켜보기/대기)", stats.count("지켜만 보세요") + stats.count("잠시 기다려요") == 5, stats)
        check("stocks: 기본 접힘(aria-expanded=false)", page.locator('#stockList .stock-row[aria-expanded="false"]').count() == 5 and
              page.locator("#stockList .stock-body:visible").count() == 0)
        check("stocks: 비교 종목 보기 링크", txt(page, "#stocksMore") == "비교 종목 5개 보기 ›", txt(page, "#stocksMore"))
        check("stocks: 비교 종목 부제(다른 묶음)",
              txt(page, "#stocksCompareNote") == "비교 관찰군 · 검사한 종목 5개와 다른 묶음", txt(page, "#stocksCompareNote"))
        ci = clipping_issues(page, "view-stocks")
        check("stocks(보통): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-final-stocks.png"))

        # 아코디언 동작
        tap(page, "#stockList .stock-row", 200)
        check("stocks: 첫 행 펼침", page.get_attribute("#stockList .stock-row >> nth=0", "aria-expanded") == "true" and
              page.locator("#stockBody0").is_visible())
        b0 = page.inner_text("#stockBody0")
        check("stocks: 쉬운 이유 한 줄", ("지켜보기만 하는 후보예요" in b0) or ("기다려야 해요" in b0), b0)
        check(f"stocks: 기준일 {BASE_MD} 종가 기준", f"{BASE_MD} 종가 기준" in b0, b0)
        check("stocks: 펼친 이유에 전문 용어 0",
              not any(t in b0 for t in ("PF", "ATR", "CMF", "20SMA", "EXP-", "KOSPI", "Track", "eligibility")))

        # ---- 종목 펼침: 전일 종가·등락률 + 오늘 시초가(09:02) 갭 ----
        exp0 = page.evaluate("""() => {
          const D = window.KRX_DATA;
          const arr = (D.tracks.B.picks || []).slice().sort((a, b) => String(a.name).localeCompare(String(b.name), 'ko'));
          const p = arr[0];
          const o = ((D.morning || {}).open902 || []).find(x => String(x.code) === String(p.code)) || null;
          return {name: p.name, code: p.code, close: p.close, change: p.change,
                  open: o ? o.open : null, gapPct: o ? o.gapPct : null,
                  observedAt: (o && o.openObservedAt) ? String(o.openObservedAt) : '09:02'};
        }""")
        check("stocks: 펼침 — 가격 행 2줄(전일 종가·오늘 시초가)", page.locator("#stockBody0 .stock-kv").count() == 2,
              page.locator("#stockBody0 .stock-kv").count())
        check("stocks: 펼침 — 전일 종가·등락률",
              "전일 종가" in b0 and f"{int(exp0['close']):,}원" in b0 and pct_txt(exp0["change"]) in b0, b0)
        check("stocks: 펼침 — 오늘 시초가 라벨(관측 시각)", f"오늘 시초가({exp0['observedAt']})" in b0, b0)
        check("stocks: 펼침 — 오늘 시초가·갭%",
              exp0["open"] is None or (f"{int(exp0['open']):,}원" in b0 and pct_txt(exp0["gapPct"]) in b0), b0)
        sign_cls = "up" if exp0["change"] > 0 else ("down" if exp0["change"] < 0 else "")
        if sign_cls:
            check(f"stocks: 펼침 — 등락 색 클래스 .{sign_cls}",
                  page.locator(f"#stockBody0 .stock-v b.{sign_cls}").count() == 1,
                  page.inner_html("#stockBody0")[:400])
        ci = clipping_issues(page, "view-stocks")
        check("stocks(보통): 펼친 상태 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-stocks-open-normal.png"))

        tap(page, "#stockList .stock-row >> nth=1", 200)
        check("stocks: 아코디언 단일 열림(다음 행 열면 이전 닫힘)",
              page.locator("#stockBody0").is_hidden() and page.locator("#stockBody1").is_visible())
        tap(page, "#stockList .stock-row >> nth=1", 200)
        check("stocks: 다시 누르면 닫힘", page.locator("#stockBody1").is_hidden() and
              page.get_attribute("#stockList .stock-row >> nth=1", "aria-expanded") == "false")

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
              page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#todayNotice .tn-1')).fontSize) > 14"))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(120)
        ml = today_no_scroll_metrics(page)
        check("today(크게): 390×844 스크롤 0", ml["docH"] <= ml["innerH"] + 1, ml)
        check("today(크게): 결론·고지·리스트 모두 첫 화면", ml["verdictTop"] >= 0 and ml["listBottom"] <= ml["navTop"], ml)
        check("today(크게): 하단 여유 ≥ 24px", ml["navTop"] - ml["listBottom"] >= 24, ml)
        check("today(크게): 블록 겹침 0",
              ml["verdictBottom"] <= ml["noticeTop"] + 0.5 and ml["noticeBottom"] <= ml["listTop"] + 0.5, ml)
        check("today(크게): 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        ci = clipping_issues(page, "view-today")
        check("today(크게): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        for sel, nm in (("#todayNotice .tn-1", "고지 1줄"), ("#todayNotice .tn-2", "고지 2줄"),
                        ("#todayVerdict .tv-title", "결론 제목")):
            cr = contrast_of(page, sel)
            check(f"today(크게): {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-final-today-large.png"))
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-p1-today-large.png"))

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
        bl = page.inner_text("#stockBody0")
        check("stocks(크게): 펼침 — 전일 종가·오늘 시초가 표시",
              "전일 종가" in bl and "오늘 시초가(09:02)" in bl and "원 (" in bl, bl)
        check("stocks(크게): 가격 행 2줄", page.locator("#stockBody0 .stock-kv").count() == 2)
        check("stocks(크게): 펼친 상태 가로 넘침 없음",
              page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        ci = clipping_issues(page, "view-stocks")
        check("stocks(크게): 펼친 상태에서도 잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-stocks-open-large.png"))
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

        # ---------- 오늘 탭 '검사한 종목 5개 (모두 제외) ›' → 종목 탭 이동 ----------
        go_view(page, "today")
        tap(page, "#todayStocksLink", 260)
        check("today: '검사한 종목' 누르면 종목 탭으로 이동", view_on(page, "stocks") and
              page.get_attribute("#bn-stocks", "aria-selected") == "true")

        # ---------- 종목 탭 '비교 종목 5개 (모두 제외) 보기 ›' → 자세히의 비교 종목 상세로 바로 ----------
        tap(page, "#stocksMore", 450)
        check("stocks: '비교 종목 5개 보기 ›' → 자세히 탭 비교 종목 상세", view_on(page, "more") and
              detail_open(page, "compare") and page.inner_text("#moreDetailTitle").strip() == "비교 종목 5개",
              (view_on(page, "more"), detail_open(page), page.inner_text("#moreDetailTitle")))
        check("compare: 상세 헤더·부제 = 비교 관찰군 · 검사한 종목 5개와 다른 묶음",
              txt(page, "#compareHeadTitle") == "비교 종목 5개 — Track A 비교 관찰군" and
              "검사한 종목 5개와 다른 묶음" in txt(page, "#compareHeadSub"),
              (txt(page, "#compareHeadTitle"), txt(page, "#compareHeadSub")))
        check("detail: 상단 뒤로가기 버튼 '← 자세히'", page.inner_text("#moreBack").strip() == "← 자세히" and page.is_visible("#moreBack"))
        # 하단 오늘 탭 1탭 복귀
        tap(page, "#bn-today", 300)
        check("detail → 오늘 탭 1탭 복귀", view_on(page, "today") and not detail_open(page) and not view_on(page, "more"))
        check("복귀 후 오늘 결론 그대로", page.get_attribute("#todayVerdict", "data-verdict") == "none" and
              "오늘 새로 볼 종목은 없어요" in page.inner_text("#todayVerdict"))

        # =====================================================================
        # 2) 자세히 탭 — 같은 껍데기 메뉴 5줄 허브 + 상세
        # =====================================================================
        go_view(page, "more", 300)
        check("more: 탭 전환·허브 표시", view_on(page, "more") and page.is_visible("#moreHub") and not detail_open(page))
        check("more: 같은 껍데기(view-title '자세히')",
              page.inner_text("#moreHub .view-title").strip() == "자세히" and
              page.locator("#moreHub.subwrap").count() == 1)
        check("more: 2중 탭 0 — 내부 탭(.tabs/.tab) 없음",
              page.locator("#view-more .tabs").count() == 0 and page.locator("#view-more .tab").count() == 0 and
              page.locator("#view-more .xpanel").count() == 0)
        check("more: 허브에 보조기술 탭 목록 0", page.locator("#moreHub [role='tablist'], #moreHub [role='tab']").count() == 0)
        check("more: 메뉴 5줄", page.locator("#moreMenu .menu-row").count() == 5)
        menu_names = [page.locator("#moreMenu .menu-name").nth(i).inner_text().strip() for i in range(5)]
        check("more: 메뉴 이름(성적표·지난 검사 기록·검사 기준·데이터 상태·비교 종목 5개)",
              menu_names == ["성적표", "지난 검사 기록", "검사 기준", "데이터 상태", "비교 종목 5개"], menu_names)
        check("more: 비교 종목 부제 '비교 관찰군 · 검사한 종목 5개와 다른 묶음'",
              txt(page, "#moreSub-compare") == "비교 관찰군 · 검사한 종목 5개와 다른 묶음", txt(page, "#moreSub-compare"))
        hub_txt = txt(page, "#moreHub")
        check("more: 허브에 EXP·OBS 코드 없음", "EXP-" not in hub_txt and "OBS-" not in hub_txt, hub_txt)
        check("more: 데이터 상태 꼬리표 '확인 완료'",
              page.inner_text("#dataStateChip").strip() == "확인 완료" and
              page.get_attribute("#dataStateChip", "data-state") == "ok", page.inner_text("#dataStateChip"))
        for i in range(5):
            h = page.locator("#moreMenu .menu-row").nth(i).bounding_box()["height"]
            if h < 56:
                check(f"more: 메뉴 행 {i} 높이 ≥56px", False, h)
        check("more: 메뉴 행 높이 ≥56px (5줄 모두)", True)
        ci = clipping_issues(page, "view-more")
        check("more(보통): 가로 넘침·잘림 0", len(ci) == 0, ci[:5])
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-final-more.png"))

        # ---- 상세 열기/뒤로가기 · 고정 바 · 스크롤 복원 ----
        for pid, title in (("history", "성적표"), ("records", "지난 검사 기록"), ("criteria", "검사 기준"),
                           ("status", "데이터 상태"), ("compare", "비교 종목 5개")):
            tap(page, f"#moreBtn-{pid}", 380)
            check(f"detail[{pid}]: 상세 열림·허브 숨김", detail_open(page, pid) and not page.is_visible("#moreHub"))
            check(f"detail[{pid}]: 제목 '{title}'", page.inner_text("#moreDetailTitle").strip() == title,
                  page.inner_text("#moreDetailTitle"))
            if pid in ("history", "records"):
                check(f"detail[{pid}]: 상단 1줄 고지 표시", page.is_visible("#detailNotice") and
                      page.inner_text("#detailNotice").strip() == "과거 결과는 앞으로의 수익을 보장하지 않아요 · 투자 자문 아님",
                      page.inner_text("#detailNotice") if page.is_visible("#detailNotice") else "hidden")
                geom = page.evaluate("""() => {
                  const b = document.getElementById('detailBar').getBoundingClientRect();
                  const n = document.getElementById('detailNotice').getBoundingClientRect();
                  return {barBottom: b.bottom, noticeTop: n.top, noticeBottom: n.bottom};
                }""")
                check(f"detail[{pid}]: 고지 위치 = ← 자세히 바 바로 아래",
                      geom["noticeTop"] >= geom["barBottom"] - 1 and geom["noticeTop"] <= geom["barBottom"] + 24, geom)
                crd = contrast_of(page, "#detailNotice")
                check(f"detail[{pid}]: 고지 대비 ≥4.5:1 (다크)", crd is not None and crd[0] >= 4.5, crd)
            else:
                check(f"detail[{pid}]: 고지 숨김(성적표·지난 검사 기록 외)", not page.is_visible("#detailNotice"))
            check(f"detail[{pid}]: 뒤로가기 '← 자세히' 고정(sticky)",
                  page.inner_text("#moreBack").strip() == "← 자세히" and
                  page.evaluate("() => getComputedStyle(document.getElementById('detailBar')).position") == "sticky")
            bb = page.locator("#moreBack").bounding_box()
            check(f"detail[{pid}]: 뒤로가기 버튼 높이 ≥44px", bb and bb["height"] >= 44, bb)
            # 고정 확인: 상세 안에서 스크롤해도 뒤로가기 바가 헤더 바로 아래에 붙어 있다
            page.evaluate("() => window.scrollTo(0, 260)")
            page.wait_for_timeout(120)
            stick = page.evaluate("""() => {
              const h = document.getElementById('appHeader').getBoundingClientRect();
              const b = document.getElementById('detailBar').getBoundingClientRect();
              return {hdrBottom: h.bottom, barTop: b.top, barBottom: b.bottom, innerH: innerHeight, navTop: document.getElementById('bottomNav').getBoundingClientRect().top};
            }""")
            check(f"detail[{pid}]: 스크롤해도 뒤로가기 바 상단 고정",
                  abs(stick["barTop"] - stick["hdrBottom"]) <= 2 and stick["barBottom"] <= stick["navTop"], stick)
            # 하단 4탭은 상세에서도 그대로 보인다
            check(f"detail[{pid}]: 하단 4탭 유지", page.locator("#bottomNav .bn:visible").count() == 4)
            page.evaluate("() => window.scrollTo(0, 0)")
            tap(page, "#moreBack", 420)
            check(f"detail[{pid}]: ← 자세히 → 허브 복귀", page.is_visible("#moreHub") and not detail_open(page))

        # 스크롤 복원 — 허브를 내린 위치에서 상세로 들어갔다 뒤로 오면 원래 스크롤로
        page.set_viewport_size({"width": 390, "height": 470})
        page.wait_for_timeout(200)
        page.evaluate("() => window.scrollTo(0, 40)")
        page.wait_for_timeout(120)
        before_y = page.evaluate("() => window.scrollY")
        check("scroll: 허브 스크롤 가능(테스트 전제)", before_y > 5, before_y)
        page.eval_on_selector("#moreBtn-status", "el => el.click()")
        page.wait_for_timeout(350)
        check("scroll: 상세 진입 시 맨 위에서 시작", page.evaluate("() => window.scrollY") == 0)
        page.eval_on_selector("#moreBack", "el => el.click()")
        page.wait_for_timeout(450)
        after_y = page.evaluate("() => window.scrollY")
        check("scroll: ← 자세히 복귀 시 원래 스크롤 위치 복원", page.is_visible("#moreHub") and abs(after_y - before_y) <= 2,
              (before_y, after_y))
        # 브라우저/미니앱 뒤로가기(history.back)도 같은 계층으로
        page.evaluate("() => window.scrollTo(0, 25)")
        page.wait_for_timeout(100)
        page.eval_on_selector("#moreBtn-records", "el => el.click()")
        page.wait_for_timeout(350)
        check("history: 상세 진입 pushState", detail_open(page, "records"))
        page.evaluate("() => history.back()")
        page.wait_for_timeout(450)
        check("history: 브라우저 뒤로가기 → 허브 복귀", page.is_visible("#moreHub") and not detail_open(page))
        page.set_viewport_size({"width": 390, "height": 844})
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(200)

        # 오늘 탭을 거치지 않고 자세히 → 성적표 / 지난 검사 기록으로 바로 진입해도 고지가 보인다
        ctxd = browser.new_context(viewport={"width": 390, "height": 844})
        pgd = ctxd.new_page()
        attach_listeners(pgd, "direct_detail")
        pgd.add_init_script(AUTH_SCRIPT + " try { sessionStorage.setItem('krx-view-v1', 'more'); } catch (e) {}")
        pgd.clock.install(time=OK_CLOCK)
        pgd.goto(url, wait_until="domcontentloaded")
        pgd.wait_for_selector("#app.on", timeout=8000)
        pgd.wait_for_timeout(350)
        check("direct: 자세히 탭으로 바로 열림", view_on(pgd, "more") and pgd.is_visible("#moreHub"))
        tap(pgd, "#moreBtn-history", 400)
        check("direct: 오늘 탭 거치지 않고 성적표 진입 → 상단 고지 표시",
              detail_open(pgd, "history") and pgd.is_visible("#detailNotice") and
              pgd.inner_text("#detailNotice").strip() == "과거 결과는 앞으로의 수익을 보장하지 않아요 · 투자 자문 아님",
              pgd.inner_text("#detailNotice") if pgd.is_visible("#detailNotice") else "hidden")
        tap(pgd, "#moreBack", 420)
        tap(pgd, "#moreBtn-records", 400)
        check("direct: 오늘 탭 거치지 않고 지난 검사 기록 진입 → 상단 고지 표시",
              detail_open(pgd, "records") and pgd.is_visible("#detailNotice") and
              pgd.inner_text("#detailNotice").strip() == "과거 결과는 앞으로의 수익을 보장하지 않아요 · 투자 자문 아님")
        ctxd.close()

        # =====================================================================
        # 3) 전문가 대시보드 보존 — 패널별 실측
        # =====================================================================
        # 3-1) 검사 기준
        tap(page, "#moreBtn-criteria", 420)
        ms_txt = txt(page, "#modeStrip")
        check("criteria: 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in ms_txt, ms_txt[:200])
        check("criteria: 배너 DOM 실측", page.locator("#modeStrip .verify-chip").count() == 1 and
              page.locator("#modeStrip .verify-chip").inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("criteria: 관찰 트랙 (EXP-001 기각) 배지", "관찰 트랙 (EXP-001 기각)" in ms_txt, ms_txt[:300])
        check("criteria: 상단 모의 관찰 배지", "모의 관찰" in ms_txt, ms_txt[:200])
        check("criteria: 상단 국면 게이트 표시", "국면 게이트" in ms_txt and "진입 허용" in ms_txt, ms_txt[:200])
        risk_txt = page.inner_text("#riskBox")
        check("criteria: 리스크 스트립 비용 0.30%", "0.30%" in risk_txt, risk_txt[:200])
        check("criteria: 리스크 스트립 냉각 10거래일", "10거래일" in risk_txt, risk_txt[:200])
        mk = txt(page, "#marketBox")
        check("criteria: 시장 국면 카드", "시장 국면" in mk and "KOSPI" in mk, mk[:200])
        rules = page.inner_text("#rulesBox")
        check("criteria: 매수 금지 원칙 카드", "매수 금지 · 파이프라인 검증 전용 (2026-12-22 사용자 확정)" in rules, rules[:300])
        check("criteria: 매수·매도 원칙", "매수·매도 원칙" in rules)
        for tok in ("잔여 본절 상향", "2회 분할 매수 50%+50%", "공통 제외 필터", "시간 기준 분리", "냉각 10거래일",
                    "split-peak-hysteresis-v3", "C + KOSPI 20일선 상회 필터 (모의 관찰)", "PF 0.342", "2026-07~11",
                    "가점", "참고", "KOSPI 20일선", "20SMA", "riskState", "4축 점수", "20일 평균 거래대금", "종목코드",
                    "단순 UI 가림막", "15:30 KRX 정규장 종가 고정", "확인 불가", "종가가 본절 아래로 내려가면 그 종가에 청산"):
            check(f"criteria: 원칙 '{tok}'", tok in rules, tok)
        check("criteria: 구버전 문구 없음(주력 후보)", "주력 후보" not in rules)
        cr_txt = page.inner_text("#checkRulesBox")
        check("criteria: 휴장일 KRX 달력", "krx-2026-2027-v1" in cr_txt and "2027-01-04 10:00" in cr_txt and "휴장일" in cr_txt, cr_txt[:300])
        check("criteria: 확인 규칙(미수신 확인 불가·15:30 확정종가)", "확인 불가" in cr_txt and "15:30" in cr_txt, cr_txt[:300])
        check("criteria: 확인 못 한 날 판단 금지", "판단하지 않습니다" in cr_txt)
        check("criteria: 08:52 확인 기록", "08:52 동시호가" in page.inner_text("#morningBox"), page.inner_text("#morningBox")[:200])
        check("criteria: 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        # 기준 카드(트랙 역할)는 지난 검사 기록 쪽
        tap(page, "#bn-more", 250)  # 현재 탭 다시 누름 → 허브
        check("detail: 하단 '자세히' 탭 다시 누르면 허브로", page.is_visible("#moreHub") and not detail_open(page))

        # 3-2) 지난 검사 기록
        tap(page, "#moreBtn-records", 420)
        exp_txt = page.inner_text("#experimentsBox")
        check("records: 실험 대장 카드", page.locator("#experimentsCard").count() == 1)
        for tok in ("EXP-001", "EXP-002", "EXP-003", "EXP-004", "EXP-005", "기각", "OBS-001", "OBS-002",
                    "동결 관찰", "EXP-006", "PEAD", "대기"):
            check(f"records: 실험 대장 '{tok}'", tok in exp_txt, exp_txt[:300])
        bt_txt = page.inner_text("#btBox")
        check("records: 트랙 역할 분리", "트랙 역할 분리" in bt_txt and "관찰 트랙 (EXP-001 기각)" in bt_txt, bt_txt[:300])
        check("records: 2년 백테스트", "2년 백테스트" in bt_txt)
        for tok in ("PF", "ATR", "CMF", "백테스트"):
            check(f"records: 기존 상세 '{tok}' 유지", tok in (bt_txt + exp_txt), tok)
        page.wait_for_timeout(250)
        check("records: 백테스트 차트 렌더", page.locator("#chartLine svg").count() == 1 and page.locator("#chartCum svg").count() == 1)
        tap(page, "#bn-more", 250)

        # 3-3) 성적표
        tap(page, "#moreBtn-history", 420)
        hist = page.inner_text("#historyBox")
        check("history: 상단 배너", "[매수 금지 · 파이프라인 검증 전용]" in hist, hist[:200])
        check("history: 과거 추천 성적표", "과거 추천 성적표" in hist)
        check("history: 관찰 트랙 라벨", "관찰 트랙 (EXP-001 기각)" in hist and "주력 후보" not in hist, hist[:300])
        check("history: 왕복 0.30% 차감 후 행", "왕복 0.30% 차감 후" in hist)
        check("history: 실전 누적 PF 행", "PF (왕복 0.30% 차감 후)" in hist)
        check("history: 0.35% 민감도 행", "0.35% 민감도" in hist)
        check("history: 비용후 표시", "비용후" in hist)
        check("history: 비용 스트레스 0.30·0.35 포함", "0.23 → 0.30 → 0.345 → 0.35 → 0.46%" in hist, hist[:200])
        check("history: 통일 성적표·포트폴리오 재실험", "Track A vs Track B 통일 성적표" in hist and page.locator("#portfolioSimCard").count() == 1)
        # 2026-12-23 P1 — 성적표 민감도 진단(평균·중앙값·최대 기여·ex-top1 · 신호 시각 · 진입 규칙 · 진입 가능 N · 비용 가정)
        _sens_default = page.inner_text("#sensCard")
        check("history(P1): 기본 선택(최신 기준일) = 평가 전 안내 + 최근 확정 코호트",
              "평가 전" in _sens_default and "2026-12-21" in _sens_default, _sens_default[:200])
        page.select_option("#histDate", "2026-12-21")
        page.wait_for_timeout(400)
        sens_txt = page.inner_text("#sensCard")
        for tok in ("실제 성적", "민감도 진단", "평균", "중앙값", "최대 기여", "ex-top1", "실현 성적 대체값 아님",
                    "신호 시각", "진입 규칙", "진입 가능", "과열·눌림 대기", "비용 가정", "0.30%", "0.35%",
                    "-4.15%", "+0.46%", "-2.11%", "-0.68%", "-2.65%", "-1.11%", "삼진제약", "롯데지주"):
            check(f"history(P1): 민감도 카드 '{tok}'", tok in sens_txt, sens_txt[:300])
        check("history(P1): Track B ex-top1 마이너스 전환 한눈에",
              "-1.11%" in sens_txt and "한 종목을 빼면" in sens_txt, sens_txt[:300])
        check("history(P1): 신호 시각 12/21 15:30 · 평가 12/22 15:30",
              "12/21(월) 15:30" in sens_txt and "12/22(화) 15:30" in sens_txt, sens_txt[:300])
        check("history(P1): 진입 가능 0 · 과열·눌림 대기 5/2",
              "진입 가능 0" in sens_txt and "과열·눌림 대기 5" in sens_txt and "과열·눌림 대기 2" in sens_txt, sens_txt[:400])
        check("history(P1): 민감도 카드 1장", page.locator("#sensCard").count() == 1)
        check("history(P1): 카드 포함 가로 넘침 없음",
              page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        page.evaluate("""() => {
          const el = document.getElementById('sensCard');
          const hdr = document.getElementById('appHeader').getBoundingClientRect().height;
          const bar = document.getElementById('detailBar').getBoundingClientRect().height;
          window.scrollTo(0, Math.max(0, el.getBoundingClientRect().top + window.scrollY - hdr - bar - 4));
        }""")
        page.wait_for_timeout(150)
        page.screenshot(path=os.path.join(DOWNLOADS, "swing-p1-scorecard.png"))
        # 근거 없는 과거 기준일은 임의로 채우지 않고 '미확인'
        page.select_option("#histDate", "2026-12-07")
        page.wait_for_timeout(350)
        _sens_old = page.inner_text("#sensCard")
        check("history(P1): 근거 없는 과거 기준일은 '미확인(—)'",
              "미확인" in _sens_old and "ex-top1" in _sens_old and "—" in _sens_old, _sens_old[:200])
        _latest_date = max(h["date"] for h in _D["history"])
        page.select_option("#histDate", _latest_date)
        page.wait_for_timeout(300)
        tap(page, "#bn-more", 250)

        # 3-4) 데이터 상태
        tap(page, "#moreBtn-status", 420)
        ds = page.inner_text("#dataStateBox")
        check("status: 지금 상태 '확인 완료'", "확인 완료" in ds and page.locator("#dataStateCard").count() == 1)
        check("status: 가격 날짜·확인됨", f"{BASE_MD} 종가" in ds and "확인됨" in ds, ds[:300])
        check("status: 자료 버전 = snapshot_id·schema v2", "schema v2" in ds and SNAP_ID in ds, ds[:400])
        check("status: 마지막 확인 시각", ASOF_TS in ds, ds[:400])
        check("status: 오늘 한 줄 요약", "오늘 한 줄" in page.inner_text("#oneLinerBox"))
        manu = page.inner_text("#manifestBox")
        check("manifest: schema v4", "schema v4" in manu)
        check("manifest: 스냅샷 ID", SNAP_ID in manu)
        check("manifest: 종가 고정 원칙", "15:30 KRX 정규장 확정종가 고정" in manu)
        _dj = json.load(open(os.path.join(REPO, "data.json"), encoding="utf-8"))
        _unv = (((_dj.get("manifest") or {}).get("coverage") or {}).get("eligibility") or {}).get("unverified")
        check("manifest: 분류 통과/확인 불가 표시", f"확인 불가 {_unv}" in manu, manu[:400])
        check("status: KRX 달력 2027-01-04 10:00", "krx-2026-2027-v1" in manu and "2027-01-04 10:00" in manu, manu[:400])
        check("status: 화면 도구(용어·테마·잠금)", page.is_visible("#glossBtn") and page.is_visible("#themeBtn") and page.is_visible("#lockBtn"))
        check("status: foot 표시", "정적 페이지" in page.inner_text("#foot"))
        # 용어 모달이 실제로 열리는지
        tap(page, "#glossBtn", 250)
        check("status: 용어 코멘터리 모달 열림", page.is_visible("#glossModal"))
        tap(page, "#glossClose", 250)
        check("status: 용어 모달 닫힘", not page.is_visible("#glossModal"))
        # 테마 전환(라이트) 후 대비 — 도구 버튼으로 실제 전환
        tap(page, "#themeBtn", 260)
        check("theme: 라이트 전환", page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light")
        go_view(page, "today")
        for sel, nm in (("#todayNotice .tn-1", "고지 1줄"), ("#todayNotice .tn-2", "고지 2줄"),
                        ("#todayVerdict .tv-title", "결론 제목"), ("#todayList .tl-k", "리스트 라벨"),
                        ("#bn-today", "활성 탭"), ("#bn-stocks", "비활성 탭")):
            cr = contrast_of(page, sel)
            check(f"light: {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        go_view(page, "stocks")
        cr = contrast_of(page, "#stockList .stock-status")
        check("light: 종목 상태 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        tap(page, "#stockList .stock-row", 200)
        for sel, nm in (("#stockBody0 .stock-k", "종목 가격 라벨"),
                        ("#stockBody0 .stock-v", "종목 가격 값"),
                        ("#stockBody0 .stock-date", "종목 기준일")):
            cr = contrast_of(page, sel)
            check(f"light: {nm} 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        bcls = page.evaluate("() => { const b = document.querySelector('#stockBody0 .stock-v b'); return b ? b.className : ''; }")
        if bcls in ("up", "down"):
            cr = contrast_of(page, f"#stockBody0 .stock-v b.{bcls}")
            check(f"light: 종목 등락 색(.{bcls}) 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        go_view(page, "more")
        cr = contrast_of(page, "#dataStateChip")
        check("light: 데이터 상태 꼬리표 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        tap(page, "#moreBtn-history", 350)
        cr = contrast_of(page, "#detailNotice")
        check("light: 상세 상단 고지 대비 ≥4.5:1", cr is not None and cr[0] >= 4.5, cr)
        tap(page, "#moreBack", 420)
        tap(page, "#moreBtn-status", 350)
        tap(page, "#themeBtn", 250)
        check("theme: 다크 복귀", page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark")

        # 3-5) 비교 종목 5개 — Track A·B 카드/표 보존
        go_view(page, "today")
        go_view(page, "more")
        tap(page, "#moreBtn-compare", 450)
        cmp_txt = page.inner_text("#compareBox")
        check("compare: Track A vs Track B 비교 카드", "Track A(비교 관찰군) vs Track B" in cmp_txt, cmp_txt[:200])
        check("compare: 비교 카드 배너", "[매수 금지 · 파이프라인 검증 전용]" in cmp_txt)
        picks_txt = page.inner_text("#picksBox")
        for nm in [p["name"] for p in _D["tracks"]["A"]["picks"]]:
            check(f"compare: Track A 비교 관찰군 '{nm}'", nm in picks_txt, picks_txt[:200])
        # Track B 전환 → 카드 배지·신호태그·본절 규칙
        tap(page, '#trackBar [data-track-btn="B"]', 300)
        tb = page.inner_text("#trackBBox")
        check("compare: Track B 카드 '분류 통과' 배지", "분류 통과" in tb and "분류 확인 불가" not in tb, tb[:400])
        check("compare: Track B 카드 '모의 관찰' 배지", "모의 관찰" in tb, tb[:200])
        check("compare: Track B 카드 국면 게이트", "Track B 신규 진입 게이트" in tb and "KOSPI 20일선" in tb, tb[:300])
        check("compare: Track B 카드 진입 허용", "진입 허용" in tb, tb[:300])
        check("compare: Track B 카드 배너", page.locator("#trackBBox .verify-banner .vb-main").first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
        check("compare: Track B 카드 관찰 트랙 라벨", "관찰 트랙 (EXP-001 기각)" in tb, tb[:300])
        check("compare: Track B 카드 구버전 주력 후보 없음", "주력 후보" not in tb)
        check("compare: Track B 카드 진입 차단 잠금 없음", "진입 차단" not in tb and
              page.locator('#trackBBox .pb[data-lock="1"]').count() == 0, tb[:400])
        check("compare: Track B 카드 잠금 안내 없음", page.locator('#trackBBox [data-locknote="1"]').count() == 0)
        check("compare: 탭 가로 넘침 없음", page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        tap(page, "#trackBBox .pick .pick-head", 250)
        body = page.inner_text("#trackBBox .pick .pick-body")
        check("compare: Track B 신호 태그", "Track B 신호 태그" in body, body[:200])
        check("compare: 반익절 후 잔여 본절 표시", "본절" in body and "종가" in body)
        check("compare: 카드 본문 2차 분할 진입 조건", "2차 분할 진입" in body and "-3~4%" in body)
        check("compare: 카드 본문 잔여 손절선 본절 0%", "반익절 후 잔여 손절선 → 본절 0%" in body, body[:300])
        check("compare: 카드 본문 필수 4종 통과 안내", "필수 4종 통과" in body, body[:300])
        check("compare: 신호 태그 RSI 가점/참고", "가점/참고" in body and "제외 아님" in body, body[:400])
        check("compare: 교체·이슈 카드 보존", page.locator("#replacementsBox").count() == 1 and page.locator("#issuesBox").count() == 1)
        check("compare: 종목 조회 폼", page.is_visible("#lookupForm") and page.locator("#lookupInput").count() == 1)
        page.screenshot(path=os.path.join(shots, "mobile_compare.png"))
        go_view(page, "today")

        # =====================================================================
        # 4) 내 보유 탭 — krx-holdings-v1 보존 + JSON 백업/복원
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

        # 손상 ②: 필수 필드 누락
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

        # 손상 ③: 부분 손상 JSON
        trunc = os.path.join(tempfile.gettempdir(), "krx_holdings_bad3.json")
        with open(trunc, "w", encoding="utf-8") as f:
            f.write(open(bk_path, encoding="utf-8").read()[:120])
        page.set_input_files("#holdRestoreFile", trunc)
        page.wait_for_timeout(400)
        msg3 = page.inner_text("#holdBackupMsg")
        check("restore(부분 손상 JSON): 실패 처리", "복원 실패" in msg3, msg3)
        check("restore(부분 손상): 기존 보유 유지", page.evaluate("() => localStorage.getItem('krx-holdings-v1')") == before_hold)

        # 정상 복원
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
        check("restore(정상): 복원 전 상태 백업 키 보관", page.evaluate("() => !!localStorage.getItem('krx-holdings-backup-v1')"))
        page.screenshot(path=os.path.join(shots, "mobile_holdings.png"))
        page.evaluate("() => localStorage.removeItem('krx-holdings-v1')")
        page.evaluate("() => localStorage.removeItem('krx-holdings-backup-v1')")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#app.on", timeout=8000)
        page.wait_for_timeout(300)
        ctx.close()

        # =====================================================================
        # 5) 08:52 예상체결가 미수신 + 09:02 분리 (+ 결측 vs 기준 미달 구분)
        # =====================================================================
        def mut_morning(d):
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
            # 기준 미달 vs 결측 구분: 2종목은 통과 상태에서 기준 미달(진입 금지·출렁임), 3종목은 결측(확인 불가)
            Bp = d["tracks"]["B"]["picks"]
            Bp[0]["eligibility"] = {"status": "통과", "excluded": False, "reasons": [], "missing": [], "checks": {"universeFresh": "7일 이내"}}
            Bp[0]["eligibilityBlocked"] = False
            Bp[0]["entryBlocked"] = True
            Bp[0]["entryBlockedReason"] = "테스트 — 기준 미달 예시"
            Bp[1]["eligibilityBlocked"] = False
            Bp[1]["eligibility"] = {"status": "통과", "excluded": False, "reasons": [], "missing": [], "checks": {"universeFresh": "7일 이내"}}
            Bp[1]["atr"] = 6.1
            Bp[1]["entryBlocked"] = False
            for _bp in Bp[2:]:
                _bp["eligibility"] = {"status": "확인 불가", "excluded": False, "reasons": [], "missing": ["classification"], "checks": {"universeFresh": "7일 이내"}}
                _bp["eligibilityBlocked"] = True
                _bp["entryBlocked"] = True

        td, h2, url2 = make_data_dir(mut_morning)
        try:
            ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
            pg2 = ctx2.new_page()
            attach_listeners(pg2, "morning")
            open_app(pg2, url2)
            # 기준 미달 2종목(진입 금지·출렁임) → 검사 결과 문구가 동적으로 바뀐다
            check("exam: 결측 3 + 기준 미달 2 → '5개 중 3개 확인 못 해 제외'",
                  pg2.inner_text("#todayExam").strip() == "5개 중 3개 확인 못 해 제외", pg2.inner_text("#todayExam"))
            check("exam: 결측 3 + 기준 미달 2 → 모두 제외이므로 링크 라벨은 '검사한 종목 5개 (모두 제외)'",
                  "검사한 종목 5개 (모두 제외)" in pg2.inner_text("#todayStocksLink"), pg2.inner_text("#todayStocksLink"))
            go_view(pg2, "stocks")
            check("stocks: 제목도 '검사한 종목 5개 (모두 제외)'",
                  pg2.inner_text("#stocksTitle").strip() == "검사한 종목 5개 (모두 제외)", pg2.inner_text("#stocksTitle"))
            names = [pg2.locator("#stockList .stock-name").nth(i).inner_text().strip() for i in range(5)]
            stats = [pg2.locator("#stockList .stock-status").nth(i).inner_text().strip() for i in range(5)]
            check("stocks: 기준 미달 상태 문구 구분(진입 금지·출렁임)", "진입 금지 제외" in stats and "출렁임 커서 제외" in stats, stats)
            # 기준 미달 진입 금지 행 펼치기 (데이터 순서에 따라 인덱스 동적)
            idx_han = stats.index("진입 금지 제외")
            tap(pg2, f"#stockList .stock-row >> nth={idx_han}", 200)
            btxt = pg2.inner_text(f"#stockBody{idx_han}")
            check("stocks: 기준 미달 사유가 결측 사유와 구분됨", "오늘은 진입하면 안 된다는 표시" in btxt, btxt)
            idx_hy = stats.index("출렁임 커서 제외")
            tap(pg2, f"#stockList .stock-row >> nth={idx_hy}", 200)
            check("stocks: 출렁임 크면 제외 사유", "출렁임 폭이 기준(5%)을 넘어서" in pg2.inner_text(f"#stockBody{idx_hy}"),
                  pg2.inner_text(f"#stockBody{idx_hy}"))
            # 08:52 / 09:02 — 검사 기준 상세의 확인 기록
            go_view(pg2, "more")
            tap(pg2, "#moreBtn-criteria", 400)
            mtxt = pg2.inner_text("#morningBox")
            check("morning: 미수신 종목 '확인 불가' 표시", "확인 불가" in mtxt)
            check("morning: 미수신 안내 문구", "08:52 예상체결가 미수신" in mtxt and "대체하지 않았" in mtxt)
            check("morning: 09:02 시초가 재확인 카드 분리", pg2.is_visible("#open902Card") and "09:02 시초가 확정 재확인" in mtxt)
            o902 = pg2.inner_text("#open902Card")
            check("morning: 09:02 로그 값 표시", "5,510" in o902 and "0.55%" in o902, o902[:200])
            pg2.screenshot(path=os.path.join(shots, "mobile_morning.png"))
            # Track A profitStaleDays 문구 (비교 종목 상세)
            go_view(pg2, "more")
            tap(pg2, "#moreBtn-compare", 450)
            ptxt = pg2.inner_text("#picksBox")
            check("profitStaleDays: 확인 불가 · 직전 정상 3일 전(2026-12-19)",
                  "확인 불가 · 직전 정상 3일 전(2026-12-19)" in ptxt, ptxt[:400])
            ctx2.close()

            # 2027-01-04 10:00 특별 개장 — open902 카드 제목·관측 시각 동적화
            def mut_1000(d):
                mut_morning(d)
                d["morning"]["statusLabel"] = "2027-01-04(월) 08:52 점검 완료"
                d["morning"]["open902"][0]["openObservedAt"] = "10:00"
                d["morning"]["open902"][0]["openTime"] = "10:00"
                d["morning"]["open902"][0]["source"] = "확정 시초가(10:00)"
            td_b, h2b, url2b = make_data_dir(mut_1000)
            try:
                ctx2b = browser.new_context(viewport={"width": 390, "height": 844})
                pg2b = ctx2b.new_page()
                attach_listeners(pg2b, "special_open")
                open_app(pg2b, url2b)
                go_view(pg2b, "more")
                tap(pg2b, "#moreBtn-criteria", 400)
                mtxt2 = pg2b.inner_text("#morningBox")
                o902b = pg2b.inner_text("#open902Card")
                check("morning(10:00): 카드 제목 동적화", "10:00 시초가 확정 재확인" in mtxt2 and "09:02 시초가 확정 재확인" not in mtxt2, o902b[:200])
                check("morning(10:00): 관측 시각 10:00 보존", "10:00 관측" in o902b, o902b[:300])
                check("morning(10:00): 개장 연기 안내", "개장 연기" in o902b and "10:00~15:30" in o902b, o902b[:300])
                pg2b.screenshot(path=os.path.join(shots, "mobile_morning_1000.png"))
                ctx2b.close()
            finally:
                h2b.shutdown()
                shutil.rmtree(td_b, ignore_errors=True)
        finally:
            h2.shutdown()
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 5b) 종목 펼침 — 미수신 '확인 불가' · 관측 시각 09:07 라벨 · 가로 넘침 0
        # =====================================================================
        _miss = {}

        def mut_noquote(d):
            Bp = d["tracks"]["B"]["picks"]
            _miss["close"] = Bp[0]["name"]
            _miss["open"] = Bp[1]["name"]
            _miss["later"] = Bp[2]["name"]
            Bp[0]["close"] = None
            Bp[0]["change"] = None
            miss_code = Bp[1]["code"]
            d["morning"]["open902"] = [o for o in d["morning"]["open902"] if str(o.get("code")) != str(miss_code)]
            for o in d["morning"]["open902"]:
                if str(o.get("code")) == str(Bp[2]["code"]):
                    o["openObservedAt"] = "09:07"

        td_m, h_m, url_m = make_data_dir(mut_noquote)
        try:
            ctx_m = browser.new_context(viewport={"width": 390, "height": 844})
            pg_m = ctx_m.new_page()
            attach_listeners(pg_m, "stocks_missing")
            open_app(pg_m, url_m)
            go_view(pg_m, "stocks")
            names_m = [pg_m.locator("#stockList .stock-name").nth(i).inner_text().strip() for i in range(5)]
            ic = names_m.index(_miss["close"])
            tap(pg_m, f"#stockList .stock-row >> nth={ic}", 200)
            v_close = pg_m.locator(f"#stockBody{ic} .stock-kv").nth(0).locator(".stock-v").inner_text().strip()
            check("stocks: 전일 종가 미수신 → '확인 불가'", v_close == "확인 불가", v_close)
            io = names_m.index(_miss["open"])
            tap(pg_m, f"#stockList .stock-row >> nth={io}", 200)
            b_open = pg_m.inner_text(f"#stockBody{io}")
            v_open = pg_m.locator(f"#stockBody{io} .stock-kv").nth(1).locator(".stock-v").inner_text().strip()
            check("stocks: 오늘 시초가 미수신 → '확인 불가'", v_open == "확인 불가" and "오늘 시초가(09:02)" in b_open, b_open)
            il = names_m.index(_miss["later"])
            tap(pg_m, f"#stockList .stock-row >> nth={il}", 200)
            b_later = pg_m.inner_text(f"#stockBody{il}")
            check("stocks: 관측 시각 09:07이면 라벨도 09:07",
                  "오늘 시초가(09:07)" in b_later and "오늘 시초가(09:02)" not in b_later, b_later)
            check("stocks: 미수신·09:07 펼친 상태 가로 넘침·잘림 0",
                  len(clipping_issues(pg_m, "view-stocks")) == 0, clipping_issues(pg_m, "view-stocks")[:3])
            check("stocks_missing: 콘솔·페이지 에러 0",
                  len([e for e in ERRORS if e[0] == "stocks_missing"]) == 0,
                  [e for e in ERRORS if e[0] == "stocks_missing"][:2])
            ctx_m.close()
        finally:
            h_m.shutdown()
            shutil.rmtree(td_m, ignore_errors=True)

        # =====================================================================
        # 6) KOSPI 20일선 하회 — 관망(신규 진입 보류) · TOP 5 비노출 · 종목 탭 0개
        # =====================================================================
        def mut_gate(d):
            g = {"index": "KOSPI", "asOf": "2026-12-21", "close": 4800.0, "sma20": 5000.0, "above20Sma": False,
                 "diffPct": -4.0, "label": "KOSPI < 20SMA", "status": "관망(신규 진입 보류)",
                 "rule": "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · 하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지)",
                 "note": "관망(신규 진입 보류) · 모의 관찰 기록은 유지"}
            B = d["tracks"]["B"]
            B["gate"] = g
            d["market"]["kospiRegime"] = g
            B["entryBlocked"] = True
            B["picksExposed"] = False
            B["status"] = "관망(신규 진입 보류)"
            B["entryStatus"] = "관망(신규 진입 보류)"
            for pk in B["picks"]:
                pk["marketGateBlocked"] = True
                pk["marketGateReason"] = "관망(신규 진입 보류)"

        td, h3, url3 = make_data_dir(mut_gate)
        try:
            ctx3 = browser.new_context(viewport={"width": 390, "height": 844})
            pg3 = ctx3.new_page()
            attach_listeners(pg3, "gate_block")
            open_app(pg3, url3)
            check("gate(하회): 오늘 탭 검사한 종목 0개",
                  txt(pg3, "#todayStocksLink") == "검사한 종목 0개 ›", txt(pg3, "#todayStocksLink"))
            check("gate(하회): 오늘 탭 결론은 중립 문구 유지", pg3.get_attribute("#todayVerdict", "data-verdict") == "none" and
                  "오늘 새로 볼 종목은 없어요" in pg3.inner_text("#todayVerdict"))
            check("gate(하회): 검사 결과 '검사한 종목 없음'", pg3.inner_text("#todayExam").strip() == "검사한 종목 없음",
                  pg3.inner_text("#todayExam"))
            go_view(pg3, "stocks")
            check("gate(하회): 종목 탭 빈 안내", "오늘은 검사한 종목이 없어요." in pg3.inner_text("#stockList"))
            check("gate(하회): 종목 탭 제목 '검사한 종목 0개'", pg3.inner_text("#stocksTitle").strip() == "검사한 종목 0개",
                  pg3.inner_text("#stocksTitle"))
            go_view(pg3, "more")
            tap(pg3, "#moreBtn-criteria", 400)
            ms3 = pg3.inner_text("#modeStrip")
            check("gate(하회): 상단 배너 유지", "[매수 금지 · 파이프라인 검증 전용]" in ms3, ms3[:200])
            check("gate(하회): 상단 관망 상태", "관망(신규 진입 보류)" in ms3, ms3[:200])
            tap(pg3, "#bn-more", 250)
            tap(pg3, "#moreBtn-compare", 450)
            check("gate(하회): Track B 탭 관망(비노출)", "관망(비노출)" in pg3.inner_text("#trackBar"))
            tap(pg3, '#trackBar [data-track-btn="B"]', 250)
            tb3 = pg3.inner_text("#trackBBox")
            check("gate(하회): 관망 잠금 안내", pg3.locator("#trackBGateLock").count() == 1 and "관망(신규 진입 보류)" in tb3 and "TOP 5 비노출" in tb3, tb3[:300])
            check("gate(하회): TOP 5 픽 카드 비노출", pg3.locator("#trackBBox .pick").count() == 0)
            check("gate(하회): TOP 5 표 비노출", pg3.locator("#trackBBox .picks-tbl").count() == 0)
            check("gate(하회): Track B 카드 배너", pg3.locator("#trackBBox .verify-banner .vb-main").first.inner_text() == "[매수 금지 · 파이프라인 검증 전용]")
            check("gate(하회): 가로 넘침 없음", pg3.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
                  pg3.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
            pg3.screenshot(path=os.path.join(shots, "mobile_gate_blocked.png"))
            ctx3.close()
        finally:
            h3.shutdown()
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 7) 데이터 만료(stale) → ❓ 판단할 수 없어요 · 미확인 (만료와 구분)
        # =====================================================================
        def mut_stale(d):
            d["manifest"]["stale"] = True
            d["manifest"]["status"] = "stale"
            d["manifest"]["staleBusinessDays"] = 5

        td, h4, url4 = make_data_dir(mut_stale)
        try:
            ctx4 = browser.new_context(viewport={"width": 390, "height": 844})
            pg4 = ctx4.new_page()
            attach_listeners(pg4, "stale_simple")
            open_app(pg4, url4)
            check("stale: 결론 data-verdict=unknown", pg4.get_attribute("#todayVerdict", "data-verdict") == "unknown")
            v4 = pg4.inner_text("#todayVerdict")
            check("stale: ❓ 판단할 수 없어요", "❓" in v4 and "판단할 수 없어요" in v4, v4)
            check("stale: 부제 '정보 확인 못 함'", "정보 확인 못 함" in v4, v4)
            check("stale: 결론에 쉬어요/아직 사지 마세요 없음", "쉬어요" not in v4 and "아직 사지 마세요" not in v4, v4)
            check(f"stale: 가격 날짜 = {BASE_MD} 종가 (미확인)",
                  pg4.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (미확인)", pg4.inner_text("#todayPriceDate"))
            check("stale: 검사 결과는 기준일 붙여 유지",
                  pg4.inner_text("#todayExam").strip() == f"{BASE_MD} 기준 · {EXAMP}", pg4.inner_text("#todayExam"))
            check("stale: 고지 2줄 그대로",
                  "투자 자문이 아니며 최종 판단은 본인 책임이에요." in pg4.inner_text("#todayNotice") and
                  "확인 못 한 날은 판단 금지" in pg4.inner_text("#todayNotice"))
            check("stale: 데이터 상태 꼬리표 '미확인'", pg4.inner_text("#dataStateChip").strip() == "미확인" and
                  pg4.get_attribute("#dataStateChip", "data-state") == "unknown",
                  (pg4.inner_text("#dataStateChip"), pg4.get_attribute("#dataStateChip", "data-state")))
            go_view(pg4, "stocks")
            tap(pg4, "#stockList .stock-row >> nth=0", 200)
            b4 = pg4.inner_text("#stockBody0")
            check("stale: 종목 펼침 '(미확인)' + 기준일 병기",
                  "(미확인)" in b4 and f"{BASE_MD} 종가 기준" in b4, b4)
            check("stale: 종목 날짜 줄 data-state=unknown",
                  pg4.get_attribute("#stockBody0 .stock-date", "data-state") == "unknown")
            m4 = today_no_scroll_metrics(pg4)
            check("stale: 390×844 스크롤 0", m4["docH"] <= m4["innerH"] + 1 and m4["listBottom"] <= m4["navTop"], m4)
            pg4.screenshot(path=os.path.join(shots, "mobile_today_stale.png"))
            ctx4.close()
        finally:
            h4.shutdown()
            shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 8) 신선도 만료 시각(expiresAt) 경과 자동 만료 — 시계를 만료 1분 뒤로 밀어 실측
        # =====================================================================
        ctx5 = browser.new_context(viewport={"width": 390, "height": 844})
        pg5 = ctx5.new_page()
        attach_listeners(pg5, "expired_1800")
        pg5.add_init_script(AUTH_SCRIPT)
        pg5.clock.install(time=EXPIRE_CLOCK)
        pg5.goto(url, wait_until="domcontentloaded")
        pg5.wait_for_selector("#app.on", timeout=8000)
        pg5.wait_for_timeout(400)
        check("expire(만료 후): data-verdict=unknown", pg5.get_attribute("#todayVerdict", "data-verdict") == "unknown")
        v5 = pg5.inner_text("#todayVerdict")
        check("expire(만료 후): ❓ 판단할 수 없어요", "❓" in v5 and "판단할 수 없어요" in v5, v5)
        check("expire(만료 후): 부제 '만료 시각 경과'", "만료 시각 경과" in v5, v5)
        check("expire(18:00): 가격 날짜 (만료)", pg5.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (만료)",
              pg5.inner_text("#todayPriceDate"))
        check("expire(18:00): 지난 검사 결과 기준일 붙여 남김",
              pg5.inner_text("#todayExam").strip() == f"{BASE_MD} 기준 · {EXAMP}", pg5.inner_text("#todayExam"))
        check("expire(18:00): 검사한 종목 링크 유지", "검사한 종목 5개" in pg5.inner_text("#todayStocksLink"))
        check("expire(18:00): 고지 2줄 유지", pg5.locator("#todayNotice p").count() == 2)
        check("expire(18:00): 허브 데이터 상태 꼬리표 '만료'",
              pg5.inner_text("#dataStateChip").strip() == "만료" and pg5.get_attribute("#dataStateChip", "data-state") == "expired",
              (pg5.inner_text("#dataStateChip"), pg5.get_attribute("#dataStateChip", "data-state")))
        m5 = today_no_scroll_metrics(pg5)
        check("expire(18:00): 390×844 스크롤 0 · 하단 여유", m5["docH"] <= m5["innerH"] + 1 and m5["navTop"] - m5["listBottom"] >= 24, m5)
        check("expire(18:00): 콘솔·페이지 에러 0(지금까지)", len([e for e in ERRORS if e[0] == "expired_1800"]) == 0,
              [e for e in ERRORS if e[0] == "expired_1800"][:3])
        pg5.screenshot(path=os.path.join(shots, "mobile_today_expired.png"))
        go_view(pg5, "stocks")
        tap(pg5, "#stockList .stock-row >> nth=0", 200)
        b5 = pg5.inner_text("#stockBody0")
        check("expire(18:00): 종목 펼침 '(만료)' + 기준일 병기",
              "(만료)" in b5 and f"{BASE_MD} 종가 기준" in b5, b5)
        check("expire(18:00): 종목 날짜 줄 data-state=expired",
              pg5.get_attribute("#stockBody0 .stock-date", "data-state") == "expired")
        check("expire(18:00): 종목 펼침 가로 넘침·잘림 0", len(clipping_issues(pg5, "view-stocks")) == 0,
              clipping_issues(pg5, "view-stocks")[:3])
        pg5.screenshot(path=os.path.join(shots, "stocks_expired_open.png"))
        go_view(pg5, "more")
        tap(pg5, "#moreBtn-status", 400)
        ds5 = pg5.inner_text("#dataStateBox")
        check("expire(18:00): 데이터 상태 상세에 만료·지남 표시", "만료" in ds5 and "지남" in ds5, ds5[:300])
        ctx5.close()

        # 만료 1분 전 — 아직 만료는 아니지만 갱신 예정 시각은 지났으므로 '갱신 지연(신선도 유지)'
        ctx6 = browser.new_context(viewport={"width": 390, "height": 844})
        pg6 = ctx6.new_page()
        attach_listeners(pg6, "before_expire")
        pg6.add_init_script(AUTH_SCRIPT)
        pg6.clock.install(time=BEFORE_CLOCK)
        pg6.goto(url, wait_until="domcontentloaded")
        pg6.wait_for_selector("#app.on", timeout=8000)
        pg6.wait_for_timeout(400)
        check("delay(만료 1분 전): 결론은 판단 불가 아님(중립 유지)",
              pg6.get_attribute("#todayVerdict", "data-verdict") == "none",
              pg6.get_attribute("#todayVerdict", "data-verdict"))
        check("delay(만료 1분 전): 가격 날짜 (확인됨)",
              pg6.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (확인됨)", pg6.inner_text("#todayPriceDate"))
        check("delay(만료 1분 전): 꼬리표 '갱신 지연' · data-state=delay",
              pg6.inner_text("#dataStateChip").strip() == "갱신 지연" and
              pg6.get_attribute("#dataStateChip", "data-state") == "delay",
              (pg6.inner_text("#dataStateChip"), pg6.get_attribute("#dataStateChip", "data-state")))
        check("delay(만료 1분 전): 만료 아님(만료 꼬리표·❓ 없음)",
              "만료" not in pg6.inner_text("#view-today").replace("만료 시각", "") and "판단할 수 없어요" not in pg6.inner_text("#view-today"),
              pg6.inner_text("#view-today")[:200])
        check("delay(만료 1분 전): #todayNext = 갱신 지연 문구",
              pg6.inner_text("#todayNext").strip() == DELAY_NEXT, pg6.inner_text("#todayNext"))
        check("delay(만료 1분 전): #todayExam = 두 축 파생 문구 유지",
              pg6.inner_text("#todayExam").strip() == EXAMP, pg6.inner_text("#todayExam"))
        check("delay(만료 1분 전): 4곳 data-state 일치",
              all(v["state"] == "delay" for v in four_state(pg6).values()), four_state(pg6))
        m6 = today_no_scroll_metrics(pg6)
        check("delay(만료 1분 전): 390×844 스크롤 0", m6["docH"] <= m6["innerH"] + 1, m6)
        ctx6.close()

        # 갱신 예정(nextUpdateAt) 1분 전 — 아직 정상(확인 완료)
        ctx7 = browser.new_context(viewport={"width": 390, "height": 844})
        pg7 = ctx7.new_page()
        attach_listeners(pg7, "before_update")
        pg7.add_init_script(AUTH_SCRIPT)
        pg7.clock.install(time=OK_CLOCK)
        pg7.goto(url, wait_until="domcontentloaded")
        pg7.wait_for_selector("#app.on", timeout=8000)
        pg7.wait_for_timeout(400)
        check("ok(갱신 예정 1분 전): 꼬리표 '확인 완료' · data-state=ok",
              pg7.inner_text("#dataStateChip").strip() == "확인 완료" and
              pg7.get_attribute("#dataStateChip", "data-state") == "ok",
              (pg7.inner_text("#dataStateChip"), pg7.get_attribute("#dataStateChip", "data-state")))
        check("ok(갱신 예정 1분 전): #todayNext = 다음 갱신 예정 시각",
              pg7.inner_text("#todayNext").strip() == NEXT_WHEN, pg7.inner_text("#todayNext"))
        ctx7.close()

        # 갱신 예정(nextUpdateAt) 1분 뒤 — 갱신 지연(신선도 유지), 만료 아님
        ctx8 = browser.new_context(viewport={"width": 390, "height": 844})
        pg8 = ctx8.new_page()
        attach_listeners(pg8, "delay_1min")
        pg8.add_init_script(AUTH_SCRIPT)
        pg8.clock.install(time=DELAY_CLOCK)
        pg8.goto(url, wait_until="domcontentloaded")
        pg8.wait_for_selector("#app.on", timeout=8000)
        pg8.wait_for_timeout(400)
        check("delay(nextUpdateAt 경과·expiresAt 전): 꼬리표 '갱신 지연' · data-state=delay",
              pg8.inner_text("#dataStateChip").strip() == "갱신 지연" and
              pg8.get_attribute("#dataStateChip", "data-state") == "delay",
              (pg8.inner_text("#dataStateChip"), pg8.get_attribute("#dataStateChip", "data-state")))
        check("delay(nextUpdateAt 경과·expiresAt 전): #todayNext = 'HH:MM · 갱신 지연(신선도 유지)'",
              pg8.inner_text("#todayNext").strip() == DELAY_NEXT, pg8.inner_text("#todayNext"))
        check("delay(nextUpdateAt 경과·expiresAt 전): 결론·가격 날짜 유지(만료 아님)",
              pg8.get_attribute("#todayVerdict", "data-verdict") == "none" and
              pg8.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (확인됨)",
              (pg8.get_attribute("#todayVerdict", "data-verdict"), pg8.inner_text("#todayPriceDate")))
        ctx8.close()

        # =====================================================================
        # 9) schemaVersion / dataVersion 불일치 · 구형 data.js 캐시 방어
        # =====================================================================
        for label, mut in (
            ("schemaVersion 불일치", lambda d: d["summary"].__setitem__("schemaVersion", 1)),
            ("schemaVersion 미래값", lambda d: d["summary"].__setitem__("schemaVersion", 99)),
            ("dataVersion 불일치", lambda d: d["summary"].__setitem__("dataVersion", "other-build")),
            ("summary 없음(구형 캐시)", lambda d: d.pop("summary", None)),
        ):
            td, hx, urlx = make_data_dir(mut)
            try:
                ctxx = browser.new_context(viewport={"width": 390, "height": 844})
                pgx = ctxx.new_page()
                attach_listeners(pgx, "mismatch_" + label)
                open_app(pgx, urlx)
                check(f"guard[{label}]: data-verdict=unknown", pgx.get_attribute("#todayVerdict", "data-verdict") == "unknown",
                      pgx.get_attribute("#todayVerdict", "data-verdict"))
                vx = pgx.inner_text("#todayVerdict")
                check(f"guard[{label}]: ❓ 판단할 수 없어요 · 정보 확인 못 함",
                      "❓" in vx and "판단할 수 없어요" in vx and "정보 확인 못 함" in vx, vx)
                check(f"guard[{label}]: 확인 완료 대신 미확인 표시",
                      pgx.inner_text("#dataStateChip").strip() == "미확인" and
                      pgx.inner_text("#todayPriceDate").strip() == f"{BASE_MD} 종가 (미확인)",
                      (pgx.inner_text("#dataStateChip"), pgx.inner_text("#todayPriceDate")))
                check(f"guard[{label}]: 값은 숨기지 않고 지난 검사 결과를 기준일과 함께 남김",
                      pgx.inner_text("#todayExam").strip() == f"{BASE_MD} 기준 · {EXAMP}",
                      pgx.inner_text("#todayExam"))
                check(f"guard[{label}]: '확인 완료' 문구가 요약에 없음",
                      "확인 완료" not in pgx.inner_text("#view-today") and "확인 완료" not in pgx.inner_text("#dataStateChip"))
                go_view(pgx, "more")
                check(f"guard[{label}]: 허브 꼬리표 미확인", pgx.inner_text("#dataStateChip").strip() == "미확인")
                tap(pgx, "#moreBtn-status", 400)
                dsx = pgx.inner_text("#dataStateBox")
                check(f"guard[{label}]: 데이터 상태 상세에 이유 표시",
                      "미확인" in dsx and ("버전" in dsx or "자료 번호" in dsx or "형식" in dsx), dsx[:300])
                check(f"guard[{label}]: 마지막 확인 시각은 따로 표시", "마지막 확인 시각" in dsx and
                      (ASOF_TS in dsx or BASE_TS in dsx or UPDATED_TS in dsx), dsx[:400])
                ctxx.close()
            finally:
                hx.shutdown()
                shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 9b) 만료·버전 불일치 시 4곳(가격 날짜·검사 결과·다음 확인·데이터 상태 꼬리표)
        #     동시 전환 통합 실측 — #116·#117
        # =====================================================================
        def mut_none(d):
            pass

        def mut_schema_bad(d):
            d["summary"]["schemaVersion"] = 1

        def mut_summary_missing(d):
            d.pop("summary", None)

        scenarios = [
            ("갱신 예정 직전", OK_CLOCK, mut_none, "ok", "확인 완료",
             f"{BASE_MD} 종가 (확인됨)", EXAMP, NEXT_WHEN),
            ("갱신 지연(신선도 유지)", DELAY_CLOCK, mut_none, "delay", "갱신 지연",
             f"{BASE_MD} 종가 (확인됨)", EXAMP, DELAY_NEXT),
            ("만료 직전(갱신 지연)", BEFORE_CLOCK, mut_none, "delay", "갱신 지연",
             f"{BASE_MD} 종가 (확인됨)", EXAMP, DELAY_NEXT),
            ("만료 후", EXPIRE_CLOCK, mut_none, "expired", "만료",
             f"{BASE_MD} 종가 (만료)", f"{BASE_MD} 기준 · {EXAMP}", NEXT_WHEN + " · 지남"),
            ("schemaVersion 불일치", MID_CLOCK, mut_schema_bad, "unknown", "미확인",
             f"{BASE_MD} 종가 (미확인)", f"{BASE_MD} 기준 · {EXAMP}", NEXT_WHEN + " (미확인)"),
            ("summary 누락", MID_CLOCK, mut_summary_missing, "unknown", "미확인",
             f"{BASE_MD} 종가 (미확인)", f"{BASE_MD} 기준 · {EXAMP}", NEXT_WHEN + " (미확인)"),
            ("기기 시계 되감김(전일)", "2026-12-21T12:00:00+09:00", mut_none, "unknown", "미확인",
             f"{BASE_MD} 종가 (미확인)", f"{BASE_MD} 기준 · {EXAMP}", NEXT_WHEN + " (미확인)"),
        ]
        for label, clock, mut, exp_state, exp_chip, exp_price, exp_exam, exp_next in scenarios:
            td, hz, urlz = make_data_dir(mut)
            try:
                ctxz = browser.new_context(viewport={"width": 390, "height": 844})
                pgz = ctxz.new_page()
                attach_listeners(pgz, "four_" + label)
                pgz.add_init_script(AUTH_SCRIPT)
                pgz.clock.install(time=clock)
                pgz.goto(urlz, wait_until="domcontentloaded")
                pgz.wait_for_selector("#app.on", timeout=8000)
                pgz.wait_for_timeout(400)
                s4 = four_state(pgz)
                check(f"[{label}] 4곳 data-state 동시 = {exp_state}",
                      all(s4[k] and s4[k]["state"] == exp_state
                          for k in ("todayPriceDate", "todayExam", "todayNext", "dataStateChip")), s4)
                check(f"[{label}] 가격 날짜 = {exp_price}", s4["todayPriceDate"]["text"] == exp_price, s4["todayPriceDate"])
                check(f"[{label}] 검사 결과 = {exp_exam}", s4["todayExam"]["text"] == exp_exam, s4["todayExam"])
                check(f"[{label}] 다음 확인 = {exp_next}", s4["todayNext"]["text"] == exp_next, s4["todayNext"])
                check(f"[{label}] 데이터 상태 꼬리표 = {exp_chip}",
                      s4["dataStateChip"]["text"] == exp_chip, s4["dataStateChip"])
                go_view(pgz, "more", 350)
                check(f"[{label}] 자세히 허브 꼬리표 일치",
                      pgz.inner_text("#dataStateChip").strip() == exp_chip and
                      pgz.get_attribute("#dataStateChip", "data-state") == exp_state,
                      (pgz.inner_text("#dataStateChip"), pgz.get_attribute("#dataStateChip", "data-state")))
                if exp_state == "expired":
                    check("[18:00] 만료 시 오늘 탭 '확인 완료' 잔존 0건",
                          "확인 완료" not in pgz.inner_text("#view-today"))
                    check("[18:00] 만료 시 자세히 허브 '확인 완료' 잔존 0건",
                          "확인 완료" not in pgz.inner_text("#view-more"))
                    tap(pgz, "#moreBtn-status", 400)
                    dsz = pgz.inner_text("#dataStateBox")
                    check("[18:00] 만료 시 데이터 상태 상세: 만료·지남 표시 · '확인 완료' 잔존 0건",
                          "만료" in dsz and "지남" in dsz and "확인 완료" not in dsz, dsz[:300])
                pgz.screenshot(path=os.path.join(shots, "mobile_four_" + re.sub(r"[^0-9A-Za-z]", "_", label) + ".png"))
                ctxz.close()
            finally:
                hz.shutdown()
                shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 9c) 비교 종목 5개 상태 꼬리표 — 데이터 기반 동적 (모두 제외 / N개 제외 / 꼬리표 없음)
        # =====================================================================
        def mut_compare(n_excluded):
            def f(d):
                picks = d["tracks"]["A"]["picks"]
                for i, p in enumerate(picks):
                    if i < n_excluded:
                        p["eligibility"] = {"status": "확인 불가", "reasons": []}
                        p["eligibilityBlocked"] = True
                        p["entryBlocked"] = True
                    else:
                        p["eligibility"] = {"status": "통과", "reasons": []}
                        p["eligibilityBlocked"] = False
                        p["entryBlocked"] = False
            return f

        for n_ex, exp_tag in ((5, "비교 종목 5개 (모두 제외)"), (2, "비교 종목 5개 (2개 제외)"), (0, "비교 종목 5개")):
            td, hc, urlc = make_data_dir(mut_compare(n_ex))
            try:
                ctxc = browser.new_context(viewport={"width": 390, "height": 844})
                pgc = ctxc.new_page()
                attach_listeners(pgc, "compare_tag_" + str(n_ex))
                open_app(pgc, urlc)
                check(f"compare-tag[{n_ex}제외]: 메뉴 이름 = {exp_tag}",
                      pgc.inner_text("#moreName-compare").strip() == exp_tag, pgc.inner_text("#moreName-compare"))
                check(f"compare-tag[{n_ex}제외]: 메뉴 부제 = 다른 묶음",
                      pgc.inner_text("#moreSub-compare").strip() == "비교 관찰군 · 검사한 종목 5개와 다른 묶음")
                go_view(pgc, "stocks", 300)
                check(f"compare-tag[{n_ex}제외]: 종목 탭 링크 = {exp_tag} 보기 ›",
                      pgc.inner_text("#stocksMore").strip() == exp_tag + " 보기 ›", pgc.inner_text("#stocksMore"))
                go_view(pgc, "more", 300)
                tap(pgc, "#moreBtn-compare", 400)
                check(f"compare-tag[{n_ex}제외]: 상세 제목 동일", pgc.inner_text("#moreDetailTitle").strip() == exp_tag,
                      pgc.inner_text("#moreDetailTitle"))
                check(f"compare-tag[{n_ex}제외]: 상세 헤더 동일",
                      pgc.inner_text("#compareHeadTitle").strip() == exp_tag + " — Track A 비교 관찰군",
                      pgc.inner_text("#compareHeadTitle"))
                ctxc.close()
            finally:
                hc.shutdown()
                shutil.rmtree(td, ignore_errors=True)

        # =====================================================================
        # 10) PC 1280px
        # =====================================================================
        ctxpc = browser.new_context(viewport={"width": 1280, "height": 900})
        pgpc = ctxpc.new_page()
        attach_listeners(pgpc, "pc")
        open_app(pgpc, url)
        check("pc: 기본 오늘 탭", view_on(pgpc, "today"))
        check("pc: 오늘 탭 가로 넘침 없음",
              pgpc.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pgpc.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        tw = pgpc.evaluate("() => document.querySelector('.today-wrap').getBoundingClientRect().width")
        check("pc: 오늘 본문 폭 ≤560 중앙 정렬", tw <= 560.5, tw)
        check("pc: 결론 ⏸ 오늘 새로 볼 종목은 없어요", "오늘 새로 볼 종목은 없어요" in pgpc.inner_text("#todayVerdict"))
        check("pc: 4탭 라벨", [pgpc.inner_text(f"#bn-{v}").strip() for v in ("today", "stocks", "holdings", "more")] == ["오늘", "종목", "내 보유", "자세히"])
        go_view(pgpc, "stocks")
        check("pc: 종목 탭 가로 넘침 없음", pgpc.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        go_view(pgpc, "more", 300)
        check("pc: 허브 메뉴 5줄·2중 탭 0", pgpc.locator("#moreMenu .menu-row").count() == 5 and
              pgpc.locator("#view-more .tabs, #view-more .tab").count() == 0)
        check("pc: 허브 가로 넘침 없음", pgpc.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"))
        tap(pgpc, "#moreBtn-compare", 500)
        check("pc: Track A 표(wide) 표시", pgpc.is_visible("#picksBox .picks-tbl"))
        check("pc: 상단 배너 [매수 금지 · 파이프라인 검증 전용]", "[매수 금지 · 파이프라인 검증 전용]" in pgpc.inner_text("#modeStrip") or
              "[매수 금지 · 파이프라인 검증 전용]" in pgpc.inner_text("#compareBox"))
        check("pc: 가로 넘침 없음", pgpc.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pgpc.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        tap(pgpc, '#trackBar [data-track-btn="B"]')
        check("pc: Track B 표(wide) 표시", pgpc.is_visible("#trackBBox .picks-tbl"))
        pctb = pgpc.inner_text("#trackBBox")
        check("pc: Track B 카드 배너·관찰 트랙 라벨", "[매수 금지 · 파이프라인 검증 전용]" in pctb and "관찰 트랙 (EXP-001 기각)" in pctb and "주력 후보" not in pctb, pctb[:300])
        check("pc: Track B 표 잠금 배지 없음(분류 통과)", pgpc.locator('#trackBBox .picks-tbl .pb[data-lock="1"]').count() == 0 and
              "분류 통과" in pctb, pctb[:400])
        tap(pgpc, "#bn-more", 250)
        tap(pgpc, "#moreBtn-criteria", 450)
        check("pc: 검사 기준 배너·실험은 지난 검사 기록", "[매수 금지 · 파이프라인 검증 전용]" in pgpc.inner_text("#rulesBox"))
        check("pc: 검사 기준 가로 넘침 없음", pgpc.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),
              pgpc.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]"))
        pgpc.screenshot(path=os.path.join(shots, "pc_criteria.png"))
        tap(pgpc, "#bn-more", 250)
        tap(pgpc, "#moreBtn-records", 500)
        check("pc: 지난 검사 기록 실험 대장·백테스트", pgpc.locator("#experimentsCard").count() == 1 and "2년 백테스트" in pgpc.inner_text("#btBox"))
        ctxpc.close()
        browser.close()
    httpd.shutdown()

    real_err = [e for e in ERRORS if e[1] in ("console", "pageerror")]
    check("콘솔 에러 0건", len(real_err) == 0, str(real_err[:5]))
    print(f"\nSUMMARY: {sum(1 for _, ok, _ in RESULTS if ok)}/{len(RESULTS)} passed")


if __name__ == "__main__":
    main()
