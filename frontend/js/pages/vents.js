/* 罐头杀菌釜台 · 排气封口（CR-F01：齐套硬闸 + 切流锁 + 三色闸） */
(function () {
  const api = "/api/vents";
  const title = "排气封口";
  const WATCH_BATCH = "CAN-金枪-02";

  async function refresh() {
    const rows = await CR.get(api);
    const tableEl = document.getElementById("data-table");
    CR.renderTable(tableEl, rows.items || [], ["id", "status", "note"]);
    CR.decorateStatusBadges(tableEl);
    const sum = await CR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function inspect(batchNo) {
    const bn = (batchNo || "").trim();
    if (!bn) { CR.flash("请先填写装罐批号", true); return; }
    const q = encodeURIComponent(bn);
    const [out, chip, light, badge] = await Promise.all([
      CR.get("/api/gate/snapshot?batch_no=" + q),
      CR.get("/api/vents/vent-chip?batch_no=" + q),
      CR.get("/api/gate/vent-light?batch_no=" + q),
      CR.get("/api/cans/kit-badge?batch_no=" + q)
    ]);
    document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
    CR.renderReadiness(document.getElementById("readiness-box"), out.readiness);
    CR.renderGateTriad(document.getElementById("gate-triad"), { badge, chip, light });
  }

  function bind() {
    CR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CR.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      fd.forEach((v, k) => { body[k] = v; });
      try {
        await CR.post(api, body);
        CR.flash(title + "已写入（齐套过闸 + 切流锁指纹落账册）", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        // 拦阻码由 common.post 挂到 ex.code，flash 会带 [CR_VENT_CAN_DRAFT] 前缀
        CR.flash(ex, true);
      } finally {
        if (body.batch_no) inspect(body.batch_no).catch((ex) => CR.flash(ex, true));
      }
    };
    document.getElementById("btn-cross").onclick = () => {
      inspect(document.getElementById("cross-batch").value).catch((ex) => CR.flash(ex, true));
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await CR.boot(title);
        await refresh();
        const input = document.getElementById("cross-batch");
        if (input && !input.value) {
          input.value = WATCH_BATCH;
          inspect(WATCH_BATCH).catch(() => {});
        }
      } catch (e) {
        CR.flash(e, true);
      }
    }, 50);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
