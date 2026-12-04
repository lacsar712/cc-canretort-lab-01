// CAN-金枪-02 · CR-F01 五段页真实浏览器走查（Playwright，可选验证件）
//
// 用途：用真实 Chromium 点击走完 登录 -> 装罐批(CAN-金枪-02 草稿红章/红灯)
//   -> 排气封口(三色闸三红卡 -> 提交草稿被 422 拒并留 [CR_VENT_CAN_DRAFT]
//      -> 齐套正控 BATCH-午餐02 三卡转绿 -> 齐套新批提交成功)
//   -> 杀菌釜曲线 -> F0累计 -> 冷却减压 -> 其余三抽屉页；收集控制台/响应错误并截图。
//
// 运行（在装有 playwright 的 node 环境，例如 /tmp/cr-ui）：
//   CR_UI_BASE=http://127.0.0.1:13800 \
//   CR_UI_SHOTS=/tmp/cr-ui/shots \
//   node scripts/ui_walk_cr_f01.mjs
// 常规环境若已 `playwright install chromium`，可设 CR_CHROME_BIN="" 让 Playwright 自解析。
// 本工作区（Debian12 无 root、默认 CDN 卡死）使用 npmmirror 的 chromium-1200 与
// 本地解压的 Debian 依赖闭包，路径可用下列环境变量覆盖：
//   CR_CHROME_BIN、CR_EXTRA_LIB_PATH、CR_FONTCONFIG_FILE
// 退出码：0 全部断言通过；1 有断言失败（截图见 CR_UI_SHOTS）。
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = process.env.CR_UI_BASE || "http://127.0.0.1:13800";
const SHOTS = process.env.CR_UI_SHOTS || "/tmp/cr-ui/shots";
fs.mkdirSync(SHOTS, { recursive: true });

const results = [];
function check(name, cond, extra = "") {
  results.push({ name, ok: !!cond, extra });
  console.log(`${cond ? "PASS" : "FAIL"}  ${name}${extra ? "  " + extra : ""}`);
}

const DEFAULT_LIB = "/tmp/cr-ui/debs-root/usr/lib/x86_64-linux-gnu:/tmp/cr-ui/debs-root/lib/x86_64-linux-gnu:/tmp/cr-ui/debs-root/usr/lib";
const EXTRA_LIB = process.env.CR_EXTRA_LIB_PATH || DEFAULT_LIB;
const CHROME_BIN = process.env.CR_CHROME_BIN ?? "/tmp/cr-ui/pw-browsers/chromium-1200/chrome-linux64/chrome";
const FONTCONFIG_FILE = process.env.CR_FONTCONFIG_FILE || "/tmp/cr-ui/fontconfig/fonts.conf";
const launchOpts = {
  headless: true,
  args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
  env: { ...process.env, LD_LIBRARY_PATH: EXTRA_LIB + ":" + (process.env.LD_LIBRARY_PATH || ""), FONTCONFIG_FILE },
};
if (CHROME_BIN) launchOpts.executablePath = CHROME_BIN;
const browser = await chromium.launch(launchOpts);
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
const consoleErrors = [];
const pageErrors = [];
const badResponses = [];
page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
page.on("pageerror", (e) => pageErrors.push(String(e && e.stack ? e.stack : e)));
page.on("response", (r) => { if (r.status() >= 400) badResponses.push(`${r.status()} ${r.url()}`); });

try {
  // 0) 登录（登录页已预填 dispatcher/canretort）
  await page.goto(BASE + "/login", { waitUntil: "networkidle" });
  await page.screenshot({ path: `${SHOTS}/00-login.png` });
  await page.click("#login-form button[type=submit]");
  await page.waitForURL("**/cans.html", { timeout: 15000 });
  check("登录后落到装罐批页", page.url().includes("/cans.html"), page.url());
  await page.waitForSelector("#data-table table", { timeout: 15000 });
  await page.waitForSelector("#badge-box .badge-draft", { timeout: 15000 });
  await page.waitForSelector("#vent-lamp .lamp-red", { timeout: 15000 });
  await page.waitForFunction(() => document.body.innerText.includes("CR_VENT_CAN_DRAFT"), { timeout: 15000 });

  // 1) 装罐页：CAN-金枪-02 行状态徽章为草稿红章；徽章面板 + 视镜灯红 + 拦阻码
  const canRowBadge = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("#data-table tbody tr")];
    const tr = rows.find((r) => r.innerText.includes("CAN-金枪-02"));
    if (!tr) return null;
    const badge = tr.querySelector("td .badge");
    return { text: badge ? badge.textContent.trim() : null, cls: badge ? badge.className : null };
  });
  check("装罐表 CAN-金枪-02 行挂草稿徽章", canRowBadge && canRowBadge.text === "草稿" && /badge-draft/.test(canRowBadge.cls), JSON.stringify(canRowBadge));
  const badgeBox = await page.locator("#badge-box").innerText();
  check("装罐详情徽章面板=草稿/禁排/CR_VENT_CAN_DRAFT", ["草稿", "禁开排气封口", "CR_VENT_CAN_DRAFT"].every((t) => badgeBox.includes(t)), badgeBox.replace(/\s+/g, " ").slice(0, 160));
  const lampBox = await page.locator("#vent-lamp").innerText();
  check("装罐页排气视镜灯为红且带码", lampBox.includes("视镜灯·红") && lampBox.includes("CR_VENT_CAN_DRAFT"), lampBox.replace(/\s+/g, " ").slice(0, 120));
  await page.screenshot({ path: `${SHOTS}/01-cans-draft-red.png`, fullPage: true });

  // 2) 蒸汽银灰抽屉 -> 排气封口页（点开第二页）
  await page.click('aside.drawer a[href="/vents.html"]');
  await page.waitForURL("**/vents.html", { timeout: 15000 });
  await page.waitForSelector("#gate-triad .triad-card.is-red", { timeout: 15000 });
  await page.waitForFunction(() => document.querySelectorAll("#gate-triad .triad-card.is-red").length === 3, { timeout: 15000 });
  const triadText = await page.locator("#gate-triad").innerText();
  check("排气页三色联展三张红卡", (await page.locator("#gate-triad .triad-card.is-red").count()) === 3);
  check("三色卡均带 CR_VENT_CAN_DRAFT", (triadText.match(/CR_VENT_CAN_DRAFT/g) || []).length >= 3, `codes=${(triadText.match(/CR_VENT_[A-Z_]+/g) || []).join(",")}`);
  check("三色模块名齐全", ["can_svc.kit_badge", "vent_svc.vent_chip", "batch_gate.vent_light"].every((t) => triadText.includes(t)));
  await page.screenshot({ path: `${SHOTS}/02-vents-triad-red.png`, fullPage: true });

  // 3) 排气表单试点给草稿 CAN-金枪-02 开排气 -> 红 flash 带拦阻码；不得成功
  await page.fill('input[name="vent_no"]', "VT-UI-02");
  await page.fill('input[name="batch_no"]', "CAN-金枪-02");
  await page.fill('input[name="seal_bar"]', "1.25");
  await page.fill('input[name="status"]', "试排");
  await page.click('#action-form button[type=submit]');
  await page.waitForSelector("#flash-bar.err:not(.hidden)", { timeout: 15000 });
  const flash = await page.locator("#flash-bar").innerText();
  check("草稿试点排气被拒且 flash 留码", flash.includes("CR_VENT_CAN_DRAFT") && flash.includes("禁开排气封口"), flash.replace(/\s+/g, " ").slice(0, 160));
  await page.waitForTimeout(800);
  const triadAfter = await page.locator("#gate-triad").innerText();
  check("被拒后三色仍红（无假绿）", triadAfter.includes("CR_VENT_CAN_DRAFT") && !(await page.locator("#gate-triad .triad-card.is-green").count()));
  const ventRowsFor02 = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("#data-table tbody tr")];
    return rows.filter((r) => r.innerText.includes("CAN-金枪-02")).length;
  });
  check("排气表中 CAN-金枪-02 仍无行（台账不增）", ventRowsFor02 === 0, `rows=${ventRowsFor02}`);
  await page.screenshot({ path: `${SHOTS}/03-vents-blocked-flash.png`, fullPage: true });

  // 4) 正控：切 BATCH-午餐02（齐套）联读 -> 三色转绿 CR_VENT_OK
  await page.fill("#cross-batch", "BATCH-午餐02");
  await page.click("#btn-cross");
  await page.waitForFunction(() => document.querySelectorAll("#gate-triad .triad-card.is-green").length === 3, { timeout: 15000 });
  const greenText = await page.locator("#gate-triad").innerText();
  check("齐套正控三色全绿 CR_VENT_OK", greenText.includes("CR_VENT_OK") && (await page.locator("#gate-triad .lamp-green").count()) >= 2);
  await page.screenshot({ path: `${SHOTS}/04-vents-kit-green.png`, fullPage: true });

  // 5) 沿主链抽屉扫完五段页：曲线 -> F0 -> 冷却（装罐/排气已开）
  const walk = [
    ["/curves.html", "杀菌釜曲线", "CV-01"],
    ["/fzeros.html", "F0累计", "F0-01"],
    ["/cools.html", "冷却减压", "CL-01"],
  ];
  for (const [href, title, seedNo] of walk) {
    await page.click(`aside.drawer a[href="${href}"]`);
    await page.waitForURL(`**${href}`, { timeout: 15000 });
    await page.waitForSelector("#data-table table", { timeout: 15000 });
    await page.waitForTimeout(300);
    const body = await page.locator("main").innerText();
    check(`导航五页扫到 ${title}`, body.includes(title) && body.includes(seedNo), `url=${page.url()}`);
    await page.screenshot({ path: `${SHOTS}/${href.replace("/", "").replace(".html", "")}.png`, fullPage: true });
  }
  // 顺带扫完抽屉其余三页，确认无 JS 崩溃
  for (const href of ["/inspections.html", "/incubations.html", "/certificates.html"]) {
    await page.goto(BASE + href, { waitUntil: "networkidle" });
    await page.waitForSelector("#data-table table", { timeout: 15000 });
    await page.waitForTimeout(200);
    check(`抽屉额外页可开 ${href}`, page.url().includes(href));
  }

  // 6) 回到排气页做一次齐套真实提交（用新批，走完整绿路径 + 锁）
  await page.goto(BASE + "/vents.html", { waitUntil: "networkidle" });
  await page.waitForSelector("#data-table table");
  const uiGreen = "CAN-UI-GREEN-" + Date.now().toString(36);
  const uiVent = "VT-UI-GREEN-" + Date.now().toString(36).toUpperCase();
  await page.evaluate(async (bn) => {
    // 经 API 建一个齐套批，再用页面表单提交排气，验证 UI 绿路径无异常
    const r = await fetch("/api/cans", { method: "POST", headers: { "Content-Type": "application/json", "X-Canretort-Token": sessionStorage.getItem("canretort_token") || "" }, body: JSON.stringify({ batch_no: bn, sku: "UI绿路径", qty: 120, status: "齐套" }) });
    return r.json();
  }, uiGreen);
  await page.fill('input[name="vent_no"]', uiVent);
  await page.fill('input[name="batch_no"]', uiGreen);
  await page.fill('input[name="seal_bar"]', "1.7");
  await page.fill('input[name="status"]', "试排");
  await page.click('#action-form button[type=submit]');
  await page.waitForSelector("#flash-bar:not(.hidden)", { timeout: 15000 });
  const okFlash = await page.locator("#flash-bar").innerText();
  check("UI 齐套提交成功提示", okFlash.includes("已写入"), okFlash.replace(/\s+/g, " ").slice(0, 120));
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${SHOTS}/05-vents-kit-submit-ok.png`, fullPage: true });
} catch (e) {
  check("走查脚本无异常", false, String(e && e.stack ? e.stack.split("\n").slice(0, 3).join(" | ") : e));
  await page.screenshot({ path: `${SHOTS}/99-error.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}

const resourceNoise = /Failed to load resource|favicon|net::|ERR_/i;
// 脚本第 3 步有意对草稿批 POST /api/vents 触发 422 CR_VENT_CAN_DRAFT，属预期拒回
const expectedReject = (u, s) => s === 422 && /\/api\/vents$/.test(u);
const jsErrors = [
  ...pageErrors,
  ...consoleErrors.filter((t) => !resourceNoise.test(t)),
];
const realBadResponses = badResponses.filter((u) => {
  const m = u.match(/^(\d{3}) (.*)$/);
  return m && !/favicon/i.test(u) && !expectedReject(m[2], Number(m[1]));
});
check("浏览器控制台无 JS 错误", jsErrors.length === 0, jsErrors.slice(0, 3).join(" || "));
check("无意外 4xx/5xx 响应（预期草稿 422 与 favicon 除外）", realBadResponses.length === 0, realBadResponses.slice(0, 5).join(" | "));
const failed = results.filter((r) => !r.ok);
console.log(`\nPLAYWRIGHT WALK: ${results.length - failed.length}/${results.length} checks passed; screenshots in ${SHOTS}`);
process.exit(failed.length ? 1 : 0);
