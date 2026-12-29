# Test the Gemini client with a fake, and the choice of the competent authority.

import logging
import time
from types import SimpleNamespace
import httpx
import pytest
from google.genai._interactions_errors import APIError, APITimeoutError
from config.settings import Settings
from model.authorities import pick_authority
from model.llm_client import (CallCounter, LlmError, LlmLimitError, LlmNoKeyError, create_gemini_client,
                              generate_json)

MAIN, SPARE = "gemini-3.5-flash-lite", "gemini-3.8-flash"
REQUEST = httpx.Request("POST", "http://test")


# A client that gives the prepared outcomes in order and remembers every call.
class FakeClient:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), []
        self.interactions = self

    # Raise the next outcome if it is an error, otherwise answer with it.
    def create(self, **request):
        self.calls.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        usage = SimpleNamespace(total_input_tokens=10, total_output_tokens=4, total_thought_tokens=None)
        return SimpleNamespace(output_text=outcome, usage=usage)


# Build the error the library raises for an HTTP status.
def status_error(status):
    response = httpx.Response(status, request=REQUEST)
    return APIError.generate(status, {"message": "secret body"}, None, response)


# Build settings that do not read the .env file.
def make_settings(**values):
    return Settings(_env_file=None, **values)


# Call the client with a short question.
def ask(client, seconds=60, counter=None):
    return generate_json(client, make_settings(), "سؤال سري", "system", {"type": "object"}, "low",
                         time.monotonic() + seconds, counter)


# A good answer comes back parsed, with its usage and the request written as the docs say.
def test_successful_call():
    client = FakeClient('{"found": true}')
    result = ask(client)
    assert result["data"] == {"found": True}
    assert (result["model"], result["calls"], result["input_tokens"], result["output_tokens"],
            result["thought_tokens"]) == (MAIN, 1, 10, 4, 0)
    request = client.calls[0]
    assert request["store"] is False and request["timeout"] == 20
    assert request["generation_config"] == {"thinking_level": "low"}
    assert request["response_format"]["schema"] == {"type": "object"}
    assert not {"temperature", "top_p", "top_k"} & request.keys()


# Any failure of the main model goes to the spare at once.
@pytest.mark.parametrize("failure", [status_error(503), status_error(429), APITimeoutError(REQUEST), "not json",
                                     "[1]", None])
def test_failure_goes_to_spare(failure):
    client = FakeClient(failure, "{}")
    result = ask(client)
    assert (result["model"], result["calls"]) == (SPARE, 2)
    assert [call["model"] for call in client.calls] == [MAIN, SPARE]


# When both models fail the error is clear and the counter has both calls.
def test_all_attempts_fail():
    counter = CallCounter()
    with pytest.raises(LlmError, match="InternalServerError"):
        ask(FakeClient(*[status_error(500)] * 2), counter=counter)
    assert counter.calls == 2


# When both models are busy the client rests once and tries them again.
def test_busy_models_are_tried_again(monkeypatch):
    rests = []
    monkeypatch.setattr("model.llm_client.BUSY_WAIT_SECONDS", 4)
    monkeypatch.setattr(time, "sleep", rests.append)
    client = FakeClient(status_error(503), status_error(503), "{}")
    result = ask(client)
    assert (result["model"], result["calls"], rests) == (MAIN, 3, [4])


# A busy main model is enough for a second round, even when the spare then hits the free limit.
@pytest.mark.parametrize("failure", [status_error(503), APITimeoutError(REQUEST)])
def test_busy_main_then_limited_spare(monkeypatch, failure):
    rests = []
    monkeypatch.setattr("model.llm_client.BUSY_WAIT_SECONDS", 4)
    monkeypatch.setattr(time, "sleep", rests.append)
    client = FakeClient(failure, status_error(429), "{}")
    result = ask(client)
    assert (result["model"], result["calls"], rests) == (MAIN, 3, [4])
    assert [call["model"] for call in client.calls] == [MAIN, SPARE, MAIN]


# A second busy round, another error or too little time ends the tries.
@pytest.mark.parametrize("status, seconds, calls", [(503, 60, 4), (500, 60, 2), (429, 60, 2), (503, 5, 2)])
def test_end_of_the_tries(monkeypatch, status, seconds, calls):
    monkeypatch.setattr("model.llm_client.BUSY_WAIT_SECONDS", 4)
    monkeypatch.setattr(time, "sleep", lambda wait: None)
    client = FakeClient(*[status_error(status)] * 4)
    with pytest.raises(LlmError):
        ask(client, seconds=seconds)
    assert len(client.calls) == calls


# A limit on the last model is reported as the limit, and a limit only on the main one is not.
def test_final_limit():
    with pytest.raises(LlmLimitError):
        ask(FakeClient(status_error(429), status_error(429)))
    with pytest.raises(LlmError) as raised:
        ask(FakeClient(status_error(429), status_error(500)))
    assert not isinstance(raised.value, LlmLimitError)


# A client on a fake clock: a timed out call takes its whole time limit, any other failure takes no time.
class ClockClient(FakeClient):
    def __init__(self, monkeypatch, *outcomes):
        super().__init__(*outcomes)
        self.now = 1000.0
        monkeypatch.setattr(time, "monotonic", lambda: self.now)

    # Move the clock on a time out, then answer.
    def create(self, **request):
        if isinstance(self.outcomes[0], APITimeoutError):
            self.now += request["timeout"]
        return super().create(**request)


# A hanging main model leaves the spare time, and a fast failure leaves it almost all of it.
@pytest.mark.parametrize("failure, seconds, timeouts", [
    (APITimeoutError(REQUEST), 10, [5, 5]),
    (APITimeoutError(REQUEST), 60, [20, 20]),
    (APITimeoutError(REQUEST), 30, [15, 15]),
    (status_error(503), 10, [5, 10]),
    (status_error(503), 60, [20, 20]),
    (status_error(503), 30, [15, 20]),
])
def test_time_of_each_model(monkeypatch, failure, seconds, timeouts):
    client = ClockClient(monkeypatch, failure, "{}")
    assert ask(client, seconds=seconds)["model"] == SPARE
    assert [call["model"] for call in client.calls] == [MAIN, SPARE]
    assert [call["timeout"] for call in client.calls] == timeouts


# The counter adds up across the calls of one question.
def test_counter_across_calls():
    counter = CallCounter()
    ask(FakeClient("{}"), counter=counter)
    assert ask(FakeClient(status_error(500), "{}"), counter=counter)["calls"] == 2
    assert counter.calls == 3


# No call starts after the deadline, and a short deadline shortens the time limit.
def test_deadline():
    client = FakeClient("{}")
    with pytest.raises(LlmError, match="deadline"):
        ask(client, seconds=-1)
    assert client.calls == []
    ask(client, seconds=5)
    assert 0 < client.calls[0]["timeout"] <= 2.5


# Without a key there is a clear error, and a real client is made with one.
def test_key():
    with pytest.raises(LlmNoKeyError):
        create_gemini_client(make_settings(gemini_api_key=""))
    settings = make_settings(gemini_api_key="fake-key-123")
    assert "fake-key-123" not in repr(settings)
    client = create_gemini_client(settings)
    assert client.interactions.sdk_configuration.retry_config.max_retries == 0


# The logs and the errors never hold the question, the answer or the error body.
def test_nothing_sensitive_is_logged(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LlmError) as raised:
        ask(FakeClient("جواب سري", status_error(400)))
    seen = caplog.text + str(raised.value)
    assert "Gemini call failed" in seen
    assert not any(secret in seen for secret in ["سؤال سري", "جواب سري", "secret body"])


# Only the topic words of the question choose the authority.
@pytest.mark.parametrize("question, link", [
    ("ما حقوق العامل عند صاحب العمل؟", "https://mohre.gov.ae/ar"),
    ("إجازة الموظف الحكومي", "https://www.fahr.gov.ae/en/home"),
    ("كيف أجدد الإقامة؟", "https://icp.gov.ae/"),
    ("How do I register for VAT?", "https://tax.gov.ae/ar/default.aspx"),
    ("ما طريقة عمل الكنافة؟", None),
    ("ما نصاب الزكاة؟", None),
    ("كم نسبة زيادة الإيجار؟", None),
])
def test_pick_authority(question, link):
    authority = pick_authority(question)
    assert (authority and authority["link"]) == link
