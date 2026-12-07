"""Phase 5 scenarios through the Groq SDK with a mocked HTTP transport."""

import json

from groq import Groq
from httpx import Client, MockTransport, Response

from src.app.guardrails import catalog_card, catalog_reasons
from src.app.groq_client import NO_MATCH_MESSAGE, MovieBuddyGenerator
from src.app.retriever import MovieBuddyRetriever


def test_retrieved_movies_use_configured_groq_and_catalog_fallback(monkeypatch, tmp_path) -> None:
    values = {
        "GROQ_API_KEY": "test",
        "GROQ_MODEL": "openai/gpt-oss-20b",
        "GROQ_TEMPERATURE": "0.4",
        "GROQ_MAX_COMPLETION_TOKENS": "375",
        "GROQ_REASONING_EFFORT": "medium",
        "GROQ_TIMEOUT_SECONDS": "3",
        "GROQ_MAX_RETRIES": "0",
    }
    (tmp_path / ".env").write_text("\n".join(f"{key}={value}" for key, value in values.items()), encoding="utf-8")
    monkeypatch.setattr("src.app.groq_client.ROOT_DIR", tmp_path)
    for key in values:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GROQ_TEMPERATURE", "0.25")
    retriever = MovieBuddyRetriever(similarity_fn=lambda query, ids: {title_id: 0.8 for title_id in ids})
    result = retriever.retrieve("Movies similar to Iron Man in English", top_k=1)
    film = result.candidates[0]
    result.candidates.append(next(record for record in retriever.records if record["type"] == "Series"))
    expected_reason = catalog_reasons(film)[1]
    requests = []

    def send(request):
        assert request.extensions["timeout"]["read"] == 3.0
        requests.append(json.loads(request.content))
        if len(requests) == 2:
            return Response(429, json={"error": {"message": "Test rate limit"}})
        return Response(200, json={
            "id": "test-completion",
            "object": "chat.completion",
            "created": 0,
            "model": "openai/gpt-oss-20b",
            "choices": [{
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps({"recommendations": [
                    {"title_id": "outside-catalog", "reason": "This film was never retrieved."},
                    {"title_id": film["title_id"], "reason": expected_reason},
                ]})},
            }],
        })

    with Client(transport=MockTransport(send)) as http_client:
        def make_client(**settings):
            assert settings == {"api_key": "test", "timeout": 3.0, "max_retries": 0}
            return Groq(**settings, http_client=http_client)

        monkeypatch.setattr("src.app.groq_client.Groq", make_client)
        generator = MovieBuddyGenerator()
        generated = generator.generate(result)
        fallback = generator.generate(result)

    assert len(requests) == 2
    request = requests[0]
    assert request["model"] == "openai/gpt-oss-20b"
    assert request["temperature"] == 0.25
    assert request["max_completion_tokens"] == 375
    assert request["reasoning_effort"] == "medium"
    schema = request["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["$defs"]["_Reason"]["properties"]["title_id"]["enum"] == [film["title_id"]]
    prompt = request["messages"][0]["content"]
    assert all(setting in prompt for setting in ("openai/gpt-oss-20b", "0.25", "375"))
    candidates = json.loads(request["messages"][1]["content"])["candidates"]
    assert [candidate["title_id"] for candidate in candidates] == [film["title_id"]]
    assert expected_reason in candidates[0]["reason_options"]
    assert [item.film for item in generated.recommendations] == [catalog_card(film)]
    assert generated.recommendations[0].reason == expected_reason
    assert [item.film for item in fallback.recommendations] == [catalog_card(film)]
    assert fallback.recommendations[0].reason == catalog_reasons(film)[0]
    assert fallback.recommendations[0].reason != expected_reason


def test_empty_search_skips_groq() -> None:
    result = MovieBuddyRetriever().retrieve("French movie free to watch on aha under 10 minutes")
    assert result.candidates == []

    def send(request):
        raise AssertionError("An empty result must not send a Groq request.")

    with Groq(api_key="test", http_client=Client(transport=MockTransport(send))) as client:
        generated = MovieBuddyGenerator(client=client).generate(result)

    assert generated.recommendations == []
    assert generated.message == NO_MATCH_MESSAGE
