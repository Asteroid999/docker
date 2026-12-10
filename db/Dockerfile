FROM postgres:15-alpine
COPY init.sql /docker-entrypoint-initdb.d/
COPY init-primary.sh /docker-entrypoint-initdb.d/
CMD ["postgres", "-c", "wal_level=replica", "-c", "max_wal_senders=10"]
