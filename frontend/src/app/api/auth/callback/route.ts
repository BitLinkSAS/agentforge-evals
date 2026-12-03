import type { NextRequest } from "next/server";

import { leerConfig } from "@/lib/servidor/config";
import { borrarTransaccion, cookiesDeSesion, leerTransaccion, redirigir } from "@/lib/servidor/http";
import { canjearCodigo, ErrorDeAcceso, revocar, tokenDePlataforma, verificarIdToken } from "@/lib/servidor/oidc";
import { sesionDesde } from "@/lib/servidor/sesion";

export const dynamic = "force-dynamic";

// Vuelve de /o/authorize/ de AgentForge. Nada queda guardado hasta comprobar el
// `state`, el id_token y que la cuenta de verdad recibe el token de plataforma.
export async function GET(req: NextRequest) {
  const config = leerConfig();
  if (config.modo !== "oidc") return Response.json({detail: "Sin inicio de sesión en modo local"}, {status: 404});
  const tx = leerTransaccion(req, config);
  const consulta = req.nextUrl.searchParams;
  const fallo = (motivo: string) => redirigir(config, "/?acceso=" + motivo, [borrarTransaccion(config)]);
  if (!tx || !consulta.get("state") || consulta.get("state") !== tx.state) return fallo("caducado");
  const codigo = consulta.get("code");
  if (!codigo) return fallo("cancelado");
  let refresco: string | undefined;
  try {
    const tokens = await canjearCodigo(config, codigo, tx);
    refresco = tokens.refresh_token;
    if (!tokens.id_token) throw new ErrorDeAcceso("id_token_invalido", "Falta el id_token.");
    const identidad = await verificarIdToken(config, tokens.id_token, tx.nonce);
    if (!identidad.mfa) throw new ErrorDeAcceso("falta_segundo_factor", "Falta el segundo factor.");
    const sesion = sesionDesde(tokens, identidad);
    const ev = await tokenDePlataforma(config, sesion.at);
    return redirigir(config, tx.volver, [borrarTransaccion(config), ...cookiesDeSesion({...sesion, ev}, config, {oidc: true})]);
  } catch (error) {
    if (refresco) await revocar(config, refresco);
    return fallo(error instanceof ErrorDeAcceso ? error.codigo : "error");
  }
}
