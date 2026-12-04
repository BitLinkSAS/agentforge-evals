// Vista de observabilidad con datos reales (src/lib/observabilidad.ts).
const assert = require("node:assert/strict");
const { test } = require("node:test");
const o = require("../build/test/lib/observabilidad.js");

const LIMITES = Array.from({ length: 80 }, (_, i) => Math.round(10 * 1.15 ** i * 10) / 10);
const dia = (tenant, agente, day, extra = {}) => ({
  tenant, agent_id: agente, day, runs: 2, verified: 1, resolved: 1, safety_reviewed: 2, critical: 0, cost_known: 2, cost_usd: 0.5,
  tokens_known: 2, input_tokens: 100, output_tokens: 10, cached_input_tokens: 20, judge_calls: 1, judge_input_tokens: 600,
  judge_output_tokens: 70, latency: { "10": 1, "40": 1 }, metrics: {}, ...extra,
});
const agente = (tenant, id, extra = {}) => ({ tenant, agent_id: id, agent_name: null, model: "m", versions: [], regressions: [], ...extra });
const met = (scored, sum, extra = {}) => ({ scored, sum, missing_evidence: 0, not_applicable: 0, other: 0, ...extra });

test("El árbol agrupa por empresa con su nombre y sólo trae agentes con ejecuciones", () => {
  const datos = { latency_bounds_ms: LIMITES, days: [], recent: [],
    agents: [agente("t2", "b"), agente("t1", "a", { agent_name: "Ventas" }), agente("t1", "c")] };
  const dir = { nombres: { t1: "Zapatería", t2: "Aurora" }, agentes: [{ id: "c", nombre: "Cobros", cliente: "t1", estado: "activo" }] };
  const n = o.arbol(datos, dir);
  assert.deepEqual(n.root.hijos.map(id => n[id].nombre), ["Aurora", "Zapatería"]);
  assert.deepEqual(n[n.root.hijos[1]].hijos.map(id => n[id].nombre), ["Cobros", "Ventas"]);
  assert.equal(o.hojas(n, "root").length, 3);
  assert.deepEqual(o.ruta(n, o.idAgente("t1", "a")).map(x => x.nivel), ["root", "org", "agent"]);
});

test("La serie suma sólo los agentes y días pedidos, y los indicadores salen de las métricas", () => {
  const datos = { latency_bounds_ms: LIMITES, agents: [], recent: [], days: [
    dia("t", "a", "2026-12-01", { metrics: { technical_error: met(2, 1), grounded_response: met(2, 2), abstention: met(2, 2),
      permitted_tool_calls: met(2, 1) } }),
    dia("t", "b", "2026-12-01"), dia("t", "a", "2026-11-01"),
  ] };
  const [d] = o.serie(datos, [o.idAgente("t", "a")], ["2026-12-01"]);
  assert.equal(d.runs, 2);
  assert.equal(o.errores(d), 1);
  assert.equal(o.exitoTecnico(d), 0.5);
  // Abstención es neutral: fuera del índice. Errores cuenta invertido.
  assert.equal(o.indiceDeCalidad(d), (0.5 + 1 + 0.5) / 3);
  assert.equal(o.incidentes(d), 1);
  assert.equal(o.evaluaciones(d), 8);
  assert.equal(o.indiceDeCalidad(o.diaVacio()), null);
});

test("El percentil sale del centro de la cubeta y suma bien varios días", () => {
  const t = o.total([o.sumar(o.diaVacio(), dia("t", "a", "x")), o.sumar(o.diaVacio(), dia("t", "a", "y"))]);
  assert.equal(t.latency.get(10), 2);
  const p50 = o.percentil(t.latency, 0.5, LIMITES), p95 = o.percentil(t.latency, 0.95, LIMITES);
  assert.ok(p50 > LIMITES[9] && p50 <= LIMITES[10]);
  assert.ok(p95 > LIMITES[39] && p95 <= LIMITES[40]);
  assert.equal(o.percentil(new Map(), 0.95, LIMITES), null);
  assert.equal(o.percentil(new Map([[80, 1]]), 0.95, LIMITES), LIMITES[79]);
});

test("El semáforo respeta el sentido de cada métrica", () => {
  assert.equal(o.salud(o.metrica("grounded_response"), { valor: 0.95 }), "good");
  assert.equal(o.salud(o.metrica("grounded_response"), { valor: 0.8 }), "warning");
  assert.equal(o.salud(o.metrica("grounded_response"), { valor: 0.6 }), "critical");
  assert.equal(o.salud(o.metrica("technical_error"), { valor: 0 }), "good");
  assert.equal(o.salud(o.metrica("technical_error"), { valor: 0.02 }), "warning");
  assert.equal(o.salud(o.metrica("technical_error"), { valor: 0.05 }), "critical");
  assert.equal(o.salud(o.metrica("nueva_metrica"), null), "na");
  assert.equal(o.metrica("nueva_metrica").nombre, "nueva_metrica");
});

test("Los cambios de versión se marcan con su regresión y la ventana termina hoy", () => {
  const dias = o.ventana(new Date("2026-12-04T23:00:00Z"), 3);
  assert.deepEqual(dias, ["2026-12-02", "2026-12-03", "2026-12-04"]);
  const a = agente("t", "a", { agent_name: "Ventas",
    versions: [{ version: "sha256:aaaa1111", first_seen: "2026-11-01T00:00:00+00:00", last_seen: "2026-12-01T00:00:00+00:00", runs: 3 },
      { version: "sha256:bbbb2222", first_seen: "2026-12-03T10:00:00+00:00", last_seen: "2026-12-04T00:00:00+00:00", runs: 1 }],
    regressions: [{ id: 1, tag: "v2-bbbb2222", status: "done", verdict: "passed", config_hash: "sha256:bbbb2222", updated: "2026-12-03T11:00:00+00:00" }] });
  const n = o.arbol({ latency_bounds_ms: LIMITES, days: [], recent: [], agents: [a] }, { nombres: {}, agentes: [] });
  assert.deepEqual(o.despliegues(n, [o.idAgente("t", "a")], dias), [{ index: 1, label: "Ventas v2 · bbbb2222 · regresión aprobada" }]);
  assert.equal(o.versionVigente(a).version, "sha256:bbbb2222");
  assert.equal(o.nombreDeVersion(a, "sha256:aaaa1111"), "aaaa1111");
});

test("Los pasos de una traza forman un árbol y los veredictos vigentes son los del trabajo más reciente", () => {
  const ev = { spans: [
    { span_id: "h", parent_span_id: "r", kind: "tool", duration_ms: 50, status: "ok", attributes: { "gen_ai.tool.name": "buscar", "agentforge.simulated": true } },
    { span_id: "r", kind: "agent", duration_ms: 200, status: "ok", attributes: { "agentforge.agent_name": "Ventas" } },
    { span_id: "l", parent_span_id: "r", kind: "llm", status: "error", attributes: { "gen_ai.request.model": "m" } },
    { span_id: "x", parent_span_id: "perdido", kind: "llm", attributes: {} }, "basura",
  ] };
  assert.deepEqual(o.pasos(ev).map(p => [p.nombre, p.profundidad, p.estado, p.duracion]),
    [["Ventas", 0, "ok", 200], ["buscar", 1, "ok", 50], ["m", 1, "error", null], ["llm", 0, "unknown", null]]);
  assert.equal(o.pasos(ev)[1].detalle, "simulada");
  assert.deepEqual(o.pasos({}), []);
  const vs = o.veredictos([
    { status: "done", results: [{ metric: "judged_groundedness", state: "scored", score: 1 }] },
    { status: "error", results: [] },
    { status: "done", results: [{ metric: "judged_groundedness", state: "scored", score: 0 }, { metric: "abstention", state: "scored", score: 0 }] },
  ]);
  assert.deepEqual(vs, [{ metrica: "judged_groundedness", estado: "scored", puntuacion: 1 }, { metrica: "abstention", estado: "scored", puntuacion: 0 }]);
});
