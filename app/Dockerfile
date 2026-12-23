# Build stage
# Official images from the AWS public mirror: Docker Hub refuses anonymous pulls at times, which broke CI.
FROM public.ecr.aws/docker/library/node:22-alpine AS builder

WORKDIR /app
COPY package*.json ./
RUN npm ci

COPY . .
ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build

# Production stage
FROM public.ecr.aws/docker/library/nginx:alpine-slim

COPY --from=builder /app/dist /usr/share/nginx/html

# Site config is written at container start (HTTPS when a certificate is mounted)
COPY nginx-site.sh /docker-entrypoint.d/40-intellihire-site.sh
RUN sed -i 's/\r$//' /docker-entrypoint.d/40-intellihire-site.sh && chmod +x /docker-entrypoint.d/40-intellihire-site.sh

EXPOSE 80 443

CMD ["nginx", "-g", "daemon off;"]
