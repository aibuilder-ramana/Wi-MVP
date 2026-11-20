# Railway service "tempo" (root directory: observability/tempo). Volume at
# /var/tempo. Railway mounts volumes owned by root, so the process runs as root.
FROM grafana/tempo:2.10.10
COPY tempo.yaml /etc/tempo.yaml
USER root
EXPOSE 3200 4317
CMD ["-config.file=/etc/tempo.yaml"]
