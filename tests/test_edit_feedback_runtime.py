"""Install released hooks in an isolated host and emit real Core hook events.

No provider calls or compiler executions. One probe enables optional Ruff; the
other has an empty PATH. A minimal dispatcher capability supplies the same weak
call identity that committed patch events carry; the registry, coordinator,
mounts, and checkers are not mocked.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from importlib.metadata import version

from amplifier_foundation import load_bundle
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]

PROBE = r'''
import asyncio
import importlib
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

from amplifier_core import AmplifierSession
from amplifier_core.hooks import HookRegistry


class Identity:
    pass


async def main():
    plan = json.loads(sys.argv[1])
    root = Path.cwd().resolve()
    session = AmplifierSession(plan)
    coordinator = session.coordinator
    assert isinstance(coordinator.hooks, HookRegistry)
    coordinator.register_capability("session.working_dir", str(root))
    call = SimpleNamespace(name="apply_patch", call_id="patch", identity=Identity())
    coordinator.register_capability("tools.dispatch", SimpleNamespace(current_call=lambda _: call))
    for row in plan["hooks"]:
        module = importlib.import_module("amplifier_module_" + row["module"].replace("-", "_"))
        metadata = await module.mount(coordinator, row["config"])
        assert metadata["name"] == row["module"]
    assert len(coordinator.hooks.list_handlers("tool:post")["tool:post"]) == 3
    assert len(coordinator.hooks.list_handlers("apply-patch:applied")["apply-patch:applied"]) == 3

    async def edit(path, text, tool):
        path.write_text(text)
        if tool == "apply_patch":
            committed = await coordinator.hooks.emit("apply-patch:applied", {"written_path": str(path)})
            assert committed.action == "continue" and not committed.context_injection
        return await coordinator.hooks.emit("tool:post", {
            "tool_name": tool, "tool_call_id": "patch",
            "tool_input": {"file_path": "unresolved-mention"},
            "result": {"success": True, "output": {"file_path": str(path)}},
        })

    clean = {
        "md": "# Notes\n",
        "py": "def answer():\n    return 42\n",
        "ts": "export function answer() {\n  return 42;\n}\n",
        "js": "export function answer() {\n  return 42;\n}\n",
        "rs": "fn answer() -> i32 {\n    42\n}\n",
    }
    complex_code = {
        "py": "def choose(value):\n" + "".join(
            f"    if value == {i}:\n        return {i}\n" for i in range(25)
        ) + "    return -1\n",
        "ts": "export function choose(value: number) {\n" + "".join(
            f"  if (value === {i}) {{ return {i}; }}\n" for i in range(25)
        ) + "  return -1;\n}\n",
    }
    # Rust's non-executing default checks file size; Clippy complexity is opt-in.
    cases = []
    for tool in ("write_file", "apply_patch"):
        for suffix, source in clean.items():
            result = await edit(root / f"clean_{tool}.{suffix}", source, tool)
            assert result.action == "continue", (suffix, tool, result)
            assert not result.context_injection and not result.user_message, result
            cases.append(f"{tool}:{suffix}:quiet")
        for suffix, hook in (("py", "python"), ("ts", "ts"), ("js", "ts"), ("rs", "rust")):
            sources = {"size": ("# row\n" if suffix == "py" else "// row\n") * 505}
            if suffix in complex_code:
                sources["complexity"] = complex_code[suffix]
            for kind, source in sources.items():
                path = root / f"{kind}_{tool}.{suffix}"
                result = await edit(path, source, tool)
                assert result.action == "inject_context", (suffix, kind, tool, result)
                assert f'<system-reminder source="hooks-{hook}-check">' in result.context_injection
                assert "review prompts" in result.context_injection
                assert "TOOL-NOT-FOUND" not in result.context_injection
                assert result.ephemeral and result.append_to_last_tool_result
                # Re-emitting an unchanged committed destination must not flood context.
                repeated = await edit(path, source, tool)
                assert repeated.action == "continue" and not repeated.context_injection, repeated
                cases.append(f"{tool}:{suffix}:{kind}")

    # One patch touching all languages must preserve every hook's advisory output.
    for suffix in ("py", "ts", "rs"):
        path = root / f"multi.{suffix}"
        path.write_text(("# row\n" if suffix == "py" else "// row\n") * 510)
        await coordinator.hooks.emit("apply-patch:applied", {"written_path": str(path)})
    result = await coordinator.hooks.emit("tool:post", {
        "tool_name": "apply_patch", "tool_call_id": "patch", "result": {"success": True},
    })
    assert result.action == "inject_context", result
    for language in ("python", "ts", "rust"):
        assert f'source="hooks-{language}-check"' in result.context_injection, result
    print(json.dumps({"cases": cases, "multi_language_patch": True, "ruff": bool(shutil.which("ruff"))}))


asyncio.run(main())
'''


def run(command, **kwargs):
    result = subprocess.run(command, text=True, capture_output=True, timeout=180, **kwargs)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.fixture(scope="module")
def tagged_hook_host(tmp_path_factory):
    """Install exactly the behavior's tags, without changing Work's dev lock."""
    root = tmp_path_factory.mktemp("tagged-edit-feedback")
    env = root / "venv"
    run(["uv", "venv", "--python", sys.executable, str(env)])
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    manifest = yaml.safe_load((ROOT / "behaviors/work-edit-feedback.yaml").read_text())
    sources = []
    for include, module in zip(manifest["includes"], ("python", "ts", "rust"), strict=True):
        repo = include["bundle"].split("#", 1)[0]
        sources.append(f"{repo}#subdirectory=modules/hooks-{module}-check")
    run(["uv", "pip", "install", "--python", str(python),
         f"amplifier-core=={version('amplifier-core')}", "ruff", *sources])
    return python


@pytest.mark.asyncio
@pytest.mark.parametrize("with_ruff", [False, True], ids=["stdlib-only", "ruff-on-path"])
async def test_tagged_hooks_on_real_registry(tagged_hook_host, tmp_path, monkeypatch, with_ruff):
    monkeypatch.setenv("AMPLIFIER_HOME", str(tmp_path / "shared"))
    bundle = await load_bundle(str(ROOT / "bundle.md"), strict=True)
    plan = bundle.to_mount_plan()
    plan["hooks"] = [row for row in plan["hooks"] if row["module"] in {
        "hooks-python-check", "hooks-ts-check", "hooks-rust-check",
    }]
    assert len(plan["hooks"]) == 3
    # Checkers need no caller credentials, user settings, or Python site overrides.
    env = {"PATH": str(tagged_hook_host.parent) if with_ruff else "",
           "HOME": str(tmp_path), "AMPLIFIER_HOME": str(tmp_path / "shared")}
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    output = run([str(tagged_hook_host), "-I", "-c", PROBE, json.dumps(plan)], cwd=tmp_path, env=env)
    evidence = json.loads(output)
    assert len(evidence["cases"]) == 22
    assert evidence["multi_language_patch"] is True
    assert evidence["ruff"] is with_ruff