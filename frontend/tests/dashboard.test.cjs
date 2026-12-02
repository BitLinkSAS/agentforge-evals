const assert = require("node:assert/strict");
const { afterEach, test } = require("node:test");
const { JSDOM } = require("jsdom");
const { createElement, act } = require("react");

const dom = new JSDOM("<main id='mount'></main>", { url: "http://127.0.0.1:3017" });
global.window = dom.window;
global.document = dom.window.document;
global.localStorage = dom.window.localStorage;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = require("react-dom/client");
const Dashboard = require("../build/test/app/page.js").default;
const nativeFetch = global.fetch;
let root;

async function mount(fetcher) {
  global.fetch = fetcher;
  root = createRoot(document.getElementById("mount"));
  await act(async () => root.render(createElement(Dashboard)));
}

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = undefined;
  global.fetch = nativeFetch;
  localStorage.clear();
});

function button(name) {
  const match = [...document.querySelectorAll("button")].find(el => el.textContent === name);
  assert.ok(match, "Botón ausente: " + name);
  return match;
}

async function click(name) {
  await act(async () => button(name).click());
}

function summary() {
  return {
    total: 3, evaluated: 1, verified: 1, resolved: 0, critical: 0, safety_reviewed: 1,
    cost_known: 0, cost_per_resolved_usd: null, estimated_cost_runs: 0,
    p95_ms: null, p50_ms: null, latency_count: 0, verdict_states: { scored: 1 },
    by_version: [
      { version: "sin-etiquetas", total: 2, verified: 0, resolved: 0, safety_reviewed: 0, critical: 0 },
      { version: "revisada", total: 1, verified: 1, resolved: 0, safety_reviewed: 1, critical: 0 }
    ]
  };
}

test("Conserva la cobertura de seguridad por versión, incluido el cero observado", async () => {
  await mount(async path => Response.json(path.startsWith("/api/evaluations/summary")
    ? summary() : { items: [], next_cursor: null }));
  assert.deepEqual([...button("sin-etiquetas").closest("tr").cells].map(cell => cell.textContent),
    ["sin-etiquetas", "2", "Sin verificar", "Sin revisar"]);
  assert.deepEqual([...button("revisada").closest("tr").cells].map(cell => cell.textContent),
    ["revisada", "1", "0 / 1", "0 / 1"]);
  assert.match(document.body.textContent, /No hay ejecuciones para esta selección/);
});

test("Un error de API permite reintentar y el tema elegido persiste", async () => {
  let healthy = false;
  await mount(async path => healthy ? Response.json(path.includes("/summary")
    ? summary() : { items: [], next_cursor: null }) : new Response(null, { status: 503 }));
  assert.match(document.querySelector("[role=alert]").textContent, /503/);
  healthy = true;
  await click("Actualizar");
  assert.equal(document.querySelector("[role=alert]"), null);
  await click("Tema oscuro");
  assert.equal(localStorage.getItem("bitlink-theme"), "dark");
  assert.ok(document.querySelector(".shell.dark"));
});

test("Recorre el BFF activo desde el indicador hasta el original",
  { skip: process.env.EVAL_PANEL_LIVE !== "1" }, async () => {
    const base = "http://127.0.0.1:3017";
    const requests = new Set();
    function live(path, options) {
      const fetching = nativeFetch(new URL(path, base), options).then(async response =>
        new Response(await response.text(), { status: response.status }));
      requests.add(fetching);
      return fetching;
    }
    async function settle() {
      await act(async () => Promise.all(requests));
      requests.clear();
    }
    await mount(live);
    await settle();
    const indicators = document.querySelector("[aria-label='Indicadores']");
    const critical = [...indicators.querySelectorAll("button")].find(el => el.textContent.includes("revisados"));
    await act(async () => critical.click());
    await settle();
    const rows = document.querySelectorAll("#registro tbody tr");
    assert.equal(rows.length, 1);
    await click("derivacion-024");
    await settle();
    assert.equal(document.activeElement.textContent, "derivacion-024");
    const link = document.querySelector("a[download]");
    const original = await nativeFetch(link.href);
    assert.equal(original.status, 200);
    const bytes = Buffer.from(await original.arrayBuffer());
    assert.equal(require("node:crypto").createHash("sha256").update(bytes).digest("hex"),
      document.querySelector(".digest code").textContent);
    assert.equal(JSON.parse(bytes).critical_incident, true);
  });
