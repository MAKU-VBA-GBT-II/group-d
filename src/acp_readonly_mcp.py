"""Read-only repository file access used by the Codex ACP MCP bridge."""

from pathlib import Path


ALLOWED_SUFFIXES = {".csv", ".json", ".md", ".py", ".txt", ".toml", ".yaml", ".yml"}
BLOCKED_PARTS = {".git", ".codex", ".aws", "__pycache__"}
MAX_FILE_BYTES = 1_000_000


def read_repo_file(root: Path, relative_path: str) -> str:
    """Read an approved UTF-8 text file without allowing traversal or writes."""
    raw_path = Path(relative_path)
    if raw_path.is_absolute() or ".." in raw_path.parts:
        raise ValueError("Path must be relative and stay inside the repository.")
    if any(part in BLOCKED_PARTS for part in raw_path.parts):
        raise ValueError("Access to this repository path is blocked.")

    resolved_root = root.resolve(strict=True)
    target = (resolved_root / raw_path).resolve(strict=True)
    try:
        target.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("Path resolves outside the repository.") from exc
    if not target.is_file() or target.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("Only repository text files with approved extensions can be read.")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"File exceeds the {MAX_FILE_BYTES}-byte read limit.")
    return target.read_text(encoding="utf-8-sig")


def read_repo_file_tool() -> dict:
    """Return the MCP tool definition exposed to Codex."""
    return {
        "name": "read_repo_file",
        "description": "Read an approved UTF-8 text file inside the repository. Read-only; paths are relative to the repository root.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Repository-relative path, such as data/policeler.csv",
                }
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    }

