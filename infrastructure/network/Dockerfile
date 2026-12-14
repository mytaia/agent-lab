FROM node:22-slim
COPY preload.cjs /tmp/
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked apt-get -o Acquire::Retries=4 update && node /tmp/preload.cjs && apt-get -o Acquire::Retries=5 install -y --no-install-recommends chromium-headless-shell ca-certificates
ENV HOME=/tmp
WORKDIR /app
COPY package*.json ./
RUN npm ci --ignore-scripts --no-fund --no-audit
COPY *.mjs ./
USER node
CMD ["node","service.mjs"]

