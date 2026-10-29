/**
 * Jarvis Connector - DOM operations.
 *
 * Not a content script: background.js loads this file with importScripts() and
 * injects `jarvisDom` into pages via chrome.scripting.executeScript. The function
 * must stay self-contained (it is serialized), so every helper lives inside it.
 *
 * Returns {ok: true, result} or {ok: false, error}.
 */
function jarvisDom(op, p) {
  p = p || {};

  const MAX_ELEMENTS = 80;
  const INTERACTIVE = [
    "a[href]", "button", "input:not([type=hidden])", "textarea", "select",
    "[role=button]", "[role=link]", "[role=tab]", "[role=menuitem]",
    "[role=checkbox]", "[role=option]",
    "[contenteditable='']", "[contenteditable=true]", "[onclick]",
  ].join(",");

  const fail = (error) => ({ ok: false, error });
  const succeed = (result) => ({ ok: true, result });
  const clean = (s, n) => (s || "").replace(/\s+/g, " ").trim().slice(0, n);

  function isVisible(el) {
    if (typeof el.checkVisibility === "function") {
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    } else {
      const st = getComputedStyle(el);
      if (st.visibility === "hidden" || st.display === "none" || st.opacity === "0") return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function nearViewport(el) {
    const r = el.getBoundingClientRect();
    return r.bottom >= -150 && r.top <= innerHeight + 300 && r.right >= 0 && r.left <= innerWidth;
  }

  /** Resolve the target element from {ref} or {selector, index}; null params -> focused element. */
  function findTarget() {
    if (p.ref !== undefined && p.ref !== null) {
      const el = document.querySelector('[data-jarvis-ref="' + String(p.ref).replace(/"/g, "") + '"]');
      return el ? { el } : { error: "Element ref " + p.ref + " not found. Call get_page again to refresh refs." };
    }
    if (p.selector) {
      let list;
      try {
        list = document.querySelectorAll(p.selector);
      } catch (e) {
        return { error: "Invalid selector: " + p.selector };
      }
      const idx = Number.isInteger(p.index) ? p.index : 0;
      return list[idx]
        ? { el: list[idx] }
        : { error: "No element matches selector '" + p.selector + "' at index " + idx + " (" + list.length + " found)." };
    }
    return { error: "Provide 'ref' or 'selector'." };
  }

  function describe(el) {
    return {
      tag: el.tagName.toLowerCase(),
      text: clean(el.innerText || el.value || el.getAttribute("aria-label"), 60),
    };
  }

  function fireKey(el, key, extra) {
    const codes = {
      Enter: 13, Escape: 27, Tab: 9, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39,
      Backspace: 8, Delete: 46, " ": 32, Home: 36, End: 35, PageUp: 33, PageDown: 34,
    };
    const keyCode = codes[key] || (key.length === 1 ? key.toUpperCase().charCodeAt(0) : 0);
    const code = key.length === 1
      ? (/[a-z]/i.test(key) ? "Key" + key.toUpperCase() : key === " " ? "Space" : "")
      : key;
    const init = Object.assign(
      { key, code, keyCode, which: keyCode, bubbles: true, cancelable: true, composed: true },
      extra || {}
    );
    const down = new KeyboardEvent("keydown", init);
    el.dispatchEvent(down);
    if (key === "Enter" || key.length === 1) el.dispatchEvent(new KeyboardEvent("keypress", init));
    el.dispatchEvent(new KeyboardEvent("keyup", init));
    return down.defaultPrevented;
  }

  function scrollInfo() {
    const root = document.scrollingElement || document.documentElement;
    return {
      scrollY: Math.round(root.scrollTop),
      scrollHeight: root.scrollHeight,
      viewportHeight: innerHeight,
      atTop: root.scrollTop <= 0,
      atBottom: root.scrollTop + innerHeight >= root.scrollHeight - 2,
    };
  }

  // ---------------------------------------------------------------- ops

  function getPage() {
    document.querySelectorAll("[data-jarvis-ref]").forEach((e) => e.removeAttribute("data-jarvis-ref"));
    const elements = [];
    for (const el of document.querySelectorAll(INTERACTIVE)) {
      if (elements.length >= MAX_ELEMENTS) break;
      if (!nearViewport(el) || !isVisible(el)) continue;
      const tag = el.tagName.toLowerCase();
      const isField = tag === "input" || tag === "textarea" || tag === "select";
      const text = isField ? "" : clean(el.innerText || el.textContent, 80);
      let label = el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("alt") || "";
      if (!label && el.labels && el.labels.length) label = el.labels[0].innerText;
      label = clean(label, 80);
      const placeholder = clean(el.getAttribute("placeholder"), 80);
      const href = tag === "a" ? clean(el.href, 200) : "";
      if (!isField && !text && !label && !href && !el.isContentEditable) continue;

      const ref = elements.length + 1;
      el.setAttribute("data-jarvis-ref", String(ref));
      const item = { ref, tag };
      const role = el.getAttribute("role");
      const type = tag === "input" ? el.type : "";
      let value = "";
      if (isField && type !== "password") value = clean(el.value, 80);
      else if (el.isContentEditable) value = clean(el.innerText, 80);
      if (role) item.role = role;
      if (text) item.text = text;
      if (label) item.label = label;
      if (placeholder) item.placeholder = placeholder;
      if (href) item.href = href;
      if (type) item.type = type;
      if (value) item.value = value;
      if (el.isContentEditable && !item.role) item.role = "textbox";
      elements.push(item);
    }
    const body = document.body ? document.body.innerText || "" : "";
    return succeed({
      url: location.href,
      title: document.title,
      elements,
      text_excerpt: body.replace(/\n{3,}/g, "\n\n").trim().slice(0, 1500),
    });
  }

  function click() {
    const t = findTarget();
    if (t.error) return fail(t.error);
    const el = t.el;
    el.scrollIntoView({ block: "center", inline: "center" });
    const r = el.getBoundingClientRect();
    const o = {
      bubbles: true, cancelable: true, composed: true, view: window, button: 0,
      clientX: r.left + r.width / 2, clientY: r.top + r.height / 2,
    };
    for (const type of ["pointerover", "pointerdown"]) el.dispatchEvent(new PointerEvent(type, o));
    el.dispatchEvent(new MouseEvent("mousedown", o));
    if (typeof el.focus === "function") el.focus({ preventScroll: true });
    el.dispatchEvent(new PointerEvent("pointerup", o));
    el.dispatchEvent(new MouseEvent("mouseup", o));
    el.click();
    return succeed(Object.assign({ clicked: true }, describe(el)));
  }

  function type() {
    const text = p.text === undefined || p.text === null ? "" : String(p.text);
    const clear = p.clear !== false;
    let el;
    if (p.ref !== undefined || p.selector) {
      const t = findTarget();
      if (t.error) return fail(t.error);
      el = t.el;
    } else {
      el = document.activeElement;
      if (!el || el === document.body) return fail("Provide 'ref' or 'selector' (no focused element).");
    }
    el.scrollIntoView({ block: "center", inline: "nearest" });
    if (typeof el.focus === "function") el.focus({ preventScroll: true });

    const tag = el.tagName.toLowerCase();
    if (tag === "select") {
      const want = text.toLowerCase();
      const opts = Array.from(el.options);
      const opt = opts.find((o) => o.text.trim().toLowerCase() === want || o.value.toLowerCase() === want)
        || opts.find((o) => o.text.toLowerCase().includes(want));
      if (!opt) return fail("No option matching '" + text + "' in <select>.");
      el.value = opt.value;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return succeed({ selected: opt.text.trim() });
    }

    if (tag === "input" || tag === "textarea") {
      const proto = tag === "textarea" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
      setter.call(el, clear ? text : el.value + text);
      el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (el.isContentEditable) {
      const sel = getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      if (!clear) range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
      let ok = false;
      try {
        ok = document.execCommand("insertText", false, text);
      } catch (e) { /* fall through */ }
      if (!ok) {
        el.textContent = (clear ? "" : el.textContent) + text;
        el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
      }
    } else {
      return fail("Element <" + tag + "> is not a text field.");
    }

    let submitted = false;
    if (p.submit) {
      const handled = fireKey(el, "Enter");
      const form = el.closest && el.closest("form");
      if (!handled && form) {
        if (typeof form.requestSubmit === "function") form.requestSubmit();
        else form.submit();
      }
      submitted = true;
    }
    const value = el.isContentEditable && tag !== "input" && tag !== "textarea" ? el.innerText : el.value;
    return succeed({ typed: text.length, value: clean(value, 100), submitted });
  }

  function pressKey() {
    const key = p.key;
    if (!key) return fail("Missing 'key'.");
    const el = document.activeElement || document.body;
    const prevented = fireKey(el, key);
    if (!prevented) {
      const tag = el.tagName.toLowerCase();
      const role = el.getAttribute && el.getAttribute("role");
      if ((key === "Enter" || key === " ") && (tag === "button" || tag === "a" || role === "button")) {
        el.click();
      } else if (key === "Tab") {
        const focusable = Array.from(document.querySelectorAll(
          "a[href],button,input:not([type=hidden]),textarea,select,[tabindex]:not([tabindex='-1'])"
        )).filter((e) => !e.disabled && isVisible(e));
        if (focusable.length) {
          const i = focusable.indexOf(el);
          focusable[(i + 1) % focusable.length].focus();
        }
      }
    }
    return succeed({ pressed: key, target: describe(el) });
  }

  function scroll() {
    const dir = p.direction || "down";
    const amount = Number.isFinite(p.amount) ? Math.abs(p.amount) : 600;
    const root = document.scrollingElement || document.documentElement;
    const before = root.scrollTop;
    const apply = (target) => {
      if (dir === "top") target.scrollTo({ top: 0, behavior: "instant" });
      else if (dir === "bottom") target.scrollTo({ top: target.scrollHeight, behavior: "instant" });
      else target.scrollBy({ top: dir === "up" ? -amount : amount, behavior: "instant" });
    };
    if (!["up", "down", "top", "bottom"].includes(dir)) return fail("Invalid direction '" + dir + "'.");
    apply(window);
    if (root.scrollTop === before) {
      // Page itself did not move: try the largest scrollable container (app-style layouts).
      let best = null;
      let bestArea = 0;
      for (const el of document.querySelectorAll("*")) {
        if (el.scrollHeight <= el.clientHeight + 20) continue;
        const oy = getComputedStyle(el).overflowY;
        if (oy !== "auto" && oy !== "scroll") continue;
        const area = el.clientWidth * el.clientHeight;
        if (area > bestArea) { best = el; bestArea = area; }
      }
      if (best) apply(best);
    }
    return succeed(scrollInfo());
  }

  function readText() {
    let el;
    if (p.selector) {
      try {
        el = document.querySelector(p.selector);
      } catch (e) {
        return fail("Invalid selector: " + p.selector);
      }
      if (!el) return fail("No element matches selector '" + p.selector + "'.");
    } else {
      el = document.querySelector("main, [role=main], article");
      if (!el || (el.innerText || "").length < 200) el = document.body;
    }
    const full = (el.innerText || "").replace(/\n{3,}/g, "\n\n").trim();
    return succeed({ text: full.slice(0, 4000), truncated: full.length > 4000, length: full.length });
  }

  try {
    switch (op) {
      case "get_page": return getPage();
      case "click": return click();
      case "type": return type();
      case "press_key": return pressKey();
      case "scroll": return scroll();
      case "read_text": return readText();
      default: return fail("Unknown DOM op '" + op + "'.");
    }
  } catch (e) {
    return fail(String((e && e.message) || e));
  }
}
