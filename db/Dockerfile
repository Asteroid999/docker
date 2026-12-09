FROM postgres:15-alpine

# Копируем наш init.sql (он выполнится при первом старте)
COPY init.sql /docker-entrypoint-initdb.d/
