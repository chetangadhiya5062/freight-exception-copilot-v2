# Demo UI: production build served by `vite preview` (a demo server, not production; ADR-042).
FROM node:24.22.0-bookworm-slim

# vite writes its bundled config under node_modules at start, so the unprivileged user owns /ui
RUN mkdir /ui && chown node /ui
USER node
WORKDIR /ui
COPY --chown=node package.json package-lock.json ./
RUN npm ci
COPY --chown=node . .
RUN npm run build

EXPOSE 4173
# /api/* is forwarded to API_PROXY_TARGET (vite.config.ts)
CMD ["./node_modules/.bin/vite", "preview", "--host", "0.0.0.0", "--port", "4173", "--strictPort"]
