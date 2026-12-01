(function () {
  var C = { blue: "#2563eb", green: "#16a34a", red: "#dc2626", orange: "#f59e0b", navy: "#0b1a3a", grey: "#cbd5e1" };
  var charts = {};
  var money = function (v) { return (window.CUR || "") + Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 }); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  Chart.defaults.font.family = "Inter, system-ui, sans-serif"; Chart.defaults.color = "#66728c";
  Chart.defaults.plugins.legend.labels.usePointStyle = true; Chart.defaults.plugins.legend.labels.boxWidth = 8;
  function draw(id, cfg) { if (charts[id]) charts[id].destroy(); charts[id] = new Chart(document.getElementById(id), cfg); }
  function empty(id, msg) { var el = document.getElementById(id).parentElement; var n = el.querySelector(".empty"); if (n) n.remove(); if (msg) { var d = document.createElement("div"); d.className = "empty"; d.textContent = msg; el.appendChild(d); } }
  function list(id, rows, fn, none) { document.getElementById(id).innerHTML = rows.length ? rows.map(fn).join("") : '<li class="muted">' + none + "</li>"; }
  var grid = { color: "#eef1f6" };

  function load() {
    var q = new URLSearchParams(new FormData(document.getElementById("dashFilters")));
    document.getElementById("dashBusy").hidden = false;
    api("/api/dashboard?" + q.toString()).then(function (d) {
      document.getElementById("dashBusy").hidden = true;
      var c = d.cards;
      document.getElementById("refDate").textContent = d.ref_date + (d.off_day ? " - day off" : "");
      ["total", "present", "absent", "late", "on_leave"].forEach(function (k) { document.getElementById("c_" + k).textContent = c[k]; });
      document.getElementById("c_payroll").textContent = money(c.payroll);
      document.getElementById("n_payroll").textContent = c.payroll_note;
      document.getElementById("n_absent").textContent = c.not_in ? c.not_in + " not in yet" : "Marked after shift ends";
      document.getElementById("n_present").textContent = c.total ? Math.round(c.present / c.total * 100) + "% of staff" : "";

      var t = d.trend;
      empty("chTrend", t.labels.length ? "" : "No attendance calculated in this range.");
      draw("chTrend", { type: "line", data: { labels: t.labels, datasets: [
        { label: "Present", data: t.present, borderColor: C.green, backgroundColor: "rgba(22,163,74,.08)", fill: true, tension: .3, pointRadius: 0 },
        { label: "Absent", data: t.absent, borderColor: C.red, tension: .3, pointRadius: 0 },
        { label: "Late", data: t.late, borderColor: C.orange, tension: .3, pointRadius: 0 }] },
        options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false }, scales: { y: { beginAtZero: true, grid: grid, ticks: { precision: 0 } }, x: { grid: { display: false }, ticks: { maxTicksLimit: 10 } } } } });

      draw("chDept", { type: "doughnut", data: { labels: d.departments.labels, datasets: [{ data: d.departments.values, backgroundColor: [C.blue, "#60a5fa", C.navy, "#94a3b8", "#0ea5e9", "#6366f1"], borderWidth: 2 }] },
        options: { maintainAspectRatio: false, cutout: "62%", plugins: { legend: { position: "right" } } } });

      var a = d.attendance;
      document.getElementById("attPct").textContent = a.pct + "%";
      draw("chAtt", { type: "doughnut", data: { labels: ["Present", "Half day", "Absent", "Leave"], datasets: [{ data: [a.present, a.half, a.absent, a.leave], backgroundColor: [C.green, C.orange, C.red, C.blue], borderWidth: 2 }] },
        options: { maintainAspectRatio: false, cutout: "70%", plugins: { legend: { position: "bottom" } } } });

      var p = d.payroll;
      empty("chPay", p.labels.length ? "" : "No payroll has been generated yet.");
      if (!p.labels.length && charts.chPay) { charts.chPay.destroy(); delete charts.chPay; }
      if (p.labels.length) draw("chPay", { type: "bar", data: { labels: p.labels, datasets: [
        { label: "Gross", data: p.gross, backgroundColor: "#bcd0fb", borderRadius: 6 },
        { label: "Net", data: p.net, backgroundColor: C.blue, borderRadius: 6 },
        { label: "Deductions", data: p.deductions, backgroundColor: "#f3a5a5", borderRadius: 6 }] },
        options: { maintainAspectRatio: false, scales: { y: { beginAtZero: true, grid: grid, ticks: { callback: money } }, x: { grid: { display: false } } } } });

      empty("chLate", d.late.labels.length ? "" : "No late arrivals in this range.");
      draw("chLate", { type: "bar", data: { labels: d.late.labels, datasets: [{ label: "Late arrivals", data: d.late.values, backgroundColor: C.orange, borderRadius: 6 }] },
        options: { indexAxis: "y", maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, grid: grid, ticks: { precision: 0 } }, y: { grid: { display: false } } } } });
      list("topLate", d.top_late, function (r) { return "<li><span>" + esc(r.name) + ' <span class="muted small">' + esc(r.code) + "</span></span><span class='badge b-late'>" + r.count + " days, avg " + r.avg + " min</span></li>"; }, "Nobody was late in this range.");

      list("lsIn", d.checkins, function (r) { return "<li><span>" + esc(r.name) + (r.late ? ' <span class="badge b-late">Late ' + r.minutes + "m</span>" : "") + "</span><b>" + esc(r.time) + "</b></li>"; }, "No check-ins on this date.");
      list("lsOut", d.checkouts, function (r) { return "<li><span>" + esc(r.name) + "</span><b>" + esc(r.time) + "</b></li>"; }, "No check-outs yet.");
      list("lsExc", d.exceptions, function (r) { return "<li><span>" + esc(r.name) + ' <span class="muted small">' + esc(r.date) + '</span></span><a href="/attendance/exceptions">Review</a></li>'; }, "No attendance exceptions.");
      list("lsLeave", d.leaves, function (r) { return "<li><span>" + esc(r.name) + '<br><span class="muted small">' + esc(r.type) + ", " + esc(r.range) + " (" + r.days + 'd)</span></span><span class="badge b-' + esc(r.status) + '">' + esc(r.status) + "</span></li>"; }, "No leave requests yet.");
    }).catch(function (e) {
      document.getElementById("dashBusy").hidden = true;
      var m = document.getElementById("dashErr"); m.hidden = false; m.textContent = "Could not load dashboard data: " + e.message;
    });
  }
  document.getElementById("dashFilters").addEventListener("change", load);
  document.getElementById("resetBtn").addEventListener("click", function () { setTimeout(load, 0); });
  load();
})();
