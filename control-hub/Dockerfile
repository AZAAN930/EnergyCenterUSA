FROM node:22-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY angular.json tsconfig.json tsconfig.app.json ./
COPY scripts ./scripts
COPY public ./public
COPY src ./src
COPY control-hub ./control-hub
RUN npm run build:control-hub

FROM nginx:1.27-alpine
COPY control-hub/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/control-hub/browser /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
