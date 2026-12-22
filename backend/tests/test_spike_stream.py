import json
import time

import httpx2


def test_events_arrive_one_by_one(live_url: str) -> None:
    arrivals: list[float] = []
    payloads: list[dict[str, int]] = []
    with httpx2.stream("POST", f"{live_url}/api/spike/stream?ticks=3") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        # Stops proxies from compressing, and therefore buffering, the stream.
        assert "no-transform" in response.headers["cache-control"]
        for line in response.iter_lines():
            if line.startswith("data: "):
                arrivals.append(time.monotonic())
                payloads.append(json.loads(line.removeprefix("data: ")))
    assert [payload["seq"] for payload in payloads] == [1, 2, 3]
    # A buffered response would deliver all three at the same moment.
    assert arrivals[-1] - arrivals[0] > 1.5


def test_length_is_capped(live_url: str) -> None:
    assert httpx2.post(f"{live_url}/api/spike/stream?ticks=151").status_code == 422
