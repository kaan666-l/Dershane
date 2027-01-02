# Özetler linux/amd64 imajlarına aittir.
FROM python:3.14.7-slim-bookworm@sha256:82bc3c539b8813ada9d68c63b40158fa002f7f33de9bf3312a3dfdc0620dff56 AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/dershane
# Boş bir kalıcı birim ilk bağlandığında bu dizinin sahibini ve iznini alır.
RUN groupadd --gid 10001 dershane \
    && useradd --uid 10001 --gid 10001 --create-home dershane \
    && install -d -m 0700 -o dershane -g dershane "$HOME/.dershane" "$HOME/.dershane/private_uploads"
WORKDIR /app
COPY requirements.txt ./
# --no-deps: listede olmayan bir paket sabitlenmemiş sürümle kurulmaz. pip check eksik kalanı hata sayar.
RUN pip install --no-cache-dir --no-deps --only-binary=:all: -r requirements.txt && pip check
COPY alembic.ini ./
COPY alembic ./alembic
COPY backend ./backend
# Dosya izinleri derlenen kopyadan gelir. Sunucuda umask 077 ise uygulama hesabı kendi kodunu okuyamazdı.
RUN chmod -R a+rX /app
USER dershane
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM node:26.13.0-bookworm-slim@sha256:add5c17c14752c54d2f3d519ec46a3815684d41c33f198bcb09fb998f7dcbf68 AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
# VITE_API_BASE_URL verilmez, istemci sayfanın açıldığı adresi kullanır.
RUN npm run build

FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 AS web
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend /frontend/dist /srv
