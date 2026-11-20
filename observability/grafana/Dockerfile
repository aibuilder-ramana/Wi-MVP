# Railway service "grafana" (root directory: observability/grafana). The only
# public one: behind Grafana's own login, no sign-up, no anonymous access.
# Volume at /var/lib/grafana (users, sessions). Dashboards, data sources and
# alert rules come from this folder and are read-only in the UI.
FROM grafana/grafana:13.0.12
COPY provisioning /etc/grafana/provisioning
COPY dashboards /etc/grafana/dashboards
ENV GF_USERS_ALLOW_SIGN_UP=false \
    GF_AUTH_ANONYMOUS_ENABLED=false \
    GF_SECURITY_COOKIE_SECURE=true \
    GF_SECURITY_COOKIE_SAMESITE=strict \
    GF_SECURITY_DISABLE_GRAVATAR=true \
    GF_SECURITY_STRICT_TRANSPORT_SECURITY=true \
    GF_SECURITY_CONTENT_SECURITY_POLICY=true \
    GF_ANALYTICS_REPORTING_ENABLED=false \
    GF_ANALYTICS_CHECK_FOR_UPDATES=false \
    GF_NEWS_NEWS_FEED_ENABLED=false
USER root
EXPOSE 3000
