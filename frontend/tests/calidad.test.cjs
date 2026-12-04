// El semáforo y la agregación por cliente (src/lib/calidad.ts).
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { calidadDe, estadoDe, filtrar, muestraDe, indiceDeRegistrados, porCliente, registradoDe, sinEvidencia, nombreDelAgente, nombreDelCliente } = require("../build/test/lib/calidad.js");

const m = (scored, mean, missing = 0) => ({ scored, mean, missing_evidence: missing, not_applicable: 0, other: 0 });
const agente = (tenant, id, total, metrics, ultima = "2026-12-01T00:00:00+00:00") =>
  ({ tenant, agent_id: id, agent_name: null, total, evaluated: total, last_recorded_at: ultima, metrics });
const indicador = valor => ({ valor, n: valor == null ? 0 : 10 });
const calidad = (respaldo, abstencion, errores, herramientas) =>
  ({ respaldo: indicador(respaldo), abstencion: indicador(abstencion), errores: indicador(errores), herramientas: indicador(herramientas) });

test("La calidad de varios agentes pondera por respuestas puntuadas e ignora lo que no puntuó", () => {
  const c = calidadDe([
    agente("o", "a", 8, { grounded_response: m(8, 1), technical_error: m(8, 0) }),
    agente("o", "b", 2, { grounded_response: m(2, 0), technical_error: m(0, null, 2) }),
  ]);
  assert.deepEqual(c.respaldo, { valor: 0.8, n: 10 });
  assert.deepEqual(c.errores, { valor: 0, n: 8 });
  assert.deepEqual(c.herramientas, { valor: null, n: 0 });
});

test("El semáforo: revisar gana a atención, y sin ningún dato no opina", () => {
  assert.equal(estadoDe(calidad(1, 0, 0, 1)), "bien");
  assert.equal(estadoDe(calidad(null, null, null, null)), "sin_datos");
  assert.equal(estadoDe(calidad(1, null, null, null)), "bien", "con un solo indicador ya opina");
  assert.equal(estadoDe(calidad(1, 0, 0.01, 1)), "atencion", "cualquier error técnico");
  assert.equal(estadoDe(calidad(0.85, 0, 0, 1)), "atencion");
  assert.equal(estadoDe(calidad(1, 0.4, 0, 1)), "atencion");
  assert.equal(estadoDe(calidad(1, 0, 0, 0.9)), "atencion");
  assert.equal(estadoDe(calidad(1, 0, 0.05, 1)), "revisar");
  assert.equal(estadoDe(calidad(0.69, 0, 0, 1)), "revisar");
  assert.equal(estadoDe(calidad(1, 0, 0, 0.79)), "revisar");
  assert.equal(estadoDe(calidad(0.9, 0.3, 0, 0.95)), "bien", "justo en el umbral todavía está bien");
});

test("Una fila por cliente, primero los que hay que revisar y luego por volumen", () => {
  const filas = porCliente([
    agente("grande", "a", 50, { grounded_response: m(50, 1) }, "2026-12-01T00:00:00+00:00"),
    agente("grande", "b", 5, { grounded_response: m(5, 1) }, "2026-12-03T00:00:00+00:00"),
    agente("chico", "c", 3, { grounded_response: m(3, 1) }),
    agente("mal", "d", 4, { technical_error: m(4, 1) }),
    agente("mudo", "e", 9, {}),
  ]);
  assert.deepEqual(filas.map(f => [f.tenant, f.estado, f.total, f.agentes.length]),
    [["mal", "revisar", 4, 1], ["grande", "bien", 55, 2], ["chico", "bien", 3, 1], ["mudo", "sin_datos", 9, 1]]);
  assert.equal(filas[1].ultima, "2026-12-03T00:00:00+00:00");
});

test("Con el directorio salen todos los clientes y agentes; los que no tienen respuestas, al final", () => {
  const directorio = { nombres: { grande: "Zeta", vacio: "Beta", nuevo: "Alfa" }, agentes: [
    { id: "a", nombre: "Ventas", cliente: "grande", estado: "active" },
    { id: "z", nombre: "Soporte", cliente: "grande", estado: "draft" },
    { id: "n", nombre: "Citas", cliente: "nuevo", estado: "active" },
    { id: "h", nombre: "Huérfano", cliente: "sin-nombre", estado: "inactive" }] };
  const filas = porCliente([agente("grande", "a", 50, { grounded_response: m(50, 1) }),
    agente("borrado", "x", 2, { grounded_response: m(2, 1) })], directorio);
  assert.deepEqual(filas.map(f => [f.tenant, f.estado, f.total, f.agentes.length, f.sinEvaluar.map(r => r.id)]), [
    ["grande", "bien", 50, 1, ["z"]], ["borrado", "bien", 2, 1, []],
    ["nuevo", "sin_datos", 0, 0, ["n"]], ["sin-nombre", "sin_datos", 0, 0, ["h"]], ["vacio", "sin_datos", 0, 0, []]]);
  assert.equal(nombreDelAgente({ agent_id: "a", agent_name: null }, directorio.agentes[0]), "Ventas");
  assert.equal(nombreDelAgente({ agent_id: "a", agent_name: "Firmado" }, directorio.agentes[0]), "Firmado");
});

test("Un agente sólo toma nombre y situación de su registro en ese mismo cliente", () => {
  const directorio = { nombres: { a: "A", b: "B" }, agentes: [{ id: "x", nombre: "De B", cliente: "b", estado: "draft" }] };
  const indice = indiceDeRegistrados(directorio);
  assert.equal(registradoDe(indice, "a", "x"), undefined);
  assert.equal(registradoDe(indice, "b", "x").nombre, "De B");
  assert.equal(registradoDe(indice, "b", null), undefined);
  const filas = porCliente([agente("a", "x", 2, { grounded_response: m(2, 1) })], directorio);
  assert.deepEqual(filas.map(f => [f.tenant, f.agentes.length, f.sinEvaluar.length]), [["a", 1, 0], ["b", 0, 1]]);
});

test("Dos ids que sólo difieren en mayúsculas son dos agentes: no se mezclan sus números", () => {
  const filas = porCliente([agente("t", "Ventas", 4, { grounded_response: m(4, 1) }),
    agente("t", "ventas", 2, { grounded_response: m(2, 0) }), agente("T", "x", 1, {})]);
  assert.deepEqual(filas.map(f => [f.tenant, f.agentes.map(a => a.agent_id)]), [["t", ["Ventas", "ventas"]], ["T", ["x"]]]);
});

test("Un cliente sin nombre sigue en la lista, con su id corto", () => {
  const filas = porCliente([], { nombres: { "12345678-aaaa": "" }, agentes: [] });
  assert.deepEqual(filas.map(f => [f.tenant, f.estado]), [["12345678-aaaa", "sin_datos"]]);
  assert.equal(nombreDelCliente("12345678-aaaa", { "12345678-aaaa": "" }), "Cliente 12345678");
});

test("La lista se filtra por nombre sin tildes ni mayúsculas y por si tiene respuestas", () => {
  const nombres = { a: "Clínica Sonrisa", b: "Mercado Brisario" };
  const filas = porCliente([agente("a", "x", 3, { grounded_response: m(3, 1) })], { nombres, agentes: [] });
  const ids = (texto, mostrar) => filtrar(filas, nombres, texto, mostrar).map(f => f.tenant);
  assert.deepEqual([ids("", "todos"), ids("clinica", "todos"), ids(" BRIS ", "todos"), ids("", "con"), ids("", "sin"), ids("clinica", "sin")],
    [["a", "b"], ["a"], ["b"], ["a"], ["b"], []]);
});

test("Las comprobaciones que nunca puntuaron por falta de referencia van aparte", () => {
  const aparte = sinEvidencia([
    agente("o", "a", 5, { grounded_response: m(5, 1), verified_task_completion: m(0, null, 5), permitted_tool_calls: m(0, null) }),
    agente("o", "b", 2, { verified_task_completion: m(0, null, 2), id_based_context_recall: m(1, 1, 1) }),
  ]);
  assert.deepEqual(aparte, [{ metrica: "verified_task_completion", respuestas: 7 }]);
});

test("Sin nombre se muestra un id corto, nunca un hueco", () => {
  assert.equal(nombreDelAgente({ agent_id: "1d29ced4-d22b-4c30", agent_name: null }), "Agente 1d29ced4");
  assert.equal(nombreDelAgente({ agent_id: "x", agent_name: "Sofía" }), "Sofía");
  assert.equal(nombreDelCliente("820fc9ad-aab5", {}), "Cliente 820fc9ad");
  assert.equal(nombreDelCliente("820fc9ad-aab5", { "820fc9ad-aab5": "Mercado" }), "Mercado");
});

test("La muestra del semáforo son las respuestas con nota, no las recibidas", () => {
  const mil = calidadDe([agente("o", "a", 1000, { tool_call_success_rate: m(1, 1) })]);
  assert.equal(muestraDe(mil), 1, "mil respuestas recibidas, una sola con nota");
  assert.equal(muestraDe(calidadDe([agente("o", "a", 9, { grounded_response: m(9, 1), tool_call_success_rate: m(2, 1) })])), 9);
  assert.equal(muestraDe(calidadDe([agente("o", "a", 9, {})])), 0);
});
