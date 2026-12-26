#!/usr/bin/env python3
"""2026-12-26 승인 ⑥ 검증 — 전 화면 공통 배너 · 출처 · 세션 · 표본 수(n) · 기준시각 · 스냅샷 표기.

대상: 웹(tmp/stock-deploy) · 개인 미니앱(mini-apps/krx-swing) · 공유 미니앱(mini-apps/krx-swing-share)
탭: 오늘 / 종목 / 내 보유 / 자세히(허브 + 상세) — 모든 탭 상단에 #truthStrip 이 보이고
    [매수 금지 · 검증 전용 (손실 방지 · 후보 압축기)] · 기준일 · 기준시각 · 세션 · 출처 ·
    데이터 행 수 분리 표기(정규장 10행 / 시간외 79행 · 합산 해석 금지) · 성과 표본(독립) ·
    제외(격리) 79행 · 스냅샷 ID 가 같은 내용으로 표시되는지 확인.
    (2026-12-26 #138+#139 통합 7건 — 큰 n=89 를 먼저 보이지 않게 분리 표기)

실행: python3 tmp/stock-deploy/tests/verify_1226_banner.py
"""
import functools
import os
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

os.environ['LD_LIBRARY_PATH'] = ':'.join(filter(None, [
    '/workspace/.local/chromedeps/usr/lib/x86_64-linux-gnu',
    '/workspace/.libs/usr/lib/x86_64-linux-gnu',
    '/workspace/.chromium-libs/root/usr/lib/x86_64-linux-gnu',
    os.environ.get('LD_LIBRARY_PATH')]))
from playwright.sync_api import sync_playwright

DEPLOY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(os.path.dirname(DEPLOY))
PERSONAL = os.path.join(WS, 'mini-apps/krx-swing')
SHARE = os.path.join(WS, 'mini-apps/krx-swing-share')
DOWNLOADS = os.path.join(WS, 'downloads')
CLOCK = '2026-12-26T09:50:00+09:00'
SNAP = '20261225T205916-r22-794511'
BANNER = '매수 금지 · 검증 전용 (손실 방지 · 후보 압축기)'

RESULTS = []


def check(name, cond, detail=''):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + ((' :: ' + str(detail)[:400]) if (detail != '' and not cond) else ''))


class Q(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(d):
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Q, directory=d))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f'http://127.0.0.1:{httpd.server_address[1]}/index.html'


def txt(pg, sel):
    return ' '.join(pg.inner_text(sel).split())


def _lum(rgb):
    def f(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2])


def _parse_color(s):
    m = re.match(r'rgba?\(([^)]+)\)', (s or '').strip())
    if not m:
        return None
    parts = [p.strip() for p in m.group(1).replace('/', ',').split(',')]
    return [float(parts[0]), float(parts[1]), float(parts[2])]


def contrast_of(pg, sel):
    d = pg.evaluate("""(sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const cs = getComputedStyle(el);
      let n = el, bg = null;
      while (n && n.nodeType === 1) {
        const c = getComputedStyle(n).backgroundColor;
        if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { bg = c; break; }
        n = n.parentElement;
      }
      if (!bg) bg = getComputedStyle(document.body).backgroundColor;
      return { color: cs.color, bg: bg };
    }""", sel)
    if not d:
        return None
    fg, bg = _parse_color(d['color']), _parse_color(d['bg'])
    if fg is None or bg is None:
        return None
    l1, l2 = _lum(fg), _lum(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def strip_info(pg):
    return pg.evaluate("""() => {
      const s = document.getElementById('truthStrip');
      if (!s) return null;
      const r = s.getBoundingClientRect();
      const cs = getComputedStyle(s);
      return { display: cs.display, visible: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0,
               top: r.top, height: r.height, scrollTop: window.scrollY };
    }""")


def open_page(browser, url, pin, errors, viewport=(390, 844)):
    ctx = browser.new_context(viewport={'width': viewport[0], 'height': viewport[1]}, device_scale_factor=2,
                              user_agent='Mozilla/5.0 (Linux; Android 13) Mobile')
    pg = ctx.new_page()
    pg.on('console', lambda m: errors.append(('console', m.text)) if m.type == 'error' else None)
    pg.on('pageerror', lambda e: errors.append(('pageerror', str(e))))
    if pin:
        pg.add_init_script("try { sessionStorage.setItem('krx-auth-v1', '1'); } catch (e) {}")
    pg.clock.install(time=CLOCK)
    pg.goto(url, wait_until='domcontentloaded')
    pg.wait_for_selector('#app.on', timeout=8000)
    pg.wait_for_timeout(350)
    return ctx, pg


def assert_strip(pg, tag, where):
    s = strip_info(pg)
    check(f'[{tag}] {where}: 공통 기준 띠 #truthStrip 보임', s and s['visible'], s)
    t = txt(pg, '#truthStrip')
    check(f'[{tag}] {where}: 배너 = {BANNER}', BANNER in t or txt(pg, '#tsBanner') == BANNER, t[:200])
    check(f'[{tag}] {where}: 기준일 2026-12-24', '기준일 2026-12-24' in t, t[:300])
    check(f'[{tag}] {where}: 기준시각 2026-12-24 15:30 KST', '기준시각 2026-12-24 15:30 KST' in t, t[:300])
    check(f'[{tag}] {where}: 세션 minute_1530 정규장', '세션 minute_1530 정규장' in t, t[:300])
    check(f'[{tag}] {where}: 출처 네이버 분봉 15:30 정규장 OHLCV', '출처 네이버 분봉 15:30 정규장 OHLCV' in t, t[:300])
    check(f'[{tag}] {where}: 데이터 행 수 분리 표기 — 정규장 10행 / 시간외 79행 (합산 해석 금지 · 데이터 행 수)',
          '정규장 10행 / 시간외 79행 (합산 해석 금지 · 데이터 행 수)' in t, t[:500])
    check(f'[{tag}] {where}: 성과 표본(독립) — 정규장 평가일 1일(2026-12-23) · 10종목 (A 5 · B 5)',
          '성과 표본(독립)' in t and '정규장 평가일 1일(2026-12-23)' in t and '10종목 (A 5 · B 5)' in t, t[:500])
    check(f'[{tag}] {where}: 제외(격리) 79행 — 시간외 세션 79 · 스냅샷 부재(재현 불가) 20',
          '제외(격리) 79행' in t and '시간외 세션 79' in t and '스냅샷 부재(재현 불가) 20' in t, t[:500])
    check(f'[{tag}] {where}: 큰 n=89 먼저 보이지 않음', 'n=89' not in t, t[:400])
    check(f'[{tag}] {where}: 분리 표기가 성과 표본보다 앞에 배치',
          ('정규장 10행 / 시간외 79행' in t) and ('성과 표본(독립)' in t) and
          (t.index('정규장 10행 / 시간외 79행') < t.index('성과 표본(독립)')), t[:500])
    check(f'[{tag}] {where}: 스냅샷 {SNAP}', SNAP in t, t[:400])


def run_app(browser, tag, d, pin, shots, share=False):
    httpd, url = serve(d)
    errors = []
    ctx, pg = open_page(browser, url, pin, errors)

    check(f'[{tag}] 콘솔·페이지 에러 0', not errors, errors[:3])
    check(f'[{tag}] 첫 화면 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))

    # 1) 오늘
    assert_strip(pg, tag, '오늘')
    check(f'[{tag}] 오늘: 매수 금지 고지 문구 유지', '가진 종목 팔라는 뜻 아님' in txt(pg, '#todayVerdict'), txt(pg, '#todayVerdict'))
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['today']))
    # 기준 띠가 헤더·결론 카드를 가리지 않음 (헤더 아래 > 헤더 bottom)
    geo = pg.evaluate("""() => {
      const h = document.getElementById('appHeader').getBoundingClientRect();
      const s = document.getElementById('truthStrip').getBoundingClientRect();
      const v = document.getElementById('todayVerdict').getBoundingClientRect();
      return { headerBottom: h.bottom, stripTop: s.top, stripBottom: s.bottom, verdictTop: v.top };
    }""")
    check(f'[{tag}] 오늘: 띠가 헤더 아래·결론 카드 위(겹침 0)',
          geo['stripTop'] >= geo['headerBottom'] - 0.5 and geo['stripBottom'] <= geo['verdictTop'] + 0.5, geo)

    # 2) 종목
    pg.click('#bn-stocks')
    pg.wait_for_timeout(300)
    assert_strip(pg, tag, '종목')
    check(f'[{tag}] 종목: 안내 문구에 역할(손실 방지 · 후보 압축기)',
          '손실 방지 · 후보 압축기' in txt(pg, '#stocksIntro') and '사라는 뜻이 아니에요' in txt(pg, '#stocksIntro'), txt(pg, '#stocksIntro'))
    check(f'[{tag}] 종목: 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['stocks']))

    # 3) 내 보유
    pg.click('#bn-holdings')
    pg.wait_for_timeout(300)
    assert_strip(pg, tag, '내 보유')
    if share:
        check(f'[{tag}] 내 보유: 공유 고지 유지', '공유 체험판' in txt(pg, '#shareNotice'), txt(pg, '#shareNotice'))
    check(f'[{tag}] 내 보유: 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['holdings']))

    # 4) 자세히(허브)
    pg.click('#bn-more')
    pg.wait_for_timeout(300)
    assert_strip(pg, tag, '자세히(허브)')
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['more']))

    # 4-b) 자세히 → 지난 검사 기록 (상세) — 띠 유지 + 기존 배너·역할·OpenDART 축 문구
    pg.click('#moreBtn-records')
    pg.wait_for_timeout(500)
    assert_strip(pg, tag, '자세히(지난 검사 기록)')
    rec = txt(pg, '#mpanel-records')
    check(f'[{tag}] 지난 검사 기록: 기존 배너 [매수 금지 · 파이프라인 검증 전용] 유지', '[매수 금지 · 파이프라인 검증 전용]' in rec, rec[:200])
    check(f'[{tag}] 지난 검사 기록: 역할·OpenDART 축 문구',
          '손실 방지 · 후보 압축기' in rec and 'OpenDART 공시·재무 중심' in rec and 'EXP-007' in rec, rec[-500:])
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['records']))

    # 4-c) 자세히 → 성적표 상세에서도 띠가 상단에 존재
    pg.click('#moreBack')
    pg.wait_for_timeout(300)
    pg.click('#moreBtn-history')
    pg.wait_for_timeout(500)
    assert_strip(pg, tag, '자세히(성적표)')
    pg.evaluate('() => window.scrollTo(0, 0)')
    pg.wait_for_timeout(100)
    top = pg.evaluate("() => document.getElementById('truthStrip').getBoundingClientRect().top")
    check(f'[{tag}] 성적표: 스크롤 맨 위에서 띠가 화면 안(top>=0)', top >= 0, top)
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['history']))
    pg.click('#moreBack')
    pg.wait_for_timeout(250)

    # 5) 라이트 테마 대비
    pg.click('#bn-more')
    pg.wait_for_timeout(250)
    pg.click('#moreBtn-status')
    pg.wait_for_timeout(300)
    pg.click('#themeBtn')
    pg.wait_for_timeout(350)
    if pg.evaluate("() => document.documentElement.getAttribute('data-theme')") != 'light':
        pg.click('#themeBtn')
        pg.wait_for_timeout(350)
    check(f'[{tag}] 라이트 전환', pg.evaluate("() => document.documentElement.getAttribute('data-theme')") == 'light')
    cr1 = contrast_of(pg, '#tsBanner')
    cr2 = contrast_of(pg, '#tsMeta')
    check(f'[{tag}] 라이트 배너 대비 ≥4.5:1', cr1 is not None and cr1 >= 4.5, cr1)
    check(f'[{tag}] 라이트 메타 대비 ≥4.5:1', cr2 is not None and cr2 >= 4.5, cr2)
    pg.click('#bn-today')
    pg.wait_for_timeout(250)
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['light']))
    pg.click('#bn-more')
    pg.wait_for_timeout(250)
    pg.click('#moreBtn-status')
    pg.wait_for_timeout(250)
    pg.click('#themeBtn')
    pg.wait_for_timeout(250)
    check(f'[{tag}] 다크 복귀', pg.evaluate("() => document.documentElement.getAttribute('data-theme')") == 'dark')

    # 6) [크게] — 가로 넘침·잘림 0, 띠 표시 유지
    pg.click('#bn-today')
    pg.wait_for_timeout(250)
    pg.click('#fontLarge')
    pg.wait_for_timeout(350)
    check(f'[{tag}] [크게] 띠 보임', (strip_info(pg) or {}).get('visible'))
    over = pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1')
    clip = pg.evaluate("""() => {
      const out = [];
      const root = document.getElementById('truthStrip');
      root.querySelectorAll('*').forEach(el => {
        const cs = getComputedStyle(el); if (cs.display === 'none') return;
        const r = el.getBoundingClientRect(); if (!r.width || !r.height) return;
        if (r.right > window.innerWidth + 0.5 || r.left < -0.5) out.push(el.className || el.tagName);
      });
      return out;
    }""")
    check(f'[{tag}] [크게] 오늘 띠 가로 넘침 0', over, pg.evaluate('() => [document.documentElement.scrollWidth, window.innerWidth]'))
    check(f'[{tag}] [크게] 띠 요소 화면 밖/잘림 0', len(clip) == 0, clip)
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['large']))
    pg.click('#bn-stocks')
    pg.wait_for_timeout(300)
    check(f'[{tag}] [크게] 종목 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    check(f'[{tag}] [크게] 종목에서도 띠 보임', (strip_info(pg) or {}).get('visible'))
    pg.click('#fontNormal')
    pg.wait_for_timeout(250)

    check(f'[{tag}] 마지막 콘솔·페이지 에러 0', not errors, errors[:3])
    ctx.close()
    httpd.shutdown()


def main():
    os.makedirs(DOWNLOADS, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        run_app(browser, '웹', DEPLOY, True, {
            'today': 'swing-1226-web-today.png', 'stocks': 'swing-1226-web-stocks.png',
            'holdings': 'swing-1226-web-holdings.png', 'more': 'swing-1226-web-more.png',
            'records': 'swing-1226-web-records.png', 'history': 'swing-1226-web-history.png',
            'light': 'swing-1226-web-today-light.png', 'large': 'swing-1226-web-today-large.png'})
        run_app(browser, '개인 미니앱', PERSONAL, False, {
            'today': 'swing-1226-personal-today.png', 'stocks': 'swing-1226-personal-stocks.png',
            'holdings': 'swing-1226-personal-holdings.png', 'more': 'swing-1226-personal-more.png',
            'records': 'swing-1226-personal-records.png', 'history': 'swing-1226-personal-history.png',
            'light': 'swing-1226-personal-today-light.png', 'large': 'swing-1226-personal-today-large.png'})
        run_app(browser, '공유 미니앱', SHARE, False, {
            'today': 'swing-1226-share-today.png', 'stocks': 'swing-1226-share-stocks.png',
            'holdings': 'swing-1226-share-holdings.png', 'more': 'swing-1226-share-more.png',
            'records': 'swing-1226-share-records.png', 'history': 'swing-1226-share-history.png',
            'light': 'swing-1226-share-today-light.png', 'large': 'swing-1226-share-today-large.png'}, share=True)
        browser.close()

    bad = [n for n, ok in RESULTS if not ok]
    print(f'\n===== {len(RESULTS) - len(bad)}/{len(RESULTS)} PASS =====')
    if bad:
        print('FAILED:')
        for n in bad:
            print('  -', n)
        sys.exit(1)


if __name__ == '__main__':
    main()
