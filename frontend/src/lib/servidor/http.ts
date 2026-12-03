// Piezas comunes de las rutas de la consola publicada.
import type { ConfigOidc } from "./config";
import { abrir, cookie, leerCookie, sellar } from "./sello";
import { VIDA_DE_LA_SESION, type Sesion } from "./sesion";
import type { TokenDeEvals, Transaccion } from "./oidc";

const SESION = "evals_sesion";
const EVALS = "evals_ev";
const TRANSACCION = "evals_tx";
const segura = (config: ConfigOidc) => config.urlPublica.startsWith("https://");
const ruta = (config: ConfigOidc) => new URL(config.urlPublica).pathname.replace(/\/+$/, "") || "/";
const opciones = (config: ConfigOidc, maxAge: number) => ({maxAge, segura: segura(config), ruta: ruta(config)});
const leer = (req: Request, config: ConfigOidc, nombre: string) =>
  leerCookie(req.headers.get("cookie"), nombre, segura(config), ruta(config));

/** Sólo el dominio publicado, y nunca una petición que otro sitio dispara. */
export function origenValido(req: Request, config: ConfigOidc): boolean {
  const host = req.headers.get("host") ?? "";
  return host === new URL(config.urlPublica).host && req.headers.get("sec-fetch-site") !== "cross-site";
}

// Dos cookies. La de sesión lleva los tokens OIDC y sólo se reescribe cuando se
// renuevan; la otra, el JWT de evals. Las peticiones de una misma página llegan
// en paralelo: si pedir un JWT de evals reescribiera también los tokens OIDC,
// una respuesta tardía repondría un refresh token que otra ya gastó.
type JwtDeEvals = TokenDeEvals & {sub: string};

export function leerSesion(req: Request, config: ConfigOidc): Sesion | null {
  const sesion = abrir<Sesion>(leer(req, config, SESION), config.claveDeSesion, SESION);
  if (!sesion) return null;
  const ev = abrir<JwtDeEvals>(leer(req, config, EVALS), config.claveDeSesion, EVALS);
  // El JWT de evals sólo vale para la persona de esta sesión.
  return {...sesion, ev: ev && ev.sub === sesion.usuario.sub ? {token: ev.token, hasta: ev.hasta} : undefined};
}

/** Las cookies que hay que escribir: siempre el JWT de evals; los tokens OIDC sólo si cambiaron. */
export function cookiesDeSesion(sesion: Sesion, config: ConfigOidc, cambio: {oidc: boolean}): string[] {
  const {ev, ...oidc} = sesion;
  const cookies: string[] = [];
  if (cambio.oidc) cookies.push(cookie(SESION, sellar(oidc, config.claveDeSesion, SESION, VIDA_DE_LA_SESION),
    opciones(config, VIDA_DE_LA_SESION)));
  if (ev) {
    const vida = Math.max(1, Math.min(ev.hasta - Math.floor(Date.now() / 1000), VIDA_DE_LA_SESION));
    cookies.push(cookie(EVALS, sellar({...ev, sub: sesion.usuario.sub}, config.claveDeSesion, EVALS, vida), opciones(config, vida)));
  }
  return cookies;
}

export const borrarSesion = (config: ConfigOidc) =>
  [cookie(SESION, "", opciones(config, 0)), cookie(EVALS, "", opciones(config, 0))];

export const leerTransaccion = (req: Request, config: ConfigOidc) =>
  abrir<Transaccion>(leer(req, config, TRANSACCION), config.claveDeSesion, TRANSACCION);

export const cookieDeTransaccion = (tx: Transaccion, config: ConfigOidc) =>
  cookie(TRANSACCION, sellar(tx, config.claveDeSesion, TRANSACCION, 600), opciones(config, 600));

export const borrarTransaccion = (config: ConfigOidc) => cookie(TRANSACCION, "", opciones(config, 0));

export function redirigir(config: ConfigOidc, destino: string, cookies: string[] = [], estado = 302): Response {
  const cabeceras = new Headers({Location: destino.startsWith("http") ? destino : config.urlPublica + destino,
    "Cache-Control": "no-store"});
  for (const valor of cookies) cabeceras.append("Set-Cookie", valor);
  return new Response(null, {status: estado, headers: cabeceras});
}

export const json = (datos: unknown, estado = 200, cookies: string[] = []) => {
  const cabeceras = new Headers({"Content-Type": "application/json", "Cache-Control": "no-store"});
  for (const valor of cookies) cabeceras.append("Set-Cookie", valor);
  return new Response(JSON.stringify(datos), {status: estado, headers: cabeceras});
};
