import json
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from portfolio_tracker import screenshots
from portfolio_tracker.screenshots import DECLARED, SETTINGS, ReadError, Settings, read_screenshot

TRADE = {
    "symbol": "AAPL",
    "side": "BUY",
    "quantity": "10",
    "price": "180.50",
    "amount": "1805.00",
    "fee": None,
    "currency": "USD",
    "date": "2026-12-01",
    "time": None,
    "zone": None,
}
READ = {**TRADE, "at": "2026-12-01T15:00:00+00:00"}  # no time shown, so 10:00 in New York
MODEL, FALLBACK = (m.name for m in SETTINGS.models)
POSITION = {"symbol": "D05.SI", "quantity": "100", "average_cost": "35.20", "total_cost": None, "currency": "SGD"}


class Step(SimpleNamespace):
    def model_dump(self) -> dict[str, Any]:
        return dict(vars(self))


def call(tool: str, **arguments: Any) -> Step:
    return Step(type="function_call", id=f"id-{tool}", name=tool, arguments=arguments)


class Gemini:
    """Plays back one answer a round, and keeps what it was sent."""

    def __init__(self, *rounds: Any) -> None:
        self.rounds = list(rounds)
        self.sent: list[dict[str, Any]] = []
        self.interactions = SimpleNamespace(create=self.create)

    def create(self, **kw: Any) -> Any:
        self.sent.append({**kw, "input": list(kw["input"])})
        answer = self.rounds.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(steps=answer)


def test_trades_and_positions_come_from_their_own_tools_with_digits_untouched() -> None:
    gemini = Gemini(
        [call("add_trades", broker="moomoo", trades=[TRADE]), call("add_positions", broker=None, positions=[POSITION])]
    )
    assert read_screenshot(b"jpeg", "key", gemini) == {
        "broker": "moomoo",
        "trades": [READ],
        "positions": [POSITION],
        "problems": [],
    }
    assert len(gemini.sent) == 1  # no paid round just to say goodbye
    first = gemini.sent[0]
    assert (first["model"], first["store"], first["input"][0]["content"][0]["data"]) == (MODEL, False, "anBlZw==")


def test_looks_up_a_name_before_handing_over(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(screenshots.market, "search", lambda name: [{"symbol": "D05.SI", "name": name}])
    gemini = Gemini([call("find_symbol", name="DBS")], [call("add_positions", broker=None, positions=[POSITION])])
    assert read_screenshot(b"jpeg", "key", gemini)["positions"] == [POSITION]
    asked, answered = gemini.sent[1]["input"][1:]
    assert (asked["id"], answered["call_id"], answered["is_error"]) == ("id-find_symbol", "id-find_symbol", False)
    assert json.loads(answered["result"][0]["text"]) == [{"symbol": "D05.SI", "name": "DBS"}]


@pytest.mark.parametrize(
    "wrong",
    [
        call("add_trades", broker=None, trades=[{**TRADE, "quantity": "ten"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "quantity": "-1"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "quantity": "NaN"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "date": "2026-13-01"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "side": "HOLD"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "extra": 1}]),
        call("add_trades", broker=None, trades=[{**TRADE, "zone": "EDT"}]),
        call("add_trades", broker=None, trades=[{**TRADE, "amount": "18050"}]),
        call("add_trades", broker=None, trades=[]),
        call("delete_account"),
    ],
)
def test_a_wrong_call_goes_back_to_be_corrected(wrong: Step) -> None:
    gemini = Gemini([wrong], [call("add_trades", broker=None, trades=[TRADE])])
    assert read_screenshot(b"jpeg", "key", gemini)["trades"] == [READ]
    assert gemini.sent[1]["input"][-1]["is_error"] is True


def test_sums_that_stay_wrong_are_asked_about_once_then_kept() -> None:
    odd = call("add_positions", broker=None, positions=[{**POSITION, "total_cost": "9.99"}])
    gemini = Gemini([odd], [odd])
    assert read_screenshot(b"jpeg", "key", gemini)["positions"][0]["total_cost"] == "9.99"
    assert "Line 1: 100 x 35.20 is 3520.00, not 9.99." in gemini.sent[1]["input"][-1]["result"][0]["text"]
    assert read_screenshot(b"jpeg", "key", Gemini([odd], []))["positions"]  # it had nothing to add
    rounded = {**POSITION, "quantity": "8", "average_cost": "76.12", "total_cost": "608.98"}
    assert read_screenshot(b"jpeg", "key", Gemini([call("add_positions", broker=None, positions=[rounded])]))["positions"]


@pytest.mark.parametrize(
    ("change", "at"),
    [
        ({"time": "18:05", "zone": "America/New_York"}, "2026-12-01T23:05:00+00:00"),
        ({"date": "2021-04-08", "time": "18:05", "zone": "America/New_York"}, "2021-04-08T22:05:00+00:00"),  # summer time
        ({"time": "18:05"}, None),  # no zone printed
        ({"symbol": "D05.SI"}, "2026-12-01T02:00:00+00:00"),
        ({"symbol": "VOD.L"}, None),
        ({"symbol": None}, None),
        ({"date": None}, None),
    ],
)
def test_the_moment_of_a_trade(change: dict[str, Any], at: str | None) -> None:
    gemini = Gemini([call("add_trades", broker=None, trades=[{**TRADE, **change}])])
    assert read_screenshot(b"jpeg", "key", gemini)["trades"][0]["at"] == at


def test_a_hidden_figure_is_reported_and_left_empty() -> None:
    report = call("report_problem", reason="The quantity on the last line is covered.")
    hidden = {**TRADE, "quantity": None}
    found = read_screenshot(b"jpeg", "key", Gemini([report], [report, call("add_trades", broker=None, trades=[hidden])]))
    assert found["problems"] == ["The quantity on the last line is covered."]  # said twice, shown once
    assert found["trades"][0]["quantity"] is None


def test_a_year_of_trades_fits_and_going_over_the_limit_is_never_silent() -> None:
    def read(count: int) -> dict[str, Any]:
        return read_screenshot(b"jpeg", "key", Gemini([call("add_trades", broker=None, trades=[TRADE] * count)]))

    year = read(365)
    assert (len(year["trades"]), year["problems"]) == (365, [])
    over = read(screenshots.MAX_LINES + 1)
    assert len(over["trades"]) == screenshots.MAX_LINES and "Only the first 1000 trades" in over["problems"][0]


def test_a_broken_tool_does_not_lose_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(screenshots.market, "search", None)
    gemini = Gemini([call("find_symbol", name="DBS")], [call("add_positions", broker=None, positions=[POSITION])])
    assert read_screenshot(b"jpeg", "key", gemini)["positions"] == [POSITION]


def test_a_picture_without_trades_finds_nothing() -> None:
    gemini = Gemini([Step(type="model_output")])
    assert read_screenshot(b"jpeg", "key", gemini) == {"broker": None, "trades": [], "positions": [], "problems": []}


def test_it_gives_up_instead_of_looping_forever() -> None:
    gemini = Gemini(*[[call("nonsense")]] * 20)
    with pytest.raises(ReadError, match="couldn't be read"):
        read_screenshot(b"jpeg", "key", gemini)
    assert [s["model"] for s in gemini.sent] == [MODEL] * screenshots.MAX_ROUNDS + [FALLBACK] * screenshots.MAX_ROUNDS


def test_the_fallback_model_starts_again_when_the_first_fails() -> None:
    lost = call("add_trades", broker="wrong", trades=[TRADE])
    gemini = Gemini([lost, call("nonsense")], Busy(), [call("add_positions", broker=None, positions=[POSITION])])
    assert read_screenshot(b"jpeg", "key", gemini) == {"broker": None, "trades": [], "positions": [POSITION], "problems": []}
    assert [(s["model"], len(s["input"])) for s in gemini.sent] == [(MODEL, 1), (MODEL, 5), (FALLBACK, 1)]


@pytest.mark.parametrize(
    "wrong",
    [
        {"models": []},
        {"prompt": ""},
        {"promt": "typo"},
        {"models": [{"name": "slow", "seconds": 91}]},  # Render would drop the request first
    ],
)
def test_a_wrong_prompt_file_stops_the_app_from_starting(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**SETTINGS.model_dump(), **wrong})


def test_declared_schemas_have_no_references() -> None:
    assert [d["name"] for d in DECLARED] == ["find_symbol", "report_problem", "add_trades", "add_positions"]
    assert "$ref" not in json.dumps(DECLARED)


class Busy(Exception):
    status_code = 429


class WrongKey(Exception):
    status_code = 400


@pytest.mark.parametrize(
    ("answer", "message"),
    [(OSError(), "available"), (Busy(), "busy"), (WrongKey("API key not valid: secret-key"), "set up")],
)
def test_problems_become_plain_messages_and_the_key_is_never_logged(
    answer: Exception, message: str, caplog: pytest.LogCaptureFixture
) -> None:
    gemini = Gemini(answer, answer)
    with pytest.raises(ReadError, match=message):
        read_screenshot(b"jpeg", "secret-key", gemini)
    assert len(gemini.sent) == (1 if isinstance(answer, WrongKey) else 2)  # a refused key isn't tried twice
    assert ("GEMINI_API_KEY" in caplog.text) == isinstance(answer, WrongKey)  # so the site's owner notices
    assert "secret-key" not in caplog.text


def test_lookups_stop_after_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    searched: list[str] = []
    monkeypatch.setattr(screenshots.market, "search", lambda name: searched.append(name) or [])
    many = [Step(type="function_call", id=f"id-{i}", name="find_symbol", arguments={"name": f"Co {i}"}) for i in range(30)]
    gemini = Gemini(many, [call("add_trades", broker=None, trades=[TRADE])])
    assert read_screenshot(b"jpeg", "key", gemini)["trades"] == [READ]
    assert len(searched) == screenshots.MAX_LOOKUPS


@pytest.mark.parametrize(
    ("upload", "kind", "mime"),
    [(b"\xff\xd8\xff", "image", "image/jpeg"), (b"%PDF-1.7", "document", "application/pdf")],
)
def test_gemini_is_told_what_kind_of_file_it_gets(upload: bytes, kind: str, mime: str) -> None:
    gemini = Gemini([])
    read_screenshot(upload, "key", gemini)
    sent = gemini.sent[0]["input"][0]["content"][0]
    assert (sent["type"], sent["mime_type"]) == (kind, mime)
