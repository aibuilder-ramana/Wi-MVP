"""extract_fields' own contract: never raise, return the safe-empty
shape on any failure (malformed/erroring provider call, or empty input
text) - the rest of the package relies on this to keep service.py free
of its own try/except.
"""
import uuid

from wi_connectors.wi_linkedin.extractor import _EMPTY_RESULT, _Extraction, extract_fields

USER = uuid.UUID("00000000-0000-0000-0000-000000000001")


class _StubStructuredModel:
    """Stands in for the object .with_structured_output(...) returns -
    its own .ainvoke is what a real LangChain chat model's would be."""
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    async def ainvoke(self, messages):
        if self._error:
            raise self._error
        return self._result


class _StubModel:
    def __init__(self, structured):
        self._structured = structured

    def with_structured_output(self, schema):
        return self._structured


async def test_empty_input_text_returns_safe_empty_without_calling_the_model(monkeypatch):
    called = False

    def fail_if_called(user_id):
        nonlocal called
        called = True

    monkeypatch.setattr("wi_connectors.wi_linkedin.extractor._build_model", fail_if_called)

    fields = await extract_fields("", user_id=USER)

    assert fields == _EMPTY_RESULT
    assert called is False


async def test_a_provider_error_returns_safe_empty(monkeypatch):
    monkeypatch.setattr(
        "wi_connectors.wi_linkedin.extractor._build_model",
        lambda user_id: _StubModel(_StubStructuredModel(error=RuntimeError("provider down"))),
    )

    fields = await extract_fields("Jane Doe is an engineer.", user_id=USER)

    assert fields == _EMPTY_RESULT


async def test_a_well_formed_structured_result_is_mapped_through(monkeypatch):
    parsed = _Extraction(
        name="Jane Doe", headline="Engineer at Acme", location="SF",
        work_experience=[{"company": "Acme", "title": "Engineer", "dates": "2020-present"}],
        education=[], skills=["Python"], summary="An engineer.",
    )
    monkeypatch.setattr(
        "wi_connectors.wi_linkedin.extractor._build_model",
        lambda user_id: _StubModel(_StubStructuredModel(result=parsed)),
    )

    fields = await extract_fields("Jane Doe is an engineer at Acme.", user_id=USER)

    assert fields["name"] == "Jane Doe"
    assert fields["headline"] == "Engineer at Acme"
    assert fields["work_experience"] == [{"company": "Acme", "title": "Engineer", "dates": "2020-present"}]
    assert fields["skills"] == ["Python"]
