// La consola publicada (modo oidc): sesión sellada, id_token, token de plataforma.
const assert = require("node:assert/strict");
const { test, beforeEach } = require("node:test");
const { generateKeyPairSync, sign } = require("node:crypto");

const { leerConfig, ConfiguracionIncompleta } = require("../build/test/lib/servidor/config.js");
const { sellar, abrir, cookie, leerCookie } = require("../build/test/lib/servidor/sello.js");
const oidc = require("../build/test/lib/servidor/oidc.js");
const { credencialDeEvals, nombresParaLaSesion, olvidarRenovaciones } = require("../build/test/lib/servidor/sesion.js");

const ENV = {
  EVAL_AUTH: "oidc", EVAL_OIDC_ISSUER: "https://panel.test/o/", EVAL_OIDC_CLIENT_ID: "cliente-evals",
  EVAL_OIDC_CLIENT_SECRET: "secreto-del-cliente", EVAL_PUBLIC_URL: "https://evals.test",
  EVAL_SESSION_SECRET: "x".repeat(40), EVAL_API_URL: "http://evals-api:8017",
};
const config = leerConfig(ENV);
const ahora = () => Math.floor(Date.now() / 1000);

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = { ...publicKey.export({ format: "jwk" }), kid: "k1", alg: "RS256", use: "sig" };

function idToken(reclamos, cabecera = { alg: "RS256", kid: "k1", typ: "JWT" }) {
  const b = obj => Buffer.from(JSON.stringify(obj)).toString("base64url");
  const datos = b(cabecera) + "." + b({ iss: "https://panel.test/o", aud: "cliente-evals", sub: "u-1", nonce: "n-1",
    exp: ahora() + 300, iat: ahora(), mfa: true, name: "Root", ...reclamos });
  return datos + "." + sign("RSA-SHA256", Buffer.from(datos), privateKey).toString("base64url");
}

function servidorFalso(rutas) {
  const llamadas = [];
  const buscar = async (url, opciones = {}) => {
    const ruta = new URL(url).pathname;
    llamadas.push({ ruta, opciones });
    const manejar = rutas[ruta];
    if (!manejar) return new Response("{}", { status: 404 });
    return manejar(opciones);
  };
  return { buscar, llamadas };
}
const jwksOk = () => Response.json({ keys: [jwk] });

beforeEach(() => { oidc.olvidarJwks(); olvidarRenovaciones(); });

test("Sin EVAL_AUTH la consola sigue en modo local", () => {
  assert.deepEqual(leerConfig({}), { modo: "local" });
});

test("En modo oidc exige todo lo necesario, un secreto largo y una dirección https", () => {
  assert.throws(() => leerConfig({ EVAL_AUTH: "oidc" }), ConfiguracionIncompleta);
  assert.throws(() => leerConfig({ ...ENV, EVAL_SESSION_SECRET: "corto" }), /32 caracteres/);
  assert.throws(() => leerConfig({ ...ENV, EVAL_PUBLIC_URL: "http://evals.test" }), /https/);
  assert.equal(config.emisor, "https://panel.test/o");
  assert.equal(config.api, "https://panel.test");
});

test("La sesión sellada no se lee con otro propósito, alterada ni vencida", () => {
  const sellado = sellar({ a: 1 }, config.claveDeSesion, "sesion", 60);
  assert.deepEqual(abrir(sellado, config.claveDeSesion, "sesion"), { a: 1 });
  assert.equal(abrir(sellado, config.claveDeSesion, "tx"), null);
  const alterado = sellado.slice(0, -2) + (sellado.endsWith("A") ? "BB" : "AA");
  assert.equal(abrir(alterado, config.claveDeSesion, "sesion"), null);
  assert.equal(abrir(sellar({ a: 1 }, config.claveDeSesion, "sesion", -1), config.claveDeSesion, "sesion"), null);
  assert.equal(abrir(sellado, leerConfig({ ...ENV, EVAL_SESSION_SECRET: "y".repeat(40) }).claveDeSesion, "sesion"), null);
});

test("La cookie publicada es __Host-, HttpOnly, Secure y SameSite=Lax", () => {
  const valor = cookie("evals_sesion", "abc", { maxAge: 60, segura: true });
  assert.match(valor, /^__Host-evals_sesion=abc; Path=\/; HttpOnly; SameSite=Lax; Max-Age=60; Secure$/);
  assert.equal(leerCookie("otra=1; __Host-evals_sesion=abc", "evals_sesion", true), "abc");
  assert.equal(leerCookie("evals_sesion=abc", "evals_sesion", true), undefined);
});

test("La autorización pide PKCE S256, nonce, state y autenticación reciente", () => {
  const tx = oidc.nuevaTransaccion("//otro.sitio");
  const url = new URL(oidc.urlDeAutorizacion(config, tx));
  assert.equal(url.origin + url.pathname, "https://panel.test/o/authorize/");
  const q = Object.fromEntries(url.searchParams);
  assert.equal(q.client_id, "cliente-evals");
  assert.equal(q.redirect_uri, "https://evals.test/api/auth/callback");
  assert.equal(q.code_challenge_method, "S256");
  assert.equal(q.max_age, "300");
  assert.equal(q.state, tx.state);
  assert.equal(q.nonce, tx.nonce);
  assert.notEqual(q.code_challenge, tx.verificador);
  assert.equal(tx.volver, "/", "un destino de otro sitio se descarta");
});

test("El id_token sólo vale firmado por AgentForge, para esta consola y con su nonce", async () => {
  const { buscar } = servidorFalso({ "/o/.well-known/jwks.json": jwksOk });
  const identidad = await oidc.verificarIdToken(config, idToken({}), "n-1", buscar);
  assert.deepEqual(identidad, { sub: "u-1", mfa: true, name: "Root", email: undefined });

  for (const [caso, token, nonce] of [
    ["otro emisor", idToken({ iss: "https://otro.test/o" }), "n-1"],
    ["otra audiencia", idToken({ aud: "sentinel" }), "n-1"],
    ["otro nonce", idToken({}), "n-2"],
    ["vencido", idToken({ exp: ahora() - 3600 }), "n-1"],
    ["sin firma", idToken({}, { alg: "none", kid: "k1" }), "n-1"],
    ["clave desconocida", idToken({}, { alg: "RS256", kid: "k9" }), "n-1"],
    ["firma alterada", idToken({}).slice(0, -4) + "AAAA", "n-1"],
  ]) {
    await assert.rejects(oidc.verificarIdToken(config, token, nonce, buscar), oidc.ErrorDeAcceso, caso);
  }
});

test("El token de plataforma se pide con el access token y distingue por qué se niega", async () => {
  let respuesta = () => Response.json({ token: "jwt-de-plataforma", expires_in: 300 });
  const { buscar, llamadas } = servidorFalso({ "/api/platform/evals/token/": () => respuesta() });

  const ev = await oidc.tokenDePlataforma(config, "at-1", buscar);
  assert.equal(ev.token, "jwt-de-plataforma");
  assert.equal(llamadas[0].opciones.headers.Authorization, "Bearer at-1");
  assert.equal(llamadas[0].opciones.method, "POST");

  respuesta = () => Response.json({ error: { error_code: "step_up_required" } }, { status: 403 });
  await assert.rejects(oidc.tokenDePlataforma(config, "at-1", buscar), { codigo: "falta_segundo_factor" });
  respuesta = () => Response.json({ error: { error_code: "permission_denied" } }, { status: 403 });
  await assert.rejects(oidc.tokenDePlataforma(config, "at-1", buscar), { codigo: "no_es_plataforma" });
  respuesta = () => new Response("{}", { status: 401 });
  await assert.rejects(oidc.tokenDePlataforma(config, "at-1", buscar), { codigo: "sesion_vencida" });
});

function sesion(extra) {
  return { usuario: { sub: "u-1" }, at: "at-1", atHasta: ahora() + 200, rt: "rt-1", ...extra };
}

test("Un JWT de evals vigente se reutiliza sin llamar a AgentForge", async () => {
  const { buscar, llamadas } = servidorFalso({});
  const r = await credencialDeEvals(config, sesion({ ev: { token: "jwt", hasta: ahora() + 200 } }), buscar);
  assert.deepEqual([r.token, r.cambio, llamadas.length], ["jwt", false, 0]);
});

test("Con el access token vencido renueva una sola vez aunque lleguen dos peticiones a la vez", async () => {
  let renovaciones = 0;
  const { buscar, llamadas } = servidorFalso({
    "/o/token/": async opciones => {
      renovaciones += 1;
      assert.match(String(opciones.body), /grant_type=refresh_token&refresh_token=rt-1/);
      assert.match(opciones.headers.Authorization, /^Basic /);
      await new Promise(r => setTimeout(r, 20));
      return Response.json({ access_token: "at-2", refresh_token: "rt-2", expires_in: 300 });
    },
    "/api/platform/evals/token/": () => Response.json({ token: "jwt-2", expires_in: 300 }),
  });
  const vieja = sesion({ atHasta: ahora() - 1 });

  const [a, b] = await Promise.all([credencialDeEvals(config, vieja, buscar), credencialDeEvals(config, vieja, buscar)]);

  assert.equal(renovaciones, 1);
  for (const r of [a, b]) {
    assert.deepEqual([r.token, r.cambio, r.sesion.at, r.sesion.rt], ["jwt-2", true, "at-2", "rt-2"]);
  }
  assert.ok(llamadas.filter(l => l.ruta === "/api/platform/evals/token/")
    .every(l => l.opciones.headers.Authorization === "Bearer at-2"));
});

test("Sin refresh token, o con uno revocado, la sesión vence", async () => {
  const { buscar } = servidorFalso({ "/o/token/": () => Response.json({ error: "invalid_grant" }, { status: 400 }) });
  await assert.rejects(credencialDeEvals(config, sesion({ atHasta: ahora() - 1, rt: undefined }), buscar),
    { codigo: "sesion_vencida" });
  await assert.rejects(credencialDeEvals(config, sesion({ atHasta: ahora() - 1 }), buscar), { codigo: "sesion_vencida" });
});

test("Una cuenta que dejó de ser de plataforma pierde el acceso en la siguiente renovación del JWT", async () => {
  const { buscar } = servidorFalso({
    "/api/platform/evals/token/": () => Response.json({ error: { error_code: "permission_denied" } }, { status: 403 }),
  });
  await assert.rejects(credencialDeEvals(config, sesion({ ev: { token: "viejo", hasta: ahora() + 10 } }), buscar),
    { codigo: "no_es_plataforma" });
});

test("Bajo una ruta del panel la cookie es __Secure- y sólo viaja a esa ruta", () => {
  const valor = cookie("evals_sesion", "abc", { maxAge: 60, segura: true, ruta: "/evaluaciones" });
  assert.match(valor, /^__Secure-evals_sesion=abc; Path=\/evaluaciones; HttpOnly; SameSite=Lax; Max-Age=60; Secure$/);
  assert.equal(leerCookie("__Secure-evals_sesion=abc", "evals_sesion", true, "/evaluaciones"), "abc");
  assert.equal(leerCookie("__Host-evals_sesion=abc", "evals_sesion", true, "/evaluaciones"), undefined);
});

test("Bajo una ruta del panel el retorno OIDC vuelve a esa ruta", () => {
  const enRuta = leerConfig({ ...ENV, EVAL_PUBLIC_URL: "https://panel.test/evaluaciones/" });
  assert.equal(enRuta.urlPublica, "https://panel.test/evaluaciones");
  const url = new URL(oidc.urlDeAutorizacion(enRuta, oidc.nuevaTransaccion()));
  assert.equal(url.searchParams.get("redirect_uri"), "https://panel.test/evaluaciones/api/auth/callback");
});

test("Los nombres de las organizaciones se piden con el access token y sólo dejan pasar id y nombre", async () => {
  const { buscar, llamadas } = servidorFalso({ "/api/platform/evals/organizaciones/": () => Response.json({ organizations: [
    { id: "o-1", name: " Tienda Norte " }, { id: "o-2", name: "" }, { id: 3, name: "Sin id de texto" }, null],
    agents: [{ id: "a-1", name: " Ventas ", organization: "o-1", status: "draft", secreto: "no pasa" },
      { id: "a-2", organization: "o-2" }, { id: "a-3", name: "Sin organización" }, null] }) });
  const r = await nombresParaLaSesion(config, sesion(), buscar);
  assert.deepEqual([r.nombres, r.cambio, r.incompleto], [{ "o-1": "Tienda Norte", "o-2": "" }, false, undefined],
    "una organización sin nombre sigue contando como cliente");
  assert.deepEqual(r.agentes, [{ id: "a-1", cliente: "o-1", nombre: "Ventas", estado: "draft" },
    { id: "a-2", cliente: "o-2", nombre: "", estado: "" }]);
  assert.equal(llamadas[0].opciones.headers.Authorization, "Bearer at-1");
});

test("Si AgentForge no entrega los nombres la consola sigue, y con el access token vencido renueva antes", async () => {
  const caido = servidorFalso({ "/api/platform/evals/organizaciones/": () => new Response("{}", { status: 404 }) });
  const aMedias = servidorFalso({ "/api/platform/evals/organizaciones/": () => Response.json({ organizations: [] }) });
  assert.equal((await nombresParaLaSesion(config, sesion(), aMedias.buscar)).incompleto, true, "un 200 sin la lista de agentes no es un directorio vacío");
  const sinDirectorio = await nombresParaLaSesion(config, sesion(), caido.buscar);
  assert.deepEqual([sinDirectorio.nombres, sinDirectorio.incompleto], [{}, true], "se sabe que la lista no está completa");
  const sinRed = async () => { throw new Error("sin red"); };
  assert.deepEqual((await nombresParaLaSesion(config, sesion(), sinRed)).nombres, {});

  const { buscar, llamadas } = servidorFalso({
    "/o/token/": () => Response.json({ access_token: "at-2", refresh_token: "rt-2", expires_in: 300 }),
    "/api/platform/evals/organizaciones/": () => Response.json({ organizations: [{ id: "o-1", name: "Norte" }], agents: [] }),
  });
  const vieja = sesion({ atHasta: ahora() - 1, ev: { token: "jwt", hasta: ahora() + 200 } });
  const r = await nombresParaLaSesion(config, vieja, buscar);
  assert.deepEqual([r.cambio, r.sesion.at, r.sesion.rt, r.sesion.ev.token, r.nombres], [true, "at-2", "rt-2", "jwt", { "o-1": "Norte" }]);
  assert.equal(llamadas.at(-1).opciones.headers.Authorization, "Bearer at-2");
});

test("Un access token rechazado al pedir los nombres se renueva una vez; sin refresh, la sesión vence", async () => {
  let rechazos = 1;
  const { buscar } = servidorFalso({
    "/o/token/": () => Response.json({ access_token: "at-2", refresh_token: "rt-2", expires_in: 300 }),
    "/api/platform/evals/organizaciones/": () => rechazos-- > 0 ? new Response("{}", { status: 401 })
      : Response.json({ organizations: [{ id: "o-1", name: "Norte" }], agents: [] }),
  });
  assert.deepEqual((await nombresParaLaSesion(config, sesion(), buscar)).nombres, { "o-1": "Norte" });
  const siempre401 = servidorFalso({ "/api/platform/evals/organizaciones/": () => new Response("{}", { status: 401 }) });
  await assert.rejects(nombresParaLaSesion(config, sesion({ rt: undefined }), siempre401.buscar), { codigo: "sesion_vencida" });
});

test("Pedir sólo un JWT de evals no reescribe los tokens OIDC: una respuesta tardía no repone un refresh ya gastado", async () => {
  const { cookiesDeSesion, leerSesion, borrarSesion } = require("../build/test/lib/servidor/http.js");
  const valor = c => c.split(";")[0];
  const pedir = cookies => new Request("https://evals.test/", { headers: { cookie: cookies.map(valor).join("; ") } });
  const inicial = sesion({ ev: { token: "jwt-1", hasta: ahora() + 200 } });
  const alEntrar = cookiesDeSesion(inicial, config, { oidc: true });
  assert.deepEqual(alEntrar.map(c => valor(c).split("=")[0]), ["__Host-evals_sesion", "__Host-evals_ev"]);
  assert.deepEqual(leerSesion(pedir(alEntrar), config), inicial);

  // Una petición sólo consiguió un JWT nuevo; otra, a la vez, renovó los tokens OIDC.
  const soloJwt = cookiesDeSesion({ ...inicial, ev: { token: "jwt-2", hasta: ahora() + 200 } }, config, { oidc: false });
  assert.deepEqual(soloJwt.map(c => valor(c).split("=")[0]), ["__Host-evals_ev"]);
  const renovada = cookiesDeSesion(sesion({ at: "at-2", rt: "rt-2" }), config, { oidc: true });
  assert.equal(renovada.length, 1, "sin JWT nuevo no se toca la cookie del JWT");
  const final = leerSesion(pedir([...renovada, ...soloJwt]), config);
  assert.deepEqual([final.at, final.rt, final.ev.token], ["at-2", "rt-2", "jwt-2"]);

  const ajeno = cookiesDeSesion(sesion({ usuario: { sub: "u-2" }, ev: { token: "jwt-de-otra-persona", hasta: ahora() + 200 } }), config, { oidc: false });
  assert.equal(leerSesion(pedir([...renovada, ...ajeno]), config).ev, undefined, "el JWT de otra persona no se usa");
  assert.equal(borrarSesion(config).length, 2);
});

test("La credencial de evals dice si además renovó los tokens OIDC", async () => {
  const { buscar } = servidorFalso({
    "/o/token/": () => Response.json({ access_token: "at-2", refresh_token: "rt-2", expires_in: 300 }),
    "/api/platform/evals/token/": () => Response.json({ token: "jwt", expires_in: 300 }),
  });
  assert.deepEqual([(await credencialDeEvals(config, sesion(), buscar)).renovada,
    (await credencialDeEvals(config, sesion({ atHasta: ahora() - 1 }), buscar)).renovada], [false, true]);
});
