FROM nginx:1.27-alpine

COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY web/index.html web/app.css web/app.js /usr/share/nginx/html/

EXPOSE 80
HEALTHCHECK --interval=10s --retries=5 CMD wget -qO- http://localhost/ >/dev/null || exit 1
