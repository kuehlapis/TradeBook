from collections.abc import Iterator

import pytest
from redis import Redis
from testcontainers.core.container import DockerContainer
from testcontainers.core.waiting_utils import wait_for_logs

from portfolio_tracker import cache


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    with DockerContainer("valkey/valkey:8").with_exposed_ports(6379) as c:  # what Render runs
        wait_for_logs(c, "Ready to accept connections")
        yield f"redis://{c.get_container_host_ip()}:{c.get_exposed_port(6379)}"


def connect(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("PT_REDIS_URL", url)
    monkeypatch.setattr(cache, "_local", {})
    cache._redis.cache_clear()


@pytest.fixture(autouse=True)
def forget_client() -> Iterator[None]:
    yield
    cache._redis.cache_clear()


def test_value_survives_an_app_restart_and_expires(monkeypatch: pytest.MonkeyPatch, redis_url: str) -> None:
    connect(monkeypatch, redis_url)
    cache.save("a", {"n": 1}, 60)
    cache.save("old", "2", -1)
    connect(monkeypatch, redis_url)  # a restarted app has an empty memory
    assert cache.load(["a", "old", "missing"]) == {"a": cache.Entry({"n": 1}, True), "old": cache.Entry("2", False)}
    client = Redis.from_url(redis_url)
    assert 0 < client.ttl("a") <= 60 + cache.KEEP_SECONDS  # type: ignore[operator]


def test_redis_down_falls_back_to_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    connect(monkeypatch, "redis://127.0.0.1:1")
    cache.save("a", "1", 60)
    assert cache.load(["a"]) == {"a": cache.Entry("1", True)}
