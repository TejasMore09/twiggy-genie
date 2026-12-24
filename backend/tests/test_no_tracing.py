"""No conversation may leave our server through LangSmith, which LangGraph installs."""

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import langsmith
import pytest
from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import run_trees
from langsmith.utils import get_env_var, tracing_is_enabled

from app.config import TRACING_SWITCHES, Settings
from app.db.engine import Database
from tests.talk import Stage
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio


@pytest.fixture
def langsmith_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[bytes]]:
    """Switches tracing on in every way there is, and collects what is sent."""
    received: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.append(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self.send_response(202)
            self.end_headers()

        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    for name in TRACING_SWITCHES:
        # The oldest switch sends nothing any more. LangChain only refuses to work with it.
        monkeypatch.setenv(name, "false" if name == "LANGCHAIN_TRACING" else "true")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("LANGSMITH_API_KEY", "not-a-key")
    # LangSmith remembers what it has read, and the client it has made.
    forget: Callable[[], None] = get_env_var.cache_clear  # type: ignore[attr-defined]
    forget()
    monkeypatch.setattr(run_trees, "_CLIENT", None)
    langsmith.configure(enabled=True)
    yield received
    run_trees.get_cached_client().close(timeout=5)
    langsmith.configure(enabled=None)
    forget()
    server.shutdown()


@pytest.mark.parametrize("lock", [True, False])
async def test_a_conversation_is_never_sent(
    settings: Settings,
    database: Database,
    langsmith_server: list[bytes],
    monkeypatch: pytest.MonkeyPatch,
    lock: bool,
) -> None:
    if not lock:
        # The control: without our lock the same turn is sent, so this test would notice.
        unlocked = langsmith.tracing_context
        monkeypatch.setattr("app.agent.genie.tracing_context", lambda enabled: unlocked())
    assert tracing_is_enabled()
    stage = Stage(settings, database)
    stage.models.talk = lambda _: says("Try the secret dish.")
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", action="order", dish="masala dosa")
    await visitor.say("what is good here?", action="chat")
    wait_for_all_tracers()
    run_trees.get_cached_client().flush()
    assert bool(langsmith_server) is not lock


def test_the_environment_cannot_switch_it_on() -> None:
    """In a fresh process, as on the server. This also covers scripts that use the agent."""
    check = (
        "import app.main, os\n"
        "from langsmith.utils import tracing_is_enabled\n"
        "assert tracing_is_enabled() is False\n"
        f"assert all(os.environ[name] == 'false' for name in {TRACING_SWITCHES})\n"
    )
    environment = os.environ | dict.fromkeys(TRACING_SWITCHES, "true")
    subprocess.run([sys.executable, "-c", check], env=environment, check=True, timeout=60)  # noqa: S603


def test_langsmith_is_not_part_of_pytest(pytestconfig: pytest.Config) -> None:
    assert not pytestconfig.pluginmanager.has_plugin("langsmith_plugin")
