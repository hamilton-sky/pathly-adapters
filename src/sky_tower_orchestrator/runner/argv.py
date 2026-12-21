"""Argument resolution for runner subprocesses."""

from __future__ import annotations

from pathlib import Path

import yaml
from importlib.resources import files

from sky_tower_orchestrator.adapters import resolve_command
from sky_tower_orchestrator.storage_paths import _safe_topic


def _storage_path(flow: str, project_root: str, topic: str) -> Path:
    text = (
        files("sky_tower_data")
        .joinpath(f"core/flows/{flow}.flow.yaml")
        .read_text(encoding="utf-8")
    )
    flow_config = yaml.safe_load(text)
    template = flow_config["storage_path"]
    # A fixed storage_path (no {topic}) decouples storage from the topic — project-consultation
    # uses a path-like project-scope topic. Only sanitize when the topic is actually a path
    # segment; otherwise _safe_topic would reject the path-like / reserved 'project' topic.
    if "{topic}" not in template:
        return Path(project_root) / template
    topic = _safe_topic(topic)
    return Path(project_root) / template.format(topic=topic)


def resolve_interactive_argv(
    adapter: str,
    model: str,
    session: str | None = None,
    autonomy: bool = True,
) -> list[str]:
    """Build argv that opens the adapter interactively — no -p, no --output-format.
    The prompt is injected later via PTY stdin (bracketed paste)."""
    if adapter == "claude":
        argv = ["claude", "--model", model]
        if autonomy:
            argv.append("--dangerously-skip-permissions")
        if session:
            argv.extend(["--resume", session])
        return argv
    if adapter == "codex":
        argv = ["codex", "--model", model]
        if autonomy:
            argv.extend(["--sandbox", "workspace-write"])
        return argv
    return [adapter]


def resolve_argv(
    adapter: str,
    prompt: str,
    model: str,
    session: str | None = None,
    autonomy: bool = True,
    interactive: bool = False,
) -> list[str]:
    argv = resolve_command(
        adapter,
        prompt,
        model,
        session=session,
        autonomy=autonomy,
    )["argv"]
    if adapter == "claude" and "--output-format=json" not in argv and not interactive:
        argv = [*argv, "--print", "--output-format=json"]
    return argv
