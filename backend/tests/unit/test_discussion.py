from typing import Any

import pytest

from portfolio_tracker import cache, discussion


def post(text: str, handle: str = "ann.example", likes: int = 3, **more: Any) -> dict[str, Any]:
    author = {"handle": handle, "displayName": "", "labels": more.pop("author_labels", [])}
    return {
        "uri": f"at://did:plc:{handle.split('.')[0]}/app.bsky.feed.post/3abc",
        "author": author,
        "record": {"text": text},
        "indexedAt": "2026-12-20T10:00:00Z",
        "likeCount": likes,
        **more,
    }


@pytest.fixture(autouse=True)
def empty_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "_local", {})
    monkeypatch.setattr(cache, "_redis", lambda: None)


@pytest.mark.parametrize(
    ("found", "kept"),
    [
        (post("I like $KO here"), True),
        (post("$ko, finally."), True),
        (post("$KO."), True),
        (post("my Ko-fi page"), False),
        (post("$KOS is not it"), False),
        (post("$KO.B is another share"), False),
        (post("$KO", likes=1), False),
        (post("$KO $A $B $C $D $E buy now"), False),
        (post("$KO", labels=[{"val": "spam"}]), False),
        (post("$KO", author_labels=[{"val": "!no-unauthenticated"}]), False),
        (post("$KO", uri="javascript:alert(1)"), False),
    ],
)
def test_only_real_posts_about_the_ticker_are_kept(found: dict[str, Any], kept: bool) -> None:
    assert bool(discussion._keep(found, "$KO")) is kept


def test_one_post_each_and_yahoo_symbols_become_cashtags(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def search(tag: str, sort: str) -> list[dict[str, Any]]:
        asked.append(tag)
        return [post(f"{tag} one"), post(f"{tag} two"), post(f"{tag} three", "bob.example")]

    monkeypatch.setattr(discussion, "_search", search)
    found = discussion.get_discussion("^GSPC")
    assert [p["text"] for p in found["posts"]] == ["$SPX one", "$SPX three"]
    assert found["posts"][0]["url"] == "https://bsky.app/profile/did:plc:ann/post/3abc"
    discussion.get_discussion("^GSPC")  # from the cache
    discussion.get_discussion("BRK-B")
    assert asked == ["$SPX", "$SPX", "$BRK.B", "$BRK.B"]


def test_an_outage_shows_no_old_posts(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.save("discussion:v1:KO", {"posts": [post("$KO")], "failed": False}, -1)
    monkeypatch.setattr(discussion, "_search", lambda tag, sort: 1 / 0)
    assert discussion.get_discussion("KO") == {"posts": [], "failed": True}
