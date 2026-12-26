#!/usr/bin/env python3
"""2026-12-26 스윙방 #150 ①④ UI 라벨 브라우저 검증 (웹 · 개인 · 공유 미니앱).

확인:
  · 오늘 탭 리스크 규칙 띠: `실전 발동 0회 = 미검증` 라벨(#riskLiveLabel)
  · 자세히 → 검사 기준: 규칙 상태 기계 카드의 `실전 발동 0회 = 미검증` 배지(#haltLiveBadge) + 실전 발동 횟수 0회
  · 자세히 → 성적표: 표본 크기 표(#sampleBasisTable) — 독립 거래일 수 1일 / 거래 건수 10건 (정규장),
    8일 / 79건 (시간외), 최대 동시보유 확인 불가, `평균 노출 일치 비교` 라벨
  · 390px · [크게] 가로 넘침 0 · 콘솔/페이지 에러 0

실행: python3 tmp/stock-deploy/tests/verify_1226_g150_labels.py
"""
import functools
import os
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
CLOCK = '2026-12-26T17:20:00+09:00'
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


def run_app(browser, tag, d, pin):
    httpd, url = serve(d)
    errors = []
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                              user_agent='Mozilla/5.0 (Linux; Android 13) Mobile')
    pg = ctx.new_page()
    pg.on('console', lambda m: errors.append(('console', m.text)) if m.type == 'error' else None)
    pg.on('pageerror', lambda e: errors.append(('pageerror', str(e))))
    if pin:
        pg.add_init_script("try { sessionStorage.setItem('krx-auth-v1', '1'); } catch (e) {}")
    pg.clock.install(time=CLOCK)
    pg.goto(url, wait_until='domcontentloaded')
    pg.wait_for_selector('#app.on', timeout=8000)
    pg.wait_for_timeout(400)

    # 오늘 탭 — 리스크 규칙 띠 라벨
    check(f'[{tag}] 오늘: 리스크 띠 실전 발동 라벨 = 실전 발동 0회 = 미검증',
          txt(pg, '#riskLiveLabel') == '실전 발동 0회 = 미검증', txt(pg, '#riskLiveLabel'))
    check(f'[{tag}] 오늘: 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))

    # 자세히 → 성적표 — 표본 크기 표
    pg.click('#bn-more'); pg.wait_for_timeout(300)
    pg.click('#moreBtn-history'); pg.wait_for_timeout(600)
    sb = txt(pg, '#sampleBasisBox')
    check(f'[{tag}] 성적표: 표본 크기 박스 보임', '독립 거래일 수' in sb and '거래 건수' in sb and '최대 동시보유' in sb, sb[:200])
    rows = pg.locator('#sampleBasisTable tbody tr')
    check(f'[{tag}] 성적표: 표본 표 3행', rows.count() == 3, rows.count())
    r0 = txt(pg, '#sampleBasisTable tbody tr:nth-child(1)')
    r1 = txt(pg, '#sampleBasisTable tbody tr:nth-child(2)')
    r2 = txt(pg, '#sampleBasisTable tbody tr:nth-child(3)')
    check(f'[{tag}] 성적표: 정규장 독립 거래일 1일 · 거래 건수 10건 · 최대 동시보유 확인 불가',
          '1일' in r0 and '10건' in r0 and '확인 불가' in r0, r0)
    check(f'[{tag}] 성적표: 시간외(오염) 독립 거래일 8일 · 거래 건수 79건 · 최대 동시보유 확인 불가',
          '8일' in r1 and '79건' in r1 and '확인 불가' in r1, r1)
    check(f'[{tag}] 성적표: 2년 백테스트 거래 건수 A 17,798건 · B 1,348건 · 독립 거래일 확인 불가',
          '17,798' in r2 and '1,348' in r2 and '확인 불가' in r2, r2)
    check(f'[{tag}] 성적표: 평균 노출 일치 비교 라벨', '평균 노출 일치 비교' in txt(pg, '#exposureMatchLabel'), txt(pg, '#exposureMatchLabel')[:120])
    check(f'[{tag}] 성적표: 기존 성적 수치 유지(정규장 누적·-2.23%·+0.42%)',
          '-2.23%' in txt(pg, '#historyBox') and '+0.42%' in txt(pg, '#historyBox'))
    check(f'[{tag}] 성적표: 가로 넘침 없음(390px)', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.click('#moreBack'); pg.wait_for_timeout(250)

    # 자세히 → 검사 기준 — 규칙 상태 기계 카드
    pg.click('#bn-more'); pg.wait_for_timeout(250)
    pg.click('#moreBtn-criteria'); pg.wait_for_timeout(500)
    check(f'[{tag}] 검사 기준: haltLiveBadge = 실전 발동 0회 = 미검증',
          txt(pg, '#haltLiveBadge') == '실전 발동 0회 = 미검증', txt(pg, '#haltLiveBadge'))
    rc = txt(pg, '#riskStateCard')
    check(f'[{tag}] 검사 기준: 안전장치 실전 발동 횟수 0회 (1단계 0 · 2단계 0)',
          '안전장치 실전 발동 횟수' in rc and '0회' in rc and '1단계(-10%) 0회' in rc and '2단계(-18%) 0회' in rc, rc[:200])
    check(f'[{tag}] 검사 기준: 가로 넘침 없음(390px)', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.click('#moreBack'); pg.wait_for_timeout(200)

    # [크게] 가로 넘침·잘림 0
    pg.click('#bn-today'); pg.wait_for_timeout(200)
    pg.click('#fontLarge'); pg.wait_for_timeout(350)
    check(f'[{tag}] [크게] 오늘 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.click('#bn-more'); pg.wait_for_timeout(250)
    pg.click('#moreBtn-history'); pg.wait_for_timeout(500)
    check(f'[{tag}] [크게] 성적표 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    pg.click('#moreBack'); pg.wait_for_timeout(200)
    pg.click('#fontNormal'); pg.wait_for_timeout(200)

    check(f'[{tag}] 콘솔·페이지 에러 0', not errors, errors[:3])
    ctx.close()
    httpd.shutdown()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        run_app(browser, '웹', DEPLOY, True)
        run_app(browser, '개인 미니앱', PERSONAL, False)
        run_app(browser, '공유 미니앱', SHARE, False)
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
