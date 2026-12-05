# Railway service "grafana" (root directory: observability/grafana). The only
# public one: behind Grafana's own login, no sign-up, no anonymous access.
# Volume at /var/lib/grafana (users, sessions). Dashboards, data sources and
# alert rules come from this folder and are read-only in the UI.
FROM grafana/grafana:13.0.12
# The Infinity data source reads OpenAI's billing API (the "OpenAI spend"
# panels on the LLM usage dashboard). Installed at build time, pinned, outside
# /var/lib/grafana: the volume mounted there would hide it.
ENV GF_PATHS_PLUGINS=/opt/grafana-plugins
USER root
RUN mkdir -p /opt/grafana-plugins \
 && grafana cli --pluginsDir /opt/grafana-plugins plugins install yesoreyeram-infinity-datasource 4.1.6 \
 && chown -R 472:0 /opt/grafana-plugins
COPY provisioning /etc/grafana/provisioning
COPY dashboards /etc/grafana/dashboards
# Cookies are SameSite=lax, not strict: Google sign-in returns from
# accounts.google.com, and a strict cookie (Grafana's OAuth state) isn't sent
# on that redirect, so every Google login failed with "missing state cookie".
# Lax still withholds cookies from cross-site POSTs.
ENV GF_USERS_ALLOW_SIGN_UP=false \
    GF_AUTH_ANONYMOUS_ENABLED=false \
    GF_SECURITY_COOKIE_SECURE=true \
    GF_SECURITY_COOKIE_SAMESITE=lax \
    GF_SECURITY_DISABLE_GRAVATAR=true \
    GF_SECURITY_STRICT_TRANSPORT_SECURITY=true \
    GF_SECURITY_CONTENT_SECURITY_POLICY=true \
    GF_ANALYTICS_REPORTING_ENABLED=false \
    GF_ANALYTICS_CHECK_FOR_UPDATES=false \
    GF_NEWS_NEWS_FEED_ENABLED=false
USER root
EXPOSE 3000
