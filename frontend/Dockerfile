# Consola de agentforge-evals publicada (EVAL_AUTH=oidc). La configuración se
# lee en cada petición, así que la misma imagen sirve con cualquier dominio.
FROM node:22-slim AS construir
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY next.config.ts tsconfig.json next-env.d.ts ./
COPY src ./src
ENV NEXT_TELEMETRY_DISABLED=1
RUN npx next build && npm prune --omit=dev

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=construir /app/package.json ./
COPY --from=construir /app/node_modules ./node_modules
COPY --from=construir /app/.next ./.next
USER node
EXPOSE 3017
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3017"]
