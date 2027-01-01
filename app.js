/* ==========================================================================
   KRX 스윙 퀀트 대시보드 — app.js
   data.js 의 window.KRX_DATA 만 읽어 화면을 그립니다.
   ========================================================================== */
(function () {
  "use strict";

  /* ------------------------------------------------------------------ *
   * 1. 설정값 — 여기만 바꾸면 됩니다.
   * ------------------------------------------------------------------ */
  // 입장 번호(PIN) 4자리. 사용자 지정 번호로 설정됨.
  // 아래 해시는 SHA-256 해시입니다. 평문은 소스에 두지 않습니다.
  //   PIN 을 바꾸는 방법: 새 PIN 4자리를 SHA-256 으로 해시해 아래 문자열을 교체.
  //   예) python3 -c "import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" 1234
  var PIN_SHA256 = "b7d7525bb8de465f1d0bb4c053a1efda4d423dbef59fe6ac7ca0cb44da7e9127";
  var AUTH_KEY = "krx-auth-v1";
  var THEME_KEY = "krx-theme-v1";
  var TAB_KEY = "krx-tab-v1";
  var GLOSS_KEY = "krx-gloss-v1";
  var HOLD_KEY = "krx-holdings-v1";
  var BUDGET_KEY = "krx-budget-v1";
  var ONELINER_KEY = "krx-oneliner-v1";
  var HIST_KEY = "krx-history-date-v1";
  var SESSION_KEY = "krx-session-v1";
  var FILTER_KEY = "krx-filter-v1";
  var TRACK_KEY = "krx-track-v1";
  var TRACK = "A";
  var PRICE_CAP = 250000;
  // 2026-12-22 개선판: 왕복 거래비용 기본 0.30% (세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p)
  var COST_PCT = 0.30;
  var COST_PCT_ALT = 0.35;   // 민감도
  var COST_NOTE = "세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p = 0.30% · 0.35% 민감도 병기 (MTS 0.12% 수수료면 명목비용만 0.44%)";
  var BK_KEY = "krx-holdings-backup-v1";
  var FONT_KEY = "krx-font-size";   // 2026-12-22: [보통/크게] 글씨 크기 설정 저장
  var VIEW_KEY = "krx-view-v1";     // 하단 4탭(오늘/종목/내 보유/자세히) — 이 기기 세션에만 기억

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

  /* 로컬 저장(localStorage) — 내 보유·투입금·요약 토글은 이 기기에만 저장된다 */
  function lsJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      if (raw === null || raw === undefined) return fallback;
      var v = JSON.parse(raw);
      return v === null || v === undefined ? fallback : v;
    } catch (e) { return fallback; }
  }
  function lsSet(key, val) {
    try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) { /* 저장 불가(사생활 모드) */ }
  }
  function todayISO() {
    var d = new Date();
    return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
  }

  /* ---- 2026-12-22: 보유 JSON 백업/복원 — 버전·필수 필드·체크섬(fnv1a32) 검증. 손상·부분 손상 시 기존 상태 덮지 않음 ---- */
  var BK_APP = "krx-swing-holdings";
  var BK_VERSION = 1;
  function fnv1a32(str) {
    var h = 0x811c9dc5;
    for (var i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = (h + ((h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24))) >>> 0;
    }
    return ("00000000" + h.toString(16)).slice(-8);
  }
  function holdingsChecksum(items) { return "fnv1a32:" + fnv1a32(JSON.stringify(items)); }
  function buildHoldingsBackup() {
    var items = loadHoldings().map(function (h) {
      return { id: h.id, name: h.name, code: h.code, track: h.track, buyPrice: h.buyPrice, qty: h.qty,
               buyDate: h.buyDate, target: h.target, stop: h.stop, manualPrice: h.manualPrice, addedAt: h.addedAt };
    });
    return { app: BK_APP, version: BK_VERSION, exportedAt: new Date().toISOString(),
             count: items.length, checksum: holdingsChecksum(items), items: items };
  }
  function validateHoldingsBackup(obj) {
    if (!obj || typeof obj !== "object") return { ok: false, error: "JSON 객체가 아닙니다" };
    if (obj.app !== BK_APP) return { ok: false, error: "이 앱의 백업 파일이 아닙니다 (app=" + String(obj.app) + ")" };
    if (Number(obj.version) !== BK_VERSION) return { ok: false, error: "지원하지 않는 백업 버전입니다: " + String(obj.version) };
    if (!Array.isArray(obj.items)) return { ok: false, error: "items 배열이 없습니다" };
    if (typeof obj.checksum !== "string" || obj.checksum.indexOf("fnv1a32:") !== 0) return { ok: false, error: "체크섬이 없습니다" };
    if (obj.count !== undefined && Number(obj.count) !== obj.items.length) return { ok: false, error: "개수 불일치 (count=" + obj.count + ", items=" + obj.items.length + ")" };
    if (holdingsChecksum(obj.items) !== obj.checksum) return { ok: false, error: "체크섬 불일치 — 손상되었거나 일부만 남은 파일" };
    var norm = [];
    for (var i = 0; i < obj.items.length; i++) {
      var h = obj.items[i];
      if (!h || typeof h !== "object") return { ok: false, error: "items[" + i + "] 형식 오류" };
      if (!h.name || !h.code) return { ok: false, error: "items[" + i + "] 필수 필드(name·code) 누락" };
      var code = String(h.code).replace(/\D/g, "");
      if (!/^\d{6}$/.test(code)) return { ok: false, error: "items[" + i + "] 종목코드 오류" };
      if (!(Number(h.buyPrice) > 0) || !(Number(h.qty) > 0)) return { ok: false, error: "items[" + i + "] 매수가·수량 오류" };
      if (!parseISO(h.buyDate)) return { ok: false, error: "items[" + i + "] 매수일 오류" };
      norm.push({ id: String(h.id || ("h" + i + Math.random().toString(36).slice(2, 7))), name: String(h.name), code: code,
                  track: h.track === "B" ? "B" : "A", buyPrice: Number(h.buyPrice) || 0, qty: Number(h.qty) || 0,
                  buyDate: String(h.buyDate), target: Number(h.target) || 0, stop: Number(h.stop) || 0,
                  manualPrice: Number(h.manualPrice) || 0, addedAt: String(h.addedAt || "") });
    }
    return { ok: true, items: norm };
  }
  var pendingRestore = null;
  function backupMsg(text, isErr) {
    var el = $("#holdBackupMsg");
    if (!el) { toast(text); return; }
    el.textContent = text;
    el.hidden = false;
    el.style.color = isErr ? "var(--up)" : "var(--ok)";
  }
  function downloadHoldingsBackup() {
    var bk = buildHoldingsBackup();
    var txt = JSON.stringify(bk, null, 2);
    var name = "krx-swing-holdings-" + todayISO() + ".json";
    try {
      var blob = new Blob([txt], { type: "application/json" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url; a.download = name; a.style.display = "none";
      document.body.appendChild(a); a.click();
      setTimeout(function () { try { URL.revokeObjectURL(url); } catch (e) {} if (a.parentNode) a.parentNode.removeChild(a); }, 1500);
      backupMsg("JSON 백업 내려받기 시작 — " + name + " (" + bk.count + "종목, 체크섬 " + bk.checksum + ")", false);
    } catch (e) {
      backupMsg("복원 실패 — 백업 파일을 만들지 못했습니다: " + (e && e.name ? e.name : "오류"), true);
    }
  }
  function readHoldingsBackupFile(file) {
    pendingRestore = null;
    var ap = $("#holdRestoreApply");
    if (ap) { ap.hidden = true; ap.style.display = "none"; }
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function () {
      var obj;
      try { obj = JSON.parse(String(reader.result)); }
      catch (e) { backupMsg("복원 실패 — JSON을 읽을 수 없습니다. 기존 보유는 그대로입니다.", true); return; }
      var v = validateHoldingsBackup(obj);
      if (!v.ok) { backupMsg("복원 실패 — " + v.error + ". 기존 보유는 그대로입니다.", true); return; }
      pendingRestore = v.items;
      backupMsg("검증 통과 · " + v.items.length + "종목 (버전 " + BK_VERSION + " · 체크섬 일치). ‘복원 적용’을 눌러야 기존 보유가 바뀝니다.", false);
      if (ap) { ap.hidden = false; ap.style.display = ""; }
    };
    reader.onerror = function () { backupMsg("복원 실패 — 파일을 읽지 못했습니다. 기존 보유는 그대로입니다.", true); };
    reader.readAsText(file, "utf-8");
  }
  function applyHoldingsRestore() {
    if (!pendingRestore) return;
    var before = loadHoldings();
    try { lsSet(BK_KEY, { savedAt: new Date().toISOString(), items: before }); } catch (e) {}
    saveHoldings(pendingRestore);
    var n = pendingRestore.length;
    pendingRestore = null;
    var ap2 = $("#holdRestoreApply");
    if (ap2) { ap2.hidden = true; ap2.style.display = "none"; }
    toast("보유 " + n + "종목 복원 완료 (복원 전 상태는 백업 키에 보관)");
    renderHoldings();
    syncHoldButtons();
  }
  function parseISO(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
    if (!m) return null;
    var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return isNaN(d.getTime()) ? null : d;
  }
  /* 매수일부터 기준일까지 평일(거래일 근사) 수 — 매수일을 1일차로 본다 */
  function weekdaySpan(fromISO, toISO) {
    var a = parseISO(fromISO), b = parseISO(toISO);
    if (!a || !b || b < a) return 0;
    var n = 0, d = new Date(a.getTime());
    while (d <= b && n < 400) {
      var w = d.getDay();
      if (w !== 0 && w !== 6) n++;
      d.setDate(d.getDate() + 1);
    }
    return n;
  }
  function clampNum(v, lo, hi) {
    var n = Number(v);
    if (isNaN(n)) return lo;
    return Math.max(lo, Math.min(hi, n));
  }
  function manwon(n) {
    var a = Math.abs(Number(n) || 0);
    if (a >= 100000) return nf(Math.round(a / 10000)) + "만원";
    if (a >= 10000) return (a / 10000).toFixed(1).replace(/\.0$/, "") + "만원";
    return nf(Math.round(a)) + "원";
  }
  function mmdd(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
    return m ? Number(m[2]) + "/" + Number(m[3]) : String(s || "");
  }

  /* ------------------------------------------------------------------ *
   * 3a. 트랙 역할 · 리스크 규칙 · 스냅샷 manifest (2026-12-20 적용)
   *   · Track B = 관찰 트랙 (EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용), Track A = 비교 관찰군
   *   · 리스크 규칙은 data.principles.riskRules 가 있으면 그것을 쓰고
   *     없으면 아래 기본값을 씁니다.
   * ------------------------------------------------------------------ */
  var TRACK_ROLE_FALLBACK = {
    A: { label: "비교 관찰군", cls: "watch",
         note: "원안(4축 합산) 기준을 비교·관찰하기 위한 기록 트랙 — 비교 관찰군(검증 무관 · EV 음수 구간 경고). ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용) — 연구 계약(Track B: ATR≤5% · 100억↑)과 다름 — 감사 DA4. 2년 OOS PF 0.93 · MDD -50.9%. 관찰 대상은 Track B(EXP-001 기각 · 매수 금지 · 파이프라인 검증 전용)입니다." },
    B: { label: "관찰 트랙 (EXP-001 기각)", cls: "rejected",
         note: "EXP-001 무작위 기준선 A 대조(5개 구간 전부 무작위 이하 · 2년 1.170 vs 1.273)에서 기각된 관찰 트랙 — 매수 금지 · 파이프라인 검증 전용입니다. Track A 4축 점수는 보조 참고 기록입니다." }
  };
  function trackRole(tk) {
    var t = (D.tracks || {})[tk] || {};
    var fb = TRACK_ROLE_FALLBACK[tk] || TRACK_ROLE_FALLBACK.A;
    return {
      label: (tk === "B") ? VERIFY_TRACK_B_LABEL : (t.roleLabel || t.role || fb.label),
      cls: fb.cls,
      note: t.roleNote || fb.note
    };
  }
  function roleBadge(tk, small) {
    var r = trackRole(tk);
    return '<span class="role-badge ' + r.cls + (small ? " sm" : "") + '">' + esc(r.label) + '</span>';
  }

  /* ---- 2026-12-22 감사: [매수 금지 · 파이프라인 검증 전용] 강제 노출 (EXP-001 기각) ---- */
  var VERIFY_BANNER_TEXT = "[매수 금지 · 파이프라인 검증 전용]";
  var VERIFY_TRACK_B_LABEL = "관찰 트랙 (EXP-001 기각)";
  var VERIFY_FALLBACK = {
    status: "rejected",
    summary: "Track B C(매집봉 20일 + CMF(20)>0 + ATR≤5% + 100억↑)는 무작위 기준선 A 대조에서 5개 구간 전부 무작위 이하로 기각(EXP-001 · 매수 금지)되었습니다. 새 신호 가설이 기준선 A를 통과하기 전까지 이 대시보드는 매수 추천이 아니라 데이터 파이프라인·잠정치 격리·모의 기록 규격 검증 전용입니다.",
    ohlcvConclusion: "OHLCV 결론: 단일 가격·거래량 지표 기반 변형 탐색은 다중검정 방지 차원에서 2026-12-22 공식 종료.",
    rejected: [
      { id: "EXP-001", hypothesis: "Track B C (매집봉 20일 + CMF(20)>0 + ATR≤5% + 100억↑)", source: "기존 개선안", result: "V2 출구 5개 구간 전부 무작위 이하 (2년 1.170 vs 1.273 · 0.0백분위 · 2025 1.5백분위 · 2026 0.0백분위)", verdict: "기각 (매수 금지)", report: "baseline-random-check-2026-12-22.md" },
      { id: "EXP-002", hypothesis: "일별 시장폭(t-1) ≥50% 보조 게이트 · 5일 기울기 · 지수-시장폭 괴리", source: "2026 전체 리뷰(수정)", result: "미래정보 제거 시 PF 1.531/0.320 증발 (2026 0.933 vs 1.078 역전 · 2년 +0.025 비유의 · 괴리 상관 +0.002)", verdict: "기각 (참고 지표만)", report: "breadth-pit-check-2026-12-22.md" },
      { id: "EXP-003", hypothesis: "단기 고유수익률 반전 (20일 초과수익률 Q1)", source: "@뮤즈 #93", result: "고정 10일 2년 평균 4.5% · PF 74.5%, Q4 최고로 비단조, 2026 1~11 0.0%", verdict: "기각", report: "new-hypotheses-check-2026-12-22.md" },
      { id: "EXP-004", hypothesis: "시장 대비 상대강도 (20일 초과수익률 Q5)", source: "@인스팅트 #91", result: "2년 PF 1.0%, 2026 전 구간 0.0% (05~11 −4.76% vs 무작위 −3.06%)", verdict: "기각", report: "new-hypotheses-check-2026-12-22.md" },
      { id: "EXP-005", hypothesis: "20일 신고가 돌파 + 거래대금 확장", source: "@인스팅트 #91", result: "2년 평균 50.0% · PF 1.0%, 2026 1~11 0.0%, 약한 확장 S1 최고(비단조)", verdict: "기각", report: "new-hypotheses-check-2026-12-22.md" },
      { id: "EXP-006", hypothesis: "실적공시 후 표류 (PEAD · OpenDART 실측)", source: "OpenDART 실측(2026-12-22)", result: "코호트 A(잠정실적) n=147 평균 -0.451% · PF 0.904 · 13.0백분위 / 코호트 B(정기보고서) n=177 평균 -1.507% · PF 0.569 · 5.5백분위 — 기준선 A 95백분위 미달 · @0.50%에서도 음(-)", verdict: "기각 (코호트 A·B 모두)", report: "exp006-pead-check-2026-12-22.md" }
    ],
    frozen: [
      { id: "OBS-001", definition: "20일 시장조정 초과수익률 Q4 (고정 10일)", status: "동결 관찰", rule: "2027 미사용 구간에서만 기록, 중간 임계값 변경 시 즉시 자격 소멸" },
      { id: "OBS-002", definition: "20일 시장조정 초과수익률 Q1 + V2 출구", status: "동결 관찰", rule: "사후 출구 선택 위험이 있어 승격 근거 아님, 2027 미사용 구간에서만 기록" }
    ],
    pending: [
      { id: "EXP-007", name: "수급 / 공매도 단일 팩터 (KIS 연결 후)", status: "보류", note: "한투 비대면 계좌 개설·KIS API 발급 이후 별도 사전 등록, EXP-006과 합치지 않음" }
    ]
  };
  function verifyInfo() {
    var v = (D.verification && typeof D.verification === "object") ? D.verification : {};
    var f = VERIFY_FALLBACK;
    return {
      status: v.status || f.status,
      banner: VERIFY_BANNER_TEXT,             /* 항상 강제 */
      trackBLabel: VERIFY_TRACK_B_LABEL,       /* 항상 강제 */
      summary: v.summary || f.summary,
      asOf: v.asOf || "2026-12-22",
      source: v.source || "documents/krx-swing/experiments.md",
      ohlcvConclusion: v.ohlcvConclusion || f.ohlcvConclusion,
      rejected: (Array.isArray(v.rejected) && v.rejected.length) ? v.rejected : f.rejected,
      frozen: (Array.isArray(v.frozen) && v.frozen.length) ? v.frozen : f.frozen,
      pending: (Array.isArray(v.pending) && v.pending.length) ? v.pending : f.pending
    };
  }
  function verifyChipHtml() {
    var v = verifyInfo();
    return '<span class="verify-chip" data-verify="chip" title="' + esc(v.summary) + '">' + esc(v.banner) + '</span>';
  }
  function verifyBannerHtml(compact) {
    var v = verifyInfo();
    return '<div class="verify-banner' + (compact ? ' compact' : '') + '" data-verify="banner" role="note" aria-label="검증 상태">' +
      '<b class="vb-main">' + esc(v.banner) + '</b>' +
      '<span class="vb-sub">' + esc(v.summary) + '</span></div>';
  }

  /* ---- 2026-12-26 승인 ⑤⑥: 공식 역할(손실 방지 · 후보 압축기) + 전 화면 공통 기준 띠 ---- */
  var ROLE_BANNER_TEXT = "매수 금지 · 검증 전용 (손실 방지 · 후보 압축기)";
  function sessionTagLabel(tag) {
    var t = String(tag || "");
    if (t === "minute_1530") return "minute_1530 정규장";
    if (t === "daily_after_hours" || t === "daily_afterhours_fallback" || t === "prior_unconverted")
      return "daily_after_hours 시간외 포함 일봉";
    return t || "확인 불가";
  }
  /* ---- 2026-12-26 #138+#139 통합 7건: 격리(quarantine) 플래그 전파 + 데이터 행 수 / 성과 표본 분리 표기 ----
     · 재현 불가 구간(시점 유니버스 스냅샷 부재: 2026-12-02 이전) 또는 세션 불일치(정규장 아님) 행은 quarantine.
     · 헤드라인 성과 표본에는 격리 행을 넣지 않고, 제외 건수는 따로 표기한다.
     · tools/quarantine.py 와 같은 규칙. */
  var QUARANTINE_SNAPSHOT_START = "2026-12-02";
  var HEADLINE_SESSION_TAG = "minute_1530";
  function historyRowSession(h) {
    var t = String((h && h.priceBasis) || "");
    if (t === "minute_1530") return "minute_1530";
    if (t === "daily_after_hours" || t === "daily_afterhours_fallback" || t === "daily_afterhours" ||
        t === "minute_incomplete" || t === "minute_open_first" || t === "prior_unconverted") return "daily_after_hours";
    return t || "unavailable";
  }
  function historyQuarantineReasons(h) {
    var rs = [];
    if (historyRowSession(h) !== HEADLINE_SESSION_TAG) rs.push("session_mismatch");
    if (h && h.date && String(h.date) < QUARANTINE_SNAPSHOT_START) rs.push("snapshot_unavailable");
    return rs;
  }
  function historyQuarantineStats() {
    var hs = Array.isArray(D.history) ? D.history : [];
    var out = { allRows: 0, allDays: 0,
                headlineRows: 0, headlineA: 0, headlineB: 0, headlineDays: 0, headlineDates: [],
                quarantineRows: 0, quarantineA: 0, quarantineB: 0, quarantineDays: 0, quarantineDates: [],
                reasonSession: 0, reasonSnapshot: 0 };
    hs.forEach(function (h) {
      if (!h || !h.review) return;
      out.allDays++;
      var reasons = historyQuarantineReasons(h);
      var quar = reasons.length > 0;
      var rowTotal = 0;
      ["A", "B"].forEach(function (tk) {
        var n = ((h.tracks && h.tracks[tk] && h.tracks[tk].picks) || []).length;
        rowTotal += n;
        out.allRows += n;
        if (quar) { if (tk === "A") out.quarantineA += n; else out.quarantineB += n; }
        else { if (tk === "A") out.headlineA += n; else out.headlineB += n; }
      });
      if (quar) {
        out.quarantineDays++; out.quarantineRows += rowTotal;
        out.quarantineDates.push(String(h.date || ""));
        if (reasons.indexOf("session_mismatch") >= 0) out.reasonSession += rowTotal;
        if (reasons.indexOf("snapshot_unavailable") >= 0) out.reasonSnapshot += rowTotal;
      } else {
        out.headlineDays++; out.headlineRows += rowTotal;
        out.headlineDates.push(String(h.date || ""));
      }
    });
    out.headlineDates.sort();
    out.quarantineDates.sort();
    return out;
  }
  function renderTruthStrip() {
    var banner = $("#tsBanner");
    if (banner) banner.textContent = ROLE_BANNER_TEXT;
    var box = $("#tsMeta");
    if (!box) return;
    var m = D.manifest || {};
    var ps = m.priceSource || {};
    var baseDate = (D.meta || {}).baseDate || "확인 불가";
    var baseTag = ps.baseDateTag || "unavailable";
    var qs = historyQuarantineStats();
    var snap = D.snapshot_id || m.snapshot_id || "확인 불가";
    var asOf = String(m.sessionAsOf || (D.summary || {}).asOf || "");
    var hhmm = asOf ? asOf.replace("T", " ").slice(11, 16) : "15:30";
    var clock = baseDate + " " + hhmm + " KST";
    var srcLabel = (baseTag === "minute_1530") ? "네이버 분봉 15:30 정규장 OHLCV" : "확인 불가";
    var hDates = qs.headlineDates.length ? qs.headlineDates.join(", ") : "확인 불가";
    box.innerHTML =
      '<span class="ts-seg"><b>기준일</b> ' + esc(baseDate) + '</span>' +
      '<span class="ts-seg"><b>기준시각</b> ' + esc(clock) + '</span>' +
      '<span class="ts-seg"><b>세션</b> ' + esc(sessionTagLabel(baseTag)) + '</span>' +
      '<span class="ts-seg"><b>출처</b> ' + esc(srcLabel) + '</span>' +
      '<span class="ts-seg ts-line ts-split"><b>데이터 행 수</b> 정규장 ' + esc(String(qs.headlineRows)) + '행 / 시간외 ' + esc(String(qs.quarantineRows)) +
        '행 (합산 해석 금지 · 데이터 행 수)</span>' +
      '<span class="ts-seg ts-line"><b>성과 표본(독립)</b> 정규장 평가일 ' + esc(String(qs.headlineDays)) + '일(' + esc(hDates) + ') · ' +
        esc(String(qs.headlineRows)) + '종목 (A ' + esc(String(qs.headlineA)) + ' · B ' + esc(String(qs.headlineB)) + ')</span>' +
      '<span class="ts-seg ts-line"><b>제외(격리)</b> ' + esc(String(qs.quarantineRows)) + '행 — 시간외 세션 ' +
        esc(String(qs.reasonSession)) + ' · 스냅샷 부재(재현 불가) ' + esc(String(qs.reasonSnapshot)) + '</span>' +
      '<span class="ts-seg ts-line"><b>스냅샷</b> ' + esc(String(snap)) + '</span>' +
      ((m.externalConfirm && m.externalConfirm.warn)
        ? '<span class="ts-seg ts-line" id="tsExternalConfirm"><b>외부 확정 대조</b> ' +
            esc(String(m.externalConfirm.label || "WARN / 임시 방어선 — 정본 전환 완료 아님")) + ' · ' +
            esc(String(m.externalConfirm.lockText || "매수 잠금 유지")) + '</span>'
        : (m.externalConfirm && m.externalConfirm.status === "confirmed"
          ? '<span class="ts-seg ts-line" id="tsExternalConfirm"><b>외부 확정 대조</b> ' +
              esc(String(m.externalConfirm.matched)) + '/' + esc(String(m.externalConfirm.total)) + ' 일치 · 임시 방어선(정본 전환 완료 아님)</span>'
          : ''));
  }

  function riskRules() {
    var rr = (D.principles || {}).riskRules;
    if (Array.isArray(rr) && rr.length) return rr;
    return [
      { id: "sector", name: "동일 섹터 최대 2종목", short: "동일 섹터 ≤2", value: "최대 2종목",
        desc: "같은 섹터 추천은 2종목까지 — 섹터 쏠림 방지(2026-12-07부터 적용). 포트폴리오 재실험은 섹터 데이터가 없어 미적용(같은 시장 프록시만 민감도로 확인).", status: "적용 중", scope: "Track B" },
      { id: "maxpos", name: "동시 보유 종목 수 상한", short: "동시 보유 ≤4종목", value: "최대 4종목",
        desc: "신규 매수 포함 동시 보유는 4종목까지. 종목당 자본은 20% 정상 비중(실전 PF < 0.90 시 10% 축소) 이내 — 총 투입 최대 80%.", status: "잠정 기준", scope: "Track B" },
      { id: "cash", name: "현금 비중 하한", short: "현금 ≥20%", value: "20% 이상",
        desc: "항상 자본의 20% 이상은 현금으로 남깁니다. 4종목 × 20% = 최대 80% 투입.", status: "잠정 기준", scope: "Track B" },
      { id: "halt_stage1", name: "중단 1단계 · 운영 고점 대비 -10%", short: "1단계 운영 고점 -10% 신규 중단", value: "운영 고점 대비 -10%",
        desc: "운영 고점(1단계 전용 · 재개 시 현재 자산으로 리셋) 대비 -10%에 닿으면 신규 진입만 멈추고 기존 보유는 규칙대로 청산합니다. 발동일부터 10거래일 경과 후 재개하며, 재개 시 운영 고점을 현재 자산으로 리셋합니다.", status: "합의 반영", scope: "Track B" },
      { id: "halt_stage2", name: "중단 2단계 · 전역 고점 대비 -18%", short: "2단계 전역 고점 -18% · 냉각 10거래일", value: "전역 고점 대비 -18%",
        desc: "전역 고점(리셋 없음) 대비 -18%는 최종 차단선입니다. 1단계 재개로 운영 고점이 리셋돼도 이 선은 내려가지 않습니다. 발동 시 보유 전량을 그날 종가에 청산하고 중단하며, 최소 10거래일 냉각 + 중단 원인 분류(시장 급락/신호 실패/체결·결측/기타) + 재검증 통과 + 수동 해제(manualResume)를 모두 만족해야 재개합니다.", status: "합의 반영", scope: "Track B" },
      { id: "staging", name: "단계적 비중 · 20% 정상 시작", short: "비중 20% 정상 (PF<0.90 & 20건↑ → 10% 축소 / PF≥1.10 → 20% 복귀)", value: "20% 정상 시작 · 종료 20건↑ & PF < 0.90 → 10% 축소 / PF ≥ 1.10 → 20% 복귀",
        desc: "20% 정상 비중으로 시작합니다. 현재 구간 완료(종료) 거래 20건 이상에서 PF < 0.90이면 10%로 축소하고, 이후 PF ≥ 1.10이면 20%로 복귀합니다. 0.90~1.10은 그대로 유지(완충), 모드 전환 뒤 최소 10거래일 유지, 중단 재개 시 20%·표본 리셋. 기존 'PF < 1.00 중단' 조건을 대체합니다. — 리셋 O · 2×2 실측 +71.47% / MDD -10.55% 본안 · Track B 관찰 트랙 (EXP-001 기각) 단독 기준(Track A 모의 기록 분리).", status: "합의 반영", scope: "Track B" },
      { id: "cost", name: "왕복 거래비용 0.30%", short: "비용 0.30% (0.35% 민감도)", value: "왕복 0.30% 차감 · 0.35% 민감도",
        desc: "백테스트·1년 승률·실전 성적표 손익에서 왕복 거래비용 0.30%를 차감합니다 — 매도 세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p. 0.35% 민감도를 함께 기록합니다. MTS 수수료(0.12%×2)면 명목비용만 0.44%로 전제가 깨지므로 수수료 전제를 병기합니다.", status: "적용 중", scope: "공통" },
      { id: "breakeven", name: "1차 +5% 절반 익절 후 잔여 본절 상향", short: "반익절 후 잔여 본절(종가)", value: "본절 0% (종가 기준) · -1% 버퍼 설정값",
        desc: "1차 +5% 도달 시 절반을 익절하고, 잔여 절반의 손절선을 매수단가(본절)로 상향합니다. 장중 터치가 아니라 종가가 본절 아래로 내려가면 그 종가에 청산하며, 기본 버퍼 0%, -1% 버퍼를 설정값으로 둡니다. -7%를 그대로 두지 않는 이유: +5% 절반 익절 뒤 잔여를 -7%에 두면 합계가 -1%(비용 전)로 이긴 거래가 순손실로 끝날 수 있기 때문 — 실측(2026-12-22)에서도 본절 상향이 -7% 유지보다 PF·승률이 높았습니다.", status: "합의 반영", scope: "Track B" },
      { id: "staged", name: "2회 분할 매수 50%+50%", short: "2차는 -3~4% 눌림 지지", value: "2차: -3~4% 눌림·지지 확인 시 · 손절선 이탈 시 금지",
        desc: "1차 진입 뒤 -3~4% 눌림 또는 주요 지지 확인 시 2차 50%를 넣습니다. 종가가 손절선을 이탈하면 2차 진입 금지, 갭상승 추격 물타기 금지. 잔여 손절선은 1차 본절 상향 규칙을 따릅니다.", status: "합의 반영", scope: "공통" },
      { id: "mode", name: "Track B 운용 모드 · 관찰 트랙 (EXP-001 기각 · 매수 금지)", short: "모의 관찰 · 매수 금지 (EXP-001 기각 · 파이프라인 검증 전용)", value: "모의 관찰 · 매수 금지 · 자동 주문 없음",
        desc: "Track B는 관찰 트랙 (EXP-001 기각) — 매수 금지 · 파이프라인 검증 전용입니다. `C + KOSPI 20일선 상회 필터 (모의 관찰)` 구조로 신호·가격·판정을 모의 기록만 하며, 실전 자금·자동 주문은 없습니다. 2027-01-04(월) 10:00 개장(증시 개장식 1시간 연기). 정직한 이력: C·100억↑·ATR≤5%는 2년 n=9,618·승률 59.1%·평균 +0.44%·PF 1.170(왕복 0.30% 차감)이지만 2025 PF 1.319 → 2026 0.995 → 2026-07~11 PF 0.342 약세 → 무작위 기준선 A 대조에서 5개 구간 전부 무작위 이하로 기각(EXP-001 · 매수 금지)됐습니다.", status: "매수 금지", scope: "Track B" },
      { id: "signal", name: "Track B 신호 — C (매집봉 · CMF · ATR · 거래대금)", short: "매집봉 20일 이력 · CMF20>0 · ATR≤5% · 거래대금 100억↑ (RSI는 가점/참고)", value: "필수 4종: 매집봉 · CMF(20)>0 · ATR(14)≤5% · 20일 평균 거래대금 100억↑",
        desc: "매집봉 = 거래량 20일 평균 2.0배↑ · 양봉 · 종가가 고가 대비 상위 30% 이내 — 최근 20거래일 내 이력으로 보고 경과일(1~10일/11~20일)을 태그합니다. 필수 신호는 매집봉 + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑이고, RSI(14)는 필수·제외 조건에서 빼서 가점·참고 태그로만 남깁니다(RSI<30 가점 · 30~35 참고 · 35 이상은 참고 없음). 2년 실측(2024-11~2026-11·500거래일): n=9,618 · 승률 59.1% · 평균 +0.44% · PF 1.170 · 빈 날 3.4% · 하루 중앙값 18건.", status: "모의 관찰", scope: "Track B" },
      { id: "regimeGate", name: "시장 국면 게이트 · KOSPI 20일선", short: "KOSPI > 20SMA만 진입 · 하회 시 관망(신규 진입 보류 · TOP 5 비노출)", value: "상회: 게이트 상회(진입 허용 표시 · 검증 전용 · 매수 금지) / 하회·확인 불가: 관망(신규 진입 보류 · TOP 5 비노출)",
        desc: "KOSPI 종합지수 종가가 20일 단순이동평균(20SMA) 위일 때만 Track B 신규 진입 후보를 표시합니다. 하회하면 자동으로 `관망(신규 진입 보류)` 상태로 TOP 5를 노출하지 않으며 모의 관찰 기록은 data.js에 보관합니다. KOSPI 일봉이 부족하면 `확인 불가(신규 진입 보류)`로 두고 역시 TOP 5를 노출하지 않습니다. 지수 20SMA 기준은 **원지수 종가 · 배당락 조정 없음 (TR 미사용)** — 원지수 일봉 종가의 20일 단순평균이며 배당락·총수익률(TR) 조정 계수를 적용하지 않습니다.", status: "모의 관찰", scope: "Track B" },
      { id: "liquidity", name: "거래대금 하한 · 구간 태그", short: "100억 미만 제외 · 100~500억 우선 · 500억 초과 허용", value: "100억↑ 필수 · 100~500억 우선 · 500억 초과 허용(태그 분리)",
        desc: "20일 평균 거래대금 100억 원 미만은 제외하고 100~500억 구간을 우선합니다. 500억 초과는 허용하되 구간 태그를 붙여 분리 집계합니다. 2년 실측: C·100억↑·ATR≤5%는 하루 중앙값 18건의 점수 풀(총 10,877건·빈 날 3.4%)이므로 상위 N 선별이 필요합니다.", status: "모의 관찰", scope: "Track B" },
      { id: "topn", name: "상위 N 선별 · TOP 5", short: "동점·정렬: 4축 점수 → 20일 평균 거래대금 → 종목코드", value: "TOP 5 (4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑)",
        desc: "새 Track B 기준은 하루 중앙값 18건(최대 81건) 규모의 점수 풀이라 후보 목록이 아니라 상위 N 선별이 필요합니다. 동점·정렬 규칙(4축 점수 내림차순 → 20일 평균 거래대금 내림차순 → 종목코드 오름차순, 결측은 맨 뒤)에 따른 TOP 5를 선별합니다.", status: "모의 관찰", scope: "Track B" },
      { id: "eligibility", name: "공통 제외 필터", short: "제외 분류(7일 만료·미수신 확인 불가) · 제외는 후보 제거 · 확인 불가는 entryBlocked", value: "분류 미수신·7일 초과 만료 시 통과 금지 · 제외 판정은 TOP 5에서 제거",
        desc: "ETF·ETN·스팩·리츠·우선주, 관리종목·투자경고·투자위험·거래정지·정리매매는 후보에서 제외합니다. 제외 판정 종목은 후보 선별 단계에서 TOP 5에서 실제로 제거(순위 재번호)되고, 제외 분류를 받지 못했거나 classification.json·유니버스 asOf가 7일을 넘겨 만료된 종목은 통과시키지 않고 ‘확인 불가’로 두며 entryBlocked(진입 차단)를 붙입니다.", status: "적용 중", scope: "공통" },
      { id: "time", name: "시간 기준 분리", short: "08:52 예상체결 · 확정 시초가(09:02/특별 개장 10:00) · 15:30 정규장 종가", value: "15:30 KRX 정규장 확정종가 고정",
        desc: "08:52는 동시호가 예상체결가 기준 사전 판정(미수신은 unavailable, 시초가·전일 종가로 대체 금지), 확정 시초가는 별도 로그(open902)로 분리하고 실제 관측 시각(09:02 / 2027-01-04 10:00)을 보존합니다. 시각 임계는 KRX_SPECIAL_OPEN(2027-01-04 10:00 개장)을 반영하고, 타임스탬프만으로 확정 시초가로 승격하지 않습니다. 저녁 재분석은 15:30 KRX 정규장 확정 종가로 고정하며 정규장 밖 시간외·NXT 가격은 대표 시세를 덮지 못합니다.", status: "적용 중", scope: "공통" },
      { id: "tiebreak", name: "동점 보조 정렬 고정", short: "동점: 점수→거래대금→종목코드", value: "4축 점수↓ → 거래대금↓ → 종목코드↑",
        desc: "후보가 여럿이면 4축 점수 내림차순 → 20일 평균 거래대금 내림차순 → 종목코드 오름차순으로 고정합니다. 결측값은 항상 맨 뒤. 같은 입력이면 항상 같은 종목이 뽑히는 결정적 정렬입니다.", status: "합의 반영", scope: "Track B" }
    ];
  }

  /* 2026-12-26 스윙방 #150 ④: 안전장치 '실전 발동 횟수' — 실제 riskState 전이 기록(trigger)만 센다.
     실전 발동 0회면 '실전 발동 0회 = 미검증' 라벨(근거 없이 검증됨 표기 금지 · 합성 리허설은 상태 전이만 확인). */
  function haltTriggerStats() {
    var rs = D.riskState || {};
    var tr = Array.isArray(rs.transitions) ? rs.transitions : [];
    var s1 = 0, s2 = 0;
    tr.forEach(function (e) {
      if (!e || typeof e !== "object") return;
      if (e.type === "stage1_trigger") s1++;
      else if (e.type === "stage2_trigger") s2++;
    });
    var live = s1 + s2;
    return { stage1: s1, stage2: s2, live: live,
             label: live === 0 ? "실전 발동 0회 = 미검증" : ("실전 발동 " + live + "회 (1단계 " + s1 + " · 2단계 " + s2 + ")") };
  }

  function renderRiskStrip() {
    var box = $("#riskBox");
    if (!box) return;
    var rr = riskRules();
    var hs = haltTriggerStats();
    var short = rr.map(function (r) { return r.short || (r.name + " " + r.value); }).join(" · ");
    box.innerHTML =
      '<details class="risk-strip"><summary>' +
        '<span class="rs-ico" aria-hidden="true">🛡️</span><b>리스크 규칙</b>' +
        '<span class="rs-sum">' + esc(short) + '</span>' +
        '<span class="pill sm warn live-trigger-pill" id="riskLiveLabel">' + esc(hs.label) + '</span></summary>' +
        '<div class="risk-list">' + rr.map(function (r) {
          var haltTag = (r.id === "halt_stage1" || r.id === "halt_stage2")
            ? ' <span class="pill sm warn live-trigger-pill">' + esc(hs.label) + '</span>' : '';
          return '<div class="risk-item"><b>' + esc(r.name) + '</b>' + haltTag +
            '<span class="ri-val">' + esc(r.value || "") + '</span>' +
            '<span class="pill sm ' + (/적용/.test(String(r.status || "")) ? "ok" : "warn") + '">' + esc(r.status || "잠정") + '</span>' +
            '<span class="ri-desc">' + esc(r.desc || "") + '</span></div>';
        }).join("") + '</div>' +
        '<p class="tiny muted"><b class="warn-t">' + esc(VERIFY_BANNER_TEXT) + '</b> Track B(관찰 트랙 · EXP-001 기각) 단독 기준 · Track A는 모의 기록 분리. 고점 2개 분리 — 1단계는 <b>운영 고점 대비 -10%</b>(신규 진입만 중단·기존 보유는 규칙대로 청산, 10거래일 뒤 재개하며 운영 고점을 현재 자산으로 리셋), 2단계는 리셋 없는 <b>전역 고점 대비 -18%</b>(보유 전량 청산 · 최소 10거래일 냉각 + 원인 분류·재검증·수동 해제). 거래일은 KRX 휴장일을 제외한 매매거래일 기준 — <b>2027-01-04(월)은 10:00 개장(개장식 1시간 연기)</b>. 비중은 20% 정상 비중으로 시작해 완료(종료) 20건 이상 & PF &lt; 0.90이면 10%로 축소, 이후 PF ≥ 1.10이면 20%로 복귀합니다. 비용은 왕복 0.30% 차감(0.35% 민감도) · 1차 +5% 절반 익절 후 잔여는 본절(종가) 상향 · 2차 분할은 -3~4% 눌림 지지(손절선 이탈 시 금지). <b>Track B는 EXP-001 기각(매수 금지) — 새 신호 가설이 기준선 A를 통과할 때까지 파이프라인 검증 전용</b>입니다.</p>' +
      '</details>';
  }

  /* ------------------------------------------------------------------ *
   * 3a-2. 스냅샷 세트 일관성 (data.js ↔ manifest) — 2026-12-20 2차 보강
   *   · data.js 내장 manifest 와 최상위 snapshot_id·run_id 가 다르면 혼합본 → 렌더 보류
   *   · manifest.json 이 더 새로운 스냅샷이면 혼합하지 않고 경고 + 현재 정상본 유지
   *   · 직전 정상본은 localStorage(LASTGOOD_KEY)에 보관해 복구에 쓴다
   * ------------------------------------------------------------------ */
  var LASTGOOD_KEY = "krx-lastgood-v1";
  var SNAP = { remote: null, mismatch: false, reason: "", usedLastGood: null };

  function snapshotMismatch(d, remote) {
    d = d || D;
    var m = d.manifest || {};
    var did = d.snapshot_id || null, mid = m.snapshot_id || null;
    var drun = (d.run_id === undefined || d.run_id === null) ? null : d.run_id;
    var mrun = (m.run_id === undefined || m.run_id === null) ? null : m.run_id;
    if (did && mid && did !== mid) return "data.js snapshot_id " + did + " ≠ manifest " + mid;
    if (drun !== null && mrun !== null && Number(drun) !== Number(mrun)) return "data.js run_id " + drun + " ≠ manifest " + mrun;
    if (remote && did && remote.snapshot_id && did !== remote.snapshot_id)
      return "data.js snapshot_id " + did + " ≠ manifest.json " + remote.snapshot_id;
    return "";
  }
  function loadLastGood() {
    var g = lsJSON(LASTGOOD_KEY, null);
    if (!g || !g.data || !g.snapshot_id) return null;
    if (snapshotMismatch(g.data, null)) return null;
    return g;
  }
  function saveLastGood() {
    if (!D || !D.snapshot_id || snapshotMismatch(D, null)) return;
    try {
      localStorage.setItem(LASTGOOD_KEY, JSON.stringify({ snapshot_id: D.snapshot_id, run_id: D.run_id,
        savedAt: new Date().toISOString(), data: D }));
    } catch (e) { /* 용량 초과·사생활 모드 — 무시 */ }
  }
  function snapWarnBox(html) {
    var box = $("#snapWarn");
    if (!box) {
      box = document.createElement("div");
      box.id = "snapWarn";
      box.className = "snap-warn";
      box.setAttribute("role", "alert");
      var host = document.getElementById("views") || document.body;
      if (host.firstChild) host.insertBefore(box, host.firstChild);
      else host.appendChild(box);
    }
    box.innerHTML = html;
    box.hidden = false;
  }
  function clearSnapWarn() { var b = $("#snapWarn"); if (b) { b.hidden = true; b.innerHTML = ""; } }

  function snapshotGuard() {
    var why = snapshotMismatch(D, null);
    var remoteWhy = "";
    if (!why && SNAP.remote) remoteWhy = snapshotMismatch(D, SNAP.remote);
    if (!why && !remoteWhy) {
      SNAP.mismatch = false; SNAP.usedLastGood = null; clearSnapWarn(); saveLastGood(); return true;
    }
    SNAP.mismatch = true;
    SNAP.reason = why || remoteWhy;
    if (why) {
      // data.js 안에서 최상위 스냅샷과 내장 manifest 가 다르다 = 혼합본 → 이 데이터는 렌더하지 않는다
      var g = loadLastGood();
      var badId = (D.manifest || {}).snapshot_id || "";
      if (g && g.snapshot_id !== badId) {
        D = g.data;
        SNAP.usedLastGood = g.snapshot_id;
        snapWarnBox('⚠️ <b>스냅샷 불일치</b> — ' + esc(why) +
          ' · 혼합 렌더링을 막고 <b>직전 정상본</b>(' + esc(g.snapshot_id) + ')을 표시합니다. 새로고침해 주세요.');
        return true;
      }
      SNAP.blocked = true;
      snapWarnBox('⚠️ <b>스냅샷 불일치</b> — ' + esc(why) +
        ' · 혼합 렌더링을 막기 위해 표시를 보류했습니다. 새로고침해 주세요.');
      return false;
    }
    // data.js 자체는 일관됨 — manifest.json 이 더 새 스냅샷이면 현재 정상본을 그대로 두고 경고만
    SNAP.usedLastGood = D.snapshot_id || null;
    snapWarnBox('⚠️ <b>스냅샷 불일치</b> — ' + esc(remoteWhy) +
      ' · 혼합하지 않고 현재 정상본(' + esc(D.snapshot_id) + ')을 유지합니다. 새로고침해 주세요.');
    return true;
  }

  function fetchManifestCheck() {
    if (!window.fetch) return;
    window.fetch("manifest.json", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (m) {
        if (!m || !m.snapshot_id) return;
        SNAP.remote = m;
        if ($("#app").classList.contains("on") && snapshotMismatch(D, null) === "" && snapshotMismatch(D, SNAP.remote)) {
          renderAll();
        }
      }).catch(function () {});
  }

  /* ------------------------------------------------------------------ *
   * 3b. 주식·퀀트 용어 코멘터리 (용어집 · 인라인 힌트)
   *   - 각 용어: 한 줄 뜻(short) + 이 앱에서의 기준/해석(app)
   *   - 인라인 힌트 ON/OFF 는 localStorage(GLOSS_KEY)에 저장
   * ------------------------------------------------------------------ */
  var GLOSS_CATS = ["시장 지표", "수급·모멘텀", "백테스트·리스크", "매매 원칙"];
  var GLOSSARY = [
    { id: "ema200", cat: "시장 지표", term: "200EMA", en: "200일 지수이동평균", label: "200EMA -18%",
      short: "최근 200거래일 종가를 지수식으로 평균한 선. 시장의 큰 흐름(장기 추세)을 보는 기준선입니다.",
      app: "두 지수가 200EMA를 -18% 안팎 밑돌면 '추세 추종 매수는 끄고 단기 반등만' 구간으로 봅니다. 종목도 200EMA 위/아래로 장기 추세를 판정합니다." },
    { id: "ema20", cat: "시장 지표", term: "20EMA · 20일선", en: "20일 이동평균", label: "20일선",
      short: "한 달(20거래일) 종가의 평균. 단기 흐름의 기준선입니다.",
      app: "종목 차트의 노란 20일선이 가격 아래에 있으면 단기 반등, 위에 있으면 아직 하락 흐름으로 읽습니다. 차트는 20번째 봉부터 그립니다." },
    { id: "ecc20", cat: "시장 지표", term: "20EMA 이격도", en: "EMA20 deviation", label: "20EMA 이격 +28.6%",
      short: "종가가 20일선에서 얼마나 떨어져 있는지를 %로 본 값입니다. 클수록 단기 과열입니다.",
      app: "이격 +25%를 넘으면 신규 진입은 피합니다. RFHIC은 목표가 달성과 이격 +28.6%가 겹쳐 오늘 추천에서 제외했습니다." },
    { id: "rs", cat: "시장 지표", term: "상대강도 (지수 대비)", en: "relative strength vs index", label: "지수 대비 -6.0%p",
      short: "같은 날 지수 등락률과 그 종목 등락률의 차이입니다(%p). 마이너스면 시장보다 뒤처졌습니다.",
      app: "지수가 +6.21% 오른 날 셀트리온은 +0.23%로 -5.98%p — 자금이 다른 곳으로 간 것으로 보고 교체했습니다. 추세가 살아 있어도 상대강도가 꺾이면 후보에서 뺍니다." },
    { id: "rsi", cat: "시장 지표", term: "RSI(14)", en: "상대강도지수", label: "RSI 가점/참고",
      short: "최근 14일 상승폭과 하락폭의 비율(0~100). 30 아래면 과매도, 70 위면 과열입니다.",
      app: "Track B 는 RSI(14)를 필수 제외 조건이 아니라 가점·참고 태그로 씁니다(2026-12-22 2차 — RSI<30 가점 · 30~35 참고 · 35 이상은 참고 없음). 필수 신호는 매집봉·CMF(20)>0·ATR(14)≤5%·거래대금 100억↑입니다." },
    { id: "atr14", cat: "시장 지표", term: "ATR(14)", en: "평균 진폭", label: "5%↑ 제외",
      short: "최근 14일 하루 변동폭(고가-저가)의 평균을 현재가 대비 %로 표시한 값입니다.",
      app: "ATR 5% 초과 종목은 Track B에서 제외하고 3% 미만은 우대합니다. 손절 -7%를 '변동성 1.0~1.2배'로 잡은 근거입니다." },
    { id: "gap", cat: "시장 지표", term: "시초가 갭", en: "Gap", label: "시초가 +5%↑ 금지",
      short: "전일 종가 대비 다음 날 시초가가 벌어진 정도입니다.",
      app: "A는 +5% 이상이면 진입 금지(+2~5%는 1/3만), B는 +2% 이상 전면 금지. -2~0% 소폭 갭하락·보합이 2년 검증에서 가장 좋았습니다." },
    { id: "value20", cat: "시장 지표", term: "거래대금", en: "20일 평균", label: "100~500억",
      short: "하루 거래된 금액(가격×거래량). 20일 평균으로 사고팔 수 있는 물량을 가늠합니다.",
      app: "20일 평균 15억 미만은 유니버스에서 제외하고, B는 100~500억 구간을 우선합니다(500억↑·15~30억은 열위)." },
    { id: "mcap", cat: "시장 지표", term: "시가총액", en: "Market Cap", label: "1,000억↑",
      short: "주가×발행주식수. 회사의 크기입니다.",
      app: "1,000억 원 이상 보통주만 분석 대상에 넣습니다. 작은 주식은 주문 한 건으로 가격이 밀립니다." },
    { id: "high52", cat: "시장 지표", term: "52주 고점 대비", en: "52-week", label: "52주 -47%",
      short: "1년 중 가장 높았던 가격에서 지금 얼마나 내려와 있는지입니다.",
      app: "지수 -42~48%, 개별주도 -30% 이상이면 '추세 붕괴 뒤 반등' 구간으로 보고 목표를 +10%로 짧게 잡습니다." },

    { id: "maip", cat: "수급·모멘텀", term: "매집봉", en: "accumulation bar", label: "매집봉",
      short: "거래량이 크게 늘면서 몸통이 긴 양봉. 큰손이 물량을 모으는 흔적입니다.",
      app: "정의(2026-12-22): 거래량이 직전 20거래일 평균의 2.0배 이상 · 양봉 · 종가가 당일 고가 대비 상위 30% 이내(고가−종가 ≤ 0.30×(고가−저가)). 당일 발생만 보지 않고 최근 20거래일 내 이력으로 보고 경과일(1~10일 / 11~20일)을 태그합니다." },
    { id: "cmf", cat: "수급·모멘텀", term: "CMF", en: "Chaikin Money Flow", label: "CMF>0",
      short: "종가가 그날 가격 범위의 위쪽에서 끝났는지로 매수·매도 압력을 누적한 지표(-1~+1)입니다.",
      app: "20일 CMF 가 0보다 크면 매수 우위. 매집봉과 CMF>0 이 함께 와야 Track B 후보로 인정합니다." },
    { id: "squeeze", cat: "수급·모멘텀", term: "스퀴즈 발산", en: "squeeze breakout", label: "스퀴즈 발산",
      short: "변동성이 극도로 줄어든(스퀴즈) 뒤 방향이 터지는(발산) 구간입니다.",
      app: "발산 방향이 위일 때만 매수 후보. 아래로 터지면 회피합니다." },
    { id: "high120", cat: "수급·모멘텀", term: "120일 신고가", en: "120-day high", label: "120일 신고가",
      short: "6개월 중 가장 높은 가격을 새로 쓴 상태입니다.",
      app: "Track A 4축 점수에는 들어가지만 Track B에서는 추격 위험으로 배제합니다. OOS 기대값이 기준선 이하였습니다." },
    { id: "vcp", cat: "수급·모멘텀", term: "VCP", en: "Volatility Contraction Pattern", label: "VCP",
      short: "조정 폭이 점점 줄며 수렴하는 가격 패턴(변동성 수축)입니다.",
      app: "돌파 추격형이라 Track B에서 배제하고, Track A의 가격 구조 축에서만 참고합니다." },
    { id: "bos", cat: "수급·모멘텀", term: "BOS", en: "Break of Structure", label: "BOS",
      short: "직전 고점을 몸통 종가로 넘어서 구조가 전환된 상태입니다.",
      app: "Track B에서는 배제하고, Track A의 SMC 가격 구조 축에서 참고합니다." },
    { id: "flow", cat: "수급·모멘텀", term: "외국인·기관 수급", en: "flow", label: "수급 2~3일",
      short: "외국인과 기관이 하루에 얼마나 순매수·순매도했는지입니다.",
      app: "하루 반등 수급만으로 매수하지 않고, 2~3일 이어지는지로 '추세 자금'인지 확인합니다." },

    { id: "isoos", cat: "백테스트·리스크", term: "IS / OOS", en: "In-Sample / Out-of-Sample", label: "IS/OOS 분리",
      short: "IS는 규칙을 만든 기간, OOS는 규칙을 만든 뒤 한 번도 보지 않은 기간의 성적입니다.",
      app: "2년을 IS(앞 60%)와 OOS(뒤 40%)로 나눠, OOS에서도 살아남은 신호만 Track B에 씁니다." },
    { id: "mdd", cat: "백테스트·리스크", term: "MDD", en: "Maximum Drawdown", label: "MDD -15%",
      short: "기간 중 고점 대비 가장 크게 떨어진 폭(최대 낙폭)입니다.",
      app: "원안 -50.9%, 개선안 -15.3%입니다. 같은 수익이면 MDD가 작은 쪽을 고릅니다." },
    { id: "pf", cat: "백테스트·리스크", term: "PF (수익지수)", en: "Profit Factor", label: "PF 1.31",
      short: "번 돈 ÷ 잃은 돈. 1 미만이면 번 것보다 잃은 것이 큽니다.",
      app: "원안 0.93은 무작위(0.93)와 사실상 같고, 개선안 1.31을 기준선으로 봅니다." },
    { id: "ev", cat: "백테스트·리스크", term: "기대값", en: "Expectancy", label: "기대값 +0.99%",
      short: "한 번 매매로 평균 얼마를 벌었는지(%): 이익×확률 − 손실×확률.",
      app: "기본 가정은 왕복 거래비용 0.30%(세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p)를 뺀 값이며 0.35% 민감도를 병기합니다. 2년 백테스트 표는 기존 0.23% 기준값입니다(0.30%면 Track B PF 1.29 · 0.35%면 1.27)." },
    { id: "hit", cat: "백테스트·리스크", term: "적중률 (+10% 도달)", en: "hit rate", label: "적중률 39%",
      short: "매수 뒤 목표 +10%에 실제로 닿은 비율입니다.",
      app: "원안 27.4%, 개선안 39.4%입니다. 적중률이 낮아도 손실 폭이 작으면 기대값은 플러스가 될 수 있습니다." },
    { id: "random", cat: "백테스트·리스크", term: "무작위 진입", en: "random baseline", label: "무작위 대비",
      short: "아무 날이나 사서 같은 규칙으로 청산한 비교군입니다.",
      app: "전략이 무작위보다 못하면 규칙을 버립니다. 원안이 여기에 해당해 Track B를 따로 만들었습니다." },
    { id: "peak2", cat: "백테스트·리스크", term: "고점 2개 분리", en: "operational / global peak", label: "운영·전역 고점",
      short: "낙폭을 재는 기준 고점을 둘로 나눕니다. 운영 고점은 1단계(-10%)용으로 재개할 때 현재 자산으로 리셋되고, 전역 고점은 리셋 없이 2단계(-18%) 최종 차단선의 기준으로 남습니다.",
      app: "운영 고점만 리셋하면 -10% 하락이 반복돼도 -18% 선이 영영 안 걸리는 구멍이 생겨서, 전역 고점은 따로 두고 리셋하지 않습니다." },
    { id: "hysteresis", cat: "백테스트·리스크", term: "히스테리시스(단계 비중)", en: "hysteresis", label: "20% 시작·10% 축소",
      short: "기준선 주변에서 켜고 끄는 것을 막는 완충 구간입니다. 종목당 비중을 20% 정상 비중으로 시작해 완료(종료) 20건 이상 & PF < 0.90이면 10%로 축소하고, 이후 PF ≥ 1.10이면 20%로 복귀합니다.",
      app: "PF 0.90~1.10 사이에서는 바꾸지 않고, 모드 전환 후 최소 10거래일 유지하며, 중단 재개 시 20%로 다시 시작합니다. 본안 = 리셋 O · 20% 고정 시작(실전 PF<0.90 시 10% 전환)." },
    { id: "tiebreak", cat: "백테스트·리스크", term: "동점 보조 정렬 고정", en: "deterministic tie-break", label: "점수→거래대금→코드",
      short: "점수가 같은 종목이 여럿일 때 순서를 정하는 보조 기준을 고정합니다: 4축 점수↓ → 20일 평균 거래대금↓ → 종목코드↑(결측은 뒤).",
      app: "같은 입력이면 항상 같은 종목이 뽑혀야 재실험 결과가 흔들리지 않습니다. 2년 재실험에서 4·5위 경계 점수 동률 13일 모두 거래대금이 순위를 갈랐습니다." },

    { id: "target", cat: "매매 원칙", term: "목표가 (+10%)", en: "target", label: "목표 +10%",
      short: "기준가에서 10% 오른 가격. 기계적으로 익절하는 선입니다.",
      app: "기준가×1.10을 원 단위로 반올림합니다. 보유 기간(10·15거래일) 안에 닿으면 그대로 청산합니다." },
    { id: "stop", cat: "매매 원칙", term: "손절가 (-5% / -7%)", en: "stop loss", label: "-5% / -7%",
      short: "기준가에서 5%·7% 내려간 가격. 여기 닿으면 조건 없이 정리합니다.",
      app: "A는 -5%(10거래일), B는 -7%(15거래일). 장중 이탈 시 종가 확인 없이 청산하고, -10%는 최후 참고선입니다." },
    { id: "ban", cat: "매매 원칙", term: "진입 금지가", en: "gap ban price", label: "진입 금지가",
      short: "시초가가 이 가격 이상이면 그날은 사지 않는 선입니다.",
      app: "A는 기준가×1.05, B는 ×1.02. 넘으면 그날 진입을 포기합니다(추격 매수 금지)." },
    { id: "split", cat: "매매 원칙", term: "분할매수", en: "scaling in", label: "1/2 + 1/2",
      short: "한 번에 다 사지 않고 1차·2차로 나눠 사는 것입니다.",
      app: "2회 분할 50%+50%: 1차 진입 뒤 -3~4% 눌림 또는 주요 지지 확인 시 2차 50%를 넣습니다. 종가가 손절선을 이탈하면 2차 진입 금지 · 갭상승 추격 물타기 금지 · 3차 물타기 금지." },
    { id: "breakeven", cat: "매매 원칙", term: "본절 상향(반익절 후)", en: "breakeven stop after half take-profit", label: "반익절 후 본절",
      short: "1차 +5%에서 절반을 팔고 남은 절반의 손절선을 매수단가(본절)로 올리는 규칙입니다.",
      app: "장중 터치가 아니라 종가가 본절 아래로 내려가면 그 종가에 청산합니다. 버퍼는 기본 0%, -1% 설정값. +5% 절반 뒤 잔여를 -7%에 그대로 두면 합계가 -1%(비용 전)가 될 수 있어, 실측(2026-12-22)에서도 본절 상향이 -7% 유지보다 PF·승률이 높았습니다." },
    { id: "rsigrade", cat: "수급·모멘텀", term: "RSI 가점·참고 태그", en: "RSI bonus / reference tag", label: "RSI<30 가점 · 30~35 참고",
      short: "RSI(14)를 Track B 필수 조건에서 빼고 가점·참고로만 남긴 태그입니다.",
      app: "RSI(14)<30은 가점, 30~35는 참고, 35 이상은 참고 없음으로 기록합니다. 필수·제외 조건이 아니므로 RSI가 높아도 매집봉·CMF(20)>0·ATR(14)≤5%·거래대금 100억↑을 통과하면 후보 풀에 들어갑니다(하루 중앙값 18건 → 정렬 규칙 TOP 5 선별)." },
    { id: "elig", cat: "매매 원칙", term: "제외 분류(확인 불가)", en: "eligibility", label: "분류 미수신=확인 불가",
      short: "ETF·ETN·스팩·리츠·우선주·관리·투자경고/위험·거래정지·정리매매는 후보에서 뺍니다.",
      app: "제외 분류를 받지 못한 종목은 통과시키지 않고 ‘확인 불가’로 표시합니다(분류 미수신 시 후보 통과 금지)." },
    { id: "base", cat: "매매 원칙", term: "기준가", en: "base price", label: "기준가",
      short: "추천을 낸 날의 종가. 목표·손절·금지선을 모두 이 값에서 계산합니다.",
      app: "다음 거래일 이후 수익률도 이 기준가 대비로 봅니다. 장중 점검의 ‘추천가 대비’가 이 값 기준입니다." },
    { id: "hold", cat: "매매 원칙", term: "보유 기간 (거래일)", en: "holding period", label: "10·15일",
      short: "며칠 들고 있는지(주말·휴장 제외)입니다.",
      app: "A 10거래일, B 15거래일. 기간이 지나면 목표 미달이어도 만기 청산합니다." }
  ];

  function glossTerm(id) {
    for (var i = 0; i < GLOSSARY.length; i++) if (GLOSSARY[i].id === id) return GLOSSARY[i];
    return null;
  }
  function glossOn() {
    try { return localStorage.getItem(GLOSS_KEY) !== "0"; } catch (e) { return true; }
  }
  function applyGloss() {
    var on = glossOn();
    document.body.classList.toggle("gloss-on", on);
    var sw = $("#glossToggle");
    if (sw) sw.setAttribute("aria-checked", on ? "true" : "false");
  }
  function setGloss(on) {
    try { localStorage.setItem(GLOSS_KEY, on ? "1" : "0"); } catch (e) {}
    applyGloss();
  }
  function hint(id) {
    var t = glossTerm(id);
    if (!t) return "";
    return '<button type="button" class="hint" data-term="' + t.id + '" aria-label="용어 설명: ' + esc(t.term) + '">' +
      '<i aria-hidden="true">?</i>' + esc(t.label || t.term) + '</button>';
  }
  function hintsRow(ids) {
    var h = (ids || []).map(hint).join("");
    return h ? '<div class="hints-row">' + h + '</div>' : "";
  }

  function renderGloss() {
    var body = $("#glossBody");
    if (!body) return;
    var q = (($("#glossSearch") || {}).value || "").trim().toLowerCase();
    var html = "";
    GLOSS_CATS.forEach(function (cat) {
      var items = GLOSSARY.filter(function (t) {
        if (t.cat !== cat) return false;
        if (!q) return true;
        return (t.term + " " + (t.en || "") + " " + t.short + " " + t.app).toLowerCase().indexOf(q) >= 0;
      });
      if (!items.length) return;
      html += '<div class="gloss-cat"><h3>' + esc(cat) + ' <span class="tiny muted">' + items.length + '</span></h3>' +
        items.map(function (t) {
          return '<div class="gloss-item" id="gl-' + t.id + '" data-gloss="' + t.id + '">' +
            '<div class="gi-term"><b>' + esc(t.term) + '</b>' + (t.en ? '<span class="tiny muted"> ' + esc(t.en) + '</span>' : '') + '</div>' +
            '<div class="gi-short">' + esc(t.short) + '</div>' +
            '<div class="gi-app"><span class="gi-tag">이 앱 기준</span>' + esc(t.app) + '</div>' +
          '</div>';
        }).join("") + '</div>';
    });
    body.innerHTML = html || '<div class="empty"><b>검색 결과가 없습니다</b>다른 말로 찾아보세요.</div>';
  }

  function openGloss(termId) {
    var m = $("#glossModal");
    if (!m) return;
    applyGloss();
    renderGloss();
    m.hidden = false;
    m.classList.add("on");
    document.body.classList.add("modal-open");
    var body = $("#glossBody");
    var target = termId ? document.getElementById("gl-" + termId) : null;
    body.scrollTop = target ? Math.max(0, target.offsetTop - 54) : 0;
    if (target) {
      target.classList.add("hl");
      window.setTimeout(function () { target.classList.remove("hl"); }, 2400);
    }
    var c = $("#glossClose");
    if (c) { try { c.focus({ preventScroll: true }); } catch (e) {} }
  }
  function closeGloss() {
    var m = $("#glossModal");
    if (!m || m.hidden) return;
    m.hidden = true;
    m.classList.remove("on");
    document.body.classList.remove("modal-open");
    var b = $("#glossBtn");
    if (b) { try { b.focus({ preventScroll: true }); } catch (e) {} }
  }

  function showHint(btnEl, id) {
    var t = glossTerm(id), pop = $("#hintPop");
    if (!t || !pop) return;
    pop.innerHTML = '<div class="hp-term">' + esc(t.term) + '</div>' +
      '<div class="hp-short">' + esc(t.short) + '</div>' +
      '<div class="hp-app"><span class="gi-tag">이 앱 기준</span>' + esc(t.app) + '</div>' +
      '<button type="button" class="hp-more" data-open="' + t.id + '">용어집에서 크게 보기</button>';
    pop.hidden = false;
    var r = btnEl.getBoundingClientRect();
    var w = Math.min(300, window.innerWidth - 24);
    pop.style.width = w + "px";
    pop.style.left = Math.max(12, Math.min(window.innerWidth - w - 12, r.left + r.width / 2 - w / 2)) + "px";
    pop.style.top = "0px";
    var h = pop.offsetHeight;
    var top = r.bottom + 8;
    if (top + h > window.innerHeight - 10) top = Math.max(10, r.top - h - 8);
    pop.style.top = top + "px";
    pop.classList.add("on");
  }
  function hideHint() {
    var pop = $("#hintPop");
    if (pop) { pop.hidden = true; pop.classList.remove("on"); }
  }

  function bindGloss() {
    var btn = $("#glossBtn");
    if (btn) btn.addEventListener("click", function () { openGloss(); });
    var closeBtn = $("#glossClose");
    if (closeBtn) closeBtn.addEventListener("click", closeGloss);
    var modal = $("#glossModal");
    if (modal) modal.addEventListener("click", function (ev) {
      if (ev.target.getAttribute && ev.target.getAttribute("data-close")) closeGloss();
    });
    var tg = $("#glossToggle");
    if (tg) tg.addEventListener("click", function () { setGloss(!glossOn()); });
    var s = $("#glossSearch");
    if (s) s.addEventListener("input", renderGloss);

    document.addEventListener("click", function (ev) {
      var tgt = ev.target;
      if (!tgt || !tgt.closest) return;
      var jump = tgt.closest("[data-open]");
      if (jump) { hideHint(); openGloss(jump.getAttribute("data-open")); return; }
      var h = tgt.closest(".hint[data-term]");
      if (h) { showHint(h, h.getAttribute("data-term")); return; }
      if (!tgt.closest("#hintPop")) hideHint();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape") return;
      hideHint();
      var m = $("#glossModal");
      if (m && !m.hidden) closeGloss();
    });
  }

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
    selectView(currentView(), false);
    selectTab(currentTab(), false);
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
    var lb = $("#lockBtn");
    if (lb) lb.addEventListener("click", lockApp);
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
    var themeBtn = $("#themeBtn");
    if (themeBtn) themeBtn.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try { localStorage.setItem(THEME_KEY, next); } catch (e) {}
      drawCharts();
      drawOpenCharts();
    });
  }

  /* 3차 마감(A안): 자세히의 내부 탭 3개를 없앴다 — 메뉴 허브 + 상세(← 자세히) 구조.
     selectTab/currentTab 은 미니앱 동기화 스크립트 호환을 위해 이름만 남겨 둔다(동작 없음). */
  var TABS = [];
  var TAB_ALIAS = {};
  function currentTab() { return "today"; }
  function selectTab() { /* no-op: 내부 탭 없음 */ }
  function bindTabs() { /* no-op: 내부 탭 없음 */ }

  /* ------------------------------------------------------------------ *
   * 5b. v4 — 세션 전환(종가 확정 · 아침 갭 · 장중 점검)
   *   가장 최근에 갱신된 데이터에 맞춰 기본 세션을 고른다.
   * ------------------------------------------------------------------ */
  var SESSIONS = ["close", "gap", "intraday"];

  /* "2026-11-30 14:31" / ISO 문자열을 Date 로 (없으면 null) */
  function parseStamp(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(String(s || "").trim());
    if (!m) return null;
    var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4] || 16), Number(m[5] || 0));
    return isNaN(d.getTime()) ? null : d;
  }

  function sessionStamps() {
    var meta = D.meta || {}, mo = D.morning || {}, it = D.intraday || {};
    var closeT = parseStamp(meta.updatedAt);
    if (!closeT) closeT = parseStamp((meta.baseDate || "") + " 16:00");
    return {
      close: closeT,
      gap: parseStamp(mo.lastRun) || (mo.status === "done" ? parseStamp(meta.baseDate) : null),
      intraday: parseStamp(it.asOf) || parseStamp(it.date)
    };
  }

  /* 세 가지 중 데이터가 가장 최근인 세션. 없으면 종가 확정 */
  function autoSession() {
    var st = sessionStamps(), best = "close", bestT = st.close;
    ["gap", "intraday"].forEach(function (k) {
      if (st[k] && (!bestT || st[k] > bestT)) { best = k; bestT = st[k]; }
    });
    return best;
  }

  function currentSession() {
    var s = "";
    try { s = sessionStorage.getItem(SESSION_KEY) || ""; } catch (e) { s = ""; }
    return SESSIONS.indexOf(s) >= 0 ? s : autoSession();
  }

  function selectSession(name, remember) {
    if (SESSIONS.indexOf(name) < 0) name = "close";
    $$("#sessionBar .sess").forEach(function (b) {
      var on = b.getAttribute("data-session") === name;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
    });
    SESSIONS.forEach(function (k) {
      var v = $("#sess-" + k);
      if (!v) return;
      v.hidden = k !== name;
      v.classList.toggle("on", k === name);
    });
    if (remember !== false) { try { sessionStorage.setItem(SESSION_KEY, name); } catch (e) {} }
  }

  function bindSessions() {
    $$("#sessionBar .sess").forEach(function (b) {
      b.addEventListener("click", function () { selectSession(b.getAttribute("data-session")); });
      b.addEventListener("keydown", function (ev) {
        if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
        ev.preventDefault();
        var list = $$("#sessionBar .sess");
        var i = list.indexOf(b);
        var n = (i + (ev.key === "ArrowRight" ? 1 : list.length - 1)) % list.length;
        list[n].focus();
        selectSession(list[n].getAttribute("data-session"));
      });
    });
    selectSession(currentSession(), false);
  }

  /* ------------------------------------------------------------------ *
   * 5b-2. v4.1 — 트랙 전환 (모바일: 한 번에 한 트랙만)
   *   · 종가 확정 화면 위쪽 한 줄짜리 세그먼트로 Track A / B 를 바꾼다.
   *   · 고른 트랙은 이 기기에 저장되고 기본은 Track A (5종목).
   * ------------------------------------------------------------------ */
  function loadTrack() {
    try { return localStorage.getItem(TRACK_KEY) === "B" ? "B" : "A"; } catch (e) { return "A"; }
  }
  function saveTrack(t) {
    try { localStorage.setItem(TRACK_KEY, t); } catch (e) {}
  }

  function renderTrackBar() {
    var bar = $("#trackBar");
    if (!bar) return;
    var A = (D.tracks || {}).A || {}, B = (D.tracks || {}).B || {};
    var bBlocked = gateBlocked(kospiGate());
    var bPicks = (B.picks || []).length;
    var items = [
      { id: "A", name: "Track A", tag: trackRole("A").label, full: "비교 관찰군 · 원안 · ", n: (A.picks || []).length },
      { id: "B", name: "Track B", tag: trackRole("B").label, full: "관찰 트랙 (EXP-001 기각) · 매수 금지 · 파이프라인 검증 전용 · ", n: bBlocked ? 0 : bPicks, blocked: bBlocked }
    ];
    bar.innerHTML = items.map(function (it) {
      var on = it.id === TRACK;
      var tail = it.blocked ? "관망(비노출)" : (it.n ? it.n + "종목" : "대기");
      return '<button type="button" class="tb' + (on ? " on" : "") + '" role="tab" data-track-btn="' + it.id + '" aria-selected="' + (on ? "true" : "false") + '" title="' + esc(it.full + (it.blocked ? "관망(신규 진입 보류) · TOP 5 비노출" : (it.n ? "TOP " + it.n : "대기"))) + '">' +
        '<b>' + it.name + '</b><span>' + esc(it.tag) + ' · ' + esc(tail) + '</span></button>';
    }).join("");
  }

  function selectTrack(t, remember) {
    TRACK = t === "B" ? "B" : "A";
    if (remember !== false) saveTrack(TRACK);
    var pb = $("#picksBox"), db = $("#trackBBox");
    if (pb) pb.hidden = TRACK !== "A";
    if (db) db.hidden = TRACK !== "B";
    $$("#trackBar [data-track-btn]").forEach(function (b) {
      var on = b.getAttribute("data-track-btn") === TRACK;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    renderFilters();
  }

  function bindTrack() {
    var bar = $("#trackBar");
    if (!bar) return;
    bar.addEventListener("click", function (ev) {
      var b = ev.target && ev.target.closest ? ev.target.closest("button[data-track-btn]") : null;
      if (b) selectTrack(b.getAttribute("data-track-btn"));
    });
  }

  /* ------------------------------------------------------------------ *
   * 5c. v4 — 접이식 요약 배지 (한 줄 요약 · 시장 · 이슈 · 교체 · A/B)
   * ------------------------------------------------------------------ */
  var BADGE_IDS = ["one", "market", "issues", "reps", "compare"];

  function badgeShortMarket() {
    var mk = D.market || {};
    var idx = (mk.indices || [])[0];
    return "시장" + (idx ? ' <b class="num ' + signCls(idx.change) + '">' + pct(idx.change) + '</b>' : "");
  }

  function renderBadgeBar() {
    var bar = $("#badgeBar");
    var oneBar = $("#oneBar");
    if (!bar) return;
    var A = (D.tracks || {}).A || {}, B = (D.tracks || {}).B || {};

    var on = oneLinerOn();
    if (oneBar) {
      oneBar.innerHTML = '<button type="button" class="badge one" data-bd="one" aria-expanded="false" aria-controls="bd-one" aria-label="' +
        (on ? "오늘 한 줄 요약 펼치기" : "오늘 한 줄 요약 배지 켜기") + '">' +
        '<span class="b-ico" aria-hidden="true">💡</span>' +
        (on ? '<span class="b-gist">' + esc(oneLinerText()) + '</span>'
            : '<span class="b-gist off">오늘 한 줄 요약 배지 켜기</span>') +
        '<span class="b-chev" aria-hidden="true">▾</span></button>';
    }

    var iss = commonIssueItems();
    var reps = replacementRows();
    var items = [
      { id: "market", ico: "📉", html: badgeShortMarket(), label: "시장 국면 펼치기" },
      iss.length ? { id: "issues", ico: "📰", html: '이슈 <b>' + iss.length + '</b>', label: "시장 공통 이슈 " + iss.length + "건 펼치기" } : null,
      reps.length ? { id: "reps", ico: "🔄", html: '교체 <b>' + reps.length + '</b>', label: "오늘 제외·교체 " + reps.length + "건 펼치기" } : null,
      { id: "compare", ico: "⚖️", html: 'A vs B <b>' + ((A.picks || []).length + (B.picks || []).length) + '</b>', label: "Track A vs B 비교 펼치기" }
    ].filter(Boolean);

    bar.innerHTML = items.map(function (it) {
      return '<button type="button" class="badge" data-bd="' + it.id + '" aria-expanded="false" aria-controls="bd-' + it.id + '" aria-label="' + esc(it.label) + '">' +
        '<span class="b-ico" aria-hidden="true">' + it.ico + '</span><span class="b-lb">' + it.html + '</span>' +
        '<span class="b-chev" aria-hidden="true">▾</span></button>';
    }).join("");

    /* 화면을 다시 그려도 펼쳐 둔 배지는 유지 */
    BADGE_IDS.forEach(function (id) {
      var wrap = $("#bd-" + id);
      var btn = $('[data-bd="' + id + '"]');
      var open = !!(wrap && !wrap.hidden && btn);
      if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  function toggleBadge(id, force) {
    var wrap = id ? $("#bd-" + id) : null;
    if (id && !wrap) return;
    var open = typeof force === "boolean" ? force : !!(wrap && wrap.hidden);
    if (!id) open = false;
    BADGE_IDS.forEach(function (k) {
      var w = $("#bd-" + k);
      var b = $('[data-bd="' + k + '"]');
      var on = k === id ? open : false;
      if (w) w.hidden = !on;
      if (b) {
        b.setAttribute("aria-expanded", on ? "true" : "false");
        b.classList.toggle("open", on);
      }
    });
  }

  function bindBadges() {
    document.addEventListener("click", function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest("[data-bd]") : null;
      if (!btn) return;
      var id = btn.getAttribute("data-bd");
      if (id === "one" && !oneLinerOn()) {
        setOneLiner(true);
        renderBadgeBar();
        toggleBadge("one", true);
        return;
      }
      toggleBadge(id);
    });
  }

  /* ------------------------------------------------------------------ *
   * 5d. v4 — 원클릭 실전 필터 (25만 원 이하 · 과열 주의 숨기기)
   *   기준은 화면에도 그대로 적는다.
   *   · 가격: 기준가(추천일 종가) 250,000원 초과 종목 제외
   *   · 과열: ①당일 등락 +5% 이상 ②장중 '급등/과열/목표 도달' 상태
   *           ③아침 갭 '진입 금지' 판정 ④시초가 갭 A +5% / B +2% 이상
   *           ⑤데이터에 entryBlocked/overheated 표시
   * ------------------------------------------------------------------ */
  var FILTER = { price: false, heat: false };

  function loadFilter() {
    var v = lsJSON(FILTER_KEY, null);
    if (v && typeof v === "object") {
      FILTER.price = !!v.price;
      FILTER.heat = !!v.heat;
    }
  }
  function saveFilter() { lsSet(FILTER_KEY, FILTER); }

  function heatFlags(p, trackId) {
    var out = [];
    var code = String((p && p.code) || "");
    if (!p) return out;
    if ((p.entryBlocked === true && p.eligibilityBlocked !== true) || p.overheated === true || p.heatBlocked === true) out.push("진입 금지 표시");
    if (Array.isArray(p.warnings)) {
      p.warnings.forEach(function (w) { if (/과열|급등|진입\s*금지|추격/.test(String(w))) out.push(String(w)); });
    }
    var ch = Number(p.change);
    if (!isNaN(ch) && ch >= 5) out.push("당일 " + pct(ch, 1) + " 급등");

    var it = D.intraday || {};
    (it.rows || []).forEach(function (r) {
      if (String(r.code) === code && /급등|과열|목표 도달/.test(String(r.state || ""))) out.push("장중 " + r.state);
    });
    var mo = D.morning || {};
    (mo.postReview || []).forEach(function (r) {
      if (String(r.code) !== code) return;
      if (/진입 금지/.test(String(r.verdict || ""))) out.push("시초가 갭 과열 · " + r.verdict);
    });
    var gapLim = trackId === "B" ? 2 : 5;
    (mo.checks || []).forEach(function (c) {
      if (String(c.code) !== code) return;
      if (Number(c.gapPct) >= gapLim) out.push("시초가 갭 +" + Number(c.gapPct).toFixed(2) + "% (기준 +" + gapLim + "%)");
    });

    var seen = {};
    return out.filter(function (x) {
      if (seen[x]) return false;
      seen[x] = 1;
      return true;
    });
  }

  function filterStats() {
    var A = ((D.tracks || {}).A || {}).picks || [];
    var B = ((D.tracks || {}).B || {}).picks || [];
    var st = { total: 0, price: 0, heat: 0 };
    [["A", A], ["B", B]].forEach(function (pair) {
      pair[1].forEach(function (p) {
        st.total++;
        if (Number(p.close) > PRICE_CAP) st.price++;
        if (heatFlags(p, pair[0]).length) st.heat++;
      });
    });
    return st;
  }

  /* 필터를 적용한 목록과, 이 목록에서 숨긴 개수 */
  function applyFilters(list, trackId) {
    var hidden = { price: 0, heat: 0 };
    var out = list.filter(function (p) {
      var priceOut = FILTER.price && Number(p.close) > PRICE_CAP;
      var heatOut = FILTER.heat && heatFlags(p, trackId).length > 0;
      if (priceOut) hidden.price++;
      if (heatOut) hidden.heat++;
      return !priceOut && !heatOut;
    });
    return { list: out, hidden: hidden };
  }

  function filterChipHtml(id, on, ico, label, count, countTxt) {
    return '<button type="button" class="fchip' + (on ? " on" : "") + '" id="' + id + '" role="switch" aria-checked="' + (on ? "true" : "false") + '">' +
      '<span aria-hidden="true">' + ico + '</span><span>' + esc(label) + '</span>' +
      (count ? '<em class="fchip-n">' + esc(countTxt) + '</em>' : '') +
      '<i class="fsw" aria-hidden="true"><b></b></i></button>';
  }

  function renderFilters() {
    var box = $("#filtersBox");
    if (!box) return;
    if (!((((D.tracks || {}).A || {}).picks || []).length || (((D.tracks || {}).B || {}).picks || []).length)) {
      box.innerHTML = "";
      return;
    }
    var st = filterStats();
    var allA2 = (((D.tracks || {}).A || {}).picks) || [];
    var allB2 = (((D.tracks || {}).B || {}).picks) || [];
    var listA = applyFilters(allA2, "A").list.length;
    var listB = applyFilters(allB2, "B").list.length;
    var shown = TRACK === "B" ? listB : listA;
    var shownTotal = TRACK === "B" ? allB2.length : allA2.length;

    box.innerHTML =
      '<div class="filterbar' + (FILTER.price || FILTER.heat ? " active" : "") + '">' +
        filterChipHtml("fPrice", FILTER.price, "💰", "25만 원 이하만", st.price, st.price + "종목 제외") +
        filterChipHtml("fHeat", FILTER.heat, "🛡️", "과열 주의 숨기기", st.heat, st.heat + "종목 제외") +
        '<span class="fcount" id="filterCount">' + (TRACK === "B" ? "B " : "A ") + '표시 <b>' + shown + '</b>/' + shownTotal + '</span>' +
        (FILTER.price || FILTER.heat ? '<button type="button" class="freset" id="fReset">초기화</button>' : '') +
      '</div>' +
      '<details class="frules"><summary>필터 기준</summary>' +
        '<p class="tiny muted">💰 기준가(추천일 종가) 250,000원 초과 제외 · 🛡️ 당일 +5%↑ 급등, 장중 급등/과열/목표 도달, 아침 갭 진입 금지, 시초가 갭 A +5%·B +2%↑, 진입 금지 표시 종목 제외. 지금 ' + shown + '종목이 남았습니다.</p>' +
      '</details>';
  }

  function setFilter(key, val) {
    FILTER[key] = !!val;
    saveFilter();
    renderFilters();
    renderPicks();
    renderTrackB();
  }

  function bindFilters() {
    var box = $("#filtersBox");
    if (!box || box.getAttribute("data-bound") === "1") return;
    box.setAttribute("data-bound", "1");
    box.addEventListener("click", function (ev) {
      var t = ev.target;
      if (!t || !t.closest) return;
      var fp = t.closest("#fPrice");
      if (fp) { setFilter("price", !FILTER.price); return; }
      var fh = t.closest("#fHeat");
      if (fh) { setFilter("heat", !FILTER.heat); return; }
      if (t.closest("#fReset")) {
        FILTER.price = false;
        FILTER.heat = false;
        saveFilter();
        renderFilters();
        renderPicks();
        renderTrackB();
      }
    });
  }

  /* ------------------------------------------------------------------ *
   * 5e. v4 — 미니 종목 조회(즉시 확인) + 네이버 금융 바로 열기
   * ------------------------------------------------------------------ */
  function naverItemUrl(code) {
    return "https://finance.naver.com/item/main.naver?code=" + encodeURIComponent(String(code || ""));
  }

  function findPickIn(list, trackId, q, isCode) {
    for (var i = 0; i < list.length; i++) {
      var p = list[i];
      if (isCode ? String(p.code) === q : String(p.name || "").indexOf(q) >= 0) {
        return { kind: "pick", track: trackId, p: p };
      }
    }
    return null;
  }

  function lookupTarget(q) {
    var s = String(q || "").trim();
    if (!s) return null;
    var isCode = /^\d{6}$/.test(s);
    var tks = ["A", "B"];
    for (var t = 0; t < tks.length; t++) {
      var hit = findPickIn((((D.tracks || {})[tks[t]] || {}).picks) || [], tks[t], s, isCode);
      if (hit) return hit;
    }
    var hs = loadHoldings();
    for (var i = 0; i < hs.length; i++) {
      if (isCode ? hs[i].code === s : String(hs[i].name).indexOf(s) >= 0) return { kind: "hold", h: hs[i] };
    }
    var hist = histList();
    for (var k = 0; k < hist.length; k++) {
      for (var j = 0; j < tks.length; j++) {
        var hit2 = findPickIn((((hist[k].tracks || {})[tks[j]] || {}).picks) || [], tks[j], s, isCode);
        if (hit2) { hit2.kind = "hist"; hit2.entry = hist[k]; return hit2; }
      }
    }
    return null;
  }

  function openPickCard(card) {
    if (!card) return;
    card.classList.add("open");
    var head = $(".pick-head", card);
    if (head) head.setAttribute("aria-expanded", "true");
    var box = $(".chartbox", card);
    if (box && box.getAttribute("data-drawn") !== "1") drawPickChart(box);
    try { card.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) {}
  }

  function jumpToLookup(hit, q) {
    if (!hit) return false;
    toggleBadge(null, false);
    if (hit.kind === "pick") {
      openDetail("compare");
      selectSession("close");
      if (hit.track === "B" && TRACK !== "B") selectTrack("B");
      var scope = hit.track === "B" ? "#trackBBox" : "#picksBox";
      var card = $(scope + ' .pick[data-code="' + hit.p.code + '"]');
      if (!card && (FILTER.price || FILTER.heat)) {
        FILTER.price = false;
        FILTER.heat = false;
        saveFilter();
        renderFilters();
        renderPicks();
        renderTrackB();
        card = $(scope + ' .pick[data-code="' + hit.p.code + '"]');
        toast("필터를 풀고 찾았습니다 · " + hit.p.name);
      }
      openPickCard(card);
      return !!card;
    }
    if (hit.kind === "hold") {
      selectView("holdings");
      var el2 = $('#holdingsBox .hold[data-id="' + hit.h.id + '"]');
      if (el2) { try { el2.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) {} }
      toast(hit.h.name + " · 내 보유에서 찾음");
      return !!el2;
    }
    if (hit.kind === "hist") {
      try { localStorage.setItem(HIST_KEY, String(hit.entry.date)); } catch (e) {}
      renderHistory();
      openDetail("history");
      var row = $('#historyBox tr[data-code="' + hit.p.code + '"]');
      if (row) { try { row.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) {} }
      toast(hit.p.name + " · " + mmdd(hit.entry.date) + " 성적표에서 찾음");
      return !!row;
    }
    return false;
  }

  function runLookup() {
    var inp = $("#lookupInput");
    var q = inp ? String(inp.value || "").trim() : "";
    if (!q) { if (inp) inp.focus(); return; }
    var isCode = /^\d{6}$/.test(q);
    var hit = lookupTarget(q);
    if (hit && jumpToLookup(hit, q)) {
      if (isCode) toast(q + " · " + (hit.p ? hit.p.name : (hit.h ? hit.h.name : "")) + " 찾음");
      return;
    }
    if (isCode) {
      toast("목록에 없는 코드입니다 · 네이버 금융 종목 페이지로 엽니다");
      window.open(naverItemUrl(q), "_blank", "noopener");
      return;
    }
    toast("‘" + q + "’을(를) 찾지 못했습니다 · 6자리 코드를 넣으면 네이버 금융으로 엽니다");
  }

  function bindLookup() {
    var form = $("#lookupForm");
    if (!form) return;
    var nav = $("#lookupNaver");
    var inp = $("#lookupInput");
    form.addEventListener("submit", function (ev) { ev.preventDefault(); runLookup(); });
    if (inp) {
      inp.addEventListener("input", function () {
        var code = String(inp.value || "").trim();
        if (!nav) return;
        if (/^\d{6}$/.test(code)) {
          nav.setAttribute("href", naverItemUrl(code));
          nav.removeAttribute("aria-disabled");
        } else {
          nav.setAttribute("href", "https://finance.naver.com/");
          nav.setAttribute("aria-disabled", "true");
        }
      });
    }
    if (nav) {
      nav.addEventListener("click", function (ev) {
        var code = inp ? String(inp.value || "").trim() : "";
        if (!/^\d{6}$/.test(code)) {
          ev.preventDefault();
          toast("6자리 종목코드를 넣으면 네이버 금융 종목 페이지가 열립니다");
          if (inp) inp.focus();
        }
      });
    }
  }

  /* ------------------------------------------------------------------ *
   * 6. 렌더 — 오늘의 스윙
   * ------------------------------------------------------------------ */
  function renderHeader() {
    var m = D.meta || {};
    var bt = $("#brandTitle"), bs = $("#brandSub");
    if (bt) bt.textContent = m.title || "KRX 스윙 퀀트 대시보드";
    /* 모바일 한 줄에 들어가게 ”12/4(금) 종가 기준 · 19:06 갱신” 형태로 줄인다 */
    var upd = String(m.updatedLabel || "").replace(/^\d{4}-\d{2}-\d{2}\s*/, "");
    if (bs) bs.textContent = [m.baseDateLabel, upd].filter(function (x) { return !!x; }).join(" · ");
    document.title = (m.title || "KRX 스윙 퀀트") + " · " + (m.baseDateLabel || "");
  }

  /* ---- 2026-12-22 2차: Track B = 모의 관찰 · KOSPI 20일선 시장 국면 게이트 ---- */
  function trackBMode(t) {
    var B = t || ((D.tracks || {}).B || {});
    return String(B.mode || B.modeLabel || "모의 관찰");
  }
  function kospiGate() {
    var mk = D.market || {};
    var B = (D.tracks || {}).B || {};
    return mk.kospiRegime || B.gate || null;
  }
  function gateBlocked(g) {
    return !g || !g.above20Sma || /관망|보류|확인 불가/.test(String(g.status || ""));
  }
  /* 2027-01-01 S02 F6 — 지수 20SMA 기준 문안: 원지수 종가 · 배당락 조정 없음 (TR 미사용) */
  function indexBasisText() {
    var ib = (D.market || {}).indexBasis;
    return (ib && ib.text) || "원지수 종가 · 배당락 조정 없음 (TR 미사용)";
  }
  function regimeGateHtml(g, title) {
    if (!g || typeof g !== "object") return "";
    var blocked = gateBlocked(g);
    var st = g.status || (blocked ? "관망(신규 진입 보류)" : "진입 허용");
    /* 2026-12-25: 게이트 상회 표시가 [매수 금지] 배너와 충돌하지 않게 '검증 전용 · 매수 금지'를 함께 적는다(판정 로직·gate.status 불변) */
    if (!blocked && st === "진입 허용") st = "진입 허용(검증 전용 · 매수 금지 · 모의 관찰 기록)";
    var head = (title || "시장 국면 게이트 · KOSPI 20일선") + " — " + st;
    var nums = (g.close != null ? "KOSPI " + nf(g.close, 2) : "KOSPI —") +
      (g.sma20 != null ? " vs 20SMA " + nf(g.sma20, 2) : "") +
      (g.diffPct != null ? " (" + (Number(g.diffPct) >= 0 ? "+" : "") + Number(g.diffPct).toFixed(2) + "%)" : "") +
      (g.asOf ? " · " + g.asOf : "");
    return '<div class="gate-box ' + (blocked ? "warn" : "ok") + '" role="group">' +
      '<b class="gt">' + esc(head) + '</b> <span class="num">' + esc(nums) + '</span>' +
      '<div class="tiny muted">' + esc(g.rule || "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 Track B 신규 진입 허용 · 하회 시 관망(신규 진입 보류 · 모의 관찰 기록은 유지)") +
      (blocked ? '<br><b style="color:var(--warn)">관망(신규 진입 보류)</b> — 신규 진입은 보류하고 모의 관찰 기록만 유지합니다.' : '') +
      '<br><span class="idx-basis">지수 기준: <b>' + esc(indexBasisText()) + '</b></span></div></div>';
  }
  function renderModeStrip() {
    var box = $("#modeStrip");
    if (!box) return;
    var B = (D.tracks || {}).B || {};
    var g = kospiGate();
    var blocked = gateBlocked(g);
    var st = (g && g.status) || (blocked ? "확인 불가(신규 진입 보류)" : "—");
    if (!blocked && st === "진입 허용") st = "진입 허용 — 검증 전용(매수 금지)";
    box.innerHTML =
      verifyChipHtml() +
      '<span class="role-badge rejected sm" title="' + esc(B.modeNote || "Track B 관찰 트랙 (EXP-001 기각)") + '">' + esc(VERIFY_TRACK_B_LABEL) + '</span>' +
      '<span class="role-badge watch sm" title="' + esc(B.modeNote || "Track B 모의 관찰") + '">' + esc(trackBMode(B)) + '</span>' +
      '<span class="ms-t">Track B = C + KOSPI 20일선 상회 필터</span>' +
      '<span class="pill sm ' + (blocked ? "warn" : "ok") + '">국면 게이트: ' + esc(st) + '</span>' +
      (g && g.close != null ? '<span class="ms-muted num">KOSPI ' + nf(g.close, 2) + (g.sma20 != null ? ' / 20SMA ' + nf(g.sma20, 2) : '') + (g.asOf ? ' · ' + esc(g.asOf) : '') + '</span>' : '') +
      '<span class="ms-muted">매수 금지 · 파이프라인 검증 전용 · 자동 주문 없음</span>';
  }

  /* ---- v4: 시장 폭(20/60/200일선 위 비율) — 1줄 칩 ---- */
  function breadthTone(b) {
    var t = String((b && b.tone) || "");
    var lb = String((b && b.label) || "");
    if (t === "good" || /좋은/.test(lb)) return { cls: "good", ico: "🟢" };
    if (t === "bad" || /보수/.test(lb)) return { cls: "bad", ico: "🔴" };
    return { cls: "neutral", ico: "🟡" };
  }
  function breadthPct(v) {
    var n = Number(v);
    return isNaN(n) ? "—" : (Math.round(n * 10) / 10) + "%";
  }
  function breadthHtml(mk) {
    var b = (mk || {}).breadth;
    if (!b) return "";
    if (typeof b === "string") return '<p class="tiny muted" style="margin:8px 0 0">' + esc(b) + '</p>';
    var tone = breadthTone(b);
    return '<div class="breadth" role="group" aria-label="시장 폭">' +
      '<span class="bt-temp ' + tone.cls + '">' + tone.ico + " " + esc(b.label || "중립") + '</span>' +
      '<span class="bt-i">20일선 위 <b class="num">' + breadthPct(b.short) + '</b></span>' +
      '<span class="bt-i">60일선 위 <b class="num">' + breadthPct(b.mid) + '</b></span>' +
      '<span class="bt-i">200일선 위 <b class="num">' + breadthPct(b.long) + '</b></span>' +
      (b.universe ? '<span class="bt-n">' + nf(Number(b.universe)) + '종목</span>' : '') +
      '</div>';
  }
  function breadthNoteHtml(mk) {
    var b = (mk || {}).breadth;
    if (!b) return "";
    if (typeof b === "string") return '<p class="tiny muted" style="margin:8px 0 0">' + esc(b) + '</p>';
    return '<p class="tiny muted" style="margin:8px 0 0">' + esc(b.note || "") +
      (b.rule ? '<br>기준 ' + esc(b.rule) : '') + '</p>';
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
        breadthHtml(mk) +
        regimeGateHtml(mk.kospiRegime, "Track B 국면 게이트 · KOSPI 20일선") +
        '<p class="tiny muted" id="indexBasisNote" style="margin:8px 0 0">지수 20SMA 기준: <b>' + esc(indexBasisText()) + '</b> — 원지수 일봉 종가의 20일 단순평균(배당락·총수익률(TR) 조정 계수 미적용)</p>' +
        hintsRow(["ema200", "high52", "rsi"]) +
        '<details class="fold">' +
          '<summary>지수 상세 · 메모 · 이번 주 변수 ' + (mk.events || []).length + '건</summary>' +
          '<div class="tbl-wrap" style="margin-top:6px"><table class="min"><thead><tr>' +
            '<th>지수</th><th class="r">종가</th><th class="r">등락</th><th class="r">200EMA</th><th class="r">52주고점</th><th class="r hide-xs">RSI14</th>' +
          '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
          breadthNoteHtml(mk) +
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
        '<div class="tag">' + esc(t.label || "") + ' ' + roleBadge(cls === "b" ? "B" : "A", true) + '</div>' +
        '<div class="nm">' + esc(t.name || "") + '</div>' +
        '<div class="vs-chips">' +
          '<span class="chip">목표 <b class="up">+' + (r.target || 10) + '%</b></span>' +
          '<span class="chip">손절 <b class="down">-' + (r.stop || 0) + '%</b></span>' +
          '<span class="chip">보유 <b>' + (r.hold || 0) + '일</b></span>' +
          '<span class="chip">시초가 <b>+' + (r.gapBan || 0) + '%↑ 금지</b></span>' +
          '<span class="chip">변동 <b>' + (r.atrFilter ? "ATR " + r.atrFilter + "%↑ 제외" : (cls === "a" ? "ATR 상한 없음 (15억↑만)" : "필터 없음")) + '</b></span>' +
        '</div>' +
        '<div style="margin-top:8px">' + statusPill + '</div>' +
      '</div>';
    }
    var aPill = '<span class="pill acc">● ' + esc(A.statusLabel || "") + '</span>';
    var bPill = '<span class="pill warn">○ ' + esc(B.statusLabel || "") + '</span>';

    var riskShort = riskRules().map(function (x) { return x.short || (x.name + " " + x.value); }).join(" · ");
    var rows = [
      ["트랙 역할", "비교 관찰군(검증 무관 · EV 음수 구간 경고) — 원안 기준 비교·관찰", "관찰 트랙 (EXP-001 기각) — 모의 관찰 · 매수 금지 (파이프라인 검증 전용)"],
      ["선정 신호", A.rule && A.rule.signal, B.rule && B.rule.signal],
      ["ATR·거래대금 상한", (A.da4 && A.da4.label) || "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용) — 연구 계약(Track B: ATR≤5% · 100억↑)과 다름(DA4)", (B.rule && B.rule.atrFilter ? "ATR " + B.rule.atrFilter + "%↑ 제외 · " : "") + ((B.rule && B.rule.valueFilter) || "100억↑ (100~500억 우선 · 500억 초과 허용)")],
      ["거래대금 필터", (A.rule && A.rule.valueFilter) || "20일 평균 15억↑만 (상한 없음)", (B.rule && B.rule.valueFilter) || "100억↑ (100~500억 우선 · 500억 초과 허용)"],
      ["RSI(14)", "참고 지표", (B.rule && B.rule.rsi) || "가점·참고 태그 (제외 조건 아님)"],
      ["시장 국면 필터", "기록용 — 상한 미적용", (B.rule && B.rule.gate) || "KOSPI 종가 > 20SMA일 때만 신규 진입 · 하회 시 관망(신규 진입 보류)"],
      ["시초가 갭 처리", "＋2~5% 1/3만 · ＋2% 미만 50/50 분할", "＋2% 이상 전면 진입 금지"],
      ["분할 매수", "1차 1/2 + 눌림 1/2", "리스크 관리용(2차 -3% 1회)"],
      ["리스크 규칙", "기록용 — 상한 미적용", riskShort]
    ].map(function (r) {
      return '<div class="param"><div class="pl">' + esc(r[0]) + '</div>' +
        '<div class="pr"><span class="ptag a">A</span><span>' + esc(r[1] || "—") + '</span></div>' +
        '<div class="pr"><span class="ptag b">B</span><span>' + esc(r[2] || "—") + '</span></div></div>';
    }).join("");

    $("#compareBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>Track A(비교 관찰군) vs Track B(관찰 트랙 · EXP-001 기각)</h2><span class="aside">' + esc((D.meta || {}).baseDateLabel || "") + '</span></div>' +
        verifyBannerHtml(true) +
        '<div class="note" id="compareDa4Note" role="note" style="margin:6px 0 8px"><b>DA4 · ' + esc(((A.da4 || {}).roleWarning) || "비교 관찰군(검증 무관 · EV 음수 구간 경고)") + '</b> — ' +
          esc(((A.da4 || {}).label) || "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용)") + '. ' +
          esc(((A.da4 || {}).researchContract) || "연구 계약(Track B: ATR≤5% · 100억↑)과 다름 — 서비스 Track A는 상한 없음(감사 DA4)") + '.</div>' +
        '<div class="vs">' + vsCard(A, "a", aPill) + vsCard(B, "b", bPill) + '</div>' +
        hintsRow(["gap", "atr14", "split", "stop"]) +
        '<details class="fold"><summary>트랙 역할 · 선정 신호 · 필터 · 분할 방식 비교</summary><div class="params">' + rows + '</div></details>' +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 6b. 렌더 — 오늘 제외(탈락)·교체 종목 (data.replacements)
   *   항목: {track, droppedName, droppedCode, verdict, droppedPct, reason,
   *          addedName, addedCode, addedClose, addedChange, addedTarget,
   *          addedMarket, addedSector, addedReason}
   *   루트 배열 또는 {asOf, label, rows:[…]} 객체 둘 다 받는다.
   * ------------------------------------------------------------------ */
  function replacementRows() {
    var rep = D.replacements;
    var list = Array.isArray(rep) ? rep : (rep && Array.isArray(rep.rows) ? rep.rows : []);
    return list.filter(function (r) { return r && (r.droppedName || r.addedName); });
  }
  function replacementAsOf() {
    var rep = D.replacements;
    var d = (Array.isArray(rep) ? "" : (rep && (rep.asOf || rep.label))) || D.replacementsAsOf || "";
    return String(d || (D.meta || {}).baseDateLabel || "");
  }

  function renderReplacements() {
    var box = $("#replacementsBox");
    if (!box) return;
    var rows = replacementRows();
    if (!rows.length) { box.innerHTML = ""; return; }

    var asOf = replacementAsOf();
    var asOfTxt = /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? mmdd(asOf) : asOf;
    var trkA = rows.filter(function (r) { return String(r.track || "A").toUpperCase() !== "B"; }).length;
    var trkB = rows.length - trkA;

    function tag(t) {
      var id = String(t || "A").toUpperCase() === "B" ? "B" : "A";
      return '<span class="ptag ' + id.toLowerCase() + '" title="Track ' + id + '">' + id + '</span>';
    }
    function pv(v) { return (v === null || v === undefined || isNaN(v)) ? "—" : pct(v); }
    function addedHtml(r) {
      var sub = [r.addedMarket, r.addedSector].filter(function (x) { return !!x; }).map(esc).join(" · ");
      return '<b>' + esc(r.addedName) + '</b> <span class="tiny muted nw">' + esc(r.addedCode || "") + '</span>' +
        (sub ? '<div class="tiny muted">' + sub + '</div>' : '') +
        (r.addedClose ? '<div class="tiny num nw">종가 ' + nf(r.addedClose) +
          ' <span class="' + signCls(r.addedChange) + '">' + pv(r.addedChange) + '</span>' +
          (r.addedTarget ? ' · 목표 ' + nf(r.addedTarget) : '') + '</div>' : '') +
        (r.addedReason ? '<div class="tiny muted rep-sub">' + esc(r.addedReason) + '</div>' : '');
    }

    var wide = '<div class="tbl-wrap reps-wide"><table class="min reps"><thead><tr>' +
        '<th class="c">트랙</th><th>제외 종목</th><th class="r">판정 · 당일</th><th>탈락 사유</th><th class="rep-addcol">대체 신규 종목</th>' +
      '</tr></thead><tbody>' + rows.map(function (r) {
        return '<tr>' +
          '<td class="c">' + tag(r.track) + '</td>' +
          '<td><b>' + esc(r.droppedName) + '</b><div class="tiny muted nw">' + esc(r.droppedCode || "") + '</div></td>' +
          '<td class="r"><div>' + verdictPill(r.verdict) + '</div>' +
            '<div class="tiny num nw ' + signCls(r.droppedPct) + '">' + pv(r.droppedPct) + '</div></td>' +
          '<td class="rep-why">' + esc(r.reason || "") + '</td>' +
          '<td class="rep-addcol">' + addedHtml(r) + '</td>' +
        '</tr>';
      }).join("") + '</tbody></table></div>';

    var narrow = '<div class="reps-narrow">' + rows.map(function (r) {
      return '<div class="rep-card">' +
        '<div class="rep-top">' + tag(r.track) +
          '<b class="rep-nm">' + esc(r.droppedName) + '</b>' +
          '<span class="tiny muted nw">' + esc(r.droppedCode || "") + '</span>' +
          '<span class="rep-verd">' + verdictPill(r.verdict) +
            ' <b class="num nw ' + signCls(r.droppedPct) + '">' + pv(r.droppedPct) + '</b></span>' +
        '</div>' +
        '<div class="tiny rep-why">' + esc(r.reason || "") + '</div>' +
        '<div class="rep-flow"><span aria-hidden="true">↓</span><span class="tiny muted">대체 신규</span></div>' +
        '<div class="rep-new">' + addedHtml(r) + '</div>' +
      '</div>';
    }).join("") + '</div>';

    box.innerHTML =
      '<div class="card reps">' +
        '<div class="card-head"><h2>🔄 오늘 제외(탈락)·교체 종목</h2>' +
          '<span class="aside">' + esc(asOfTxt) + ' 종가 기준 · ' + rows.length + '건</span></div>' +
        '<p class="tiny muted" style="margin:0 0 9px">직전 추천에서 <b>빠진 종목과 그 사유</b>, 대신 <b>새로 넣은 종목</b>입니다.' +
          ' 제외는 오늘 추천 목록에서 빼는 뜻이며, 보유 중인 종목을 기계적으로 팔라는 신호는 아닙니다.</p>' +
        wide + narrow +
        hintsRow(["target", "ecc20", "gap", "rs", "flow"]) +
        '<p class="tiny muted" style="margin:6px 0 0">' +
          (trkA ? 'Track A ' + trkA + '건' : '') + (trkA && trkB ? ' · ' : '') + (trkB ? 'Track B ' + trkB + '건' : '') +
          ' — 판정은 제외 직전 거래일 종가 기준입니다.</p>' +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 6c. 렌더 — 📰 시장 공통 이슈 (data.commonIssues)
   *   [{date, time, cat, impact, title, summary}] — impact: 호재 / 주의 / 참고
   *   {asOf, items:[…]} 형태도 받는다. 종목별 이슈는 picks[].issues 로 각 종목 상세에 뜬다.
   * ------------------------------------------------------------------ */
  function issueImpactPill(v) {
    var s = String(v || "").trim();
    if (!s) return "";
    var cls = /호재|수혜|상향/.test(s) ? "up" : /주의|악재|위험|하향/.test(s) ? "warn" : "acc";
    return '<span class="pill sm ' + cls + '">' + esc(s) + '</span>';
  }
  function issueWhen(it) {
    var d = /^\d{4}-\d{2}-\d{2}$/.test(String(it.date || "")) ? mmdd(it.date) : String(it.date || "");
    return (d + (it.time ? " " + it.time : "")).trim();
  }
  function commonIssueItems() {
    var src = D.commonIssues;
    var list = Array.isArray(src) ? src : (src && Array.isArray(src.items) ? src.items : []);
    return list.filter(function (x) { return x && (x.title || x.summary); });
  }

  function renderCommonIssues() {
    var box = $("#issuesBox");
    if (!box) return;
    var items = commonIssueItems();
    if (!items.length) { box.innerHTML = ""; return; }

    var src = D.commonIssues || {};
    var asOf = (Array.isArray(src) ? "" : (src.asOf || src.label)) || D.commonIssuesAsOf || "";
    if (!asOf) {
      asOf = items.map(function (x) { return String(x.date || ""); }).sort().pop() || (D.meta || {}).baseDate || "";
    }
    var asOfTxt = /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? mmdd(asOf) : asOf;

    var html = items.map(function (it) {
      return '<div class="issue">' +
        '<div class="issue-top">' + issueImpactPill(it.impact) +
          (it.cat ? '<span class="chip">' + esc(it.cat) + '</span>' : '') +
          '<span class="tiny muted issue-date nw">' + esc(issueWhen(it)) + '</span>' +
        '</div>' +
        '<div class="issue-ti">' + esc(it.title || it.summary) + '</div>' +
        (it.title && it.summary ? '<div class="issue-sum tiny muted">' + esc(it.summary) + '</div>' : '') +
      '</div>';
    }).join("");

    box.innerHTML =
      '<div class="card issues">' +
        '<div class="card-head"><h2>📰 시장 공통 이슈</h2>' +
          '<span class="aside">' + esc(asOfTxt) + ' · ' + items.length + '건</span></div>' +
        '<div class="issue-list">' + html + '</div>' +
        '<p class="tiny muted" style="margin:8px 0 0">시장·정책·수급 공통 재료입니다. 종목별 뉴스는 아래 각 종목 상세에 따로 표시됩니다.</p>' +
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

  function pickSummaryTable(list, stopLabel, stopKey) {
    return (list || []).map(function (p) {
      var tp1 = (p.firstTakeProfit && p.firstTakeProfit.price) || Math.round((p.close || 0) * 1.05);
      var tp2 = (p.secondTakeProfit && p.secondTakeProfit.price) || p.target;
      return '<tr>' +
        '<td class="c">' + p.rank + '</td>' +
        '<td class="nm-cell"><b>' + esc(p.name) + '</b>' + profitBadge(p, true) + entryBlockBadge(p) +
          '<div class="tiny muted hide-xs">' + esc(p.code) + ' · ' + esc(p.market) + '</div></td>' +
        '<td class="r num">' + nf(p.close) + '<div class="tiny ' + signCls(p.change) + '">' + pct(p.change) + '</div></td>' +
        '<td class="r num up">' + nf(tp1) + '</td>' +
        '<td class="r num up">' + nf(tp2) + '</td>' +
        '<td class="r num down">' + nf(p[stopKey]) + '</td>' +
        '<td class="r num hide-xs">' + (p.atr || 0).toFixed(1) + '%</td>' +
      '</tr>';
    }).join("");
  }

  function pickIssuesHtml(p) {
    var list = p.issues || p.news;
    if (!Array.isArray(list)) return "";
    list = list.filter(function (x) { return x && (x.title || x.summary); });
    if (!list.length) return "";
    return '<div class="pick-news">' +
      '<h4>📰 종목 주요 이슈 · 뉴스</h4>' +
      '<div class="issue-list">' + list.map(function (it) {
        return '<div class="issue">' +
          '<div class="issue-top">' + issueImpactPill(it.impact) +
            '<span class="tiny muted issue-date nw">' + esc(issueWhen(it)) + '</span>' +
          '</div>' +
          '<div class="issue-ti">' + esc(plainTxt(it.title || it.summary)) + '</div>' +
          (it.title && it.summary ? '<div class="issue-sum tiny muted">' + esc(plainTxt(it.summary)) + '</div>' : '') +
        '</div>';
      }).join("") + '</div>' +
    '</div>';
  }

  function heatPill(p, trackId) {
    var flags = heatFlags(p, trackId);
    if (!flags.length) return "";
    return '<span class="heat" title="과열 주의 · ' + esc(flags.join(" / ")) + '">🔥 과열</span>';
  }

  /* ---- v4: 재무 건전성 배지 (✅ 흑자 / ⚠️ 적자 / ⚪ 혼조 / ⚠ 확인 불가 — 조회 실패는 직전 값을 현재값처럼 쓰지 않음) ---- */
  function profitBadge(p, compact) {
    var s = p && (p.profitStatus || (p.profit && p.profit.status));
    s = String(s || "").trim();
    if (!s || /^미확인$|모름/.test(s)) return "";
    if (/확인 불가|조회 실패/.test(s)) {
      var stale = !!(p && (p.profitStale || (p.profitDetail && p.profitDetail.stale)));
      var asOf = p && (p.profitAsOf || (p.profitDetail && p.profitDetail.asOf));
      var days = (p && p.profitStaleDays !== undefined && p.profitStaleDays !== null) ? Number(p.profitStaleDays) : null;
      /* 2026-12-22: 직전 정상 profitAsOf 가 있으면 경과 일수(profitStaleDays)를 함께 — 확인 불가 자체는 그대로 */
      var staleTxt = "";
      if (stale && asOf) {
        staleTxt = (days !== null && !isNaN(days))
          ? "직전 정상 " + days + "일 전(" + asOf + ")"
          : "직전 확인 " + asOf;
      }
      var label = "확인 불가" + (staleTxt ? " · " + staleTxt : "");
      var tt = [p && p.profitNote, stale && asOf ? "직전 확인 " + asOf : "", "조회 실패 — 직전 값을 현재값처럼 쓰지 않음"].filter(function (x) { return !!x; }).join(" · ");
      return '<span class="pb warn' + (compact ? " only" : "") + '" title="' + esc(tt || "재무 확인 불가") + '">⚠' + (compact ? "" : " " + esc(label)) + '</span>';
    }
    var cls = /흑자/.test(s) ? "ok" : /적자/.test(s) ? "bad" : "neu";
    var ico = /흑자/.test(s) ? "✅" : /적자/.test(s) ? "⚠️" : "⚪";
    var txt = /흑자/.test(s) ? "흑자" : /적자/.test(s) ? "적자" : "혼조";
    var title = [txt, p.profitNote, p.profitDetail && p.profitDetail.source, p.profitAsOf ? "기준 " + p.profitAsOf : ""].filter(function (x) { return !!x; }).join(" · ");
    return '<span class="pb ' + cls + (compact ? " only" : "") + '" title="' + esc(title) + '">' + ico +
      (compact ? "" : " " + txt) + '</span>';
  }

  /* ---- 2026-12-22: 제외 분류(eligibility) 배지 — 분류 미수신이면 통과 금지(확인 불가) ---- */
  function eligBadge(p, compact) {
    var e = p && p.eligibility;
    if (!e || typeof e !== "object") return "";
    var st = String(e.status || "");
    if (st === "통과") return compact ? "" : '<span class="pb ok" title="제외 분류 확인 통과">✔ 분류 통과</span>';
    var cls = st === "제외" ? "bad" : "warn";
    var txt = st === "제외" ? "제외 대상" : "분류 확인 불가";
    var tt = [(e.reasons || []).join(" / "), (e.missing || []).length ? "미수신: " + e.missing.join(", ") : "", e.rule || ""].filter(function (x) { return !!x; }).join(" · ");
    return '<span class="pb ' + cls + (compact ? " only" : "") + '" title="' + esc(tt) + '">' + (st === "제외" ? "⛔" : "❔") + (compact ? "" : " " + txt) + '</span>';
  }

  /* ---- 2026-12-22 감사: 확인 불가·제외 종목의 진입 차단 잠금 배지 ---- */
  function entryBlockBadge(p) {
    if (!p || p.entryBlocked !== true) return "";
    var isElig = p.eligibilityBlocked === true;
    var txt = isElig ? "🔒 진입 차단 · 확인 불가" : "⛔ 진입 금지";
    var tt = p.entryBlockedReason || (isElig ? "제외 분류 확인 불가(또는 만료) — 후보 통과 금지(확인 불가)" : "진입 금지 표시");
    return '<span class="pb ' + (isElig ? "warn" : "bad") + '" data-lock="1" title="' + esc(tt) + '">' + txt + '</span>';
  }

  /* ---- 2026-12-22: Track B 신호 태그(경과일·RSI 등급·CMF·거래대금 구간·ATR) ---- */
  function trackBSignalHtml(p) {
    var t = p && p.trackBSignal;
    if (!t) return "";
    if (t.status === "확인 불가" || t.integrity === "error") {
      return '<div class="tb-sig tiny" style="margin-top:6px;line-height:1.55">' +
        '<b>Track B 신호 태그</b> — <span class="warn">확인 불가</span> · 일봉 무결성 오류로 신호 계산을 중단했습니다.' +
        ((t.issues || []).length ? ' <span class="muted">(' + esc(t.issues.slice(0, 3).join(' / ')) + ')</span>' : '') + '</div>';
    }
    var bits = [];
    bits.push("매집봉 경과 " + (t.elapsedDays != null ? t.elapsedDays + "일(" + (t.elapsedBand || "") + ")" : "20일 내 없음"));
    bits.push("CMF20 " + (t.cmf20 == null ? "—" : (t.cmf20 > 0 ? "+" : "") + Number(t.cmf20).toFixed(3)) + (t.cmfPositive ? " >0" : " ≤0"));
    bits.push("ATR " + (t.atr14Pct == null ? "—" : Number(t.atr14Pct).toFixed(2) + "%"));
    bits.push("거래대금 " + (t.tv20Eok == null ? "—" : nf(t.tv20Eok, 1) + "억") + " (" + (t.tv20Band || "—") + ")");
    bits.push("RSI14 " + (t.rsi14 == null ? "—" : Number(t.rsi14).toFixed(1)) + " · " + (t.rsiGrade || "—") + " (가점/참고 · 제외 아님)");
    var integ = t.integrity || {};
    var iw = (integ.issues || []).length;
    return '<div class="tb-sig tiny" style="margin-top:6px;line-height:1.55">' +
      '<b>Track B 신호 태그</b> (C · 모의 관찰 · EXP-001 기각 · 매수 금지) — ' + esc(bits.join(" · ")) +
      ((t.failed || []).length ? '<div class="tiny" style="color:var(--warn)">필수 미달: ' + esc(t.failed.join(", ")) + '</div>' : '<div class="tiny" style="color:var(--ok)">필수 4종 통과</div>') +
      (iw ? '<div class="tiny" style="color:var(--warn)">일봉 무결성 주의: ' + esc((integ.issues || []).slice(0, 3).join(" / ")) + '</div>' : '') +
      '<div class="tiny muted">' + esc(t.rule || "") + '</div></div>';
  }

  /* ---- v4: 매수 진입 구간(눌림 대기/즉시) + 1차·2차 익절 + 1년 승률 ---- */
  function planHtml(p) {
    var e = p.pullbackEntry, f = p.firstTakeProfit, s2 = p.secondTakeProfit, w = p.winRate1y;
    if (!e && !f && !w) return "";
    var html = '<div class="planbox">';
    if (p.dataIntegrity && p.dataIntegrity.status === "확인 불가") {
      html += '<div class="tiny" style="color:var(--warn)">⚠ 일봉 무결성·확정종가 확인 불가 — 눌림·승률 계산을 중단했습니다: ' +
        esc((p.dataIntegrity.issues || []).slice(0, 2).join(" / ")) + '</div>';
    }
    if (e) {
      var wait = !!e.overheated || /눌림/.test(String(e.mode || ""));
      var price = (wait && e.zoneLow && e.zoneHigh)
        ? nf(e.zoneLow) + " ~ " + nf(e.zoneHigh) + "원"
        : nf(e.basis) + "원 부근";
      html += '<div class="plan-e ' + (wait ? "wait" : "now") + '">' +
        '<span class="ptag2">' + (wait ? "눌림 대기" : "즉시·분할 가능") + '</span>' +
        '<div class="plan-main">' +
          '<b class="num">' + price + '</b>' +
          (e.chaseCap ? ' <span class="tiny muted">· 추격 상한 ' + nf(e.chaseCap) + '원</span>' : '') +
          (e.note ? '<div class="tiny muted">' + esc(e.note) + '</div>' : '') +
          (e.reason ? '<div class="why">🔥 ' + esc(e.reason) + '</div>' : '') +
        '</div></div>';
    }
    var tps = [];
    if (f && f.price) {
      tps.push('<div class="tp"><span>1차 절반 익절 <b>+' + (f.pct || 5).toFixed(1) + '%</b></span>' +
        '<b class="num up">' + nf(f.price) + '원</b></div>');
    }
    var t2 = (s2 && s2.price) || p.target;
    if (t2) {
      tps.push('<div class="tp"><span>2차 최종 목표 <b>+' + ((s2 && s2.pct) || 10).toFixed(1) + '%</b></span>' +
        '<b class="num up">' + nf(t2) + '원</b></div>');
    }
    if (tps.length) html += '<div class="tps">' + tps.join("") + '</div>';
    if (f && f.note) html += '<div class="tiny muted" style="margin-top:4px">' + esc(f.note) + '</div>';
    if (f && f.remainingStop) {
      var rs = f.remainingStop;
      html += '<div class="tiny" style="margin-top:3px">🛡 <b>반익절 후 잔여 손절선 → 본절 ' + esc(rs.bufferPct || 0) + '% (' +
        (rs.exitBasis === "close" ? "종가 기준" : "장중 기준") + ')</b> · ' + nf(rs.price) + '원 종가 이탈 시 청산 <span class="muted">(-7% 유지 아님 · 설정값 ' +
        (rs.options || [0, -1]).join("/") + '%)</span></div>';
    }
    if (p.stagedEntry) {
      var sg = p.stagedEntry;
      html += '<div class="tiny" style="margin-top:2px">🪜 <b>2차 분할 진입(50%)</b> — -3~4% 눌림·지지 확인 시 ' +
        nf(sg.secondZoneLow) + '~' + nf(sg.secondZoneHigh) + '원 · <b>손절선 이탈 시 2차 진입 금지</b></div>';
    }
    if (w && w.status === "ok") {
      html += '<div class="win">' +
        '<span class="wk">📊 최근 1년 승률</span>' +
        '<b class="num ' + (Number(w.winRate) >= 50 ? "up" : "") + '">' + w.winRate + '%</b>' +
        '<span class="tiny muted">' + w.wins + '/' + w.trades + '회</span>' +
        '<span class="tiny muted">손익비 ' + (w.payoff === null || w.payoff === undefined ? "—" : w.payoff) + '</span>' +
        '<span class="tiny muted">평균 ' + w.avgHold + '일</span>' +
        '<span class="tiny muted">+5% 도달 ' + w.hit5Pct + '%</span>' +
        '</div>' +
        '<div class="tiny" style="margin-top:3px;color:var(--warn)">⚠ ' + esc(w.priceBasisNote || "네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가 아님(최근 12/16~12/24 7거래일만 분봉 정규장)") + '</div>' +
        '<div class="tiny muted" style="margin-top:2px">' + esc(w.start || "") + '~' + esc(w.end || "") +
          ' · ' + esc(w.rule || "") + ' 단순 시궐미션 — 과거 결과이며 미래 수익을 보장하지 않습니다.</div>';
    } else if (w && w.status) {
      html += '<div class="win"><span class="wk">📊 최근 1년 승률</span>' +
        '<span class="tiny muted">' + esc(w.status) + (w.note ? " · " + esc(w.note) : "") + '</span></div>';
    }
    html += '</div>';
    return html;
  }

  /* ---- v4.1: 카드 맨 앞 4종 — ① 판정 ② 익절/손절 ③ 시초가·눌림 ④ 섹터·사유 ---- */
  function plainTxt(s) {
    return String(s || "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();
  }
  function shortSector(p) {
    var s = plainTxt(p && p.sector);
    if (!s) return plainTxt(p && p.market);
    return s.split("(")[0].replace(/[\s·]+$/, "").trim();
  }
  function pickVerdict(p, trackId) {
    if (!p) return { cls: "go", label: "즉시·분할 가능" };
    if (p.entryBlocked === true) {
      if (p.eligibilityBlocked === true) return { cls: "ban", label: "진입 차단 · 확인 불가" };
      return { cls: "ban", label: "진입 금지" };
    }
    if (p.heatBlocked === true) return { cls: "ban", label: "진입 금지" };
    var e = p.pullbackEntry || {};
    if (e.overheated || /눌림|대기/.test(String(e.mode || ""))) return { cls: "wait", label: "눌림 대기" };
    if (Number(p.change) >= 5 && heatFlags(p, trackId).length) return { cls: "wait", label: "눌림 대기" };
    return { cls: "go", label: "즉시·분할 가능" };
  }
  function pickWhy(p) {
    var s = plainTxt(p && p.summary);
    if (!s) return "";
    var cut = s.indexOf(". ");
    if (cut > 24 && cut < 96) s = s.slice(0, cut + 1);
    if (s.length > 86) s = s.slice(0, 84).replace(/[\s,·—\-]+$/, "") + "…";
    return s;
  }

  function pickCardHtml(p, trackId) {
    var isB = trackId === "B";
    var stopLbl = isB ? "-7%" : "-5%";
    var stopVal = isB ? p.stop7 : p.stop;
    var refLbl = isB ? "참고 손절 (-5% / -10%)" : "참고 손절 (-7% / -10%)";
    var refVal = isB ? (nf(p.stop) + " / " + nf(p.stop10)) : (nf(p.stop7) + " / " + nf(p.stop10));
    var holdLbl = isB ? "B " + esc(p.holdB || "15거래일") : "A " + esc(p.holdA) + " · B " + esc(p.holdB);
    var code = esc(p.code);
    var naver = "https://finance.naver.com/item/main.naver?code=" + encodeURIComponent(p.code || "");
    var e = p.pullbackEntry || {};
    var tp1 = (p.firstTakeProfit && p.firstTakeProfit.price) || Math.round((p.close || 0) * 1.05);
    var tp2 = (p.secondTakeProfit && p.secondTakeProfit.price) || p.target || Math.round((p.close || 0) * 1.1);
    var tp1p = (p.firstTakeProfit && p.firstTakeProfit.pct) || 5;
    var tp2p = (p.secondTakeProfit && p.secondTakeProfit.pct) || 10;
    var vd = pickVerdict(p, trackId);
    var gapCap = isB ? p.gapBanB : p.gapBanA;
    var gapMax = isB ? 2 : 5;
    var zone = (e.zoneLow && e.zoneHigh) ? nf(e.zoneLow) + "~" + nf(e.zoneHigh) : "";
    var entryChip = zone
      ? '<span><i>눌림</i><b class="num">' + zone + '</b></span>'
      : (e.basis ? '<span><i>진입가</i><b class="num">' + nf(e.basis) + '</b> 부근</span>' : "");
    var why = pickWhy(p);
    var sec = shortSector(p);
    var evVal = (p && p.oos) ? p.oos.ev : null;
    var evWarn = (trackId === "A" && typeof evVal === "number" && evVal < 0)
      ? '<span class="pill sm up" data-ev-warning="1" title="비교 관찰군(검증 무관 · EV 음수 구간 경고)">EV 음수 ' + pct(evVal) + '</span>' : "";
    return '<div class="pick" data-pick="' + p.rank + '" data-code="' + code + '">' +
      '<button type="button" class="pick-head" aria-expanded="false">' +
        '<span class="ph1">' +
          '<span class="rno">' + p.rank + '</span>' +
          '<b class="pn">' + esc(p.name) + '</b>' +
          '<span class="px"><b class="num">' + nf(p.close) + '</b><em class="num ' + signCls(p.change) + '">' + pct(p.change) + '</em></span>' +
          '<span class="chev" aria-hidden="true">▾</span>' +
        '</span>' +
        '<span class="ph2">' +
          '<span class="jv ' + vd.cls + '">' + vd.label + '</span>' +
          profitBadge(p) + heatPill(p, trackId) + eligBadge(p) + entryBlockBadge(p) + evWarn +
        '</span>' +
        '<span class="ph3">' +
          '<span class="ps"><i>1차 +' + tp1p + '%</i><b class="num up">' + nf(tp1) + '</b></span>' +
          '<span class="ps"><i>2차 +' + tp2p + '%</i><b class="num up">' + nf(tp2) + '</b></span>' +
          '<span class="ps"><i>손절 ' + stopLbl + '</i><b class="num down">' + nf(stopVal) + '</b></span>' +
        '</span>' +
        '<span class="ph4">' +
          '<span><i>시초가</i><b class="num">' + nf(gapCap) + '</b>↑ 금지 (+' + gapMax + '%)</span>' +
          entryChip +
          (p.stagedEntry ? '<span><i>2차 눌림</i><b class="num">' + nf(p.stagedEntry.secondZoneLow) + '~' + nf(p.stagedEntry.secondZoneHigh) + '</b></span>' : '') +
        '</span>' +
        '<span class="ph5">' + (sec ? '<b>' + esc(sec) + '</b> · ' : '') + esc(why) + '</span>' +
      '</button>' +
      '<div class="pick-body">' +
        (p.summary ? '<p class="pick-sum">' + esc(plainTxt(p.summary)) + '</p>' : '') +
        trackBSignalHtml(p) +
        (p.eligibility && p.eligibility.status !== "통과"
          ? '<div class="tiny" style="margin-top:4px;color:' + (p.eligibility.status === "제외" ? 'var(--up)' : 'var(--warn)') + '">' +
            (p.eligibility.status === "제외" ? '⛔ 제외 분류 해당: ' : '❔ 제외 분류 미수신 — 후보 통과 보류(확인 불가): ') +
            esc(((p.eligibility.reasons || []).join(' / ') || '') + ((p.eligibility.missing || []).length ? ' · 미수신: ' + p.eligibility.missing.join(', ') : '')) + '</div>' : '') +
        pickIssuesHtml(p) +
        planHtml(p) +
        '<div class="chart-head">' +
          '<h4>최근 60거래일 일봉 · 20일선</h4>' +
          '<div class="chart-links">' +
            '<button type="button" class="mini copy-btn" data-copy="' + code + '" aria-label="종목코드 ' + code + ' 복사">📋 ' + code + ' 복사</button>' +
            '<button type="button" class="mini add-hold" data-name="' + esc(p.name) + '" data-code="' + code + '" data-track="' + trackId + '" data-price="' + (p.close || 0) + '" data-target="' + (p.target || 0) + '" data-stop="' + stopVal + '">💼 내 보유에 추가</button>' +
            '<a class="mini naver" href="' + naver + '" target="_blank" rel="noopener noreferrer">네이버 증권 실시간 보기 ↗</a>' +
            '<a class="mini mable-btn" href="' + mableHref() + '" data-code="' + code + '" title="' + esc(mableTitle()) + '" target="_blank" rel="noopener noreferrer">📱 M-able 열기</a>' +
          '</div>' +
        '</div>' +
        '<div class="chartbox" data-track="' + trackId + '" data-code="' + code + '">' +
          '<div class="chart-empty tiny muted">차트를 그리는 중…</div>' +
        '</div>' +
        '<div class="legend chart-legend">' +
          '<span><i style="background:var(--ok)"></i>목표 ' + nf(p.target) + ' (+10%)</span>' +
          '<span><i style="background:var(--acc)"></i>현재 종가 ' + nf(p.close) + '</span>' +
          '<span><i style="background:var(--up)"></i>손절 ' + nf(stopVal) + ' (' + stopLbl + ')</span>' +
          '<span><i style="background:var(--gold)"></i>20일선</span>' +
          '<span><i style="background:var(--dim-2)"></i>거래량</span>' +
        '</div>' +
        '<h4>매매 기준 · Track ' + trackId + ' (손절 ' + stopLbl + ')</h4>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' +
          '<tr><th>기준가 ' + hint("base") + '</th><td class="r num">' + won(p.close) + '</td></tr>' +
          (p.pullbackEntry && p.pullbackEntry.zoneHigh
            ? '<tr><th>눌림 매수 구간</th><td class="r num">' + won(p.pullbackEntry.zoneLow) + ' ~ ' + won(p.pullbackEntry.zoneHigh) + '</td></tr>'
            : (p.pullbackEntry && p.pullbackEntry.chaseCap
              ? '<tr><th>추격 금지 상한</th><td class="r num">' + won(p.pullbackEntry.chaseCap) + ' 이상</td></tr>' : '')) +
          '<tr><th>목표가 (+10%) ' + hint("target") + '</th><td class="r num up">' + won(p.target) + '</td></tr>' +
          (p.firstTakeProfit && p.firstTakeProfit.price
            ? '<tr><th>1차 절반 익절 (+5%)</th><td class="r num up">' + won(p.firstTakeProfit.price) + '</td></tr>' : '') +
          (p.firstTakeProfit && p.firstTakeProfit.remainingStop
            ? '<tr><th>반익절 후 잔여 손절 (본절 ' + esc(p.firstTakeProfit.remainingStop.bufferPct || 0) + '% · 종가)</th><td class="r num down">' + won(p.firstTakeProfit.remainingStop.price) + ' 아래 종가 이탈 시</td></tr>' : '') +
          (p.stagedEntry
            ? '<tr><th>2차 분할 진입 (50%)</th><td class="r num">' + won(p.stagedEntry.secondZoneLow) + ' ~ ' + won(p.stagedEntry.secondZoneHigh) + ' <span class="muted">-3~4% 눌림·지지</span></td></tr>' : '') +
          '<tr><th>손절가 ' + stopLbl + ' ' + hint("stop") + '</th><td class="r num down">' + won(stopVal) + '</td></tr>' +
          '<tr><th>' + refLbl + '</th><td class="r num muted">' + refVal + '</td></tr>' +
          '<tr><th>진입 금지 (시초가) ' + hint("ban") + '</th><td class="r num">' + won(isB ? p.gapBanB : p.gapBanA) + ' 이상</td></tr>' +
          '<tr><th>보유 ' + hint("hold") + '</th><td class="r">' + holdLbl + '</td></tr>' +
          '<tr><th>ATR(14) ' + hint("atr14") + '</th><td class="r num">' + (p.atr || 0).toFixed(1) + '%</td></tr>' +
        '</tbody></table></div>' +
        calcHtml(p, trackId) +
        ((p.split || []).length ? '<h4>분할 매수 ' + hint("split") + '</h4><ul>' + p.split.map(function (x) {
          return '<li><b>' + esc(x.step) + (x.weight ? " " + esc(x.weight) : "") + '</b> — ' + esc(x.when) + '</li>';
        }).join("") + '</ul>' : '') +
        (p.score ? '<h4>' + (isB ? '4축 점수 · 보조 참고 (Track A 기준)' : '4축 점수') + ' · 합계 ' + (p.score.total || "—") + '/100</h4>' + scoreBars(p.score) : '') +
        ((p.reasons || []).length ? '<h4>선정 근거</h4><ul>' + p.reasons.map(function (r) { return '<li>' + esc(plainTxt(r)) + '</li>'; }).join("") + '</ul>' : '') +
        ((p.risks || []).length ? '<h4>리스크 (같은 비중으로)</h4><ul class="risk">' + p.risks.map(function (r) { return '<li>' + esc(plainTxt(r)) + '</li>'; }).join("") + '</ul>' : '') +
        ((p.invalidation || []).length ? '<h4>진입 금지 · 무효화 조건</h4><ul class="risk">' + p.invalidation.map(function (r) { return '<li>' + esc(plainTxt(r)) + '</li>'; }).join("") + '</ul>' : '') +
        '<h4>시총 · 거래대금 · OOS</h4>' +
        '<div class="tbl-wrap"><table class="min"><tbody><tr>' +
          '<td>시총 <b class="num">' + nf(p.mcap) + '억</b></td>' +
          '<td>20일 거래대금 ' + hint("value20") + ' <b class="num">' + nf(p.value20, 1) + '억</b></td>' +
          '<td>OOS 도달 ' + hint("hit") + ' <b class="num">' + (p.oos ? p.oos.hit : "—") + '%</b></td>' +
          '<td>OOS 기대값 ' + hint("ev") + ' <b class="num">' + pct(p.oos && p.oos.ev) + '</b></td>' +
        '</tr></tbody></table></div>' +
        (trackId === "A" && typeof evVal === "number" && evVal < 0
          ? '<p class="tiny" id="evWarn-' + code + '" style="margin:4px 0 0;color:var(--warn)"><b>⚠ EV 음수 ' + pct(evVal) +
            '</b> — 비교 관찰군(검증 무관 · EV 음수 구간 경고). 매수 추천이 아닙니다.</p>' : '') +
      '</div>' +
    '</div>';
  }

  /* KB증권 M-able 앱 바로가기 — 기기별로 안전한 링크
   *  · Android: intent:// (공식 패키지 com.kbsec.mts.iplustarngm2) + 미설치 시 Play 스토어
   *  · iOS: KB증권 공식 앱 다운로드 안내
   *  · PC(Windows/Mac): Play 스토어 앱 정보 페이지
   */
  var MABLE_PKG = "com.kbsec.mts.iplustarngm2";
  var MABLE_STORE = "https://play.google.com/store/apps/details?id=" + MABLE_PKG;
  var MABLE_KB = "https://www.kbsec.com/go.able?linkcd=m06020011";

  function mableHref() {
    var ua = navigator.userAgent || "";
    if (/Android/i.test(ua)) {
      return "intent://#Intent;package=" + MABLE_PKG +
        ";S.browser_fallback_url=" + encodeURIComponent(MABLE_STORE) + ";end";
    }
    if (/iPhone|iPad|iPod/i.test(ua)) return MABLE_KB;
    return MABLE_STORE;
  }
  function mableTitle() {
    var ua = navigator.userAgent || "";
    if (/Android/i.test(ua)) return "KB증권 M-able 앱을 엽니다(미설치 시 Play 스토어)";
    if (/iPhone|iPad|iPod/i.test(ua)) return "KB증권 M-able 앱 다운로드 안내(공식 페이지)";
    return "PC에서는 Play 스토어의 M-able 앱 정보를 엽니다";
  }

  var toastTimer = null;
  function toast(msg) {
    var t = $("#toast");
    if (!t) {
      t = document.createElement("div");
      t.id = "toast";
      t.className = "toast";
      t.setAttribute("role", "status");
      t.setAttribute("aria-live", "polite");
      document.body.appendChild(t);
    }
    t.textContent = msg;
    t.classList.add("on");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { t.classList.remove("on"); }, 2400);
  }

  function copySilent(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(function () {});
        return;
      }
    } catch (e) { /* fallback */ }
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-1000px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (e) { /* 무시 */ }
  }

  function bindPicks(root) {
    $$(".pick", root).forEach(function (card) {
      var btn = $(".pick-head", card);
      btn.addEventListener("click", function () {
        var open = card.classList.toggle("open");
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) {
          var box = $(".chartbox", card);
          if (box && !box.getAttribute("data-drawn")) drawPickChart(box);
        }
      });
      $$(".copy-btn", card).forEach(function (cb) {
        cb.addEventListener("click", function (ev) {
          ev.stopPropagation();
          copyText(cb, cb.getAttribute("data-copy") || "");
        });
      });
      $$(".mable-btn", card).forEach(function (mb) {
        mb.addEventListener("click", function () {
          var code = mb.getAttribute("data-code") || "";
          copySilent(code);
          toast("종목코드 " + code + " 복사됨 · M-able 검색창에 붙여넣기");
        });
      });
      $$(".add-hold", card).forEach(function (ab) {
        ab.addEventListener("click", function (ev) {
          ev.stopPropagation();
          addHoldingFromPick(ab);
        });
      });
    });
  }

  /* 종목코드 1탭 복사 — 클립보드 API 실패 시 execCommand 로 대체 */
  function copyText(btn, text) {
    if (!btn) return;
    var label = btn.getAttribute("data-label") || btn.innerHTML;
    btn.setAttribute("data-label", label);
    function done(ok) {
      btn.classList.toggle("copied", ok);
      btn.innerHTML = ok ? "복사됨 ✓" : "복사 실패";
      window.setTimeout(function () {
        btn.classList.remove("copied");
        btn.innerHTML = btn.getAttribute("data-label") || label;
      }, 1600);
    }
    function fallback() {
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "-1000px";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, text.length);
        var ok = document.execCommand("copy");
        document.body.removeChild(ta);
        done(ok);
      } catch (e) { done(false); }
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
        return;
      }
    } catch (e) { /* 아래 fallback */ }
    fallback();
  }

  function filteredEmptyHtml(trackLabel, hidden) {
    var bits = [];
    if (hidden.price) bits.push("25만 원 초과 " + hidden.price + "종목");
    if (hidden.heat) bits.push("과열 주의 " + hidden.heat + "종목");
    return '<div class="empty" style="margin-top:6px"><b>필터로 모든 종목이 숨겨졌습니다</b>' +
      trackLabel + ' 추천 ' + (bits.length ? bits.join(" · ") + "이 " : "") + '제외됐습니다. 위 필터를 끄면 모두 보입니다.</div>';
  }

  function renderPicks() {
    var box = $("#picksBox");
    if (!box) return;
    box.hidden = TRACK !== "A";
    var A = (D.tracks || {}).A || {};
    var all = A.picks || [];
    var f = applyFilters(all, "A");
    var picks = f.list;
    var countTxt = picks.length !== all.length ? " · " + picks.length + "/" + all.length + "종목" : "";

    var roleA = trackRole("A");
    var da4 = (A.da4 && typeof A.da4 === "object") ? A.da4 : {};
    var negEv = all.filter(function (p) { return p && p.oos && typeof p.oos.ev === "number" && p.oos.ev < 0; });
    var da4Text = da4.label || "ATR·거래대금 상한 없음 (내부 코드 기준 20일 평균 거래대금 15억↑만 적용)";
    var da4Diff = da4.researchContract || "연구 계약(Track B: ATR≤5% · 100억↑)과 다름 — 서비스 Track A는 상한 없음(감사 DA4)";
    var da4NoteHtml = '<div class="note" id="trackADa4Detail" role="note" style="margin:6px 0 10px"><b>DA4 · 비교 관찰군(검증 무관 · EV 음수 구간 경고)</b> — ' +
      esc(da4Text) + '. <b>' + esc(da4Diff) + '</b>. OOS 기대값(EV) 기준 <span id="trackAEvNegCount">EV 음수 ' + negEv.length + '/' + all.length +
      '</span> — EV 음수 구간은 경고 배지로 표시합니다. Track A는 검증 대상이 아닌 비교 관찰군이며 매수 추천이 아닙니다.</div>';
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>' + esc(A.label) + ' · TOP ' + all.length + ' ' + roleBadge("A") + '</h2><span class="aside">' + esc(A.asOf || "") + ' 종가' + esc(countTxt) + '</span></div>' +
        '<div class="role-note watch"><b>' + esc(roleA.label) + '</b> — ' + esc(roleA.note) + '</div>' +
        da4NoteHtml +
        (picks.length
          ? '<div class="wide-only">' +
              '<div class="tbl-wrap"><table class="min picks-tbl"><thead><tr>' +
                '<th class="c">순위</th><th>종목</th><th class="r">종가</th><th class="r">1차 +5%</th><th class="r">2차 +10%</th><th class="r">손절 -5%</th><th class="r hide-xs">ATR</th>' +
              '</tr></thead><tbody>' + pickSummaryTable(picks, "-5%", "stop") + '</tbody></table></div>' +
              '<p class="tiny muted" style="margin:8px 0 0">가격은 원 단위. 1차(+5%)·2차(+10%)는 <b>매수 계획가</b> 기준(눌림 대기 종목은 눌림 구간 상단)입니다.</p>' +
            '</div>' +
            picks.map(function (p) { return pickCardHtml(p, "A"); }).join("")
          : filteredEmptyHtml("Track A", f.hidden)) +
        '<details class="fold"><summary>Track A 기준 · 읽는 법</summary><div class="note" style="margin-top:6px">' +
          '<b>카드 읽기</b> — 종목을 누르면 이슈·차트·투입금 계산기·선정 근거가 펼쳐집니다. 가격은 원 단위이고 1차·2차 익절가는 <b>매수 계획가</b> 기준입니다.<br>' +
          esc(A.ruleText || "") + '<br><b>비교 관찰군(검증 무관 · EV 음수 구간 경고)</b> — Track B(관찰 트랙 · EXP-001 기각)와 같은 체결 가정으로 비교하기 위한 기록 트랙입니다. ' + esc(da4Text) + ' — ' + esc(da4Diff) + '. 종목의 4축 점수는 Track B 후보의 보조 참고 기록으로도 봅니다.</div></details>' +
      '</div>';
    bindPicks(box);
    bindCalc(box);
    syncHoldButtons();
  }

  function renderTrackB() {
    var box = $("#trackBBox");
    if (!box) return;
    box.hidden = TRACK !== "B";
    var B = (D.tracks || {}).B || {};
    var all = B.picks || [];

    var roleB = trackRole("B");
    var modeB = trackBMode(B);
    var gateB = B.gate || (D.market || {}).kospiRegime || null;
    var gateOff = gateBlocked(gateB) || B.entryBlocked === true;
    var modeBadgeB = '<span class="role-badge watch sm" title="' + esc(B.modeNote || "Track B 모의 관찰") + '">' + esc(modeB) + '</span>';
    var roleNoteB = '<div class="role-note rejected"><b>' + esc(roleB.label) + '</b> — ' + esc(roleB.note) + '</div>';
    var foldHtml = '<details class="fold"><summary>Track B 기준 · 읽는 법</summary><div class="note" style="margin-top:6px">' +
      '<b>카드 읽기</b> — 종목을 누르면 이슈·차트·투입금 계산기·선정 근거가 펼쳐집니다. 손절은 -7%, 보유 15거래일 기준입니다.<br>' +
      esc(B.ruleText || "") +
      (B.selection ? '<br><b>TOP 5 선별</b> — ' + esc(B.selection.note || "") + (B.selection.sort ? ' (' + esc(B.selection.sort) + ')' : '') : '') +
      (B.historyNote ? '<br>' + esc(B.historyNote) : '') +
      '<br><b>운용 모드</b> — ' + esc(modeB) + (B.modeNote ? ' · ' + esc(B.modeNote) : '') +
      '<br><b>관찰 트랙 (EXP-001 기각)</b> — 리스크 규칙: ' + esc(riskRules().map(function (x) { return x.short || (x.name + " " + x.value); }).join(" · ")) + '</div></details>';

    /* 2026-12-22 감사 G-04: KOSPI 20일선 하회·확인 불가 → 관망(신규 진입 보류) · 신규 진입 TOP 5 비노출 */
    if (gateOff) {
      box.innerHTML =
        '<div class="card">' +
          '<div class="card-head"><h2>' + esc(B.label || "Track B") + ' ' + roleBadge("B") + ' ' + modeBadgeB + '</h2><span class="aside">' + esc(B.asOf || "") + ' · 관망</span></div>' +
          verifyBannerHtml() +
          roleNoteB +
          regimeGateHtml(gateB, "Track B 신규 진입 게이트 · KOSPI 20일선") +
          '<div class="gate-lock" id="trackBGateLock" data-gate-lock="1"><b>관망(신규 진입 보류) — 신규 진입 TOP 5 비노출</b>' +
            '<div class="tiny muted">KOSPI 20일선 하회 또는 확인 불가로 Track B는 신규 진입 후보(TOP 5)를 표시하지 않습니다. ' +
            '모의 관찰 기록 ' + all.length + '종목은 data.js에 보관되며, 국면이 상회로 돌아오면 다시 표시됩니다.</div></div>' +
          foldHtml +
        '</div>';
      return;
    }

    if (all.length) {
      var f = applyFilters(all, "B");
      var picks = f.list;
      var countTxt = picks.length !== all.length ? " · " + picks.length + "/" + all.length + "종목" : "";
      var blockedCount = all.filter(function (p) { return p && p.entryBlocked === true; }).length;
      box.innerHTML =
        '<div class="card">' +
          '<div class="card-head"><h2>' + esc(B.label) + ' · TOP ' + all.length + ' ' + roleBadge("B") + ' ' + modeBadgeB + '</h2><span class="aside">' + esc(B.asOf || "") + ' 종가' + esc(countTxt) + '</span></div>' +
          verifyBannerHtml() +
          roleNoteB +
          regimeGateHtml(gateB, "Track B 신규 진입 게이트 · KOSPI 20일선") +
          (blockedCount ? '<div class="gate-lock warn" data-locknote="1"><b>🔒 진입 차단 ' + blockedCount + '종목</b>' +
            '<div class="tiny muted">제외 분류 확인 불가(또는 만료) — 후보 통과 금지(확인 불가)로 entryBlocked 처리했습니다. 분류가 확인될 때까지 진입하지 않습니다.</div></div>' : '') +
          (picks.length
            ? ((B.eta ? '<p class="tiny muted" style="margin:0 0 6px">' + esc(B.eta) + '</p>' : '') +
              '<div class="wide-only">' +
                '<div class="tbl-wrap"><table class="min picks-tbl"><thead><tr>' +
                  '<th class="c">순위</th><th>종목</th><th class="r">종가</th><th class="r">1차 +5%</th><th class="r">2차 +10%</th><th class="r">손절 -7%</th><th class="r hide-xs">ATR</th>' +
                '</tr></thead><tbody>' + pickSummaryTable(picks, "-7%", "stop7") + '</tbody></table></div>' +
                '<p class="tiny muted" style="margin:8px 0 0">1차(+5%)·2차(+10%)는 <b>매수 계획가</b> 기준(눌림 대기 종목은 눌림 구간 상단)입니다.</p>' +
              '</div>' +
              picks.map(function (p) { return pickCardHtml(p, "B"); }).join(""))
            : filteredEmptyHtml("Track B", f.hidden)) +
          foldHtml +
        '</div>';
      bindPicks(box);
      bindCalc(box);
      syncHoldButtons();
      return;
    }

    var rules = [
      ["운용 모드", "관찰 트랙 (EXP-001 기각) — 매수 금지 · 파이프라인 검증 전용 · 자동 주문 없음"],
      ["필수 신호", "최근 20거래일 내 매집봉(거래량 2.0배↑·양봉·종가 상위 30%) + CMF(20)>0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑"],
      ["RSI(14)", "가점·참고 태그 (<30 가점 · 30~35 참고 · 필수/제외 조건 아님)"],
      ["시장 국면 필터", "KOSPI 종가 > 20일 단순이동평균(20SMA)일 때만 신규 진입 · 하회 시 관망(신규 진입 보류 · TOP 5 비노출)"],
      ["TOP 5 선별", "동점·정렬: 4축 점수 → 20일 평균 거래대금 → 종목코드 (하루 중앙값 18건 수준의 점수 풀)"],
      ["손절·보유", "-7% · 보유 15거래일 (2년 검증 최적 조합)"],
      ["시초가", "+2% 이상 전면 진입 금지 · -2~0% 소폭 갭하락·보합 최우선"]
    ].map(function (r) {
      return '<tr><th style="font-weight:600;color:var(--dim);width:88px">' + esc(r[0]) + '</th><td>' + esc(r[1]) + '</td></tr>';
    }).join("");

    $("#trackBBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>' + esc(B.label) + ' · ' + esc(B.name) + ' ' + roleBadge("B") + ' ' + modeBadgeB + '</h2><span class="aside">첫 추출 대기</span></div>' +
        verifyBannerHtml() +
        roleNoteB +
        regimeGateHtml(gateB, "Track B 신규 진입 게이트 · KOSPI 20일선") +
        '<div class="empty"><b>' + esc(B.eta || "추출 예정") + '</b>' + esc(B.etaNote || "") + '</div>' +
        '<div class="tbl-wrap" style="margin-top:10px"><table class="min"><tbody>' + rules + '</tbody></table></div>' +
        (B.historyNote ? '<div class="note" style="margin-top:10px">' + esc(B.historyNote) + '</div>' : '') +
        foldHtml +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 7. 렌더 — 아침 갭 / 사후 분석
   * ------------------------------------------------------------------ */
  function verdictPill(v) {
    if (!v || v === "—") return '<span class="muted">—</span>';
    if (/확인 불가|unavailable/i.test(String(v)))
      return '<span class="pill sm warn" title="08:52 예상체결가 미수신 — 09:02 시초가·전일 종가로 대체하지 않음">확인 불가</span>';
    var cls = /금지|손절/.test(v) ? "up" : /축소|부분|1\/3/.test(v) ? "warn" : /가능|진입|목표|보유/.test(v) ? "ok" : "";
    var short = v
      .replace(/진입 금지/g, "금지").replace(/진입 가능/g, "가능")
      .replace(/축소\(1\/3\)/g, "축소").replace(/만기 청산/g, "만기")
      .replace(/목표 도달\(\+10%\)/g, "목표+10%")
      .replace(/09:00 시가 \+5% 미만 시 진입/g, "가능 · +5%↓")
      .replace(/09:00 시가 \+2% 미만 시 진입/g, "가능 · +2%↓");
    return '<span class="pill sm ' + cls + '" title="' + esc(v) + '">' + esc(short) + '</span>';
  }

  function renderMorning() {
    var m = D.morning || {};
    var picks = ((D.tracks || {}).A || {}).picks || [];
    var checks = m.checks || [];
    var posts = m.postReview || [];

    var gapHead, gapRows, gapCards;
    if (checks.length) {
      gapHead = '<th>종목</th><th class="r">예상체결</th><th class="r">갭</th><th class="c">A</th><th class="c">B</th>';
      gapRows = checks.map(function (c) {
        return '<tr>' +
          '<td><b>' + esc(c.name) + '</b><div class="tiny muted">' + esc(c.code || "") + '</div></td>' +
          '<td class="r num">' + (c.preOpenStatus === "unavailable" ? '<span class="tiny warn">미수신</span>' : nf(c.preOpen)) +
            '<div class="tiny muted nw">전일 ' + nf(c.prevClose) + '</div></td>' +
          '<td class="r num ' + signCls(c.gapPct) + '">' + pct(c.gapPct) + '</td>' +
          '<td class="c">' + verdictPill(c.verdictA) + '</td>' +
          '<td class="c">' + verdictPill(c.verdictB) + '</td>' +
        '</tr>';
      }).join("");
      gapCards = checks.map(function (c) {
        return '<div class="m-card">' +
          '<div class="gc-top"><b>' + esc(c.name) + '</b><span class="tiny muted nw">' + esc(c.code || "") + '</span>' +
            '<span class="gc-px num">' + (c.preOpenStatus === "unavailable" ? '—' : nf(c.preOpen)) + '</span></div>' +
          '<div class="gc-bot"><span class="tiny muted nw">전일 ' + nf(c.prevClose) + ' · 갭</span>' +
            '<b class="num ' + signCls(c.gapPct) + '">' + pct(c.gapPct) + '</b>' +
            '<span class="gc-verd">' + verdictPill(c.verdictA) + verdictPill(c.verdictB) + '</span></div>' +
          (c.preOpenStatus === "unavailable" ? '<div class="tiny warn">08:52 예상체결가 미수신 — 09:02 시초가·전일 종가로 대체하지 않음</div>' : '') +
        '</div>';
      }).join("");
    } else {
      gapHead = '<th>종목</th><th class="r">' + esc(mmdd(baseISO())) + ' 종가</th><th class="r">A 금지선<br><span class="tiny muted">+5%</span></th><th class="r">B 금지선<br><span class="tiny muted">+2%</span></th><th class="r">판정</th>';
      gapRows = picks.map(function (p) {
        return '<tr>' +
          '<td><b>' + esc(p.name) + '</b><div class="tiny muted">' + esc(p.code) + '</div></td>' +
          '<td class="r num">' + nf(p.close) + '</td>' +
          '<td class="r num">' + nf(p.gapBanA) + '</td>' +
          '<td class="r num">' + nf(p.gapBanB) + '</td>' +
          '<td class="r muted">—</td>' +
        '</tr>';
      }).join("");
      gapCards = picks.map(function (p) {
        return '<div class="m-card">' +
          '<div class="gc-top"><b>' + esc(p.name) + '</b><span class="tiny muted nw">' + esc(p.code) + '</span>' +
            '<span class="gc-px num">' + nf(p.close) + '</span></div>' +
          '<div class="gc-bot"><span class="tiny muted nw">금지선</span>' +
            '<b class="num nw">A ' + nf(p.gapBanA) + '</b><b class="num nw">B ' + nf(p.gapBanB) + '</b></div>' +
        '</div>';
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
        '<div class="empty" style="margin-top:10px"><b>아직 채워진 사후 성적이 없습니다</b>' +
          esc(((D.meta || {}).nextRuns || []).filter(function (r) { return r.id === "evening"; }).map(function (r) { return r.when; })[0] || "다음 저녁 재분석") +
          ' 저녁 재분석이 시가·고가·저가·종가와 손절·목표 도달 여부, 부진 원인을 자동으로 이 표에 채웁니다.</div>';
    }

    var rules = (m.gapRule || []).map(function (r) { return '<li>' + esc(r) + '</li>'; }).join("");
    var o902 = Array.isArray(m.open902) ? m.open902 : [];
    var o902Html = "";
    if (o902.length) {
      /* 2026-12-22 감사: 실제 관측 시각(09:02 / 특별 개장 10:00) 보존 — 카드 제목 동적화
         2027-01-01 S01 F1: sessionDate(기준 거래일)로 오늘/직전 거래일을 분리 — 전일 값을 '오늘 시초가'로 표시하지 않는다 */
      var curSession = morningSessionDate();
      var sessSet = [];
      var curCount = 0;
      o902.forEach(function (c) {
        var sd = open902SessionOf(c) || "기준일 미상";
        if (sessSet.indexOf(sd) < 0) sessSet.push(sd);
        if (open902IsToday(c)) curCount++;
      });
      var allPrior = curCount === 0;
      var priorDate = (sessSet.length === 1 && sessSet[0] !== "기준일 미상") ? sessSet[0] : "";
      var obsList = [];
      o902.forEach(function (c) {
        var ot = c.openObservedAt || ((/(\d{1,2}:\d{2})/.exec(String(c.source || "")) || [])[1]) || "";
        if (ot && obsList.indexOf(ot) < 0) obsList.push(ot);
      });
      var curObs = [];
      o902.forEach(function (c) {
        if (open902IsToday(c)) {
          var co = c.openObservedAt || "";
          if (co && curObs.indexOf(co) < 0) curObs.push(co);
        }
      });
      var o902Title;
      if (allPrior && priorDate) o902Title = "직전 거래일(" + priorDate + ") " + (obsList.join(" / ") || "09:02") + " 시초가 · 과거 로그";
      else if (allPrior) o902Title = "과거 시초가 로그 (기준일 미상 · 오늘 시초가 아님)";
      else o902Title = curObs.length === 1 ? ("오늘 시초가(" + curObs[0] + ") 확정 재확인") :
        (curObs.length > 1 ? ("오늘 확정 시초가 재확인 (" + curObs.join(" / ") + ")") : "오늘 확정 시초가 재확인");
      var o902Special = !allPrior && obsList.length === 1 && obsList[0] !== "09:02";
      var o902Open = (o902[0] && o902[0].openTime) || (o902Special ? obsList[0] : "09:00");
      o902Html = '<div class="card" id="open902Card">' +
        '<div class="card-head"><h2>' + esc(o902Title) + (o902Special ? ' <span class="tiny muted">(개장 연기 · 개장 ' + esc(o902Open) + ')</span>' : '') + '</h2><span class="aside">' + (allPrior ? '직전 거래일 값 · 오늘 시초가 아님' : '08:52 사전 판정과 분리한 로그') + '</span></div>' +
        '<div class="tbl-wrap"><table class="min"><thead><tr><th>종목</th><th class="r">전일 종가</th><th class="r">확정 시초가</th><th class="r">갭</th><th class="c">A</th><th class="c">B</th></tr></thead><tbody>' +
        o902.map(function (c) {
          var ot = c.openObservedAt || "";
          var obsLbl = open902IsToday(c) ? (ot ? esc(ot) + ' 관측' : '') : esc(open902Label(c));
          return '<tr><td><b>' + esc(c.name) + '</b><div class="tiny muted">' + esc(c.code || "") + '</div></td>' +
            '<td class="r num">' + nf(c.prevClose) + '</td><td class="r num">' + nf(c.open) +
            (obsLbl ? '<div class="tiny muted nw">' + obsLbl + '</div>' : '') + '</td>' +
            '<td class="r num ' + signCls(c.gapPct) + '">' + pct(c.gapPct) + '</td>' +
            '<td class="c">' + verdictPill(c.verdictA) + '</td><td class="c">' + verdictPill(c.verdictB) + '</td></tr>';
        }).join("") + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">' +
        (allPrior ? '이 표는 직전 거래일(' + esc(priorDate || '기준일 미상') + ') ' + esc(obsList.join(" / ") || "09:02") + '에 관측된 시초가 로그입니다 — 오늘(' + esc(curSession || '기준일 미상') + ') 시초가가 아니므로 “오늘 시초가”로 표시하지 않습니다. ' : '') +
        esc((obsList.join(" / ") || "09:02")) + ' 시초가 확정값은 08:52 동시호가 예상체결가와 다른 시점·출처의 관측입니다 — 같은 표에 섞지 않고 따로 보관하며, 실제 관측 시각을 그대로 보존합니다.' +
        (o902Special ? ' (2027-01-04(월) 개장 연기 — 정규장 ' + esc(o902Open) + '~15:30)' : '') + '</p>' +
      '</div>';
    }
    var unavail = checks.filter(function (c) { return c && c.preOpenStatus === "unavailable"; }).length;

    $("#morningBox").innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>아침 시초가 갭 점검</h2><span class="aside">' + esc(m.schedule || "") + '</span></div>' +
        '<div class="banner"><span class="ico">⏳</span><div><b>' + esc(m.statusLabel || "대기") + '</b> — ' + esc(m.note || "") + '</div></div>' +
        '<div class="sec-title">시초가 갭 진입 원칙</div>' +
        '<ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.65">' + rules + '</ul>' +
        hintsRow(["gap", "ban"]) +
      '</div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>갭 점검 대상 · 판정 <span class="tiny muted">08:52 동시호가</span></h2><span class="aside">' + (checks.length ? esc(m.lastRun || "") : esc(mmdd(baseISO()) + " 종가 기준 금지선")) + '</span></div>' +
        '<div class="tbl-wrap wide-only"><table class="min"><thead><tr>' + gapHead + '</tr></thead><tbody>' + gapRows + '</tbody></table></div>' +
        '<div class="mob-cards">' + gapCards + '</div>' +
        (unavail ? '<p class="tiny warn" style="margin:8px 0 0">08:52 예상체결가 미수신 ' + unavail + '종목 — 확인 불가로 두고 09:02 시초가·전일 종가로 대체하지 않았습니다.</p>' : '') +
        '<p class="tiny muted" style="margin:8px 0 0">08:52 동시호가 예상체결가를 받아 금지선과 비교한 뒤 ‘판정’이 진입 가능/축소/금지로 채워집니다. 예상체결가가 제공되지 않으면 확인 불가로 남습니다.</p>' +
      '</div>' +
      o902Html +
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

    var roleA = trackRole("A"), roleB = trackRole("B");
    var roleCard =
      '<div class="card rolecard">' +
        '<div class="card-head"><h2>🧭 트랙 역할 분리</h2><span class="aside">2년 OOS 검증 · EXP-001 기각</span></div>' +
        verifyBannerHtml() +
        '<div class="role-grid">' +
          '<div class="role-box ' + roleB.cls + '"><div class="role-top"><span class="role-badge ' + roleB.cls + '">' + esc(roleB.label) + '</span><b>Track B</b></div>' +
            '<p class="tiny">' + esc(roleB.note) + '</p></div>' +
          '<div class="role-box ' + roleA.cls + '"><div class="role-top"><span class="role-badge ' + roleA.cls + '">' + esc(roleA.label) + '</span><b>Track A</b></div>' +
            '<p class="tiny">' + esc(roleA.note) + '</p></div>' +
        '</div>' +
        '<div class="note" style="margin-top:8px"><b>Track A 4축 점수는 보조 참고 기록</b> — Track B 후보의 선정 필터가 아닙니다. 2년 검증에서 4축 합산 점수는 무작위와 사실상 같았습니다(28개 지표 중 27위).</div>' +
      '</div>';

    $("#btBox").innerHTML = roleCard +
      '<div class="card">' +
        '<div class="card-head"><h2>2년 백테스트 · 500거래일 검증</h2><span class="aside">' + esc(b.windowLabel || "") + '</span></div>' +
        '<p class="tiny" id="btBasisWarn" style="margin:0 0 8px;color:var(--warn)"><b>⚠ 시간외 포함 일봉 기준</b> — ' + esc(b.priceBasisLabel || "네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가 아님") + '. ' + esc(b.priceBasisNote || "2년 백테스트·워크포워드·비용 스트레스는 전 구간 네이버 일봉 기준입니다(정규장 보정 0/500거래일).") + '</p>' +
        '<div class="kpis">' + kpis + '</div>' +
        hintsRow(["isoos", "mdd", "pf", "ev", "hit", "random"]) +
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
  function riskStateCardHtml() {
    var rs = D.riskState;
    if (!rs || typeof rs !== "object") return "";
    var hs = haltTriggerStats();
    var stMap = { normal: ["정상", "ok"], stage1: ["1단계 중단 · 신규 진입 중지", "warn"], stage2: ["2단계 중단 · 전량 청산", "up"] };
    var st = stMap[rs.halt_state] || [String(rs.halt_state || "—"), "warn"];
    var guard = rs.resume_guard || {};
    var trans = Array.isArray(rs.transitions) ? rs.transitions : [];
    var RR = rs.rules || {};
    var cd = RR.resumeCooldownDays != null ? RR.resumeCooldownDays : 10;
    var TT = { state_init: "초기화", stage1_trigger: "1단계 발동 (운영 고점 -10%)", stage2_trigger: "2단계 발동 (전역 고점 -18%)",
               stage1_resume: "1단계 재개 · 운영 고점 리셋", stage2_manual_resume: "2단계 수동 재개 · 운영 고점 리셋",
               resume_blocked: "재개 차단", frac_expand: "비중 복귀 10→20%", frac_shrink: "비중 축소 20→10%" };
    function pnum(v) { return (v === null || v === undefined) ? "미개시" : nf(v, 2); }
    function pfTxt(v) { return (v === null || v === undefined) ? "—" : (v === "inf" ? "∞" : Number(v).toFixed(2)); }
    var GR = { manual_resume_required: "수동 재개 필요(manualResume)", halt_reason_missing: "2단계 중단 원인 분류 미입력",
               cooldown: "냉각 10거래일 미경과", revalidation_required: "재검증 미통과", stale_quotes: "낡은 시세",
               no_observation: "관측 시점 없음" };
    var guardTxt = guard.blocked ? ((GR[guard.reason] || guard.reason || "차단") + (guard.reason && GR[guard.reason] ? ' (' + guard.reason + ')' : '')) : "";
    var snapOk = !!(rs.snapshot_id && D.snapshot_id && rs.snapshot_id === D.snapshot_id);
    var rows = [
      ["기준 트랙", esc(rs.appliesTo || "Track B 관찰 트랙 (EXP-001 기각) 단독 기준 (Track A 모의 기록 분리)")],
      ["중단 상태", '<span class="pill sm ' + st[1] + '">' + esc(st[0]) + '</span> <span class="pill sm warn live-trigger-pill" id="haltLiveBadge">' + esc(hs.label) + '</span>' + (rs.halt_since ? ' <span class="tiny muted">' + esc(rs.halt_since) + ' 발동' + (rs.resume_eligible_after ? ' · 재개 가능일 ' + esc(rs.resume_eligible_after) : ' · 수동 재개 대기') + '</span>' : '')],
      ["안전장치 실전 발동 횟수", '<b>' + esc(String(hs.live)) + '회</b> <span class="tiny muted">1단계(-10%) ' + esc(String(hs.stage1)) + '회 · 2단계(-18%) ' + esc(String(hs.stage2)) + '회 — 실제 전이 기록 기준' + (hs.live === 0 ? ' · 합성 리허설 6종은 격리 통과(상태 전이만 확인, 실전 검증 아님)' : '') + '</span>'],
      ["운영 고점 (1단계 기준 · 재개 시 리셋)", '<b>' + esc(pnum(rs.peak_equity)) + '</b> <span class="tiny muted">리셋 ' + esc(rs.peak_reset_count || 0) + '회' + (rs.last_peak_reset_at ? ' · 최근 ' + esc(rs.last_peak_reset_at) : '') + '</span>'],
      ["전역 고점 (2단계 기준 · 리셋 없음)", '<b>' + esc(pnum(rs.global_peak)) + '</b> <span class="tiny muted">리셋하지 않음</span>'],
      ["비중 모드", '<b>' + esc(Number(rs.frac_pct || 0).toFixed(0)) + '%</b> <span class="tiny muted">(' + ((rs.frac_mode === "full" || rs.frac_mode === "high") ? '20% 정상' : '10% 축소') + ')</span> · 구간 표본 ' + esc(nf(rs.segment_trades || 0)) + '건 · PF ' + esc(pfTxt(rs.segment_pf))],
      ["2단계 냉각 · 재개 조건", '<b>' + esc(cd) + '거래일</b> 냉각 <span class="tiny muted">+ 중단 원인 분류(' + esc((rs.halt_reason) || "미분류") + ') · 재검증 ' + (rs.revalidation && rs.revalidation.passed ? '통과' : '미통과') + ' · 수동 해제(manualResume) · 신선한 시세</span>'],
      ["재개 차단 가드 (낡은 시세·수동 해제 등)", (guard.blocked ? '<span class="pill sm warn">차단됨</span> <span class="tiny muted">' + esc(guardTxt) + ' · 기준일 ' + esc(guard.required_date || "") + '</span>' : '<span class="pill sm ok">차단 없음</span>') + ' <span class="tiny muted">최신 관측 ' + esc(String(guard.latest_observation_at || "—").replace("T", " ").slice(0, 16)) + '</span>'],
      ["상태 스냅샷", (snapOk ? '<span class="pill sm ok">일치</span> ' : '<span class="pill sm up">불일치</span> ') + '<span class="tiny">' + esc(rs.snapshot_id || "—") + '</span>'],
      ["마지막 평가", esc(String(rs.last_evaluated_at || "—").replace("T", " ").slice(0, 16)) + (rs.last_evaluation_date ? ' <span class="tiny muted">기준일 ' + esc(rs.last_evaluation_date) + '</span>' : '')]
    ].map(function (r) { return '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">' + esc(r[0]) + '</th><td class="tiny">' + r[1] + '</td></tr>'; }).join("");
    var trHtml = trans.length
      ? '<div class="tbl-wrap"><table class="min"><thead><tr><th>시각</th><th>전이</th><th>내용</th></tr></thead><tbody>' +
        trans.slice().reverse().slice(0, 10).map(function (e) {
          var bits = [];
          if (e.ddOperationalPct !== undefined) bits.push("운영 dd " + e.ddOperationalPct + "%");
          if (e.ddGlobalPct !== undefined) bits.push("전역 dd " + e.ddGlobalPct + "%");
          if (e.equity !== undefined) bits.push("자산 " + nf(e.equity, 2));
          if (e.pf !== undefined && e.pf !== null) bits.push("PF " + Number(e.pf).toFixed(2));
          if (e.trades !== undefined) bits.push("표본 " + e.trades + "건");
          if (e.peak_equity_after !== undefined) bits.push("운영 고점 " + nf(e.peak_equity_after, 2));
          if (e.global_peak !== undefined) bits.push("전역 고점 " + nf(e.global_peak, 2));
          if (e.reason) bits.push("사유 " + e.reason);
          if (e.halt_reason) bits.push("원인 " + e.halt_reason);
          return '<tr><td class="tiny nw">' + esc(String(e.at || "").replace("T", " ").slice(5, 16)) + '</td>' +
            '<td class="tiny"><b>' + esc(TT[e.type] || e.type || "") + '</b></td>' +
            '<td class="tiny muted">' + esc(bits.join(" · ") || e.note || "") + '</td></tr>';
        }).join("") + '</tbody></table></div>'
      : '<p class="tiny muted" style="margin:6px 0 0">아직 전이 기록이 없습니다 — 평가 입력이 들어오는 첫 스냅샷부터 누적됩니다.</p>';
    return '<div class="card" id="riskStateCard">' +
      '<div class="card-head"><h2>🧭 규칙 상태 기계 · 전이 감사</h2><span class="aside">riskState · model ' + esc(rs.model || "—") + '</span></div>' +
      '<p class="tiny muted" style="margin:0 0 8px">Track B 관찰 트랙 (EXP-001 기각) 단독 기준(Track A 모의 기록 분리) · 고점 2개 분리(운영 고점 vs 전역 고점) · 히스테리시스(20% 정상 시작 ↔ 10% 축소) · 냉각 10거래일 규칙을 이 대시보드의 스냅샷마다 기록합니다. 자동 주문은 하지 않으며, <b>낡은 시세로는 자동 재개·운영 고점 리셋을 차단</b>하고 2단계(-18%)는 <b>10거래일 냉각 + 원인 분류 + 재검증 통과 + 수동 해제(manualResume)</b>가 모두 맞아야 재개합니다. 2단계에서는 manualResume 없이 자동 재개되지 않으며, 재개 차단 가드에 사유를 기록합니다. 매수 금지 · 파이프라인 검증 전용 상태입니다.</p>' +
      '<div class="tbl-wrap"><table class="min"><tbody>' + rows + '</tbody></table></div>' +
      '<div class="sec-title" style="margin-top:10px">전이 기록 ' + (trans.length ? '(' + trans.length + '건 · 최근 10건)' : '') + '</div>' + trHtml +
      '<p class="tiny muted" style="margin:8px 0 0">상태 스냅샷 ID는 data.js · data.json · manifest.json 의 공통 snapshot_id 와 같아야 하며, 다르면 게시 검증에서 거부됩니다.</p>' +
      '</div>';
  }

  /* ---- 2026-12-22 감사: 실험 사전 등록 대장 요약 (experiments.md · EXP-001~005 기각 · OBS-001~002 동결 관찰 · EXP-006 기각) ---- */
  function experimentsCardHtml() {
    var v = verifyInfo();
    var rej = v.rejected.map(function (x) {
      return '<tr>' +
        '<td class="nw"><b>' + esc(x.id) + '</b></td>' +
        '<td>' + esc(x.hypothesis || "") + (x.source ? '<div class="tiny muted">출처 ' + esc(x.source) + '</div>' : '') + '</td>' +
        '<td class="tiny muted">' + esc(x.result || "") + '</td>' +
        '<td class="nw"><span class="pill sm up">' + esc(x.verdict || "기각") + '</span></td>' +
      '</tr>';
    }).join("");
    var frz = v.frozen.map(function (x) {
      return '<tr><td class="nw"><b>' + esc(x.id) + '</b></td><td>' + esc(x.definition || "") + '</td>' +
        '<td class="nw"><span class="pill sm acc">' + esc(x.status || "동결 관찰") + '</span></td>' +
        '<td class="tiny muted">' + esc(x.rule || "") + '</td></tr>';
    }).join("");
    var pnd = v.pending.map(function (x) {
      return '<tr><td class="nw"><b>' + esc(x.id) + '</b></td><td>' + esc(x.name || "") + '</td>' +
        '<td class="nw"><span class="pill sm warn">' + esc(x.status || "대기") + '</span></td>' +
        '<td class="tiny muted">' + esc(x.note || "") + '</td></tr>';
    }).join("");
    return '<div class="card" id="experimentsCard">' +
      '<div class="card-head"><h2>🧪 실험 사전 등록 대장 — 기각 · 동결 · 대기</h2><span class="aside">' + esc(v.source) + ' · ' + esc(v.asOf) + '</span></div>' +
      '<div class="tbl-wrap"><table class="min exp-tbl"><thead><tr><th>ID</th><th>가설</th><th>핵심 결과</th><th>판정</th></tr></thead><tbody>' + rej + '</tbody></table></div>' +
      '<div class="sec-title" style="margin-top:10px">동결 관찰 (수정 금지 · 2027년 미사용 구간 전용)</div>' +
      '<div class="tbl-wrap"><table class="min exp-tbl"><thead><tr><th>ID</th><th>정의(동결)</th><th>상태</th><th>규칙</th></tr></thead><tbody>' + frz + '</tbody></table></div>' +
      '<div class="sec-title" style="margin-top:10px">대기 중인 다음 실험</div>' +
      '<div class="tbl-wrap"><table class="min exp-tbl"><thead><tr><th>ID</th><th>실험</th><th>상태</th><th>비고</th></tr></thead><tbody>' + pnd + '</tbody></table></div>' +
      '<p class="tiny muted" style="margin:8px 0 0">' + esc(v.ohlcvConclusion) + ' 새 신호 가설은 기준선 A(같은 날짜·같은 건수 무작위 · 95백분위)를 통과하기 전까지 매수 금지입니다 — ' + esc(v.banner) + '</p>' +
      '<p class="tiny muted" style="margin:6px 0 0"><b>공식 역할</b>: 수익 신호기가 아니라 <b>손실 방지 · 후보 압축기</b> — 기대값 0 이하 거래·저품질 후보를 거르고 기준을 통과한 소수만 관찰합니다. <b>다음 신규 가설 축</b>: OpenDART 공시·재무 중심(EXP-007 수급·공매도는 KIS 연결 후). 매수 금지 · 파이프라인 검증 전용 · 하루 10종목(A 5+B 5) 기준은 그대로입니다.</p>' +
      '</div>';
  }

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
    /* 2026-12-25: 2026-12-04 옛 주간 총평(구 규칙·시간외 포함 일봉 기준)은 stale=true 로 내려 화면에 내보내지 않는다 */
    if (wk && (wk.rows || []).length && !wk.stale) {
      weeklyHtml = '<div class="card">' +
        '<div class="card-head"><h2>주간 A/B 총평가</h2><span class="aside">' + esc(wk.date || "") + '</span></div>' +
        (wk.note ? '<div class="note" style="margin-bottom:8px">' + esc(wk.note) + '</div>' : '') +
        '<div class="tbl-wrap"><table class="min"><thead><tr><th>항목</th><th class="r">Track A</th><th class="r">Track B</th></tr></thead><tbody>' +
        wk.rows.map(function (r) {
          return '<tr><td>' + esc(r.item) + '</td><td class="r">' + esc(r.a) + '</td><td class="r">' + esc(r.b) + '</td></tr>';
        }).join("") + '</tbody></table></div>' +
      '</div>';
    }

    var rr = riskRules();
    var ps = (D.backtest || {}).portfolioSim || null;
    var psNote = "";
    if (ps && ps.grid2x2 && ps.grid2x2[ps.consensus || "reset_full"]) {
      var cc = ps.grid2x2[ps.consensus || "reset_full"];
      var c2 = cc.full2y || {}, c6 = cc.recent6m || {};
      psNote = '<div class="note" style="margin-top:8px"><b>재실험 실측(본안 = 리셋 O · 20% 고정 시작 — 실전 PF&lt;0.90 시 10% 전환)</b> — 2년 전체 누적 ' +
        pct(c2.totalReturnPct, 2) + ' · MDD ' + pct(c2.mddPct, 2) + ' · PF ' + Number(c2.pf).toFixed(3) +
        ' · 중단 ' + c2.stage1Triggers + '/' + c2.stage2Triggers + ' (' + c2.totalHaltedDays + '일) / 최근 6개월 누적 ' +
        pct(c6.totalReturnPct, 2) + ' · MDD ' + pct(c6.mddPct, 2) + ' · PF ' + Number(c6.pf).toFixed(3) +
        '. 2×2·민감도 전표는 <b>성적표</b> 탭에 있습니다.</div>';
    }
    var riskHtml =
      '<div class="card riskcard">' +
        '<div class="card-head"><h2>🛡️ 리스크 규칙</h2><span class="aside">Track B · 관찰 트랙 (EXP-001 기각)</span></div>' +
        '<div class="tbl-wrap"><table class="min risk-tbl"><thead><tr><th>규칙</th><th class="r">기준</th></tr></thead><tbody>' +
        rr.map(function (r) {
          return '<tr><td><b>' + esc(r.name) + '</b> ' +
              '<span class="pill sm ' + (/적용/.test(String(r.status || "")) ? "ok" : "warn") + '">' + esc(r.status || "잠정") + '</span>' +
              '<div class="tiny muted" style="margin-top:2px;line-height:1.45">' + esc(r.desc || "") + '</div></td>' +
            '<td class="r nw"><b>' + esc(r.value || "—") + '</b></td></tr>';
        }).join("") + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">2026-12-22 2차·3차(감사) 반영: <b>' + esc(verifyInfo().banner) + '</b> Track B = C + KOSPI 20일선 상회 필터 (모의 관찰) · <b>관찰 트랙 (EXP-001 기각)</b> — 필수 <b>매집봉(최근 20거래일 · 거래량 2.0배↑ · 양봉 · 종가 상위 30%) + CMF(20)&gt;0 + ATR(14)≤5% + 20일 평균 거래대금 100억↑</b> · <b>RSI(14)&lt;30 가점 / 30~35 참고 태그(제외 조건 아님)</b> · <b>KOSPI 종가 &gt; 20SMA일 때만 신규 진입, 하회·확인 불가 시 관망(신규 진입 보류 · TOP 5 비노출)</b> · 하루 중앙값 18건 점수 풀에서 <b>TOP 5 선별(4축 점수 → 20일 평균 거래대금 → 종목코드)</b> · <b>정직한 이력: 2026-07~11 구간 PF 0.342 약세</b>(2년 전체 PF 1.170 · n=9,618 · 승률 59.1% · 왕복 0.30% 차감, 상회 PF 1.243 vs 하회 0.882) → <b>EXP-001 기각(매수 금지) · 파이프라인 검증 전용</b> · <b>비용 0.30%</b>(세금 0.20 + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p · 0.35% 민감도) · <b>1차 +5% 절반 익절 후 잔여 본절 상향</b>(종가 기준, 버퍼 0% 기본·-1% 설정값) · <b>2회 분할 50%+50%</b>(2차 -3~4% 눌림 지지, 손절선 이탈 시 금지) · <b>고점 2개 분리</b>(1단계 운영 고점 -10% → 10거래일 뒤 재개·운영 고점 리셋 / 2단계 전역 고점 -18% → 최소 10거래일 냉각 + 원인 분류·재검증·수동 해제·신선한 시세) · <b>단계적 비중</b>(20% 정상 시작, 종료 20건 이상 &amp; PF &lt; 0.90 → 10% 축소, PF ≥ 1.10 → 20% 복귀) · <b>공통 제외 필터</b>(ETF·ETN·스팩·리츠·우선주·관리·투자경고/위험·거래정지·정리매매 — 제외는 TOP 5에서 제거 · 분류 미수신·7일 초과 만료는 확인 불가 · entryBlocked) · <b>일봉·시세 무결성</b>(hist 음수/0·중복·역순·잠정치 검증 · 15:30 확정종가 교차검증 · 정규장 밖 시간외·NXT 차단) · 동점이면 4축 점수 → 거래대금 → 종목코드 순으로 고정합니다. 거래일 계산은 KRX 휴장일(2026-12-25·12-31 · 2027-01-01·설·추석·대체공휴일)을 제외합니다(KRX 달력 ' + esc(((D.meta || {}).krxCalendar || {}).version || "krx-2026-2027-v1") + ').</p>' + psNote +
      '</div>' +
      riskStateCardHtml();

    var eb = $("#experimentsBox");
    if (eb) eb.innerHTML =
      '<div class="sec-head" id="recordsHead"><h3>지난 검사 기록 — 기각된 실험 · 동결 관찰 · 대기</h3>' +
      '<p>새 신호 가설은 기준선 A(같은 날짜 · 같은 건수 무작위 · 95백분위)를 통과하기 전까지 매수 금지입니다. 실험·관찰 코드는 이 상세 안에서만 표시합니다.</p></div>' +
      verifyBannerHtml() + experimentsCardHtml();

    $("#rulesBox").innerHTML = weeklyHtml + verifyBannerHtml() +
      '<div class="sec-head" id="criteriaHead"><h3>운용 원칙 · 위험 단계</h3>' +
      '<p>매수·매도 원칙, 리스크 규칙과 위험 단계(중단 1·2단계), 자동 실행 일정, 체크리스트입니다.</p></div>' +
      '<div class="card">' +
        '<div class="card-head"><h2>매수·매도 원칙</h2><span class="aside">2년 검증 반영</span></div>' +
        '<div class="kpis" style="grid-template-columns:1fr">' + buys + '</div>' +
        hintsRow(["split", "stop", "ban", "base", "hold", "target"]) +
      '</div>' +
      riskHtml +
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
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">자동 갱신</th><td class="tiny">평일 08:52 아침 시초가 갭 점검 · 17:55 저녁 퀀트 재분석 → data.js 갱신 후 GitHub push (장중 09:30·12:10·14:30 현재가 점검은 일시정지 · 주간 총평가는 수동)</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">차트·용어</th><td class="tiny">종목별 최근 60거래일 일봉(KRX 원본 캐시) + 20일선 + 거래량 · 용어 코멘터리 ' + GLOSSARY.length + '개(📖 용어) · 네이버 증권/M-able 바로가기</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">데이터 출처</th><td class="tiny">일봉: 로컬 캐시(work/quant/data/hist) → 없으면 네이버 금융 일별 API · 재무 배지: 네이버 금융 분기/연간 확정치(isConsensus=N)만 · 장중 시세: 네이버 금융(09:30·12:10·14:30) · 확정 종가: 기준일 <b>15:30 KRX 정규장 종가 고정</b>(시간외 단일가·대체거래소 가격 혼입 금지) · 유니버스/제외 분류: 네이버 금융 시가총액 목록 스냅샷 + classification.json</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">시간 · 미수신 원칙</th><td class="tiny">08:52 동시호가 예상체결가 기준 사전 판정(미수신은 <b>확인 불가</b>, 09:02 시초가·전일 종가로 대체 금지) · 09:02 시초가 확정은 별도 로그로 분리 · 미수신·오류 수치는 추정하지 않고 <b>확인 불가</b>로 표기(직전 값을 현재값처럼 쓰지 않음)</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600">보안 · 잠금</th><td class="tiny">4자리 PIN은 단순 UI 가림막(편의)일 뿐 실제 보안이 아닙니다 — 실제 보안이 필요하면 호스팅단 인증(예: Access·비밀번호)이 필요합니다. PIN 변경은 app.js 상단 PIN_SHA256 상수 교체 · 계좌·주문 기능 없음</td></tr>' +
        '</tbody></table></div>' +
        '<div class="note" style="margin-top:10px">' + esc((D.meta || {}).disclaimer || "") + '</div>' +
      '</div>';
  }

  /* 2026-12-22 3차(A안): 검사 기준 상세의 '휴장일 · 확인 규칙' 카드 (KRX 달력 + 확인 규칙) */
  function renderCheckRules() {
    var box = $("#checkRulesBox");
    if (!box) return;
    var meta = D.meta || {};
    var mf = D.manifest || {};
    var cal = meta.krxCalendar || mf.krxCalendar || {};
    var so = cal.specialOpen || mf.krxSpecialOpen || {};
    var soTxt = Object.keys(so).map(function (k) { return k + " " + so[k]; }).join(", ");
    var rr = riskRules();
    function ruleDesc(id) {
      for (var i = 0; i < rr.length; i++) if (rr[i].id === id) return rr[i].desc || rr[i].short || "";
      return "";
    }
    box.innerHTML =
      '<div class="card" id="checkRulesCard">' +
        '<div class="card-head"><h2>📅 휴장일 · 확인 규칙</h2><span class="aside">' + esc(cal.version || mf.krxCalendarVersion || "krx-2026-2027-v1") + '</span></div>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">휴장일</th><td class="tiny">주말과 KRX 휴장일을 제외한 <b>매매거래일</b> 기준' +
            ((cal.years || []).length ? ' · ' + esc(cal.years.join(", ")) + '년' : '') +
            (cal.holidaysCount != null ? ' · 휴장일 ' + esc(String(cal.holidaysCount)) + '일' : '') + '</td></tr>' +
          (soTxt ? '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">특별 개장</th><td class="tiny"><b>' + esc(soTxt) + '</b> — ' + esc(cal.specialOpenNote || mf.krxSpecialOpenNote || "개장식 1시간 연기") + '</td></tr>' : "") +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">휴장일 안내</th><td class="tiny">' + esc(cal.note || "거래일은 주말과 KRX 휴장일을 제외한 매매거래일 기준 · 임시공휴일 등 확정되지 않은 휴장은 manual update 필요") + '</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">가격 기준</th><td class="tiny">' + esc(mf.closeRule || "15:30 KRX 정규장 확정종가 고정(시간외 단일가·대체거래소 가격 혼입 금지)") + '</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">미수신 규칙</th><td class="tiny">' + esc(mf.missingPolicy || "미수신·오류 수치는 추정하지 않고 '확인 불가'로 표기(직전 값을 현재값처럼 쓰지 않음)") + '</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">시간 기준 분리</th><td class="tiny">' + esc(ruleDesc("time") || "08:52 예상체결 · 확정 시초가(09:02/특별 개장 10:00) · 15:30 정규장 종가") + '</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">제외 분류 확인</th><td class="tiny">' + esc(ruleDesc("eligibility") || "분류 미수신·7일 초과 만료는 확인 불가 · entryBlocked") + '</td></tr>' +
          '<tr><th class="nw" style="color:var(--dim);font-weight:600;vertical-align:top">확인 못 한 날</th><td class="tiny">정보를 확인하지 못했거나 다음 확인 시각이 지났으면 <b>판단하지 않습니다</b>. 지난 검사 결과는 기준일을 붙여 참고로만 남깁니다.</td></tr>' +
        '</tbody></table></div>' +
      '</div>';
  }

  /* 2027-01-01 S02 #146 — 관찰 로그 4건(관찰 전용 · 실규칙 미변경) 렌더 */
  function renderObservationLog() {
    var box = $("#observationLogBox");
    if (!box) return;
    var ol = D.observationLog;
    if (!ol || typeof ol !== "object" || !Array.isArray(ol.items)) {
      box.innerHTML = '<p class="tiny muted" style="margin:0">관찰 로그 데이터가 없습니다(관찰 전용 · 실규칙 미변경).</p>';
      return;
    }
    var items = ol.items.map(function (it) {
      var extra = "";
      if (it.key === "badNewsFilter") extra = "사건 " + esc(String(it.events == null ? 0 : it.events)) + "건 · " + esc(it.verdictRule || ("정확히 " + String(it.targetEvents || 100) + "건 도달 시 1회 판정(중간 판정 금지)")) + " · 판정 " + esc(it.verdict || "보류") + " · 분류 목록 " + esc(it.classificationListVersion || "버전 고정") + "(미등재=미분류·소급 금지) · as-of KST 명시";
      else if (it.key === "postExitTracking") extra = "기록 " + esc(String(it.records == null ? 0 : it.records)) + "건 · 기간 " + esc((it.windows || []).join(" / ")) + " · 48h=" + esc(it.window48hBasis || "달력시간(KST)") + " · MFE/MAE 기준가=" + esc(it.mfeMaeBasePrice || "청산가");
      else if (it.key === "consecutiveStopBrake") {
        var thr = it.thresholds || {};
        var thrTxt = (typeof thr.consecutiveStops === "number" && typeof thr.cooldownTradingDays === "number")
          ? ("N=" + esc(String(thr.consecutiveStops)) + "회 연속 손절 · M=" + esc(String(thr.cooldownTradingDays)) + "거래일 쿨다운")
          : "임계 미확인";
        extra = esc(it.firedLabel || "발동 0회 = 시험 안 됨") + " · " + thrTxt;
      }
      else if (it.key === "kisHygieneChecklist") extra = "체크리스트 " + esc(String((it.checklist || []).length)) + "항목 · 연결 " + (it.connected ? "됨" : "미연결");
      var detail = "";
      if (it.key === "kisHygieneChecklist" && Array.isArray(it.checklist)) {
        detail = '<ul class="small" style="margin:4px 0 0;padding-left:16px;color:var(--txt-2);line-height:1.5">' + it.checklist.map(function (c) {
          return '<li>' + (c.done ? "✅ " : "⬜ ") + esc(c.item || "") + '</li>';
        }).join("") + '</ul>';
      }
      return '<tr><td class="nw"><b>' + esc(it.name || it.key || "") + '</b><div class="tiny muted">' + esc(it.statusLabel || "") + '</div></td>' +
        '<td class="tiny">' + extra + detail + '</td></tr>';
    }).join("");
    var pre = ol.preregistration || {};
    var preTxt = pre.confirmedAtKst ? (" · 사전 등록 확정 " + esc(pre.confirmedAtKst) + " KST · 확정자 " + esc(pre.confirmedBy || "방장님")) : "";
    box.innerHTML = '<div class="card-head"><h2>🔎 #146 관찰 로그 4건</h2><span class="pill sm warn">관찰 전용 · 실규칙 미변경</span></div>' +
      '<p class="tiny muted" style="margin:0 0 8px">' + esc(ol.note || "관찰 전용 기록 — 계산·게이트 입력 사용 금지(usedInCalculation=false) · 기존 추천·성적과 합산 금지") + '</p>' +
      '<div class="tbl-wrap"><table class="min" id="observationLogTable"><tbody>' + items + '</tbody></table></div>' +
      '<p class="tiny muted" style="margin:8px 0 0">기준일 ' + esc(ol.asOf || "-") + ' · 기준: ' + esc(ol.source || "#146 스윙방 합의") + preTxt + '</p>';
  }

  /* ------------------------------------------------------------------ *
   * 9a. 스냅샷 manifest 표시 (data.manifest ← tools/update_data.py)
   * ------------------------------------------------------------------ */
  function manifestStatusText(m) {
    if (!m) return "—";
    if (m.status === "ok") return "정상";
    if (m.status === "partial") return "부분 실패";
    if (m.status === "stale") return "지연";
    return String(m.status || "—");
  }
  function manifestPills(m) {
    var out = "";
    if (m.partial) out += '<span class="pill sm warn">부분 실패</span>';
    if (m.stale) out += '<span class="pill sm up">지연</span>';
    if (!m.partial && !m.stale) out += '<span class="pill sm ok">정상</span>';
    return out;
  }
  function renderManifest() {
    var box = $("#manifestBox");
    if (!box) return;
    var m = D.manifest;
    if (!m || typeof m !== "object") { box.innerHTML = ""; return; }
    var meta = D.meta || {};
    var sessMap = { close: "종가 확정", gap: "아침 갭", intraday: "장중 점검" };
    var sess = m.sessionLabel || sessMap[m.session] || m.session || "—";
    var comp = m.components || {};
    var compBits = [];
    if (comp.snapshot) {
      compBits.push("추천 A " + (comp.snapshot.picksA || 0) + " · B " + (comp.snapshot.picksB || 0) +
        " · quotes " + (comp.snapshot.quotes || 0) + " · history " + (comp.snapshot.history || 0));
    }
    if (comp.quotes) {
      compBits.push("quotes 갱신 " + (comp.quotes.changed || 0) + "건" +
        (comp.quotes.staleIgnored ? " · 오래된 응답 무시 " + comp.quotes.staleIgnored + "건" : ""));
    }
    if (comp.charts) compBits.push("charts 미해결 " + (comp.charts.failed || 0) + "건" + (comp.charts.skipped ? " (생략)" : ""));
    if (comp.v4) compBits.push("v4 " + (comp.v4.skipped ? "생략" : (comp.v4.ok === false ? "실패(직전 값 유지)" : "정상")) +
      (comp.v4.eligibility ? " · 분류 통과 " + comp.v4.eligibility.passed + " / 제외 " + comp.v4.eligibility.excluded + " / 확인 불가 " + comp.v4.eligibility.unverified : ""));
    if (comp.morning) compBits.push("08:52 갭 확인 " + (comp.morning.checks || 0) + "종목 (미수신 " + (comp.morning.unavailable || 0) + " · 09:02 분리 " + (comp.morning.open902 || 0) + ")");
    var cov = m.coverage || {};
    var covHtml = "—";
    if (cov.total) {
      var cs = cov.charts || {}, cq = cov.quotes || {}, cv4 = cov.v4 || {}, ce = cov.eligibility || {};
      covHtml = '<b>' + esc(cov.overall) + '%</b> <span class="tiny muted">(' + esc(cov.total) + '종목 기준 · 차트 ' +
        esc(cs.ok) + '/' + esc(cov.total) + ' · 시세 ' + esc(cq.ok) + '/' + esc(cov.total) +
        ' · v4 ' + esc(cv4.ok) + '/' + esc(cov.total) + ') · 분류 통과 ' + esc(ce.passed == null ? "—" : ce.passed) +
        ' / 제외 ' + esc(ce.excluded == null ? "—" : ce.excluded) + ' / 확인 불가 ' + esc(ce.unverified == null ? "—" : ce.unverified) + '</span>';
    }
    var symErrs = Array.isArray(m.symbolErrors) ? m.symbolErrors : [];
    var symHtml = symErrs.length
      ? '<ul class="small" style="margin:3px 0 0;padding-left:15px;color:var(--warn);line-height:1.5">' +
        symErrs.map(function (e) {
          return '<li>' + esc((e.name || "") + (e.code ? "(" + e.code + ")" : "")) + ' · ' +
            esc(e.stage || "") + ' — ' + esc(e.error || "") + '</li>';
        }).join("") + '</ul>'
      : '<span class="muted">없음</span>';
    var warns = (m.warnings || []).length
      ? '<ul class="small" style="margin:3px 0 0;padding-left:15px;color:var(--warn);line-height:1.5">' +
        m.warnings.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join("") + '</ul>'
      : '<span class="muted">없음</span>';
    box.innerHTML =
      '<div class="card manifest-card" id="manifestCard">' +
        '<div class="card-head"><h2>📦 데이터 스냅샷 manifest</h2><span class="aside">manifest.json · schema v' + esc(m.schemaVersion || "—") + '</span></div>' +
        '<div class="man-status">' + manifestPills(m) +
          '<span class="tiny muted">상태 ' + esc(manifestStatusText(m)) + ' · 지연 기준 ' + esc(m.staleThresholdBusinessDays || 2) + '영업일 경과</span></div>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' +
          '<tr><th>스냅샷 ID</th><td class="tiny"><b>' + esc(m.snapshot_id || "—") + '</b>' +
            (m.run_id !== undefined && m.run_id !== null ? ' <span class="muted">· run_id ' + esc(m.run_id) + '</span>' : '') + '</td></tr>' +
          '<tr><th>거래일</th><td><b>' + esc(m.tradeDate || meta.baseDate || "—") + '</b> ' + esc(m.baseDateLabel || "") + '</td></tr>' +
          '<tr><th>세션</th><td>' + esc(sess) + (m.sessionAsOf ? ' <span class="tiny muted">' + esc(String(m.sessionAsOf).replace("T", " ").slice(0, 16)) + '</span>' : '') + '</td></tr>' +
          '<tr><th>생성 시각</th><td>' + esc(String(m.generatedAt || "—").replace("T", " ").slice(0, 19)) + '</td></tr>' +
          '<tr><th>최신 관측</th><td>' + esc(String(m.latestObservationAt || "—").replace("T", " ").slice(0, 16)) +
            ' <span class="tiny muted">(' + esc(m.staleBusinessDays) + '영업일 경과 · 지연 ' + (m.stale ? "예" : "아니오") + ')</span></td></tr>' +
          '<tr><th>커버리지</th><td>' + covHtml + '</td></tr>' +
          '<tr><th>부분 실패</th><td>' + (m.partial ? '<b class="warn">있음</b>' : "없음") + ' — ' + warns + '</td></tr>' +
          '<tr><th>종목별 오류</th><td>' + symHtml + '</td></tr>' +
          '<tr><th>구성</th><td class="tiny">' + compBits.map(esc).join("<br>") + '</td></tr>' +
          '<tr><th>종가 고정</th><td class="tiny">' + esc(m.closeRule || "15:30 KRX 정규장 확정종가 고정(시간외 단일가·대체거래소 가격 혼입 금지)") + '</td></tr>' +
          '<tr><th>KRX 달력</th><td class="tiny">' + esc(m.krxCalendarVersion || "—") + (m.krxCalendar && m.krxCalendar.years ? ' · ' + esc(m.krxCalendar.years.join(", ")) + ' · 휴장일 ' + esc(m.krxCalendar.holidaysCount) + '일' : '') +
            ((m.krxSpecialOpen && Object.keys(m.krxSpecialOpen).length) ? ' · <b>특별 개장 ' + Object.keys(m.krxSpecialOpen).map(function (k) { return esc(k) + ' ' + esc(m.krxSpecialOpen[k]); }).join(', ') + '</b> (' + esc(m.krxSpecialOpenNote || "개장식 1시간 연기") + ')' : '') +
            ' <span class="muted">— ' + esc((m.krxCalendar && m.krxCalendar.note) || "거래일은 주말과 KRX 휴장일을 제외한 매매거래일 기준 · 임시공휴일은 manual update 필요") + '</span></td></tr>' +
          '<tr><th>미수신 원칙</th><td class="tiny">' + esc(m.missingPolicy || "미수신·오류 수치는 추정하지 않고 '확인 불가'로 표기(직전 값을 현재값처럼 쓰지 않음)") + '</td></tr>' +
          ((m.dataSources || []).length ? '<tr><th>데이터 출처</th><td class="tiny"><ul class="small" style="margin:0;padding-left:15px;line-height:1.5">' + m.dataSources.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join("") + '</ul></td></tr>' : '') +
          '<tr><th>공개 방식</th><td class="tiny muted">스테이징한 버전 세트(.snapshots/{snapshot_id}/) 검증 → 단일 활성 포인터(ACTIVE.json) 원자 전환 → 루트 data.json → manifest.json → data.js 교체·파일별 SHA-256·세트 검증. 교체 중단 시 직전 정상본 복원, 강제 종료 시 다음 실행이 활성 포인터 세트로 복원(섞인 스냅샷 0건) · 더 최신 run_id 가 이미 공개됐으면 이전 run 결과는 버림</td></tr>' +
        '</tbody></table></div>' +
      '</div>';
  }

  function renderFoot() {
    var m = D.meta || {};
    var mf = D.manifest;
    var manLine = (mf && typeof mf === "object")
      ? '<div class="foot-man">manifest v' + esc(mf.schemaVersion) + ' · ' + esc(mf.sessionLabel || mf.session || "") +
        ' · ' + esc(manifestStatusText(mf)) + (mf.stale ? ' (' + esc(mf.staleBusinessDays) + '영업일 경과)' : '') +
        ' · ' + esc(VERIFY_BANNER_TEXT) + ' (관찰 트랙 · EXP-001 기각)</div>'
      : "";
    $("#foot").innerHTML =
      '<div>기준일 ' + esc(m.baseDate || "") + ' 종가 · 화면 ' + esc(m.updatedLabel || "") + '</div>' +
      '<div>' + esc(m.disclaimer || "") + '</div>' +
      manLine +
      '<div style="margin-top:4px">이 화면은 정적 페이지입니다. 계좌·주문 기능은 없고, 매매를 실행하지 않습니다.</div>';
  }

  /* ------------------------------------------------------------------ *
   * 9b. 렌더 — 장중 현재가 점검 (intraday)
   *   data.intraday = { asOf, date, label, note,
   *     rows:[{code,name,track,base,price,ret,baseRet,dayHigh,dayLow,goal,stop,state}] }
   * ------------------------------------------------------------------ */
  function intradayPill(v) {
    var s = String(v || "");
    var cls = /목표|도달|급등/.test(s) ? "up"
      : /손절|터치|급락/.test(s) ? "down"
      : /정상|마감/.test(s) ? "" : "warn";
    return '<span class="pill sm ' + cls + '">' + esc(s || "—") + '</span>';
  }

  function renderIntraday() {
    var box = $("#intradayBox");
    if (!box) return;
    var it = D.intraday || {};
    var rows = it.rows || [];
    if (!rows.length) {
      box.innerHTML =
        '<div class="card intraday">' +
          '<div class="card-head"><h2>⏱️ 장중 현재가 점검</h2><span class="aside">09:30 · 12:10 · 14:30 (일시정지)</span></div>' +
          '<div class="empty"><b>오늘 장중 점검 데이터가 아직 없습니다</b>' + esc(it.note || "장중 점검이 다시 실행되면 추천가 대비 수익률과 목표·손절 도달 상태가 이 화면에 들어갑니다.") + '</div>' +
        '</div>';
      return;
    }
    var meta = D.meta || {};
    var stale = !!(it.date && meta.baseDate && it.date !== meta.baseDate);
    function rowBits(r, extraGoals) {
      var price = Number(r.price);
      var baseRet = (r.baseRet === undefined || r.baseRet === null)
        ? (r.base ? (price / r.base - 1) * 100 : null) : r.baseRet;
      var toGoal = r.goal ? (r.goal / price - 1) * 100 : null;
      var live = r.state && !/마감/.test(String(r.state));
      return {
        price: price, baseRet: baseRet, toGoal: toGoal, live: live,
        goalTxt: (extraGoals && live && toGoal !== null && toGoal > 0) ? '목표 ' + toGoal.toFixed(1) + '%' : ""
      };
    }
    var trs = rows.map(function (r) {
      var b = rowBits(r, true);
      return '<tr>' +
        '<td><b>' + esc(r.name) + '</b><div class="tiny muted nw">' + esc(r.code) +
          (r.track ? ' · Track ' + esc(r.track) : '') + '</div></td>' +
        '<td class="r num">' + nf(b.price) + '<div class="tiny ' + signCls(r.ret) + ' nw">' + pct(r.ret) + '</div></td>' +
        '<td class="r num ' + signCls(b.baseRet) + '">' + pct(b.baseRet) + '<div class="tiny muted nw">기준 ' + nf(r.base) + '</div></td>' +
        '<td class="c">' + intradayPill(r.state) +
          (b.goalTxt ? '<div class="tiny muted nw">' + b.goalTxt + '</div>' : '') + '</td>' +
      '</tr>';
    }).join("");
    var cards = rows.map(function (r) {
      var b = rowBits(r, true);
      return '<div class="m-card">' +
        '<div class="gc-top"><b>' + esc(r.name) + '</b><span class="tiny muted nw">' + esc(r.code) +
          (r.track ? ' · ' + esc(r.track) : '') + '</span>' +
          '<span class="gc-px num">' + nf(b.price) + '</span></div>' +
        '<div class="gc-bot"><span class="tiny muted nw">기준 ' + nf(r.base) + '</span>' +
          '<b class="num ' + signCls(b.baseRet) + '">' + pct(b.baseRet) + '</b>' +
          (b.goalTxt ? '<span class="tiny muted nw">' + b.goalTxt + '</span>' : '') +
          '<span class="gc-verd">' + intradayPill(r.state) + '</span></div>' +
      '</div>';
    }).join("");
    box.innerHTML =
      '<div class="card intraday">' +
        '<div class="card-head"><h2>⏱️ 장중 현재가 점검</h2><span class="aside">' + esc(it.asOf || it.label || "") + '</span></div>' +
        '<div class="tbl-wrap wide-only"><table class="min"><thead><tr>' +
          '<th>종목</th><th class="r">현재가</th><th class="r">추천가 대비 ' + hint("base") + '</th><th class="c">상태</th>' +
        '</tr></thead><tbody>' + trs + '</tbody></table></div>' +
        '<div class="mob-cards">' + cards + '</div>' +
        '<p class="tiny muted" style="margin:8px 0 0">' + esc(it.note || "평일 09:30 · 14:30에 자동 점검합니다.") + '</p>' +
        (stale ? '<p class="tiny muted" style="margin:4px 0 0">※ 마지막 점검(' + esc(it.asOf || "") + ') 이후 새 종가(' + esc(meta.baseDateLabel || "") + ')가 반영됐습니다. 다음 장중 점검 때 갱신됩니다.</p>' : '') +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 9c. 오늘 한 줄 요약 (초보자용 배너 · 상단 💡 요약 토글)
   *   data.market.oneLiner 가 있으면 그 문장, 없으면 국면·지수에서 자동 생성
   * ------------------------------------------------------------------ */
  function oneLinerOn() {
    try { return localStorage.getItem(ONELINER_KEY) !== "0"; } catch (e) { return true; }
  }
  function setOneLiner(on) {
    try { localStorage.setItem(ONELINER_KEY, on ? "1" : "0"); } catch (e) {}
    renderOneLiner();
  }
  function oneLinerText() {
    var mk = D.market || {};
    var raw = String(mk.oneLiner || "").trim();
    if (raw) return raw;
    var idx = (mk.indices || [])[0] || {};
    var n = (((D.tracks || {}).A || {}).picks || []).length;
    var bits = [];
    if (mk.regime) bits.push(mk.regime);
    if (idx.name) bits.push(idx.name + " " + pct(idx.change) + " · 200EMA " + pct(idx.vs200, 1));
    var far = (mk.indices || []).some(function (x) { return Number(x.vs200) <= -10; });
    bits.push(far
      ? "추세 추종 매수는 쉬고 단기 반등만 — 시초가 +5% 넘으면 사지 않고, 손절은 -5%에서 기계적으로"
      : "추세는 살아 있음 — 시초가 +5% 넘는 추격만 피하고, 계획한 분할·손절을 지키기");
    if (n) bits.push("오늘 후보 " + n + "종목");
    return bits.join(" — ");
  }
  function renderOneLiner() {
    var box = $("#oneLinerBox");
    var btn = $("#oneLinerToggle");
    var on = oneLinerOn();
    if (btn) {
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.setAttribute("title", on ? "오늘 한 줄 요약 끄기" : "오늘 한 줄 요약 켜기");
    }
    if (!box) return;
    box.hidden = !on;
    if (!on) { box.innerHTML = ""; return; }
    var dateTxt = (D.meta || {}).baseDateLabel || (D.market || {}).date || "";
    box.innerHTML =
      '<div class="oneliner" role="note" aria-label="오늘 한 줄 요약">' +
        '<span class="ol-ico" aria-hidden="true">💡</span>' +
        '<div class="ol-txt"><b>오늘 한 줄</b>' +
          '<span id="oneLinerText">' + esc(oneLinerText()) +
            (dateTxt ? '<em class="ol-date">' + esc(dateTxt) + '</em>' : '') + '</span>' +
        '</div>' +
      '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 9d. 최신 시세 매칭 · 내 보유·관심 (localStorage · 이 기기에만)
   *   quotes(종목코드→최신가) → intraday → morning → picks 순서로 찾는다
   * ------------------------------------------------------------------ */
  function baseISO() { return (D.meta || {}).baseDate || todayISO(); }

  function quoteFor(code) {
    code = String(code || "");
    if (!code) return null;
    var q = (D.quotes || {})[code];
    if (q && Number(q.price) > 0) {
      return { price: Number(q.price), date: q.date || baseISO(),
               label: q.label || q.date || "", source: q.source || "quotes" };
    }
    var it = D.intraday || {};
    var rows = it.rows || [];
    for (var i = 0; i < rows.length; i++) {
      if (String(rows[i].code) === code && Number(rows[i].price) > 0) {
        return { price: Number(rows[i].price), date: it.date || baseISO(),
                 label: it.label || it.asOf || "장중", source: "intraday" };
      }
    }
    var checks = (D.morning || {}).checks || [];
    for (var j = 0; j < checks.length; j++) {
      if (String(checks[j].code) === code && Number(checks[j].preOpen) > 0) {
        return { price: Number(checks[j].preOpen), date: baseISO(),
                 label: "시초가 예상체결", source: "morning" };
      }
    }
    var tks = ["A", "B"];
    for (var t = 0; t < tks.length; t++) {
      var tr = (D.tracks || {})[tks[t]] || {};
      var picks = tr.picks || [];
      for (var k = 0; k < picks.length; k++) {
        if (String(picks[k].code) === code && Number(picks[k].close) > 0) {
          return { price: Number(picks[k].close), date: tr.asOf || baseISO(),
                   label: (D.meta || {}).baseDateLabel || "추천일 종가", source: "picks" };
        }
      }
    }
    return null;
  }

  function loadHoldings() {
    var arr = lsJSON(HOLD_KEY, []);
    if (!Array.isArray(arr)) return [];
    return arr.filter(function (h) { return h && h.name && h.code; }).map(function (h, i) {
      return {
        id: String(h.id || ("h" + i + Math.random().toString(36).slice(2, 7))),
        name: String(h.name),
        code: String(h.code).replace(/\D/g, "").slice(0, 6),
        track: h.track === "B" ? "B" : "A",
        buyPrice: Number(h.buyPrice) || 0,
        qty: Number(h.qty) || 0,
        buyDate: parseISO(h.buyDate) ? String(h.buyDate) : baseISO(),
        target: Number(h.target) || 0,
        stop: Number(h.stop) || 0,
        manualPrice: Number(h.manualPrice) || 0,
        addedAt: String(h.addedAt || "")
      };
    });
  }
  function saveHoldings(list) { lsSet(HOLD_KEY, list); }

  function holdingStats(h) {
    var q = h.manualPrice
      ? { price: h.manualPrice, label: "직접 입력", date: baseISO(), source: "manual" }
      : quoteFor(h.code);
    var cur = q ? Number(q.price) || 0 : 0;
    var cost = h.buyPrice * h.qty;
    var value = cur * h.qty;
    return {
      q: q,
      cur: cur,
      ret: (cur && h.buyPrice) ? (cur / h.buyPrice - 1) * 100 : null,
      toTarget: (cur && h.target) ? (h.target / cur - 1) * 100 : null,
      toStop: (cur && h.stop) ? (h.stop / cur - 1) * 100 : null,
      days: weekdaySpan(h.buyDate, baseISO()),
      limit: h.track === "B" ? 15 : 10,
      cost: cost,
      value: value,
      pl: value - cost,
      plPct: cost ? ((value - cost) / cost) * 100 : null
    };
  }

  function addHoldingFromPick(btn) {
    var code = String(btn.getAttribute("data-code") || "").replace(/\D/g, "");
    if (!/^\d{6}$/.test(code)) { toast("종목코드를 읽지 못했습니다"); return; }
    var name = btn.getAttribute("data-name") || code;
    var list = loadHoldings();
    for (var i = 0; i < list.length; i++) {
      if (list[i].code === code) {
        toast("이미 내 보유에 있습니다 · 💼 내 보유 탭에서 수정하세요");
        return;
      }
    }
    list.push({
      id: "h" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
      name: name, code: code,
      track: btn.getAttribute("data-track") === "B" ? "B" : "A",
      buyPrice: Number(btn.getAttribute("data-price")) || 0,
      qty: 1,
      buyDate: baseISO(),
      target: Number(btn.getAttribute("data-target")) || 0,
      stop: Number(btn.getAttribute("data-stop")) || 0,
      manualPrice: 0,
      addedAt: new Date().toISOString()
    });
    saveHoldings(list);
    toast(name + " 내 보유에 추가 · 수량·매수일은 💼 내 보유에서 수정");
    renderHoldings();
    syncHoldButtons();
  }

  function syncHoldButtons() {
    var codes = {};
    loadHoldings().forEach(function (h) { codes[h.code] = 1; });
    $$(".add-hold").forEach(function (b) {
      var on = !!codes[String(b.getAttribute("data-code") || "")];
      b.classList.toggle("held", on);
      b.textContent = on ? "보유 중 ✓" : "💼 내 보유에 추가";
      b.setAttribute("aria-label", on ? "이미 내 보유에 등록된 종목" : "이 종목을 내 보유에 한 번에 추가");
    });
  }

  var holdEditId = null, holdFormOpen = false;
  var holdDelId = null, holdDelTimer = null;

  function fval(id) {
    var e = document.getElementById(id);
    return e ? String(e.value === undefined || e.value === null ? "" : e.value).trim() : "";
  }
  function fnum(id) {
    var v = fval(id).replace(/,/g, "");
    if (v === "") return 0;
    var n = Number(v);
    return isNaN(n) ? 0 : n;
  }

  function holdFormHtml() {
    var h = null;
    if (holdEditId) {
      var list = loadHoldings();
      for (var i = 0; i < list.length; i++) if (list[i].id === holdEditId) h = list[i];
    }
    var d = h || {};
    var isEdit = !!h;
    return '<form class="hold-form" id="holdForm" autocomplete="off"' + (holdFormOpen ? "" : " hidden") + '>' +
      '<div class="hf-head"><b>' + (isEdit ? "종목 수정" : "종목 추가") + '</b>' +
        '<span class="tiny muted">가격은 원 단위 · 목표·손절을 비우면 자동 계산</span></div>' +
      '<input type="hidden" id="hf-id" value="' + esc(d.id || "") + '">' +
      '<div class="hf-grid">' +
        '<label>종목명<input id="hf-name" type="text" value="' + esc(d.name || "") + '" placeholder="예: 셀트리온" required></label>' +
        '<label>종목코드<input id="hf-code" type="text" inputmode="numeric" maxlength="6" value="' + esc(d.code || "") + '" placeholder="6자리" required></label>' +
        '<label>트랙<select id="hf-track">' +
          '<option value="A"' + (d.track === "B" ? "" : " selected") + '>Track A · 손절 -5% · 10일</option>' +
          '<option value="B"' + (d.track === "B" ? " selected" : "") + '>Track B · 손절 -7% · 15일</option>' +
        '</select></label>' +
        '<label>매수가<input id="hf-buy" type="number" min="1" step="1" inputmode="numeric" value="' + (d.buyPrice || "") + '" required></label>' +
        '<label>수량<input id="hf-qty" type="number" min="1" step="1" inputmode="numeric" value="' + (d.qty || 1) + '" required></label>' +
        '<label>매수일<input id="hf-date" type="date" value="' + esc(d.buyDate || baseISO()) + '" required></label>' +
        '<label>목표가<input id="hf-target" type="number" min="1" step="1" inputmode="numeric" value="' + (d.target || "") + '"></label>' +
        '<label>손절가<input id="hf-stop" type="number" min="1" step="1" inputmode="numeric" value="' + (d.stop || "") + '"></label>' +
        '<label class="wide">현재가 직접 입력 (선택)<input id="hf-manual" type="number" min="1" step="1" inputmode="numeric" value="' + (d.manualPrice || "") + '" placeholder="비우면 최신 시세를 자동으로 맞춥니다"></label>' +
      '</div>' +
      '<p class="tiny down" id="holdErr" hidden></p>' +
      '<div class="hf-actions">' +
        '<button type="submit" class="mini primary" data-save="1">' + (isEdit ? "수정 저장" : "저장") + '</button>' +
        '<button type="button" class="mini" data-cancel="1">취소</button>' +
      '</div>' +
    '</form>';
  }

  function openHoldForm(id) {
    holdEditId = id || null;
    holdFormOpen = true;
    holdDelId = null;
    renderHoldings();
    var f = $("#holdForm");
    if (f) {
      try { f.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) {}
      var n = $("#hf-name");
      if (n) { try { n.focus({ preventScroll: true }); } catch (e) {} }
    }
  }
  function closeHoldForm() {
    holdEditId = null;
    holdFormOpen = false;
    renderHoldings();
  }

  function holdError(msg) {
    var e = $("#holdErr");
    if (e) { e.textContent = msg; e.hidden = false; }
    toast(msg);
  }

  function saveHoldForm() {
    var name = fval("hf-name");
    var code = fval("hf-code").replace(/\D/g, "");
    var track = fval("hf-track") === "B" ? "B" : "A";
    var buy = Math.round(fnum("hf-buy"));
    var qty = Math.round(fnum("hf-qty"));
    var date = fval("hf-date");
    var target = Math.round(fnum("hf-target"));
    var stop = Math.round(fnum("hf-stop"));
    var manual = Math.round(fnum("hf-manual"));
    var id = fval("hf-id");

    if (!name) return holdError("종목명을 입력하세요");
    if (!/^\d{6}$/.test(code)) return holdError("종목코드는 6자리 숫자입니다 (예: 068270)");
    if (!(buy > 0)) return holdError("매수가를 입력하세요");
    if (!(qty > 0)) return holdError("수량을 1주 이상 입력하세요");
    if (!parseISO(date)) return holdError("매수일을 YYYY-MM-DD로 입력하세요");
    if (!target) target = Math.round(buy * 1.10);
    if (!stop) stop = Math.round(buy * (track === "B" ? 0.93 : 0.95));
    if (target <= buy) return holdError("목표가는 매수가보다 높아야 합니다");
    if (stop >= buy) return holdError("손절가는 매수가보다 낮아야 합니다");

    var list = loadHoldings();
    var dup = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].code === code && list[i].id !== id) dup = list[i];
    }
    if (dup) return holdError("이미 등록된 종목입니다: " + dup.name + " (" + code + ")");

    if (id) {
      var hit = false;
      list = list.map(function (h) {
        if (h.id !== id) return h;
        hit = true;
        return { id: id, name: name, code: code, track: track, buyPrice: buy, qty: qty,
                 buyDate: date, target: target, stop: stop, manualPrice: manual, addedAt: h.addedAt || "" };
      });
      if (!hit) return holdError("수정할 종목을 찾지 못했습니다");
      toast(name + " 수정 저장");
    } else {
      list.push({ id: "h" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
                  name: name, code: code, track: track, buyPrice: buy, qty: qty, buyDate: date,
                  target: target, stop: stop, manualPrice: manual, addedAt: new Date().toISOString() });
      toast(name + " 내 보유에 추가");
    }
    saveHoldings(list);
    holdEditId = null;
    holdFormOpen = false;
    renderHoldings();
    syncHoldButtons();
  }

  function askDelete(btn) {
    var id = btn.getAttribute("data-del");
    if (holdDelId === id) {
      window.clearTimeout(holdDelTimer);
      holdDelId = null;
      var list = loadHoldings().filter(function (h) { return h.id !== id; });
      saveHoldings(list);
      toast("삭제했습니다");
      renderHoldings();
      syncHoldButtons();
      return;
    }
    holdDelId = id;
    btn.classList.add("armed");
    btn.textContent = "한 번 더 누르면 삭제";
    window.clearTimeout(holdDelTimer);
    holdDelTimer = window.setTimeout(function () {
      holdDelId = null;
      btn.classList.remove("armed");
      btn.textContent = "🗑 삭제";
    }, 3000);
  }

  function renderHoldings() {
    var box = $("#holdingsBox");
    if (!box) return;
    var list = loadHoldings();
    var kpi = "";

    if (list.length) {
      var cost = 0, value = 0, pricedCost = 0, priced = 0;
      list.forEach(function (h) {
        var s = holdingStats(h);
        cost += s.cost;
        if (s.cur) { value += s.value; pricedCost += s.cost; priced++; }
      });
      var pl = value - pricedCost;
      var plPct = pricedCost ? (pl / pricedCost) * 100 : null;
      kpi = '<div class="kpis" id="holdKpis" style="margin-bottom:10px">' +
        '<div class="kpi"><div class="k">보유 종목</div><div class="v num">' + list.length + '개</div>' +
          '<div class="s">' + priced + '개 시세 반영</div></div>' +
        '<div class="kpi"><div class="k">총 투입금</div><div class="v num">' + manwon(cost) + '</div>' +
          '<div class="s">' + nf(cost) + '원</div></div>' +
        '<div class="kpi"><div class="k">평가금액</div><div class="v num">' + manwon(value) + '</div>' +
          '<div class="s">' + nf(value) + '원</div></div>' +
        '<div class="kpi"><div class="k">평가손익</div><div class="v num ' + signCls(pl) + '">' +
          (pl > 0 ? "+" : (pl < 0 ? "-" : "")) + manwon(Math.abs(pl)) + '</div>' +
          '<div class="s ' + signCls(plPct) + '">' + (plPct === null ? "—" : pct(plPct)) + '</div></div>' +
      '</div>';
    }

    var rows = list.map(function (h) {
      var s = holdingStats(h);
      var srcTxt = h.manualPrice ? "직접 입력" : (s.q ? (s.q.label || s.q.date) : "시세 없음 · 직접 입력");
      var dayPill = s.days > s.limit
        ? '<span class="pill sm warn">만기 초과 ' + s.days + "/" + s.limit + '일차</span>'
        : '<span class="pill sm">' + s.days + "/" + s.limit + '일차</span>';
      return '<div class="hold" data-id="' + esc(h.id) + '" data-code="' + esc(h.code) + '">' +
        '<div class="hold-top">' +
          '<div class="hold-nm"><b>' + esc(h.name) + '</b> ' +
            '<span class="pill sm ' + (h.track === "B" ? "ok" : "acc") + '">' + h.track + '</span>' +
            '<div class="tiny muted">' + esc(h.code) + ' · ' + esc(h.buyDate) + ' 매수</div></div>' +
          '<div class="hold-ret"><b class="num ' + signCls(s.ret) + '">' + (s.ret === null ? "—" : pct(s.ret)) + '</b>' +
            '<div class="tiny ' + signCls(s.pl) + '">평가손익 ' + (s.cur ? (s.pl > 0 ? "+" : (s.pl < 0 ? "-" : "")) + nf(Math.abs(s.pl)) + '원' : '—') + '</div></div>' +
        '</div>' +
        '<div class="hold-grid">' +
          '<div class="hg"><span class="k">매수 단가 × 수량</span><b class="num">' + nf(h.buyPrice) + ' × ' + nf(h.qty) + '주</b>' +
            '<span class="s">투입 ' + nf(s.cost) + '원</span></div>' +
          '<div class="hg"><span class="k">현재가</span><b class="num">' + (s.cur ? nf(s.cur) : "—") + '</b>' +
            '<span class="s">' + esc(srcTxt) + '</span></div>' +
          '<div class="hg"><span class="k">목표까지</span><b class="num up">' + (s.toTarget === null ? "—" : pct(s.toTarget, 1)) + '</b>' +
            '<span class="s">' + (h.target ? nf(h.target) + '원' : '목표 미입력') + '</span></div>' +
          '<div class="hg"><span class="k">손절까지</span><b class="num down">' + (s.toStop === null ? "—" : pct(s.toStop, 1)) + '</b>' +
            '<span class="s">' + (h.stop ? nf(h.stop) + '원' : '손절 미입력') + '</span></div>' +
        '</div>' +
        '<div class="hold-foot">' + dayPill +
          '<div class="hold-actions">' +
            '<button type="button" class="mini copy-btn" data-copy="' + esc(h.code) + '" data-label="📋 코드 복사">📋 코드 복사</button>' +
            '<a class="mini mable-btn" href="' + mableHref() + '" data-code="' + esc(h.code) + '" title="' + esc(mableTitle()) + '" target="_blank" rel="noopener noreferrer">📱 M-able 열기</a>' +
            '<button type="button" class="mini" data-edit="' + esc(h.id) + '">✎ 수정</button>' +
            '<button type="button" class="mini danger" data-del="' + esc(h.id) + '">🗑 삭제</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    }).join("");

    var body = list.length ? rows
      : '<div class="empty"><b>아직 등록한 종목이 없습니다</b>' +
        '위 ＋ 종목 추가로 직접 넣거나, 자세히 탭의 종목 상세에서 💼 내 보유에 추가를 한 번 누르면 바로 들어옵니다.</div>';

    box.innerHTML =
      '<div class="card">' +
        '<div class="card-head"><h2>보유 현황</h2><span class="aside">이 기기에만 저장 · 서버 전송 없음</span></div>' +
        kpi +
        '<div class="hold-tools">' +
          '<button type="button" class="mini primary" id="holdAddBtn">＋ 종목 추가</button>' +
          '<button type="button" class="mini" id="holdBackupBtn" title="보유 내역을 JSON 파일로 내려받기 (외부 서버 전송 없음)">⬇ JSON 백업</button>' +
          '<button type="button" class="mini" id="holdRestoreBtn" title="JSON 백업 파일에서 복원 — 버전·필수 필드·체크섬 검증 통과 시에만 적용">⬆ JSON 복원</button>' +
          '<input type="file" id="holdRestoreFile" accept=".json,application/json" hidden aria-label="보유 백업 JSON 파일 선택">' +
          '<span class="tiny muted">현재가는 data.js 최신 시세(' + esc((D.meta || {}).baseDateLabel || baseISO()) + ')와 자동 매칭됩니다.</span>' +
        '</div>' +
        '<p class="tiny" id="holdBackupMsg" role="status" aria-live="polite" hidden style="margin:6px 0 0"></p>' +
        '<button type="button" class="mini primary" id="holdRestoreApply" hidden style="margin:4px 0 0">복원 적용 (기존 보유 교체)</button>' +
        holdFormHtml() +
        '<div id="holdList">' + body + '</div>' +
        '<p class="tiny muted" style="margin:10px 0 0">' +
          '보유 경과일은 매수일을 1일차로 센 평일 수입니다(A 10거래일 · B 15거래일 기준). 한도를 넘긴 종목에는 만기 청산 검토 배지가 붙습니다.' +
        '</p>' +
      '</div>';
  }

  function bindHoldings() {
    var box = $("#holdingsBox");
    if (!box || box.getAttribute("data-bound") === "1") return;
    box.setAttribute("data-bound", "1");
    box.addEventListener("click", function (ev) {
      var t = ev.target;
      if (!t || !t.closest) return;
      if (t.closest("#holdAddBtn")) { openHoldForm(null); return; }
      if (t.closest("#holdBackupBtn")) { downloadHoldingsBackup(); return; }
      if (t.closest("#holdRestoreBtn")) {
        var fi = $("#holdRestoreFile");
        if (fi) { fi.value = ""; fi.click(); }
        return;
      }
      if (t.closest("#holdRestoreApply")) { applyHoldingsRestore(); return; }
      var cp = t.closest(".copy-btn");
      if (cp) { copyText(cp, cp.getAttribute("data-copy") || ""); return; }
      var mb = t.closest(".mable-btn");
      if (mb) {
        var code = mb.getAttribute("data-code") || "";
        copySilent(code);
        toast("종목코드 " + code + " 복사됨 · M-able 검색창에 붙여넣기");
        return;
      }
      var ed = t.closest("[data-edit]");
      if (ed) { openHoldForm(ed.getAttribute("data-edit")); return; }
      var dl = t.closest("[data-del]");
      if (dl) { askDelete(dl); return; }
      if (t.closest("[data-cancel]")) { closeHoldForm(); return; }
    });
    box.addEventListener("submit", function (ev) {
      ev.preventDefault();
      saveHoldForm();
    });
    box.addEventListener("change", function (ev) {
      var t = ev.target;
      if (t && t.id === "holdRestoreFile") {
        readHoldingsBackupFile(t.files && t.files[0] ? t.files[0] : null);
      }
    });
    box.addEventListener("input", function (ev) {
      var t = ev.target;
      if (!t || (t.id !== "hf-buy" && t.id !== "hf-track")) return;
      var buy = Number(($("#hf-buy") || {}).value || 0);
      var isB = ($("#hf-track") || {}).value === "B";
      if (!(buy > 0)) return;
      var tgt = $("#hf-target"), stp = $("#hf-stop");
      if (tgt && !tgt.value) tgt.placeholder = "자동 " + nf(Math.round(buy * 1.1));
      if (stp && !stp.value) stp.placeholder = "자동 " + nf(Math.round(buy * (isB ? 0.93 : 0.95)));
    });
  }

  /* ------------------------------------------------------------------ *
   * 9e. 투입금 계산기 (종목 상세 안 · 1회 투입금은 localStorage 공통 저장)
   * ------------------------------------------------------------------ */
  function calcBudget() { return clampNum(Number(lsJSON(BUDGET_KEY, 200)) || 200, 1, 100000); }

  function calcHtml(p, trackId) {
    var base = Number(p.close) || 0;
    var stopVal = Number(trackId === "B" ? (p.stop7 || p.stop) : p.stop) || 0;
    var idBase = "calc-" + esc(p.code) + "-" + trackId;
    return '<div class="calc" data-code="' + esc(p.code) + '" data-base="' + base +
        '" data-target="' + (Number(p.target) || 0) + '" data-stop="' + stopVal + '">' +
      '<div class="calc-head"><h4>💰 투입금 계산기</h4>' +
        '<span class="tiny muted">기준가 ' + nf(base) + '원 · 금액만 바꾸면 바로 계산</span></div>' +
      '<div class="calc-in">' +
        '<label for="' + idBase + '">1회 투입</label>' +
        '<input class="calc-budget" id="' + idBase + '" type="number" min="1" max="100000" step="10" ' +
          'inputmode="numeric" value="' + calcBudget() + '" aria-label="1회 투입 금액(만원)">' +
        '<span class="unit">만원</span>' +
        '<span class="tiny muted calc-won"></span>' +
      '</div>' +
      '<div class="calc-out">' +
        '<div class="co"><span>매수 가능</span><b class="num calc-qty">—</b><em class="calc-cost"></em></div>' +
        '<div class="co"><span>목표 도달 수익</span><b class="num up calc-profit">—</b><em class="calc-target"></em></div>' +
        '<div class="co"><span>손절 시 최대 손실</span><b class="num down calc-loss">—</b><em class="calc-stop"></em></div>' +
      '</div>' +
      '<div class="tbl-wrap"><table class="min calc-split"><tbody>' +
        '<tr><th>A 50/50</th><td class="calc-sa">—</td></tr>' +
        '<tr><th>A 1/3</th><td class="calc-sa13">—</td></tr>' +
        '<tr><th>B 1/2+1/2</th><td class="calc-sb">—</td></tr>' +
      '</tbody></table></div>' +
      '<p class="tiny muted calc-note">손절 -' + (trackId === "B" ? "7" : "5") +
        '% · 목표 +10% 기준이며 수수료·세금은 빼지 않았습니다.</p>' +
    '</div>';
  }

  function updateCalc(box) {
    if (!box) return;
    var base = Number(box.getAttribute("data-base")) || 0;
    var target = Number(box.getAttribute("data-target")) || 0;
    var stop = Number(box.getAttribute("data-stop")) || 0;
    var inp = $(".calc-budget", box);
    var budget = Math.max(0, Number(inp && inp.value) || 0);
    var money = Math.round(budget * 10000);
    var qty = base > 0 ? Math.floor(money / base) : 0;
    var cost = qty * base;
    var profit = qty * Math.max(0, target - base);
    var loss = qty * Math.max(0, base - stop);
    var left = money - cost;

    var set = function (sel, txt) { var e = $(sel, box); if (e) e.textContent = txt; };
    set(".calc-won", budget > 0 ? ("= " + won(money) + (qty && left > 0 ? " · 잔액 " + nf(left) + "원" : "")) : "금액을 입력하세요");
    set(".calc-qty", qty ? qty + "주" : "0주");
    set(".calc-cost", qty ? won(cost) : "투입금이 기준가보다 적습니다");
    set(".calc-profit", qty ? "+" + nf(profit) + "원" : "—");
    set(".calc-target", target && base ? pct((target / base - 1) * 100, 1) : "");
    set(".calc-loss", qty ? "-" + nf(loss) + "원" : "—");
    set(".calc-stop", stop && base ? pct((stop / base - 1) * 100, 1) : "");

    var a1 = Math.floor(qty / 2), a2 = qty - a1;
    var c1 = Math.max(1, Math.floor(qty / 3)), c2 = qty - c1;
    set(".calc-sa", qty ? "1차 " + a1 + "주 + 2차 " + a2 + "주" : "—");
    set(".calc-sa13", qty ? "1차 " + c1 + "주 · 나머지 " + c2 + "주는 눌림 대기(+2~5% 갭)" : "—");
    set(".calc-sb", qty ? "1차 " + a1 + "주 + 2차(-3%) " + a2 + "주" : "—");
  }

  function bindCalc(root) {
    if (!root) return;
    $$(".calc", root).forEach(updateCalc);
    if (root.getAttribute("data-calc") === "1") return;
    root.setAttribute("data-calc", "1");
    root.addEventListener("input", function (ev) {
      var t = ev.target;
      if (!t || !t.closest || !t.closest(".calc-budget")) return;
      var v = clampNum(t.value, 0, 100000);
      if (v > 0) lsSet(BUDGET_KEY, v);
      $$(".calc-budget").forEach(function (o) { if (o !== t) o.value = v; });
      $$(".calc").forEach(updateCalc);
    });
  }

  /* ------------------------------------------------------------------ *
   * 9f. 과거 추천 성적표 (data.history — update_data.py 가 자동 누적)
   * ------------------------------------------------------------------ */
  function histList() {
    var h = D.history;
    if (!Array.isArray(h)) return [];
    return h.filter(function (e) { return e && e.date && e.tracks; })
      .slice()
      .sort(function (a, b) { return String(a.date) < String(b.date) ? 1 : -1; });
  }

  /* 2026-12-25: 성적표 구간 태그 — 오염(시간외 포함 일봉) 구간과 정규장(15:30 분봉) 구간을 분리 표시한다.
     data.js history[].priceBasis · ruleEpoch 를 읽고, 없으면 날짜 규칙으로 대체한다. */
  var HIST_BASIS_MINUTE_FROM = "2026-12-23";
  var HIST_EPOCH_VERIFY_FROM = "2026-12-21";
  function histBasis(entry) {
    var e = entry || {};
    var pb = String(e.priceBasis || "");
    if (pb !== "minute_1530" && pb !== "daily_after_hours" && pb !== "mixed") {
      pb = String(e.date || "") >= HIST_BASIS_MINUTE_FROM ? "minute_1530" : "daily_after_hours";
    }
    if (pb === "minute_1530") return { code: pb, cls: "ok", short: "정규장 15:30 분봉 기준", label: e.priceBasisLabel || "정규장 15:30 분봉 기준 — 정규장 확정 종가로 계산" };
    if (pb === "mixed") return { code: pb, cls: "warn", short: "혼합(정규장·시간외 일봉)", label: e.priceBasisLabel || "혼합(정규장 분봉·시간외 포함 일봉)" };
    return { code: "daily_after_hours", cls: "warn", short: "시간외 포함 일봉 기준(오염 구간)", label: e.priceBasisLabel || "시간외 포함 일봉 기준(오염 구간) — 정규장 확정 종가 아님" };
  }
  function histEpoch(entry) {
    var e = entry || {};
    var ep = String(e.ruleEpoch || "");
    if (ep !== "legacy" && ep !== "verify_1222") {
      ep = String(e.date || "") >= HIST_EPOCH_VERIFY_FROM ? "verify_1222" : "legacy";
    }
    if (ep === "legacy") return { code: ep, cls: "", short: "구 규칙(개편 전)", label: e.ruleEpochLabel || "구 규칙(2026-12-22 개편 전)" };
    return { code: "verify_1222", cls: "", short: "검증 전용 개편(12/22~)", label: e.ruleEpochLabel || "검증 전용 개편(2026-12-22~) — 매수 금지 · 모의 관찰" };
  }

  /* 2026-12-25: 성적표는 '직전 추천 → 다음 거래일 성적'(평가 완료된 가장 최근 기준일)을 기본으로 보여 준다.
     기준일 당일 추천은 아직 평가 전이라 기본 선택에서 뺀다. */
  function histEntryJudged(entry) {
    var rv = (entry || {}).review || {};
    if (rv.A || rv.B) return true;
    return !!sensOf(entry);
  }
  function histEntryEvalDate(entry) {
    var sn = sensOf(entry);
    if (sn && sn.evalDate) return String(sn.evalDate).slice(0, 10);
    if (entry && entry.evalDate) return String(entry.evalDate).slice(0, 10);
    return "";
  }
  function isoMdWd(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || "").slice(0, 10));
    if (!m) return String(iso || "");
    var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    if (isNaN(d.getTime())) return Number(m[2]) + "/" + Number(m[3]);
    return Number(m[2]) + "/" + Number(m[3]) + "(" + ["일", "월", "화", "수", "목", "금", "토"][d.getDay()] + ")";
  }
  function histLatestJudged(list) {
    for (var i = 0; i < list.length; i++) if (histEntryJudged(list[i])) return list[i];
    return null;
  }
  function histSelected() {
    var list = histList();
    if (!list.length) return null;
    var want = "";
    try { want = localStorage.getItem(HIST_KEY) || ""; } catch (e) {}
    for (var i = 0; i < list.length; i++) if (String(list[i].date) === want) return list[i];
    var lj = histLatestJudged(list);
    return lj || list[0];
  }

  function sensOf(entry) {
    var s = entry && entry.sensitivity;
    return (s && typeof s === "object" && s.tracks && typeof s.tracks === "object") ? s : null;
  }

  function histRowsFor(entry, trackId) {
    var t = ((entry || {}).tracks || {})[trackId] || {};
    var sens = sensOf(entry);
    var sret = null, sclose = {}, evalDate = "";
    if (sens && sens.tracks && sens.tracks[trackId] && Array.isArray(sens.tracks[trackId].returns)) {
      sret = {};
      sens.tracks[trackId].returns.forEach(function (x) {
        if (x && x.code != null && typeof x.ret === "number") {
          sret[String(x.code)] = x.ret;
          if (typeof x.close === "number" && x.close > 0) sclose[String(x.code)] = x.close;
        }
      });
      evalDate = String(sens.evalDate || "");
    }
    var judgedEntry = histEntryJudged(entry);
    var isBaseEntry = String((entry || {}).date || "") === String(((D.meta || {}).baseDate) || "");
    return (t.picks || []).map(function (p) {
      var code = String(p.code || "");
      var q = quoteFor(code) || {};
      var cur = Number(q.price) || 0;
      var base = Number(p.close) || 0;
      var stop = Number(trackId === "B" ? (p.stop7 || p.stop) : p.stop) || 0;
      var target = Number(p.target) || 0;
      var ret = (cur && base) ? (cur / base - 1) * 100 : null;
      var qLabel = q.label || q.date || "";
      if (!judgedEntry && isBaseEntry) {
        /* 기준일 당일 추천은 아직 평가 전 — 현재가=기준가라 0.00%/-0.30%로 보이면 오해라서 '평가 전'으로 둔다 */
        return { p: p, cur: base, base: base, stop: stop, target: target, ret: null,
                 verdict: "평가 전", qLabel: "아직 평가 전" };
      }
      /* 확정 종가 기준 민감도 진단이 있으면 그 수익률을 그대로 쓴다(다음 거래일 확정종가) */
      if (sret && Object.prototype.hasOwnProperty.call(sret, code)) {
        ret = sret[code];
        if (sclose[code]) cur = sclose[code];
        else if (base) cur = base * (1 + ret / 100);
        var bWord = histBasis(entry).code === "minute_1530" ? "확정종가" : "시간외 포함 일봉 종가";
        qLabel = evalDate ? (evalDate.slice(5).replace("-", "/") + " " + bWord) : bWord;
      }
      var verdict = "진행중";
      if (!cur) verdict = "시세 없음";
      else if (target && cur >= target) verdict = "목표 도달";
      else if (stop && cur <= stop) verdict = "손절";
      return { p: p, cur: cur, base: base, stop: stop, target: target, ret: ret,
               verdict: verdict, qLabel: qLabel };
    });
  }

  function histStats(entry) {
    var out = {};
    ["A", "B"].forEach(function (tk) {
      var rows = histRowsFor(entry, tk);
      var agg = { n: rows.length, hit: 0, stop: 0, sum: 0, cnt: 0, rows: rows, judged: histEntryJudged(entry),
                  pos: 0, neg: 0, pos35: 0, neg35: 0, netWin: 0 };
      rows.forEach(function (r) {
        if (r.verdict === "목표 도달") agg.hit++;
        if (r.verdict === "손절") agg.stop++;
        if (r.ret !== null) {
          agg.sum += r.ret; agg.cnt++;
          // 2026-12-22: 실전 성적표에도 왕복 거래비용 차감 후 수익률·PF 병기 (기본 0.30% · 0.35% 민감도)
          var net = r.ret - COST_PCT, net35 = r.ret - COST_PCT_ALT;
          r.net = net; r.net35 = net35;
          if (net > 0) { agg.pos += net; agg.netWin++; } else { agg.neg += -net; }
          if (net35 > 0) agg.pos35 += net35; else agg.neg35 += -net35;
        }
      });
      var rv = ((entry || {}).review || {})[tk];
      if (rv && typeof rv === "object") {
        if (typeof rv.hit === "number") { agg.hit = rv.hit; agg.judged = true; }
        if (typeof rv.stop === "number") agg.stop = rv.stop;
        if (typeof rv.avgRet === "number") {
          agg.sum = rv.avgRet * (Number(rv.n) || agg.n || 1);
          agg.cnt = Number(rv.n) || agg.n || 1;
          agg.judged = true;
        }
      }
      agg.avg = agg.cnt ? agg.sum / agg.cnt : null;
      agg.avgNet = agg.avg === null ? null : agg.avg - COST_PCT;
      agg.avgNet35 = agg.avg === null ? null : agg.avg - COST_PCT_ALT;
      agg.pfNet = agg.neg > 0 ? agg.pos / agg.neg : null;
      agg.pfNet35 = agg.neg35 > 0 ? agg.pos35 / agg.neg35 : null;
      out[tk] = agg;
    });
    return out;
  }

  function histPill(v) {
    var cls = v === "목표 도달" ? "ok" : v === "손절" ? "up" : v === "진행중" ? "warn" : "";
    return '<span class="pill sm ' + cls + '">' + esc(v) + '</span>';
  }

  /* ---- 성적표 기준 통일 (2026-12-20): 두 트랙을 같은 체결 가정으로 나란히 -------- */
  function btRow(key) {
    var rows = (D.backtest || {}).rows || [];
    for (var i = 0; i < rows.length; i++) if (rows[i].key === key) return rows[i];
    return null;
  }
  function sectorKeyOf(p) {
    var s = plainTxt(p && p.sector);
    if (!s) return plainTxt(p && p.market) || "기타";
    return s.split("(")[0].replace(/[\s·]+$/, "").trim() || "기타";
  }
  function sectorConc(tk) {
    var snaps = [];
    var cur = ((D.tracks || {})[tk] || {}).picks || [];
    if (cur.length) snaps.push({ label: (D.meta || {}).baseDate || "현재", picks: cur });
    histList().forEach(function (e) {
      var pk = (((e.tracks || {})[tk] || {}).picks) || [];
      if (pk.length) snaps.push({ label: e.date, picks: pk });
    });
    var current = null, worst = null;
    snaps.forEach(function (s, idx) {
      var counts = {};
      s.picks.forEach(function (p) { var k = sectorKeyOf(p); counts[k] = (counts[k] || 0) + 1; });
      var topKey = "", topN = 0;
      Object.keys(counts).forEach(function (k) { if (counts[k] > topN) { topN = counts[k]; topKey = k; } });
      var info = { total: s.picks.length, sectors: Object.keys(counts).length, maxCount: topN,
                   maxKey: topKey, pct: s.picks.length ? Math.round(topN / s.picks.length * 1000) / 10 : 0, label: s.label };
      if (idx === 0) current = info;
      if (!worst || info.maxCount > worst.maxCount || (info.maxCount === worst.maxCount && info.pct > worst.pct)) {
        worst = { total: info.total, sectors: info.sectors, maxCount: info.maxCount, maxKey: info.maxKey, pct: info.pct, label: info.label };
      }
    });
    return { current: current, worst: worst };
  }
  function sectorConcText(tk) {
    var s = sectorConc(tk), c = s.current, w = s.worst;
    if (!c) return "미집계(재개 후 누적)";
    var bits = ["현재 " + c.maxCount + "/" + c.total + "종목(" + c.pct + "%)"];
    if (w && w.maxCount > c.maxCount) {
      bits.push("스냅샷 최대 " + w.maxCount + "/" + w.total + "(" + w.pct + "%," + mmdd(w.label) + ")");
    }
    if (tk === "B") bits.push("규칙: 동일 섹터 최대 2종목");
    return bits.join(" · ");
  }

  /* ---- 2026-12-23 P1: 성적표 민감도 진단 카드 ----------------------------------
     평균·중앙값·최대 기여 1종목·ex-top1(그 종목 제외 평균)을 한눈에 — 1종목이 만든 착시를 걷어낸다.
     ex-top1·중앙값은 민감도 진단용이며 실현 성적 대체값이 아니다. */
  function sensTrackOneLiner(tk, t) {
    if (!t || t.avg === null || t.avg === undefined) return "";
    var s = "Track " + tk + " 평균 " + pct(t.avg);
    if (t.top) {
      s += " — " + t.top.name + "(" + pct(t.top.ret) + ") 한 종목을 빼면 " + pct(t.exTop1);
      if (Number(t.avg) > 0 && Number(t.exTop1) < 0) s += " (플러스→마이너스 전환: 이 한 종목 몫)";
      else if (Number(t.avg) < 0 && Number(t.exTop1) > 0) s += " (마이너스→플러스 전환: 이 한 종목 몫)";
    }
    return s;
  }
  function sensitivityCardHtml(sel, list) {
    var sens = sensOf(sel);
    var showing = sel;
    var preNote = "";
    if (!sens) {
      var isCurrent = String((D.meta || {}).baseDate || "") === String(sel.date || "");
      if (isCurrent) {
        for (var i = 0; i < list.length; i++) {
          if (sensOf(list[i])) { sens = sensOf(list[i]); showing = list[i]; break; }
        }
        if (sens) {
          preNote = "선택한 " + sel.date + " 기준일은 아직 평가 전이에요(다음 거래일 종가가 나오면 계산). 아래는 가장 최근에 계산된 " +
            showing.date + " → " + String(sens.evalDate || "") + " 성적이에요.";
        }
      }
    }
    var discTxt = "ex-top1·중앙값은 민감도 진단용 — 실현 성적 대체값 아님.";
    if (sens && sens.disclaimer) discTxt = String(sens.disclaimer);
    if (discTxt.indexOf("실현 성적 대체값 아님") < 0) discTxt = "ex-top1·중앙값은 민감도 진단용 — 실현 성적 대체값 아님.";
    var head = '<div class="card-head"><h2>🎯 실제 성적 · 민감도 진단</h2><span class="aside">' +
      esc(showing.date) + ' 신호 → 다음 거래일 종가</span></div>';
    if (!sens) {
      var msg = String((D.meta || {}).baseDate || "") === String(sel.date || "")
        ? "다음 거래일 종가가 나오면 계산돼요 — 지금은 평가 전이에요."
        : "이 기준일은 종목별 수익률 근거가 없어 민감도 진단을 계산하지 못했어요 — 미확인(—).";
      return '<div class="card" id="sensCard" data-sens="none">' + head +
        '<p class="tiny muted" style="margin:0 0 6px">' + esc(msg) + '</p>' +
        '<div class="note"><b>' + esc(discTxt) + '</b> 평균 하나만 보면 1종목이 만든 결과를 전략 성적으로 오해할 수 있어요.</div>' +
      '</div>';
    }
    var tA = sens.tracks.A || {}, tB = sens.tracks.B || {};
    function topTxt(t) {
      if (!t || !t.top) return "—";
      return esc(t.top.name) + ' <span class="num ' + signCls(t.top.ret) + '">' + pct(t.top.ret) + '</span>';
    }
    function entryTxt(t) {
      var e = (t && t.entry) || {};
      if (e.eligibleN === null || e.eligibleN === undefined) return '<span class="muted">미확인</span>';
      return esc(e.note || ("진입 가능 " + e.eligibleN));
    }
    function both(t, fn) {
      return '<td class="r num">' + fn(tA) + '</td><td class="r num">' + fn(tB) + '</td>';
    }
    var rows = [];
    function srow(label, a, b, raw) {
      rows.push('<tr><td>' + esc(label) + '</td><td class="r num' + (raw ? '' : '') + '">' + a + '</td><td class="r num">' + b + '</td></tr>');
    }
    srow("평균 (비용 전)", pct(tA.avg), pct(tB.avg));
    srow("중앙값 (median)", pct(tA.median), pct(tB.median));
    srow("최대 기여 1종목", topTxt(tA), topTxt(tB), true);
    srow("ex-top1 (그 1종목 제외 평균)", '<b>' + pct(tA.exTop1) + '</b>', '<b>' + pct(tB.exTop1) + '</b>');
    srow("비용 후 평균 (0.30% / 0.35%)", pct(tA.avgNet30) + ' / ' + pct(tA.avgNet35), pct(tB.avgNet30) + ' / ' + pct(tB.avgNet35));
    srow("진입 가능 N", entryTxt(tA), entryTxt(tB), true);
    srow("진입 규칙", esc(tA.entryRule || "—"), esc(tB.entryRule || "—"), true);
    var ca = sens.costAssumption || {};
    var costTxt = "비용 가정: 왕복 " + Number(ca.basePct != null ? ca.basePct : COST_PCT).toFixed(2) + "% / " +
      Number(ca.altPct != null ? ca.altPct : COST_PCT_ALT).toFixed(2) + "% 민감도" + (ca.note ? " · " + ca.note : "");
    function returnsLine(tk, t) {
      var rs = (t && Array.isArray(t.returns)) ? t.returns : [];
      if (!rs.length) return "";
      return '<div class="tiny muted" style="margin-top:4px;line-height:1.6"><b>Track ' + tk + ' 종목별</b> — ' +
        rs.map(function (x) { return esc(x.name) + ' <span class="num ' + signCls(x.ret) + '">' + pct(x.ret) + '</span>'; }).join(" · ") + '</div>';
    }
    var oneA = sensTrackOneLiner("A", tA), oneB = sensTrackOneLiner("B", tB);
    return '<div class="card" id="sensCard" data-sens="ok">' + head +
      (preNote ? '<p class="tiny" style="margin:0 0 6px;color:var(--t-warn)">' + esc(preNote) + '</p>' : '') +
      '<p class="tiny muted" style="margin:0 0 8px"><b>' + esc(sens.priceBasis || '') + '</b>' +
        ' · 신호 시각 ' + esc(kstWhenLabel(sens.signalAt) || "—") +
        ' · 평가 시각 ' + esc(kstWhenLabel(sens.evalAt) || "—") +
        (sens.scope ? ' · ' + esc(sens.scope) : '') + '</p>' +
      '<div class="note" id="sensReferenceNote" role="note" style="margin:0 0 8px"><b>참고치 기준</b> — 실전 누적 성적은 ' +
        esc((((sel || {}).review || {}).note) || "종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)") +
        '입니다. 원본 history 수치를 임의 변조하지 않고 표기·설명만 정합화했습니다.</div>' +
      (oneA || oneB ? '<div class="note" style="margin:0 0 8px"><b>한눈에</b><br>' +
        (oneA ? esc(oneA) + '<br>' : '') + (oneB ? esc(oneB) : '') +
        '<div class="tiny muted" style="margin-top:4px">※ ' + esc(discTxt) + '</div></div>' : '') +
      '<div class="tbl-wrap"><table class="min cmp sens-tbl"><thead><tr>' +
        '<th>지표</th><th class="r">Track A</th><th class="r">Track B</th>' +
      '</tr></thead><tbody>' + rows.join("") + '</tbody></table></div>' +
      '<p class="tiny muted" style="margin:6px 0 0">Track A — 비교 관찰군 · Track B — 관찰 트랙 (EXP-001 기각)</p>' +
      '<p class="tiny muted" style="margin:4px 0 0">' + esc(costTxt) + '</p>' +
      returnsLine("A", tA) + returnsLine("B", tB) +
      '<div class="note" style="margin-top:8px"><b>' + esc(discTxt) + '</b> ' +
        esc(sens.topBasisNote || "최대 기여 = 평균 대비 |기여|가 가장 큰 1종목(± 모두 포함)") + '.' +
        ' 평균 하나만 보면 1종목이 만든 결과를 전략 성적으로 오해할 수 있으므로 중앙값과 ex-top1을 같이 봅니다.</div>' +
      '<p class="tiny muted" style="margin:6px 0 0">' + esc(sens.source ? ('계산 근거: ' + sens.source) : '') + '</p>' +
    '</div>';
  }

  function renderHistory() {
    var box = $("#historyBox");
    if (!box) return;
    var list = histList();
    if (!list.length) {
      box.innerHTML =
        verifyBannerHtml() +
        '<div class="card">' +
          '<div class="card-head"><h2>📅 과거 추천 성적표</h2></div>' +
          '<div class="empty"><b>아직 누적된 추천 이력이 없습니다</b>' +
          '저녁 재분석이 새 기준일 TOP 5를 넣으면, 그 전날 추천이 자동으로 이 표에 쌓입니다.</div>' +
        '</div>';
      return;
    }

    var sel = histSelected();
    var histJudged = histEntryJudged(sel);
    var histEvalDate = histEntryEvalDate(sel);
    var histLatest = histLatestJudged(list);
    var histIsLatest = !!(histLatest && sel && String(histLatest.date) === String(sel.date));
    var histRange = isoMdWd(sel.date) + (histEvalDate ? " → " + isoMdWd(histEvalDate) : "");
    var selBasis = histBasis(sel);
    var selEpoch = histEpoch(sel);
    var histHeadTitle = histJudged
      ? ("📅 " + (histIsLatest ? "직전 추천" : "추천") + "(" + histRange + ") 성적")
      : ("📅 " + isoMdWd(sel.date) + " 추천 · 평가 전");
    var histRoleNote = histJudged
      ? ('지금 보는 건 <b>' + esc(isoMdWd(sel.date)) + ' 추천 → ' + esc(isoMdWd(histEvalDate) || "다음 거래일") +
         ' 성적</b>이에요. 지금 기준(<b>' + esc(baseDayLabel()) + '</b>) 추천 목록은 <b>종목</b> 탭에 있어요.')
      : ('<b>' + esc(isoMdWd(sel.date)) + ' 추천 성적은 아직 없어요</b> — 다음 거래일 종가가 나오면 매겨져요. ' +
         (histLatest ? ('직전 성적은 기준일을 <b>' + esc(isoMdWd(histLatest.date)) + '</b>로 골라 주세요.') : ''));
    var opts = list.map(function (e) {
      var s = histStats(e);
      var ej = histEntryJudged(e);
      return '<option value="' + esc(e.date) + '"' + (sel && sel.date === e.date ? " selected" : "") + '>' +
        esc(e.date) + " · " + esc(e.label || "") + " · A " + s.A.n + "건" +
        (s.B.n ? " / B " + s.B.n + "건" : "") + " · " + esc(ej ? (e.status || "완료") : "평가 전") +
        " · " + esc(histBasis(e).code === "minute_1530" ? "정규장 15:30" : "시간외 일봉(오염)") + '</option>';
    }).join("");

    var st = histStats(sel);
    var rows = [];
    ["A", "B"].forEach(function (tk) {
      if (!st[tk].n) {
        rows.push('<tr><td colspan="4" class="tiny muted">Track ' + tk + ' 추천 없음 — ' +
          (tk === "B" ? "Track B(관찰 트랙 · EXP-001 기각) 추천 없음" : "추천이 아직 없습니다.") + '</td></tr>');
        return;
      }
      st[tk].rows.forEach(function (r) {
        rows.push('<tr data-code="' + esc(r.p.code) + '" data-track="' + tk + '">' +
          '<td class="hcell"><b>' + esc(r.p.name) + '</b>' +
            '<div class="tiny muted"><span class="ptag ' + (tk === "B" ? "b" : "a") + '">' + tk + '</span>' + esc(r.p.code) + '</div>' +
            '<div class="tiny muted">목표 ' + nf(r.target) + ' · 손절 ' + nf(r.stop) + '</div></td>' +
          '<td class="r num">' + nf(r.base) + '</td>' +
          '<td class="r num">' + (r.cur ? nf(r.cur) : "—") +
            '<div class="tiny ' + signCls(r.ret) + ' nw">' + (r.ret === null ? "—" : pct(r.ret)) + '</div>' +
            (r.ret === null ? '' : '<div class="tiny muted nw">비용후 ' + pct(r.ret - COST_PCT) + '</div>') +
            '<div class="tiny muted nw">' + esc(r.qLabel || (r.q && r.q.date ? r.q.date : "")) + '</div></td>' +
          '<td class="c">' + histPill(r.verdict) + '</td>' +
        '</tr>');
      });
    });

    function newCum() { return { days: 0, n: 0, hit: 0, stop: 0, sum: 0, cnt: 0, pos: 0, neg: 0, pos35: 0, neg35: 0, retN: 0 }; }
    /* 2026-12-25: 오염 구간(시간외 포함 일봉)과 정규장(15:30 분봉) 구간을 합산하지 않는다 — 구간별 누적을 따로 낸다 */
    var cumGroups = { clean: { A: newCum(), B: newCum() }, dirty: { A: newCum(), B: newCum() } };
    list.forEach(function (e) {
      var s = histStats(e);
      if (!histEntryJudged(e)) return;   /* 평가 전 기준일은 누적에서 제외 */
      var gkey = histBasis(e).code === "minute_1530" ? "clean" : "dirty";
      ["A", "B"].forEach(function (tk) {
        var c = cumGroups[gkey][tk], x = s[tk];
        if (!x.n) return;
        c.days++;
        c.n += x.n; c.hit += x.hit; c.stop += x.stop;
        /* 평균은 확정 판정(review.avgRet) 기준 — 종목별 수익률 배열이 있는 날은 행 합과 같다 */
        if (x.avg !== null) { var nn = Number(x.cnt) || Number(x.n) || 0; c.sum += x.avg * nn; c.cnt += nn; }
        x.rows.forEach(function (r) {
          if (r.ret !== null) {
            c.retN++;
            var net = r.ret - COST_PCT, net35 = r.ret - COST_PCT_ALT;
            if (net > 0) c.pos += net; else c.neg += -net;
            if (net35 > 0) c.pos35 += net35; else c.neg35 += -net35;
          }
        });
      });
    });
    function avgOf(c) { return c.cnt ? pct(c.sum / c.cnt) : "—"; }
    function avgNetOf(c, alt) { return c.cnt ? pct(c.sum / c.cnt - (alt ? COST_PCT_ALT : COST_PCT)) : "—"; }
    /* PF는 종목별 수익률이 모든 추천 종목에 있을 때만 — 일부만으로 낸 PF를 전체 성적처럼 보이지 않게 한다 */
    function pfCum(c, alt) { if (!c.n || c.retN !== c.n) return "—"; var pp = alt ? c.pos35 : c.pos, nn = alt ? c.neg35 : c.neg; return nn > 0 ? (pp / nn).toFixed(2) : "—"; }
    function rateOf(c) { return c.n ? (c.hit / c.n * 100).toFixed(1) + "%" : "—"; }
    var pa = btRow("plan") || {}, pb = btRow("improved") || {};
    function val(v, fn) { return (v === null || v === undefined || isNaN(v)) ? "—" : fn(v); }
    function plainPct(v, d) { return val(v, function (x) { return Number(x).toFixed(d === undefined ? 1 : d) + "%"; }); }
    function pfTxt(v) { return val(v, function (x) { return Number(x).toFixed(2); }); }
    function nTxt(v) { return val(v, function (x) { return nf(x); }); }
    var MISS = "미집계(재개 후 누적)";
    var NOCOST = "비용 미반영(기준표시)";
    function srow(label, a, b, missA, missB) {
      return '<tr><td>' + esc(label) + '</td>' +
        '<td class="r num' + (missA ? ' miss' : '') + '">' + (missA ? esc(a) : a) + '</td>' +
        '<td class="r num' + (missB ? ' miss' : '') + '">' + (missB ? esc(b) : b) + '</td></tr>';
    }
    function grp(label) { return '<tr class="grp"><td colspan="3">' + esc(label) + '</td></tr>'; }
    var scoreRows = [];
    scoreRows.push(grp("2년 백테스트 · " + ((D.backtest || {}).windowLabel || "500거래일") + " · " + ((D.backtest || {}).universeLabel || "") + " · ⚠ 시간외 포함 일봉 기준(정규장 15:30 확정 종가 아님)"));
    scoreRows.push(srow("PF (수익지수)", pfTxt(pa.pf), pfTxt(pb.pf)));
    scoreRows.push(srow("승률", plainPct(pa.win), plainPct(pb.win)));
    scoreRows.push(srow("적중률 (+10% 도달)", plainPct(pa.hit), plainPct(pb.hit)));
    scoreRows.push(srow("손절률", plainPct(pa.stopRate), plainPct(pb.stopRate)));
    scoreRows.push(srow("기대값 (2년 백테스트 · 왕복 0.23% 차감 후 · 현행 가정 0.30%)", val(pa.ev, function (x) { return pct(x, 3); }), val(pb.ev, function (x) { return pct(x, 3); })));
    scoreRows.push(srow("2년 누적 수익률", val(pa.cum, function (x) { return pct(x, 1); }), val(pb.cum, function (x) { return pct(x, 1); })));
    scoreRows.push(srow("MDD (최대 낙폭)", val(pa.mdd, function (x) { return pct(x, 1); }), val(pb.mdd, function (x) { return pct(x, 1); })));
    var aux = (D.backtest || {}).aux || {};
    var aAux = aux.A || {}, bAux = aux.B || {};
    var missOr = function (v, fmt) { return (v === null || v === undefined) ? MISS : fmt(v); };
    scoreRows.push(srow("평균 손익비", missOr(aAux.payoff, function (x) { return Number(x).toFixed(2); }),
      missOr(bAux.payoff, function (x) { return Number(x).toFixed(2); }), aAux.payoff == null, bAux.payoff == null));
    scoreRows.push(srow("최대 연속 손실", missOr(aAux.maxConsecLoss, function (x) { return nf(x) + "거래"; }),
      missOr(bAux.maxConsecLoss, function (x) { return nf(x) + "거래"; }), aAux.maxConsecLoss == null, bAux.maxConsecLoss == null));
    scoreRows.push(srow("평균 보유일", missOr(aAux.avgHold, function (x) { return Number(x).toFixed(1) + "거래일"; }),
      missOr(bAux.avgHold, function (x) { return Number(x).toFixed(1) + "거래일"; }), aAux.avgHold == null, bAux.avgHold == null));
    scoreRows.push(srow("섹터 집중도", sectorConcText("A"), sectorConcText("B")));
    scoreRows.push(srow("거래비용 (2년 백테스트 기준 왕복 0.23% · 현행 가정 0.30%)", "반영(2년 백테스트)", "반영(2년 백테스트)"));
    scoreRows.push(srow("슬리피지", "미반영(기준표시)", "미반영(기준표시)", true, true));
    var wf = (D.backtest || {}).walkforward || null;
    var cstress = (D.backtest || {}).costStress || null;
    function wfChain(tk) {
      if (!wf || !Array.isArray(wf.windows) || !wf.windows.length) return MISS;
      return wf.windows.map(function (w) {
        var x = (w[tk] || {}).pf;
        return (x === null || x === undefined) ? "—" : Number(x).toFixed(2) + (w.latest ? "(최근)" : "");
      }).join(" · ");
    }
    function wfMajor(tk) {
      if (!wf || !Array.isArray(wf.windows) || !wf.windows.length) return MISS;
      var n = wf.windows.length, ok = 0;
      wf.windows.forEach(function (w) { if (Number((w[tk] || {}).pf) > 1) ok++; });
      return ok + "/" + n + " 구간 · " + (ok > n / 2 ? "과반 충족" : "과반 미달");
    }
    function wfLatest(tk) {
      if (!wf || !Array.isArray(wf.windows) || !wf.windows.length) return MISS;
      var last = wf.windows[wf.windows.length - 1][tk] || {};
      var ok = 0;
      wf.windows.forEach(function (w) { if (Number((w[tk] || {}).pf) > 1) ok++; });
      return "PF>1 " + ok + "/" + wf.windows.length + "구간 · 최근 " + Number(last.pf).toFixed(2);
    }
    function stressTxt(tk) {
      if (!cstress) return MISS;
      var rows = Array.isArray(cstress) ? cstress : (cstress.rows || []);
      if (!rows.length) return MISS;
      return rows.map(function (r) {
        var x = (r[tk] || {}).pf;
        return (x === null || x === undefined) ? "—" : Number(x).toFixed(2);
      }).join(" → ");
    }
    var hasWf = !!(wf && Array.isArray(wf.windows) && wf.windows.length);
    var hasSt = !!(cstress && ((Array.isArray(cstress) && cstress.length) || (cstress.rows && cstress.rows.length)));
    var csRows = Array.isArray(cstress) ? cstress : ((cstress && cstress.rows) || []);
    var csLabel = csRows.length ? csRows.map(function (r) { return Number(r.costPct).toFixed(2); }).join(" → ") + "%" : "0.23 → 0.345 → 0.46%";
    scoreRows.push(srow("비용 스트레스 PF (" + csLabel + ")", stressTxt("A"), stressTxt("B"), !hasSt, !hasSt));
    scoreRows.push(srow("워크포워드 구간별 PF (6개월×" + (hasWf ? wf.windows.length : 4) + "구간)", wfChain("A"), wfChain("B"), !hasWf, !hasWf));
    scoreRows.push(srow("워크포워드 PF>1 구간 (과반 여부)", wfMajor("A"), wfMajor("B"), !hasWf, !hasWf));
    scoreRows.push(srow("구간별 · 워크포워드 검증", wfLatest("A"), wfLatest("B"), !hasWf, !hasWf));
    scoreRows.push(srow("표본 거래 수 (2년)", nTxt(pa.n), nTxt(pb.n)));
    function cumBlock(title, cum) {
      scoreRows.push(grp(title));
      scoreRows.push(srow("평가 완료 기준일", cum.A.days + "일", cum.B.days + "일"));
      scoreRows.push(srow("추천 종목", cum.A.n + "건", cum.B.n + "건"));
      scoreRows.push(srow("목표 도달 (+10%)", cum.A.hit + "건", cum.B.hit + "건"));
      scoreRows.push(srow("손절 터치", cum.A.stop + "건", cum.B.stop + "건"));
      scoreRows.push(srow("적중률 (목표 도달)", rateOf(cum.A), rateOf(cum.B)));
      scoreRows.push(srow("평균 수익률 (비용 전)", avgOf(cum.A), avgOf(cum.B)));
      scoreRows.push(srow("평균 수익률 (왕복 0.30% 차감 후)", avgNetOf(cum.A), avgNetOf(cum.B)));
      scoreRows.push(srow("평균 수익률 (왕복 0.35% 민감도)", avgNetOf(cum.A, true), avgNetOf(cum.B, true)));
      scoreRows.push(srow("PF (왕복 0.30% 차감 후 · 종목별 수익률이 있는 날만)", pfCum(cum.A), pfCum(cum.B)));
      scoreRows.push(srow("PF (왕복 0.35% 민감도 · 종목별 수익률이 있는 날만)", pfCum(cum.A, true), pfCum(cum.B, true)));
    }
    cumBlock("실전 누적 · 정규장 15:30 분봉 기준 (2026-12-23~ · 종가→종가 참고치 (익일 시가 진입·갭 손절 미반영) · 비용 전/후 병기)", cumGroups.clean);
    cumBlock("실전 누적 · 시간외 포함 일봉 기준(오염 구간 · 2026-11-30~12-22 · 구 규칙 11/30~12/7 포함 · 종가→종가 참고치 (익일 시가 진입·갭 손절 미반영) · 참고용 — 위 정규장 성적과 합산 금지)", cumGroups.dirty);

    var kA = st.A, kB = st.B;
    /* 2026-12-26 스윙방 #150 ①: 독립 거래일 수 · 거래 건수 · 최대 동시보유(미제공 시 확인 불가) · 평균 노출 일치 비교 라벨 */
    var basisClean = { dates: {}, n: 0 }, basisDirty = { dates: {}, n: 0 };
    list.forEach(function (e) {
      if (!histEntryJudged(e)) return;
      var bk = histBasis(e).code === "minute_1530" ? basisClean : basisDirty;
      var evd = histEntryEvalDate(e) || String(e.date || "");
      if (evd) bk.dates[evd] = 1;
      ["A", "B"].forEach(function (tk) {
        bk.n += ((e.tracks && e.tracks[tk] && e.tracks[tk].picks) || []).length;
      });
    });
    var cleanDaysN = Object.keys(basisClean.dates).length;
    var dirtyDaysN = Object.keys(basisDirty.dates).length;
    var cleanDatesStr = Object.keys(basisClean.dates).sort().join(", ") || "—";
    var btA = btRow("plan") || {}, btB = btRow("improved") || {};
    var maxHoldTxt = "확인 불가";
    var sampleBasisHtml =
      '<div class="sample-basis" id="sampleBasisBox">' +
        '<div class="sec-title" style="margin-top:4px">표본 크기 · 독립 거래일 수 · 최대 동시보유</div>' +
        '<div class="tbl-wrap"><table class="min cmp sample-basis-tbl" id="sampleBasisTable">' +
          '<thead><tr><th>표본 구분</th><th class="r">독립 거래일 수</th><th class="r">거래 건수</th><th class="r">최대 동시보유</th></tr></thead><tbody>' +
          '<tr><td>실전 누적 · 정규장 15:30 (평가일 ' + esc(cleanDatesStr) + ')</td><td class="r num"><b>' + esc(String(cleanDaysN)) + '일</b></td><td class="r num">' + esc(String(basisClean.n)) + '건</td><td class="r num">' + esc(maxHoldTxt) + '</td></tr>' +
          '<tr><td>실전 누적 · 시간외 포함 일봉 (오염 구간)</td><td class="r num">' + esc(String(dirtyDaysN)) + '일</td><td class="r num">' + esc(String(basisDirty.n)) + '건</td><td class="r num">' + esc(maxHoldTxt) + '</td></tr>' +
          '<tr><td>2년 백테스트 (' + esc((D.backtest || {}).windowLabel || "500거래일") + ' 창)</td><td class="r num">확인 불가</td><td class="r num">A ' + esc(nTxt(btA.n)) + '건 · B ' + esc(nTxt(btB.n)) + '건</td><td class="r num">' + esc(maxHoldTxt) + '</td></tr>' +
        '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:6px 0 0" id="sampleBasisNote"><b>독립 거래일 수</b>는 거래 건수와 별개로 평가한 기준일(평가일) 수입니다 — 같은 날 10종목이면 독립 거래일은 1일입니다. <b>최대 동시보유</b>는 실측 보유 원장이 없어 <b>확인 불가</b>(규칙 상한 4종목)로 둡니다 — 미제공 수치를 지어내지 않습니다.</p>' +
        '<p class="tiny" style="margin:6px 0 0" id="exposureMatchLabel"><b>평균 노출 일치 비교</b> — EXP-008 변동성 타게팅(A1)은 같은 평균 노출의 고정 비중 대조군과 비교해 MDD·샤프·ES95·회복기간·최근구간 전부 열위로 기각(미채택) · 실전 누적의 동일기간 평균 노출 일치 벤치마크 수치는 <b>확인 불가(미측정)</b>.</p>' +
      '</div>';
    var kpiHtml =
      '<div class="kpi"><div class="k">Track A ' + roleBadge("A", true) + ' 적중률</div><div class="v num ok">' + (histJudged ? rateOf(kA) : "—") + '</div>' +
        '<div class="s">' + (histJudged ? (kA.hit + '/' + kA.n + ' 목표 도달') : '아직 평가 전') + '</div></div>' +
      '<div class="kpi"><div class="k">Track A ' + roleBadge("A", true) + ' 평균</div><div class="v num ' + signCls(kA.avg) + '">' +
        (kA.avg === null ? "—" : pct(kA.avg)) + '</div><div class="s">' + (histJudged ? ('현재가 기준 · 비용후 ' + (kA.avgNet === null ? "—" : pct(kA.avgNet)) + ' (0.30%)') : '다음 거래일 종가로 매겨요') + '</div></div>' +
      '<div class="kpi"><div class="k">Track B ' + roleBadge("B", true) + ' 적중률</div><div class="v num ok">' + (histJudged ? rateOf(kB) : "—") + '</div>' +
        '<div class="s">' + (histJudged ? (kB.n ? kB.hit + '/' + kB.n + ' 목표 도달' : '추천 없음') : '아직 평가 전') + '</div></div>' +
      '<div class="kpi"><div class="k">Track B ' + roleBadge("B", true) + ' 평균</div><div class="v num ' + signCls(kB.avg) + '">' +
        (kB.avg === null ? "—" : pct(kB.avg)) + '</div><div class="s">' + (histJudged ? ('현재가 기준 · 비용후 ' + (kB.avgNet === null ? "—" : pct(kB.avgNet)) + ' (0.30%)') : '다음 거래일 종가로 매겨요') + '</div></div>';

    box.innerHTML =
      verifyBannerHtml() +
      '<div class="card">' +
        '<div class="card-head"><h2 id="histTitle">' + esc(histHeadTitle) + '</h2><span class="aside">누적 ' + list.length + '개 기준일</span></div>' +
        '<div class="hist-tools">' +
          '<select id="histDate" aria-label="기준일 선택">' + opts + '</select>' +
          '<span class="pill sm acc">' + esc(histJudged ? (sel.status || "진행중") : "평가 전") + '</span>' +
        '</div>' +
        '<p class="hist-role" id="histRole">' + histRoleNote + '</p>' +
        '<div class="note" id="histReferenceNote" role="note" style="margin:0 0 8px"><b>참고치 기준</b> — 실전 누적 성적은 ' +
          esc((((sel || {}).review || {}).note) || "종가→종가 참고치 (익일 시가 진입·갭 손절 미반영)") +
          '입니다. 원본 history 수치를 임의 변조하지 않고 표기·설명만 정합화했습니다.</div>' +
        '<div class="hist-basis" id="histBasisBar">' +
          '<span class="pill sm ' + selBasis.cls + '" id="histBasisPill">기준: ' + esc(selBasis.short) + '</span> ' +
          '<span class="pill sm" id="histEpochPill">' + esc(selEpoch.short) + '</span>' +
          (selBasis.code === "minute_1530"
            ? '<span class="tiny muted" style="margin-left:4px">정규장 15:30 분봉 확정 종가로 계산</span>'
            : '<div class="tiny" style="margin:4px 0 0;color:var(--warn)" id="histBasisWarn"><b>⚠ 오염 구간</b> — 이 기준일의 기준가·평가는 시간외 단일가가 섞인 네이버 일봉 기준이에요(정규장 15:30 확정 종가 아님). 정규장 기준 성적과 합산하면 안 돼요.</div>') +
        '</div>' +
        '<div class="kpis">' + kpiHtml + '</div>' +
        '<div class="sec-title" id="histSecTitle">' + esc(isoMdWd(sel.date) + " 추천 종목" + (histJudged ? (histEvalDate ? " → " + isoMdWd(histEvalDate) + (selBasis.code === "minute_1530" ? " 확정종가 기준 성적" : " 시간외 포함 일봉 기준 성적") : " 성적") : " · 아직 평가 전 (성적 아님)")) + '</div>' +
        '<div class="tbl-wrap"><table class="min hist-tbl"><thead><tr>' +
          '<th>종목 · 목표/손절</th><th class="r">기준가</th><th class="r">현재가 · 수익률</th><th class="c">판정</th>' +
        '</tr></thead><tbody>' + rows.join("") + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">판정은 현재가를 목표가·손절가와 비교한 잠정치입니다. 저녁 재분석이 확정 판정(review)을 넣으면 그 값이 우선합니다.</p>' +
      '</div>' +
      sensitivityCardHtml(sel, list) +
      '<div class="card scorecard" id="scorecardCard">' +
        '<div class="card-head"><h2>📊 Track A vs Track B 통일 성적표</h2><span class="aside">같은 체결 가정 · 2년 검증 + 실전 누적</span></div>' +
        '<p class="tiny muted" style="margin:0 0 8px">두 트랙을 <b>같은 체결 가정</b>(익일 시가 진입 · 동시 목표/손절 터치 시 손절 우선)으로 나란히 비교합니다. <b style="color:var(--warn)">⚠ 2년 백테스트·워크포워드·1년 승률은 네이버 일봉(시간외 단일가 포함) 기준 — 정규장 15:30 확정 종가가 아닙니다.</b> 2년 백테스트는 기존 기준 <b>왕복 0.23%</b> 차감값이며, 2026-12-22 개선판의 기본 가정은 <b>왕복 0.30%</b>(세금 0.20% + 비대면 HTS 수수료 0.015%×2 + 슬리피지 0.07%p)이고 <b>0.35% 민감도</b>를 병기합니다. 워크포워드(6개월×4구간 · 파라미터 고정)와 비용 스트레스(0.23 → 0.30 → 0.345 → 0.35 → 0.46%)는 2년 원본 데이터(1,166종목)로 실측한 값입니다. 실제 계산이 불가능하거나 아직 데이터가 없는 항목은 허수 없이 <b>미집계(재개 후 누적)</b>·<b>비용 미반영(기준표시)</b>로 둡니다. 실전 누적은 <b>정규장 15:30 분봉 기준(12/23~)</b>과 <b>시간외 포함 일봉 기준(11/30~12/22 · 오염 구간)</b>을 나눠 표시하며 합산하지 않습니다.</p>' +
        sampleBasisHtml +
        '<div class="tbl-wrap"><table class="min cmp score-tbl"><thead><tr>' +
          '<th>지표</th><th class="r">Track A ' + roleBadge("A", true) + '</th><th class="r">Track B ' + roleBadge("B", true) + '</th>' +
        '</tr></thead><tbody>' + scoreRows.join("") + '</tbody></table></div>' +
        '<div class="note" style="margin-top:8px"><b>Track A 4축 점수는 보조 참고 기록</b> — Track B 후보를 고르는 필터가 아닙니다. 2년 검증에서 4축 합산 점수는 무작위와 사실상 같았습니다(28개 지표 중 27위).</div>' +
        '<p class="tiny muted" style="margin:6px 0 0">2년 백테스트는 ' + esc((D.backtest || {}).costLabel || "") + '. 실전 누적은 평가 완료 기준일의 확정 판정(review.avgRet) 평균을 비용 전으로 두고, <b>왕복 0.30% 차감 후</b> 평균 수익률·PF(0.35% 민감도 포함)를 함께 표기합니다 — ' + esc(COST_NOTE) + '. PF는 종목별 수익률 근거가 모든 추천 종목에 있는 날만 계산합니다(없으면 —).</p>' +
      '</div>' +
      portfolioSimCardHtml();
  }

  /* ------------------------------------------------------------------ *
   * 9c. 렌더 — 포트폴리오 규칙 재실험 v2 (성적표 탭) — data.backtest.portfolioSim
   * ------------------------------------------------------------------ */
  function portfolioSimCardHtml() {
    var ps = (D.backtest || {}).portfolioSim;
    if (!ps || !ps.grid2x2) return "";
    var order = ["noreset_full", "reset_full", "noreset_half", "reset_half"];
    var winLbl = { full2y: "2년 전체", recent6m: "최근 6개월" };
    function cellM(c, w) { return (c && c[w]) || {}; }
    function pf3(v) { return (v === null || v === undefined) ? "—" : Number(v).toFixed(3); }
    var gridRows = [];
    order.forEach(function (key) {
      var c = ps.grid2x2[key];
      if (!c) return;
      ["full2y", "recent6m"].forEach(function (w) {
        var m = cellM(c, w);
        gridRows.push('<tr>' +
          '<td><b>' + esc(String(key).replace(/_/g, " ")) + '</b> <span class="tiny muted">리셋 ' + (c.resetOperationalPeak ? "O" : "X") + ' · 절반 ' + (c.stagedHalf ? "O" : "X") + '</span></td>' +
          '<td class="tiny nw">' + esc(winLbl[w]) + '</td>' +
          '<td class="r num ' + signCls(m.totalReturnPct) + '">' + pct(m.totalReturnPct, 2) + '</td>' +
          '<td class="r num down">' + pct(m.mddPct, 2) + '</td>' +
          '<td class="r num">' + pf3(m.pf) + '</td>' +
          '<td class="r num">' + nf(m.nTrades) + '</td>' +
          '<td class="r num">' + esc(m.stage1Triggers) + '/' + esc(m.stage2Triggers) + '</td>' +
          '<td class="r num">' + nf(m.totalHaltedDays) + '일</td>' +
          '<td class="r num hide-xs">' + nf(m.maxRecoveryDays) + '일</td>' +
        '</tr>');
      });
    });
    var cons = ps.grid2x2[ps.consensus || "reset_full"] || {};
    var c2 = cellM(cons, "full2y"), c6 = cellM(cons, "recent6m");

    var sens = Array.isArray(ps.sensitivity) ? ps.sensitivity : [];
    function mm(arr, key) {
      var v = arr.map(function (x) { return Number(x[key]); }).filter(function (x) { return isFinite(x); });
      return v.length ? [Math.min.apply(null, v), Math.max.apply(null, v)] : null;
    }
    var s2 = sens.map(function (r) { return r.full2y || {}; }), s6 = sens.map(function (r) { return r.recent6m || {}; });
    var sensTxt = "";
    if (sens.length) {
      var r2 = mm(s2, "totalReturnPct"), d2 = mm(s2, "mddPct"), p2 = mm(s2, "pf");
      var r6 = mm(s6, "totalReturnPct"), d6 = mm(s6, "mddPct"), p6 = mm(s6, "pf");
      var pfGt1 = s2.filter(function (x) { return Number(x.pf) > 1; }).length;
      sensTxt = '<div class="note" style="margin:8px 0"><b>민감도 요약(' + sens.length + '개 조합 = 1단계 임계값 ' + (ps.sensitivityAxes && ps.sensitivityAxes.ddStage1Pct || []).join("/") + '% × 재개 대기 ' + (ps.sensitivityAxes && ps.sensitivityAxes.cooldownDays || []).join("/") + '일)</b> — 2년 누적 ' +
        pct(r2[0], 2) + '~' + pct(r2[1], 2) + ' · MDD ' + pct(d2[0], 2) + '~' + pct(d2[1], 2) + ' · PF ' + pf3(p2[0]) + '~' + pf3(p2[1]) + ' (' + pfGt1 + '/' + sens.length + ' 조합 PF>1) / 최근 6개월 ' +
        pct(r6[0], 2) + '~' + pct(r6[1], 2) + ' · MDD ' + pct(d6[0], 2) + ' · PF ' + pf3(p6[0]) + '.</div>';
    }
    var sensRows = sens.map(function (r) {
      var a = r.full2y || {}, b = r.recent6m || {};
      return '<tr><td class="c num">' + esc(r.ddStage1Pct) + '%</td><td class="c num">' + esc(r.cooldownDays) + '일</td>' +
        '<td class="r num ' + signCls(a.totalReturnPct) + '">' + pct(a.totalReturnPct, 2) + '</td>' +
        '<td class="r num down">' + pct(a.mddPct, 2) + '</td>' +
        '<td class="r num">' + pf3(a.pf) + '</td>' +
        '<td class="r num">' + esc(a.stage1Triggers) + '/' + esc(a.stage2Triggers) + '</td>' +
        '<td class="r num ' + signCls(b.totalReturnPct) + '">' + pct(b.totalReturnPct, 2) + '</td>' +
        '<td class="r num down">' + pct(b.mddPct, 2) + '</td>' +
        '<td class="r num">' + pf3(b.pf) + '</td></tr>';
    }).join("");

    var ts = ps.tieBreakStats || {};
    var t2 = ts.full2y || {}, t6 = ts.recent6m || {};
    var tbc = ps.tieBreakComparison || {};
    var tieRows = "";
    if (tbc.newKey && tbc.oldKey) {
      tieRows = '<div class="tbl-wrap"><table class="min"><thead><tr><th>정렬키</th><th>창</th><th class="r">누적</th><th class="r">MDD</th><th class="r">PF</th><th class="r">거래</th></tr></thead><tbody>' +
        [["newKey", "새 키: 점수↓ → 거래대금↓ → 코드↑"], ["oldKey", "기존: 점수↓ → 인덱스 큰 순"]].map(function (kv) {
          var k = kv[0];
          return ["full2y", "recent6m"].map(function (w, wi) {
            var m = (tbc[k] && tbc[k][w]) || {};
            return '<tr>' + (wi === 0 ? '<td rowspan="2"><b>' + esc(kv[1]) + '</b></td>' : '') +
              '<td class="tiny nw">' + esc(winLbl[w]) + '</td>' +
              '<td class="r num ' + signCls(m.totalReturnPct) + '">' + pct(m.totalReturnPct, 2) + '</td>' +
              '<td class="r num down">' + pct(m.mddPct, 2) + '</td>' +
              '<td class="r num">' + pf3(m.pf) + '</td>' +
              '<td class="r num">' + nf(m.nTrades) + '</td></tr>';
          }).join("");
        }).join("") + '</tbody></table></div>';
    }
    var limits = (ps.limits || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join("");
    return '<div class="card" id="portfolioSimCard">' +
      '<div class="card-head"><h2>🧪 포트폴리오 규칙 재실험 v2</h2><span class="aside">' + esc(ps.source || "") + '</span></div>' +
      '<p class="tiny muted" style="margin:0 0 8px">' + esc(ps.method || "") + '</p>' +
      '<div class="note" style="margin-bottom:8px"><b>본안(리셋 O · 20% 고정 시작 — 실전 PF&lt;0.90 시 10% 전환)</b> — 2년 ' + pct(c2.totalReturnPct, 2) + ' · MDD ' + pct(c2.mddPct, 2) + ' · PF ' + pf3(c2.pf) + ' · ' + nf(c2.nTrades) + '건 · 중단 ' + esc(c2.stage1Triggers) + '/' + esc(c2.stage2Triggers) + ' (' + nf(c2.totalHaltedDays) + '일) / 최근 6개월 ' + pct(c6.totalReturnPct, 2) + ' · MDD ' + pct(c6.mddPct, 2) + ' · PF ' + pf3(c6.pf) + '.</div>' +
      '<div class="tbl-wrap"><table class="min"><thead><tr><th>2×2 칸</th><th>창</th><th class="r">누적</th><th class="r">MDD</th><th class="r">PF</th><th class="r">거래</th><th class="r">중단 1/2</th><th class="r">중단일</th><th class="r hide-xs">회복</th></tr></thead><tbody>' + gridRows.join("") + '</tbody></table></div>' +
      '<p class="tiny muted" style="margin:6px 0 0">리셋 O/X = 1단계 재개 시 운영 고점 리셋 여부 · 절반 비중 O/X = 히스테리시스 10↔20% 적용 여부. <b>본안 = 리셋 O · 20% 고정 시작</b>(실전 PF &lt; 0.90 &amp; 종료 20건 이상 시 10% 축소 → PF ≥ 1.10 시 20% 복귀)이며, 2×2 실측 +71.47% / MDD -10.55%는 리셋 O · 20% 고정 칸(reset full) 기준입니다. 전역 고점(-18%)은 네 칸 모두 리셋 없이 적용합니다. PF는 완료 거래당 균등 PF.</p>' +
      sensTxt +
      '<div class="tbl-wrap"><table class="min"><thead><tr><th class="c">1단계</th><th class="c">재개</th><th class="r">2년 누적</th><th class="r">2년 MDD</th><th class="r">2년 PF</th><th class="r">2년 중단</th><th class="r">6M 누적</th><th class="r">6M MDD</th><th class="r">6M PF</th></tr></thead><tbody>' + sensRows + '</tbody></table></div>' +
      '<div class="sec-title" style="margin-top:10px">동점 보조 정렬 고정 효과</div>' +
      '<p class="tiny muted" style="margin:0 0 6px">2년: 신호일 ' + esc(t2.signalDays) + '일 · 후보 2개+ ' + esc(t2.daysWith2PlusCandidates) + '일 · 점수 동률 ' + esc(t2.daysWithScoreTie) + '일 · 보유 경계(4·5위) 점수 동률 ' + esc(t2.cutoffScoreTies) + '일 → 거래대금이 가름 ' + esc(t2.cutoffByTurnover) + '일 · 코드가 가름 ' + esc(t2.cutoffByCode) + '일 (결측 점수 ' + esc(t2.candidateNanScore) + ' · 결측 거래대금 ' + esc(t2.candidateNanTv) + '). 최근 6개월: 경계 동률 ' + esc(t6.cutoffScoreTies) + '일.</p>' +
      tieRows +
      (limits ? '<div class="card-head" style="margin-top:10px"><h2 style="font-size:13px">실험 한계</h2></div><ul class="small" style="margin:0;padding-left:16px;color:var(--txt-2);line-height:1.6">' + limits + '</ul>' : '') +
      '</div>';
  }

  function bindHistory() {
    var box = $("#historyBox");
    if (!box || box.getAttribute("data-bound") === "1") return;
    box.setAttribute("data-bound", "1");
    box.addEventListener("change", function (ev) {
      var s = ev.target.closest ? ev.target.closest("#histDate") : null;
      if (!s) return;
      try { localStorage.setItem(HIST_KEY, s.value); } catch (e) {}
      renderHistory();
    });
  }

  /* ------------------------------------------------------------------ *
   * 10. 차트 (SVG · 컨테이너 폭에 맞춰 그림)
   * ------------------------------------------------------------------ */
  function fmtVol(v) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return v >= 10000 ? (v / 10000).toFixed(1) + "만주" : nf(v) + "주";
  }

  function pickByCode(trackId, code) {
    var list = ((D.tracks || {})[trackId] || {}).picks || [];
    for (var i = 0; i < list.length; i++) if (list[i].code === code) return list[i];
    return null;
  }

  function drawPickChart(box) {
    if (!box) return;
    var trackId = box.getAttribute("data-track");
    var p = pickByCode(trackId, box.getAttribute("data-code"));
    if (!p) {
      box.innerHTML = '<div class="chart-empty tiny muted">종목을 찾지 못했습니다.</div>';
      return;
    }
    var rows = (p.chart || []).slice(-60);
    if (rows.length < 5) {
      box.setAttribute("data-drawn", "empty");
      box.innerHTML = '<div class="chart-empty tiny muted">일봉 데이터가 아직 없습니다. 다음 자동 갱신 때 최근 60거래일이 함께 들어갑니다.</div>';
      return;
    }
    var isB = trackId === "B";
    var stopVal = isB ? (p.stop7 || p.stop) : p.stop;
    var target = p.target, close = p.close;
    var W = Math.max(280, Math.round(box.clientWidth || (box.parentNode && box.parentNode.clientWidth) || 320));
    var PR = 46, L = 2, PT = 12, PH = Math.max(150, Math.min(220, Math.round(W * 0.48)));
    var GAPY = 14, VH = 52, XH = 16;
    var H = PT + PH + GAPY + VH + XH;
    var innerW = W - PR - L, n = rows.length, band = innerW / n;

    var lo = Infinity, hi = -Infinity;
    rows.forEach(function (r) {
      if (r[3] < lo) lo = r[3];
      if (r[2] > hi) hi = r[2];
    });
    var ymin = Math.min(lo, stopVal || lo) * 0.985;
    var ymax = Math.max(hi, target || hi) * 1.012;
    if (ymax <= ymin) ymax = ymin + 1;

    function Y(v) { return PT + PH - (v - ymin) / (ymax - ymin) * PH; }
    function X(i) { return L + band * (i + 0.5); }
    var maxV = 1;
    rows.forEach(function (r) { if (r[5] > maxV) maxV = r[5]; });
    var vy0 = PT + PH + GAPY;

    var s = [];
    s.push('<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="' +
      esc(p.name) + ' 최근 ' + n + '거래일 일봉 차트">');

    // 가로 그리드
    [0, 1 / 3, 2 / 3, 1].forEach(function (f) {
      var y = PT + PH * f;
      s.push('<line class="ch-grid" x1="' + L + '" y1="' + y.toFixed(1) + '" x2="' + (W - PR) + '" y2="' + y.toFixed(1) + '"/>');
    });
    s.push('<text class="ch-axis" x="' + (W - PR + 4) + '" y="' + (PT + 3) + '">' + nf(ymax) + '</text>');
    s.push('<text class="ch-axis" x="' + (W - PR + 4) + '" y="' + (PT + PH) + '">' + nf(ymin) + '</text>');
    s.push('<line class="ch-grid" x1="' + L + '" y1="' + (vy0 - 5) + '" x2="' + (W - PR) + '" y2="' + (vy0 - 5) + '"/>');
    s.push('<text class="ch-axis dim" x="' + (L + 1) + '" y="' + (vy0 + 10) + '">거래량</text>');

    // 거래량 막대
    rows.forEach(function (r, i) {
      var h = Math.max(1, (r[5] / maxV) * (VH - 4));
      var up = r[4] >= r[1];
      s.push('<rect class="ch-vol ' + (up ? "up" : "dn") + '" x="' + (X(i) - band * 0.32).toFixed(1) +
        '" y="' + (vy0 + VH - h).toFixed(1) + '" width="' + Math.max(1.2, band * 0.64).toFixed(1) +
        '" height="' + h.toFixed(1) + '"/>');
    });

    // 20일선
    var pts = [];
    for (var i = 19; i < n; i++) {
      var sum = 0;
      for (var k = i - 19; k <= i; k++) sum += rows[k][4];
      pts.push(X(i).toFixed(1) + "," + Y(sum / 20).toFixed(1));
    }
    if (pts.length > 1) s.push('<polyline class="ch-ma" points="' + pts.join(" ") + '"/>');

    // 캔들
    rows.forEach(function (r, i) {
      var up = r[4] >= r[1], cls = up ? "up" : "dn";
      var x = X(i), w = Math.max(1.4, band * 0.62);
      var top = Math.min(Y(r[1]), Y(r[4])), bot = Math.max(Y(r[1]), Y(r[4]));
      s.push('<line class="ch-wick ' + cls + '" x1="' + x.toFixed(1) + '" y1="' + Y(r[2]).toFixed(1) +
        '" x2="' + x.toFixed(1) + '" y2="' + Y(r[3]).toFixed(1) + '"/>');
      s.push('<rect class="ch-body ' + cls + '" x="' + (x - w / 2).toFixed(1) + '" y="' + top.toFixed(1) +
        '" width="' + w.toFixed(1) + '" height="' + Math.max(1, bot - top).toFixed(1) + '"/>');
    });

    // 기준선: 목표 · 현재 · 손절
    function refTag(v, lineCls, txtCls, text, below) {
      var y = Y(v);
      s.push('<line class="' + lineCls + '" x1="' + L + '" y1="' + y.toFixed(1) + '" x2="' + (W - PR) + '" y2="' + y.toFixed(1) + '"/>');
      var tw = text.length * 6.1 + 10;
      var tx = W - PR - tw - 2;
      var ty = below ? y + 9 : y - 9;
      if (ty < 8) ty = y + 9;
      if (ty > PT + PH + GAPY - 4) ty = y - 9;
      s.push('<rect class="ch-tag-bg" x="' + tx.toFixed(1) + '" y="' + (ty - 6.5).toFixed(1) + '" width="' + tw.toFixed(1) + '" height="13" rx="3"/>');
      s.push('<text class="ch-tag-txt ' + txtCls + '" x="' + (tx + 5).toFixed(1) + '" y="' + (ty + 3.3).toFixed(1) + '">' + esc(text) + '</text>');
    }
    if (target) refTag(target, "ch-target", "ok", "목표 " + nf(target) + " (+" + (p.target ? "10" : "") + "%)", false);
    var tp1 = p.firstTakeProfit && p.firstTakeProfit.price;
    if (tp1 && (!target || Math.abs(tp1 - target) > target * 0.012) && (!close || Math.abs(tp1 - close) > close * 0.012))
      refTag(tp1, "ch-tp1", "gold", "1차 +5% " + nf(tp1), false);
    if (stopVal) refTag(stopVal, "ch-stop", "up", "손절 " + nf(stopVal) + " (" + (isB ? "-7%" : "-5%") + ")", true);
    if (close) refTag(close, "ch-close", "acc", "현재 " + nf(close), false);

    // 날짜 축
    [0, Math.floor((n - 1) / 2), n - 1].forEach(function (idx) {
      var anchor = idx === 0 ? "start" : (idx === n - 1 ? "end" : "middle");
      var x = idx === 0 ? L : (idx === n - 1 ? W - PR : X(idx));
      s.push('<text class="ch-axis" text-anchor="' + anchor + '" x="' + x.toFixed(1) + '" y="' + (H - 3) + '">' +
        esc(String(rows[idx][0]).slice(5).replace("-", "/")) + '</text>');
    });

    s.push('<line class="ch-xh" x1="0" y1="' + PT + '" x2="0" y2="' + (vy0 + VH) + '" style="display:none"/>');
    s.push('<rect class="ch-hit" x="' + L + '" y="' + PT + '" width="' + innerW.toFixed(1) + '" height="' + (PH + GAPY + VH) + '" fill="transparent"/>');
    s.push('</svg>');

    box.innerHTML = s.join("") + '<div class="ch-tip" hidden></div>';
    box.setAttribute("data-drawn", "1");

    var svg = $("svg", box), xh = $(".ch-xh", box), tip = $(".ch-tip", box);
    if (!svg || !xh || !tip) return;
    function showAt(ev) {
      var r = svg.getBoundingClientRect();
      var px = (ev.clientX - r.left) * (W / (r.width || W));
      var idx = Math.floor((px - L) / band);
      if (idx < 0) idx = 0;
      if (idx > n - 1) idx = n - 1;
      var row = rows[idx];
      xh.setAttribute("x1", X(idx).toFixed(1));
      xh.setAttribute("x2", X(idx).toFixed(1));
      xh.style.display = "";
      tip.innerHTML = '<b>' + esc(row[0]) + '</b>' +
        '<span>시 ' + nf(row[1]) + ' · 고 ' + nf(row[2]) + '</span>' +
        '<span>저 ' + nf(row[3]) + ' · 종 <b class="' + signCls(row[4] - row[1]) + '">' + nf(row[4]) + '</b></span>' +
        '<span>거래량 ' + fmtVol(row[5]) + '</span>';
      tip.hidden = false;
      var bw = box.clientWidth || W;
      var tw = Math.min(196, bw - 12);
      tip.style.width = tw + "px";
      var leftPx = X(idx) * ((r.width || W) / W) - tw / 2;
      tip.style.left = Math.max(4, Math.min(bw - tw - 4, leftPx)) + "px";
      tip.style.top = "6px";
    }
    svg.addEventListener("pointermove", showAt);
    svg.addEventListener("pointerdown", showAt);
    svg.addEventListener("pointerleave", function (ev) {
      if (ev && ev.pointerType && ev.pointerType !== "mouse") return;
      xh.style.display = "none";
      tip.hidden = true;
    });
    svg.addEventListener("click", function () { /* 모바일 탭은 툴팁만 */ });
  }

  function drawOpenCharts() {
    $$(".pick.open .chartbox").forEach(function (box) {
      if (box.getAttribute("data-drawn") === "1") drawPickChart(box);
    });
  }

  /* ------------------------------------------------------------------ *
   * 10-2. 차트 (백테스트 · 컨테이너 폭에 맞춰 그림)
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
   * 12. 오늘 / 종목 / 내 보유 / 자세히 — 하단 4탭 + A안 3차 마감 (2026-12-22)
   *   · 오늘: 결론 카드 1장 + 필수 고지 2줄 + 리스트 4줄(가격 날짜 · 검사 결과 · 다음 확인 · 검사한 종목)
   *   · 종목: 검사한 종목 — 순번 없이 가나다순, 펼치면 쉬운 이유 1줄 + 기준일
   *   · 자세히: 같은 껍데기 메뉴 5줄 허브 → 상세(← 자세히 고정 · 뒤로가기 · 스크롤 복원)
   *   · 상태: data.js summary(schemaVersion·dataVersion·asOf·expiresAt) 기준 3분리
   *           확인 완료 / 만료(다음 확인 시각 경과) / 미확인(버전 불일치 · 결측)
   * ------------------------------------------------------------------ */
  var VIEWS = ["today", "stocks", "holdings", "more"];
  var SUMMARY_SCHEMA_EXPECTED = 2;     /* data.js summary.schemaVersion 기대값 — 다르면 '미확인' */
  var MORE_PANELS = ["history", "records", "research", "criteria", "status", "compare"];
  var MORE_TITLES = { history: "성적표", records: "지난 검사 기록", research: "연구 현황 · SHADOW-001 v3", criteria: "검사 기준",
                      status: "데이터 상태", compare: "Track A·B 상세 카드" };
  var VIEW_SCROLL = {};                /* 주 탭별 마지막 스크롤 위치 */
  var MORE_STATE = { open: null, pushed: false, hubScroll: 0, lastMenu: null };
  var STATE_TICK = null;

  function fontMode() {
    try { return localStorage.getItem(FONT_KEY) === "large" ? "large" : "normal"; } catch (e) { return "normal"; }
  }
  function applyFontMode(mode) {
    var large = mode === "large";
    if (large) document.documentElement.setAttribute("data-font", "large");
    else document.documentElement.removeAttribute("data-font");
    var bn = $("#fontNormal"), bl = $("#fontLarge");
    if (bn) bn.setAttribute("aria-pressed", large ? "false" : "true");
    if (bl) bl.setAttribute("aria-pressed", large ? "true" : "false");
    setDetailBarOffset();
  }
  function setFontMode(mode) {
    var m = mode === "large" ? "large" : "normal";
    try { localStorage.setItem(FONT_KEY, m); } catch (e) {}
    applyFontMode(m);
  }
  function bindFontSize() {
    var bn = $("#fontNormal"), bl = $("#fontLarge");
    if (bn) bn.addEventListener("click", function () { setFontMode("normal"); });
    if (bl) bl.addEventListener("click", function () { setFontMode("large"); });
    applyFontMode(fontMode());
  }

  /* ---- KST 시각 도우미 ---------------------------------------------- */
  function parseKstMillis(s) {
    s = String(s || "").trim();
    if (!s) return NaN;
    if (/([+-]\d{2}:?\d{2}|Z)$/.test(s)) return Date.parse(s);
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) s += "T15:30:00+09:00";
    else s = s.replace(" ", "T") + "+09:00";
    return Date.parse(s);
  }
  function kstWhenLabel(v) {
    var ms = (typeof v === "number") ? v : parseKstMillis(v);
    if (isNaN(ms)) return "";
    var d = new Date(ms + 9 * 3600 * 1000);
    var wd = ["일", "월", "화", "수", "목", "금", "토"][d.getUTCDay()];
    var hh = String(d.getUTCHours()); if (hh.length < 2) hh = "0" + hh;
    var mi = String(d.getUTCMinutes()); if (mi.length < 2) mi = "0" + mi;
    return (d.getUTCMonth() + 1) + "/" + d.getUTCDate() + "(" + wd + ") " + hh + ":" + mi;
  }
  function kstHhmm(v) {
    var ms = (typeof v === "number") ? v : parseKstMillis(v);
    if (isNaN(ms)) return "";
    var d = new Date(ms + 9 * 3600 * 1000);
    var hh = String(d.getUTCHours()); if (hh.length < 2) hh = "0" + hh;
    var mi = String(d.getUTCMinutes()); if (mi.length < 2) mi = "0" + mi;
    return hh + ":" + mi;
  }
  function baseDayLabel() {
    var base = String(((D.meta || {}).baseDate) || "").slice(0, 10);
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(base);
    if (!m) return "";
    var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    if (isNaN(d.getTime())) return Number(m[2]) + "/" + Number(m[3]);
    return Number(m[2]) + "/" + Number(m[3]) + "(" + ["일", "월", "화", "수", "목", "금", "토"][d.getDay()] + ")";
  }
  function nextRunMillis(when) {
    var mm = String(when || "").match(/(\d{1,2})\s*\/\s*(\d{1,2})[^0-9]*(\d{1,2})\s*:\s*(\d{2})/);
    if (!mm) return NaN;
    var base = String(((D.meta || {}).baseDate) || "").slice(0, 4);
    var yr = Number(base) || new Date().getFullYear();
    var t = Date.UTC(yr, Number(mm[1]) - 1, Number(mm[2]), Number(mm[3]) - 9, Number(mm[4]), 0);
    if (Date.now() - t > 183 * 86400000) t = Date.UTC(yr + 1, Number(mm[1]) - 1, Number(mm[2]), Number(mm[3]) - 9, Number(mm[4]), 0);
    return t;
  }
  function nextRunInfo() {
    var runs = ((D.meta || {}).nextRuns || []).filter(function (r) { return r && r.status !== "done" && r.when; });
    runs.sort(function (a, b) {
      var da = nextRunMillis(a.when), db = nextRunMillis(b.when);
      return (isNaN(da) ? 0 : da) - (isNaN(db) ? 0 : db);
    });
    if (!runs.length) return null;
    return { when: String(runs[0].when).trim(), ms: nextRunMillis(runs[0].when) };
  }

  /* 데이터 내부 일관성 체크(기존 simpleDataInfo 그대로 유지) */
  function simpleDataInfo() {
    var m = D.manifest || {};
    if (!D.meta || !D.meta.baseDate) return { ok: false, why: "기준 자료가 없습니다" };
    if (!D.snapshot_id || !m || typeof m !== "object") return { ok: false, why: "자료 기준을 확인하지 못했습니다" };
    if (SNAP.blocked) return { ok: false, why: "자료가 서로 맞지 않아 표시를 멈췄습니다" };
    if (m.validation && m.validation.ok === false) return { ok: false, why: "자료 검증에 실패했습니다" };
    if (m.stale === true || m.status === "stale") return { ok: false, why: "시세가 오래됐습니다" };
    if (m.staleBusinessDays != null && m.staleThresholdBusinessDays != null &&
        Number(m.staleBusinessDays) > Number(m.staleThresholdBusinessDays)) return { ok: false, why: "시세가 오래됐습니다" };
    var cov = m.coverage || {};
    if (cov.quotes && cov.quotes.pct != null && Number(cov.quotes.pct) < 100) return { ok: false, why: "빠진 시세가 있습니다" };
    if (cov.charts && cov.charts.pct != null && Number(cov.charts.pct) < 100) return { ok: false, why: "빠진 차트가 있습니다" };
    return { ok: true, why: "" };
  }

  /* 상태 요약 — 확인 완료 / 갱신 지연 / 만료 / 미확인 4분리
     · nextUpdateAt = 다음 갱신 예정 시각 · expiresAt = 데이터 신선도 만료 시각(둘을 분리해 저장)
     · nextUpdateAt 만 지나고 expiresAt 전이면 '갱신 지연'(신선도 유지), expiresAt 도 지나면 '만료' */
  function dataSummaryState() {
    var meta = D.meta || {};
    var priceDate = String(meta.baseDateLabel || "").replace(/\s*기준\s*$/, "").trim()
      || (baseDayLabel() ? baseDayLabel() + " 종가" : "");
    var res = {
      key: "unknown", label: "미확인", sub: "정보 확인 못 함", why: "",
      priceDate: priceDate, priceWord: "미확인", baseDay: baseDayLabel(),
      nextUpdateAt: null, expiresAt: null, expiresRule: "", asOf: null, dataVersion: "", schemaVersion: null, reason: ""
    };
    if (!meta.baseDate) { res.why = "기준 자료가 없습니다"; return res; }
    if (SNAP.blocked) { res.why = "자료가 서로 맞지 않아 표시를 멈췄습니다"; return res; }
    var s = (D.summary && typeof D.summary === "object") ? D.summary : null;
    if (!s) { res.why = "자료 형식이 오래됐어요 (버전 정보 없음)"; return res; }
    res.schemaVersion = s.schemaVersion;
    res.dataVersion = String(s.dataVersion || "");
    res.asOf = s.asOf || null;
    res.nextUpdateAt = s.nextUpdateAt || null;
    res.expiresAt = s.expiresAt || null;
    res.expiresRule = String(s.expiresRule || "");
    res.reason = String(s.reason || "");
    if (Number(s.schemaVersion) !== SUMMARY_SCHEMA_EXPECTED) {
      res.why = "화면과 자료 버전이 달라요 (화면 v" + SUMMARY_SCHEMA_EXPECTED + " · 자료 v" + String(s.schemaVersion) + ")";
      return res;
    }
    if (!s.dataVersion || (D.snapshot_id && String(s.dataVersion) !== String(D.snapshot_id))) {
      res.why = "자료 번호가 서로 맞지 않아요"; return res;
    }
    if (!s.expiresAt) { res.why = "데이터 신선도 만료 시각 정보가 없어요"; return res; }
    var info = simpleDataInfo();
    if (!info.ok) { res.why = info.why; return res; }
    var exp = parseKstMillis(s.expiresAt);
    if (isNaN(exp)) { res.why = "데이터 신선도 만료 시각을 읽지 못했어요"; return res; }
    /* 기기 시계가 자료 시각(asOf)보다 이르면 시각을 믿지 않는다 — 오래된 화면이 '확인 완료'로 보이지 않게 */
    var asOfMs = parseKstMillis(s.asOf);
    if (!isNaN(asOfMs) && Date.now() + 10 * 60 * 1000 < asOfMs) {
      res.why = "기기 시계가 자료 시각보다 이르러 시각을 확인하지 못했어요"; return res;
    }
    var nowMs = Date.now();
    if (nowMs > exp) {
      res.key = "expired"; res.label = "만료"; res.sub = "데이터 신선도 만료 시각 경과"; res.priceWord = "만료";
      res.why = "데이터 신선도 만료 시각(" + kstWhenLabel(s.expiresAt) + ")이 지났어요";
      return res;
    }
    var nxt = s.nextUpdateAt ? parseKstMillis(s.nextUpdateAt) : NaN;
    if (!isNaN(nxt) && nowMs > nxt) {
      res.key = "delay"; res.label = "갱신 지연"; res.sub = "갱신 예정 시각 경과 · 신선도 유지"; res.priceWord = "확인됨";
      res.why = "다음 갱신 예정(" + kstWhenLabel(s.nextUpdateAt) + ")이 지났지만 데이터 신선도는 유지되고 있어요";
      return res;
    }
    res.key = "ok"; res.label = "확인 완료"; res.sub = ""; res.priceWord = "확인됨"; res.why = "";
    return res;
  }

  /* 종목 탭·오늘 탭이 함께 쓰는 '검사한 종목' = Track B 관찰 5종목 (관망·차단이면 0개) */
  function watchedPicks() {
    var B = (D.tracks || {}).B || {};
    var g = kospiGate();
    if (gateBlocked(g) || B.entryBlocked === true || B.picksExposed === false) return [];
    return (B.picks || []).slice(0, 5);
  }
  function sortedWatched() {
    return watchedPicks().slice().sort(function (a, b) {
      var an = String((a && a.name) || ""), bn = String((b && b.name) || "");
      try { return an.localeCompare(bn, "ko"); } catch (e) { return an < bn ? -1 : an > bn ? 1 : 0; }
    });
  }

  /* 종목 상태 한마디 — 제외·위험 사유를 쉬운 말로 (전문 용어 금지) */
  function simplePickStatus(p) {
    var e = (p && p.eligibility) || {};
    var reasons = (e.reasons || []).join(" ");
    if (e.status === "제외") {
      if (/거래정지|정리매매|관리종목|투자경고|투자위험/.test(reasons)) return { tone: "stop", label: "거래 막혀 제외" };
      if (/ETF|ETN|스팩|리츠|우선주/i.test(reasons)) return { tone: "stop", label: "검사 대상 아님" };
      return { tone: "stop", label: "위험 종목 제외" };
    }
    if (p && (p.eligibilityBlocked === true || e.status === "확인 불가"))
      return { tone: "unknown", label: "확인 못 해 제외" };
    if (p && p.heatBlocked === true) return { tone: "stop", label: "많이 올라 제외" };
    if (p && Number(p.atr) > 5) return { tone: "stop", label: "출렁임 커서 제외" };
    if (p && p.entryBlocked === true) return { tone: "stop", label: "진입 금지 제외" };
    var pf = (p && p.pullbackEntry) || {};
    if (pf.overheated || /눌림|대기/.test(String(pf.mode || ""))) return { tone: "wait", label: "잠시 기다려요" };
    return { tone: "watch", label: "지켜만 보세요" };
  }

  /* 펼치면 보이는 쉬운 이유 1줄 — '확인 불가(결측)'와 '기준 미달(제외)'을 말로 구분 */
  function simplePickWhy(p) {
    var e = (p && p.eligibility) || {};
    if (e.status === "확인 불가" || (p && p.eligibilityBlocked === true)) {
      var chk = e.checks || {};
      var fresh = String(chk.universeFresh || "");
      if (/만료/.test(fresh)) return "위험 종목인지 확인하는 자료가 오래돼서(7일 초과) 확인 못 하고 제외했어요.";
      return "위험 종목인지 확인하는 자료가 없어서 확인 못 하고 제외했어요.";
    }
    if (e.status === "제외") return "거래소가 위험 종목으로 정해서 제외했어요.";
    if (p && p.heatBlocked === true) return "최근에 너무 많이 올라서 기준을 넘어 제외했어요.";
    if (p && Number(p.atr) > 5) return "하루 출렁임 폭이 기준(5%)을 넘어서 제외했어요.";
    if (p && p.entryBlocked === true) return "오늘은 진입하면 안 된다는 표시가 붙어서 제외했어요.";
    var pf = (p && p.pullbackEntry) || {};
    if (pf.overheated || /눌림|대기/.test(String(pf.mode || ""))) return "오늘 많이 올라 기준을 넘어서 조금 기다려야 해요.";
    return "아직은 지켜보기만 하는 후보예요.";
  }

  /* 두 축(데이터 검사 완료 · 진입 가능)에서 파생한 요약 — 진입 후보 0개일 때 '통과' 단독 문구 금지(2026-12-23 P1) */
  function examTwoAxisText(n, nofail) {
    var s = (D.summary && typeof D.summary === "object") ? D.summary : {};
    var dq = (s.dataQuality && typeof s.dataQuality === "object") ? s.dataQuality : null;
    var el = (s.eligibility && typeof s.eligibility === "object") ? s.eligibility : null;
    var total = (dq && typeof dq.total === "number") ? dq.total : n;
    var checked = (dq && typeof dq.checked === "number") ? dq.checked : (n - (nofail || 0));
    var dqWord = "데이터 검사 " + checked + "/" + total + " 완료";
    var cnt = (el && typeof el.eligibleCount === "number") ? el.eligibleCount : 0;
    return dqWord + " · 진입 후보 " + cnt + "개";
  }

  /* 검사 결과 요약 — 'N개 모두 확인 못 해 제외' 등 (결측 vs 기준 미달 구분) */
  function examResultInfo() {
    var list = watchedPicks();
    var n = list.length;
    if (!n) return { n: 0, nofail: 0, excluded: 0, text: "관찰 대상 없음(관망)",
                    linkLabel: "관찰 대상 0개", allExcluded: false };
    var nofail = 0, excluded = 0;
    list.forEach(function (p) {
      var e = (p && p.eligibility) || {};
      if (e.status === "확인 불가" || (p && p.eligibilityBlocked === true)) nofail++;
      var st = simplePickStatus(p);
      if (st.tone !== "watch" && st.tone !== "wait") excluded++;
    });
    var text;
    if (nofail === n) text = n + "개 모두 확인 못 해 제외";
    else if (nofail > 0) text = n + "개 중 " + nofail + "개 확인 못 해 제외";
    else if (excluded === n) text = n + "개 모두 제외";
    else if (excluded > 0) text = n + "개 중 " + excluded + "개 제외";
    else text = examTwoAxisText(n, nofail);
    var allOut = excluded === n;
    var linkLabel = "검사한 종목 " + n + "개" + (allOut ? " (모두 제외)" : (excluded ? " (제외 " + excluded + "개)" : ""));
    return { n: n, nofail: nofail, excluded: excluded, text: text, linkLabel: linkLabel, allExcluded: allOut };
  }

  /* 비교 관찰군(Track A) 5종목 — '검사한 종목 5개'(Track B)와 다른 묶음.
     실제 상태 꼬리표(데이터 기반 동적): 전원 제외 "(모두 제외)" · 일부 제외 "(N개 제외)" · 제외 없음 "". */
  function comparePickExcluded(p) {
    var e = (p && p.eligibility) || {};
    if (e.status === "제외" || e.status === "확인 불가") return true;
    if (p && (p.eligibilityBlocked === true || p.entryBlocked === true)) return true;
    return false;
  }
  function comparePicksInfo() {
    var A = (D.tracks || {}).A || {};
    var list = (A.picks || []).slice(0, 5);
    var n = list.length, excluded = 0;
    list.forEach(function (p) { if (comparePickExcluded(p)) excluded++; });
    return { n: n, excluded: excluded, tag: "",
             label: "Track A·B 상세 카드" };
  }
  function renderCompareLabels() {
    var c = comparePicksInfo();
    var mn = document.getElementById("moreName-compare");
    if (mn) mn.textContent = c.label;
    var ms = document.getElementById("moreSub-compare");
    if (ms) ms.textContent = "점수·근거·교체 이력·종목 조회";
    var link = $("#stocksMore");
    if (link) { link.textContent = c.label + " 보기 ›"; link.setAttribute("aria-label", c.label + " 보기"); }
    var note = $("#stocksCompareNote");
    if (note) note.textContent = "점수·근거·교체 이력은 여기 있어요";
    var h3 = $("#compareHeadTitle");
    if (h3) h3.textContent = c.label + " — Track A 비교 관찰군 · Track B 관찰 트랙";
    var hp = $("#compareHeadSub");
    if (hp) hp.textContent = "Track A(비교 관찰군)와 Track B(관찰 트랙)를 같은 체결 가정으로 나란히 봅니다. 교체·이슈·종목 조회도 여기 있어요.";
    var sec = $("#mpanel-compare");
    if (sec) sec.setAttribute("aria-label", c.label);
    return c;
  }

  /* 오늘 결론 — 딱 3가지 상태 (ok·delay: 중립 문구 / unknown: 판단 불가 / expired: 판단 불가 + 시각 경과) */
  function todayVerdictInfo() {
    var st = dataSummaryState();
    if (st.key !== "ok" && st.key !== "delay") {
      return { key: "unknown", icon: "❓", title: "판단할 수 없어요", sub: st.sub, why: st.why, state: st };
    }
    var watched = watchedPicks();
    if (String(verifyInfo().status) === "rejected" || !watched.length) {
      return { key: "none", icon: "⏸", title: "오늘 새로 볼 종목은 없어요",
               sub: "검증용 화면 · 가진 종목 팔라는 뜻 아님", state: st };
    }
    return { key: "none", icon: "⏸", title: "오늘 새로 볼 종목 " + watched.length + "개",
             sub: "가진 종목 팔라는 뜻 아님", state: st };
  }
  function todayPriceText() {
    var st = dataSummaryState();
    if (!st.priceDate) return "가격 날짜 없음";
    return st.priceDate + " (" + st.priceWord + ")";
  }
  function todayExamText() {
    var st = dataSummaryState();
    var ex = examResultInfo();
    if (st.key === "ok" || st.key === "delay") return ex.text;
    var day = st.baseDay || "";
    return (day ? day + " 기준 · " : "") + ex.text;
  }
  function nextRunText() {
    var info = nextRunInfo();
    return info ? info.when : "예정 없음";
  }
  function nextUpdateLabel() {
    var s = (D.summary && typeof D.summary === "object") ? D.summary : {};
    if (s.nextUpdateAt) { var l = kstWhenLabel(s.nextUpdateAt); if (l) return l; }
    return nextRunText();
  }
  function todayNextText() {
    var st = dataSummaryState();
    var base = nextUpdateLabel();
    if (st.key === "expired") return base === "예정 없음" ? "다음 확인 시각 지남" : base + " · 지남";
    if (st.key === "delay") {
      var hh = st.nextUpdateAt ? kstHhmm(st.nextUpdateAt) : "";
      return (hh || base) + " · 갱신 지연(신선도 유지)";
    }
    if (st.key === "unknown") return base === "예정 없음" ? "예정 없음 (미확인)" : base + " (미확인)";
    return base;
  }

  function renderToday() {
    var v = todayVerdictInfo();
    var vb = $("#todayVerdict");
    if (vb) {
      vb.setAttribute("data-verdict", v.key);
      vb.innerHTML = '<div class="tv-head"><span class="tv-ico" aria-hidden="true">' + v.icon + '</span>' +
        '<b class="tv-title">' + esc(v.title) + '</b></div>' +
        '<p class="tv-sub">' + esc(v.sub) + '</p>';
      if (v.why) vb.setAttribute("title", v.why); else vb.removeAttribute("title");
    }
    var st = dataSummaryState();
    var p = $("#todayPriceDate");
    if (p) { p.textContent = todayPriceText(); p.setAttribute("data-state", st.key); }
    var e = $("#todayExam");
    if (e) { e.textContent = todayExamText(); e.setAttribute("data-state", st.key); }
    var n = $("#todayNext");
    if (n) { n.textContent = todayNextText(); n.setAttribute("data-state", st.key); }
    var lab = $("#todayStocksLabel");
    if (lab) lab.textContent = stocksLinkText();
    renderDataStateChip();
    lastStateKey = st.key;
    if (STATE_TICK !== null) { window.clearInterval(STATE_TICK); STATE_TICK = null; }
    STATE_TICK = window.setInterval(function () {
      if (!document.getElementById("app").classList.contains("on")) return;
      var cur = dataSummaryState().key;
      if (cur !== lastStateKey) { lastStateKey = cur; renderToday(); renderStocks(); }
    }, 30000);
  }

  /* 2027-01-01 S01 F1: open902 기준일(sessionDate) 가드 — 오늘 세션과 일치할 때만 '오늘 시초가' 라벨 */
  function morningSessionDate() {
    var m = D.morning || {};
    if (m.sessionDate) return String(m.sessionDate).slice(0, 10);
    var lr = String(m.lastRun || "").slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(lr)) return lr;
    return String(((D.meta || {}).baseDate) || "").slice(0, 10);
  }
  function open902SessionOf(row) {
    return String((row && row.sessionDate) || "").slice(0, 10);
  }
  function open902IsToday(row) {
    var sd = open902SessionOf(row);
    return !!(sd && sd === morningSessionDate());
  }
  function open902Label(row) {
    var sd = open902SessionOf(row);
    var cur = morningSessionDate();
    var at = (row && row.openObservedAt) ? String(row.openObservedAt) : "09:02";
    if (sd && cur && sd === cur) return "오늘 시초가(" + at + ")";
    if (sd) return "직전 거래일(" + sd + ") " + at;
    return "시초가(" + at + " · 기준일 미상)";
  }
  /* 2027-01-01 S01 F3: flow5 소비 가드 — asOf/status를 읽어 미수신·확인 불가를 0으로 렌더하지 않고 '확인 불가'로 표시 */
  function flow5View(fl) {
    var none = { available: false, text: "확인 불가" };
    if (!fl || typeof fl !== "object") return none;
    var st = String(fl.status || "").toLowerCase();
    var asOf = String(fl.asOf || "");
    if (st === "unavailable" || /확인\s*불가|unavailable/i.test(asOf)) return none;
    var fr = numField(fl.fr), orq = numField(fl.orq);
    if (fr === null || orq === null) return none;
    var d = asOf.replace(/[^0-9]/g, "");
    var dayTxt = d.length >= 8 ? (d.slice(4, 6) + "/" + d.slice(6, 8) + " 기준") : (asOf || "기준일 미상");
    return { available: true, text: "외국인 " + (fr > 0 ? "+" : "") + fr.toFixed(1) + "억 · 기관 " + (orq > 0 ? "+" : "") + orq.toFixed(1) + "억 (" + dayTxt + ")" };
  }
  /* 2027-01-01 S02 F4: KRX [12008] 외국인계(외국인+기타외국인) 소비 가드 — unavailable 은 '확인 불가'(0·추정 채움 금지), provisional 은 잠정 표기 */
  function krxForeignerView(kx) {
    var none = { available: false, text: "확인 불가 — KRX [12008] 미연결(추정치 없음)" };
    if (!kx || typeof kx !== "object") return none;
    var st = String(kx.status || "").toLowerCase();
    if (st === "unavailable") return none;
    var f = numField(kx.foreigner), o = numField(kx.otherForeigner), t = numField(kx.foreignerTotal);
    if (f === null || o === null || t === null) return none;
    var asOf = String(kx.asOf || "").slice(0, 10);
    var tag = (st === "provisional") ? "잠정 · 계산 미입력" : "확정";
    return { available: true,
      text: "외국인 " + (f > 0 ? "+" : "") + f.toFixed(1) + "억 · 기타외국인 " + (o > 0 ? "+" : "") + o.toFixed(1) +
        "억 · 외국인계 " + (t > 0 ? "+" : "") + t.toFixed(1) + "억 (" + (asOf || "기준일 미상") + " · " + tag + ")" };
  }
  /* 종목 탭 아코디언 — 전일 종가·등락률 · 오늘 시초가(09:02) 갭 (미수신은 '확인 불가', 추정 금지) */
  function stockOpen902(p) {
    var arr = (D.morning && Array.isArray(D.morning.open902)) ? D.morning.open902 : [];
    var code = String((p && p.code) || "");
    var prior = null;
    for (var i = 0; i < arr.length; i++) {
      if (String(arr[i].code || "") !== code) continue;
      if (open902IsToday(arr[i])) return arr[i];
      if (!prior) prior = arr[i];
    }
    return prior;
  }
  function numField(v) {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
    var n = Number(v);
    return isNaN(n) ? null : n;
  }
  function stockPriceRow(label, price, diff) {
    var pn = numField(price), dn = numField(diff);
    var val;
    if (pn === null) {
      val = '<span class="stock-v is-missing">확인 불가</span>';
    } else {
      val = '<span class="stock-v">' + esc(won(pn)) +
        (dn === null ? "" : ' <b class="' + signCls(dn) + '">(' + esc(pct(dn)) + ')</b>') + '</span>';
    }
    return '<div class="stock-kv"><span class="stock-k">' + esc(label) + '</span>' + val + '</div>';
  }
  /* 2026-12-25: 종목 탭 = '기준일 · 검증용 추천 목록' (Track A TOP 5 / Track B TOP 5)
     · 각 행에 신규/유지 · 기준가(기준일 종가) · 다음 거래일 확인을 첫 화면에 보이고, 누르면 목표·손절·규칙이 펼쳐진다.
     · 신규/유지는 직전 기준일 history 픽과 종목코드를 비교해 정한다. */
  function simplePickStatusA(p) {
    var e = (p && p.eligibility) || {};
    if (e.status === "제외") return { tone: "stop", label: "위험 종목 제외" };
    if (p && (p.eligibilityBlocked === true || e.status === "확인 불가")) return { tone: "unknown", label: "확인 못 해 제외" };
    if (p && p.entryBlocked === true) return { tone: "stop", label: "진입 금지 제외" };
    var pf = (p && p.pullbackEntry) || {};
    if (pf.overheated || /눌림|대기/.test(String(pf.mode || ""))) return { tone: "wait", label: "잠시 기다려요" };
    return { tone: "watch", label: "지켜만 보세요" };
  }
  function simplePickWhyA(p) {
    var e = (p && p.eligibility) || {};
    if (e.status === "확인 불가" || (p && p.eligibilityBlocked === true)) return "위험 종목인지 확인하는 자료가 없어서 확인 못 하고 제외했어요.";
    if (e.status === "제외") return "거래소가 위험 종목으로 정해서 제외했어요.";
    if (p && p.entryBlocked === true) return "오늘은 진입하면 안 된다는 표시가 붙어서 제외했어요.";
    var pf = (p && p.pullbackEntry) || {};
    if (pf.overheated || /눌림|대기/.test(String(pf.mode || ""))) return "오늘 많이 올라 기준을 넘어서 조금 기다려야 해요.";
    return "아직은 지켜보기만 하는 후보예요.";
  }
  function stocksBaseTitle() {
    var base = String(((D.meta || {}).baseDate) || "").slice(0, 10);
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(base);
    if (m) {
      var d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      var wd = isNaN(d.getTime()) ? "" : "(" + ["일", "월", "화", "수", "목", "금", "토"][d.getDay()] + ")";
      return m[1] + "-" + m[2] + "-" + m[3] + wd + " 기준 · 검증용 추천 목록";
    }
    return String((D.meta || {}).baseDateLabel || "").replace(/\s*종가 기준\s*$/, "") + " 기준 · 검증용 추천 목록";
  }
  function stocksNextWhen() {
    var info = nextRunInfo();
    if (info && info.when) return String(info.when).trim();
    var l = nextUpdateLabel();
    return (l && l !== "예정 없음") ? l : "";
  }
  function stocksNextShort() {
    var w = stocksNextWhen();
    var m = /(\d{1,2}\/\d{1,2}\([^)]+\))/.exec(w);
    return m ? m[1] : w;
  }
  function stocksLinkText() {
    var nA = (((D.tracks || {}).A || {}).picks || []).length;
    var nB = watchedPicks().length;
    var total = nA + nB;
    if (!total) return "오늘은 검사할 종목이 없어요";
    return "검증용 추천 목록 " + total + "종목 보기";
  }
  function prevPickCodes(track, baseDate) {
    var list = histList();
    var base = String(baseDate || "");
    for (var i = 0; i < list.length; i++) {
      var dd = String(list[i].date || "");
      if (!dd || dd >= base) continue;
      var tr = ((list[i].tracks || {})[track]) || {};
      var picks = tr.picks || [];
      if (picks.length) return picks.map(function (x) { return String((x && x.code) || ""); });
      return [];
    }
    return null;
  }
  function pickChangeInfo(track, p) {
    var prev = prevPickCodes(track, (D.meta || {}).baseDate);
    var code = String((p && p.code) || "");
    if (prev === null) return { key: "new", label: "신규" };
    return prev.indexOf(code) >= 0 ? { key: "keep", label: "유지" } : { key: "new", label: "신규" };
  }
  function stockMetaHtml(p, track) {
    var baseLbl = (D.meta || {}).baseDateLabel || "";
    var baseShort = String(baseLbl).replace(/\s*종가 기준\s*$/, "") || "기준일";
    var o = stockOpen902(p);
    var oLabel = o ? open902Label(o) : "";
    var fv = (p && p.flow5) ? flow5View(p.flow5) : null;
    var kx = (p && p.krxForeignerSupply) ? krxForeignerView(p.krxForeignerSupply) : null;
    var isB = track === "B";
    var stop = isB ? (p ? p.stop7 : null) : (p ? p.stop : null);
    var nextW = stocksNextWhen();
    var hm = /(\d{1,2}:\d{2})/.exec(nextW);
    var nextVal = hm ? (hm[1] + " 시초가 확인") : (nextW ? "확인 예정" : "예정 없음");
    var gapBan = isB ? (p ? numField(p.gapBanB) : null) : (p ? numField(p.gapBanA) : null);
    var ruleGap = ((((D.tracks || {})[track] || {}).rule || {}).gapBan);
    var gapPct = numField(ruleGap);
    if (gapPct === null && gapBan !== null && p && numField(p.close)) gapPct = Math.round((gapBan / Number(p.close) - 1) * 100);
    var gapTxt = (gapBan === null) ? "확인 불가"
      : (won(gapBan) + (gapPct === null ? "" : "(+" + gapPct + "%)") + " 이상이면 건너뛰어요");
    return '<div class="stock-meta" role="group" aria-label="가격 정보">' +
      stockPriceRow("기준가 (" + baseShort + " 종가)", p ? p.close : null, p ? p.change : null) +
      (o ? stockPriceRow(oLabel, o.open, o.gapPct) : "") +
      (fv ? '<div class="stock-kv"><span class="stock-k">수급(최근 5거래일)</span><span class="stock-v' + (fv.available ? '' : ' is-missing') + '">' + esc(fv.text) + '</span></div>' : "") +
      (kx ? '<div class="stock-kv"><span class="stock-k">KRX 외국인계(12008)</span><span class="stock-v' + (kx.available ? '' : ' is-missing') + '">' + esc(kx.text) + '</span></div>' : "") +
      stockPriceRow("목표 (+10%)", p ? p.target : null, null) +
      stockPriceRow("손절 (" + (isB ? "-7%" : "-5%") + ")", stop, null) +
      '<div class="stock-kv"><span class="stock-k">다음 거래일 (' + esc(stocksNextShort() || "예정 없음") + ')</span>' +
        '<span class="stock-v">' + esc(nextVal) + '</span></div>' +
      '<div class="stock-kv"><span class="stock-k">시초가 규칙</span>' +
        '<span class="stock-v">' + esc(gapTxt) + '</span></div>' +
    '</div>';
  }

  function stockPickRowHtml(p, track, idx) {
    var st = (track === "A") ? simplePickStatusA(p) : simplePickStatus(p);
    var ch = pickChangeInfo(track, p);
    var id = "stockBody" + track + idx;
    var baseLbl = (D.meta || {}).baseDateLabel || "";
    var stKey = dataSummaryState().key;
    var staleTag = stKey === "expired" ? "(만료) " : (stKey === "unknown" ? "(미확인) " : "");
    var dateStateAttr = (stKey === "expired" || stKey === "unknown") ? ' data-state="' + stKey + '"' : "";
    var nextShort = stocksNextShort();
    var closeTxt = (p && numField(p.close) !== null) ? won(p.close) : "—";
    var chg = p ? numField(p.change) : null;
    var rankTxt = (p && p.rank) ? String(p.rank) : String(idx + 1);
    return '<li class="stock-item" data-track="' + track + '" data-code="' + esc(String((p && p.code) || "")) + '" data-change="' + ch.key + '">' +
      '<button type="button" class="stock-row t-' + st.tone + '" aria-expanded="false" aria-controls="' + id + '">' +
        '<span class="stock-rank">' + esc(rankTxt) + '</span>' +
        '<span class="stock-name">' + esc(p.name || "") + '</span>' +
        '<span class="stock-badge is-' + ch.key + '">' + esc(ch.label) + '</span>' +
        '<span class="stock-status">' + esc(st.label) + '</span>' +
        '<svg class="stock-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
      '</button>' +
      '<p class="stock-line">' +
        '<span class="stock-price">기준가 <b>' + esc(closeTxt) + '</b>' +
          (chg === null ? "" : ' <em class="' + signCls(chg) + '">' + esc(pct(chg)) + '</em>') + '</span>' +
        ((track === "A" && p && p.oos && typeof p.oos.ev === "number" && p.oos.ev < 0)
          ? '<span class="stock-next" data-ev-warning="1" style="color:var(--warn);font-weight:700">EV 음수 ' + esc(pct(p.oos.ev)) + ' — 비교 관찰군(검증 무관 · EV 음수 구간 경고)</span>' : "") +
        (nextShort ? '<span class="stock-next">다음 거래일 ' + esc(nextShort) + ' 확인</span>' : "") +
      '</p>' +
      '<div class="stock-body" id="' + id + '" hidden>' +
        '<p class="stock-why">' + esc((track === "A") ? simplePickWhyA(p) : simplePickWhy(p)) + '</p>' +
        stockMetaHtml(p, track) +
        ((baseLbl || staleTag) ? '<p class="stock-date"' + dateStateAttr + '>' + esc(staleTag + baseLbl) + '</p>' : '') +
      '</div>' +
    '</li>';
  }

  function renderStocks() {
    var boxA = $("#stockListA"), boxB = $("#stockListB");
    if (!boxA || !boxB) return;
    var title = $("#stocksTitle");
    if (title) title.textContent = stocksBaseTitle();
    var intro = $("#stocksIntro");
    if (intro) intro.textContent = "사라는 뜻이 아니에요. 규칙으로 고른 검증용 목록이에요. 이 보드는 수익 신호기가 아니라 손실 방지 · 후보 압축기예요. Track A는 비교용, Track B는 관찰용이에요.";
    var nextW = stocksNextWhen();
    $$(".group-next").forEach(function (el) { el.textContent = nextW ? ("다음 확인 " + nextW) : "다음 확인 예정 없음"; });
    var A = (D.tracks || {}).A || {};
    var picksA = (A.picks || []).slice(0, 5);
    boxA.innerHTML = picksA.length
      ? picksA.map(function (p, i) { return stockPickRowHtml(p, "A", i); }).join("")
      : '<li class="stock-empty">이번 기준일 Track A 목록이 없어요.</li>';
    var B = (D.tracks || {}).B || {};
    var g = kospiGate();
    var gateOff = gateBlocked(g) || B.entryBlocked === true || B.picksExposed === false;
    var picksB = gateOff ? [] : (B.picks || []).slice(0, 5);
    if (gateOff) {
      boxB.innerHTML = '<li class="stock-empty">KOSPI 20일선 아래라 Track B는 오늘 쉬어요' +
        (g && g.status ? " · " + esc(g.status) : "") + '</li>';
    } else {
      boxB.innerHTML = picksB.length
        ? picksB.map(function (p, i) { return stockPickRowHtml(p, "B", i); }).join("")
        : '<li class="stock-empty">이번 기준일 Track B 목록이 없어요.</li>';
    }
  }

  function bindStocks() {
    var root = $("#view-stocks");
    if (!root || root.getAttribute("data-bound") === "1") return;
    root.setAttribute("data-bound", "1");
    root.addEventListener("click", function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest(".stock-row") : null;
      if (!btn) return;
      var body = document.getElementById(btn.getAttribute("aria-controls"));
      var open = btn.getAttribute("aria-expanded") === "true";
      $$(".stock-row", root).forEach(function (b) {
        b.setAttribute("aria-expanded", "false");
        var bd = document.getElementById(b.getAttribute("aria-controls"));
        if (bd) bd.hidden = true;
      });
      if (!open && body) {
        btn.setAttribute("aria-expanded", "true");
        body.hidden = false;
      }
    });
  }

  /* ---- 자세히: 메뉴 허브 6줄 + 상세(상단 고정 ← 자세히 · 브라우저 뒤로가기 · 스크롤 복원) ---- */
  function moreHubEl() { return $("#moreHub"); }
  function moreDetailEl() { return $("#moreDetail"); }
  function isDetailOpen() { return !!(MORE_STATE.open && moreDetailEl() && !moreDetailEl().hidden); }
  function setDetailBarOffset() {
    var h = $("#appHeader");
    if (!h) return;
    var hh = Math.round(h.getBoundingClientRect().height || 54);
    document.documentElement.style.setProperty("--hdr-h", hh + "px");
  }
  function setMorePanel(id) {
    MORE_PANELS.forEach(function (k) {
      var p = document.getElementById("mpanel-" + k);
      if (p) p.hidden = k !== id;
    });
  }
  function renderDataStateChip() {
    var st = dataSummaryState();
    var chip = $("#dataStateChip");
    if (chip) {
      chip.textContent = st.label;
      chip.setAttribute("data-state", st.key);
      chip.setAttribute("title", st.why || st.label);
    }
    renderDataStateBox(st);
  }
  function renderDataStateBox(st) {
    var box = $("#dataStateBox");
    if (!box) return;
    st = st || dataSummaryState();
    var meta = D.meta || {};
    var expExpired = st.key === "expired";
    var expDelayed = st.key === "delay";
    var s = (D.summary && typeof D.summary === "object") ? D.summary : {};
    var dq = (s.dataQuality && typeof s.dataQuality === "object") ? s.dataQuality : null;
    var el = (s.eligibility && typeof s.eligibility === "object") ? s.eligibility : null;
    var nextTxt = nextUpdateLabel();
    var expTxt = st.expiresAt ? kstWhenLabel(st.expiresAt) : "—";
    var dqTxt = dq ? String(dq.label || ("데이터 검사 " + (dq.checked != null ? dq.checked : "—") + "/" + (dq.total != null ? dq.total : "—"))) : "미확인";
    var elTxt = "—";
    if (el) {
      elTxt = "진입 후보 " + (el.eligibleCount != null ? el.eligibleCount : "—") + "개" + (el.reason ? " · " + el.reason : "");
    }
    function row(k, v) { return '<tr><th style="color:var(--dim);font-weight:600;vertical-align:top">' + esc(k) + '</th><td class="tiny">' + v + '</td></tr>'; }
    var rows = [
      row("지금 상태", '<span class="ds-pill" data-state="' + st.key + '">' + esc(st.label) + '</span>' +
        (st.why ? ' <span class="tiny muted">' + esc(st.why) + '</span>' : "")),
      row("가격 날짜", esc(st.priceDate || "—") + ' <span class="tiny muted">(' + esc(st.priceWord) + ')</span>'),
      row("다음 갱신 예정", esc(nextTxt) +
        (expDelayed ? ' <span class="pill sm up">갱신 지연</span>' : (expExpired ? ' <span class="pill sm up">지남</span>' : "")) +
        (st.nextUpdateAt ? ' <span class="tiny muted">· ' + esc(String(st.nextUpdateAt).replace("T", " ").slice(0, 16)) + ' (KST)</span>' : "")),
      row("데이터 신선도 만료", esc(expTxt) + (expExpired ? ' <span class="pill sm up">지남</span>' : "") +
        (st.expiresRule ? ' <span class="tiny muted">· ' + esc(st.expiresRule) + '</span>' : "")),
      row("데이터 검사 (품질)", esc(dqTxt) + (dq && dq.status ? ' <span class="tiny muted">· ' + esc(String(dq.status)) + '</span>' : "")),
      row("진입 가능 (자격)", esc(elTxt) + (el && el.status ? ' <span class="tiny muted">· ' + esc(String(el.status)) + '</span>' : "")),
      row("마지막 확인 시각", esc(String(st.asOf || meta.updatedAt || "—").replace("T", " ").slice(0, 16))),
      row("자료 버전", '<b>' + esc(st.dataVersion || D.snapshot_id || "—") + '</b>' +
        (st.schemaVersion != null ? ' <span class="tiny muted">· schema v' + esc(String(st.schemaVersion)) + ' (화면 기대 v' + SUMMARY_SCHEMA_EXPECTED + ')</span>' : "")),
      row("검증 상태", esc(VERIFY_BANNER_TEXT) + (st.reason ? ' <span class="tiny muted">· ' + esc(st.reason) + '</span>' : ""))
    ].join("");
    box.innerHTML =
      '<div class="card" id="dataStateCard">' +
        '<div class="card-head"><h2>데이터 상태</h2><span class="aside">요약 schema v' + SUMMARY_SCHEMA_EXPECTED + '</span></div>' +
        '<div class="tbl-wrap"><table class="min"><tbody>' + rows + '</tbody></table></div>' +
        '<p class="tiny muted" style="margin:8px 0 0">화면과 자료 버전이 다르거나(구형 캐시 포함) 데이터 신선도 만료 시각이 지나면, ' +
          '결론을 <b>❓ 판단할 수 없어요</b>로 바꾸고 지난 검사 결과는 <b>기준일을 붙여 참고로</b> 남깁니다. ' +
          '값 자체는 숨기지 않고 <b>마지막 확인 시각</b>과 <b>지금 확인 가능한지</b>를 나눠 보여 줍니다. ' +
          '다음 갱신 예정 시각만 지나고 신선도 만료 전이면 <b>갱신 지연(신선도 유지)</b>으로 따로 표시합니다.</p>' +
      '</div>';
  }

  function showMoreDetail(id, opts) {
    opts = opts || {};
    if (MORE_PANELS.indexOf(id) < 0) id = "history";
    MORE_STATE.open = id;
    if (moreHubEl()) moreHubEl().hidden = true;
    if (moreDetailEl()) moreDetailEl().hidden = false;
    setMorePanel(id);
    var t = $("#moreDetailTitle");
    if (t) t.textContent = (id === "compare") ? comparePicksInfo().label : (MORE_TITLES[id] || "");
    var dn = $("#detailNotice");
    if (dn) dn.hidden = !(id === "history" || id === "records");
    try { window.scrollTo(0, 0); } catch (e) {}
    if (opts.push) {
      try { history.pushState({ krxMoreDetail: id }, ""); MORE_STATE.pushed = true; } catch (e) { MORE_STATE.pushed = false; }
    }
    if (id === "records") window.requestAnimationFrame(function () { drawCharts(); });
    if (id === "compare") window.requestAnimationFrame(function () { drawCharts(); drawOpenCharts(); });
    if (id === "status") renderDataStateChip();
    if (opts.focus !== false) { var bk = $("#moreBack"); if (bk) { try { bk.focus({ preventScroll: true }); } catch (e) {} } }
  }
  function showMoreHub(opts) {
    opts = opts || {};
    MORE_STATE.open = null;
    if (moreDetailEl()) moreDetailEl().hidden = true;
    setMorePanel(null);
    if (moreHubEl()) moreHubEl().hidden = false;
    renderDataStateChip();
    if (opts.restoreScroll !== false) {
      var y = MORE_STATE.hubScroll || 0;
      try { window.scrollTo(0, y); } catch (e) {}
    }
    if (opts.focus && MORE_STATE.lastMenu) {
      var b = document.getElementById("moreBtn-" + MORE_STATE.lastMenu);
      if (b) { try { b.focus({ preventScroll: true }); } catch (e) {} }
    }
  }
  function openDetail(id, opts) {
    opts = opts || {};
    if (currentView() !== "more") selectView("more", false);
    if (!isDetailOpen()) MORE_STATE.hubScroll = window.scrollY || 0;
    MORE_STATE.lastMenu = MORE_PANELS.indexOf(id) >= 0 ? id : MORE_STATE.lastMenu;
    showMoreDetail(id, { push: true });
  }
  function collapseDetailToHub() {
    if (!isDetailOpen()) return;
    MORE_STATE.open = null;
    if (moreDetailEl()) moreDetailEl().hidden = true;
    setMorePanel(null);
    if (moreHubEl()) moreHubEl().hidden = false;
    VIEW_SCROLL["more"] = MORE_STATE.hubScroll || 0;
    MORE_STATE.pushed = false;
    try { history.replaceState(null, ""); } catch (e) {}
  }
  function closeDetailViaBack() {
    if (!isDetailOpen()) return;
    if (MORE_STATE.pushed && window.history && history.back) {
      try { history.back(); return; } catch (e) {}
    }
    showMoreHub({ restoreScroll: true, focus: true });
  }
  function bindMore() {
    /* 브라우저 자동 스크롤 복원을 끄고 우리가 저장한 위치로 직접 복원한다 */
    try { if (window.history && "scrollRestoration" in history) history.scrollRestoration = "manual"; } catch (e) {}
    var menu = $("#moreMenu");
    if (menu) {
      menu.addEventListener("click", function (ev) {
        var b = ev.target && ev.target.closest ? ev.target.closest("button[data-more]") : null;
        if (b) openDetail(b.getAttribute("data-more"));
      });
      $$("button[data-more]", menu).forEach(function (b) {
        b.setAttribute("aria-controls", "mpanel-" + b.getAttribute("data-more"));
      });
    }
    var back = $("#moreBack");
    if (back) back.addEventListener("click", closeDetailViaBack);
    window.addEventListener("popstate", function (ev) {
      var st = ev.state || null;
      if (st && st.krxMoreDetail && MORE_PANELS.indexOf(st.krxMoreDetail) >= 0) {
        if (currentView() !== "more") selectView("more", false);
        MORE_STATE.lastMenu = st.krxMoreDetail;
        showMoreDetail(st.krxMoreDetail, { push: false, focus: false });
        MORE_STATE.pushed = true;
      } else if (isDetailOpen()) {
        MORE_STATE.pushed = false;
        showMoreHub({ restoreScroll: true, focus: true });
      }
    });
    setDetailBarOffset();
  }

  function bindToday() {
    var link = $("#todayStocksLink");
    if (link) link.addEventListener("click", function () { selectView("stocks"); });
    var more = $("#stocksMore");
    if (more) more.addEventListener("click", function () { openDetail("compare"); });
  }

  /* ---- 하단 4탭(뷰) 전환: 오늘 / 종목 / 내 보유 / 자세히 ---- */
  function currentView() {
    var v = "";
    try { v = sessionStorage.getItem(VIEW_KEY) || ""; } catch (e) { v = ""; }
    return VIEWS.indexOf(v) >= 0 ? v : "today";
  }
  var lastStateKey = "";
  function selectView(name, remember) {
    if (VIEWS.indexOf(name) < 0) name = "today";
    var prev = currentView();
    if (prev !== name) { try { VIEW_SCROLL[prev] = window.scrollY || 0; } catch (e) {} }
    if (isDetailOpen()) collapseDetailToHub();
    if (name === "more") {
      if (moreDetailEl()) moreDetailEl().hidden = true;
      setMorePanel(null);
      if (moreHubEl()) moreHubEl().hidden = false;
    }
    $$(".bn").forEach(function (b) {
      var on = b.getAttribute("data-view") === name;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
      b.classList.toggle("on", on);
    });
    VIEWS.forEach(function (v) {
      var el = document.getElementById("view-" + v);
      if (!el) return;
      var on = v === name;
      el.classList.toggle("on", on);
      if (on) { el.removeAttribute("hidden"); el.setAttribute("aria-hidden", "false"); }
      else { el.setAttribute("hidden", ""); el.setAttribute("aria-hidden", "true"); }
    });
    if (remember !== false) { try { sessionStorage.setItem(VIEW_KEY, name); } catch (e) {} }
    var restoreY = (prev === name) ? 0 : (VIEW_SCROLL[name] || 0);
    try { window.scrollTo(0, restoreY); } catch (e) {}
    if (name === "today") renderToday();
    else if (name === "stocks") renderStocks();
    else if (name === "holdings") renderHoldings();
    else if (name === "more") { renderDataStateChip(); setDetailBarOffset(); if (prev !== "more") window.scrollTo(0, 0); }
  }
  function bindViews() {
    $$(".bn").forEach(function (b) {
      b.addEventListener("click", function () {
        var name = b.getAttribute("data-view");
        if (name === currentView()) {
          if (isDetailOpen()) collapseDetailToHub();
          try { window.scrollTo(0, 0); } catch (e) {}
          if (name === "today") renderToday();
          else if (name === "more") renderDataStateChip();
        }
        selectView(name);
      });
      b.addEventListener("keydown", function (ev) {
        if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
        ev.preventDefault();
        var list = $$(".bn");
        var i = list.indexOf(b);
        var n = (i + (ev.key === "ArrowRight" ? 1 : list.length - 1)) % list.length;
        list[n].focus();
        selectView(list[n].getAttribute("data-view"));
      });
    });
    selectView(currentView(), false);
  }


  /* ------------------------------------------------------------------ *
   * 11. 부팅
   * ------------------------------------------------------------------ */
  function renderAll() {
    applyGloss();
    TRACK = loadTrack();
    renderTruthStrip();
    if (!D.meta) {
      document.getElementById("marketBox").innerHTML = '<div class="card"><div class="empty">데이터(data.js)를 읽지 못했습니다.</div></div>';
      renderToday();
      renderStocks();
      renderCompareLabels();
      return;
    }
    // 스냅샷 불일치 가드 — 혼합본은 렌더하지 않고 경고·직전 정상본 유지
    if (!snapshotGuard()) { renderToday(); renderStocks(); renderCompareLabels(); return; }
    renderAllInner();
  }

  function renderAllInner() {
    renderToday();
    renderStocks();
    renderCompareLabels();
    renderHeader();
    renderModeStrip();
    renderOneLiner();
    renderMarket();
    renderCommonIssues();
    renderCompare();
    renderReplacements();
    renderBadgeBar();
    renderTrackBar();
    renderFilters();
    renderRiskStrip();
    renderPicks();
    renderTrackB();
    renderHoldings();
    renderHistory();
    renderMorning();
    renderIntraday();
    renderBacktest();
    renderRules();
    renderCheckRules();
    renderObservationLog();
    renderManifest();
    renderFoot();
    window.requestAnimationFrame(drawCharts);
  }

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      if ($("#app").classList.contains("on")) { drawCharts(); drawOpenCharts(); }
    }, 140);
  });

  function boot() {
    bindLock();
    initTheme();
    bindFontSize();
    applyGloss();
    bindGloss();
    bindViews();
    bindMore();
    bindToday();
    bindStocks();
    bindTabs();
    bindSessions();
    bindTrack();
    bindBadges();
    bindFilters();
    bindLookup();
    bindHoldings();
    bindHistory();
    loadFilter();
    var ot = $("#oneLinerToggle");
    if (ot) ot.addEventListener("click", function () {
      var next = !oneLinerOn();
      setOneLiner(next);
      renderBadgeBar();
      if (!next) toggleBadge("one", false);
      toast(next ? "오늘 한 줄 요약 배지 켜짐" : "오늘 한 줄 요약 배지 꺼짐 · 상단 💡 요약으로 다시 켭니다");
    });
    var authed = false;
    try { authed = sessionStorage.getItem(AUTH_KEY) === "1"; } catch (e) { authed = false; }
    if (authed) showApp();
    else {
      setMsg("4자리 입장 번호를 입력하세요", false);
      paintDots();
      try { $('.keypad button[data-key="1"]').focus({ preventScroll: true }); } catch (e) {}
    }
    fetchManifestCheck();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
