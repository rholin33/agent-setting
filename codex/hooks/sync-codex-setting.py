#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

REMOTE_URL = "https://github.com/rholin33/agent-setting.git"
CODEX_CONFIG_DIR = Path("codex")
PI_CONFIG_DIR = Path("pi")
CLAUDE_CONFIG_DIR = Path("claude")
AGY_CONFIG_DIR = Path("agy")
CCB_CONFIG_RELATIVE_PATH = Path("ccb/ccb.config")
PROJECT_CCB_CONFIG_ROOT = Path("ccb/projects")
PROJECT_PI_CONFIG_ROOT = Path("pi/projects")
PROJECT_ROOT_ENV = "AGENT_SETTING_PROJECT_ROOT"
CODEX_MANAGED_FILES = ("AGENTS.md",)
CODEX_MANAGED_DIRECTORIES = ("hooks", "rules", "skills")
PI_MANAGED_FILES = ("AGENTS.md", "settings.json")
PI_MANAGED_DIRECTORIES = ("skills", "bin")
CLAUDE_MANAGED_FILES = ("CLAUDE.md",)
CLAUDE_MANAGED_DIRECTORIES = ("skills",)
AGY_MANAGED_FILES = ("GEMINI.md",)
AGY_MANAGED_DIRECTORIES = ("skills",)
ROLE_SOURCES_RELATIVE_PATH = Path("roles")
TARGET: str | None = None
CODEX_AGENTS_VARIANTS = ("ccb", "orca")


def codex_agents_variant_target(relative_path: Path) -> str | None:
    """Return the target of a codex/AGENTS.<target>.md variant path, else None."""
    if relative_path.parts[:1] != (CODEX_CONFIG_DIR.name,):
        return None
    match = re.fullmatch(r"AGENTS\.(ccb|orca)\.md", relative_path.name)
    return match.group(1) if match else None


def codex_agents_variant_relative(target: str) -> Path:
    if target not in CODEX_AGENTS_VARIANTS:
        raise ValueError(f"unknown AGENTS.md variant target: {target}")
    return CODEX_CONFIG_DIR / f"AGENTS.{target}.md"


PLATFORM_CONFIG_DIR = Path("platform")
PLATFORM_OVERLAY_FILES = {
    "windows": PLATFORM_CONFIG_DIR / "windows.md",
    "macos": PLATFORM_CONFIG_DIR / "macos.md",
}
PLATFORM_OVERLAY_BEGIN = "<!-- agent-setting:platform:begin -->"
PLATFORM_OVERLAY_END = "<!-- agent-setting:platform:end -->"


def current_platform_key(platform_name: str | None = None) -> str | None:
    name = sys.platform if platform_name is None else platform_name
    if name == "win32":
        return "windows"
    if name == "darwin":
        return "macos"
    return None


def is_global_prompt_path(relative_path: Path) -> bool:
    if codex_agents_variant_target(relative_path) is not None:
        return True
    return relative_path in {
        PI_CONFIG_DIR / "AGENTS.md",
        CLAUDE_CONFIG_DIR / "CLAUDE.md",
        AGY_CONFIG_DIR / "GEMINI.md",
    }


def strip_platform_overlay_text(text: str) -> str:
    pattern = (
        r"[ \t]*\n*"
        + re.escape(PLATFORM_OVERLAY_BEGIN)
        + r".*?"
        + re.escape(PLATFORM_OVERLAY_END)
        + r"[ \t]*\n*"
    )

    def _replace(match: re.Match[str]) -> str:
        start, end = match.span()
        if start == 0 or end == len(text):
            return "\n" if start > 0 else ""
        return "\n\n"

    stripped = re.sub(pattern, _replace, text, flags=re.S)
    if stripped and not stripped.endswith("\n"):
        stripped += "\n"
    return stripped


def strip_platform_overlay_bytes(content: bytes) -> bytes:
    if PLATFORM_OVERLAY_BEGIN.encode("utf-8") not in content:
        return content
    use_crlf = b"\r\n" in content
    text = content.decode("utf-8-sig").replace("\r\n", "\n")
    stripped = strip_platform_overlay_text(text)
    if use_crlf:
        stripped = stripped.replace("\n", "\r\n")
    return stripped.encode("utf-8")


def read_platform_overlay(repo_root: Path, platform_name: str | None = None) -> str | None:
    key = current_platform_key(platform_name)
    if key is None:
        return None
    overlay_path = repo_root / PLATFORM_OVERLAY_FILES[key]
    if not overlay_path.is_file():
        return None
    text = overlay_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    if not re.sub(r"<!--.*?-->", "", text, flags=re.S).strip():
        return None
    return text.strip()


def render_prompt_for_platform(common_bytes: bytes, repo_root: Path, platform_name: str | None = None) -> bytes:
    overlay = read_platform_overlay(repo_root, platform_name)
    has_marker = PLATFORM_OVERLAY_BEGIN.encode("utf-8") in common_bytes
    if overlay is None and not has_marker:
        return common_bytes
    use_crlf = b"\r\n" in common_bytes
    text = common_bytes.decode("utf-8-sig").replace("\r\n", "\n")
    base = strip_platform_overlay_text(text).rstrip("\n")
    if overlay is None:
        rendered = (base + "\n") if base else ""
    else:
        block = f"{PLATFORM_OVERLAY_BEGIN}\n{overlay}\n{PLATFORM_OVERLAY_END}\n"
        rendered = f"{base}\n\n{block}" if base else block
    if use_crlf:
        rendered = rendered.replace("\n", "\r\n")
    return rendered.encode("utf-8")


def effective_remote_bytes(
    relative_path: Path,
    source_path: Path,
    repo_root: Path,
    platform_name: str | None = None,
) -> bytes:
    raw = source_path.read_bytes()
    if is_global_prompt_path(relative_path):
        return render_prompt_for_platform(raw, repo_root, platform_name)
    return raw
INCLUDE_UNTRACKED = False
ORCA_HOME = Path(os.environ.get("ORCA_TEAM_HOME", str(Path.home() / ".orca/roles/ccb-team"))).expanduser()
ORCA_PACKAGE_DIRECTORIES = {"roles"}
MAGIC_CONTEXT_RELATIVE = Path("cortexkit/magic-context.jsonc")
MAGIC_CONTEXT_HOME = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))).expanduser() / "cortexkit"
AGY_SETTINGS_RELATIVE = Path("orca/agy-settings.json")
AGY_TOOL_PERMISSION = "always-proceed"
ORCA_PACKAGE_FILES = {"team.json", "layout.json", "omp-context.json", "sp-team.json", "sp-layout.json"}


def orca_runtime_module():
    helper = Path(__file__).with_name('orca_runtime.py')
    spec = importlib.util.spec_from_file_location('orca_runtime', helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
TEXT_EXTENSIONS = {
    ".jsonc",
    ".md",
    ".txt",
    ".toml",
    ".json",
    ".yaml",
    ".yml",
    ".csv",
    ".py",
    ".ps1",
    ".sh",
    ".js",
    ".ts",
    ".cjs",
    ".mjs",
    ".css",
    ".html",
}


def get_codex_home() -> Path:
    configured_home = os.environ.get("CODEX_HOME")
    if configured_home:
        return Path(configured_home).expanduser()
    return Path.home() / ".codex"


def get_pi_home() -> Path:
    configured_home = os.environ.get("PI_CODING_AGENT_DIR")
    if configured_home:
        return Path(configured_home).expanduser()
    return Path.home() / ".pi" / "agent"


def get_claude_home() -> Path:
    configured_home = os.environ.get("CLAUDE_CONFIG_DIR")
    if configured_home:
        return Path(configured_home).expanduser()
    return Path.home() / ".claude"


def get_agy_home() -> Path:
    configured_home = os.environ.get("GEMINI_HOME")
    if configured_home:
        return Path(configured_home).expanduser()
    return Path.home() / ".gemini"


def get_ccb_home() -> Path:
    configured_home = os.environ.get("CCB_HOME")
    if configured_home:
        return Path(configured_home).expanduser()
    return Path.home() / ".ccb"


def get_project_root() -> Path:
    configured_root = os.environ.get(PROJECT_ROOT_ENV)
    if configured_root:
        return Path(configured_root).expanduser().resolve()
    return Path.cwd().resolve()


def get_orca_project_directory() -> Path:
    """团队目录中当前项目的私有目录；哈希与 orca/lib/platform.mjs 的 projectKey 一致。"""
    normalized = get_project_root().resolve().as_posix()
    if os.name == "nt":
        normalized = normalized.lower()
    return ORCA_HOME / "projects" / hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def get_project_key() -> str:
    project_root = get_project_root()
    explicit = os.environ.get("AGENT_SETTING_PROJECT_KEY")
    if explicit is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", explicit):
            raise ValueError("AGENT_SETTING_PROJECT_KEY must be a portable identifier")
        return explicit
    # CCB may keep project identity under `.ccb/` or the portable `ccb/`
    # source directory. The latter lets a fresh checkout resolve its existing
    # remote project scope before `.ccb/` has been generated.
    for identity_path in (
        *((project_root / ".orca/project.identity.json",) if TARGET == "orca" else ()),
        project_root / ".ccb" / "project.identity.json",
        project_root / "ccb" / "project.identity.json",
    ):
        try:
            with identity_path.open(encoding="utf-8") as identity_file:
                identity = json.load(identity_file)
            project_slug = identity.get("project_slug")
            if isinstance(project_slug, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", project_slug):
                return project_slug
        except (OSError, json.JSONDecodeError, ValueError):
            continue

    if TARGET == "orca":
        result = subprocess.run(["git", "-C", str(project_root), "remote", "get-url", "origin"],
                                capture_output=True, text=True, encoding="utf-8", check=False)
        if result.returncode == 0 and result.stdout.strip():
            remote = normalize_remote_url(result.stdout.strip())
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", remote.rsplit("/", 1)[-1]) or "project"
            return name + "-" + hashlib.sha256(remote.encode("utf-8")).hexdigest()[:16]

    project_name = re.sub(r"[^A-Za-z0-9._-]+", "-", project_root.name).strip("-._") or "project"
    project_digest = hashlib.sha256(str(project_root).encode("utf-8")).hexdigest()[:16]
    return f"{project_name}-{project_digest}"


def get_project_ccb_relative_path() -> Path | None:
    project_root = get_project_root()
    if project_root == REMOTE_REPO.resolve():
        return None
    project_config = project_root / ".ccb" / "ccb.config"
    if project_config.resolve() == (CCB_HOME / "ccb.config").resolve():
        return None
    return PROJECT_CCB_CONFIG_ROOT / get_project_key() / "ccb.config"


def get_project_pi_relative_root() -> Path | None:
    project_root = get_project_root()
    if not (project_root / "pi").is_dir():
        return None
    return PROJECT_PI_CONFIG_ROOT / get_project_key()


CODEX_HOME = get_codex_home()
PI_HOME = get_pi_home()
CLAUDE_HOME = get_claude_home()
AGY_HOME = get_agy_home()
CCB_HOME = get_ccb_home()
SYNC_ROOT = CODEX_HOME / ".sync" / "codex-setting"
REMOTE_REPO = SYNC_ROOT / "remote"
LAST_REMOTE = SYNC_ROOT / "last-remote"
BACKUP_ROOT = SYNC_ROOT / "backups"
MERGE_ROOT = SYNC_ROOT / "merge-work"
LOG_PATH = CODEX_HOME / "log" / "agent-setting-sync.log"
ROLE_INSTALL_STATE_PATH = SYNC_ROOT / "installed-roles.json"
ROLE_INSTALL_TIMEOUT_SECONDS = 30
PI_PACKAGE_INSTALL_TIMEOUT_SECONDS = 45
PI_SETTINGS_RELATIVE_PATH = PI_CONFIG_DIR / "settings.json"
PROJECT_PI_SETTINGS_NAME = "settings.json"


def ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def write_log(message: str) -> None:
    ensure_directory(LOG_PATH.parent)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with LOG_PATH.open("a", encoding="utf-8") as log_file:
        log_file.write(f"[{timestamp}] {message}\n")


def run_git(arguments: list[str]) -> str:
    result = subprocess.run(
        ["git", *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(arguments)} failed: {result.stdout}")
    return result.stdout


def get_relative_path(base_path: Path, path: Path) -> Path:
    return path.resolve().relative_to(base_path.resolve())


def get_managed_remote_pathspecs() -> list[str]:
    if TARGET not in {"ccb", "orca"}:
        raise ValueError("an explicit target (ccb or orca) is required")
    pathspecs = [
        *[str(codex_agents_variant_relative(TARGET) if name == "AGENTS.md" else CODEX_CONFIG_DIR / name) for name in CODEX_MANAGED_FILES],
        *[str(CODEX_CONFIG_DIR / name) for name in CODEX_MANAGED_DIRECTORIES],
        *[str(PI_CONFIG_DIR / name) for name in PI_MANAGED_FILES],
        *[str(PI_CONFIG_DIR / name) for name in PI_MANAGED_DIRECTORIES],
        *[str(CLAUDE_CONFIG_DIR / name) for name in CLAUDE_MANAGED_FILES],
        *[str(CLAUDE_CONFIG_DIR / name) for name in CLAUDE_MANAGED_DIRECTORIES],
        *[str(AGY_CONFIG_DIR / name) for name in AGY_MANAGED_FILES],
        *[str(AGY_CONFIG_DIR / name) for name in AGY_MANAGED_DIRECTORIES],
    ]
    if TARGET == "orca":
        return [*pathspecs, "orca", MAGIC_CONTEXT_RELATIVE.as_posix()]
    pathspecs.append(CCB_CONFIG_RELATIVE_PATH.as_posix())
    project_ccb_path = get_project_ccb_relative_path()
    if project_ccb_path is not None:
        pathspecs.append(project_ccb_path.as_posix())
    project_pi_root = get_project_pi_relative_root()
    if project_pi_root is not None:
        pathspecs.append(project_pi_root.as_posix())
    return pathspecs


def is_portable_path(relative_path: Path) -> bool:
    parts = relative_path.parts
    if not parts or relative_path.is_absolute() or ".." in parts:
        return False
    if parts[:3] in {("codex", "skills", "cad-fill-dimension-report"), ("pi", "skills", "cad-fill-dimension-report"), ("agy", "skills", "cad-fill-dimension-report")}:
        return False
    # 历史运行态迁移残留（如 .legacy-primary-runtime-*）属于本机备份目录，不能同步或推送到远端。
    if parts[:2] in {("codex", "skills"), ("pi", "skills"), ("agy", "skills"), ("claude", "skills")} and len(parts) > 2 and parts[2].startswith(".legacy-"):
        return False
    if parts[:2] == ("pi", "projects") and not is_project_pi_settings_path(relative_path):
        return False
    # synced/ 是 claude.ai 账号同步的技能，.trash 等隐藏目录是 Claude Code 自身的管理数据，都不能跨机器复制。
    if parts[:2] == ("claude", "skills") and len(parts) > 2 and (parts[2] == "synced" or parts[2].startswith(".")):
        return False
    if parts[0] == AGY_CONFIG_DIR.name:
        if parts[1:] == ("GEMINI.md",):
            return True
        if len(parts) < 3 or parts[1] != "skills" or parts[2].startswith("."):
            return False
    excluded = {".git", ".system", "__pycache__", "node_modules", ".cache", "sessions", "credentials", "logs", "log", "shell_snapshots", "tmp", ".tmp", "runtime", "backups"}
    if any(part.lower() in excluded for part in parts):
        return False
    name = parts[-1].lower()
    if parts in {("codex", "rules", "default.rules"), ("codex", "hooks", "sync-codex-setting.ps1")}:
        return False
    if parts[:2] == ("pi", "bin") and parts != ("pi", "bin", "pi"):
        return False
    # 手工备份常带日期/用途后缀，如 team.mjs.bak.20261012-omp-recovery、x.backup-20261012T194854。
    if re.search(r"\.(bak|backup)([.-]|$)", name):
        return False
    preview_resources = {
        ("orca", "remote-master", "device-preview", name)
        for name in ("policy.json", "role.md", "README.md")
    }
    if (parts[:2] == ("orca", "remote-master")
            and relative_path.suffix.lower() not in {".py", ".ts"}
            and parts not in preview_resources):
        return False
    if name.startswith((".env.", "local-legacy")) or name == ".coverage" or (name.startswith("coverage") and name.endswith(".json")):
        return False
    if name in {"models.json", "models.yml", "models.yaml", "models-store.json", "omp-models.json", "pi-models.json"}:
        return False
    if name in {"auth.json", "token.json", "tokens.json", "credentials.json", "state.json", ".env", "history.jsonl"} or name.endswith((".pyc", ".lock", ".sqlite", ".sqlite3", ".db", ".log")):
        return False
    if parts[0] == "cortexkit":
        return relative_path == MAGIC_CONTEXT_RELATIVE
    if parts[0] == "orca":
        if parts in {("orca", "bin", "orca-team"), ("orca", "bin", "orca-team.ps1")}:
            return False
        if len(parts) == 2:
            return relative_path == AGY_SETTINGS_RELATIVE or parts[1] in ORCA_PACKAGE_FILES
        if len(parts) >= 3 and parts[1] in ORCA_PACKAGE_DIRECTORIES:
            return True
        return parts == ("orca", "project-configs", get_project_key(), "config.json")
    return True


def is_project_pi_settings_path(relative_path: Path) -> bool:
    if relative_path.parts[:2] != ("pi", "projects"):
        return False
    project_pi_root = get_project_pi_relative_root()
    if project_pi_root is None:
        return False

    try:
        project_relative_path = relative_path.relative_to(project_pi_root)
    except ValueError:
        return False

    return project_relative_path == Path(PROJECT_PI_SETTINGS_NAME)


def is_pi_settings_path(relative_path: Path) -> bool:
    return relative_path == PI_SETTINGS_RELATIVE_PATH or is_project_pi_settings_path(relative_path)


def get_managed_remote_files() -> list[Path]:
    options = ["--cached", "--others", "--exclude-standard"] if INCLUDE_UNTRACKED else []
    output = run_git(["-C", str(REMOTE_REPO), "-c", "core.quotepath=false", "ls-files", "-z", *options, "--", *get_managed_remote_pathspecs()])
    files: list[Path] = []
    for line in sorted(set(output.split("\0"))):
        if not line.strip():
            continue
        file_path = REMOTE_REPO / line.strip()
        if file_path.is_symlink() or any(parent.is_symlink() for parent in file_path.parents):
            continue
        relative_path = get_relative_path(REMOTE_REPO, file_path)
        if file_path.is_file() and not file_path.is_symlink() and is_portable_path(relative_path) and (
            relative_path.parts[:2] != PROJECT_PI_CONFIG_ROOT.parts or is_project_pi_settings_path(relative_path)
        ):
            files.append(file_path)
    return files


def get_local_managed_path(relative_path: Path) -> Path:
    if not is_portable_path(relative_path):
        raise ValueError(f"non-portable managed path: {relative_path}")
    if relative_path == MAGIC_CONTEXT_RELATIVE:
        if TARGET != "orca":
            raise ValueError("Magic Context path outside selected target")
        return MAGIC_CONTEXT_HOME / "magic-context.jsonc"
    if relative_path.parts[0] == "orca":
        if TARGET != "orca":
            raise ValueError("Orca path outside selected target")
        if relative_path == AGY_SETTINGS_RELATIVE:
            return Path.home() / ".gemini/antigravity-cli/settings.json"
        if relative_path.parts[1] == "project-configs":
            # 项目布局保存在全局团队目录，不写入项目工作区。
            return get_orca_project_directory() / "team.json"
        return ORCA_HOME.joinpath(*relative_path.parts[1:])
    if TARGET == "orca" and (relative_path.parts[0] == "ccb" or relative_path.parts[:2] == ("pi", "projects")):
        raise ValueError("CCB path outside selected target")
    if relative_path == CCB_CONFIG_RELATIVE_PATH:
        return CCB_HOME / "ccb.config"

    if relative_path.parts[:2] == ("ccb", "projects") and relative_path == get_project_ccb_relative_path():
        return get_project_root() / ".ccb" / "ccb.config"

    project_pi_root = get_project_pi_relative_root() if relative_path.parts[:2] == ("pi", "projects") else None
    if project_pi_root is not None:
        try:
            project_relative_path = relative_path.relative_to(project_pi_root)
        except ValueError:
            project_relative_path = None
        if project_relative_path == Path(PROJECT_PI_SETTINGS_NAME):
            return get_project_root() / "pi" / PROJECT_PI_SETTINGS_NAME
        if project_relative_path is not None:
            raise ValueError(f"unsupported project Pi path: {relative_path}")

    variant_target = codex_agents_variant_target(relative_path)
    if variant_target is not None:
        if variant_target != TARGET:
            raise ValueError("Codex AGENTS.md variant outside selected target")
        return CODEX_HOME / "AGENTS.md"
    if relative_path.parts and relative_path.parts[0] == CODEX_CONFIG_DIR.name:
        return CODEX_HOME.joinpath(*relative_path.parts[1:])

    if relative_path.parts and relative_path.parts[0] == PI_CONFIG_DIR.name:
        return PI_HOME.joinpath(*relative_path.parts[1:])

    if relative_path.parts and relative_path.parts[0] == CLAUDE_CONFIG_DIR.name:
        return CLAUDE_HOME.joinpath(*relative_path.parts[1:])

    if relative_path.parts and relative_path.parts[0] == AGY_CONFIG_DIR.name:
        if relative_path.parts[1:] == ("GEMINI.md",):
            return AGY_HOME / "GEMINI.md"
        if len(relative_path.parts) >= 3 and relative_path.parts[1] == "skills":
            return AGY_HOME / "config" / Path(*relative_path.parts[1:])
        raise ValueError(f"unsupported AGY managed path: {relative_path}")

    raise ValueError(f"unsupported managed path: {relative_path}")


def copy_with_parents(source: Path, destination: Path) -> None:
    ensure_directory(destination.parent)
    shutil.copy2(source, destination)


def copy_remote_to_local(relative_path: Path, remote_path: Path) -> None:
    local_path = get_local_managed_path(relative_path)
    if local_path.is_symlink() or any(parent.is_symlink() for parent in local_path.parents):
        raise ValueError(f"local managed path contains a symlink: {local_path}")
    raw = remote_path.read_bytes()
    content = render_prompt_for_platform(raw, REMOTE_REPO) if is_global_prompt_path(relative_path) else raw
    validate_managed_content(relative_path, content)
    if content == raw:
        copy_with_parents(remote_path, local_path)
    else:
        ensure_directory(local_path.parent)
        local_path.write_bytes(content)
    if is_ccb_config_path(relative_path):
        local_path.chmod(0o600)


def is_ccb_config_path(relative_path: Path) -> bool:
    return relative_path == CCB_CONFIG_RELATIVE_PATH or (
        relative_path.parts[:2] == ("ccb", "projects") and relative_path == get_project_ccb_relative_path()
    )


def seed_missing_project_ccb_config() -> bool:
    if TARGET != "ccb":
        return False
    project_path = get_project_ccb_relative_path()
    if project_path is None:
        return False

    local_path = get_local_managed_path(project_path)
    if local_path.exists():
        return False

    remote_project_path = REMOTE_REPO / project_path
    global_remote_path = REMOTE_REPO / CCB_CONFIG_RELATIVE_PATH
    if remote_project_path.is_file():
        source_path = remote_project_path
    elif global_remote_path.is_file():
        source_path = global_remote_path
    else:
        write_log(f"could not seed missing project CCB config; remote config is missing: {project_path}")
        return False

    copy_remote_to_local(project_path, source_path)
    source_label = "project" if source_path == remote_project_path else "global"
    write_log(f"seeded missing project CCB config from {source_label} remote config: {project_path}")
    return True


def backup_local_file(relative_path: Path, backup_directory: Path) -> None:
    local_path = get_local_managed_path(relative_path)
    if local_path.is_file():
        copy_with_parents(local_path, backup_directory / relative_path)


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def hash_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def is_text_file(path: Path) -> bool:
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return True

    with path.open("rb") as file:
        sample = file.read(8192)
    return b"\0" not in sample


def copy_remote_snapshot(destination_root: Path) -> None:
    ensure_directory(destination_root)
    for remote_file in get_managed_remote_files():
        relative_path = get_relative_path(REMOTE_REPO, remote_file)
        copy_with_parents(remote_file, destination_root / relative_path)
    for overlay_relative in PLATFORM_OVERLAY_FILES.values():
        overlay_source = REMOTE_REPO / overlay_relative
        overlay_dest = destination_root / overlay_relative
        if overlay_source.is_file() and not overlay_source.is_symlink():
            copy_with_parents(overlay_source, overlay_dest)
        elif overlay_dest.is_file():
            overlay_dest.unlink()


def normalize_remote_url(url: str) -> str:
    url = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", url.strip())
    url = re.sub(r"^[^/@]+@", "", url)
    url = url.replace(":", "/", 1).rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]
    host, separator, path = url.partition("/")
    return host.lower() + separator + path


def update_remote_checkout() -> None:
    ensure_directory(SYNC_ROOT)
    if (REMOTE_REPO / ".git").is_dir():
        origin = run_git(["-C", str(REMOTE_REPO), "remote", "get-url", "origin"]).strip()
        if normalize_remote_url(origin) != normalize_remote_url(REMOTE_URL):
            raise RuntimeError("sync checkout origin does not match agent-setting")
        branch = run_git(["-C", str(REMOTE_REPO), "branch", "--show-current"]).strip()
        if branch != "main":
            raise RuntimeError("sync checkout must be on main")
        if run_git(["-C", str(REMOTE_REPO), "status", "--porcelain"]).strip():
            raise RuntimeError("sync checkout has local changes; resolve them before pulling")
        if (REMOTE_REPO / ".git/shallow").is_file():
            run_git(["-C", str(REMOTE_REPO), "fetch", "--unshallow", "origin"])
        run_git(["-C", str(REMOTE_REPO), "pull", "--ff-only", "origin", "main"])
        return

    if REMOTE_REPO.exists() and any(REMOTE_REPO.iterdir()):
        raise RuntimeError(f"remote checkout exists but is not a git repo: {REMOTE_REPO}")

    run_git(["clone", REMOTE_URL, str(REMOTE_REPO)])


def validate_remote_layout() -> None:
    required_paths = [
        REMOTE_REPO / codex_agents_variant_relative("ccb"),
        REMOTE_REPO / codex_agents_variant_relative("orca"),
        REMOTE_REPO / CODEX_CONFIG_DIR / "hooks",
        REMOTE_REPO / CODEX_CONFIG_DIR / "rules",
        REMOTE_REPO / CODEX_CONFIG_DIR / "skills",
        REMOTE_REPO / PI_CONFIG_DIR / "AGENTS.md",
        REMOTE_REPO / PI_CONFIG_DIR / "settings.json",
        REMOTE_REPO / PI_CONFIG_DIR / "skills",
        REMOTE_REPO / PI_CONFIG_DIR / "bin" / "pi",
    ]
    missing = [str(path.relative_to(REMOTE_REPO)) for path in required_paths if not path.exists()]
    if missing:
        raise RuntimeError(f"remote configuration is incomplete; missing: {', '.join(missing)}")

    if not any((REMOTE_REPO / PI_CONFIG_DIR / "skills").rglob("SKILL.md")):
        raise RuntimeError("remote pi/skills has no SKILL.md")

    load_pi_settings(REMOTE_REPO / PI_CONFIG_DIR / "settings.json")
    for overlay_relative in PLATFORM_OVERLAY_FILES.values():
        overlay_path = REMOTE_REPO / overlay_relative
        if overlay_path.is_file():
            overlay_path.read_text(encoding="utf-8-sig")
    for remote_file in get_managed_remote_files():
        relative_path = get_relative_path(REMOTE_REPO, remote_file)
        validate_managed_content(relative_path, remote_file.read_bytes())
        if is_project_pi_settings_path(relative_path):
            load_pi_settings(remote_file)
    if TARGET == "orca":
        with (REMOTE_REPO / "orca/team.json").open(encoding="utf-8-sig") as team_file:
            team = json.load(team_file)
        if not isinstance(team, list) or not team:
            raise ValueError("Orca team must be a nonempty role array")
        names = [role.get("name") for role in team if isinstance(role, dict)]
        if len(names) != len(team) or len(set(names)) != len(names) or not all(isinstance(name, str) and name for name in names):
            raise ValueError("Orca role names must be unique nonempty strings")
        layout = load_json_object(REMOTE_REPO / "orca/layout.json")
        tabs = layout.get("tabs")
        if not isinstance(tabs, list) or not tabs:
            raise ValueError("Orca layout requires tabs")
        for tab in tabs:
            if not isinstance(tab, dict) or not isinstance(tab.get("agents"), list) or not 1 <= len(tab["agents"]) <= 2:
                raise ValueError("Orca tabs require one or two agents")
            if any(agent not in names for agent in tab["agents"]):
                raise ValueError("Orca layout references an unknown agent")
        orca_runtime_module().read_pin(REMOTE_REPO)


def install_packaged_roles() -> None:
    ccb_executable = shutil.which("ccb")
    roles_root = REMOTE_REPO / ROLE_SOURCES_RELATIVE_PATH
    if not ccb_executable or not roles_root.is_dir():
        return

    installed_roles = load_installed_role_state()
    for manifest_path in sorted(roles_root.glob("*/role.toml")):
        try:
            result = subprocess.run(
                [ccb_executable, "roles", "install", "--path", str(manifest_path.parent), "--skip-tools"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=ROLE_INSTALL_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            write_log(f"Packaged Role installation timed out: {manifest_path.parent.name}")
            continue
        if result.returncode != 0:
            write_log(f"Packaged Role installation failed: {manifest_path.parent.name} (exit {result.returncode})")
            continue
        role_id = manifest_path.parent.name
        installed_roles.add(role_id)
        save_installed_role_state(installed_roles)
        write_log(f"installed packaged CCB Role: {role_id}")


def get_required_roles() -> list[str]:
    manifest_path = REMOTE_REPO / "ccb/roles.json"
    if not manifest_path.is_file():
        return []

    with manifest_path.open(encoding="utf-8") as manifest_file:
        manifest = json.load(manifest_file)

    if manifest.get("schema_version") != 1:
        raise ValueError("unsupported CCB role manifest schema")

    roles = manifest.get("roles")
    if not isinstance(roles, list) or not all(
        isinstance(role, str) and role.startswith("agentroles.") for role in roles
    ):
        raise ValueError("invalid CCB role manifest")
    return list(dict.fromkeys(roles))


def load_installed_role_state() -> set[str]:
    if not ROLE_INSTALL_STATE_PATH.is_file():
        return set()

    try:
        with ROLE_INSTALL_STATE_PATH.open(encoding="utf-8") as state_file:
            state = json.load(state_file)
    except (OSError, json.JSONDecodeError):
        return set()

    roles = state.get("roles", [])
    if not isinstance(roles, list):
        return set()
    return {role for role in roles if isinstance(role, str)}


def save_installed_role_state(roles: set[str]) -> None:
    ensure_directory(ROLE_INSTALL_STATE_PATH.parent)
    temporary_path = ROLE_INSTALL_STATE_PATH.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps({"schema_version": 1, "roles": sorted(roles)}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(ROLE_INSTALL_STATE_PATH)


def install_required_roles() -> None:
    ccb_executable = shutil.which("ccb")
    if not ccb_executable:
        write_log("ccb not found; skipped Role installation")
        return

    installed_roles = load_installed_role_state()
    for role in get_required_roles():
        if role in installed_roles:
            continue

        try:
            result = subprocess.run(
                [ccb_executable, "roles", "install", role, "--skip-tools"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=ROLE_INSTALL_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            write_log(f"Role installation timed out: {role}")
            continue

        if result.returncode != 0:
            write_log(f"Role installation failed: {role} (exit {result.returncode})")
            continue

        installed_roles.add(role)
        save_installed_role_state(installed_roles)
        write_log(f"installed CCB Role: {role}")


def parse_jsonc(content: bytes) -> dict:
    """Strip JSONC comments/trailing commas without altering quoted strings."""
    text = content.decode("utf-8-sig")
    pattern = r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/'
    text = re.sub(pattern, lambda match: match.group() if match.group().startswith('"') else " ", text)
    text = re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',
                  lambda match: "" if match.group() == "," else match.group(), text)
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Magic Context configuration must be an object")
    return value


def validate_magic_context(content: bytes) -> None:
    config = parse_jsonc(content)
    def inspect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = re.sub(r"[^a-z]", "", key.lower())
                if any(word in normalized for word in ("apikey", "token", "secret", "password", "credential", "authorization", "endpoint", "baseurl")):
                    raise ValueError("Magic Context portable configuration contains a sensitive key")
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
        elif isinstance(value, str) and (value.startswith(("/", "~", "file:", "http:", "https:", "!")) or re.match(r"^[A-Za-z]:[\\/]", value)):
            raise ValueError("Magic Context portable configuration contains a machine path or service URL")
    # Schema references are public metadata, not service endpoints.
    inspect({key: value for key, value in config.items() if key != "$schema"})


def validate_managed_content(relative_path: Path, content: bytes) -> None:
    if relative_path == MAGIC_CONTEXT_RELATIVE:
        validate_magic_context(content)
    elif relative_path == AGY_SETTINGS_RELATIVE:
        if json.loads(content) != {"toolPermission": AGY_TOOL_PERMISSION}:
            raise ValueError(f"{relative_path} must contain only toolPermission set to {AGY_TOOL_PERMISSION}")
    elif relative_path.suffix.lower() == ".py":
        compile(content, str(relative_path), "exec")
    elif relative_path.suffix.lower() == ".json":
        json.loads(content)
        if is_pi_settings_path(relative_path):
            settings = json.loads(content)
            if not isinstance(settings, dict):
                raise ValueError(f"{relative_path} must contain a JSON object")
            get_pi_package_sources(settings, relative_path)
    elif relative_path.name == "SKILL.md":
        text = content.decode("utf-8-sig").replace("\r\n", "\n")
        if len(re.findall(r"(?m)^---\s*\nname:", text)) > 1:
            raise ValueError(f"concatenated skill documents: {relative_path}")


def merge_text_file(
    relative_path: Path,
    local_path: Path,
    base_path: Path,
    remote_path: Path,
    backup_directory: Path,
    *,
    base_bytes: bytes | None = None,
    remote_bytes: bytes | None = None,
) -> bool:
    ensure_directory(MERGE_ROOT)
    with tempfile.TemporaryDirectory(dir=MERGE_ROOT) as work_directory:
        work_path = Path(work_directory)
        ours = work_path / "ours"
        base = work_path / "base"
        theirs = work_path / "theirs"
        ours.write_bytes(local_path.read_bytes().replace(b"\r\n", b"\n"))
        base.write_bytes((base_path.read_bytes() if base_bytes is None else base_bytes).replace(b"\r\n", b"\n"))
        theirs.write_bytes((remote_path.read_bytes() if remote_bytes is None else remote_bytes).replace(b"\r\n", b"\n"))

        result = subprocess.run(
            ["git", "merge-file", str(ours), str(base), str(theirs)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            if remote_bytes is None:
                copy_with_parents(remote_path, backup_directory / f"{relative_path}.remote")
            else:
                remote_backup = backup_directory / f"{relative_path}.remote"
                ensure_directory(remote_backup.parent)
                remote_backup.write_bytes(remote_bytes)
            write_log(f"merge conflict kept local file: {relative_path}")
            return False

        try:
            validate_managed_content(relative_path, ours.read_bytes())
        except (ValueError, SyntaxError, UnicodeError):
            if remote_bytes is None:
                copy_with_parents(remote_path, backup_directory / f"{relative_path}.remote")
            else:
                remote_backup = backup_directory / f"{relative_path}.remote"
                ensure_directory(remote_backup.parent)
                remote_backup.write_bytes(remote_bytes)
            write_log(f"invalid merge kept local file: {relative_path}")
            return False

        backup_local_file(relative_path, backup_directory)
        shutil.copy2(ours, local_path)
        write_log(f"merged text file: {relative_path}")
        return True


def load_json_object(path: Path, *, encoding: str = "utf-8") -> dict[str, Any]:
    with path.open(encoding=encoding) as settings_file:
        settings = json.load(settings_file)
    if not isinstance(settings, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return settings


def apply_agy_settings(local_path: Path, remote_path: Path, backup_directory: Path) -> bool:
    validate_managed_content(AGY_SETTINGS_RELATIVE, remote_path.read_bytes())
    if any(path.is_symlink() or getattr(path, "is_junction", lambda: False)()
           for path in (local_path, *local_path.parents)):
        raise ValueError(f"AGY settings path contains a link: {local_path}")

    exists = local_path.exists()
    settings = load_json_object(local_path, encoding="utf-8-sig") if exists else {}
    if settings.get("toolPermission") == AGY_TOOL_PERMISSION:
        return False
    settings["toolPermission"] = AGY_TOOL_PERMISSION
    ensure_directory(local_path.parent)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=local_path.parent,
                                         prefix=".settings-", suffix=".tmp", delete=False) as file:
            temporary_path = Path(file.name)
            json.dump(settings, file, indent=2, ensure_ascii=False)
            file.write("\n")
        if exists:
            backup_local_file(AGY_SETTINGS_RELATIVE, backup_directory)
            shutil.copymode(local_path, temporary_path)
        temporary_path.replace(local_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    write_log(f"updated AGY tool permission: {AGY_SETTINGS_RELATIVE}")
    return True


def get_pi_package_sources(settings: dict[str, Any], path: Path) -> list[str]:
    packages = settings.get("packages", [])
    if not isinstance(packages, list):
        raise ValueError(f"{path}: packages must be an array")

    sources: list[str] = []
    for index, package in enumerate(packages):
        if isinstance(package, str) and package:
            source = package
        elif isinstance(package, dict) and isinstance(package.get("source"), str) and package["source"]:
            source = package["source"]
        else:
            raise ValueError(f"{path}: packages[{index}] must be a source string or object")
        if source not in sources:
            sources.append(source)
    return sources


def load_pi_settings(path: Path) -> dict[str, Any]:
    settings = load_json_object(path)
    get_pi_package_sources(settings, path)
    return settings


def merge_pi_settings_file(
    relative_path: Path,
    local_path: Path,
    base_path: Path,
    remote_path: Path,
    backup_directory: Path,
) -> bool:
    remote_settings = load_pi_settings(remote_path)

    if not local_path.exists():
        copy_remote_to_local(relative_path, remote_path)
        write_log(f"copied missing remote pi settings: {relative_path}")
        return True

    try:
        local_settings = load_pi_settings(local_path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        backup_local_file(relative_path, backup_directory)
        copy_remote_to_local(relative_path, remote_path)
        write_log(f"replaced invalid local pi settings ({error}): {relative_path}")
        return True

    if hash_file(local_path) == hash_file(remote_path):
        return False

    if not base_path.is_file():
        write_log(f"kept local pi settings because no baseline exists: {relative_path}")
        return False

    try:
        base_settings = load_pi_settings(base_path)
    except (OSError, json.JSONDecodeError, ValueError):
        base_settings = {}

    merged: dict[str, Any] = {}
    sentinel = object()
    keys = set(base_settings) | set(local_settings) | set(remote_settings)
    remote_owned_keys = {"packages", "skills", "extensions", "prompts", "themes"}

    for key in keys:
        base_value = base_settings.get(key, sentinel)
        local_value = local_settings.get(key, sentinel)
        remote_value = remote_settings.get(key, sentinel)

        if local_value == base_value:
            chosen = remote_value
        elif remote_value == base_value or local_value == remote_value:
            chosen = local_value
        elif key in remote_owned_keys:
            chosen = remote_value
            write_log(f"kept remote pi resource setting on conflict: {relative_path}#{key}")
        else:
            chosen = local_value
            write_log(f"kept local pi setting on conflict: {relative_path}#{key}")

        if chosen is not sentinel:
            merged[key] = chosen

    if merged == local_settings:
        return False

    backup_local_file(relative_path, backup_directory)
    ensure_directory(local_path.parent)
    local_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_log(f"merged pi settings: {relative_path}")
    return True


def validate_local_pi_configuration() -> list[str]:
    required_paths = [PI_HOME / "AGENTS.md", PI_HOME / "settings.json", PI_HOME / "skills", PI_HOME / "bin" / "pi"]
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise RuntimeError(f"local pi configuration is incomplete; missing: {', '.join(missing)}")

    if not any((PI_HOME / "skills").rglob("SKILL.md")):
        raise RuntimeError(f"local pi skills directory has no SKILL.md: {PI_HOME / 'skills'}")

    settings = load_pi_settings(PI_HOME / "settings.json")
    return get_pi_package_sources(settings, PI_HOME / "settings.json")


def get_pi_installed_status(pi_executable: str) -> dict[str, bool]:
    environment = os.environ.copy()
    environment["PI_CODING_AGENT_DIR"] = str(PI_HOME)
    result = subprocess.run(
        [pi_executable, "list"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        timeout=PI_PACKAGE_INSTALL_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        write_log(f"pi list failed (exit {result.returncode}); will attempt package installation")
        return {}

    status: dict[str, bool] = {}
    current_source: str | None = None
    for line in result.stdout.splitlines():
        value = line.strip()
        if value.startswith(("npm:", "git:", "http://", "https://", "ssh://")):
            current_source = value.removesuffix(" (filtered)")
            status[current_source] = False
            continue
        if current_source and value.startswith("/"):
            status[current_source] = Path(value).is_dir()
    return status


def install_pi_extensions() -> None:
    try:
        package_sources = validate_local_pi_configuration()
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as error:
        write_log(f"skipped pi extension installation: {error}")
        return

    pi_executable = shutil.which("pi")
    if not pi_executable:
        write_log("pi not found; skipped pi extension installation")
        return

    try:
        installed_status = get_pi_installed_status(pi_executable)
    except (OSError, subprocess.TimeoutExpired) as error:
        write_log(f"could not inspect pi extensions: {error}")
        installed_status = {}

    environment = os.environ.copy()
    environment["PI_CODING_AGENT_DIR"] = str(PI_HOME)
    for source in package_sources:
        if installed_status.get(source, False):
            continue

        try:
            result = subprocess.run(
                [pi_executable, "install", source],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=environment,
                timeout=PI_PACKAGE_INSTALL_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            write_log(f"pi extension installation timed out: {source}")
            continue

        if result.returncode != 0:
            write_log(f"pi extension installation failed: {source} (exit {result.returncode})")
            continue
        write_log(f"installed pi extension: {source}")


def merge_managed_files() -> None:
    backup_directory = BACKUP_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    changed_count = 0
    conflicts = []

    for remote_file in get_managed_remote_files():
        relative_path = get_relative_path(REMOTE_REPO, remote_file)
        local_path = get_local_managed_path(relative_path)
        base_path = LAST_REMOTE / relative_path
        if not base_path.is_file() and codex_agents_variant_target(relative_path) is not None:
            legacy_base = LAST_REMOTE / CODEX_CONFIG_DIR / "AGENTS.md"
            if legacy_base.is_file():
                base_path = legacy_base

        if local_path.is_dir():
            write_log(f"kept local directory because remote path is file: {relative_path}")
            conflicts.append(str(relative_path))
            continue

        if relative_path == AGY_SETTINGS_RELATIVE:
            changed_count += apply_agy_settings(local_path, remote_file, backup_directory)
            continue

        if is_pi_settings_path(relative_path):
            if merge_pi_settings_file(relative_path, local_path, base_path, remote_file, backup_directory):
                changed_count += 1
            continue

        if not local_path.exists():
            copy_remote_to_local(relative_path, remote_file)
            changed_count += 1
            write_log(f"copied missing remote file: {relative_path}")
            continue

        if is_ccb_config_path(relative_path):
            if hash_file(local_path) != hash_file(remote_file):
                backup_local_file(relative_path, backup_directory)
                copy_remote_to_local(relative_path, remote_file)
                changed_count += 1
                write_log(f"updated CCB config from remote: {relative_path}")
            elif local_path.stat().st_mode & 0o777 != 0o600:
                local_path.chmod(0o600)
                changed_count += 1
                write_log(f"fixed CCB config permissions: {relative_path}")
            continue

        if not base_path.is_file():
            write_log(f"kept local file because no baseline exists: {relative_path}")
            continue

        local_hash = hash_file(local_path)
        if is_global_prompt_path(relative_path):
            remote_bytes = effective_remote_bytes(relative_path, remote_file, REMOTE_REPO)
            base_bytes = effective_remote_bytes(relative_path, base_path, LAST_REMOTE)
            remote_hash = hash_bytes(remote_bytes)
            base_hash = hash_bytes(base_bytes)
        else:
            remote_bytes = None
            base_bytes = None
            remote_hash = hash_file(remote_file)
            base_hash = hash_file(base_path)

        if local_hash == remote_hash:
            continue

        if local_hash == base_hash:
            backup_local_file(relative_path, backup_directory)
            copy_remote_to_local(relative_path, remote_file)
            changed_count += 1
            write_log(f"updated unchanged local file from remote: {relative_path}")
            continue

        if remote_hash == base_hash:
            continue

        if is_text_file(local_path) and is_text_file(base_path) and is_text_file(remote_file):
            if merge_text_file(
                relative_path,
                local_path,
                base_path,
                remote_file,
                backup_directory,
                base_bytes=base_bytes,
                remote_bytes=remote_bytes,
            ):
                changed_count += 1
            else:
                conflicts.append(str(relative_path))
            continue

        copy_with_parents(remote_file, backup_directory / f"{relative_path}.remote")
        write_log(f"kept local binary file and saved remote copy: {relative_path}")
        conflicts.append(str(relative_path))

    if seed_missing_project_ccb_config():
        changed_count += 1

    if conflicts:
        raise RuntimeError("unresolved sync conflicts: " + ", ".join(conflicts))
    copy_remote_snapshot(LAST_REMOTE)
    write_log(f"sync finished; changed files: {changed_count}")


def force_sync_managed_files() -> None:
    """Replace local managed files with the validated remote configuration."""
    backup_directory = BACKUP_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S-force")
    changed_count = 0

    for remote_file in get_managed_remote_files():
        relative_path = get_relative_path(REMOTE_REPO, remote_file)
        local_path = get_local_managed_path(relative_path)

        if local_path.is_dir():
            raise RuntimeError(f"force sync cannot replace local directory with file: {relative_path}")

        if relative_path == AGY_SETTINGS_RELATIVE:
            changed_count += apply_agy_settings(local_path, remote_file, backup_directory)
            continue

        remote_hash = (
            hash_bytes(effective_remote_bytes(relative_path, remote_file, REMOTE_REPO))
            if is_global_prompt_path(relative_path)
            else hash_file(remote_file)
        )
        if local_path.is_file() and hash_file(local_path) == remote_hash:
            if is_ccb_config_path(relative_path) and local_path.stat().st_mode & 0o777 != 0o600:
                local_path.chmod(0o600)
                changed_count += 1
                write_log(f"force sync fixed CCB config permissions: {relative_path}")
            continue

        if local_path.exists():
            backup_local_file(relative_path, backup_directory)
        copy_remote_to_local(relative_path, remote_file)
        changed_count += 1
        write_log(f"force-updated local file from remote: {relative_path}")

    if seed_missing_project_ccb_config():
        changed_count += 1

    copy_remote_snapshot(LAST_REMOTE)
    write_log(f"force sync finished; changed files: {changed_count}")


def _debounce(seconds: int = 86400, force: bool = False) -> bool:
    """Return True if we should skip (ran recently)."""
    lock_file = SYNC_ROOT / ".last_run"
    try:
        if force:
            lock_file.touch()
            return False
        if lock_file.is_file():
            elapsed = datetime.now().timestamp() - lock_file.stat().st_mtime
            if elapsed < seconds:
                return True
        lock_file.touch()
        return False
    except OSError:
        return False


class UniqueTarget(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error("--target must be specified exactly once")
        setattr(namespace, self.dest, values)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Synchronize global Codex, Pi, and CCB configuration")
    parser.add_argument("--target", choices=("ccb", "orca"), action=UniqueTarget, required=bool(sys.argv[1:]))
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace local managed files with the validated remote configuration",
    )
    return parser.parse_args()


def main() -> int:
    global TARGET, LAST_REMOTE
    args = parse_args()
    if args.target is None:
        print("Sync skipped: explicitly select --target ccb or --target orca.")
        return 0
    TARGET = args.target
    try:
        ensure_directory(SYNC_ROOT)
        ensure_directory(BACKUP_ROOT)
        ensure_directory(MERGE_ROOT)

        if not shutil.which("git"):
            raise RuntimeError("git not found")

        update_remote_checkout()
        validate_remote_layout()
        if TARGET == 'orca':
            report = orca_runtime_module().install(REMOTE_REPO, ORCA_HOME)
            print('Orca runtime: ' + json.dumps(report))

        if args.force:
            force_sync_managed_files()
        else:
            merge_managed_files()
        if TARGET == "ccb":
            install_packaged_roles()
            install_required_roles()
    except Exception as error:
        write_log(f"sync failed: {error}")
        print(f"sync failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
