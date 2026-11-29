/* ==========================================================================
   KRX 스윙 퀀트 대시보드 — app.js
   data.js 의 window.KRX_DATA 만 읽어 화면을 그립니다.
   ========================================================================== */
(function () {
  "use strict";

  /* ------------------------------------------------------------------ *
   * 1. 설정값 — 여기만 바꾸면 됩니다.
   * ------------------------------------------------------------------ */
  // 입장 번호(PIN) 4자리. 기본값 2486.
  // 아래 해시는 PIN_SHA256 = SHA-256("2486") 입니다. 평문은 소스에 두지 않습니다.
  //   PIN 을 바꾸는 방법: 새 PIN 4자리를 SHA-256 으로 해시해 아래 문자열을 교체.
  //   예) python3 -c "import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" 1234
  var PIN_SHA256 = "9dc6abc967dad3e2d115d25bdcb5b998f06ebda87c5f784800698d7cc1b2273d";
  var AUTH_KEY = "krx-auth-v1";
  var THEME_KEY = "krx-theme-v1";
  var TAB_KEY = "krx-tab-v1";

  var D = window.KRX_DATA || {};
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ------------------------------------------------------------------ *
   * 2. SHA-256 (작은 구현 · file:// 에서도 동작)
   * ------------------------------------------------------------------ */
  function rotr(x, n) { return (x >>> n) | (x << (32 - n)); }
  var K256 = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ];
  function sha256Hex(str) {
    var utf8 = new TextEncoder().encode(str);
    var len = utf8.length;
    var total = Math.ceil((len + 9) / 64) * 64;
    var buf = new Uint8Array(total);
    buf.set(utf8);
    buf[len] = 0x80;
    var dv = new DataView(buf.buffer);
    var bits = len * 8;
    dv.setUint32(total - 8, Math.floor(bits / 4294967296));
    dv.setUint32(total - 4, bits >>> 0);
    var H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    var w = new Uint32Array(64);
    for (var blk = 0; blk < total; blk += 64) {
      for (var i = 0; i < 16; i++) w[i] = dv.getUint32(blk + i * 4);
      for (i = 16; i < 64; i++) {
        var x = w[i - 15], y = w[i - 2];
        var s0 = rotr(x, 7) ^ rotr(x, 18) ^ (x >>> 3);
        var s1 = rotr(y, 17) ^ rotr(y, 19) ^ (y >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (i = 0; i < 64; i++) {
        var S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        var ch = (e & f) ^ (~e & g);
        var t1 = (h + S1 + ch + K256[i] + w[i]) >>> 0;
        var S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        var maj = (a & b) ^ (a & c) ^ (b & c);
        var t2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + t1) >>> 0;
        d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
    }
    return H.map(function (v) { return ("00000000" + v.toString(16)).slice(-8); }).join("");
  }

  /* ------------------------------------------------------------------ *
   * 3. 포맷 도우미
   * ------------------------------------------------------------------ */
  function nf(n, d) {
    if (n === null || n === undefined || isNaN(n)) return "—";
    return Number(n).toLocaleString("ko-KR", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
  }
  function won(n) { return nf(n) + "원"; }
  function pct(v, d) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    var s = Number(v).toFixed(d === undefined ? 2 : d);
    return (v > 0 ? "+" : "") + s + "%";
  }
  function signCls(v) { return v > 0 ? "up" : (v < 0 ? "down" : ""); }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function el(html) { var d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstChild; }

  /* ------------------------------------------------------------------ *
   * 4. 잠금 화면
   * ------------------------------------------------------------------ */
  var pin = "";
  var busy = false;

  function paintDots() {
    $$("#pinDots i").forEach(function (d, i) { d.classList.toggle("on", i < pin.length); });
  }
  function setMsg(text, isErr) {
    var m = $("#pinMsg");
    m.textContent = text;
    m.className = "pin-msg" + (isErr ? " err" : "");
  }
  function resetPin(msg, isErr) {
    pin = ""; paintDots(); setMsg(msg || "4자리 입장 번호를 입력하세요", isErr); busy = false;
  }

  function tryUnlock() {
    if (busy) return;
    busy = true;
    var ok = sha256Hex(pin) === PIN_SHA256;
    if (ok) {
      try { sessionStorage.setItem(AUTH_KEY, "1"); } catch (e) {}
      setMsg("확인되었습니다", false);
      showApp();
    } else {
      var lock = $("#lock");
      lock.classList.remove("shake");
      void lock.offsetWidth;
      lock.classList.add("shake");
      setMsg("번호가 맞지 않습니다", true);
      window.setTimeout(function () { resetPin("다시 입력하세요", true); }, 460);
    }
  }

  function pressKey(k) {
    if (busy) return;
    if (k === "del") {
      if (pin.length) { pin = pin.slice(0, -1); paintDots(); setMsg("4자리 입장 번호를 입력하세요", false); }
      return;
    }
    if (!/^[0-9]$/.test(k) || pin.length >= 4) return;
    pin += k;
    paintDots();
    if (pin.length === 4) {
      setMsg("확인 중…", false);
      window.setTimeout(tryUnlock, 90);
    } else {
      setMsg("4자리 입장 번호를 입력하세요", false);
    }
  }

  function showApp() {
    var lock = $("#lock");
    lock.classList.add("gone");
    lock.setAttribute("aria-hidden", "true");
    $("#app").classList.add("on");
    renderAll();
    var active = $("#tabbtn-" + currentTab());
    if (active) active.focus({ preventScroll: true });
  }
  function lockApp() {
    try { sessionStorage.removeItem(AUTH_KEY); } catch (e) {}
    var lock = $("#lock");
    lock.classList.remove("gone");
    lock.removeAttribute("aria-hidden");
    $("#app").classList.remove("on");
    resetPin("4자리 입장 번호를 입력하세요", false);
  }

  function bindLock() {
    $("#keypad").addEventListener("click", function (ev) {
      var b = ev.target.closest("button[data-key]");
      if (b) pressKey(b.getAttribute("data-key"));
    });
    document.addEventListener("keydown", function (ev) {
      if ($("#lock").classList.contains("gone")) return;
      if (/^[0-9]$/.test(ev.key)) { ev.preventDefault(); pressKey(ev.key); }
      else if (ev.key === "Backspace") { ev.preventDefault(); pressKey("del"); }
    });
    $("#lockBtn").addEventListener("click", lockApp);
  }

  /* ------------------------------------------------------------------ *
   * 5. 테마 · 탭
   * ------------------------------------------------------------------ */
  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    var btn = $("#themeBtn");
    if (btn) btn.textContent = t === "dark" ? "☀️" : "🌙";
    var meta = $('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", t === "dark" ? "#0a0e17" : "#f2f5fa");
  }
  function initTheme() {
    var t = "dark";
    try { t = localStorage.getItem(THEME_KEY) || "dark"; } catch (e) {}
    if (t !== "light" && t !== "dark") t = "dark";
    applyTheme(t);
    $("#themeBtn").addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try { localStorage.setItem(THEME_KEY, next); } catch (e) {}
      drawCharts();
    });
  }

  function currentTab() {
    try { return sessionStorage.getItem(TAB_KEY) || "today"; } catch (e) { return "today"; }
  }
  function selectTab(name, remember) {
    $$(".tab").forEach(function (b) {
      var on = b.getAttribute("data-tab") === name;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
    });
    $$("section[role='tabpanel']").forEach(function (s) {
      s.classList.toggle("on", s.id === "tab-" + name);
    });
    if (remember !== false) { try { sessionStorage.setItem(TAB_KEY, name); } catch (e) {} }
    if (name === "backtest") window.requestAnimationFrame(drawCharts);
  }
  function bindTabs(mm) {
    $$(".tab").forEach(function (b) {
      b.addEventListener("click", function () { selectTab(b.getAttribute("data-tab")); });
      b.addEventListener("keydown", function (ev) {
        var list = $$(".tab");
        var i = list.indexOf(b);
        if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          var n = (i + (ev.key === "ArrowRight" ? 1 : list.length - 1)) % list.length;
          list[n].focus(); selectTab(list[n].getAttribute("data-tab"));
        }
      });
    });
    selectTab(currentTab(), false);
  }

  /* ------------------------------------------------------------------ *
   * 6. 렌더 — 오늘의 스윙
   * ------------------------------------------------------------------ */
  function renderHeader() {
    var m = D.meta || {};
    $("#brandTitle").textContent = m.title || "KRX 스윙 퀀트 대시보드";
    $("#brandSub").textContent = (m.baseDateLabel || "") + " · " + (m.updatedLabel || "");
    document.title = (m.title || "KRX 스윙 퀀트") + " · " + (m.baseDateLabel || "");
  }

  function renderMarket() {
    var mk = D.market || {};
    var rows = (mk.indices || []).map(function (ix) {
      return '<tr>' +
        '<td><b>' + esc(ix.name) + '</b></td>' +
        '<td class="r num">' + nf(ix.close, 2) + '</td>' +
        '<td class="r num ' + signCls(ix.change) + '">' + pct(ix.change) + '</td>' +
        '<td class="r num ' + signCls(ix.vs200) + '">' + pct(ix.vs200, 1) + '</td>' +
        '<td class="r num ' + signCls(ix.from52w) + '">' + pct(ix.from52w, 1) + '</td>' +
        '<td class="r num hide-xs">' + nf(ix.rsi, 1) + '</td>' +
      '</tr>';
    }).join("");

    var strip = (mk.indices || []).map(function (ix) {
      return '<div class="idx">' +
        '<span class="nm">' + esc(ix.name) + '</span>' +
        '<b class="num">' + nf(ix.close, 2) + '</b>' +
        '<span class="num ' + signCls(ix.change) + '">' + pct(ix.change) + '</span>' +
        '<span class="tiny muted nw">200EMA ' + pct(ix.vs200, 1) + '</span>' +
      '</div>';
    }).join("");

    var ev = (mk.events || []).map(function (e) {
      return '<tr><td class="nw">' + esc(e.date) + '</td><td>' + esc(e.what) + '<div class="tiny muted">' + esc(e.kind) + '</div></td></tr>';
    }).join("");
    var notes = (mk.notes || []).map(function (n) { return '<li>' + esc(n) + '</li>'; }).join("");

    $("#marketBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>시장 국면</h2><span class="aside">' + esc(mk.date || "") + ' 종가</span></div>' +
        '<div class="banner"><span class="ico">📉</span><div><b>' + esc(mk.regime || "") + '</b> — ' + esc(mk.regimeNote || "") + '</div></div>' +
        '<div class="idx-strip">' + strip + '</div>' +
        '<details class="fold">' +
          '<summary>지수 상세 · 메모 · 이번 주 변수 ' + (mk.events || []).length + '건</summary>' +
          '<div class="tbl-wrap" style="margin-top:6px"><table class="min"><thead><tr>' +
            '<th>지수</th><th class="r">종가</th><th class="r">등락</th><th class="r">200EMA</th><th class="r">52주고점</th><th class="r hide-xs">RSI14</th>' +
          '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
          '<p class="tiny muted" style="margin:8px 0 0">' + esc(mk.breadth || "") + '</p>' +
          (notes ? '<div class="sec-title">메모</div><ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.6">' + notes + '</ul>' : '') +
          '<div class="sec-title">이번 주 변수</div>' +
          '<div class="tbl-wrap"><table class="min"><tbody>' + ev + '</tbody></table></div>' +
        '</details>' +
      '</div>';
  }

  function renderCompare() {
    var A = (D.tracks || {}).A || {}, B = (D.tracks || {}).B || {};
    function vsCard(t, cls, statusPill) {
      var r = t.rule || {};
      return '<div class="vs-card ' + cls + '">' +
        '<div class="tag">' + esc(t.label || "") + '</div>' +
        '<div class="nm">' + esc(t.name || "") + '</div>' +
        '<div class="vs-chips">' +
          '<span class="chip">목표 <b class="up">+' + (r.target || 10) + '%</b></span>' +
          '<span class="chip">손절 <b class="down">-' + (r.stop || 0) + '%</b></span>' +
          '<span class="chip">보유 <b>' + (r.hold || 0) + '일</b></span>' +
          '<span class="chip">시초가 <b>+' + (r.gapBan || 0) + '%↑ 금지</b></span>' +
          '<span class="chip">변동 <b>' + (r.atrFilter ? "ATR " + r.atrFilter + "%↑ 제외" : "필터 없음") + '</b></span>' +
        '</div>' +
        '<div style="margin-top:8px">' + statusPill + '</div>' +
      '</div>';
    }
    var aPill = '<span class="pill acc">● ' + esc(A.statusLabel || "") + '</span>';
    var bPill = '<span class="pill warn">○ ' + esc(B.statusLabel || "") + '</span>';

    var rows = [
      ["선정 신호", A.rule && A.rule.signal, B.rule && B.rule.signal],
      ["거래대금 필터", (A.rule && A.rule.valueFilter) || "20일 평균 15억↑", (B.rule && B.rule.valueFilter) || "—"],
      ["시초가 갭 처리", "＋2~5% 1/3만 · ＋2% 미만 50/50 분할", "＋2% 이상 전면 진입 금지"],
      ["분할 매수", "1차 1/2 + 눌림 1/2", "리스크 관리용(2차 -3% 1회)"]
    ].map(function (r) {
      return '<div class="param"><div class="pl">' + esc(r[0]) + '</div>' +
        '<div class="pr"><span class="ptag a">A</span><span>' + esc(r[1] || "—") + '</span></div>' +
        '<div class="pr"><span class="ptag b">B</span><span>' + esc(r[2] || "—") + '</span></div></div>';
    }).join("");

    $("#compareBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>Track A vs Track B</h2><span class="aside">' + esc((D.meta || {}).baseDateLabel || "") + '</span></div>' +
        '<div class="vs">' + vsCard(A, "a", aPill) + vsCard(B, "b", bPill) + '</div>' +
        '<details class="fold"><summary>선정 신호 · 필터 · 분할 방식 비교</summary><div class="params">' + rows + '</div></details>' +
      '</div>';
  }

  function scoreBars(s) {
    var cells = [["수급·매집", s.a1], ["추세·이평", s.a2], ["모멘텀", s.a3], ["가격구조", s.a4]];
    return '<div class="scorebars">' + cells.map(function (c) {
      var w = Math.max(0, Math.min(100, (c[1] / 25) * 100));
      return '<div class="sb"><div class="l">' + c[0] + '</div><div class="n">' + c[1] + '<span class="tiny muted">/25</span></div>' +
        '<div class="bar"><i style="width:' + w + '%"></i></div></div>';
    }).join("") + '</div>';
  }

  function pickSummaryTable(track, stopLabel, stopKey) {
    return (track.picks || []).map(function (p) {
      return '<tr>' +
        '<td class="c">' + p.rank + '</td>' +
        '<td><b>' + esc(p.name) + '</b><div class="tiny muted">' + esc(p.code) + ' · ' + esc(p.market) + '</div></td>' +
        '<td class="r num">' + nf(p.close) + '<div class="tiny ' + signCls(p.change) + '">' + pct(p.change) + '</div></td>' +
        '<td class="r num up">' + nf(p.target) + '</td>' +
        '<td class="r num down">' + nf(p[stopKey]) + '</td>' +
        '<td class="r num hide-xs">' + (p.atr || 0).toFixed(1) + '%</td>' +
      '</tr>';
    }).join("");
  }

  function pickCardHtml(p, trackId) {
    var isB = trackId === "B";
    var stopLbl = isB ? "-7%" : "-5%";
    var stopVal = isB ? p.stop7 : p.stop;
    var refLbl = isB ? "참고 손절 (-5% / -10%)" : "참고 손절 (-7% / -10%)";
    var refVal = isB ? (nf(p.stop) + " / " + nf(p.stop10)) : (nf(p.stop7) + " / " + nf(p.stop10));
    var holdLbl = isB ? "B " + esc(p.holdB || "15거래일") : "A " + esc(p.holdA) + " · B " + esc(p.holdB);
    return '<div class="pick" data-pick="' + p.rank + '">' +
      '<button type="button" class="pick-head" aria-expanded="false">' +
        '<span class="rno">' + p.rank + '</span>' +
        '<span class="nm"><b>' + esc(p.name) + '</b><span class="tiny muted">' + esc(p.market) + '</span></span>' +
        '<span class="px"><span class="p num">' + nf(p.close) + '</span> <span class="d num ' + signCls(p.change) + '">' + pct(p.change) + '</span></span>' +
        '<span class="chev" aria-hidden="true">▾</span>' +
      '</button>' +
      '<div class="pick-body">' +
        (p.summary ? '<p class="pick-sum">' + esc(p.summary) + '</p>' : '') +
        '<h4>매매 기준 · Track ' + trackId + ' (손절 ' + stopLbl + ')</h4>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' +
          '<tr><th>기준가</th><td class="r num">' + won(p.close) + '</td></tr>' +
          '<tr><th>목표가 (+10%)</th><td class="r num up">' + won(p.target) + '</td></tr>' +
          '<tr><th>손절가 ' + stopLbl + '</th><td class="r num down">' + won(stopVal) + '</td></tr>' +
          '<tr><th>' + refLbl + '</th><td class="r num muted">' + refVal + '</td></tr>' +
          '<tr><th>진입 금지 (시초가)</th><td class="r num">' + won(isB ? p.gapBanB : p.gapBanA) + ' 이상</td></tr>' +
          '<tr><th>보유</th><td class="r">' + holdLbl + '</td></tr>' +
          '<tr><th>ATR(14)</th><td class="r num">' + (p.atr || 0).toFixed(1) + '%</td></tr>' +
        '</tbody></table></div>' +
        ((p.split || []).length ? '<h4>분할 매수</h4><ul>' + p.split.map(function (x) {
          return '<li><b>' + esc(x.step) + (x.weight ? " " + esc(x.weight) : "") + '</b> — ' + esc(x.when) + '</li>';
        }).join("") + '</ul>' : '') +
        (p.score ? '<h4>4축 점수 · 합계 ' + (p.score.total || "—") + '/100</h4>' + scoreBars(p.score) : '') +
        ((p.reasons || []).length ? '<h4>선정 근거</h4><ul>' + p.reasons.map(function (r) { return '<li>' + esc(r) + '</li>'; }).join("") + '</ul>' : '') +
        ((p.risks || []).length ? '<h4>리스크 (같은 비중으로)</h4><ul class="risk">' + p.risks.map(function (r) { return '<li>' + esc(r) + '</li>'; }).join("") + '</ul>' : '') +
        ((p.invalidation || []).length ? '<h4>진입 금지 · 무효화 조건</h4><ul class="risk">' + p.invalidation.map(function (r) { return '<li>' + esc(r) + '</li>'; }).join("") + '</ul>' : '') +
        '<h4>시총 · 거래대금 · OOS</h4>' +
        '<div class="tbl-wrap"><table class="min"><tbody><tr>' +
          '<td>시총 <b class="num">' + nf(p.mcap) + '억</b></td>' +
          '<td>20일 거래대금 <b class="num">' + nf(p.value20, 1) + '억</b></td>' +
          '<td>OOS 도달 <b class="num">' + (p.oos ? p.oos.hit : "—") + '%</b></td>' +
          '<td>OOS 기대값 <b class="num">' + pct(p.oos && p.oos.ev) + '</b></td>' +
        '</tr></tbody></table></div>' +
      '</div>' +
    '</div>';
  }

  function bindPicks(root) {
    $$(".pick", root).forEach(function (card) {
      var btn = $(".pick-head", card);
      btn.addEventListener("click", function () {
        var open = card.classList.toggle("open");
        btn.setAttribute("aria-expanded", open ? "true" : "false");
      });
    });
  }

  function renderPicks() {
    var A = (D.tracks || {}).A || {};
    var picks = A.picks || [];
    $("#picksBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>' + esc(A.label) + ' · TOP 5</h2><span class="aside">' + esc(A.asOf || "") + ' 종가 기준</span></div>' +
        '<div class="tbl-wrap"><table class="min"><thead><tr>' +
          '<th class="c">순위</th><th>종목</th><th class="r">종가</th><th class="r">목표 +10%</th><th class="r">손절 -5%</th><th class="r hide-xs">ATR</th>' +
        '</tr></thead><tbody>' + pickSummaryTable(A, "-5%", "stop") + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">종목을 눌러 상세(손절·분할매수·근거·공시 체크)를 펼칩니다. 가격은 원 단위.</p>' +
        '<div class="sec-title">종목 상세</div>' +
        picks.map(function (p) { return pickCardHtml(p, "A"); }).join("") +
        '<div class="note" style="margin-top:10px">' + esc(A.ruleText || "") + '</div>' +
      '</div>';
    bindPicks($("#picksBox"));
  }

  function renderTrackB() {
    var B = (D.tracks || {}).B || {};
    var picks = B.picks || [];

    if (picks.length) {
      $("#trackBBox").innerHTML =
        '<div class="card">' +
          '<div class="card-head"><h2>' + esc(B.label) + ' · TOP 5</h2><span class="aside">' + esc(B.asOf || "") + ' 종가 기준</span></div>' +
          '<div class="tbl-wrap"><table class="min"><thead><tr>' +
            '<th class="c">순위</th><th>종목</th><th class="r">종가</th><th class="r">목표 +10%</th><th class="r">손절 -7%</th><th class="r hide-xs">ATR</th>' +
          '</tr></thead><tbody>' + pickSummaryTable(B, "-7%", "stop7") + '</tbody></table></div>' +
          (B.eta ? '<p class="tiny muted" style="margin:8px 0 0">' + esc(B.eta) + '</p>' : '') +
          '<div class="sec-title">종목 상세</div>' +
          picks.map(function (p) { return pickCardHtml(p, "B"); }).join("") +
          '<div class="note" style="margin-top:10px">' + esc(B.ruleText || "") + '</div>' +
        '</div>';
      bindPicks($("#trackBBox"));
      return;
    }

    var rules = [
      ["선정 신호", "매집봉 + CMF>0 · RSI<30 · 스퀴즈 발산 (OOS 생존 3종)"],
      ["배제 지표", "120일 신고가·VCP 돌파·BOS 등 추격형 — OOS에서 기준선 이하"],
      ["변동성 필터", "ATR(14) 5% 초과 제외 · ATR 3% 미만 우대"],
      ["거래대금", "20일 평균 100~500억 구간 우선(500억↑·15~30억은 열위)"],
      ["손절·보유", "-7% · 보유 15거래일 (2년 검증 최적 조합)"],
      ["시초가", "+2% 이상 전면 진입 금지 · -2~0% 소폭 갭하락·보합 최우선"]
    ].map(function (r) {
      return '<tr><th style="font-weight:600;color:var(--dim);width:88px">' + esc(r[0]) + '</th><td>' + esc(r[1]) + '</td></tr>';
    }).join("");

    $("#trackBBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>' + esc(B.label) + ' · ' + esc(B.name) + '</h2><span class="aside">첫 추출 대기</span></div>' +
        '<div class="empty"><b>' + esc(B.eta || "추출 예정") + '</b>' + esc(B.etaNote || "") + '</div>' +
        '<div class="tbl-wrap" style="margin-top:10px"><table class="min"><tbody>' + rules + '</tbody></table></div>' +
        '<div class="note" style="margin-top:10px"><b>왜 따로 뽑나</b> — 2년 검증에서 원안(4축 합산·-5% 손절)은 적중률 27.4%·PF 0.93으로 무작위 진입과 사실상 같았습니다. OOS에서 살아남은 패턴만으로 다시 뽑아 원안과 나란히 성적을 비교하기 위한 트랙입니다.</div>' +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 7. 렌더 — 아침 갭 / 사후 분석
   * ------------------------------------------------------------------ */
  function verdictPill(v) {
    if (!v) return '<span class="muted">—</span>';
    var cls = /금지|손절/.test(v) ? "up" : /축소|부분|1\/3/.test(v) ? "warn" : /가능|진입|목표|보유/.test(v) ? "ok" : "";
    var short = v
      .replace(/진입 금지/g, "금지").replace(/진입 가능/g, "가능")
      .replace(/축소\(1\/3\)/g, "축소").replace(/만기 청산/g, "만기")
      .replace(/목표 도달\(\+10%\)/g, "목표+10%");
    return '<span class="pill sm ' + cls + '" title="' + esc(v) + '">' + esc(short) + '</span>';
  }

  function renderMorning() {
    var m = D.morning || {};
    var picks = ((D.tracks || {}).A || {}).picks || [];
    var checks = m.checks || [];
    var posts = m.postReview || [];

    var gapHead, gapRows;
    if (checks.length) {
      gapHead = '<th>종목</th><th class="r">예상체결</th><th class="r">갭</th><th class="c">A</th><th class="c">B</th>';
      gapRows = checks.map(function (c) {
        return '<tr>' +
          '<td><b>' + esc(c.name) + '</b><div class="tiny muted">' + esc(c.code || "") + '</div></td>' +
          '<td class="r num">' + nf(c.preOpen) + '<div class="tiny muted nw">전일 ' + nf(c.prevClose) + '</div></td>' +
          '<td class="r num ' + signCls(c.gapPct) + '">' + pct(c.gapPct) + '</td>' +
          '<td class="c">' + verdictPill(c.verdictA) + '</td>' +
          '<td class="c">' + verdictPill(c.verdictB) + '</td>' +
        '</tr>';
      }).join("");
    } else {
      gapHead = '<th>종목</th><th class="r">11/27 종가</th><th class="r">A 금지선<br><span class="tiny muted">+5%</span></th><th class="r">B 금지선<br><span class="tiny muted">+2%</span></th><th class="r">판정</th>';
      gapRows = picks.map(function (p) {
        return '<tr>' +
          '<td><b>' + esc(p.name) + '</b><div class="tiny muted">' + esc(p.code) + '</div></td>' +
          '<td class="r num">' + nf(p.close) + '</td>' +
          '<td class="r num">' + nf(p.gapBanA) + '</td>' +
          '<td class="r num">' + nf(p.gapBanB) + '</td>' +
          '<td class="r muted">—</td>' +
        '</tr>';
      }).join("");
    }

    var postHtml;
    if (posts.length) {
      var rows = posts.map(function (p) {
        return '<tr>' +
          '<td><b>' + esc(p.name) + '</b><div class="tiny muted">' + esc(p.code || "") + '</div></td>' +
          '<td class="r num">' + nf(p.base) + '</td>' +
          '<td class="r num">' + nf(p.close) + '</td>' +
          '<td class="r num ' + signCls(p.ret) + '">' + pct(p.ret) + '</td>' +
          '<td class="c">' + verdictPill(p.verdict) + '</td>' +
        '</tr>' +
        (p.reason ? '<tr class="sub"><td colspan="5" class="tiny muted">' + esc(p.reason) + '</td></tr>' : '');
      }).join("");
      postHtml = '<div class="tbl-wrap"><table class="min"><thead><tr>' +
          '<th>종목</th><th class="r">기준가</th><th class="r">종가</th><th class="r">수익률</th><th class="c">판정</th>' +
        '</tr></thead><tbody>' + rows + '</tbody></table></div>';
    } else {
      postHtml = '<div class="tbl-wrap"><table class="min"><thead><tr>' +
          '<th>종목</th><th class="r">기준가</th><th class="r">시가</th><th class="r">수익률</th><th class="r">판정</th>' +
        '</tr></thead><tbody>' + picks.map(function (p) {
          return '<tr><td><b>' + esc(p.name) + '</b></td><td class="r num">' + nf(p.close) + '</td>' +
            '<td class="r muted">—</td><td class="r muted">—</td><td class="r muted">—</td></tr>';
        }).join("") + '</tbody></table></div>' +
        '<div class="empty" style="margin-top:10px"><b>아직 채워진 사후 성적이 없습니다</b>11/30(월) 장 마감 후 17:55 저녁 재분석이 시가·고가·저가·종가와 손절·목표 도달 여부, 부진 원인을 자동으로 이 표에 채웁니다.</div>';
    }

    var rules = (m.gapRule || []).map(function (r) { return '<li>' + esc(r) + '</li>'; }).join("");

    $("#morningBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>아침 시초가 갭 점검</h2><span class="aside">' + esc(m.schedule || "") + '</span></div>' +
        '<div class="banner"><span class="ico">⏳</span><div><b>' + esc(m.statusLabel || "대기") + '</b> — ' + esc(m.note || "") + '</div></div>' +
        '<div class="sec-title">시초가 갭 진입 원칙</div>' +
        '<ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.65">' + rules + '</ul>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>갭 점검 대상 · 판정</h2><span class="aside">' + (checks.length ? esc(m.lastRun || "") : "11/27 종가 기준 금지선") + '</span></div>' +
        '<div class="tbl-wrap"><table class="min"><thead><tr>' + gapHead + '</tr></thead><tbody>' + gapRows + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">08:52에 예상체결가를 받아 금지선과 비교한 뒤 이 표의 ‘판정’ 칸이 진입 가능/축소/금지로 채워집니다.</p>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>직전 추천 사후 성적</h2><span class="aside">다음 거래일 종가 기준</span></div>' +
        postHtml +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 8. 렌더 — 2년 백테스트
   * ------------------------------------------------------------------ */
  function renderBacktest() {
    var b = D.backtest || {};
    var rows = b.rows || [];

    var kpiKeys = ["plan", "improved", "kospi", "random"];
    var kpis = kpiKeys.map(function (k) {
      var r = rows.filter(function (x) { return x.key === k; })[0];
      if (!r) return "";
      var cls = r.cum > 0 ? "up" : "down";
      var name = r.key === "plan" ? "원안 (10일/-5%)" : r.key === "improved" ? "개선안 (15일/-7%)" : r.key === "kospi" ? "코스피" : "무작위";
      return '<div class="kpi"><div class="k">' + esc(name) + '</div>' +
        '<div class="v num ' + cls + '">' + pct(r.cum, 1) + '</div>' +
        '<div class="s num">MDD ' + pct(r.mdd, 1) + (r.pf ? ' · PF ' + r.pf.toFixed(2) : '') + '</div></div>';
    }).join("");

    var tbl = rows.map(function (r) {
      return '<tr' + (r.key === "improved" ? ' class="hl"' : '') + '>' +
        '<td><b>' + esc(r.name) + '</b></td>' +
        '<td class="r num">' + (r.hit === null ? "—" : r.hit + "%") + '</td>' +
        '<td class="r num hide-xs">' + (r.win === null ? "—" : r.win + "%") + '</td>' +
        '<td class="r num ' + signCls(r.ev) + '">' + (r.ev === null ? "—" : pct(r.ev, 3)) + '</td>' +
        '<td class="r num">' + (r.pf === null ? "—" : r.pf.toFixed(2)) + '</td>' +
        '<td class="r num ' + signCls(r.cum) + '">' + pct(r.cum, 1) + '</td>' +
        '<td class="r num down">' + pct(r.mdd, 1) + '</td>' +
      '</tr>';
    }).join("");

    var imps = (b.improvements || []).map(function (it) {
      return '<tr>' +
        '<td class="c num">' + it.no + '</td>' +
        '<td><b>' + esc(it.item) + '</b><div class="tiny muted">' + esc(it.before) + '</div><div class="tiny">→ ' + esc(it.after) + '</div></td>' +
        '<td class="tiny muted">' + esc(it.evidence) + '</td>' +
      '</tr>';
    }).join("");

    var cav = (b.caveats || []).map(function (c) { return '<li>' + esc(c) + '</li>'; }).join("");

    $("#btBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>2년 백테스트 · 500거래일 검증</h2><span class="aside">' + esc(b.windowLabel || "") + '</span></div>' +
        '<div class="kpis">' + kpis + '</div>' +
        '<div class="note" style="margin-top:10px"><b>한 줄 결론</b> — ' + esc(b.headline || "") + '</div>' +
        '<p class="tiny muted" style="margin:8px 0 0">' + esc(b.universeLabel || "") + ' · ' + esc(b.costLabel || "") + '</p>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>성과 비교표</h2><span class="aside">포트폴리오 기준</span></div>' +
        '<div class="tbl-wrap"><table class="min cmp"><thead><tr>' +
          '<th>전략</th><th class="r">적중률</th><th class="r hide-xs">승률</th><th class="r">기대값</th><th class="r">PF</th><th class="r">2년 누적</th><th class="r">MDD</th>' +
        '</tr></thead><tbody>' + tbl + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">' + esc(b.rowLegend || "") + '</p>' +
        '<p class="tiny muted" style="margin:2px 0 0">' + esc(b.portfolioNote || "") + '</p>' +
      '</div>' +
      '<div class="grid2" id="btCharts2">' +
        '<div class="card"><div class="card-head"><h2>2년 누적 수익률</h2><span class="aside">%</span></div><div class="chart-wrap" id="chartCum"></div></div>' +
        '<div class="card"><div class="card-head"><h2>최대 낙폭 (MDD)</h2><span class="aside">%</span></div><div class="chart-wrap" id="chartMdd"></div></div>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>월별 수익률 누적 곡선</h2><span class="aside">2024-11 ~ 2026-11</span></div>' +
        '<div class="chart-wrap" id="chartLine"></div>' +
        '<div class="legend">' +
          '<span><i style="background:#ff5a6a"></i>원안 10일/-5% <b class="num" data-lg="p1" style="color:var(--txt-2)"></b></span>' +
          '<span><i style="background:#f5b83d"></i>20일/-10% <b class="num" data-lg="p2" style="color:var(--txt-2)"></b></span>' +
          '<span><i style="background:#23d18b"></i>개선안 15일/-7% <b class="num" data-lg="p3" style="color:var(--txt-2)"></b></span>' +
          '<span><i style="background:#4a9eff"></i>코스피 <b class="num" data-lg="k" style="color:var(--txt-2)"></b></span>' +
        '</div>' +
        '<p class="tiny muted" style="margin:6px 0 0">월별 수익률을 복리로 이어 붙인 지수(시작 100). 코스피는 같은 기간 지수 단순보유.</p>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>5대 개선안</h2><span class="aside">우선순위 순</span></div>' +
        '<div class="tbl-wrap"><table class="min"><thead><tr><th class="c">#</th><th>항목 · 변경</th><th>근거(측정값)</th></tr></thead><tbody>' + imps + '</tbody></table></div>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>데이터 한계</h2><span class="aside">숨기지 않고 적습니다</span></div>' +
        '<ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.65">' + cav + '</ul>' +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 9. 렌더 — 원칙 · 일정
   * ------------------------------------------------------------------ */
  function renderRules() {
    var p = D.principles || {};
    var buys = (p.buys || []).map(function (x) {
      return '<div class="kpi" style="padding:12px"><div style="font-size:12.5px;font-weight:700">' + esc(x.title) + '</div>' +
        '<div class="tiny" style="color:var(--txt-2);line-height:1.6;margin-top:3px">' + esc(x.body) + '</div></div>';
    }).join("");

    var sch = (p.schedule || []).map(function (s) {
      return '<div class="tl-item"><div class="tl-time">' + esc(s.time) + '</div>' +
        '<div class="tl-body"><b>' + esc(s.name) + '</b><p>' + esc(s.body) + '</p>' +
        '<div style="margin-top:3px"><span class="pill warn">' + esc(s.status) + '</span></div></div></div>';
    }).join("");

    var chk = (p.checklist || []).map(function (c) { return '<li>' + esc(c) + '</li>'; }).join("");

    var wk = D.weekly;
    var weeklyHtml = "";
    if (wk && (wk.rows || []).length) {
      weeklyHtml = '<div class="card">' +
        '<div class="card-head"><h2>주간 A/B 총평가</h2><span class="aside">' + esc(wk.date || "") + '</span></div>' +
        (wk.note ? '<div class="note" style="margin-bottom:8px">' + esc(wk.note) + '</div>' : '') +
        '<div class="tbl-wrap"><table class="min"><thead><tr><th>항목</th><th class="r">Track A</th><th class="r">Track B</th></tr></thead><tbody>' +
        wk.rows.map(function (r) {
          return '<tr><td>' + esc(r.item) + '</td><td class="r">' + esc(r.a) + '</td><td class="r">' + esc(r.b) + '</td></tr>';
        }).join("") + '</tbody></table></div>' +
      '</div>';
    }

    $("#rulesBox").innerHTML = weeklyHtml +
      '<div class="card">' +
        '<div class="card-head"><h2>매수·매도 원칙</h2><span class="aside">2년 검증 반영</span></div>' +
        '<div class="kpis" style="grid-template-columns:1fr">' + buys + '</div>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>자동 실행 일정</h2><span class="aside">평일 자동</span></div>' +
        '<div class="timeline">' + sch + '</div>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>체크리스트</h2><span class="aside">개장 전 · 보유 중 · 청산 후</span></div>' +
        '<ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.7">' + chk + '</ul>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>이 대시보드의 데이터</h2></div>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">TOP 5 분석</th><td class="tiny">downloads/krx-swing-quant-top5-2026-11-28.md · PDF 동봉</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">2년 백테스트</th><td class="tiny">downloads/krx-swing-2yr-backtest-2026-11-28.md · PDF 동봉</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">자동 갱신</th><td class="tiny">평일 08:52 갭 점검 · 17:55 재분석 · 12/04 19:00 주간 총평가 → data.js 갱신 후 GitHub push</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">잠금</th><td class="tiny">4자리 PIN(가림용). PIN 변경은 app.js 상단 PIN_SHA256 상수 교체</td></tr>' +
        '</tbody></table></div>' +
        '<div class="note" style="margin-top:10px">' + esc((D.meta || {}).disclaimer || "") + '</div>' +
      '</div>';
  }

  function renderFoot() {
    var m = D.meta || {};
    $("#foot").innerHTML =
      '<div>기준일 ' + esc(m.baseDate || "") + ' 종가 · 화면 ' + esc(m.updatedLabel || "") + '</div>' +
      '<div>' + esc(m.disclaimer || "") + '</div>' +
      '<div style="margin-top:4px">이 화면은 정적 페이지입니다. 계좌·주문 기능은 없고, 매매를 실행하지 않습니다.</div>';
  }

  /* ------------------------------------------------------------------ *
   * 10. 차트 (SVG · 컨테이너 폭에 맞춰 그림)
   * ------------------------------------------------------------------ */
  function themeColor(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function drawBars(containerId, items, opts) {
    var box = document.getElementById(containerId);
    if (!box) return;
    var W = Math.max(240, Math.floor(box.clientWidth || 320));
    var H = items.length * 38 + 22;
    var labelW = Math.min(118, Math.max(74, W * 0.3));
    var padR = 46;
    var plotX = labelW, plotW = W - labelW - padR;
    var vals = items.map(function (i) { return i.value; });
    var maxAbs = Math.max.apply(null, vals.map(Math.abs).concat([1]));
    var zeroX = opts.diverging ? plotX + plotW / 2 : plotX;
    var scale = (opts.diverging ? plotW / 2 : plotW) / maxAbs;
    var txt = themeColor("--txt", "#e8eefb"), dim = themeColor("--dim", "#8496b4"), line = themeColor("--line", "#22304a");

    var out = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(opts.aria || "차트") + '">';
    if (opts.diverging) {
      out += '<line x1="' + zeroX + '" y1="6" x2="' + zeroX + '" y2="' + (H - 10) + '" stroke="' + line + '" stroke-width="1"/>';
    }
    items.forEach(function (it, i) {
      var y = 8 + i * 38;
      var bh = 20, by = y + 4;
      var w = Math.max(2, Math.abs(it.value) * scale);
      var x = opts.diverging ? (it.value >= 0 ? zeroX : zeroX - w) : plotX;
      var color = it.value >= 0 ? (opts.posColor || themeColor("--up", "#ff5a6a")) : (opts.negColor || themeColor("--down", "#3b82f6"));
      if (it.color) color = it.color;
      out += '<text x="0" y="' + (by + 14) + '" font-size="10.5" fill="' + dim + '">' + esc(it.label) + '</text>';
      out += '<rect x="' + x.toFixed(1) + '" y="' + by + '" width="' + w.toFixed(1) + '" height="' + bh + '" rx="3" fill="' + color + '" fill-opacity="0.85"/>';
      var tx = opts.diverging ? (it.value >= 0 ? zeroX + w + 6 : zeroX - w - 6) : plotX + w + 6;
      var anchor = opts.diverging ? (it.value >= 0 ? "start" : "end") : "start";
      out += '<text x="' + tx.toFixed(1) + '" y="' + (by + 14) + '" font-size="10.5" font-weight="700" text-anchor="' + anchor + '" fill="' + txt + '">' + esc(it.text) + '</text>';
    });
    out += '</svg>';
    box.innerHTML = out;
  }

  function drawLine(containerId) {
    var box = document.getElementById(containerId);
    if (!box) return;
    var months = ((D.backtest || {}).monthly) || [];
    if (!months.length) return;
    var series = [
      { key: "p1", color: "#ff5a6a", label: "원안" },
      { key: "p2", color: "#f5b83d", label: "20일/-10%" },
      { key: "p3", color: "#23d18b", label: "개선안" },
      { key: "k", color: "#4a9eff", label: "코스피" }
    ];
    var idx = months.map(function () { return 100; });
    var data = series.map(function (s) {
      var v = 100, arr = [];
      months.forEach(function (m) { v = v * (1 + m[s.key] / 100); arr.push(v); });
      return { s: s, arr: arr };
    });
    var all = [];
    data.forEach(function (d) { all = all.concat(d.arr); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
    var pad = (hi - lo) * 0.06 || 5;
    lo -= pad; hi += pad;
    var rawStep = (hi - lo) / 4;
    var mag = Math.pow(10, Math.floor(Math.log(rawStep) / Math.LN10));
    var nrm = rawStep / mag;
    var step = (nrm <= 1 ? 1 : nrm <= 2 ? 2 : nrm <= 5 ? 5 : 10) * mag;
    var min = Math.floor(lo / step) * step;
    var max = Math.ceil(hi / step) * step;
    if (max - min < step) max = min + step;

    var W = Math.max(260, Math.floor(box.clientWidth || 340));
    var H = Math.round(Math.min(300, Math.max(200, W * 0.52)));
    var L = 34, R = 34, T = 10, B = 22;
    var pw = W - L - R, ph = H - T - B;
    var dim = themeColor("--dim", "#8496b4"), line = themeColor("--line", "#22304a"), txt = themeColor("--txt", "#e8eefb");
    function X(i) { return L + (pw * i) / (months.length - 1); }
    function Y(v) { return T + ph - ((v - min) / (max - min)) * ph; }

    var out = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="월별 누적 수익률 곡선">';
    var steps = Math.round((max - min) / step);
    for (var g = 0; g <= steps; g++) {
      var v = min + step * g;
      var y = Y(v);
      out += '<line x1="' + L + '" y1="' + y.toFixed(1) + '" x2="' + (W - R) + '" y2="' + y.toFixed(1) + '" stroke="' + line + '" stroke-width="1" stroke-dasharray="' + (g === 0 || g === steps ? "0" : "3 4") + '"/>';
      out += '<text x="' + (L - 5) + '" y="' + (y + 3.5).toFixed(1) + '" font-size="9.5" text-anchor="end" fill="' + dim + '">' + Math.round(v) + '</text>';
    }
    // 100 기준선
    if (min < 100 && max > 100) {
      out += '<line x1="' + L + '" y1="' + Y(100).toFixed(1) + '" x2="' + (W - R) + '" y2="' + Y(100).toFixed(1) + '" stroke="' + dim + '" stroke-width="1" stroke-opacity=".45"/>';
    }
    var stepLbl = Math.ceil(months.length / 6);
    months.forEach(function (m, i) {
      if (i % stepLbl !== 0 && i !== months.length - 1) return;
      out += '<text x="' + X(i).toFixed(1) + '" y="' + (H - 6) + '" font-size="9" text-anchor="middle" fill="' + dim + '">' + esc(m.m) + '</text>';
    });
    data.forEach(function (d) {
      var pts = d.arr.map(function (v, i) { return X(i).toFixed(1) + "," + Y(v).toFixed(1); }).join(" ");
      out += '<polyline points="' + pts + '" fill="none" stroke="' + d.s.color + '" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>';
      var lx = X(months.length - 1), ly = Y(d.arr[d.arr.length - 1]);
      out += '<circle cx="' + lx.toFixed(1) + '" cy="' + ly.toFixed(1) + '" r="2.4" fill="' + d.s.color + '"/>';
      var lg = box.parentNode.querySelector('[data-lg="' + d.s.key + '"]');
      if (lg) lg.textContent = Math.round(d.arr[d.arr.length - 1]);
    });
    out += '</svg>';
    box.innerHTML = out;
  }

  function drawCharts() {
    var b = D.backtest || {};
    var rows = b.rows || [];
    var cum = rows.filter(function (r) { return r.key !== "random"; }).map(function (r) {
      return {
        label: r.key === "plan" ? "원안" : r.key === "improved" ? "개선안" : r.key === "hold20" ? "20일/-10%" : "코스피",
        value: r.cum, text: pct(r.cum, 1),
        color: r.key === "improved" ? "#23d18b" : r.key === "kospi" ? "#4a9eff" : r.key === "plan" ? "#ff5a6a" : "#f5b83d"
      };
    });
    var mdd = rows.filter(function (r) { return r.key !== "random"; }).map(function (r) {
      return {
        label: r.key === "plan" ? "원안" : r.key === "improved" ? "개선안" : r.key === "hold20" ? "20일/-10%" : "코스피",
        value: r.mdd, text: pct(r.mdd, 1), color: "#ff8a5a"
      };
    });
    drawBars("chartCum", cum, { diverging: true, aria: "2년 누적 수익률 비교" });
    drawBars("chartMdd", mdd, { diverging: false, aria: "최대 낙폭 비교", posColor: "#ff8a5a", negColor: "#ff8a5a" });
    drawLine("chartLine");
  }

  /* ------------------------------------------------------------------ *
   * 11. 부팅
   * ------------------------------------------------------------------ */
  function renderAll() {
    if (!D.meta) {
      document.getElementById("marketBox").innerHTML = '<div class="card"><div class="empty">데이터(data.js)를 읽지 못했습니다.</div></div>';
      return;
    }
    renderHeader();
    renderMarket();
    renderCompare();
    renderPicks();
    renderTrackB();
    renderMorning();
    renderBacktest();
    renderRules();
    renderFoot();
    window.requestAnimationFrame(drawCharts);
  }

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      if ($("#app").classList.contains("on")) drawCharts();
    }, 140);
  });

  function boot() {
    bindLock();
    initTheme();
    bindTabs();
    var authed = false;
    try { authed = sessionStorage.getItem(AUTH_KEY) === "1"; } catch (e) { authed = false; }
    if (authed) showApp();
    else {
      setMsg("4자리 입장 번호를 입력하세요", false);
      paintDots();
      try { $('.keypad button[data-key="1"]').focus({ preventScroll: true }); } catch (e) {}
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
