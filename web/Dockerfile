FROM nginx:1.27-alpine

COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY web/index.html web/app.css web/app.js /usr/share/nginx/html/
COPY web/laeb.png web/laeb-mark.png web/favicon.png web/apple-touch-icon.png /usr/share/nginx/html/

EXPOSE 80
HEALTHCHECK --interval=10s --retries=5 CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
