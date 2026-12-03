# Consola de agentforge-evals publicada (EVAL_AUTH=oidc). La configuración se
# lee en cada petición, así que la misma imagen sirve con cualquier dominio.
FROM node:22-slim AS construir
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY next.config.ts tsconfig.json next-env.d.ts ./
COPY src ./src
# Ruta bajo la que se publica (p. ej. /evaluaciones en el dominio del panel). Vacía = raíz.
ARG EVAL_BASE_PATH=""
ENV NEXT_TELEMETRY_DISABLED=1 EVAL_BASE_PATH=$EVAL_BASE_PATH
RUN npx next build && npm prune --omit=dev

FROM node:22-slim
WORKDIR /app
ARG EVAL_BASE_PATH=""
# next start vuelve a leer next.config: el prefijo tiene que ser el mismo del build.
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 EVAL_BASE_PATH=$EVAL_BASE_PATH
COPY --from=construir /app/package.json /app/next.config.ts ./
COPY --from=construir /app/node_modules ./node_modules
COPY --from=construir /app/.next ./.next
USER node
EXPOSE 3017
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3017"]
