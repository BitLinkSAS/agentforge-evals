import type { NextConfig } from "next";

// Publicada bajo una ruta del dominio del panel (EVAL_BASE_PATH=/evaluaciones). Se
// fija al construir y next start la vuelve a leer: la imagen lleva el mismo valor.
const basePath = process.env.EVAL_BASE_PATH ?? "";
if (basePath && !/^(\/[a-z0-9-]+)+$/.test(basePath)) throw new Error("EVAL_BASE_PATH no válido: " + basePath);

const config: NextConfig = {
  basePath,
  env: {NEXT_PUBLIC_BASE_PATH: basePath},
  poweredByHeader: false,
  devIndicators: false,
  experimental: {useTypeScriptCli: false, workerThreads: true, webpackBuildWorker: false, cpus: 2},
};
export default config;
