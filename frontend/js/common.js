window.CR = {
  tokenKey: "canretort_token",
  getToken() {
    try { return sessionStorage.getItem(this.tokenKey) || ""; } catch (_) { return ""; }
  },
  setToken(token) {
    try {
      if (token) sessionStorage.setItem(this.tokenKey, token);
      else sessionStorage.removeItem(this.tokenKey);
    } catch (_) {}
  },
  headers(extra) {
    const h = Object.assign({}, extra || {});
    const token = this.getToken();
    if (token) h["X-Canretort-Token"] = token;
    return h;
  },
  wireChrome() {
    const btn = document.getElementById("btn-logout");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.onclick = async () => {
        try { await this.post("/api/logout", {}); } catch (_) {}
        this.setToken("");
        location.href = "/login";
      };
    }
  },
  async boot(title) {
    this.wireChrome();
    let me = null;
    try {
      me = await this.get("/api/me");
    } catch (_) {
      me = null;
    }
    if (!me || !me.user) {
      location.href = "/login";
      return;
    }
    const banner = document.getElementById("session-banner");
    if (banner) banner.textContent = me.user.username + " · " + me.user.role + (title ? " · " + title : "");
    if (me.user.role !== "dispatcher") {
      document.querySelectorAll("[data-write-only]").forEach((el) => {
        el.style.opacity = .5;
        el.querySelectorAll("input,button,select").forEach(i => i.disabled = true);
      });
    }
    this.renderChainHint();
  },
  renderChainHint() {
    const box = document.getElementById("triage-hint");
    if (!box) return;
    this.get("/api/gate/triage").then((data) => {
      if (!data.items || !data.items.length) {
        box.innerHTML = '<span class="chip ok">当前无阻断提示</span>';
        return;
      }
      box.innerHTML = `<p class="muted">共 ${data.count} 条</p><ul class="hint-list">` +
        data.items.slice(0, 12).map(i => `<li><span class="chip warn">${i.kind}</span> ${i.ref} · ${i.text}</li>`).join("") +
        "</ul>";
    }).catch((e) => { box.textContent = e.message || String(e); });
  },
  renderReadiness(el, readiness) {
    if (!el || !readiness) return;
    const cards = (readiness.checks || []).map(c =>
      `<div class="readiness-card ${c.ok ? "" : "blocked"}"><div class="status-pill">${c.title}</div>` +
      `<div class="chip ${c.ok ? "ok" : "warn"}">${c.ok ? "可继续" : "阻断"}</div><p class="muted">${c.detail}</p></div>`
    ).join("");
    el.innerHTML = `<p>${readiness.summary_zh || ""}</p><div class="readiness-grid">${cards}</div>`;
  },
  async get(url) {
    const r = await fetch(url, { credentials: "same-origin", headers: this.headers() });
    if (r.status === 401) { this.setToken(""); location.href = "/login"; throw new Error("未登录"); }
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: this.headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const err = new Error(data.error || ("HTTP " + r.status));
      err.code = data.code || "";
      err.status = r.status;
      throw err;
    }
    return data;
  },
  badgeHtml(b) {
    if (!b) return '<p class="muted">无徽章数据</p>';
    const cls = b.badge_class || "badge-neutral";
    const code = b.block_code
      ? `<span class="code-chip">${b.block_code}</span>`
      : (b.found === false ? '<span class="code-chip">CR_CAN_NOT_FOUND</span>' : "");
    return `<div class="badge-line"><span class="badge ${cls}">${b.badge || b.status || "未知"}</span>` +
      `<span class="chip ${b.vent_open_allowed ? "ok" : "warn"}">${b.vent_open_allowed ? "可开排气封口" : "禁开排气封口"}</span>${code}</div>` +
      `<p class="muted" style="margin:4px 0 0">${b.reason || ""}</p>`;
  },
  lampHtml(light) {
    if (!light) return '<p class="muted">无灯态数据</p>';
    const green = light.lamp === "green";
    const codeCls = green && light.code === "CR_VENT_OK" ? "ok" : "";
    return `<div class="lamp ${green ? "lamp-green" : "lamp-red"}"><span class="lamp-dot" aria-hidden="true"></span>` +
      `<span class="lamp-text">视镜灯·${green ? "绿" : "红"}｜${light.light_text || ""}</span>` +
      (light.code ? `<span class="code-chip ${codeCls}">${light.code}</span>` : "") + `</div>` +
      `<p class="muted" style="margin:4px 0 0">${light.reason || ""}</p>`;
  },
  chipHtml(c) {
    if (!c) return '<p class="muted">无芯片数据</p>';
    const green = c.lamp === "green";
    return `<div class="badge-line"><span class="lamp ${green ? "lamp-green" : "lamp-red"}" style="font-size:.85rem"><span class="lamp-dot" style="width:12px;height:12px" aria-hidden="true"></span>${green ? "绿" : "红"}</span>` +
      `<span class="badge ${green ? "badge-kit" : "badge-draft"}">${c.vent_status ? c.vent_status : "无排气档"}</span>` +
      (c.code ? `<span class="code-chip ${green && c.code === "CR_VENT_OK" ? "ok" : ""}">${c.code}</span>` : "") + `</div>` +
      `<p class="muted" style="margin:4px 0 0">${c.reason || ""}</p>`;
  },
  renderBadge(el, b) { if (el) el.innerHTML = this.badgeHtml(b); },
  renderLamp(el, light) { if (el) el.innerHTML = this.lampHtml(light); },
  renderGateTriad(el, parts) {
    if (!el) return;
    parts = parts || {};
    const red = (x) => !!(x && x.lamp === "red");
    const canBlocked = parts.badge ? !parts.badge.vent_open_allowed : true;
    el.innerHTML = `<div class="triad-grid">` +
      `<div class="triad-card ${canBlocked ? "is-red" : "is-green"}"><h4>① 装罐模块 · 草稿徽章 can_svc.kit_badge</h4>${this.badgeHtml(parts.badge)}</div>` +
      `<div class="triad-card ${red(parts.chip) ? "is-red" : "is-green"}"><h4>② 排气模块 · 排气芯片 vent_svc.vent_chip</h4>${this.chipHtml(parts.chip)}</div>` +
      `<div class="triad-card ${red(parts.light) ? "is-red" : "is-green"}"><h4>③ 批次闸 · 视镜灯 batch_gate.vent_light</h4>${this.lampHtml(parts.light)}</div>` +
      `</div>`;
  },
  decorateStatusBadges(root) {
    const table = root && root.querySelector ? root.querySelector("table") : null;
    if (!table) return;
    const heads = Array.from(table.querySelectorAll("thead th")).map((th) => th.textContent.trim());
    const col = heads.indexOf("status");
    if (col < 0) return;
    const map = {
      "草稿": "badge-draft", "齐套": "badge-kit", "已出库": "badge-neutral",
      "试排": "badge-warn", "正式排气": "badge-kit",
      "待开": "badge-neutral", "杀菌中": "badge-warn", "已闭档": "badge-kit",
      "未计": "badge-neutral", "未达": "badge-draft", "已达标": "badge-kit",
      "降压中": "badge-warn", "已稳温": "badge-kit",
      "待抽": "badge-neutral", "未过": "badge-draft", "已过": "badge-kit",
      "进行中": "badge-warn", "已通过": "badge-kit", "失败": "badge-draft",
      "已签发": "badge-kit", "作废": "badge-draft"
    };
    table.querySelectorAll("tbody tr").forEach((tr) => {
      const td = tr.querySelectorAll("td")[col];
      if (!td || td.querySelector(".badge")) return;
      const text = (td.textContent || "").trim();
      td.innerHTML = `<span class="badge ${map[text] || "badge-neutral"}">${text}</span>`;
    });
  },
  renderTable(el, rows, prefer) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据</p>"; return; }
    const keys = prefer && prefer.length ? [...new Set([...prefer, ...Object.keys(rows[0])])] : Object.keys(rows[0]);
    el.innerHTML = "<table><thead><tr>" + keys.map(k => `<th>${k}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => `<td>${r[k] ?? ""}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
  },
  flash(msg, err) {
    const bar = document.getElementById("flash-bar");
    if (!bar) { alert(msg && msg.message ? msg.message : msg); return; }
    bar.classList.remove("hidden");
    bar.classList.toggle("err", !!err);
    const text = String(msg && msg.message ? msg.message : msg);
    const code = msg && msg.code ? `[${msg.code}] ` : "";
    bar.textContent = code + text;
  }
};
CR.wireChrome();
