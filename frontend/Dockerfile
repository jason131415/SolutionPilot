FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
# Rewrites are evaluated at build time; inside compose the backend is reached
# via the compose service name, not localhost.
ENV BACKEND_URL=http://backend:8000
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
# RC1 P0-10: Next.js standalone server.js binds to $HOSTNAME when set, and
# Docker injects HOSTNAME=<container-id>, so without this the server listens
# only on the container IP (not 0.0.0.0) — reachable from nginx but invisible
# to a 127.0.0.1 healthcheck. This is the official Next.js container pattern.
ENV HOSTNAME=0.0.0.0
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public
EXPOSE 3000
CMD ["node", "server.js"]
