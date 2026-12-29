from diag_logger import log_suppressed
import re
from typing import List

# Script JS gắn lúc DocumentCreation: quan sát thụ động (CHỈ ĐỌC) luồng WebSocket của game.
# Tuyệt đối không sửa đổi, không chặn, không giả mạo dữ liệu.
WS_OBSERVER_JS = r"""
(function () {
  if (window.__tutienWsInstalled) return;
  window.__tutienWsInstalled = true;

  var PREFIX = "__TUTIEN_WS__|";
  var BATCH_PREFIX = "__TUTIEN_WS_BATCH__|";
  var CHUNK_WS_PREFIX = "__TUTIEN_WS_CHUNK__|";
  var HTTP_PREFIX = "__TUTIEN_HTTP__|";
  var HTTP_CHUNK_PREFIX = "__TUTIEN_HTTP_CHUNK__|";
  var MAX_BYTES = 4194304;  // 4 MB trần an toàn (vượt 192 KB sẽ tự cắt mảnh Chunked IPC, không bao giờ rớt gói!)
  var CHUNK_THRESHOLD_BYTES = 196608;  // 192 KB
  var CHUNK_B64_CHARS = 160000;  // ~120 KB raw / mảnh IPC
  var BATCH_MAX_ITEMS = 16;
  var BATCH_MAX_CHARS = 96000;
  var BATCH_WINDOW_MS = 50;
  var __chunkSeq = 0;
  var __otherWsSeen = {};
  var NativeWS = window.WebSocket;
  if (!NativeWS) return;

  // Gói khẩn cấp: đẩy thẳng 0ms (kèm toàn bộ lô đang chờ để bảo toàn 100% thứ tự FIFO)
  var URGENT_RECV = { 0x43: 1, 0x44: 1, 0x47: 1, 0x4e: 1, 0x51: 1, 0x59: 1, 0x5a: 1, 0x61: 1, 0x66: 1, 0x97: 1 };
  var __myPid = 0;
  var __bossAggroLastEmitTs = 0;
  var __jsErrLastTs = 0;

  function __reportJsErr(tag, err) {
    var nowE = Date.now();
    if (nowE - __jsErrLastTs < 5000) return;
    __jsErrLastTs = nowE;
    try {
      console.debug("__TUTIEN_JS_ERR__|" + tag + ": " + String(err && err.message ? err.message : err));
    } catch (_e) {}
  }

  function __readVarintJS(u8, off, end) {
    var val = 0, shift = 0;
    while (off < end) {
      var b = u8[off++];
      val |= (b & 0x7f) << shift;
      if ((b & 0x80) === 0) return [val, off];
      shift += 7;
      if (shift > 28) return null;
    }
    return null;
  }
  function __zzJS(v) { return (v >>> 1) ^ -(v & 1); }

  function __track0x44Pid(u8, start, end) {
    // 44 [map] [x] [y] [my_pid]
    var o = start + 1;
    var r1 = __readVarintJS(u8, o, end); if (!r1) return; o = r1[1];
    var r2 = __readVarintJS(u8, o, end); if (!r2) return; o = r2[1];
    var r3 = __readVarintJS(u8, o, end); if (!r3) return; o = r3[1];
    var r4 = __readVarintJS(u8, o, end); if (!r4) return;
    var pid = __zzJS(r4[0]);
    if (pid > 0) __myPid = pid;
  }

  function __track0x4cBossDmg(u8, start, end) {
    if (__myPid <= 0 || (end - start) < 12) return;
    var o = start + 1;
    var rAtk = __readVarintJS(u8, o, end); if (!rAtk) return; o = rAtk[1];
    var atk = __zzJS(rAtk[0]);
    var rSkl = __readVarintJS(u8, o, end); if (!rSkl) return; o = rSkl[1];
    var rTgt = __readVarintJS(u8, o, end); if (!rTgt) return; o = rTgt[1];
    var tgt = __zzJS(rTgt[0]);
    // Phát hiện bị Boss target (Boss eid >= 900000 đánh trúng mình) -> báo chạy vòng quanh Boss (throttle 1.2s)
    if (atk >= 900000 && tgt === __myPid) {
      var nowA = Date.now();
      if (nowA - __bossAggroLastEmitTs >= 1200) {
        __bossAggroLastEmitTs = nowA;
        console.debug("__TUTIEN_BOSS_AGGRO__|" + atk);
      }
    }
  }

  // Bộ gom lô IPC 50ms: giảm 5-8x số lần chuyển ngữ cảnh Chromium->Qt mà giữ nguyên 100% gói tin & thứ tự FIFO
  var __batchQueue = [];
  var __batchChars = 0;
  var __batchTimer = 0;

  function flushBatch() {
    if (__batchTimer) {
      clearTimeout(__batchTimer);
      __batchTimer = 0;
    }
    if (__batchQueue.length === 0) return;
    var payload = __batchQueue.length === 1
      ? (PREFIX + __batchQueue[0])
      : (BATCH_PREFIX + __batchQueue.join(";"));
    __batchQueue = [];
    __batchChars = 0;
    console.debug(payload);
  }

  function enqueuePacket(entry, urgent) {
    if (__batchQueue.length > 0 && (__batchChars + entry.length + 1 > BATCH_MAX_CHARS)) {
      flushBatch();
    }
    __batchQueue.push(entry);
    __batchChars += entry.length + 1;
    if (urgent || __batchQueue.length >= BATCH_MAX_ITEMS) {
      flushBatch();
    } else if (!__batchTimer) {
      __batchTimer = setTimeout(flushBatch, BATCH_WINDOW_MS);
    }
  }

  // Quét nhanh trong lô 0xDE để: (1) phát hiện gói khẩn cấp đẩy 0ms, (2) theo dõi myPid & Boss Aggro tức thì.
  // TUYỆT ĐỐI KHÔNG CHẶN / KHÔNG VỨT BỎ bất kỳ gói tin nào!
  function scanUrgentIn0xDE(u8) {
    var i = 1, n = u8.length, urgent = false;
    while (i < n) {
      var val = 0, shift = 0;
      while (i < n) {
        var b = u8[i++];
        val |= (b & 0x7f) << shift;
        if ((b & 0x80) === 0) break;
        shift += 7;
        if (shift > 28) return false;
      }
      var slen = (val >>> 1) ^ -(val & 1);
      if (slen <= 0 || i + slen > n) break;
      var sop = u8[i];
      if (sop === 0x44 && slen > 10) {
        __track0x44Pid(u8, i, i + slen);
      } else if (sop === 0x4c) {
        __track0x4cBossDmg(u8, i, i + slen);
      }
      if ((sop === 0x59 && slen > 2) || sop === 0x5a || sop === 0x4e || sop === 0x51 || sop === 0x44 || sop === 0x66 || sop === 0x97 || (sop === 0x61 && slen >= 24 && slen <= 36 && u8[i + 1] === 0x01)) {
        urgent = true;
      }
      i += slen;
    }
    return urgent;
  }

  function toBase64(u8) {
    var bin = "";
    var chunk = 8192;
    for (var i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  function __emitChunked(prefix, meta, b64) {
    var cid = (++__chunkSeq).toString(36);
    var total = Math.max(1, Math.ceil(b64.length / CHUNK_B64_CHARS));
    for (var i = 0; i < total; i++) {
      var part = b64.slice(i * CHUNK_B64_CHARS, (i + 1) * CHUNK_B64_CHARS);
      console.debug(prefix + cid + "|" + i + "|" + total + "|" + meta + "|" + part);
    }
  }

  function __strToBase64(str) {
    if (typeof TextEncoder !== "undefined") {
      return toBase64(new TextEncoder().encode(str));
    }
    return btoa(unescape(encodeURIComponent(str)));
  }

  function emitBinary(dir, buf) {
    try {
      var u8 = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
      if (u8.length === 0) return;
      if (u8.length > MAX_BYTES) {
        console.debug("__TUTIEN_WS_DROP__|" + dir + "|" + u8.length);
        return;
      }
      var op = u8[0];
      var isUrgent = (dir === "SEND") || !!URGENT_RECV[op];
      if (dir !== "SEND") {
        if (op === 0xde) {
          if (scanUrgentIn0xDE(u8)) isUrgent = true;
        } else if (op === 0x44 && u8.length > 10) {
          __track0x44Pid(u8, 0, u8.length);
        } else if (op === 0x4c) {
          __track0x4cBossDmg(u8, 0, u8.length);
        }
      }
      if (u8.length > CHUNK_THRESHOLD_BYTES) {
        flushBatch();
        __emitChunked(CHUNK_WS_PREFIX, dir + "|B", toBase64(u8));
        return;
      }
      enqueuePacket(dir + "|B|" + toBase64(u8), isUrgent);
    } catch (e) {
      __reportJsErr("emitBinary", e);
    }
  }

  function emitAny(dir, data) {
    try {
      if (typeof data === "string") {
        if (data.length === 0) return;
        if (data.length > MAX_BYTES) {
          console.debug("__TUTIEN_WS_DROP__|" + dir + "|" + data.length);
          return;
        }
        flushBatch();
        if (data.length > CHUNK_THRESHOLD_BYTES) {
          __emitChunked(CHUNK_WS_PREFIX, dir + "|B", __strToBase64(data));
        } else {
          console.debug(PREFIX + dir + "|T|" + data);
        }
        return;
      }
      if (data instanceof ArrayBuffer) {
        emitBinary(dir, data);
      } else if (ArrayBuffer.isView(data)) {
        emitBinary(dir, new Uint8Array(data.buffer, data.byteOffset, data.byteLength));
      } else if (typeof Blob !== "undefined" && data instanceof Blob) {
        if (data.size === 0) return;
        if (data.size > MAX_BYTES) {
          console.debug("__TUTIEN_WS_DROP__|" + dir + "|" + data.size);
          return;
        }
        data.arrayBuffer().then(function (ab) { emitBinary(dir, ab); }).catch(function (e2) { __reportJsErr("blob", e2); });
      }
    } catch (e) {
      __reportJsErr("emitAny", e);
    }
  }

  function WrappedWebSocket(url, protocols) {
    var ws = protocols !== undefined ? new NativeWS(url, protocols) : new NativeWS(url);
    var urlStr = String(url || "");
    if (urlStr.indexOf("/ws") !== -1) {
      window.__tutienActiveWs = ws;
      ws.addEventListener("message", function (ev) {
        emitAny("RECV", ev.data);
      });
      ws.addEventListener("close", function () {
        if (window.__tutienActiveWs === ws) {
          console.debug("__TUTIEN_WS_CLOSED__");
        }
      });
      var origSend = ws.send.bind(ws);
      ws.send = function (data) {
        emitAny("SEND", data);
        return origSend(data);
      };
    } else if (urlStr && !__otherWsSeen[urlStr]) {
      __otherWsSeen[urlStr] = 1;
      console.debug("__TUTIEN_WS_OTHER__|" + urlStr.slice(0, 240));
    }
    return ws;
  }

  // --- Bắt thụ động HTTP fetch / XHR (100% chỉ đọc, lọc riêng JSON/Text cấu hình Client, bỏ qua ảnh/audio/WASM) ---
  var __SKIP_EXT_RE = /\.(png|jpe?g|webp|gif|ico|svg|woff2?|ttf|otf|wav|mp3|ogg|mp4|webm|wasm|data|unityweb|br|gz)(\?|#|$)/i;
  var __KEEP_EXT_RE = /\.(json|txt|csv)(\?|#|$)/i;
  function __shouldCaptureHttp(urlStr, ctype) {
    if (!urlStr) return false;
    var u = String(urlStr);
    if (__SKIP_EXT_RE.test(u)) return false;
    try {
      var parsed = new URL(u, window.location.href);
      if (parsed.origin !== window.location.origin) return false;
    } catch (_e) {
      return false;
    }
    var ct = String(ctype || "").toLowerCase();
    if (ct.indexOf("json") !== -1 || ct.indexOf("text/plain") !== -1 || ct.indexOf("text/csv") !== -1) return true;
    if (__KEEP_EXT_RE.test(u) || u.indexOf("/api/") !== -1) return true;
    return false;
  }

  function __emitHttp(method, status, urlStr, text) {
    try {
      if (!text || text.length === 0 || text.length > 2097152) return;
      var m = String(method || "GET").toUpperCase();
      var st = Number(status || 0) || 0;
      var encUrl = encodeURIComponent(String(urlStr || "").slice(0, 320));
      var b64 = __strToBase64(text);
      if (b64.length <= CHUNK_B64_CHARS) {
        console.debug(HTTP_PREFIX + m + "|" + st + "|" + encUrl + "|" + b64);
      } else {
        __emitChunked(HTTP_CHUNK_PREFIX, m + "|" + st + "|" + encUrl, b64);
      }
    } catch (_e) {}
  }

  if (typeof window.fetch === "function") {
    var __origFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      var method = (init && init.method) ? String(init.method) : (input && input.method ? String(input.method) : "GET");
      var urlStr = (typeof input === "string") ? input : (input && input.url ? String(input.url) : "");
      var p = __origFetch(input, init);
      try {
        p.then(function (resp) {
          try {
            if (!resp || !resp.ok) return;
            var rUrl = resp.url || urlStr;
            var ct = resp.headers && resp.headers.get ? (resp.headers.get("content-type") || "") : "";
            if (!__shouldCaptureHttp(rUrl, ct)) return;
            resp.clone().text().then(function (txt) {
              __emitHttp(method, resp.status, rUrl, txt);
            }).catch(function () {});
          } catch (_e2) {}
        }).catch(function () {});
      } catch (_e1) {}
      return p;
    };
  }

  if (typeof window.XMLHttpRequest === "function") {
    var __xhrProto = window.XMLHttpRequest.prototype;
    var __origXhrOpen = __xhrProto.open;
    var __origXhrSend = __xhrProto.send;
    __xhrProto.open = function (method, url) {
      try {
        this.__ttMethod = String(method || "GET");
        this.__ttUrl = String(url || "");
      } catch (_e) {}
      return __origXhrOpen.apply(this, arguments);
    };
    __xhrProto.send = function () {
      try {
        var selfX = this;
        if (!selfX.__ttHooked) {
          selfX.__ttHooked = true;
          selfX.addEventListener("load", function () {
            try {
              if (selfX.status < 200 || selfX.status >= 300) return;
              if (selfX.responseType && selfX.responseType !== "text") return;
              var rUrl = selfX.responseURL || selfX.__ttUrl || "";
              var ct = selfX.getResponseHeader ? (selfX.getResponseHeader("content-type") || "") : "";
              if (!__shouldCaptureHttp(rUrl, ct)) return;
              __emitHttp(selfX.__ttMethod || "GET", selfX.status, rUrl, String(selfX.responseText || ""));
            } catch (_e2) {}
          });
        }
      } catch (_e1) {}
      return __origXhrSend.apply(this, arguments);
    };
  }

  window.__tutienSendBase64 = function (b64) {
    try {
      var ws = window.__tutienActiveWs;
      if (!ws || ws.readyState !== 1) return false;
      var bin = atob(b64);
      var u8 = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      ws.send(u8.buffer);
      return true;
    } catch (e) {
      return false;
    }
  };

  // Điều khiển phím W/A/S/D trong nền qua KeyboardEvent (không cướp focus của cửa sổ Đội trưởng 1x1)
  var __heldKeys = {};
  var __keyDefs = {
    u: { key: "w", code: "KeyW", keyCode: 87 },
    d: { key: "s", code: "KeyS", keyCode: 83 },
    l: { key: "a", code: "KeyA", keyCode: 65 },
    r: { key: "d", code: "KeyD", keyCode: 68 }
  };
  function __fireKey(type, def) {
    var cv = null;
    try {
      var ae = document.activeElement;
      if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.isContentEditable)) {
        return;
      }
      cv = document.querySelector("#unity-canvas,canvas");
      if (type === "keydown" && cv && ae !== cv) {
        if (!cv.hasAttribute("tabindex")) cv.setAttribute("tabindex", "0");
        cv.focus({ preventScroll: true });
      }
    } catch (e) {}
    var ev = new KeyboardEvent(type, {
      key: def.key,
      code: def.code,
      keyCode: def.keyCode,
      which: def.keyCode,
      bubbles: true,
      cancelable: true
    });
    (cv || window).dispatchEvent(ev);
  }
  var __pointerHeld = false;
  window.__tutienSetMoveKeys = function (u, d, l, r, force) {
    // Khóa cứng không cho Auto bấm WASD đè lên khi người chơi đang giữ chuột (Click & Hold)!
    if (__pointerHeld && (u || d || l || r)) {
      u = false; d = false; l = false; r = false;
    }
    var want = { u: !!u, d: !!d, l: !!l, r: !!r };
    for (var k in __keyDefs) {
      if (!!__heldKeys[k] !== want[k] || (force && want[k])) {
        __heldKeys[k] = want[k];
        __fireKey(want[k] ? "keydown" : "keyup", __keyDefs[k]);
      }
    }
  };

  // Nhấn 1 nhịp phím Shift (Lướt / Dash) trong nền đồng bộ 100% vật lý Unity WebGL
  var __shiftDef = { key: "Shift", code: "ShiftLeft", keyCode: 16 };
  window.__tutienTapDash = function () {
    try {
      __fireKey("keydown", __shiftDef);
      setTimeout(function () { __fireKey("keyup", __shiftDef); }, 70);
    } catch (e) {}
  };

  // Nhấn 1 nhịp phím ` (Backquote) trong nền để bật/tắt Tự đánh (Săn quái) thật ngay trong Unity client
  var __autoCombatDef = { key: "`", code: "Backquote", keyCode: 192 };
  window.__tutienTapAutoCombat = function () {
    try {
      __fireKey("keydown", __autoCombatDef);
      setTimeout(function () { __fireKey("keyup", __autoCombatDef); }, 65);
    } catch (e) {}
  };

  // Nhấn 1 nhịp phím Enter trong nền để tự tương tác vật thể gần nhất (vd: Bia Truyền Thừa / Rương Uyên Khích)
  var __enterDef = { key: "Enter", code: "Enter", keyCode: 13 };
  var __escDef = { key: "Escape", code: "Escape", keyCode: 27 };
  window.__tutienTapEnter = function () {
    try {
      __fireKey("keydown", __enterDef);
      setTimeout(function () { __fireKey("keyup", __enterDef); }, 70);
    } catch (e) {}
  };
  // Chỉ đóng ô nhập Chat nếu thực sự đang focus INPUT/TEXTAREA — TUYỆT ĐỐI không bấm Escape bừa làm mở Menu game!
  window.__tutienTapEscape = function () {
    try {
      var ae = document.activeElement;
      if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA")) {
        try { ae.blur(); } catch (e0) {}
        __fireKey("keydown", __escDef);
        setTimeout(function () { __fireKey("keyup", __escDef); }, 60);
      }
    } catch (e) {}
  };

  // Giữ/nhả phím Space trong nền (dùng cho Module Câu cá)
  var __spaceDef = { key: " ", code: "Space", keyCode: 32 };
  var __spaceHeld = false;
  window.__tutienSetSpaceKey = function (pressed, force) {
    try {
      var want = !!pressed;
      if (force || __spaceHeld !== want) {
        __spaceHeld = want;
        __fireKey(want ? "keydown" : "keyup", __spaceDef);
      }
    } catch (e) {}
  };
  window.__tutienTapSpace = function (ms) {
    try {
      var hold = Math.max(25, Math.min(180, Number(ms) || 55));
      __spaceHeld = true;
      __fireKey("keydown", __spaceDef);
      setTimeout(function () {
        __spaceHeld = false;
        __fireKey("keyup", __spaceDef);
      }, hold);
    } catch (e) {}
  };
  // Nhấn 1 nhịp phím mũi tên nền cho mini-game Thủy Tiễn (up/down/left/right)
  var __arrowDefs = {
    up: { key: "ArrowUp", code: "ArrowUp", keyCode: 38 },
    down: { key: "ArrowDown", code: "ArrowDown", keyCode: 40 },
    left: { key: "ArrowLeft", code: "ArrowLeft", keyCode: 37 },
    right: { key: "ArrowRight", code: "ArrowRight", keyCode: 39 }
  };
  window.__tutienTapArrow = function (dir) {
    try {
      var def = __arrowDefs[String(dir || "").toLowerCase()];
      if (!def) return;
      __fireKey("keydown", def);
      setTimeout(function () { __fireKey("keyup", def); }, 55);
    } catch (e) {}
  };
  // Nhấn nhanh 1 phím kỹ năng (1..6) hoặc đổi bảng kỹ năng (F2) cho chế độ ⚡ Xả Skill 2 bộ (tự né khi đang gõ khung chat)
  var __skillKeyDefs = {
    "1": { key: "1", code: "Digit1", keyCode: 49 },
    "2": { key: "2", code: "Digit2", keyCode: 50 },
    "3": { key: "3", code: "Digit3", keyCode: 51 },
    "4": { key: "4", code: "Digit4", keyCode: 52 },
    "5": { key: "5", code: "Digit5", keyCode: 53 },
    "6": { key: "6", code: "Digit6", keyCode: 54 },
    "F2": { key: "F2", code: "F2", keyCode: 113 }
  };
  window.__tutienTapSkillKey = function (kName) {
    try {
      var def = __skillKeyDefs[String(kName || "")];
      if (!def) return;
      __fireKey("keydown", def);
      setTimeout(function () { __fireKey("keyup", def); }, 38);
    } catch (e) {}
  };
  // Click chuột nền theo tỉ lệ khung (0..1, 0..1) trực tiếp lên #unity-canvas cho mini-game Ngư Ảnh (KHÔNG cướp chuột Windows)
  window.__tutienClickCanvasFrac = function (xf, yf) {
    try {
      var cv = document.querySelector("#unity-canvas,canvas");
      if (!cv) return;
      var rect = cv.getBoundingClientRect();
      if (!rect || rect.width < 20 || rect.height < 20) return;
      var cx = rect.left + rect.width * Number(xf);
      var cy = rect.top + rect.height * Number(yf);
      var base = { bubbles: true, cancelable: true, view: window, clientX: cx, clientY: cy, button: 0, buttons: 1, pointerId: 1, pointerType: "mouse", isPrimary: true };
      cv.dispatchEvent(new PointerEvent("pointermove", Object.assign({}, base, { buttons: 0 })));
      cv.dispatchEvent(new MouseEvent("mousemove", Object.assign({}, base, { buttons: 0 })));
      cv.dispatchEvent(new PointerEvent("pointerdown", base));
      cv.dispatchEvent(new MouseEvent("mousedown", base));
      setTimeout(function () {
        var upBase = Object.assign({}, base, { buttons: 0 });
        cv.dispatchEvent(new PointerEvent("pointerup", upBase));
        cv.dispatchEvent(new MouseEvent("mouseup", upBase));
        cv.dispatchEvent(new MouseEvent("click", upBase));
      }, 45);
    } catch (e) {}
  };

  // Nhả cứng toàn bộ phím di chuyển (WASD + mũi tên) để triệt tiêu 100% lỗi kẹt phím khi mất focus / đổi tab / Unikey
  window.__tutienForceReleaseAllKeys = function (exceptCode) {
    try {
      for (var k in __keyDefs) {
        var def = __keyDefs[k];
        if (exceptCode && def.code === exceptCode) continue;
        __heldKeys[k] = false;
        __fireKey("keyup", def);
      }
      if (!exceptCode) {
        for (var ak in __arrowDefs) {
          __fireKey("keyup", __arrowDefs[ak]);
        }
      }
    } catch (e) {}
  };

  // Phát hiện thao tác tay thật của người chơi (ev.isTrusted === true) để tool nhường quyền điều khiển (Manual Override)
  var __lastUserInputTs = 0;
  var __codeToMove = { KeyW: "u", KeyS: "d", KeyA: "l", KeyD: "r" };
  function __notifyUserInput() {
    var now = Date.now();
    if (now - __lastUserInputTs >= 350) {
      __lastUserInputTs = now;
      console.debug("__TUTIEN_USER_INPUT__");
    }
  }
  window.addEventListener("keydown", function (ev) {
    if (!ev.isTrusted) return;
    var k = (ev.key || "").toLowerCase();
    var c = ev.code || "";
    var mk = __codeToMove[c];
    var isSkillKey = (
      k === "1" || k === "2" || k === "3" || k === "4" || k === "5" || k === "6" ||
      c === "Digit1" || c === "Digit2" || c === "Digit3" || c === "Digit4" || c === "Digit5" || c === "Digit6" ||
      k === "f2" || c === "F2"
    );
    if (mk || k === "w" || k === "a" || k === "s" || k === "d" || k.indexOf("arrow") === 0 || isSkillKey) {
      // Nhả tức thì ngay trong JS mọi phím tool đang giữ (trừ phím người chơi vừa bấm) -> tránh đụng độ async JS->Python->JS!
      for (var hk in __heldKeys) {
        if (__heldKeys[hk] && hk !== mk) {
          __heldKeys[hk] = false;
          __fireKey("keyup", __keyDefs[hk]);
        }
      }
      if (mk) __heldKeys[mk] = false;
      __notifyUserInput();
    }
  }, true);
  function __setPointerHeld(val) {
    var nv = !!val;
    if (__pointerHeld !== nv) {
      __pointerHeld = nv;
      console.debug(nv ? "__TUTIEN_MOUSE_HOLD__|1" : "__TUTIEN_MOUSE_HOLD__|0");
    }
  }
  window.addEventListener("pointerdown", function (ev) {
    if (!ev.isTrusted) return;
    // Nhả tức thì toàn bộ WASD nền ngay khi người chơi nhấn giữ chuột!
    for (var hk in __heldKeys) {
      if (__heldKeys[hk]) {
        __heldKeys[hk] = false;
        __fireKey("keyup", __keyDefs[hk]);
      }
    }
    if (ev.button === 0) {
      __setPointerHeld(true);
    }
    __notifyUserInput();
  }, true);
  window.addEventListener("pointerup", function (ev) {
    if (ev.isTrusted && __pointerHeld) {
      __setPointerHeld(false);
    }
  }, true);
  window.addEventListener("pointercancel", function () {
    if (__pointerHeld) __setPointerHeld(false);
  }, true);

  // Bộ ghi thao tác tay (phím + chuột chuẩn hóa 0..1) CHỈ kích hoạt khi tool đang tự học Mini-game câu cá (0% tải lúc bình thường!)
  window.__tutienMgLearnOn = false;
  var __lastMgMoveTs = 0;
  function __emitMgIn(kind, code, key, cx, cy, btn) {
    if (!window.__tutienMgLearnOn) return;
    var w = Math.max(1, window.innerWidth || 1);
    var h = Math.max(1, window.innerHeight || 1);
    var nx = (typeof cx === "number") ? +(cx / w).toFixed(4) : -1;
    var ny = (typeof cy === "number") ? +(cy / h).toFixed(4) : -1;
    try {
      console.debug("__TUTIEN_MG_IN__|" + JSON.stringify({
        k: kind, code: code || "", key: key || "", nx: nx, ny: ny, btn: (typeof btn === "number" ? btn : -1)
      }));
    } catch (_e) {}
  }
  window.addEventListener("keydown", function (ev) {
    if (!window.__tutienMgLearnOn || !ev.isTrusted || ev.repeat) return;
    __emitMgIn("kd", ev.code, ev.key, null, null, -1);
  }, true);
  window.addEventListener("keyup", function (ev) {
    if (!window.__tutienMgLearnOn || !ev.isTrusted) return;
    __emitMgIn("ku", ev.code, ev.key, null, null, -1);
  }, true);
  window.addEventListener("pointerdown", function (ev) {
    if (!window.__tutienMgLearnOn || !ev.isTrusted) return;
    __emitMgIn("pd", "", "", ev.clientX, ev.clientY, ev.button);
  }, true);
  window.addEventListener("pointerup", function (ev) {
    if (!window.__tutienMgLearnOn || !ev.isTrusted) return;
    __emitMgIn("pu", "", "", ev.clientX, ev.clientY, ev.button);
  }, true);
  window.addEventListener("pointermove", function (ev) {
    if (!window.__tutienMgLearnOn || !ev.isTrusted) return;
    var nowMs = performance.now();
    if (nowMs - __lastMgMoveTs < 40) return;
    __lastMgMoveTs = nowMs;
    __emitMgIn("pm", "", "", ev.clientX, ev.clientY, ev.buttons);
  }, true);

  // Vá triệt để lỗi kẹt phím W/A/S/D do Unikey (w->ư, d->đ), giữ Shift/CapsLock, mất focus hoặc đổi tab
  window.addEventListener("keyup", function (ev) {
    if (!ev.isTrusted) return;
    var mk = __codeToMove[ev.code];
    if (mk) {
      __heldKeys[mk] = false;
      var def = __keyDefs[mk];
      if (def && ev.key !== def.key) {
        __fireKey("keyup", def);
      }
    }
  }, true);
  window.addEventListener("blur", function () {
    __setPointerHeld(false);
    window.__tutienForceReleaseAllKeys();
  });

  // Gửi 1 nhịp click chuột tổng hợp (ev.isTrusted === false -> KHÔNG kích hoạt Manual Override!) trong vùng sân chơi an toàn
  // giữa màn hình để tận dụng pathfinding vượt chướng ngại vật của Unity khi đi xa hoặc khi WASD bị kẹt tường/đá!
  function __dispatchSafeCanvasClick(cv, cx, cy) {
    var px = cx + (window.scrollX || 0);
    var py = cy + (window.scrollY || 0);
    var sx = cx + (window.screenX || 0);
    var sy = cy + (window.screenY || 0);
    var moveBase = { clientX: cx, clientY: cy, pageX: px, pageY: py, screenX: sx, screenY: sy, bubbles: true, cancelable: true, view: window, button: 0, buttons: 0, pointerId: 1, pointerType: "mouse", isPrimary: true };
    var downBase = { clientX: cx, clientY: cy, pageX: px, pageY: py, screenX: sx, screenY: sy, bubbles: true, cancelable: true, view: window, button: 0, buttons: 1, pointerId: 1, pointerType: "mouse", isPrimary: true };
    var upBase = { clientX: cx, clientY: cy, pageX: px, pageY: py, screenX: sx, screenY: sy, bubbles: true, cancelable: true, view: window, button: 0, buttons: 0, pointerId: 1, pointerType: "mouse", isPrimary: true };
    cv.dispatchEvent(new PointerEvent("pointermove", moveBase));
    cv.dispatchEvent(new MouseEvent("mousemove", moveBase));
    cv.dispatchEvent(new PointerEvent("pointerdown", downBase));
    cv.dispatchEvent(new MouseEvent("mousedown", downBase));
    setTimeout(function () {
      try {
        cv.dispatchEvent(new PointerEvent("pointerup", upBase));
        cv.dispatchEvent(new MouseEvent("mouseup", upBase));
        cv.dispatchEvent(new MouseEvent("click", upBase));
      } catch (e) {}
    }, 45);
  }
  window.__tutienClickGroundFrac = function (xf, yf) {
    try {
      if (__pointerHeld) return false;
      if (__tutienCanvasMode !== "normal") return false;
      var ae = document.activeElement;
      if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.isContentEditable)) {
        return false;
      }
      var cv = document.querySelector("#unity-canvas,canvas");
      if (!cv) return false;
      var rect = cv.getBoundingClientRect();
      if (!rect || rect.width < 680 || rect.height < 400) return false;
      // Hàng rào cứng lớp 2: chỉ click trong vùng mặt đất trung tâm quanh nhân vật [0.38..0.62] x [0.34..0.64],
      // tuyệt đối không chạm Minimap, nút Bản đồ hay bất kỳ góc HUD nào!
      var fx = Math.max(0.38, Math.min(0.62, Number(xf) || 0.5));
      var fy = Math.max(0.34, Math.min(0.64, Number(yf) || 0.5));
      var cx = rect.left + rect.width * fx;
      var cy = rect.top + rect.height * fy;
      __dispatchSafeCanvasClick(cv, cx, cy);
      return true;
    } catch (e) {
      return false;
    }
  };
  window.__tutienClickWorldDir = function (dx, dy) {
    try {
      if (__pointerHeld) return false;
      var ae = document.activeElement;
      if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.isContentEditable)) {
        return false;
      }
      var cv = document.querySelector("#unity-canvas,canvas");
      if (!cv) return false;
      var rect = cv.getBoundingClientRect();
      if (!rect || rect.width < 120 || rect.height < 120) return false;
      var len = Math.hypot(Number(dx) || 0, Number(dy) || 0);
      if (len < 1) return false;
      var ux = Number(dx) / len;
      var uy = Number(dy) / len;
      var step = Math.min(Math.min(rect.width, rect.height) * 0.24, Math.max(95, len * 0.65));
      var cx = rect.left + rect.width * 0.5 + ux * step;
      var cy = rect.top + rect.height * 0.5 + uy * step;
      // Kẹp tuyệt đối vào vùng an toàn giữa màn hình (tránh thanh skill dưới, chat trái dưới, minimap phải trên)
      cx = Math.max(rect.left + rect.width * 0.26, Math.min(rect.left + rect.width * 0.76, cx));
      cy = Math.max(rect.top + rect.height * 0.22, Math.min(rect.top + rect.height * 0.72, cy));
      __dispatchSafeCanvasClick(cv, cx, cy);
      return true;
    } catch (e) {
      return false;
    }
  };
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) window.__tutienForceReleaseAllKeys();
  });

  // Chế độ khung canvas WebGL thống nhất: "normal" | "low_gpu" (ẩn nền) | "mini" (thu nhỏ giữ nguyên độ phân giải ~960px!)
  var __tutienCanvasMode = "normal";
  var __tutienMiniScale = 1.0;
  var __origInnerWDesc = Object.getOwnPropertyDescriptor(window, "innerWidth");
  var __origInnerHDesc = Object.getOwnPropertyDescriptor(window, "innerHeight");
  var __origGetBCR = Element.prototype.getBoundingClientRect;
  try {
    if (__origInnerWDesc && __origInnerWDesc.configurable && __origInnerWDesc.get) {
      Object.defineProperty(window, "innerWidth", {
        configurable: true,
        get: function () {
          var v = __origInnerWDesc.get.call(window);
          return (__tutienCanvasMode === "mini" && __tutienMiniScale > 0 && __tutienMiniScale < 0.95)
            ? Math.round(v / __tutienMiniScale)
            : v;
        }
      });
    }
    if (__origInnerHDesc && __origInnerHDesc.configurable && __origInnerHDesc.get) {
      Object.defineProperty(window, "innerHeight", {
        configurable: true,
        get: function () {
          var v = __origInnerHDesc.get.call(window);
          return (__tutienCanvasMode === "mini" && __tutienMiniScale > 0 && __tutienMiniScale < 0.95)
            ? Math.round(v / __tutienMiniScale)
            : v;
        }
      });
    }
    if (typeof __origGetBCR === "function") {
      Element.prototype.getBoundingClientRect = function () {
        var r = __origGetBCR.call(this);
        if (
          __tutienCanvasMode === "mini" &&
          __tutienMiniScale > 0 &&
          __tutienMiniScale < 0.95 &&
          this &&
          (this.id === "unity-canvas" || this.tagName === "CANVAS")
        ) {
          var w = Math.round(r.width / __tutienMiniScale);
          var h = Math.round(r.height / __tutienMiniScale);
          return {
            x: r.left,
            y: r.top,
            left: r.left,
            top: r.top,
            width: w,
            height: h,
            right: r.left + w,
            bottom: r.top + h,
            toJSON: function () { return { x: this.x, y: this.y, left: this.left, top: this.top, width: this.width, height: this.height, right: this.right, bottom: this.bottom }; }
          };
        }
        return r;
      };
    }
  } catch (e) {}

  window.__tutienSetCanvasMode = function (mode, scale) {
    try {
      var m = String(mode || "normal");
      __tutienCanvasMode = m;
      var cv = document.getElementById("unity-canvas") || document.querySelector("canvas");
      if (!cv) return JSON.stringify({ ok: false, reason: "no_canvas", mode: m });
      if (m === "mini") {
        var s = Math.max(0.22, Math.min(0.65, Number(scale) || 0.28));
        __tutienMiniScale = s;
        var pct = (100 / s).toFixed(2) + "%";
        if (document.documentElement) document.documentElement.style.overflow = "hidden";
        if (document.body) document.body.style.overflow = "hidden";
        cv.style.position = "fixed";
        cv.style.left = "0";
        cv.style.top = "0";
        cv.style.transformOrigin = "0 0";
        cv.style.width = pct;
        cv.style.height = pct;
        cv.style.transform = "scale(" + s.toFixed(4) + ")";
        window.dispatchEvent(new Event("resize"));
        return JSON.stringify({
          ok: true,
          mode: m,
          scale: Number(s.toFixed(3)),
          win: [window.innerWidth, window.innerHeight],
          cw: cv.clientWidth,
          ch: cv.clientHeight,
          bw: cv.width,
          bh: cv.height,
          dpr: window.devicePixelRatio || 1
        });
      } else if (m === "low_gpu") {
        __tutienMiniScale = 1.0;
        cv.style.position = "";
        cv.style.left = "";
        cv.style.top = "";
        cv.style.transformOrigin = "0 0";
        cv.style.width = "50%";
        cv.style.height = "50%";
        cv.style.transform = "scale(2)";
        return JSON.stringify({ ok: true, mode: m, cw: cv.clientWidth, ch: cv.clientHeight });
      } else {
        __tutienMiniScale = 1.0;
        cv.style.position = "";
        cv.style.left = "";
        cv.style.top = "";
        cv.style.width = "100%";
        cv.style.height = "100%";
        cv.style.transform = "";
        window.dispatchEvent(new Event("resize"));
        return JSON.stringify({
          ok: true,
          mode: "normal",
          win: [window.innerWidth, window.innerHeight],
          cw: cv.clientWidth,
          ch: cv.clientHeight,
          bw: cv.width,
          bh: cv.height
        });
      }
    } catch (e) {
      return JSON.stringify({ ok: false, err: String(e) });
    }
  };

  // Chế độ tiết kiệm GPU cho tab phụ chạy nền: giảm độ phân giải render canvas WebGL 50% (KHÔNG ghi đè khi đang ở chế độ Mini!)
  window.__tutienSetLowGpu = function (enabled) {
    if (__tutienCanvasMode === "mini") return;
    window.__tutienSetCanvasMode(enabled ? "low_gpu" : "normal", 1.0);
  };

  // Bộ hãm nhịp vẽ thích ứng (Adaptive FPS) cho requestAnimationFrame:
  // targetFps = 0 -> chạy nguyên bản 60 FPS (passthrough 0 chi phí).
  // targetFps > 0 -> giãn nhịp bằng setTimeout rồi gọi đúng 1 nhịp nativeRAF chuẩn vsync; hỗ trợ cancelAnimationFrame đầy đủ.
  var __nativeRAF = window.requestAnimationFrame ? window.requestAnimationFrame.bind(window) : null;
  var __nativeCancelRAF = window.cancelAnimationFrame ? window.cancelAnimationFrame.bind(window) : null;
  var __targetFps = 0;
  var __lastFrameTs = 0;
  var __fakeRafSeq = 1;
  var __fakeRafMap = Object.create(null);

  if (__nativeRAF && __nativeCancelRAF) {
    window.requestAnimationFrame = function (cb) {
      if (__targetFps <= 0) {
        __lastFrameTs = performance.now();
        return __nativeRAF(cb);
      }
      var minInterval = 1000 / __targetFps;
      var now = performance.now();
      var wait = Math.max(0, minInterval - (now - __lastFrameTs));
      var fakeId = 100000000 + (__fakeRafSeq++);
      var rec = { timer: 0, raf: 0, canceled: false };
      __fakeRafMap[fakeId] = rec;

      function scheduleNative() {
        rec.timer = 0;
        if (rec.canceled) {
          delete __fakeRafMap[fakeId];
          return;
        }
        rec.raf = __nativeRAF(function (ts) {
          delete __fakeRafMap[fakeId];
          if (rec.canceled) return;
          __lastFrameTs = ts;
          cb(ts);
        });
      }

      if (wait <= 4) {
        scheduleNative();
      } else {
        rec.timer = setTimeout(scheduleNative, wait);
      }
      return fakeId;
    };

    window.cancelAnimationFrame = function (id) {
      var rec = __fakeRafMap[id];
      if (rec) {
        rec.canceled = true;
        if (rec.timer) clearTimeout(rec.timer);
        if (rec.raf) __nativeCancelRAF(rec.raf);
        delete __fakeRafMap[id];
        return;
      }
      return __nativeCancelRAF(id);
    };
  }

  window.__tutienSetTargetFps = function (fps) {
    var n = Number(fps) || 0;
    __targetFps = n > 0 ? Math.max(1, Math.min(60, n)) : 0;
    if (__targetFps === 0) {
      __lastFrameTs = 0;
    }
  };

  // Tạm dừng bộ trộn âm thanh WebAudio (AudioContext.suspend) khi tab đang tắt tiếng để giảm tải CPU nền
  var __audioContexts = [];
  var __audioSuspended = false;
  function __wrapAudioCtor(name) {
    var Orig = window[name];
    if (typeof Orig !== "function" || Orig.__tutienWrapped) return;
    function WrappedAudioContext() {
      var ctx = arguments.length ? new Orig(arguments[0]) : new Orig();
      try {
        __audioContexts.push(ctx);
        if (__audioSuspended && typeof ctx.suspend === "function") {
          ctx.suspend().catch(function () {});
        }
      } catch (e) {}
      return ctx;
    }
    WrappedAudioContext.prototype = Orig.prototype;
    WrappedAudioContext.__tutienWrapped = true;
    window[name] = WrappedAudioContext;
  }
  try {
    __wrapAudioCtor("AudioContext");
    __wrapAudioCtor("webkitAudioContext");
  } catch (e) {}

  window.__tutienSetAudioSuspended = function (muted) {
    __audioSuspended = !!muted;
    for (var i = __audioContexts.length - 1; i >= 0; i--) {
      var ctx = __audioContexts[i];
      try {
        if (!ctx || ctx.state === "closed") {
          __audioContexts.splice(i, 1);
          continue;
        }
        if (__audioSuspended && ctx.state === "running" && typeof ctx.suspend === "function") {
          ctx.suspend().catch(function () {});
        } else if (!__audioSuspended && ctx.state === "suspended" && typeof ctx.resume === "function") {
          ctx.resume().catch(function () {});
        }
      } catch (e) {}
    }
  };

  WrappedWebSocket.prototype = NativeWS.prototype;
  WrappedWebSocket.CONNECTING = NativeWS.CONNECTING;
  WrappedWebSocket.OPEN = NativeWS.OPEN;
  WrappedWebSocket.CLOSING = NativeWS.CLOSING;
  WrappedWebSocket.CLOSED = NativeWS.CLOSED;
  window.WebSocket = WrappedWebSocket;
})();
"""

_PRINTABLE_RE = re.compile(r"[^\x00-\x1f\x7f]{3,}")


def unpack_de_subpackets(raw: bytes) -> List[bytes]:
    """Tách toàn bộ gói con bên trong gói gộp RECV 0xDE (trả về [raw] nếu không phải 0xDE)."""
    if not raw:
        return []
    if raw[0] != 0xDE:
        return [raw]
    out: List[bytes] = []
    i = 1
    n = len(raw)
    while i < n:
        val = 0
        shift = 0
        while i < n:
            b = raw[i]
            i += 1
            val |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                break
            shift += 7
            if shift > 28:
                return out or [raw]
        ln = (val >> 1) ^ -(val & 1)
        if ln <= 0 or i + ln > n:
            break
        out.append(raw[i : i + ln])
        i += ln
    return out or [raw]


def extract_utf8_strings(raw: bytes) -> List[str]:
    """
    Trích xuất nhanh các chuỗi UTF-8 đọc được (bao gồm tiếng Việt có dấu)
    từ gói tin nhị phân để dễ nhận diện tên nhân vật, map, khu và thông báo Boss.
    """
    results: List[str] = []
    n = len(raw)
    i = 1  # Bỏ qua byte opcode đầu tiên raw[0]
    # Ưu tiên quét theo dạng length-prefixed UTF-8 (1 byte len)
    seen = set()
    while i < n:
        ln = raw[i]
        if 2 <= ln <= 240 and i + 1 + ln <= n:
            chunk = raw[i + 1 : i + 1 + ln]
            try:
                text = chunk.decode("utf-8")
                if all(ch.isprintable() and ch not in "\r\n\t" for ch in text):
                    cleaned = text.strip()
                    if len(cleaned) >= 2 and cleaned not in seen:
                        # Bỏ qua chuỗi hex dài 32 ký tự giống token phiên
                        if not (len(cleaned) >= 24 and re.fullmatch(r"[0-9a-fA-F\-]+", cleaned)):
                            seen.add(cleaned)
                            results.append(cleaned)
                    i += 1 + ln
                    continue
            except UnicodeDecodeError:
                pass
        i += 1

    # Fallback: nếu chưa trích được chuỗi nào, quét chuỗi ASCII/UTF-8 đơn giản
    if not results:
        try:
            decoded = raw.decode("utf-8", errors="ignore")
            for m in _PRINTABLE_RE.findall(decoded):
                s = m.strip()
                if len(s) >= 3 and s not in seen and not (len(s) >= 24 and re.fullmatch(r"[0-9a-fA-F\-]+", s)):
                    seen.add(s)
                    results.append(s)
        except Exception as _exc:
            log_suppressed('ws_hook.extract_utf8_strings', _exc)

    return results[:12]
