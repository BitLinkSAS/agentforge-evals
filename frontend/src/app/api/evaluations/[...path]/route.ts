import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { borrarSesion, cookiesDeSesion, json, leerSesion, origenValido } from "@/lib/servidor/http";
import { ErrorDeAcceso } from "@/lib/servidor/oidc";
import { credencialDeEvals } from "@/lib/servidor/sesion";

export const dynamic = "force-dynamic";
const loopback = new Set(["localhost", "127.0.0.1", "[::1]"]);
const RUTAS = /^(summary|agents|observability|runs|runs\/[1-9]\d*(\/evidence)?)$/;

// Intermediario de lectura. En modo local, la validación en 127.0.0.1 con
// EVAL_UI_KEY. En modo oidc, la consola publicada: el JWT de plataforma que
// AgentForge emite para la persona que inició sesión. El navegador nunca ve
// ninguna de las dos credenciales.
export async function GET(req: NextRequest, ctx: {params: Promise<{path: string[]}>}) {
  const config = leerConfig();
  const parts = (await ctx.params).path.join("/");

  if (config.modo === "local") {
    const host = req.headers.get("host") ?? "";
    if (!/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(host) || req.headers.get("sec-fetch-site") === "cross-site") {
      return Response.json({detail: "Acceso local requerido"}, {status: 403});
    }
    if (!RUTAS.test(parts)) return Response.json({detail: "Ruta desconocida"}, {status: 404});
    const key = process.env.EVAL_UI_KEY;
    if (!key) return Response.json({detail: "Falta la credencial del panel"}, {status: 503});
    const base = process.env.EVAL_API_URL ?? "http://127.0.0.1:8017";
    if (!loopback.has(new URL(base).hostname)) return Response.json({detail: "La API de evaluación no está disponible"}, {status: 503});
    return reenviar(base, parts, req, key, []);
  }

  if (!origenValido(req, config)) return json({detail: "Origen no permitido"}, 403);
  if (!RUTAS.test(parts)) return json({detail: "Ruta desconocida"}, 404);
  const sesion = leerSesion(req, config);
  if (!sesion) return json({detail: "Inicia sesión con tu cuenta de AgentForge.", login: "/api/auth/login"}, 401);
  let credencial;
  try {
    credencial = await credencialDeEvals(config, sesion);
  } catch (error) {
    if (error instanceof ErrorDeAcceso && error.codigo !== "token_no_disponible") {
      return json({detail: error.message, login: "/api/auth/login"}, 401, borrarSesion(config));
    }
    return json({detail: "AgentForge no entregó el token de evaluación."}, 503);
  }
  return reenviar(config.urlEvals, parts, req, credencial.token,
    credencial.cambio ? cookiesDeSesion(credencial.sesion, config, {oidc: credencial.renovada}) : []);
}

async function reenviar(base: string, parts: string, req: NextRequest, token: string, cookies: string[]) {
  try {
    const upstream = new URL(base);
    upstream.pathname = "/v1/" + parts;
    upstream.search = req.nextUrl.search;
    const res = await fetch(upstream, {cache: "no-store", redirect: "error",
      headers: {Authorization: "Bearer " + token}, signal: AbortSignal.timeout(10000)});
    const headers = new Headers({"Content-Type": "application/json", "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff"});
    if (parts.endsWith("/evidence")) headers.set("Content-Disposition", "attachment; filename=evidence.json");
    for (const valor of cookies) headers.append("Set-Cookie", valor);
    return new Response(res.body, {status: res.status, headers});
  } catch {
    return Response.json({detail: "La API de evaluación no está disponible"}, {status: 503});
  }
}
