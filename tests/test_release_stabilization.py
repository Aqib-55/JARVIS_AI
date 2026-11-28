"""Release stabilization & cross-restart verification tests (isolated from personal data)."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import patch

import yaml

from config.settings import _PROJECT_ROOT
from core.agent import JarvisAgent
from core.permissions import PermissionLevel, PermissionManager
from main import register_tools
from memory.database import DatabaseManager
from memory.memory_manager import MemoryManager
from providers.base import BaseProvider, ModelResponse
from providers.ollama import OllamaConnectionError, OllamaProvider
from tools.registry import ToolRegistry


class _StubProvider(BaseProvider):
    def connect(self) -> bool:
        return True

    def is_connected(self) -> bool:
        return True

    def get_model_name(self) -> str:
        return "qwen3.5:4b"

    def get_provider_name(self) -> str:
        return "ollama"

    def generate(self, messages, system_instruction=None, stream_callback=None) -> ModelResponse:
        return ModelResponse(text="OK", provider="ollama", model="qwen3.5:4b")

    def generate_with_tools(self, messages, tool_declarations, system_instruction=None, stream_callback=None) -> ModelResponse:
        return ModelResponse(text="OK", provider="ollama", model="qwen3.5:4b")

    def send_function_results(self, messages, function_calls, function_responses, tool_declarations, system_instruction=None, stream_callback=None) -> ModelResponse:
        return ModelResponse(text="OK", provider="ollama", model="qwen3.5:4b")


def test_sqlite_memory_persists_across_restart_and_deletion(tmp_path: Path):
    db_file = tmp_path / "data" / "jarvis_restart_test.db"

    # Session 1: store temporary fact & preference
    db1 = DatabaseManager(db_file)
    db1.initialize()
    mm1 = MemoryManager(db1)
    fact_id = mm1.add_fact("release_test", "Temporary stabilization verification marker")
    mm1.set_preference("release_pref_key", "verified_value")
    assert fact_id > 0

    # Session 2 (simulated restart with brand-new instances on same SQLite file)
    db2 = DatabaseManager(db_file)
    db2.initialize()
    mm2 = MemoryManager(db2)
    facts = mm2.get_facts(category="release_test")
    assert any(f["id"] == fact_id and "stabilization verification marker" in f["fact"] for f in facts)
    assert mm2.get_preference("release_pref_key") == "verified_value"

    # Delete and verify removal persists across another restart
    assert mm2.delete_fact(fact_id) is True
    assert mm2.delete_preference("release_pref_key") is True

    db3 = DatabaseManager(db_file)
    db3.initialize()
    mm3 = MemoryManager(db3)
    assert all(f["id"] != fact_id for f in mm3.get_facts(category="release_test"))
    assert mm3.get_preference("release_pref_key") is None


def test_tool_registry_26_tools_permissions_and_emergency_stop():
    registry = ToolRegistry()
    register_tools(registry)
    tools = registry.list_tools()
    assert len(tools) == 26
    categories = {t.category.value for t in tools}
    assert len(categories) == 4

    pm = PermissionManager()
    read_chk = pm.check(PermissionLevel.LEVEL_0_READ_ONLY, "get_datetime", {})
    assert read_chk.allowed is True and read_chk.needs_approval is False

    high_chk = pm.check(PermissionLevel.LEVEL_3_HIGH_RISK, "delete_file", {"file_name": "tmp.txt"})
    assert high_chk.allowed is False and high_chk.needs_approval is True

    pm.trigger_emergency_stop("Release test stop")
    blocked_chk = pm.check(PermissionLevel.LEVEL_0_READ_ONLY, "get_datetime", {})
    assert blocked_chk.allowed is False
    pm.clear_emergency_stop()
    resumed_chk = pm.check(PermissionLevel.LEVEL_0_READ_ONLY, "get_datetime", {})
    assert resumed_chk.allowed is True


def test_unreachable_ollama_fails_gracefully(tmp_path: Path):
    db = DatabaseManager(tmp_path / "offline.db")
    registry = ToolRegistry()
    register_tools(registry)
    provider = OllamaProvider(base_url="http://127.0.0.1:19999", model="qwen3.5:4b", timeout=1)
    agent = JarvisAgent(provider=provider, registry=registry, db=db)

    with patch.object(provider, "_http_get", side_effect=OllamaConnectionError("Connection refused")):
        assert agent.initialize() is False
        assert agent.get_status()["connected"] is False


def test_workflows_and_env_example_are_valid_and_secret_free():
    env_example = (_PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AI_PROVIDER=ollama" in env_example
    assert "LOCAL_AI_ONLY=true" in env_example
    secret_pat = re.compile(r"(AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})")
    assert not secret_pat.findall(env_example)

    for wf_rel in (".github/workflows/ci.yml", ".github/workflows/build-windows-exe.yml"):
        wf_path = _PROJECT_ROOT / wf_rel
        assert wf_path.is_file()
        parsed = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
        assert "jobs" in parsed and len(parsed["jobs"]) >= 1
