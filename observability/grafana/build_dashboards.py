"""Writes observability/grafana/dashboards/*.json - the Grafana dashboards,
defined here so they can be reviewed and changed as code.

    python3 observability/grafana/build_dashboards.py

Metric names are the OpenTelemetry names as Prometheus stores them (dots to
underscores, counters end in _total, second histograms in _seconds), with
service_name on every series.
"""
import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
PG = {"type": "grafana-postgresql-datasource", "uid": "wi-postgres"}
OPENAI = {"type": "yesoreyeram-infinity-datasource", "uid": "openai-costs"}

# OpenAI projects by id -> the name shown. Ids are not secret. Any other
# project shows its id until it is added here.
OPENAI_PROJECTS = {
    "proj_EpOqq030G0wIvq1mEPMOF4s1": "local dev (wi-dev)",
}

Panel = dict[str, Any]


class Layout:
    """Places panels left to right on a 24-column grid."""

    def __init__(self) -> None:
        self.x = self.y = self.row_height = 0
        self.next_id = 1

    def place(self, panel: Panel, w: int, h: int) -> Panel:
        if self.x + w > 24:
            self.x, self.y = 0, self.y + self.row_height
            self.row_height = 0
        panel["gridPos"] = {"x": self.x, "y": self.y, "w": w, "h": h}
        panel["id"] = self.next_id
        self.next_id += 1
        self.x += w
        self.row_height = max(self.row_height, h)
        return panel


def _targets(*exprs: tuple[str, str]) -> list[dict[str, Any]]:
    return [
        {"refId": chr(65 + i), "datasource": PROM, "expr": expr, "legendFormat": legend}
        for i, (expr, legend) in enumerate(exprs)
    ]


def timeseries(title: str, *exprs: tuple[str, str], unit: str = "short", stack: bool = False,
               description: str = "") -> Panel:
    return {
        "type": "timeseries", "title": title, "description": description, "datasource": PROM,
        "targets": _targets(*exprs),
        "fieldConfig": {"defaults": {
            "unit": unit,
            "custom": {"lineWidth": 1, "fillOpacity": 15 if stack else 0,
                       "stacking": {"mode": "normal" if stack else "none"}},
        }, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}},
    }


def stat(title: str, expr: str, unit: str = "short", thresholds: list[tuple[float | None, str]] | None = None,
         description: str = "") -> Panel:
    steps = [{"value": value, "color": color} for value, color in (thresholds or [(None, "green")])]
    return {
        "type": "stat", "title": title, "description": description, "datasource": PROM,
        "targets": _targets((expr, "")),
        "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
                        "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "area"},
    }


def sql_table(title: str, sql: str, description: str = "") -> Panel:
    return {
        "type": "table", "title": title, "description": description, "datasource": PG,
        "targets": [{"refId": "A", "datasource": PG, "format": "table", "rawQuery": True,
                     "editorMode": "code", "rawSql": sql}],
        "fieldConfig": {"defaults": {}, "overrides": []},
    }


def sql_timeseries(title: str, sql: str, unit: str = "short", description: str = "") -> Panel:
    return {
        "type": "timeseries", "title": title, "description": description, "datasource": PG,
        "targets": [{"refId": "A", "datasource": PG, "format": "time_series", "rawQuery": True,
                     "editorMode": "code", "rawSql": sql}],
        "fieldConfig": {"defaults": {"unit": unit, "custom": {"fillOpacity": 15, "stacking": {"mode": "normal"},
                                                               "drawStyle": "bars"}}, "overrides": []},
    }


def _openai_costs_target() -> dict[str, Any]:
    """OpenAI's Costs API (GET /v1/organization/costs): what OpenAI billed,
    per day and project, whoever made the calls - production, local runs,
    anything that bypassed llm_usage."""
    return {
        "refId": "A", "datasource": OPENAI, "type": "json", "source": "url", "parser": "backend",
        "format": "table", "url": "https://api.openai.com/v1/organization/costs",
        "url_options": {"method": "GET", "params": [
            {"key": "start_time", "value": "${__from:date:seconds}"},
            {"key": "end_time", "value": "${__to:date:seconds}"},
            {"key": "bucket_width", "value": "1d"},
            {"key": "group_by[]", "value": "project_id"},
            {"key": "limit", "value": "180"},
        ]},
        # One row per day and project.
        "root_selector": 'data.($t := start_time; results.{"time": $t, "project": project_id, "usd": amount.value})',
        "columns": [
            {"selector": "time", "text": "time", "type": "timestamp_epoch_s"},
            {"selector": "project", "text": "project", "type": "string"},
            {"selector": "usd", "text": "cost", "type": "number"},
        ],
    }


def _project_names() -> list[dict[str, Any]]:
    return [{"type": "value", "options": {pid: {"text": name} for pid, name in OPENAI_PROJECTS.items()}}]


def openai_daily_cost(title: str, description: str) -> Panel:
    renames = [{"id": "renameByRegex", "options": {"regex": f".*{pid}.*", "renamePattern": name}}
               for pid, name in OPENAI_PROJECTS.items()]
    return {
        "type": "timeseries", "title": title, "description": description, "datasource": OPENAI,
        "timeFrom": "30d", "targets": [_openai_costs_target()],
        "transformations": [
            {"id": "partitionByValues", "options": {"fields": ["project"], "keepFields": False,
                                                     "naming": {"asLabels": False}}},
            *renames,
        ],
        "fieldConfig": {"defaults": {"unit": "currencyUSD", "custom": {
            "drawStyle": "bars", "fillOpacity": 60, "stacking": {"mode": "normal"}}}, "overrides": []},
        "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["sum"]},
                    "tooltip": {"mode": "multi"}},
    }


def openai_cost_by_project(title: str, description: str) -> Panel:
    return {
        "type": "table", "title": title, "description": description, "datasource": OPENAI,
        "timeFrom": "30d", "targets": [_openai_costs_target()],
        "transformations": [{"id": "groupBy", "options": {"fields": {
            "project": {"aggregations": [], "operation": "groupby"},
            "cost": {"aggregations": ["sum"], "operation": "aggregate"},
        }}}, {"id": "sortBy", "options": {"sort": [{"field": "cost (sum)", "desc": True}]}}],
        "fieldConfig": {"defaults": {}, "overrides": [
            {"matcher": {"id": "byName", "options": "project"}, "properties": [{"id": "mappings", "value": _project_names()}]},
            {"matcher": {"id": "byName", "options": "cost (sum)"},
             "properties": [{"id": "unit", "value": "currencyUSD"}, {"id": "displayName", "value": "billed (USD)"}]},
        ]},
    }


def logs(title: str, expr: str) -> Panel:
    return {
        "type": "logs", "title": title, "datasource": LOKI,
        "targets": [{"refId": "A", "datasource": LOKI, "expr": expr}],
        "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True},
    }


def dashboard(uid: str, title: str, description: str, panels: list[tuple[Panel, int, int]],
              with_service_variable: bool = False) -> dict[str, Any]:
    layout = Layout()
    templating: list[dict[str, Any]] = []
    if with_service_variable:
        templating.append({
            "name": "service", "label": "Service", "type": "query", "datasource": PROM,
            "query": {"query": "label_values(http_server_request_duration_seconds_count, service_name)",
                      "refId": "service"},
            "includeAll": True, "multi": True, "current": {"text": "All", "value": "$__all"}, "refresh": 2,
        })
    return {
        "uid": uid, "title": title, "description": description, "tags": ["wi"],
        "timezone": "browser", "schemaVersion": 41, "version": 1, "editable": False,
        "time": {"from": "now-6h", "to": "now"}, "refresh": "1m",
        "templating": {"list": templating},
        "panels": [layout.place(panel, w, h) for panel, w, h in panels],
    }


SVC = 'service_name=~"$service"'
HTTP = f"http_server_request_duration_seconds_count{{{SVC}}}"


def overview() -> dict[str, Any]:
    return dashboard("wi-overview", "Wi · Overview", "Traffic, errors and latency for every service.", [
        (stat("Requests / s", f"sum(rate({HTTP}[5m]))", "reqps"), 6, 4),
        (stat("5xx rate", f'sum(rate(http_server_request_duration_seconds_count{{{SVC},http_response_status_code=~"5.."}}[5m])) '
              f"/ sum(rate({HTTP}[5m]))", "percentunit",
              [(None, "green"), (0.01, "orange"), (0.02, "red")]), 6, 4),
        (stat("p95 latency", f"histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{{{SVC}}}[5m])))", "s",
              [(None, "green"), (1, "orange"), (3, "red")]), 6, 4),
        (stat("Services reporting", 'count(group by (job) (target_info{job=~"wi/.+"}))', "short",
              [(None, "red"), (5, "green")], "Expected: 5 (web, super-root, ingestion, nudges worker, gateway)"), 6, 4),
        (timeseries("Requests / s by service", (f"sum by (service_name) (rate({HTTP}[5m]))", "{{service_name}}"),
                    unit="reqps", stack=True), 12, 8),
        (timeseries("5xx by service", (f'sum by (service_name) (rate(http_server_request_duration_seconds_count{{{SVC},http_response_status_code=~"5.."}}[5m]))',
                                       "{{service_name}}"), unit="reqps"), 12, 8),
        (timeseries("p95 latency by service",
                    (f"histogram_quantile(0.95, sum by (service_name, le) (rate(http_server_request_duration_seconds_bucket{{{SVC}}}[5m])))",
                     "{{service_name}}"), unit="s"), 12, 8),
        (timeseries("Slowest routes (p95)",
                    (f"topk(8, histogram_quantile(0.95, sum by (service_name, http_route, le) (rate(http_server_request_duration_seconds_bucket{{{SVC}}}[15m]))))",
                     "{{service_name}} {{http_route}}"), unit="s"), 12, 8),
        (logs("Errors (click a line, then Open trace)", '{service_name=~"$service"} | severity_text=~"ERROR|CRITICAL"'), 24, 10),
    ], with_service_variable=True)


def llm() -> dict[str, Any]:
    return dashboard("wi-llm", "Wi · LLM usage", "Spend against the daily budget, by feature, model and user.", [
        (stat("Spent today (UTC)", 'max(wi_llm_budget{kind="spent"})', "currencyUSD"), 6, 4),
        (stat("Daily budget", 'max(wi_llm_budget{kind="limit"})', "currencyUSD"), 6, 4),
        (stat("Budget used", 'max(wi_llm_budget{kind="spent"}) / max(wi_llm_budget{kind="limit"})', "percentunit",
              [(None, "green"), (0.6, "orange"), (0.8, "red")]), 6, 4),
        (stat("Calls refused (24h)", "sum(increase(wi_llm_budget_refused_total[24h]))", "short",
              [(None, "green"), (1, "red")]), 6, 4),
        (timeseries("Cost per hour by feature", ("sum by (feature) (increase(wi_llm_cost_total[1h]))", "{{feature}}"),
                    unit="currencyUSD", stack=True), 12, 8),
        (timeseries("Tokens per minute by feature",
                    ("sum by (feature) (rate(wi_llm_tokens_total[5m])) * 60", "{{feature}}"), stack=True), 12, 8),
        (timeseries("Calls per minute by model", ("sum by (model) (rate(wi_llm_calls_total[5m])) * 60", "{{model}}")), 12, 8),
        (timeseries("Input vs output tokens", ("sum by (direction) (rate(wi_llm_tokens_total[5m])) * 60", "{{direction}}"),
                    stack=True), 12, 8),
        (sql_timeseries("Daily cost by feature (from llm_usage)",
                        "SELECT day::timestamp AS time, feature AS metric, sum(cost_usd) AS value\n"
                        "FROM llm_usage WHERE $__timeFilter(day::timestamp)\nGROUP BY 1, 2 ORDER BY 1",
                        unit="currencyUSD"), 12, 9),
        (sql_table("Top users by cost, last 7 days",
                   "SELECT user_id, sum(cost_usd)::numeric(12,4) AS cost_usd, sum(calls) AS calls,\n"
                   "       sum(input_tokens + output_tokens) AS tokens\n"
                   "FROM llm_usage WHERE day >= current_date - 7 AND user_id IS NOT NULL\n"
                   "GROUP BY user_id ORDER BY cost_usd DESC LIMIT 20",
                   "User ids only. Look a user up in the admin tools if you need to know who it is."), 12, 9),
        (sql_table("Cost by feature and model, last 7 days",
                   "SELECT feature, model, sum(calls) AS calls, sum(cost_usd)::numeric(12,4) AS cost_usd\n"
                   "FROM llm_usage WHERE day >= current_date - 7\nGROUP BY feature, model ORDER BY cost_usd DESC"), 24, 8),
        (openai_daily_cost("OpenAI billed per day, by project (last 30 days)",
                           "From OpenAI's own billing, so it includes local runs and anything not in llm_usage. "
                           "Production and local development are separate OpenAI projects. OpenAI's figures can "
                           "lag by a few hours."), 16, 9),
        (openai_cost_by_project("OpenAI billed by project (last 30 days)",
                                "Total per OpenAI project. An unnamed project shows its id; add it to "
                                "OPENAI_PROJECTS in build_dashboards.py."), 8, 9),
    ])


def ingestion() -> dict[str, Any]:
    return dashboard("wi-ingestion", "Wi · Ingestion", "Gmail and Calendar sync, and the Kafka consumers behind it.", [
        (timeseries("Items per minute by status", ("sum by (status) (rate(wi_sync_items_total[5m])) * 60", "{{status}}"),
                    stack=True), 12, 8),
        (timeseries("Item time p95 by source",
                    ("histogram_quantile(0.95, sum by (source, le) (rate(wi_sync_item_duration_seconds_bucket[10m])))", "{{source}}"),
                    unit="s"), 12, 8),
        (timeseries("Sync runs by outcome (per hour)", ("sum by (source, status) (increase(wi_sync_runs_total[1h]))",
                                                       "{{source}} {{status}}"), stack=True), 12, 8),
        (timeseries("Kafka backlog by consumer", ("sum by (consumer) (wi_kafka_consumer_lag)", "{{consumer}}"),
                    description="Messages waiting. It should return to 0 within minutes."), 12, 8),
        (timeseries("Kafka messages per minute by outcome",
                    ("sum by (consumer, outcome) (rate(wi_kafka_consumed_total[5m])) * 60", "{{consumer}} {{outcome}}")), 12, 8),
        (timeseries("Kafka handling time p95",
                    ("histogram_quantile(0.95, sum by (consumer, le) (rate(wi_kafka_process_duration_seconds_bucket[10m])))",
                     "{{consumer}}"), unit="s"), 12, 8),
        (logs("Ingestion warnings and errors", '{service_name="wi-ingestion"} | severity_text=~"WARN|WARNING|ERROR|CRITICAL"'), 24, 10),
    ])


def agent_and_nudges() -> dict[str, Any]:
    return dashboard("wi-agent-nudges", "Wi · Agent & Nudges", "WhatsApp replies, tool calls and reminder delivery.", [
        (stat("Replies (24h)", "sum(increase(wi_agent_replies_total[24h]))"), 6, 4),
        (stat("Failed replies (24h)", 'sum(increase(wi_agent_replies_total{status!="SUCCESS"}[24h]))', "short",
              [(None, "green"), (1, "orange"), (10, "red")]), 6, 4),
        (stat("Reminders sent (24h)", 'sum(increase(wi_nudges_sends_total{outcome="sent"}[24h]))'), 6, 4),
        (stat("Reminders not delivered (24h)", 'sum(increase(wi_nudges_sends_total{outcome=~"not_delivered|unrecorded"}[24h]))',
              "short", [(None, "green"), (1, "red")]), 6, 4),
        (timeseries("Reply time p50 / p95",
                    ("histogram_quantile(0.5, sum by (le) (rate(wi_agent_reply_duration_seconds_bucket[10m])))", "p50"),
                    ("histogram_quantile(0.95, sum by (le) (rate(wi_agent_reply_duration_seconds_bucket[10m])))", "p95"),
                    unit="s"), 12, 8),
        (timeseries("Tool calls per hour by tool", ("sum by (tool, outcome) (increase(wi_agent_tool_calls_total[1h]))",
                                                   "{{tool}} {{outcome}}"), stack=True), 12, 8),
        (timeseries("Tool time p95", ("histogram_quantile(0.95, sum by (tool, le) (rate(wi_agent_tool_duration_seconds_bucket[15m])))",
                                      "{{tool}}"), unit="s"), 12, 8),
        (timeseries("Reminder sends per hour by outcome", ("sum by (outcome) (increase(wi_nudges_sends_total[1h]))", "{{outcome}}"),
                    stack=True), 12, 8),
        (timeseries("Reminder lateness p95",
                    ("histogram_quantile(0.95, sum by (le) (rate(wi_nudges_lateness_seconds_bucket[15m])))", "p95"), unit="s",
                    description="Target: under 60 s. The alert fires above 120 s."), 12, 8),
        (timeseries("Email intake outcomes per hour",
                    ("sum by (kind, outcome) (increase(wi_nudges_intake_total[1h]))", "{{kind}} {{outcome}}"), stack=True), 12, 8),
    ])


# The Railway Postgres volume (Railway, Postgres service, Volumes). Keep in
# step with the database-size alert in provisioning/alerting/rules.yaml.
PG_VOLUME_BYTES = 5000 * 1000 ** 2
MB = 1000 ** 2
# On the volume: every database plus the WAL (sqlquery/postgres in the
# collector). Railway's own figure is ~60 MB higher (system files).
PG_ON_DISK = "(sum(postgresql_storage_databases_bytes) + sum(postgresql_storage_wal_bytes))"


def platform() -> dict[str, Any]:
    """What runs underneath Wi: Postgres, read by the collector's
    postgresql receiver (statistics views only, as wi_pgmon), and which
    secrets each service was given at startup."""
    return dashboard("wi-platform", "Wi · Platform", "Postgres health: size, connections, load, tables. Secrets each service holds.", [
        (stat("On disk (data + WAL)", PG_ON_DISK, "decbytes",
              [(None, "green"), (0.6 * PG_VOLUME_BYTES, "orange"), (0.75 * PG_VOLUME_BYTES, "red")],
              f"Every database plus the write-ahead log, on a {PG_VOLUME_BYTES // MB} MB volume."), 6, 4),
        (stat("Volume used", f"{PG_ON_DISK} / {PG_VOLUME_BYTES}", "percentunit",
              [(None, "green"), (0.6, "orange"), (0.75, "red")],
              "Data + WAL against the volume. Railway's figure is ~60 MB higher (system files). "
              "The alert fires at 75%: grow the volume in Railway before then."), 6, 4),
        (stat("Connections used", "sum(postgresql_backends) / max(postgresql_connection_max)", "percentunit",
              [(None, "green"), (0.6, "orange"), (0.8, "red")]), 6, 4),
        (stat("Cache hit ratio", "sum(rate(postgresql_blks_hit_total[15m])) / "
              "(sum(rate(postgresql_blks_hit_total[15m])) + sum(rate(postgresql_blks_read_total[15m])))", "percentunit",
              [(None, "red"), (0.9, "orange"), (0.99, "green")],
              "Reads served from memory. Below 99% for long means Postgres needs more memory."), 6, 4),
        (timeseries("Disk", ("sum(postgresql_storage_databases_bytes)", "all databases"),
                    ("sum(postgresql_storage_wal_bytes)", "write-ahead log (WAL)"),
                    (f"vector({PG_VOLUME_BYTES})", "volume"), unit="decbytes",
                    description="WAL may grow to max_wal_size (1 GB) during heavy writes."), 12, 8),
        (timeseries("Connections", ("sum(postgresql_backends)", "open"), ("max(postgresql_connection_max)", "max"),
                    unit="short"), 12, 8),
        (timeseries("Transactions / s", ("sum(rate(postgresql_commits_total[5m]))", "commits"),
                    ("sum(rate(postgresql_rollbacks_total[5m]))", "rollbacks"), unit="ops"), 12, 8),
        (timeseries("Rows written / s", ("sum(rate(postgresql_tup_inserted_total[5m]))", "inserted"),
                    ("sum(rate(postgresql_tup_updated_total[5m]))", "updated"),
                    ("sum(rate(postgresql_tup_deleted_total[5m]))", "deleted"), unit="ops", stack=True), 12, 8),
        (timeseries("Largest tables", ("topk(10, sum by (postgresql_table_name) (postgresql_table_size_bytes))",
                                       "{{postgresql_table_name}}"), unit="decbytes"), 12, 8),
        (timeseries("Sequential scans / min (top 10)",
                    ("topk(10, sum by (postgresql_table_name) (rate(postgresql_sequential_scans_total[10m]) * 60))",
                     "{{postgresql_table_name}}"),
                    description="A busy table read top to bottom often is missing an index."), 12, 8),
        (timeseries("Deadlocks and temp files",
                    ("sum(increase(postgresql_deadlocks_total[15m]))", "deadlocks / 15 min"),
                    ("sum(increase(postgresql_temp_files_total[15m]))", "temp files / 15 min"),
                    description="Temp files mean a query ran out of work_mem and spilled to disk."), 12, 8),
        (timeseries("Locks by mode", ("sum by (mode) (postgresql_database_locks)", "{{mode}}"), stack=True), 12, 8),
        # Secrets (llm_gateway/secret_policy.py, CASA 6.7.1).
        (stat("Secret policy violations", "sum(max by (service_name) (wi_secrets_policy_violations)) or vector(0)", "short",
              [(None, "green"), (1, "red")],
              "Secrets a service holds that docs/security/SECRETS.md doesn't give it. Alert: wi-secret-policy."), 6, 8),
        (timeseries("Secrets each service holds", ("count by (service_name) (wi_secrets_loaded)", "{{service_name}}"),
                    description="From each service's own startup check. Names are in the log panel."), 6, 8),
        (logs("Secret retrievals (every service start)",
              '{service_name=~".+"} |~ "secret (loaded|not permitted for this service|not in the access policy)"'), 12, 8),
    ])


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, build in [("overview", overview), ("llm-usage", llm), ("ingestion", ingestion),
                        ("agent-nudges", agent_and_nudges), ("platform", platform)]:
        (OUT / f"{name}.json").write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8")
        print(f"wrote {name}.json")


if __name__ == "__main__":
    main()
