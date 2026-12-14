FROM node:22-slim AS dev
WORKDIR /web
COPY package*.json ./
RUN npm ci --no-audit --no-fund
COPY . .
CMD ["npm","run","dev","--","--host","0.0.0.0"]
FROM dev AS build
RUN npm run build
FROM nginx:alpine
COPY --from=build /web/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
