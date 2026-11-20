# Railway service "loki" (root directory: observability/loki). Volume at /loki.
# Railway mounts volumes owned by root, so the process runs as root.
FROM grafana/loki:3.6.19
COPY loki.yaml /etc/loki/config.yaml
USER root
EXPOSE 3100
CMD ["-config.file=/etc/loki/config.yaml"]
