#!/usr/bin/env python3
"""2026-12-25 스윙보드 12/24 정합성·UI 검증 (Playwright 390×844).

대상: 웹(tmp/stock-deploy) · 개인 미니앱(mini-apps/krx-swing) · 공유 미니앱(mini-apps/krx-swing-share)
기대값: downloads/krx-swing-quant-top5-2026-12-24.md 정본(§2·§3·§4)을 하드코딩해 data.json 과 독립 대조.
"""
import functools
import json
import os
import re
import sys
import threading
from datetime import datetime, timezone, timedelta

os.environ['LD_LIBRARY_PATH'] = ':'.join(filter(None, [
    '/workspace/.local/chromedeps/usr/lib/x86_64-linux-gnu',
    '/workspace/.libs/usr/lib/x86_64-linux-gnu',
    '/workspace/.chromium-libs/root/usr/lib/x86_64-linux-gnu',
    os.environ.get('LD_LIBRARY_PATH')]))
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

DEPLOY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(os.path.dirname(DEPLOY))
PERSONAL = os.path.join(WS, 'mini-apps/krx-swing')
SHARE = os.path.join(WS, 'mini-apps/krx-swing-share')
DOWNLOADS = os.path.join(WS, 'downloads')
CLOCK = '2026-12-25T10:45:00+09:00'

# ---- 정본 downloads/krx-swing-quant-top5-2026-12-24.md ----
A_1224 = [  # (순번, 종목, 코드, 종가, 등락%, 목표, 손절, 신규/유지)
    (1, '비에이치', '090460', 19900, 22.76, 21890, 18905, '신규'),
    (2, '현대글로비스', '086280', 235000, 1.51, 258500, 223250, '신규'),
    (3, 'LG씨엔에스', '064400', 104800, 7.05, 115280, 99560, '신규'),
    (4, '한국가스공사', '036460', 37600, 0.27, 41360, 35720, '유지'),
    (5, '기아', '000270', 111500, 1.46, 122650, 105925, '신규'),
]
B_1224 = [
    (1, '현대글로비스', '086280', 235000, 1.51, 258500, 218550, '유지'),
    (2, '현대모비스', '012330', 460500, 3.60, 506550, 428265, '신규'),
    (3, '현대차', '005380', 326500, 3.16, 359150, 303645, '신규'),
    (4, '하림지주', '003380', 12510, 1.38, 13761, 11634, '신규'),
    (5, '포스코DX', '022100', 24400, 2.95, 26840, 22692, '신규'),
]
# 직전 추천(12/23 → 12/24) 성적 — 정본 §2 (트랙, 종목, 코드, 12/23 확정종가, 12/24 확정종가, 수익률, 비용후, 판정)
S_1223 = [
    ('A', '한국가스공사', '036460', 37500, 37600, 0.27, -0.03, '진행중'),
    ('A', 'AP위성', '211270', 14060, 13950, -0.78, -1.08, '진행중'),
    ('A', '삼표시멘트', '038500', 7360, 7180, -2.45, -2.75, '진행중'),
    ('A', '동원산업', '006040', 40450, 40500, 0.12, -0.18, '진행중'),
    ('A', '고려아연', '010130', 1070000, 981000, -8.32, -8.62, '손절'),
    ('B', '현대글로비스', '086280', 231500, 235000, 1.51, 1.21, '진행중'),
    ('B', 'LG', '003550', 106600, 108100, 1.41, 1.11, '진행중'),
    ('B', 'DL이앤씨', '375500', 51400, 51200, -0.39, -0.69, '진행중'),
    ('B', '현대해상', '001450', 46100, 45150, -2.06, -2.36, '진행중'),
    ('B', 'HL만도', '204320', 45450, 46200, 1.65, 1.35, '진행중'),
]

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


def won(n):
    return f'{int(round(n)):,}원'


def pct(v):
    return ('+' if v > 0 else '') + f'{v:.2f}%'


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


def clipping(pg, root_id):
    return pg.evaluate("""(id) => {
      const out = [];
      const root = document.getElementById(id);
      if (!root) return ['missing ' + id];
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


def clipping_outside_scroll(pg, root_id):
    """가로 스크롤 컨테이너(.tbl-wrap) 안쪽은 제외하고, 화면 밖으로 넘는 요소만 찾는다."""
    return pg.evaluate("""(id) => {
      const out = [];
      const root = document.getElementById(id);
      if (!root) return ['missing ' + id];
      function inScroll(el) {
        let n = el.parentElement;
        while (n && n !== document.body) {
          const cs = getComputedStyle(n);
          if (cs.overflowX === 'auto' || cs.overflowX === 'scroll') return true;
          n = n.parentElement;
        }
        return false;
      }
      root.querySelectorAll('*').forEach(el => {
        const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden') return;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        if (inScroll(el)) return;
        if (r.right > window.innerWidth + 0.5 || r.left < -0.5) out.push('R ' + (el.className || el.tagName));
      });
      return out;
    }""", root_id)


def row_overlap(pg, sel):
    return pg.evaluate("""(sel) => {
      const rows = Array.from(document.querySelectorAll(sel));
      const bad = [];
      for (let i = 0; i + 1 < rows.length; i++) {
        const a = rows[i].getBoundingClientRect(), b = rows[i + 1].getBoundingClientRect();
        if (a.bottom > b.top + 0.5) bad.push(i);
      }
      return bad;
    }""", sel)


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


def run_app(browser, tag, d, pin, shots, share=False):
    httpd, url = serve(d)
    errors = []
    ctx, pg = open_page(browser, url, pin, errors)

    check(f'[{tag}] 콘솔·페이지 에러 0', not errors, errors[:3])
    check(f'[{tag}] 스냅샷 경고 없음', pg.evaluate("() => { const b = document.getElementById('snapWarn'); return !b || b.hidden; }"))
    check(f'[{tag}] 가로 넘침 없음(첫 화면)', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    if share:
        check(f'[{tag}] 제목·헤더 = 스윙 보드 (공유용)', pg.title().startswith('스윙 보드 (공유용)') and txt(pg, '#appTitle') == '스윙 보드 (공유용)')

    # ---------- 오늘 탭
    check(f'[{tag}] 오늘 결론 = 오늘 새로 볼 종목은 없어요', '오늘 새로 볼 종목은 없어요' in txt(pg, '#todayVerdict'))
    check(f'[{tag}] 가격 날짜 = 12/24(목) 종가 (확인됨)', txt(pg, '#todayPriceDate') == '12/24(목) 종가 (확인됨)', txt(pg, '#todayPriceDate'))
    check(f'[{tag}] 다음 확인 = 12/28(월) 08:52', txt(pg, '#todayNext') == '12/28(월) 08:52', txt(pg, '#todayNext'))
    check(f'[{tag}] 오늘 링크 = 검증용 추천 목록 10종목 보기 ›', txt(pg, '#todayStocksLink') == '검증용 추천 목록 10종목 보기 ›', txt(pg, '#todayStocksLink'))

    # ---------- 종목 탭
    pg.click('#todayStocksLink')
    pg.wait_for_timeout(300)
    check(f'[{tag}] 오늘 링크 → 종목 탭', pg.evaluate("() => document.getElementById('view-stocks').classList.contains('on')"))
    check(f'[{tag}] 종목 제목 = 2026-12-24(목) 기준 · 검증용 추천 목록',
          txt(pg, '#stocksTitle') == '2026-12-24(목) 기준 · 검증용 추천 목록', txt(pg, '#stocksTitle'))
    check(f'[{tag}] 안내 한 줄', '사라는 뜻이 아니에요' in txt(pg, '#stocksIntro'), txt(pg, '#stocksIntro'))
    check(f'[{tag}] Track A 제목', txt(pg, '#groupA .group-title').startswith('Track A TOP 5') and '비교 관찰군' in txt(pg, '#groupA .group-title') and '손절 -5%' in txt(pg, '#groupA .group-title'), txt(pg, '#groupA .group-title'))
    check(f'[{tag}] Track B 제목', txt(pg, '#groupB .group-title').startswith('Track B TOP 5') and '관찰 트랙' in txt(pg, '#groupB .group-title') and '손절 -7%' in txt(pg, '#groupB .group-title'), txt(pg, '#groupB .group-title'))
    check(f'[{tag}] 그룹 헤더 다음 확인 = 12/28(월) 08:52', all(txt(pg, f'#{g} .group-next') == '다음 확인 12/28(월) 08:52' for g in ('groupA', 'groupB')),
          [txt(pg, f'#{g} .group-next') for g in ('groupA', 'groupB')])
    check(f'[{tag}] 매수 금지 고지(하단)', '매수 금지' in txt(pg, '#stocksFoot') and '검증' in txt(pg, '#stocksFoot'), txt(pg, '#stocksFoot'))

    for lst, exp, trk in (('stockListA', A_1224, 'A'), ('stockListB', B_1224, 'B')):
        loc = f'#{lst} .stock-item'
        n = pg.locator(loc).count()
        check(f'[{tag}] Track {trk} 5종목', n == 5, n)
        for i, (rank, name, code, close, chg, target, stop, chg_lbl) in enumerate(exp):
            row = pg.locator(loc).nth(i)
            rt = ' '.join(row.inner_text().split())
            ok = (rt.startswith(f'{rank} {name} {chg_lbl} ') and f'기준가 {close:,}원 {pct(chg)}' in rt
                  and '다음 거래일 12/28(월) 확인' in rt)
            check(f'[{tag}] Track {trk} #{rank} {name} — 신규/유지·기준가·다음 확인', ok, rt)
            dc = row.get_attribute('data-change')
            check(f'[{tag}] Track {trk} #{rank} data-change={chg_lbl}', (dc == 'keep') == (chg_lbl == '유지'), dc)
            check(f'[{tag}] Track {trk} #{rank} data-code', row.get_attribute('data-code') == code, row.get_attribute('data-code'))

    # 접힘 상태
    check(f'[{tag}] 종목 기본 접힘(펼침 0)', pg.locator('#view-stocks .stock-body:visible').count() == 0)
    check(f'[{tag}] 종목 가로 넘침·잘림 0', len(clipping(pg, 'view-stocks')) == 0, clipping(pg, 'view-stocks')[:4])
    check(f'[{tag}] 종목 행 겹침 0', len(row_overlap(pg, '#view-stocks .stock-item')) == 0, row_overlap(pg, '#view-stocks .stock-item'))
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['stocks']))

    # A #1 펼침
    pg.click('#stockListA .stock-row >> nth=0')
    pg.wait_for_timeout(200)
    b0 = txt(pg, '#stockBodyA0')
    check(f'[{tag}] A#1 펼침 — 기준가/목표/손절', all(x in b0 for x in ('기준가 (12/24(목) 종가)', '19,900원', '+22.76%', '목표 (+10%)', '21,890원', '손절 (-5%)', '18,905원')), b0)
    check(f'[{tag}] A#1 펼침 — 다음 거래일·시초가 규칙', '다음 거래일 (12/28(월))' in b0 and '08:52 시초가 확인' in b0 and '20,895원(+5%) 이상이면 건너뛰어요' in b0, b0)
    check(f'[{tag}] A#1 펼침 — 기준일 12/24(목) 종가 기준', '12/24(목) 종가 기준' in b0, b0)
    check(f'[{tag}] A#1 펼침 — Track B 전용 문구(출렁임 커서 제외) 없음', '출렁임 커서 제외' not in b0 and 'ATR' not in b0, b0)
    check(f'[{tag}] A#1 펼침 — 가격 행 5줄(기준가·목표·손절·다음거래일·시초가규칙)', pg.locator('#stockBodyA0 .stock-kv').count() == 5, pg.locator('#stockBodyA0 .stock-kv').count())
    if shots.get('stocks_open'):
        pg.screenshot(path=os.path.join(DOWNLOADS, shots['stocks_open']))
    else:
        pg.screenshot(path=os.path.join(DOWNLOADS, shots['stocks'].replace('.png', '-open.png')))
    # B #5 펼침 → A 닫힘
    pg.click('#stockListB .stock-row >> nth=4')
    pg.wait_for_timeout(200)
    check(f'[{tag}] 단일 열림 — B#5 펼치면 A#1 닫힘', pg.locator('#stockBodyA0').is_hidden() and pg.locator('#stockBodyB4').is_visible())
    b4 = txt(pg, '#stockBodyB4')
    check(f'[{tag}] B#5(포스코DX) 펼침 — 손절 -7%·목표·시초가 규칙', all(x in b4 for x in ('손절 (-7%)', '22,692원', '목표 (+10%)', '26,840원', '24,888원(+2%) 이상이면 건너뛰어요')), b4)
    check(f'[{tag}] 펼친 상태 가로 넘침 0', len(clipping(pg, 'view-stocks')) == 0, clipping(pg, 'view-stocks')[:4])

    # ---------- 자세히 → 성적표
    pg.click('#bn-more')
    pg.wait_for_timeout(250)
    check(f'[{tag}] 자세히 메뉴 비교 이름 = Track A·B 상세 카드', txt(pg, '#moreName-compare') == 'Track A·B 상세 카드', txt(pg, '#moreName-compare'))
    pg.click('#moreBtn-history')
    pg.wait_for_timeout(500)
    check(f'[{tag}] 성적표 제목 = 직전 추천(12/23(수) → 12/24(목)) 성적',
          txt(pg, '#histTitle') == '📅 직전 추천(12/23(수) → 12/24(목)) 성적', txt(pg, '#histTitle'))
    check(f'[{tag}] 성적표 기본 선택 = 2026-12-23', pg.input_value('#histDate') == '2026-12-23', pg.input_value('#histDate'))
    check(f'[{tag}] 성적표 역할 안내(종목 탭 안내)', '종목' in txt(pg, '#histRole') and '12/23(수) 추천 → 12/24(목) 성적' in txt(pg, '#histRole'), txt(pg, '#histRole'))
    check(f'[{tag}] 성적표 표 제목 = 12/23 추천 → 12/24 확정종가 기준 성적',
          txt(pg, '#histSecTitle') == '12/23(수) 추천 종목 → 12/24(목) 확정종가 기준 성적', txt(pg, '#histSecTitle'))
    kpi = txt(pg, '#historyBox .kpis')
    check(f'[{tag}] KPI — A 평균 -2.23% / 비용후 -2.53%', '-2.23%' in kpi and '-2.53%' in kpi, kpi)
    check(f'[{tag}] KPI — B 평균 +0.42% / 비용후 +0.12%', '+0.42%' in kpi and '+0.12%' in kpi, kpi)
    check(f'[{tag}] KPI — 목표 도달 0/5', kpi.count('0/5 목표 도달') == 2, kpi)
    rows = pg.locator('#historyBox .hist-tbl tbody tr')
    check(f'[{tag}] 성적표 행 10개', rows.count() == 10, rows.count())
    for i, (tk, name, code, base, cur, ret, net, verdict) in enumerate(S_1223):
        rt = ' '.join(rows.nth(i).inner_text().split())
        rt_norm = re.sub(r'\s+', ' ', rt)
        ok = (name in rt and code in rt and f'{base:,}' in rt and f'{cur:,}' in rt and pct(ret) in rt
              and f'비용후 {pct(net)}' in rt and '12/24 확정종가' in rt and verdict in rt)
        check(f'[{tag}] 성적표 {tk} {name} — 기준가·확정종가·수익률·판정', ok, rt)
    check(f'[{tag}] 성적표 배너', '[매수 금지 · 파이프라인 검증 전용]' in txt(pg, '#historyBox'))
    sens = txt(pg, '#sensCard')
    check(f'[{tag}] 민감도 — 12/23 → 12/24 확정종가', '2026-12-23 확정종가 → 2026-12-24 확정종가' in sens and '12/23(수) 15:30' in sens and '12/24(목) 15:30' in sens, sens[:300])
    check(f'[{tag}] 민감도 — 평균 -2.23% / +0.42%', '-2.23%' in sens and '+0.42%' in sens, sens[:300])
    check(f'[{tag}] 12/23 선택 — 정규장 15:30 기준 배지', '정규장 15:30 분봉 기준' in txt(pg, '#histBasisPill') and '검증 전용 개편' in txt(pg, '#histEpochPill'), txt(pg, '#histBasisPill'))
    sc = txt(pg, '#scorecardCard')
    check(f'[{tag}] 성적표 — 실전 누적 정규장·오염 구간 분리', '실전 누적 · 정규장 15:30 분봉 기준' in sc and '실전 누적 · 시간외 포함 일봉 기준' in sc, sc[:200])
    check(f'[{tag}] 성적표 — 2년 쿠테스트 시간외 포함 일봉 고지', '⚠ 시간외 포함 일봉 기준' in sc and '정규장 15:30 확정 종가가 아닙니다' in sc, sc[:200])
    check(f'[{tag}] 성적표 가로 넘침·잘림 0', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1') and len(clipping_outside_scroll(pg, 'mpanel-history')) == 0, clipping_outside_scroll(pg, 'mpanel-history')[:3])
    pg.screenshot(path=os.path.join(DOWNLOADS, shots['history']))

    # 12/24 선택 → 평가 전
    pg.select_option('#histDate', '2026-12-24')
    pg.wait_for_timeout(350)
    check(f'[{tag}] 12/24 선택 — 제목 12/24(목) 추천 · 평가 전', txt(pg, '#histTitle') == '📅 12/24(목) 추천 · 평가 전', txt(pg, '#histTitle'))
    kpi24 = txt(pg, '#historyBox .kpis')
    check(f'[{tag}] 12/24 선택 — KPI 아직 평가 전', kpi24.count('아직 평가 전') == 2 and '0.00%' not in kpi24, kpi24)
    r0 = ' '.join(pg.locator('#historyBox .hist-tbl tbody tr').nth(0).inner_text().split())
    check(f'[{tag}] 12/24 선택 — 행0 평가 전·0.00% 없음·비용후 없음', '평가 전' in r0 and '0.00%' not in r0 and '비용후' not in r0 and '비에이치' in r0, r0)
    check(f'[{tag}] 12/24 선택 — 역할 안내에 직전 12/23 안내', '12/23(수)' in txt(pg, '#histRole'), txt(pg, '#histRole'))
    opt24 = pg.eval_on_selector('#histDate', "el => el.options[el.selectedIndex].textContent")
    check(f'[{tag}] 드롭다운 12/24 표시 = 평가 전', '평가 전' in opt24, opt24)

    # 12/22 선택 → 민감도 평가일 12/23 (12/24 아님)
    pg.select_option('#histDate', '2026-12-22')
    pg.wait_for_timeout(350)
    sens22 = txt(pg, '#sensCard')
    check(f'[{tag}] 12/22 선택 — 제목 12/22 → 12/23 성적', txt(pg, '#histTitle') == '📅 추천(12/22(화) → 12/23(수)) 성적', txt(pg, '#histTitle'))
    check(f'[{tag}] 12/22 선택 — 오염 구간 배지·경고', '시간외 포함 일봉 기준' in txt(pg, '#histBasisPill') and '오염 구간' in txt(pg, '#histBasisWarn') and '구 규칙' not in txt(pg, '#histEpochPill'), txt(pg, '#histBasisPill'))
    check(f'[{tag}] 12/22 민감도 평가일 = 12/23 (시간외 일봉 기준 고지)',
          '2026-12-22 시간외 포함 일봉 종가 → 2026-12-23 시간외 포함 일봉 종가' in sens22 and '정규장 확정 종가 아님' in sens22 and '평가 시각 12/23(수) 15:30' in sens22 and '2026-12-24 확정종가' not in sens22, sens22[:300])

    # 라이트 모드 대비
    pg.select_option('#histDate', '2026-12-23')
    pg.wait_for_timeout(250)
    pg.click('#moreBack')
    pg.wait_for_timeout(300)
    pg.click('#moreBtn-status') if pg.locator('#themeBtn').count() and not pg.is_visible('#themeBtn') else None
    if not pg.is_visible('#themeBtn'):
        pg.click('#moreBtn-status')
        pg.wait_for_timeout(300)
    pg.click('#themeBtn')
    pg.wait_for_timeout(300)
    if pg.evaluate("() => document.documentElement.getAttribute('data-theme')") != 'light':
        pg.click('#themeBtn')
        pg.wait_for_timeout(300)
    check(f'[{tag}] 라이트 전환', pg.evaluate("() => document.documentElement.getAttribute('data-theme')") == 'light')
    pg.click('#bn-stocks')
    pg.wait_for_timeout(300)
    for sel, nm in (('#stockListA .stock-badge.is-new', '신규 배지'), ('#stockListA .stock-badge.is-keep', '유지 배지'),
                    ('#stockListA .stock-status', '상태 한마디'), ('#stockListA .stock-price b', '기준가 값'),
                    ('#stockListA .stock-price em', '등락률'), ('#stockListA .stock-next', '다음 거래일'),
                    ('#groupA .group-next', '그룹 다음 확인'), ('#view-stocks .stocks-foot', '하단 고지')):
        cr = contrast_of(pg, sel)
        check(f'[{tag}] 라이트 {nm} 대비 ≥4.5:1', cr is not None and cr >= 4.5, cr)
    pg.click('#stockListA .stock-row >> nth=0')
    pg.wait_for_timeout(200)
    cr = contrast_of(pg, '#stockBodyA0 .stock-k')
    check(f'[{tag}] 라이트 펼침 라벨 대비 ≥4.5:1', cr is not None and cr >= 4.5, cr)
    pg.click('#bn-more')
    pg.wait_for_timeout(250)
    pg.click('#moreBtn-history')
    pg.wait_for_timeout(400)
    cr = contrast_of(pg, '#histRole')
    check(f'[{tag}] 라이트 성적표 안내 대비 ≥4.5:1', cr is not None and cr >= 4.5, cr)
    pg.click('#moreBack')
    pg.wait_for_timeout(300)
    pg.click('#moreBtn-status')
    pg.wait_for_timeout(300)
    pg.click('#themeBtn')
    pg.wait_for_timeout(250)

    # 큰 글씨
    pg.click('#bn-today')
    pg.wait_for_timeout(250)
    pg.click('#fontLarge')
    pg.wait_for_timeout(300)
    pg.click('#bn-stocks')
    pg.wait_for_timeout(300)
    check(f'[{tag}] [크게] 종목 가로 넘침 없음', pg.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth + 1'))
    check(f'[{tag}] [크게] 종목 잘림 0', len(clipping(pg, 'view-stocks')) == 0, clipping(pg, 'view-stocks')[:3])
    check(f'[{tag}] [크게] 종목 행 겹침 0', len(row_overlap(pg, '#view-stocks .stock-item')) == 0, row_overlap(pg, '#view-stocks .stock-item'))
    if shots.get('large'):
        pg.screenshot(path=os.path.join(DOWNLOADS, shots['large']))
    else:
        pg.screenshot(path=os.path.join(DOWNLOADS, shots['stocks'].replace('.png', '-large.png')))
    pg.click('#fontNormal')
    pg.wait_for_timeout(250)

    # 공유 체험판 안내
    if share:
        pg.click('#bn-holdings')
        pg.wait_for_timeout(250)
        check(f'[{tag}] 내 보유 공유 안내 1줄', '공유 체험판' in txt(pg, '#shareNotice') and '개인 보유 내역' in txt(pg, '#shareNotice'), txt(pg, '#shareNotice'))
        check(f'[{tag}] 저장값 krx-holdings-v1 없음', pg.evaluate("() => localStorage.getItem('krx-holdings-v1') === null"))
    else:
        # 개인 보유 탭은 기존 저장값 없이도 오류 없음
        pg.click('#bn-holdings')
        pg.wait_for_timeout(200)

    check(f'[{tag}] 마지막 콘솔·페이지 에러 0', not errors, errors[:3])
    ctx.close()
    httpd.shutdown()


def main():
    # 1) 데이터 자체 대조 (정본 vs data.json / 공유 data.js)
    dj = json.load(open(os.path.join(DEPLOY, 'data.json'), encoding='utf-8'))
    check('data.json 기준일 = 2026-12-24', dj['meta']['baseDate'] == '2026-12-24', dj['meta']['baseDate'])
    check('data.json Track B 상태 라벨 = 12/24 (12/21 잔재 없음)', dj['tracks']['B']['statusLabel'].startswith('12/24') and dj['tracks']['B']['baseStatusLabel'].startswith('12/24'), dj['tracks']['B']['statusLabel'])
    check('data.js·manifest·summary snapshot_id 일치', dj['snapshot_id'] == dj['manifest']['snapshot_id'] == dj['summary']['dataVersion'], (dj['snapshot_id'], dj['manifest']['snapshot_id'], dj['summary']['dataVersion']))
    mj = json.load(open(os.path.join(DEPLOY, 'manifest.json'), encoding='utf-8'))
    check('manifest.json snapshot_id 일치', mj['snapshot_id'] == dj['snapshot_id'] and mj['run_id'] == dj['run_id'])
    for tr, exp in (('A', A_1224), ('B', B_1224)):
        pk = dj['tracks'][tr]['picks']
        ok = len(pk) == 5 and all(pk[i]['name'] == e[1] and pk[i]['code'] == e[2] and pk[i]['close'] == e[3]
                                  and abs(pk[i]['change'] - e[4]) < 1e-9 and pk[i]['target'] == e[5] for i, e in enumerate(exp))
        check(f'data.json Track {tr} picks = 정본 §{"3" if tr == "A" else "4"}', ok)
        h = [x for x in dj['history'] if x['date'] == '2026-12-24'][0]
        check(f'history 12/24 Track {tr} picks = 현재 picks', [(p['code'], p['close']) for p in h['tracks'][tr]['picks']] == [(p['code'], p['close']) for p in pk])
    h23 = [x for x in dj['history'] if x['date'] == '2026-12-23'][0]
    for tr in ('A', 'B'):
        rets = {r['code']: (r['ret'], r['close']) for r in h23['sensitivity']['tracks'][tr]['returns']}
        exp = {e[2]: (e[5], e[4]) for e in S_1223 if e[0] == tr}
        check(f'history 12/23 Track {tr} 민감도 수익률·확정종가 = 정본 §2', rets == exp, (rets, exp))
        check(f'history 12/23 Track {tr} review 평균 = 정본', h23['review'][tr]['avgRet'] == (-2.23 if tr == 'A' else 0.42), h23['review'][tr]['avgRet'])
    check('history 12/22 evalDate = 2026-12-23', [x.get('evalDate') for x in dj['history'] if x['date'] == '2026-12-22'] == ['2026-12-23'])
    check('history 12/22 sensitivity evalDate = 2026-12-23', [x['sensitivity']['evalDate'] for x in dj['history'] if x['date'] == '2026-12-22'] == ['2026-12-23'])
    # 공유 data.js: 049630 없음
    ss = open(os.path.join(SHARE, 'data.js'), encoding='utf-8').read()
    m = re.search(r'window\.KRX_DATA\s*=\s*', ss)
    sd = json.loads(ss[m.end():].strip().rstrip(';'))
    check('공유 data.js — quotes[049630] 제거', '049630' not in sd.get('quotes', {}) and '049630' not in ss)
    check('공유 data.js — 12/24 기준·Track B 라벨', sd['meta']['baseDate'] == '2026-12-24' and sd['tracks']['B']['statusLabel'].startswith('12/24'))
    check('공유 data.js — 최신 snapshot', sd['snapshot_id'] == dj['snapshot_id'])

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        run_app(browser, '웹', DEPLOY, True, {
            'stocks': 'swing-1225-stocks.png',
            'stocks_open': 'swing-1225-stocks-open.png',
            'history': 'swing-1225-history.png',
            'large': 'swing-1225-stocks-large.png'})
        run_app(browser, '개인 미니앱', PERSONAL, False, {
            'stocks': 'swing-1225-miniapp-stocks.png',
            'history': 'swing-1225-miniapp-history.png'})
        run_app(browser, '공유 미니앱', SHARE, False, {
            'stocks': 'swing-1225-share-stocks.png',
            'history': 'swing-1225-share-history.png'}, share=True)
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
