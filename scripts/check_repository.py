from __future__ import annotations

import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAX_TRACKED_FILE_BYTES = 5 * 1024 * 1024

FORBIDDEN_TOP_LEVEL = {
    ".build-venv",
    ".venv",
    "build",
    "dist",
    "env",
    "output",
    "tmp",
    "venv",
}
FORBIDDEN_NAMES = {
    ".ds_store",
    "desktop.ini",
    "thumbs.db",
}
FORBIDDEN_SUFFIXES = {
    ".7z",
    ".app",
    ".dmg",
    ".dll",
    ".dylib",
    ".exe",
    ".gif",
    ".gz",
    ".icns",
    ".ico",
    ".jpeg",
    ".jpg",
    ".msi",
    ".otf",
    ".pdf",
    ".pkg",
    ".png",
    ".pyc",
    ".pyo",
    ".rar",
    ".so",
    ".tar",
    ".ttf",
    ".webp",
    ".whl",
    ".zip",
}


def tracked_files() -> list[Path] | None:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        return None
    return [
        Path(raw.decode("utf-8", errors="surrogateescape"))
        for raw in result.stdout.split(b"\0")
        if raw
    ]


def audit(path: Path) -> list[str]:
    issues: list[str] = []
    lowered_parts = tuple(part.casefold() for part in path.parts)
    name = path.name.casefold()
    suffix = path.suffix.casefold()

    if lowered_parts and lowered_parts[0] in FORBIDDEN_TOP_LEVEL:
        issues.append("位于运行时或构建目录")
    if "packaging" in lowered_parts and "assets" in lowered_parts:
        issues.append("属于构建时生成的图标资源")
    if "__pycache__" in lowered_parts or any(
        part.endswith(".app") for part in lowered_parts
    ):
        issues.append("属于缓存或应用包目录")
    if name in FORBIDDEN_NAMES:
        issues.append("属于操作系统元数据")
    if suffix in FORBIDDEN_SUFFIXES:
        issues.append(f"禁止跟踪 {suffix or '该类型'} 文件")

    absolute = PROJECT_ROOT / path
    try:
        size = absolute.lstat().st_size
    except OSError:
        issues.append("Git 已跟踪但工作区中无法读取")
    else:
        if size > MAX_TRACKED_FILE_BYTES:
            issues.append(
                f"文件大小 {size / 1024 / 1024:.1f} MiB 超过 5 MiB 源码上限"
            )
    return issues


def main() -> int:
    paths = tracked_files()
    if paths is None:
        print("仓库尚未初始化 Git，已跳过“已跟踪文件”审计。")
        return 0

    failures = [(path, audit(path)) for path in paths]
    failures = [(path, issues) for path, issues in failures if issues]
    if failures:
        print("仓库审计失败：以下文件不应进入版本控制。", file=sys.stderr)
        for path, issues in failures:
            print(f"  - {path}: {'；'.join(issues)}", file=sys.stderr)
        return 1

    print(f"仓库审计通过：{len(paths)} 个已跟踪文件均为允许的源码或文档。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
