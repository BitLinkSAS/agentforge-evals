// Cliente OIDC de Django (app `sso` de agentforge-api): código de autorización
// con PKCE S256 y `client_secret_basic`, como Sentinel en modo enterprise.
import { createHash, createPublicKey, randomBytes, verify, type JsonWebKey } from "node:crypto";

import type { ConfigOidc } from "./config";

export type Buscar = typeof fetch;

export interface Transaccion { state: string; nonce: string; verificador: string; volver: string }

export interface Tokens { access_token: string; refresh_token?: string; id_token?: string; expires_in?: number }

export interface Identidad { sub: string; name?: string; email?: string; mfa: boolean }

export class ErrorDeAcceso extends Error {
  constructor(readonly codigo: string, mensaje: string) { super(mensaje); }
}

const b64url = (datos: Buffer) => datos.toString("base64url");

export function nuevaTransaccion(volver = "/"): Transaccion {
  return {state: b64url(randomBytes(24)), nonce: b64url(randomBytes(24)), verificador: b64url(randomBytes(48)),
    volver: volver.startsWith("/") && !volver.startsWith("//") ? volver : "/"};
}

export const urlDeRetorno = (config: ConfigOidc) => `${config.urlPublica}/api/auth/callback`;

export function urlDeAutorizacion(config: ConfigOidc, tx: Transaccion): string {
  const url = new URL(`${config.emisor}/authorize/`);
  url.search = new URLSearchParams({
    response_type: "code", client_id: config.clienteId, redirect_uri: urlDeRetorno(config),
    scope: "openid profile email", state: tx.state, nonce: tx.nonce,
    code_challenge: b64url(createHash("sha256").update(tx.verificador).digest()), code_challenge_method: "S256",
    // Leer las conversaciones de todos los clientes pide una autenticación reciente.
    max_age: "300",
  }).toString();
  return url.toString();
}

function basic(config: ConfigOidc) {
  // RFC 6749 §2.3.1: id y secreto van codificados como formulario antes del Basic.
  const par = `${encodeURIComponent(config.clienteId)}:${encodeURIComponent(config.secretoDelCliente)}`;
  return "Basic " + Buffer.from(par).toString("base64");
}

async function pedirTokens(config: ConfigOidc, cuerpo: Record<string, string>, buscar: Buscar): Promise<Tokens> {
  const respuesta = await buscar(`${config.api}/o/token/`, {
    method: "POST", cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
    headers: {Authorization: basic(config), "Content-Type": "application/x-www-form-urlencoded"},
    body: new URLSearchParams(cuerpo).toString(),
  });
  if (!respuesta.ok) throw new ErrorDeAcceso("canje_rechazado", "AgentForge no aceptó el inicio de sesión.");
  const tokens = await respuesta.json() as Tokens;
  if (typeof tokens?.access_token !== "string") throw new ErrorDeAcceso("canje_rechazado", "Respuesta de tokens inválida.");
  return tokens;
}

export const canjearCodigo = (config: ConfigOidc, codigo: string, tx: Transaccion, buscar: Buscar = fetch) =>
  pedirTokens(config, {grant_type: "authorization_code", code: codigo, redirect_uri: urlDeRetorno(config),
    code_verifier: tx.verificador}, buscar);

export const renovar = (config: ConfigOidc, refresco: string, buscar: Buscar = fetch) =>
  pedirTokens(config, {grant_type: "refresh_token", refresh_token: refresco}, buscar);

let jwksEnMemoria: {claves: JsonWebKey[]; hasta: number} | null = null;

async function jwks(config: ConfigOidc, buscar: Buscar, forzar: boolean): Promise<JsonWebKey[]> {
  if (!forzar && jwksEnMemoria && jwksEnMemoria.hasta > Date.now()) return jwksEnMemoria.claves;
  const respuesta = await buscar(`${config.api}/o/.well-known/jwks.json`,
    {cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000)});
  if (!respuesta.ok) throw new ErrorDeAcceso("jwks_no_disponible", "No se pudo leer la clave pública de AgentForge.");
  const claves = ((await respuesta.json())?.keys ?? []) as JsonWebKey[];
  jwksEnMemoria = {claves, hasta: Date.now() + 10 * 60 * 1000};
  return claves;
}

export function olvidarJwks() { jwksEnMemoria = null; }

/** Firma RS256 con una clave del JWKS, `iss` exacto, `aud`, `nonce` y vigencia. */
export async function verificarIdToken(config: ConfigOidc, idToken: string, nonce: string,
  buscar: Buscar = fetch, ahora = Math.floor(Date.now() / 1000)): Promise<Identidad> {
  const partes = idToken.split(".");
  if (partes.length !== 3) throw new ErrorDeAcceso("id_token_invalido", "id_token mal formado.");
  const [cabecera64, reclamos64, firma64] = partes;
  let cabecera: {alg?: string; kid?: string}, reclamos: Record<string, unknown>;
  try {
    cabecera = JSON.parse(Buffer.from(cabecera64, "base64url").toString());
    reclamos = JSON.parse(Buffer.from(reclamos64, "base64url").toString());
  } catch {
    throw new ErrorDeAcceso("id_token_invalido", "id_token mal formado.");
  }
  if (cabecera.alg !== "RS256" || !cabecera.kid) throw new ErrorDeAcceso("id_token_invalido", "Algoritmo no admitido.");
  // Una clave nueva tras una rotación: se vuelve a leer el JWKS una sola vez.
  let jwk = (await jwks(config, buscar, false)).find(k => k.kid === cabecera.kid);
  if (!jwk) jwk = (await jwks(config, buscar, true)).find(k => k.kid === cabecera.kid);
  if (!jwk) throw new ErrorDeAcceso("id_token_invalido", "Clave de firma desconocida.");
  const valida = verify("RSA-SHA256", Buffer.from(`${cabecera64}.${reclamos64}`),
    createPublicKey({key: jwk, format: "jwk"}), Buffer.from(firma64, "base64url"));
  if (!valida) throw new ErrorDeAcceso("id_token_invalido", "Firma inválida.");
  const audiencia = Array.isArray(reclamos.aud) ? reclamos.aud : [reclamos.aud];
  const holgura = 60;
  if (reclamos.iss !== config.emisor || !audiencia.includes(config.clienteId) || reclamos.nonce !== nonce
    || typeof reclamos.exp !== "number" || reclamos.exp + holgura < ahora
    || typeof reclamos.sub !== "string" || !reclamos.sub) {
    throw new ErrorDeAcceso("id_token_invalido", "El id_token no es para esta consola.");
  }
  return {sub: reclamos.sub, mfa: reclamos.mfa === true,
    name: typeof reclamos.name === "string" ? reclamos.name : undefined,
    email: typeof reclamos.email === "string" ? reclamos.email : undefined};
}

export interface TokenDeEvals { token: string; hasta: number }

/** El JWT de plataforma de evals (contrato 04), pedido con el access token de la consola. */
export async function tokenDePlataforma(config: ConfigOidc, accessToken: string, buscar: Buscar = fetch,
  ahora = Math.floor(Date.now() / 1000)): Promise<TokenDeEvals> {
  const respuesta = await buscar(`${config.api}/api/platform/evals/token/`, {
    method: "POST", cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
    headers: {Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json"}, body: "{}",
  });
  if (respuesta.status === 401) throw new ErrorDeAcceso("sesion_vencida", "La sesión venció.");
  if (respuesta.status === 403) {
    const codigo = (await respuesta.json().catch(() => ({})))?.error?.error_code;
    throw codigo === "step_up_required"
      ? new ErrorDeAcceso("falta_segundo_factor", "Completa el segundo factor en AgentForge.")
      : new ErrorDeAcceso("no_es_plataforma", "Esta consola es sólo para el equipo de plataforma.");
  }
  if (!respuesta.ok) throw new ErrorDeAcceso("token_no_disponible", "AgentForge no entregó el token de evaluación.");
  const datos = await respuesta.json() as {token?: string; expires_in?: number};
  if (typeof datos.token !== "string") throw new ErrorDeAcceso("token_no_disponible", "Token de evaluación inválido.");
  return {token: datos.token, hasta: ahora + Math.min(Number(datos.expires_in) || 300, 900)};
}

/**
 * Id → nombre de las organizaciones. Evals sólo guarda el id; el nombre lo tiene
 * AgentForge. Es un adorno: si AgentForge no contesta (o aún no publica la ruta),
 * la consola sigue y muestra el id. Sólo la sesión vencida se propaga.
 */
/** Un agente tal como lo registra AgentForge, tenga o no respuestas evaluadas. */
export interface AgenteRegistrado { id: string; nombre: string; cliente: string; estado: string }
export interface Directorio { nombres: Record<string, string>; agentes: AgenteRegistrado[]; incompleto?: boolean }
const VACIO = (): Directorio => ({nombres: {}, agentes: [], incompleto: true});

/** Nombres de las organizaciones y lista completa de agentes. Si AgentForge no responde, vacío. */
export async function directorioDeAgentForge(config: ConfigOidc, accessToken: string,
  buscar: Buscar = fetch): Promise<Directorio> {
  let respuesta: Response;
  try {
    respuesta = await buscar(`${config.api}/api/platform/evals/organizaciones/`, {
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10000),
      headers: {Authorization: `Bearer ${accessToken}`},
    });
  } catch {
    return VACIO();
  }
  if (respuesta.status === 401) throw new ErrorDeAcceso("sesion_vencida", "La sesión venció.");
  if (!respuesta.ok) return VACIO();
  const datos = await respuesta.json().catch(() => null) as {organizations?: unknown; agents?: unknown} | null;
  // Un 200 que no trae las dos listas no es un directorio vacío: es uno que no llegó.
  if (!datos || !Array.isArray(datos.organizations) || !Array.isArray(datos.agents)) return VACIO();
  const nombres: Record<string, string> = {};
  for (const fila of Array.isArray(datos?.organizations) ? datos.organizations : []) {
    // Una organización sin nombre sigue siendo un cliente: se lista por su id.
    if (typeof fila?.id === "string" && fila.id) {
      nombres[fila.id] = typeof fila.name === "string" ? fila.name.trim().slice(0, 200) : "";
    }
  }
  const agentes: AgenteRegistrado[] = [];
  for (const fila of Array.isArray(datos?.agents) ? datos.agents : []) {
    if (typeof fila?.id !== "string" || !fila.id || typeof fila?.organization !== "string" || !fila.organization) continue;
    agentes.push({id: fila.id, cliente: fila.organization,
      nombre: typeof fila.name === "string" ? fila.name.trim().slice(0, 200) : "",
      estado: typeof fila.status === "string" ? fila.status.slice(0, 40) : ""});
  }
  return {nombres, agentes};
}

export async function revocar(config: ConfigOidc, token: string, buscar: Buscar = fetch): Promise<void> {
  try {
    await buscar(`${config.api}/o/revoke_token/`, {
      method: "POST", cache: "no-store", redirect: "error", signal: AbortSignal.timeout(5000),
      headers: {Authorization: basic(config), "Content-Type": "application/x-www-form-urlencoded"},
      body: new URLSearchParams({token, token_type_hint: "refresh_token"}).toString(),
    });
  } catch {
    // Cerrar sesión en la consola no depende de que AgentForge conteste.
  }
}
