from importlib.resources import files
from pathlib import Path


def _root() -> Path:
    return Path(str(files("sky_tower_data")))


def core_agents_path() -> Path:
    return _root() / "core" / "agents"


def core_skills_path() -> Path:
    return _root() / "core" / "skills"


def core_templates_path() -> Path:
    return _root() / "core" / "templates"


def core_flows_path() -> Path:
    return _root() / "core" / "flows"


def hooks_path() -> Path:
    return Path(str(files("sky_tower_hooks")))


def adapters_path() -> Path:
    return _root() / "adapters"


def adapter_meta_path(host: str) -> Path:
    return adapters_path() / host / "_meta"


def adapter_path(host: str) -> Path:
    return adapters_path() / host


def adapter_install_yaml(host: str) -> Path:
    return adapter_meta_path(host) / "install.yaml"
