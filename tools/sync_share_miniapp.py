#!/usr/bin/env python3
"""스윙 보드 미니앱(개인) → 스윙 보드 (공유용) 미니앱 빌드 (2026-12-25).

개인 미니앱(mini-apps/krx-swing)에서 개인 보유 관련 값(quotes.049630)을 뺀 공유용 사본을 만든다.
  · 제목·앱 이름: "스윙 보드 (공유용)" · <link rel="manifest"> 제거
  · index.html 내 보유 탭에 공유 고지 1줄(#shareNotice) · style.css .share-notice
  · app.js: fetchManifestCheck 비활성(manifest.json 이 함께 실리지 않음) · 문구 교체
  · data.js: quotes["049630"] 제거(개인 보유 종목 시세 — 공유 데이터에 개인정보 0건)

실행:
  python3 tmp/stock-deploy/tools/sync_miniapp.py        # 개인 미니앱 먼저
  python3 tmp/stock-deploy/tools/sync_share_miniapp.py  # 공유용 빌드
"""
import hashlib
import json
import os
import re

TOOLS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TOOLS)
WS = os.path.dirname(os.path.dirname(REPO))
SRC = os.path.join(WS, "mini-apps", "krx-swing")
DST = os.path.join(WS, "mini-apps", "krx-swing-share")

PERSONAL_CODE = "049630"          # 재영솔루텍 — 개인 보유 종목(공유용에 넣지 않는다)
SHARE_NOTICE = '<p class="share-notice" id="shareNotice" role="note">공유 체험판 · 개인 보유 내역은 포함되지 않았습니다</p>'
SHARE_CSS = """
.share-notice {
  margin: 0 0 14px; padding: 9px 12px; border-radius: 10px;
  background: var(--panel); border: 1px solid var(--line);
  font-size: var(--t-row-k); font-weight: 600; color: var(--txt-2);
  line-height: 1.45; word-break: keep-all;
}
"""


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _write(p, t):
    with open(p, "w", encoding="utf-8") as f:
        f.write(t)


def build_app_js(t):
    old = "  // 미니앱은 PIN 잠금 없이 바로 열립니다(Pickle 앱 세션 안에서 실행)."
    new = "  // 공유 체험판: 잠금 화면 없이 바로 열립니다."
    if old not in t:
        raise SystemExit("PIN comment not found")
    t = t.replace(old, new, 1)
    anchor = "  function fetchManifestCheck() {\n"
    if anchor not in t:
        raise SystemExit("fetchManifestCheck not found")
    if "공유 체험판: data.js 내장 manifest" not in t:
        t = t.replace(anchor, anchor +
                      "    /* 공유 체험판: data.js 내장 manifest 로 일관성을 검사한다.\n"
                      "       별도 manifest.json 파일은 미니앱에 함께 실리지 않으므로 원격 확인 요청을 보내지 않는다. */\n"
                      "    return;\n", 1)
    old_c = "   * 4. 미니앱은 PIN 잠금 없이 바로 엽니다 (Pickle 앱 안에서 실행)"
    new_c = "   * 4. 잠금 화면 없음 — 바로 엽니다 (공유 체험판)"
    if old_c not in t:
        raise SystemExit("section 4 comment not found")
    t = t.replace(old_c, new_c, 1)
    old_row = ('<tr><th class="nw" style="color:var(--dim);font-weight:600">보안 · 잠금</th><td class="tiny">'
               '미니앱은 Pickle 앱 세션 안에서 열려 PIN 잠금 없이 바로 열립니다. (프론트엔드 PIN은 단순 UI 가림막이며 실제 보안은 호스팅단 인증이 필요합니다.) · 계좌·주문 기능 없음</td></tr>')
    new_row = ('<tr><th class="nw" style="color:var(--dim);font-weight:600">보안 · 잠금</th><td class="tiny">'
               '공유 체험판은 별도 잠금 없이 바로 열립니다. 계좌·주문 기능 없음 · 개인 보유 내역 미포함</td></tr>')
    if old_row not in t:
        raise SystemExit("lock row not found")
    t = t.replace(old_row, new_row, 1)
    return t


def build_index_html(t):
    if '<title>스윙 보드</title>' not in t:
        raise SystemExit("title not found")
    t = t.replace('<title>스윙 보드</title>', '<title>스윙 보드 (공유용)</title>', 1)
    t = t.replace('<link rel="manifest" href="manifest.json">\n', "", 1)
    t = t.replace('<h1 class="app-title" id="appTitle">스윙 보드</h1>',
                  '<h1 class="app-title" id="appTitle">스윙 보드 (공유용)</h1>', 1)
    if 'id="shareNotice"' not in t:
        anchor = '<div id="holdingsBox"></div>'
        if anchor not in t:
            raise SystemExit("holdingsBox not found")
        t = t.replace(anchor, SHARE_NOTICE + "\n        " + anchor, 1)
    return t


def build_data_js(t):
    i = t.index("window.KRX_DATA")
    j = t.index("{", i)
    k = t.rindex("}")
    header, body = t[:j], t[j:k + 1]
    data = json.loads(body)
    quotes = data.get("quotes")
    removed = False
    if isinstance(quotes, dict) and PERSONAL_CODE in quotes:
        quotes.pop(PERSONAL_CODE, None)
        removed = True
    out = header + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
    if PERSONAL_CODE in out or "재영솔루텍" in out:
        raise SystemExit("공유 data.js 에 개인 보유 정보가 남아 있습니다")
    return out, removed


def main():
    os.makedirs(DST, exist_ok=True)
    app = build_app_js(_read(os.path.join(SRC, "app.js")))
    idx = build_index_html(_read(os.path.join(SRC, "index.html")))
    css = _read(os.path.join(SRC, "style.css"))
    if ".share-notice" not in css:
        css = css.rstrip() + "\n" + SHARE_CSS
    data_js, removed = build_data_js(_read(os.path.join(SRC, "data.js")))
    _write(os.path.join(DST, "app.js"), app)
    _write(os.path.join(DST, "index.html"), idx)
    _write(os.path.join(DST, "style.css"), css)
    _write(os.path.join(DST, "data.js"), data_js)
    for name in ("icon.svg", "icon-192.png", "icon-512.png"):
        with open(os.path.join(SRC, name), "rb") as f:
            b = f.read()
        with open(os.path.join(DST, name), "wb") as f:
            f.write(b)
    print("share synced →", DST, "| quotes[049630] removed:", removed)
    for name in sorted(os.listdir(DST)):
        p = os.path.join(DST, name)
        if os.path.isfile(p):
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()[:10]
            print(f"  {name:16s} {os.path.getsize(p):8d}  {h}")


if __name__ == "__main__":
    main()
