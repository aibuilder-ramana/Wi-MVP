from llm_gateway import build_info


def test_reports_the_commit_written_at_deploy(tmp_path, monkeypatch):
    file = tmp_path / "BUILD_COMMIT"
    file.write_text("abc123\n")
    monkeypatch.setattr(build_info, "_FILE", file)
    build_info.build_commit.cache_clear()
    assert build_info.build_commit() == "abc123"


def test_unknown_when_not_deployed(tmp_path, monkeypatch):
    monkeypatch.setattr(build_info, "_FILE", tmp_path / "missing")
    build_info.build_commit.cache_clear()
    assert build_info.build_commit() == "unknown"
