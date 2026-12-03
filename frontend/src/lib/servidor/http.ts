// Piezas comunes de las rutas de la consola publicada.
import type { ConfigOidc } from "./config";
import { abrir, cookie, leerCookie, sellar } from "./sello";
import { VIDA_DE_LA_SESION, type Sesion } from "./sesion";
import type { Transaccion } from "./oidc";

const SESION = "evals_sesion";
const TRANSACCION = "evals_tx";
const segura = (config: ConfigOidc) => config.urlPublica.startsWith("https://");

/** Sólo el dominio publicado, y nunca una petición que otro sitio dispara. */
export function origenValido(req: Request, config: ConfigOidc): boolean {
  const host = req.headers.get("host") ?? "";
  return host === new URL(config.urlPublica).host && req.headers.get("sec-fetch-site") !== "cross-site";
}

export const leerSesion = (req: Request, config: ConfigOidc) =>
  abrir<Sesion>(leerCookie(req.headers.get("cookie"), SESION, segura(config)), config.claveDeSesion, SESION);

export const cookieDeSesion = (sesion: Sesion, config: ConfigOidc) =>
  cookie(SESION, sellar(sesion, config.claveDeSesion, SESION, VIDA_DE_LA_SESION),
    {maxAge: VIDA_DE_LA_SESION, segura: segura(config)});

export const borrarSesion = (config: ConfigOidc) => cookie(SESION, "", {maxAge: 0, segura: segura(config)});

export const leerTransaccion = (req: Request, config: ConfigOidc) =>
  abrir<Transaccion>(leerCookie(req.headers.get("cookie"), TRANSACCION, segura(config)), config.claveDeSesion, TRANSACCION);

export const cookieDeTransaccion = (tx: Transaccion, config: ConfigOidc) =>
  cookie(TRANSACCION, sellar(tx, config.claveDeSesion, TRANSACCION, 600), {maxAge: 600, segura: segura(config)});

export const borrarTransaccion = (config: ConfigOidc) => cookie(TRANSACCION, "", {maxAge: 0, segura: segura(config)});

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
