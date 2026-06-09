# syntax=docker/dockerfile:1.7
# Multi-stage build for the Chat Widget.
# Stage 1 builds the static bundle; stage 2 serves it through `vite preview`
# so a single Node runtime handles both dev and prod containers (one less
# moving part for TA-009 compose). Switching to nginx is documented in
# README.md if/when SSR or fine-grained caching is needed.

FROM node:20-alpine AS builder
WORKDIR /app

RUN corepack enable && corepack prepare pnpm@9 --activate

COPY package.json pnpm-lock.yaml* ./
RUN pnpm install --frozen-lockfile || pnpm install

COPY . .

# Build-time env: API base is baked in. Override at build with --build-arg.
ARG VITE_WIDGET_API_BASE=/api
ARG VITE_WIDGET_CHANNEL=web_widget
ARG VITE_WIDGET_DEFAULT_LOCALE=en
ENV VITE_WIDGET_API_BASE=$VITE_WIDGET_API_BASE \
    VITE_WIDGET_CHANNEL=$VITE_WIDGET_CHANNEL \
    VITE_WIDGET_DEFAULT_LOCALE=$VITE_WIDGET_DEFAULT_LOCALE

RUN pnpm build

FROM node:20-alpine AS runner
WORKDIR /app

RUN corepack enable && corepack prepare pnpm@9 --activate

COPY --from=builder /app/package.json /app/pnpm-lock.yaml* ./
# `pnpm preview` (the CMD below) is `vite preview`, and vite is a devDependency.
# A `--prod` install would strip vite, so we do a full install in the runner.
RUN pnpm install --frozen-lockfile || pnpm install

COPY --from=builder /app/dist ./dist
COPY --from=builder /app/vite.config.ts ./vite.config.ts

EXPOSE 5173

# `vite preview` serves /dist as static assets on :5173 and is fine for a
# baseline demo. There is no /healthz; GET / returns the SPA shell.
CMD ["pnpm", "preview"]
