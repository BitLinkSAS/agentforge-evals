import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { cookieDeTransaccion, origenValido, redirigir } from "@/lib/servidor/http";
import { nuevaTransaccion, urlDeAutorizacion } from "@/lib/servidor/oidc";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const config = leerConfig();
  if (config.modo !== "oidc") return Response.json({detail: "Sin inicio de sesión en modo local"}, {status: 404});
  if (!origenValido(req, config)) return Response.json({detail: "Origen no permitido"}, {status: 403});
  const tx = nuevaTransaccion(req.nextUrl.searchParams.get("volver") ?? "/");
  return redirigir(config, urlDeAutorizacion(config, tx), [cookieDeTransaccion(tx, config)]);
}
