#!/usr/bin/env python3
"""배포본(tmp/stock-deploy) → 스윙 보드 미니앱 미러(mini-apps/krx-swing) 동기화.

미니앱은 Pickle 앱 안에서 열리는 변형이라 배포본과 다른 점만 유지한다.
  · PIN 잠금 화면·버튼 없음 (Pickle 앱 세션 안에서 실행)
  · <html data-wide> · <title>스윙 보드</title> · 자산 ?v= 캐시버스팅 없음
  · 저장된 테마가 없으면 폰(앱)의 밝은/어두운 모드를 따른다
  · document.title 을 동적으로 바꾸지 않는다(앱 탭 이름 = 스윙 보드)
  · [보안 · 잠금] 안내 행은 미니앱 문구로
  · 「연구 현황 · SHADOW-001 v3」 패널(#mpanel-research · MORE_PANELS "research")은 웹 원본
    index.html · app.js 에 정식 포함돼 있으며, 이 스크립트가 그대로 파생한다(재빌드 시 패널 소실 방지 가드 포함).
나머지 app.js · index.html · style.css 는 배포본과 같은 내용을 쓴다.
"""
import hashlib
import os
import re

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
DST = os.path.join(WS, "mini-apps", "krx-swing")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _write(p, text):
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def _cut(text, start_marker, end_marker, replacement):
    i = text.find(start_marker)
    j = text.find(end_marker, i + len(start_marker)) if i >= 0 else -1
    if i < 0 or j < 0:
        raise SystemExit(f"marker not found: {start_marker[:60]!r}")
    return text[:i] + replacement + text[j:]


def build_app_js(src):
    t = src
    # 1) PIN 상수 제거
    old_pin = (
        "  // 입장 번호(PIN) 4자리. 사용자 지정 번호로 설정됨.\n"
        "  // 아래 해시는 SHA-256 해시입니다. 평문은 소스에 두지 않습니다.\n"
        "  //   PIN 을 바꾸는 방법: 새 PIN 4자리를 SHA-256 으로 해시해 아래 문자열을 교체.\n"
        "  //   예) python3 -c \"import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest())\" 1234\n"
        "  var PIN_SHA256 = \""
    )
    i = t.find(old_pin)
    if i < 0:
        raise SystemExit("PIN 상수 블록을 찾지 못했습니다")
    j = t.find("  var THEME_KEY = ", i)
    if j < 0:
        raise SystemExit("THEME_KEY 시작을 찾지 못했습니다")
    t = t[:i] + "  // 미니앱은 PIN 잠금 없이 바로 열립니다(Pickle 앱 세션 안에서 실행).\n" + t[j:]
    # 2) SHA-256 섹션 제거
    t = _cut(t, "  /* ------------------------------------------------------------------ *\n   * 2. SHA-256",
             "  /* ------------------------------------------------------------------ *\n   * 3. 포맷 도우미", "")
    # 3) 잠금 화면 섹션 → 바로 열리는 showApp
    t = _cut(t, "  /* ------------------------------------------------------------------ *\n   * 4. 잠금 화면",
             "  /* ------------------------------------------------------------------ *\n   * 5. 테마 · 탭",
             "  /* ------------------------------------------------------------------ *\n"
             "   * 4. 미니앱은 PIN 잠금 없이 바로 엽니다 (Pickle 앱 안에서 실행)\n"
             "   * ------------------------------------------------------------------ */\n"
             "  function showApp() {\n"
             "    var app = $(\"#app\");\n"
             "    if (app) app.classList.add(\"on\");\n"
             "    renderAll();\n"
             "    selectView(currentView(), false);\n"
             "    selectTab(currentTab(), false);\n"
             "  }\n\n")
    # 4) 테마: 저장된 선택이 없으면 폰(앱) 모드 따른다
    old_theme = ("  function initTheme() {\n"
                 "    var t = \"dark\";\n"
                 "    try { t = localStorage.getItem(THEME_KEY) || \"dark\"; } catch (e) {}\n"
                 "    if (t !== \"light\" && t !== \"dark\") t = \"dark\";\n"
                 "    applyTheme(t);\n")
    new_theme = ("  function initTheme() {\n"
                 "    var t = \"\";\n"
                 "    try { t = localStorage.getItem(THEME_KEY) || \"\"; } catch (e) {}\n"
                 "    /* 저장된 선택이 없으면 폰(앱)의 밝은/어두운 모드를 따른다 */\n"
                 "    if (t !== \"light\" && t !== \"dark\") {\n"
                 "      try {\n"
                 "        t = window.matchMedia && window.matchMedia(\"(prefers-color-scheme: light)\").matches ? \"light\" : \"dark\";\n"
                 "      } catch (e) { t = \"dark\"; }\n"
                 "    }\n"
                 "    if (t !== \"light\" && t !== \"dark\") t = \"dark\";\n"
                 "    applyTheme(t);\n")
    if old_theme not in t:
        raise SystemExit("initTheme block not found")
    t = t.replace(old_theme, new_theme, 1)
    # 5) boot: bindLock 제거 + 인증 분기 → 바로 showApp
    old_boot_head = "  function boot() {\n    bindLock();\n"
    if old_boot_head not in t:
        raise SystemExit("boot bindLock not found")
    t = t.replace(old_boot_head, "  function boot() {\n", 1)
    old_auth = ("    var authed = false;\n"
                "    try { authed = sessionStorage.getItem(AUTH_KEY) === \"1\"; } catch (e) { authed = false; }\n"
                "    if (authed) showApp();\n"
                "    else {\n"
                "      setMsg(\"4자리 입장 번호를 입력하세요\", false);\n"
                "      paintDots();\n"
                "      try { $('.keypad button[data-key=\"1\"]').focus({ preventScroll: true }); } catch (e) {}\n"
                "    }\n"
                "    fetchManifestCheck();\n")
    if old_auth not in t:
        raise SystemExit("boot auth block not found")
    t = t.replace(old_auth, "    showApp();\n    fetchManifestCheck();\n", 1)
    # 6) 미니앱은 탭 이름을 <title>"스윙 보드"로 유지한다(동적 document.title 변경 안 함)
    dt = '    document.title = (m.title || "KRX 스윙 퀀트") + " · " + (m.baseDateLabel || "");\n'
    if dt not in t:
        raise SystemExit("document.title line not found")
    t = t.replace(dt, "", 1)
    # 7) '이 대시보드의 데이터' 표의 잠금 안내 문구를 미니앱용으로
    old_lock_row = ('\'<tr><th class="nw" style="color:var(--dim);font-weight:600">보안 · 잠금</th>'
                    '<td class="tiny">4자리 PIN은 단순 UI 가림막(편의)일 뿐 실제 보안이 아닙니다 — 실제 보안이 필요하면 호스팅단 인증(예: Access·비밀번호)이 필요합니다. PIN 변경은 app.js 상단 PIN_SHA256 상수 교체 · 계좌·주문 기능 없음</td></tr>\' +')
    new_lock_row = ('\'<tr><th class="nw" style="color:var(--dim);font-weight:600">보안 · 잠금</th>'
                    '<td class="tiny">미니앱은 Pickle 앱 세션 안에서 열려 PIN 잠금 없이 바로 열립니다. (프론트엔드 PIN은 단순 UI 가림막이며 실제 보안은 호스팅단 인증이 필요합니다.) · 계좌·주문 기능 없음</td></tr>\' +')
    if old_lock_row not in t:
        raise SystemExit("잠금 안내 행을 찾지 못했습니다")
    t = t.replace(old_lock_row, new_lock_row, 1)
    for bad in ("PIN_SHA256", "AUTH_KEY", "sha256Hex", "paintDots", "bindLock", "lockApp", "tryUnlock", "pressKey(", "resetPin("):
        if bad in t:
            raise SystemExit(f"PIN 잔재가 남아 있음: {bad}")
    # 8) 「연구 현황」 패널 소실 방지 가드 — 웹 원본 app.js 의 MORE_PANELS 에 research 유지
    if '"research"' not in t or 'research: "연구 현황' not in t:
        raise SystemExit("연구 현황 패널(research)이 웹 원본 app.js 에 없습니다 — MORE_PANELS·MORE_TITLES 확인")
    return t


def build_index_html(src):
    t = src
    if '<html lang="ko" data-theme="dark">' not in t:
        raise SystemExit("<html data-theme> 시작 태그를 찾지 못했습니다")
    t = t.replace('<html lang="ko" data-theme="dark">', '<html lang="ko" data-wide data-theme="dark">', 1)
    t = t.replace('<title>KRX 스윙 퀀트 대시보드</title>', '<title>스윙 보드</title>', 1)
    i = t.find("<!-- ============================ 잠금 화면 (4자리 PIN) ============================ -->")
    j = t.find("<!-- ============================ 대시보드 ============================ -->")
    if i < 0 or j < 0:
        raise SystemExit("lock screen block not found")
    t = t[:i] + t[j:]
    t = re.sub(r'\n\s*<button type="button" class="icon-btn" id="lockBtn"[^\n]*</button>', "", t, count=1)
    t = re.sub(r'\?v=[0-9a-fA-F]+', "", t)
    # 「연구 현황 · SHADOW-001 v3」 패널 소실 방지 가드 — 웹 원본 index.html 에 패널 유지
    for mark in ('id="moreBtn-research"', 'id="mpanel-research"', 'id="shadow001Card"'):
        if mark not in t:
            raise SystemExit(f"연구 현황 패널 표지({mark})가 웹 원본 index.html 에 없습니다 — 패널 소실 방지 가드")
    return t


def main():
    idx = build_index_html(_read(os.path.join(REPO, "index.html")))
    app = build_app_js(_read(os.path.join(REPO, "app.js")))
    _write(os.path.join(DST, "index.html"), idx)
    _write(os.path.join(DST, "app.js"), app)
    for name in ("style.css", "data.js", "data.json", "manifest.json",
                 "icon.svg", "icon-192.png", "icon-512.png"):
        src = os.path.join(REPO, name)
        if not os.path.exists(src):
            print("skip missing", name)
            continue
        with open(src, "rb") as f:
            data = f.read()
        with open(os.path.join(DST, name), "wb") as f:
            f.write(data)
    print("synced →", DST)
    for name in sorted(os.listdir(DST)):
        p = os.path.join(DST, name)
        if not os.path.isfile(p):
            continue
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()[:10]
        print(f"  {name:16s} {os.path.getsize(p):8d}  {h}")


if __name__ == "__main__":
    main()
