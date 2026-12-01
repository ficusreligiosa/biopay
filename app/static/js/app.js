(function () {
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content;
  window.api = function (url, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "X-CSRFToken": csrf, Accept: "application/json" }, opts.headers || {});
    opts.credentials = "same-origin";
    return fetch(url, opts).then(function (r) {
      if (r.status === 401 || r.redirected && r.url.indexOf("/login") > -1) { location.href = "/login"; throw new Error("auth"); }
      if (!r.ok) throw new Error("Request failed (" + r.status + ")");
      return r.json();
    });
  };
  var btn = document.getElementById("menuBtn");
  if (btn) btn.addEventListener("click", function () { document.body.classList.toggle("nav-open"); });
  document.addEventListener("click", function (e) {
    if (document.body.classList.contains("nav-open") && !e.target.closest(".sidebar") && !e.target.closest("#menuBtn")) document.body.classList.remove("nav-open");
    var c = e.target.closest("[data-confirm]");
    if (c && !confirm(c.getAttribute("data-confirm"))) { e.preventDefault(); e.stopPropagation(); }
    var o = e.target.closest("[data-correct]");
    if (o) {
      var d = document.getElementById("correctDlg"), a = o.dataset;
      d.querySelector("[name=employee_id]").value = a.emp; d.querySelector("[name=date]").value = a.date;
      d.querySelector("[name=status]").value = a.status || "present";
      d.querySelector("[name=first_in]").value = a.in || ""; d.querySelector("[name=last_out]").value = a.out || "";
      d.querySelector("[name=remarks]").value = ""; d.querySelector("#correctWho").textContent = a.name + " - " + a.label;
      d.querySelector("[name=next]").value = location.pathname + location.search;
      d.showModal();
    }
    if (e.target.closest("[data-close]")) e.target.closest("dialog").close();
    var pwt = e.target.closest("[data-pw-toggle]");
    if (pwt) {
      var wrap = pwt.closest(".pw-wrap");
      var inp = wrap && wrap.querySelector("input");
      if (inp) {
        var show = inp.type === "password";
        inp.type = show ? "text" : "password";
        pwt.setAttribute("aria-pressed", show ? "true" : "false");
        pwt.setAttribute("aria-label", show ? "Hide password" : "Show password");
        pwt.title = show ? "Hide password" : "Show password";
        var icon = pwt.querySelector("i");
        if (icon) icon.className = show ? "fa-solid fa-eye-slash" : "fa-solid fa-eye";
      }
    }
  });
  document.querySelectorAll("form[data-once]").forEach(function (f) {
    f.addEventListener("submit", function () { var b = f.querySelector("button[type=submit]"); if (b) setTimeout(function () { b.disabled = true; }, 0); });
  });
})();
