import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {title:"Evaluaciones · Bitlink", description:"Evaluación y trazabilidad de agentes"};
export default function Layout({children}: Readonly<{children: React.ReactNode}>) {
  return <html lang="es"><body>{children}</body></html>;
}
