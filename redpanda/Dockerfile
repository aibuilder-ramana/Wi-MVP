# Thin wrapper around the official Redpanda image, only to fix a Railway-
# specific permission problem: Railway's remote volumes are provisioned
# root:root, but this image's baked-in USER (redpanda, uid 101) can't
# write into a root-owned mount point - a plain local Docker named
# volume would have inherited the image's own directory ownership on
# first mount ("copy-up"), but Railway's remote volume backend doesn't.
# Switching to root here lets the start command chown the mounted volume
# once at boot before running redpanda - acceptable for a single-node,
# internal-only broker with no external exposure.
FROM docker.redpanda.com/redpandadata/redpanda:v26.2.6
USER root
