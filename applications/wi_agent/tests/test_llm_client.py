from wi_agent import briefs, llm_client, system_prompt


def test_offline_client_returns_nonempty_for_every_fixed_brief():
    client = llm_client.OfflineTemplateLLMClient()
    system = system_prompt.build_system_prompt("Riya")
    for key, prompt in briefs.BRIEFS.items():
        reply = client.complete(system, prompt)
        assert reply.strip(), f"empty reply for brief '{key}'"
        assert "•" in reply


def test_offline_client_has_generic_fallback_for_custom_prompts():
    client = llm_client.OfflineTemplateLLMClient()
    system = system_prompt.build_system_prompt("Riya")
    reply = client.complete(system, "Summarize my recent LinkedIn activity.")
    assert reply.strip()


def test_get_default_client_is_offline_without_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.OfflineTemplateLLMClient)


def test_system_prompt_mentions_user_name():
    prompt = system_prompt.build_system_prompt("Swapna")
    assert "Swapna" in prompt
    assert "bullet lines start with" in prompt
