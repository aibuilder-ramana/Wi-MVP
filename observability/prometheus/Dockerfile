# Railway service "prometheus" (root directory: observability/prometheus).
# Volume at /prometheus. Railway mounts volumes owned by root, so the
# process runs as root inside its container.
FROM prom/prometheus:v3.15.1
COPY prometheus.yml /etc/prometheus/prometheus.yml
USER root
EXPOSE 9090
CMD ["--config.file=/etc/prometheus/prometheus.yml", \
     "--storage.tsdb.path=/prometheus", \
     "--storage.tsdb.retention.time=15d", \
     "--storage.tsdb.retention.size=4GB", \
     "--web.enable-remote-write-receiver", \
     "--web.listen-address=[::]:9090"]
