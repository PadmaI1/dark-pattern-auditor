from types import SimpleNamespace

from google.genai.errors import ClientError, ServerError
import pytest

import model_reliability as reliability


@pytest.mark.parametrize(("status", "category", "retryable"), [
    (400, "invalid_request", False), (401, "request_error", False), (429, "rate_limit", True),
    (503, "provider_transient", True), (501, "provider_error", False), (408, "timeout", True),
])
def test_status_classification(status, category, retryable):
    cls = ClientError if status < 500 else ServerError
    cause = cls(status, {"error": {"message": "secret request content"}})
    outer = RuntimeError("secret outer")
    outer.__cause__ = cause
    details = reliability.error_details(outer)
    assert details["http_status"] == status
    assert details["error_category"] == category and details["retryable"] is retryable
    assert "secret" not in repr(details)


def test_daily_quota_and_retry_after():
    error = ClientError(429, {"error": {
        "status": "RESOURCE_EXHAUSTED",
        "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}, {"retryDelay": "6.5s"}],
    }}, SimpleNamespace(status_code=429, headers={"Retry-After": "8"}))
    details = reliability.error_details(error)
    assert details["provider_reason"] == "RESOURCE_EXHAUSTED"
    assert details["retry_after_s"] == 8
    assert details["error_category"] == "long_window_quota"
    assert not details["retryable"]
    assert reliability.retry_delay(1, 8) == 8


def test_production_model_metadata_and_nonretryable_request(caplog):
    class Model:
        model = "gemini-2.5-flash"

        def with_structured_output(self, schema, *, include_raw):
            assert include_raw
            return self

        def invoke(self, prompt):
            if prompt == "succeed":
                return {"raw": SimpleNamespace(response_metadata={"model_name": "gemini-3.5-flash-lite"}),
                        "parsed": "output", "parsing_error": None}
            self.calls += 1
            raise ClientError(400, {"error": {"message": "private payload"}})

    model = Model()
    model.calls = 0
    client = reliability.ReliableChat(model, object, "classification")
    assert client.invoke("succeed") == "output"
    assert "gemini-2.5-flash" in caplog.text and "gemini-3.5-flash-lite" in caplog.text
    with pytest.raises(reliability.ProviderCallError) as error:
        client.invoke("fail")
    assert model.calls == 1 and error.value.details["http_status"] == 400
    assert "private payload" not in caplog.text and "private payload" not in str(error.value)
