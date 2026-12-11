"""scripts/deploy.sh and wait_for_deploy.sh against a throwaway repository and a
fake Railway: the 'production' tag moves only for a deploy proven live."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ALL = ["wi-super-root", "wi-web-service", "wi-ingestion", "wi-nudges-worker", "llm-gateway", "wi-expert", "wi-criticality"]

# Records `up` calls; `deployment list` answers from states.json, newest first.
FAKE_RAILWAY = f"""#!{sys.executable}
import json, os, pathlib, sys
here = pathlib.Path(os.environ["FAKE_RAILWAY_DIR"])
args = sys.argv[1:]
service = args[args.index("--service") + 1]
if args[0] == "up":
    with open(here / "up.jsonl", "a") as log:
        log.write(json.dumps([service, args[args.index("-m") + 1]]) + "\\n")
else:
    states = json.loads((here / "states.json").read_text())
    state = states.get(service, "SUCCESS")
    if state == "BROKEN_CLI":
        sys.exit(1)
    ups = [json.loads(line) for line in (here / "up.jsonl").read_text().splitlines()]
    mine = [message for name, message in ups if name == service]
    old = {{"status": "SUCCESS", "meta": {{"cliMessage": "main 0000000 (earlier)"}}}}
    new = [] if state == "NOT_LISTED" or not mine else [{{"status": state, "meta": {{"cliMessage": mine[-1]}}}}]
    print(json.dumps([{{"status": "BUILDING", "meta": None}}, *new, old]))
"""


class Repo:
    def __init__(self, tmp_path):
        self.fake = tmp_path / "fake"
        self.work = tmp_path / "work"
        origin = tmp_path / "origin.git"
        bin_dir = tmp_path / "bin"
        for path in (self.fake, bin_dir, self.work / "scripts", self.work / "smoke", self.work / "llm_gateway"):
            path.mkdir(parents=True)
        (bin_dir / "railway").write_text(FAKE_RAILWAY)
        (bin_dir / "railway").chmod(0o755)
        (bin_dir / "python3").symlink_to(sys.executable)
        self.env = {
            **os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_RAILWAY_DIR": str(self.fake),
            "DEPLOY_WAIT_SECONDS": "2", "DEPLOY_POLL_SECONDS": "0.1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
            # The fake repo's own smoke tests must not inherit this run's pytest settings.
            "PYTEST_ADDOPTS": "-p no:cacheprovider",
        }
        # sys.executable alone may not find its packages through a symlink.
        self.env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p.endswith("site-packages"))
        for name in ("deploy.sh", "wait_for_deploy.sh"):
            shutil.copy2(ROOT / "scripts" / name, self.work / "scripts" / name)
        self.smoke(passes=True)
        (self.work / "llm_gateway" / "keep").write_text("")
        (self.work / ".gitignore").write_text("__pycache__/\nllm_gateway/BUILD_COMMIT\n")
        self.run("git", "init", "--quiet", "--bare", "-b", "main", str(origin), cwd=tmp_path)
        self.run("git", "init", "--quiet", "-b", "main")
        self.run("git", "remote", "add", "origin", str(origin))
        self.commit()
        self.states({})

    def run(self, *command, cwd=None, check=True):
        return subprocess.run(  # noqa: S603 - fixed commands in a throwaway repository
            command, cwd=cwd or self.work, env=self.env, capture_output=True, text=True, check=check, timeout=60,
        )

    def smoke(self, *, passes):
        (self.work / "smoke" / "test_smoke.py").write_text(
            "import os\n\ndef test_live():\n    assert os.environ['SMOKE_EXPECTED_COMMIT']\n"
            f"    assert {passes}\n"
        )

    def commit(self):
        self.run("git", "add", "-A")
        self.run("git", "commit", "--quiet", "--allow-empty", "-m", "change")
        self.run("git", "push", "--quiet", "origin", "main")

    def states(self, states):
        (self.fake / "states.json").write_text(json.dumps(states))

    def deploy(self, *services):
        return self.run("scripts/deploy.sh", *services, check=False)

    def tag(self):
        found = self.run("git", "ls-remote", "origin", "refs/tags/production").stdout.split()
        return found[0] if found else None

    def head(self):
        return self.run("git", "rev-parse", "HEAD").stdout.strip()

    def uploads(self):
        path = self.fake / "up.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_a_verified_full_deploy_moves_the_tag(repo):
    result = repo.deploy()
    assert result.returncode == 0, result.stdout + result.stderr
    assert repo.tag() == repo.head()
    assert [service for service, _ in repo.uploads()] == ALL
    assert not (repo.work / "llm_gateway" / "BUILD_COMMIT").exists()


@pytest.mark.parametrize("state", ["FAILED", "CRASHED", "BUILDING", "NOT_LISTED", "BROKEN_CLI"])
def test_a_service_not_proven_live_leaves_the_tag(repo, state):
    repo.states({"wi-criticality": state})
    result = repo.deploy()
    assert result.returncode != 0 and repo.tag() is None
    assert "Not marked as deployed" in result.stderr


def test_failing_smoke_tests_leave_the_tag(repo):
    repo.smoke(passes=False)
    repo.commit()
    result = repo.deploy()
    assert result.returncode != 0 and repo.tag() is None
    assert "smoke tests failed" in result.stderr


def test_deploying_some_services_waits_for_them_but_does_not_move_the_tag(repo):
    repo.states({"wi-web-service": "FAILED"})
    result = repo.deploy("wi-criticality")
    assert result.returncode == 0, result.stdout + result.stderr
    assert repo.tag() is None and [service for service, _ in repo.uploads()] == ["wi-criticality"]
    assert "tag is not moved" in result.stdout


def test_an_unknown_service_uploads_nothing(repo):
    result = repo.deploy("wi-criticality", "wi-nothing")
    assert result.returncode != 0 and repo.uploads() == [] and repo.tag() is None


def test_ci_marks_the_commit_only_after_the_wait_and_the_smoke_tests():
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text()
    steps = [workflow.index(f"- name: {name}") for name in (
        "Deploy all services", "Wait until every service is live", "Smoke test the live services",
        "Mark this commit as deployed",
    )]
    assert steps == sorted(steps) and workflow.count("git push -f origin refs/tags/production") == 1
    listed = next(line for line in workflow.splitlines() if line.strip().startswith("SERVICES:"))
    assert listed.split(":", 1)[1].split() == ALL
    assert f"ALL=({' '.join(ALL)})" in (ROOT / "scripts" / "deploy.sh").read_text()
