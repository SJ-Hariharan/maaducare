# syntax=docker/dockerfile:1
# Images pinned by digest (update procedure: docs/RELEASE_CHECKLIST.md).
FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build && test -s dist/index.html && test -s dist/sw.js

FROM nginx:1.30-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
# Full main config: unprivileged (port 8080, pid and temp files in /tmp) so the container runs as `nginx`
# with a read-only root filesystem.
RUN apk upgrade --no-cache   # pick up Alpine security fixes released after the base digest
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /web/dist /usr/share/nginx/html
RUN nginx -t -c /etc/nginx/nginx.conf 2>&1 | tail -1 && test -s /usr/share/nginx/html/index.html
USER nginx
EXPOSE 8080
