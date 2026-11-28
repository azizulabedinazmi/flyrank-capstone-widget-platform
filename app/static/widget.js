/*! lead-capture widget bundle. Served as /static/widget.<content-hash>.js */
(function (w, d) {
  "use strict";
  var L = w.__LCP;
  if (!L || L.boot) return;

  var CSS =
    ":host{all:initial}" +
    ".lcp{font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#1d2433;background:#fff;" +
    "border:1px solid #d9dee7;border-radius:10px;padding:18px;max-width:380px;box-sizing:border-box}" +
    ".lcp h3{margin:0 0 4px;font-size:18px}.lcp p{margin:0 0 12px;color:#55607a}" +
    ".lcp label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px}" +
    ".lcp input,.lcp textarea{width:100%;box-sizing:border-box;padding:8px 10px;border:1px solid #c5ccd8;" +
    "border-radius:6px;font:inherit}.lcp textarea{min-height:80px;resize:vertical}" +
    ".lcp button{margin-top:14px;padding:9px 16px;border:0;border-radius:6px;color:#fff;font:inherit;" +
    "font-weight:600;cursor:pointer}.lcp button[disabled]{opacity:.6;cursor:wait}" +
    ".lcp .err{color:#b42318;font-size:12px;margin-top:3px}.lcp .msg{margin-top:12px;font-size:14px}" +
    ".lcp .hp{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}" +
    ".fab{position:fixed;bottom:20px;z-index:2147483000;border:0;border-radius:999px;padding:12px 18px;" +
    "color:#fff;font:600 15px system-ui,sans-serif;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.2)}" +
    ".pop{position:fixed;bottom:76px;z-index:2147483000;box-shadow:0 10px 30px rgba(0,0,0,.18)}";

  function el(tag, attrs, text) {
    var e = d.createElement(tag);
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text; // textContent only: config text is never parsed as HTML
    return e;
  }

  function uuid() {
    if (w.crypto && w.crypto.randomUUID) return w.crypto.randomUUID();
    return "k" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  function post(url, body, key, attempt) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": key },
      body: JSON.stringify(body),
    }).catch(function (err) {
      // Network blip: retry once with the SAME key, so the server stores the lead at most once.
      if (attempt < 1) return new Promise(function (r) { setTimeout(r, 800); }).then(function () {
        return post(url, body, key, attempt + 1);
      });
      throw err;
    });
  }

  function render(item, cfg) {
    var color = (cfg.display && cfg.display.theme_color) || "#1a7a4a";
    var host = item.mount;
    var root = host.attachShadow ? host.attachShadow({ mode: "open" }) : host;
    root.appendChild(el("style", {}, CSS));

    var box = el("div", { class: "lcp", part: "widget" });
    box.appendChild(el("h3", {}, cfg.title));
    if (cfg.description) box.appendChild(el("p", {}, cfg.description));

    var form = el("form", { novalidate: "" });
    var errs = {};
    cfg.fields.forEach(function (f) {
      var id = "lcp-" + cfg.id + "-" + f.name;
      form.appendChild(el("label", { for: id }, f.label + (f.required ? " *" : "")));
      var input = f.type === "textarea" ? el("textarea", { id: id, name: f.name })
        : el("input", { id: id, name: f.name, type: f.type === "tel" ? "tel" : f.type === "email" ? "email" : "text" });
      input.maxLength = f.max_length;
      if (f.required) input.required = true;
      form.appendChild(input);
      errs[f.name] = form.appendChild(el("div", { class: "err" }));
    });
    // Honeypot: off-screen, not tabbable, autocomplete off. Humans never fill it; naive bots fill everything.
    var hp = el("div", { class: "hp", "aria-hidden": "true" });
    hp.appendChild(el("label", { for: "lcp-hp-" + cfg.id }, "Website"));
    hp.appendChild(el("input", { id: "lcp-hp-" + cfg.id, name: "website", tabindex: "-1", autocomplete: "off" }));
    form.appendChild(hp);

    var btn = el("button", { type: "submit" }, cfg.button_text);
    btn.style.background = color;
    form.appendChild(btn);
    var msg = form.appendChild(el("div", { class: "msg", role: "status" }));
    box.appendChild(form);

    var shownAt = Date.now();
    var key = uuid();

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var fields = {};
      cfg.fields.forEach(function (f) { fields[f.name] = form.elements[f.name].value; errs[f.name].textContent = ""; });
      btn.disabled = true;
      msg.textContent = "";
      post(L.api + "/v1/public/widgets/" + encodeURIComponent(cfg.id) + "/submissions",
        { fields: fields, website: form.elements.website.value, elapsed_ms: Date.now() - shownAt }, key, 0)
        .then(function (r) {
          return r.json().catch(function () { return {}; }).then(function (b) { return { status: r.status, body: b }; });
        })
        .then(function (res) {
          if (res.status === 200 || res.status === 201) {
            form.reset();
            msg.style.color = color;
            msg.textContent = res.body.message || "Thanks!";
            key = uuid(); // next submission is a new lead
          } else if (res.status === 422 && res.body.error && res.body.error.details) {
            res.body.error.details.forEach(function (e) {
              var name = (e.field || "").replace(/^fields\./, "");
              if (errs[name]) errs[name].textContent = e.message;
            });
            msg.style.color = "#b42318";
            msg.textContent = "Please fix the highlighted fields.";
          } else {
            msg.style.color = "#b42318";
            msg.textContent = (res.body.error && res.body.error.message) || "Something went wrong. Please try again.";
          }
        })
        .catch(function () {
          msg.style.color = "#b42318";
          msg.textContent = "Network error. Please try again.";
        })
        .then(function () { btn.disabled = false; });
    });

    var pos = (cfg.display && cfg.display.position) || "inline";
    if (cfg.type === "cta_popover" || pos !== "inline") {
      var side = pos === "bottom-left" ? "left" : "right";
      var fab = el("button", { class: "fab", type: "button", "aria-expanded": "false" }, cfg.button_text);
      fab.style.background = color;
      fab.style[side] = "20px";
      box.classList.add("pop");
      box.style[side] = "20px";
      box.style.display = "none";
      fab.addEventListener("click", function () {
        var open = box.style.display === "none";
        box.style.display = open ? "block" : "none";
        fab.setAttribute("aria-expanded", String(open));
        if (open) shownAt = Date.now();
      });
      root.appendChild(fab);
    }
    root.appendChild(box);
  }

  function load(item) {
    fetch(L.api + "/v1/public/widgets/" + encodeURIComponent(item.id) + "/config")
      .then(function (r) { if (!r.ok) throw new Error("config " + r.status); return r.json(); })
      .then(function (cfg) { render(item, cfg); })
      .catch(function (e) { if (w.console) console.warn("[lead-capture] widget " + item.id + " not loaded:", e.message); });
  }

  L.boot = function () { while (L.q.length) load(L.q.shift()); };
  L.boot();
})(window, document);
