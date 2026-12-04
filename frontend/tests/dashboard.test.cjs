const assert = require("node:assert/strict");
const { afterEach, test } = require("node:test");
const { JSDOM } = require("jsdom");
const { createElement, act } = require("react");

const dom = new JSDOM("<main id='mount'></main>", { url: "http://127.0.0.1:3017" });
global.window = dom.window;
global.document = dom.window.document;
global.localStorage = dom.window.localStorage;
dom.window.scrollTo = () => {};
global.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = require("react-dom/client");
const Dashboard = require("../build/test/app/page.js").default;
const nativeFetch = global.fetch;
let root;

async function mount(fetcher, vista = "Registro técnico") {
  global.fetch = fetcher;
  root = createRoot(document.getElementById("mount"));
  await act(async () => root.render(createElement(Dashboard)));
  // La consola abre en «Clientes»; el registro de ejecuciones es la vista técnica.
  if (vista) await click(vista);
}

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = undefined;
  global.fetch = nativeFetch;
  localStorage.clear();
  window.history.replaceState(null, "", "/");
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

function agente(tenant, id, nombre, total, metricas) {
  const m = (scored, mean) => ({ scored, mean, missing_evidence: 0, not_applicable: 0, other: 0 });
  return {
    tenant, agent_id: id, agent_name: nombre, total, evaluated: total, last_recorded_at: "2026-12-02T19:41:51.611+00:00",
    latency_count: total, p50_ms: 8000, p95_ms: 16891, cost_known: total, cost_usd: 0.01,
    metrics: {
      grounded_response: m(total, metricas.respaldo), abstention: m(total, 0), technical_error: m(total, metricas.errores),
      tool_call_success_rate: m(total, 1),
      verified_task_completion: { scored: 0, mean: null, missing_evidence: total, not_applicable: 0, other: 0 }
    }
  };
}

function consola(pedidos = [], registrados = []) {
  const agentes = [agente("org-norte", "ag-ventas", "Ventas", 8, { respaldo: 1, errores: 0 }),
    agente("org-norte", "ag-cobros", "Cobros", 2, { respaldo: 1, errores: 0 }),
    agente("org-sur", "ag-citas", null, 6, { respaldo: 0.5, errores: 0.5 })];
  return async path => {
    pedidos.push(path);
    if (path.startsWith("/api/nombres")) return Response.json({ organizations: { "org-norte": "Tienda Norte" }, agents: registrados });
    if (path.startsWith("/api/evaluations/agents")) {
      const consulta = new URL(path, "http://x").searchParams, org = consulta.get("org");
      // En «histórico» sólo Ventas tiene respuestas: los filtros cambian de verdad lo que llega.
      return Response.json({ items: agentes.filter(a => (!org || a.tenant === org)
        && (consulta.get("mode") !== "historical" || a.agent_id === "ag-ventas")) });
    }
    return Response.json(path.includes("/summary") ? summary() : { items: [], next_cursor: null });
  };
}

const filas = () => [...document.querySelectorAll("table.calidad tbody tr")]
  .map(tr => [...tr.cells].map(celda => celda.textContent));

test("Abre con todos los clientes por su nombre, primero los que hay que revisar", async () => {
  const pedidos = [];
  await mount(consola(pedidos), null);
  assert.deepEqual(filas().map(f => [f[0], f[1], f[2], f[3], f[5], f[8]]), [
    ["Cliente org-sur", "1", "6", "50 %", "50 %", "Revisar"],
    ["Tienda Norte", "2", "10", "100 %", "0 %", "Bien"]]);
  const consulta = new URL(pedidos.find(p => p.startsWith("/api/evaluations/agents")), "http://x").searchParams;
  assert.equal(consulta.get("mode"), "production", "por defecto, sólo conversaciones reales");
  assert.match(consulta.get("since"), /^\d{4}-\d{2}-\d{2}$/);
});

test("También salen los clientes y agentes que aún no tienen conversaciones evaluadas", async () => {
  await mount(consola([], [
    { id: "ag-ventas", nombre: "Ventas (panel)", cliente: "org-norte", estado: "active" },
    { id: "ag-nuevo", nombre: "Postventa", cliente: "org-norte", estado: "draft" },
    { id: "ag-otro", nombre: "Recepción", cliente: "org-nueva", estado: "active" }]), null);
  assert.deepEqual(filas().map(f => [f[0], f[1], f[2], f[3], f[8]]), [
    ["Cliente org-sur", "1", "6", "50 %", "Revisar"],
    ["Tienda Norte", "3", "10", "100 %", "Bien"],
    ["Cliente org-nuev", "1", "0", "—", "Sin conversaciones evaluadas"]]);
  assert.match(document.body.textContent, /3 clientes · 5 agentes · 16 respuestas · 2 clientes con respuestas evaluadas/);

  assert.equal(document.querySelector("[role=alert]"), null, "con el directorio completo no hay aviso");

  await click("Tienda Norte");
  assert.deepEqual(filas().map(f => [f[0], f[1], f[8]]), [["Ventas", "8", "Bien"], ["Cobros", "2", "Bienpocas respuestas"],
    ["Postventaborrador", "0", "Sin conversaciones evaluadas"]]);
});

const elegirEn = async (etiqueta, valor) => {
  const campo = [...document.querySelectorAll("label")].find(l => l.textContent.startsWith(etiqueta)).querySelector("select,input");
  await act(async () => {
    const tipo = campo.tagName === "SELECT" ? window.HTMLSelectElement : window.HTMLInputElement;
    Object.getOwnPropertyDescriptor(tipo.prototype, "value").set.call(campo, valor);
    campo.dispatchEvent(new window.Event(campo.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
};

test("Al cambiar el origen, quien se queda sin respuestas pasa al final y su agente se puede abrir", async () => {
  await mount(consola([], [
    { id: "ag-ventas", nombre: "Ventas", cliente: "org-norte", estado: "active" },
    { id: "ag-cobros", nombre: "Cobros", cliente: "org-norte", estado: "subscription_paused" },
    { id: "ag-citas", nombre: "Citas", cliente: "org-sur", estado: "training" }]), null);
  await elegirEn("Origen", "historical");
  assert.deepEqual(filas().map(f => [f[0], f[1], f[2], f[8]]), [
    ["Tienda Norte", "2", "8", "Bien"], ["Cliente org-sur", "1", "0", "Sin conversaciones evaluadas"]]);
  assert.match(document.body.textContent, /1 clientes con respuestas evaluadas/);

  await elegirEn("Buscar cliente", "TIENDA");
  assert.deepEqual(filas().map(f => f[0]), ["Tienda Norte"]);
  assert.match(document.body.textContent, /Mostrando 1 de 2/);
  await elegirEn("Mostrar", "sin");
  assert.equal(filas().length, 0);
  assert.match(document.body.textContent, /Ningún cliente coincide/);
  await elegirEn("Buscar cliente", "");
  assert.deepEqual(filas().map(f => f[0]), ["Cliente org-sur"]);

  await elegirEn("Mostrar", "todos");
  await click("Tienda Norte");
  assert.deepEqual(filas().map(f => [f[0], f[1], f[8]]), [["Ventas", "8", "Bien"],
    ["Cobrospausado por suscripción", "0", "Sin conversaciones evaluadas"]]);
  await click("Cobros");
  assert.equal(document.querySelector("h1").textContent, "Cobros");
  assert.match(document.body.textContent, /existe en AgentForge, pero no llegó ninguna respuesta/);
  assert.equal(window.location.search, "?cliente=org-norte&agente=ag-cobros&origen=historical");
});

test("Con cientos de clientes se pinta una tanda y el resto con «Ver más»", async () => {
  const normal = consola();
  const organizations = Object.fromEntries(Array.from({ length: 250 }, (_, i) => ["org-" + String(i).padStart(3, "0"), "Cliente " + i]));
  await mount(path => path.startsWith("/api/nombres") ? Response.json({ organizations, agents: [] }) : normal(path), null);
  assert.equal(filas().length, 100);
  await click("Ver 100 más");
  assert.equal(filas().length, 200);
  assert.match(document.body.textContent, /252 clientes/);
});

test("Si AgentForge no entrega el directorio se avisa: la lista no pasa por completa", async () => {
  const normal = consola();
  await mount(path => path.startsWith("/api/nombres")
    ? Response.json({ organizations: {}, agents: [], incomplete: true }) : normal(path), null);
  assert.equal(filas().length, 2);
  assert.match(document.querySelector("[role=alert]").textContent, /No se pudo traer de AgentForge la lista completa/);
});

test("De un cliente a sus agentes, y de un agente a sus respuestas con la organización fijada", async () => {
  const pedidos = [];
  await mount(consola(pedidos), null);
  await click("Tienda Norte");
  assert.deepEqual(filas().map(f => [f[0], f[1], f[8]]), [["Ventas", "8", "Bien"], ["Cobros", "2", "Bienpocas respuestas"]]);
  assert.equal(window.location.search, "?cliente=org-norte");
  assert.equal(new URL(pedidos.findLast(p => p.startsWith("/api/evaluations/agents")), "http://x").searchParams.get("org"),
    "org-norte", "dentro de un cliente sólo se piden sus agentes");

  await click("Ventas");
  assert.equal(document.querySelector("h1").textContent, "Ventas");
  assert.match(document.querySelector("[aria-label='Calidad del agente']").textContent, /Con respaldo100 %de 8 respuestas/);
  assert.match(document.body.textContent, /Comprobaciones sin nota en estas respuestas \(1\)/);
  assert.match(document.body.textContent, /Tarea cumplida y verificada/);
  const resumen = new URL(pedidos.findLast(p => p.startsWith("/api/evaluations/summary")), "http://x").searchParams;
  assert.deepEqual([resumen.get("org"), resumen.get("agent"), resumen.get("mode")], ["org-norte", "ag-ventas", "production"]);

  await click("Clientes");
  assert.equal(window.location.search, "");
  assert.equal(filas().length, 2);
});

test("Un enlace con cliente y agente abre directamente en ese agente", async () => {
  window.history.replaceState(null, "", "/?cliente=org-sur&agente=ag-citas");
  await mount(consola(), null);
  assert.equal(document.querySelector("h1").textContent, "Agente ag-citas");
  assert.match(document.querySelector(".sectionHead .estado").textContent, /Revisar/);
});

test("El período y el origen elegidos viajan en la dirección y vuelven al recargar o compartir", async () => {
  const pedidos = [];
  await mount(consola(pedidos), null);
  const elegir = async (etiqueta, valor) => {
    const select = [...document.querySelectorAll("label")].find(l => l.textContent.startsWith(etiqueta)).querySelector("select");
    await act(async () => { select.value = valor; select.dispatchEvent(new window.Event("change", { bubbles: true })); });
  };
  await elegir("Origen", "regression");
  await elegir("Período", "todo");
  assert.equal(window.location.search, "?periodo=todo&origen=regression");
  await click("Tienda Norte");
  await click("Ventas");
  assert.equal(window.location.search, "?cliente=org-norte&agente=ag-ventas&periodo=todo&origen=regression");
  const resumen = new URL(pedidos.findLast(p => p.startsWith("/api/evaluations/summary")), "http://x").searchParams;
  assert.deepEqual([resumen.get("mode"), resumen.get("since")], ["regression", null]);

  await act(async () => root.unmount());
  pedidos.length = 0;
  await mount(consola(pedidos), null);
  const consulta = new URL(pedidos.find(p => p.startsWith("/api/evaluations/agents")), "http://x").searchParams;
  assert.deepEqual([consulta.get("org"), consulta.get("mode"), consulta.get("since")], ["org-norte", "regression", null]);
  assert.equal(document.querySelector("h1").textContent, "Ventas");
});
