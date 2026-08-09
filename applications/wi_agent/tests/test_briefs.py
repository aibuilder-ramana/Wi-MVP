from wi_agent import briefs


def test_brief_keys_match_labels():
    assert set(briefs.BRIEFS.keys()) == set(briefs.LABELS.keys())


def test_clean_markdown_strips_bold_italic_headers():
    # Matches the mockup's regex chain: '#'-markers are stripped but the
    # heading text itself stays on its own line (no whole-line removal).
    text = "# Heading\n**bold** and *italic* stay as plain text"
    cleaned = briefs.clean_markdown(text)
    assert cleaned == "Heading\nbold and italic stay as plain text"
    assert "*" not in cleaned
    assert "#" not in cleaned


def test_clean_markdown_handles_empty():
    assert briefs.clean_markdown("") == ""
    assert briefs.clean_markdown(None) == ""


def test_build_custom_brief_prompt_matches_mockup_template():
    prompt = briefs.build_custom_brief_prompt(
        instructions="Summarize my spending vs last month.",
        sources=["Messages", "Bank/UPI"],
        cadence="Weekly",
        name="Money Check",
    )
    assert prompt == (
        "Summarize my spending vs last month. "
        "Use these data sources: Messages, Bank/UPI. "
        'Cadence: Weekly. Title this brief "Money Check".'
    )


def test_build_custom_brief_prompt_without_sources():
    prompt = briefs.build_custom_brief_prompt(
        instructions="Tell me about my day.",
        sources=[],
        cadence="On demand",
        name="Daily",
    )
    assert "Use these data sources" not in prompt
    assert prompt.endswith('Title this brief "Daily".')
