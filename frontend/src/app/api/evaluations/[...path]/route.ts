import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
const loopback = new Set(["localhost", "127.0.0.1", "[::1]"]);

// Intermediario de lectura para la validación local. La sesión de Django sustituirá este alcance.
export async function GET(req: NextRequest, ctx: {params: Promise<{path: string[]}>}) {
  const host = req.headers.get("host") ?? "";
  if (!/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(host) || req.headers.get("sec-fetch-site") === "cross-site") {
    return Response.json({detail: "Acceso local requerido"}, {status: 403});
  }
  const parts = (await ctx.params).path.join("/");
  if (!/^(summary|runs|runs\/[1-9]\d*(\/evidence)?)$/.test(parts)) {
    return Response.json({detail: "Ruta desconocida"}, {status: 404});
  }
  const key = process.env.EVAL_UI_KEY;
  if (!key) return Response.json({detail: "Falta la credencial del panel"}, {status: 503});
  try {
    const upstream = new URL(process.env.EVAL_API_URL ?? "http://127.0.0.1:8017");
    if (!loopback.has(upstream.hostname)) throw new Error("local");
    upstream.pathname = "/v1/" + parts;
    upstream.search = req.nextUrl.search;
    const res = await fetch(upstream, {cache: "no-store", redirect: "error",
      headers: {Authorization: "Bearer " + key}, signal: AbortSignal.timeout(10000)});
    return new Response(res.body, {status: res.status, headers: {"Content-Type": "application/json",
      "Cache-Control": "no-store", "X-Content-Type-Options":"nosniff",
      ...(parts.endsWith("/evidence") ? {"Content-Disposition": "attachment; filename=evidence.json"} : {})}});
  } catch {
    return Response.json({detail: "La API de evaluación no está disponible"}, {status: 503});
  }
}
