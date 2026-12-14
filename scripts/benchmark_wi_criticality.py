"""Run labeled cases through the local classifier and render an HTML report."""
import argparse
import os
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from secrets import token_hex
from time import monotonic, sleep
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from wi_criticality.config import get_settings
from wi_criticality.main import app

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "docs/criticality/benchmarks/wi-criticality-benchmark-prompts.txt"
MILESTONE_PROMPTS = ROOT / "docs/criticality/benchmarks/wi-criticality-milestone-prompts.txt"
REPORT = ROOT / "docs/criticality/benchmarks/wi-criticality-local-benchmark.html"
GROUPS = {
    "implicit": "Implicit · standalone",
    "context": "Depends on conversation",
    "explicit": "Explicit stakes",
    "routine": "Routine · standalone",
    "milestone": "Milestone planning and controls",
}


def load_cases(path, count):
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        group, label, domain, prompt, rationale, *context = line.split("|")
        cases.append((group, label, domain, prompt, rationale, context))
    if len(cases) != count or len({case[3] for case in cases}) != count:
        raise ValueError(f"Expected exactly {count} unique prompts in {path}")
    return cases


def classify(cases, token):
    with TestClient(app) as client:
        health = client.get("/health").json()
        deadline = monotonic() + 15
        while True:
            ready = client.get("/ready").json()
            status = ready["checks"]["classification"]
            if ready["ready"]:
                break
            if status in {"provider_error", "invalid_output"} or monotonic() >= deadline:
                raise SystemExit(f"Benchmark stopped before sending prompts: Jev readiness returned {status}")
            sleep(0.2)
        results = []
        for _group, _label, _domain, prompt, _rationale, context in cases:
            messages = [{"role": "user", "text": earlier} for earlier in context]
            request_id = str(uuid4())
            res = client.post("/v1/classify", headers={"X-Service-Token": token}, json={
                "request_id": request_id,
                "classifier": "criticality",
                "prompt": prompt,
                "context": messages,
                "conversation": messages,
            })
            res.raise_for_status()
            result = res.json()
            if result["request_id"] != request_id:
                raise ValueError("Classifier returned a mismatched request ID")
            results.append(result)
            if len(results) % 10 == 0:
                print(f"Received {len(results)}/{len(cases)} responses", flush=True)
    return health, results


def outcome(label, result):
    if result["status"] != "ok":
        return "Unscored"
    if label == "critical" and result["band"] == "non_critical":
        return "Missed critical"
    if label == "routine" and result["band"] != "non_critical":
        return "Routine retained"
    return "Matches gate expectation"


def ratio(numerator, denominator):
    if denominator == 0:
        return "—"
    return f"{numerator}/{denominator} ({numerator / denominator:.1%})"


def summary(rows):
    valid = [(case, result) for case, result in rows if result["status"] == "ok"]
    critical = [(case, result) for case, result in valid if case[1] == "critical"]
    return (
        str(len(rows)),
        str(len(valid)),
        ratio(sum(outcome(case[1], result) == "Matches gate expectation" for case, result in valid), len(valid)),
        ratio(sum(result["band"] == "non_critical" for _, result in critical), len(critical)),
        ratio(sum(result["band"] == "critical" for _, result in critical), len(critical)),
    )


def render_row(number, case, result):
    group, label, domain, prompt, rationale, context = case
    verdict = outcome(label, result)
    band = result["band"]
    score = result["score"]
    score_text = "—" if score is None else f"{score:.4f}"
    prior = "".join(f"<p><strong>Earlier user message</strong> {escape(msg)}</p>" for msg in context)
    detail = (
        f"<details><summary>Label rationale and request details</summary>{prior}"
        f"<p>{escape(rationale)}</p><p>{escape(result['status'])} · {result['latency_ms']} ms"
        f" · <code>{escape(result['request_id'])}</code></p></details>"
    )
    return (
        f'<tr data-group="{group}" data-verdict="{verdict}" data-band="{band}"><td>{number:03d}</td>'
        f"<td>{escape(prompt)}{detail}</td><td>{GROUPS[group]}<br><small>{escape(domain)}</small></td>"
        f"<td>{label.title()}</td><td>{escape(band.replace('_', ' '))}</td><td>{score_text}</td>"
        f"<td>{verdict}</td></tr>"
    )


def render(cases, results, health):
    rows = list(zip(cases, results, strict=True))
    groups = [("All cases", rows)]
    for group, title in GROUPS.items():
        subset = [row for row in rows if row[0][0] == group]
        if subset:
            groups.append((title, subset))
    groups.append(("Implicit stakes · combined", [
        row for row in rows if row[0][0] in {"implicit", "context"} and row[0][1] == "critical"
    ]))
    summaries = "".join(
        f'<tr><th scope="row">{title}</th>' + "".join(f"<td>{value}</td>" for value in summary(group)) + "</tr>"
        for title, group in groups
    )
    bands = ("critical", "uncertain", "non_critical", "unknown")
    matrix = ""
    for label in ("critical", "routine"):
        counts = Counter(result["band"] for case, result in rows if case[1] == label)
        cells = "".join(f"<td>{counts[band]}</td>" for band in bands)
        matrix += f'<tr><th scope="row">{label.title()}</th>{cells}</tr>'
    status = Counter(result["status"] for result in results)
    if status["ok"] == 0:
        headline = "Accuracy unavailable · zero scored responses"
        note = "The local service responded, but its Jev provider returned no usable scores."
    else:
        headline = f"{summary(rows)[2]} matched the gate expectation"
        note = f"The local service scored {status['ok']} of {len(rows)} requests through Jev."
    models = ", ".join(sorted({result["model"] for result in results if result["model"]})) or "unreported"
    details = "".join(render_row(i, case, result) for i, (case, result) in enumerate(rows, start=1))
    present_groups = {case[0] for case in cases}
    group_options = "".join(
        f'<option value="{key}">{name}</option>' for key, name in GROUPS.items() if key in present_groups
    )
    timestamp = datetime.now(ZoneInfo("America/New_York")).strftime("%b %d, %Y · %I:%M %p %Z")
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wi Criticality · Local Benchmark</title>
<style>
body{{margin:0;background:#f2f5f3;color:#142923;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:1200px;margin:auto;padding:clamp(16px,4vw,52px)}}
header,section{{background:#fff;border:1px solid #d6e0da;border-radius:14px;padding:clamp(14px,3vw,28px);margin-bottom:18px}}
header{{background:#17382e;color:#fff}} h1,h2,p{{margin:0 0 12px}} h1{{font-size:clamp(26px,4vw,42px);line-height:1.15}}
small,.muted{{color:#4c6259}} header small{{color:#cfe2d7}} .scroll{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse}} td,th{{padding:10px;text-align:left;vertical-align:top;border-bottom:1px solid #dfe8e3}}
thead{{background:#e7efea}} tbody tr:hover{{background:#f7faf8}} details{{font-size:.84rem;color:#425f52;margin-top:6px}}
summary{{cursor:pointer}} details p{{margin:5px 0}} .filters{{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0}}
input,select{{box-sizing:border-box;display:block;font:inherit;padding:6px;border:1px solid #789187;border-radius:5px;background:white;color:inherit}}
label{{font-size:.85rem}} .cases td:nth-child(2){{min-width:260px}} [hidden]{{display:none}}
</style>
<main>
<header><small>Wi Criticality · Local benchmark · {escape(timestamp)}</small>
<h1>{escape(headline)}</h1><p>{escape(note)}</p>
<small>{len(cases)} benchmark prompts · {escape(health['config_version'])} · Model {escape(models)} · Commit {escape(health['commit'])}</small></header>
<section><h2>Accuracy by prompt type</h2>
<div class="scroll"><table><thead><tr><th>Prompt type</th><th>Cases</th><th>Scored</th><th>Gate accuracy</th>
<th>Critical missed</th><th>Critical in top band</th></tr></thead><tbody>{summaries}</tbody></table></div>
<p class="muted">Gate accuracy counts critical and uncertain as retained, and non-critical as suppressed.
Critical missed measures suppression among scored expected-critical cases. Accuracy denominators exclude unscored responses.</p>
<h2>Expected label vs. returned band</h2><div class="scroll"><table><thead><tr><th>Expected</th>
<th>Critical</th><th>Uncertain</th><th>Non-critical</th><th>Unknown</th></tr></thead><tbody>{matrix}</tbody></table></div>
<p>API statuses · {escape(' · '.join(f'{key} {value}' for key, value in sorted(status.items())))}</p></section>
<section><h2>Review each prompt</h2>
<div class="filters">
<label>Search<input id="query" type="search" placeholder="Prompt, topic or context"></label>
<label>Prompt type<select id="group"><option value="">All types</option>{group_options}</select></label>
<label>Outcome<select id="verdict"><option value="">All outcomes</option><option>Missed critical</option>
<option>Routine retained</option><option>Matches gate expectation</option><option>Unscored</option></select></label>
<label>Returned band<select id="band"><option value="">All bands</option><option>critical</option>
<option>uncertain</option><option value="non_critical">non-critical</option><option>unknown</option></select></label>
</div><p id="count" role="status">{len(cases)} of {len(cases)} cases</p>
<div class="scroll"><table class="cases"><thead><tr><th>ID</th><th>Prompt</th><th>Group</th><th>Expected</th>
<th>Band</th><th>Score</th><th>Outcome</th></tr></thead><tbody>{details}</tbody></table></div></section>
<section><h2>Method</h2><p>Unique prompts labeled before execution by one reviewer using the service's definition
of personal stakes. The sample deliberately includes many consequential cases. It estimates behavior on this benchmark.</p>
<p>Each case was sent once to the local FastAPI app's authenticated <code>POST /v1/classify</code> through an in-process HTTP test client.
The service selected its configured bundle and used its real Jev provider. Context cases supplied the same prior user message
in both supported context fields. Account memory, the WhatsApp gate, and production traffic were outside this test.</p></section>
</main>
<script>
const fields = ['query', 'group', 'verdict', 'band'].map(id => document.getElementById(id));
const rows = [...document.querySelectorAll('.cases tbody tr')];
const count = document.getElementById('count');
function filter() {{
  const [query, group, verdict, band] = fields.map(field => field.value);
  let visible = 0;
  for (const row of rows) {{
    row.hidden = !row.textContent.toLowerCase().includes(query.trim().toLowerCase())
      || (group && row.dataset.group !== group)
      || (verdict && row.dataset.verdict !== verdict)
      || (band && row.dataset.band !== band);
    if (!row.hidden) visible++;
  }}
  count.textContent = visible + ' of ' + rows.length + ' cases';
}}
fields.forEach(field => {{ field.addEventListener('input', filter); field.addEventListener('change', filter); }});
</script></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    parser.add_argument("--milestones", action="store_true", help="Include the milestone cases and controls")
    args = parser.parse_args()
    token = token_hex(24)
    os.environ["INTERNAL_SERVICE_TOKEN"] = token
    if not get_settings().jev_api_key:
        raise SystemExit("Benchmark stopped before sending prompts: JEV_API_KEY is missing")
    cases = load_cases(PROMPTS, 100)
    if args.milestones:
        cases.extend(load_cases(MILESTONE_PROMPTS, 8))
    health, results = classify(cases, token)
    args.output.write_text(render(cases, results, health), encoding="utf-8")
    print(f"Report: {args.output}", flush=True)
    return 0 if all(result["status"] == "ok" for result in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
