import importlib.util
import sys
import types
from pathlib import Path

import pytest


def _load_browser_service_app():
    module_name = "bookkeeper_browser_service_app_test"
    if module_name in sys.modules:
        return sys.modules[module_name]

    runtime_stub = types.ModuleType("runtime")
    runtime_stub.BOOKKEEPER_AGENT_1 = "bookkeeper-agent-1"
    runtime_stub.BOOKKEEPER_AGENT_2 = "bookkeeper-agent-2"
    runtime_stub._is_bookkeeper_agent = lambda name: name in {  # noqa: E731
        runtime_stub.BOOKKEEPER_AGENT_1,
        runtime_stub.BOOKKEEPER_AGENT_2,
    }

    class _WorkerRuntimeConfig:
        def __init__(self) -> None:
            self.service_name = "browser-service-test"
            self.llm_model = "test-model"

        def get_agent_max_steps(self, agent_name):  # noqa: ANN001
            return 20

        def get_agent_max_actions_per_step(self, agent_name):  # noqa: ANN001
            return None

    class _WorkerRuntime:
        def __init__(self, config):  # noqa: ANN001
            self.config = config

    runtime_stub.WorkerRuntimeConfig = _WorkerRuntimeConfig
    runtime_stub.WorkerRuntime = _WorkerRuntime
    sys.modules["runtime"] = runtime_stub

    app_path = Path(__file__).resolve().parents[3] / "docker" / "browser-service" / "app.py"
    spec = importlib.util.spec_from_file_location(module_name, app_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class _FakePage:
    def __init__(self, url: str, content: str) -> None:
        self.url = url
        self._content = content

    async def content(self) -> str:
        return self._content


@pytest.mark.asyncio
async def test_paid_match_stop_state_treats_ok_click_as_terminal():
    app = _load_browser_service_app()
    page = _FakePage(
        "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc",
        "Reconcile (14) Claude.ai Subscription San Francisco Usa",
    )

    snapshot = await app._inspect_paid_match_stop_state(  # type: ignore[attr-defined]
        page=page,
        extension_context={"expected_description": "Claude.ai Subscription San Francisco Usa"},
        baseline_count=14,
        step_signal={"clicked_ok_confirmed": True},
    )

    assert snapshot["clicked_ok_confirmed"] is True
    assert snapshot["inline_success"] is True
    assert snapshot["reconcile_count"] == 14
    assert snapshot["statement_visible"] is True
