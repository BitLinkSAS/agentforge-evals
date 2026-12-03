// La sesión vive en una cookie cifrada y autenticada (AES-256-GCM): sin base de
// datos propia, y el navegador no puede leer ni cambiar los tokens que lleva.
// El propósito va como dato autenticado: una cookie de un uso no vale por otro.
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";

export function sellar(valor: unknown, clave: Buffer, proposito: string, vidaSegundos: number): string {
  const iv = randomBytes(12);
  const cifrador = createCipheriv("aes-256-gcm", clave, iv);
  cifrador.setAAD(Buffer.from(proposito));
  const datos = Buffer.from(JSON.stringify({v: valor, exp: Math.floor(Date.now() / 1000) + vidaSegundos}));
  const cifrado = Buffer.concat([cifrador.update(datos), cifrador.final()]);
  return Buffer.concat([iv, cifrador.getAuthTag(), cifrado]).toString("base64url");
}

export function abrir<T>(sellado: string | undefined, clave: Buffer, proposito: string): T | null {
  if (!sellado) return null;
  try {
    const bruto = Buffer.from(sellado, "base64url");
    if (bruto.length < 29) return null;
    const descifrador = createDecipheriv("aes-256-gcm", clave, bruto.subarray(0, 12));
    descifrador.setAAD(Buffer.from(proposito));
    descifrador.setAuthTag(bruto.subarray(12, 28));
    const datos = JSON.parse(Buffer.concat([descifrador.update(bruto.subarray(28)), descifrador.final()]).toString());
    if (typeof datos?.exp !== "number" || datos.exp <= Math.floor(Date.now() / 1000)) return null;
    return datos.v as T;
  } catch {
    return null;
  }
}

/** `__Host-`: sólo por https, sin `Domain` y con `Path=/`; ningún subdominio la puede pisar. */
export function cookie(nombre: string, valor: string, opciones: {maxAge: number; segura: boolean}): string {
  const partes = [`${opciones.segura ? "__Host-" : ""}${nombre}=${valor}`, "Path=/", "HttpOnly", "SameSite=Lax",
    `Max-Age=${opciones.maxAge}`];
  if (opciones.segura) partes.push("Secure");
  return partes.join("; ");
}

export function leerCookie(cabecera: string | null, nombre: string, segura: boolean): string | undefined {
  const buscado = `${segura ? "__Host-" : ""}${nombre}=`;
  for (const parte of (cabecera ?? "").split(/;\s*/)) if (parte.startsWith(buscado)) return parte.slice(buscado.length);
  return undefined;
}
