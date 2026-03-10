#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator, TextIO


FORMAT_NAME = "ai-project-bundle-v1"
META_PREFIX = "<<<META "
DIR_PREFIX = "<<<DIR "
FILE_PREFIX = "<<<FILE "
END_BUNDLE = "<<<END_BUNDLE>>>"
DEFAULT_EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".jj",
        ".svn",
        ".idea",
        ".vscode",
        ".vs",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".cache",
        ".parcel-cache",
        ".turbo",
        ".next",
        ".nuxt",
        ".svelte-kit",
        ".pnpm-store",
        ".yarn",
        "node_modules",
        "bower_components",
        "vendor",
        "dist",
        "build",
        "out",
        "coverage",
        "target",
        ".gradle",
        ".terraform",
        ".serverless",
        ".aws-sam",
        "tmp",
        "temp",
    }
)
DEFAULT_EXCLUDED_FILE_PATTERNS = (
    ".DS_Store",
    "*.bundle.txt",
    "*.pyc",
    "*.pyo",
    "*.class",
    "*.o",
    "*.obj",
    "*.so",
    "*.dll",
    "*.dylib",
    "*.exe",
    "*.jar",
    "*.war",
    "*.zip",
    "*.tar",
    "*.tar.gz",
    "*.tgz",
    "*.gz",
    "*.7z",
    "*.rar",
    "*.pdf",
    "*.png",
    "*.jpg",
    "*.jpeg",
    "*.gif",
    "*.webp",
    "*.ico",
    "*.mp3",
    "*.mp4",
    "*.mov",
    "*.avi",
    "*.log",
    "*.pid",
    "*.tmp",
    "*.temp",
    "*.swp",
    "*.swo",
    ".env",
    ".env.*",
    "*.env",
    "*.local",
    "*.secret",
    "*.secrets",
    "secret.*",
    "secrets.*",
    "*.pem",
    "*.key",
    "*.crt",
    "*.cer",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".terraformrc",
)
DEFAULT_HIDDEN_PATH_ALLOWLIST = (
    ".github",
    ".github/*",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    ".dockerignore",
    ".npmignore",
    ".prettierignore",
    ".prettierrc",
    ".prettierrc.*",
    ".eslintrc",
    ".eslintrc.*",
    ".eslintignore",
    ".stylelintrc",
    ".stylelintrc.*",
    ".stylelintignore",
    ".flake8",
    ".coveragerc",
    ".pylintrc",
    ".browserslistrc",
    ".nvmrc",
    ".node-version",
    ".python-version",
    ".ruby-version",
    ".tool-versions",
    ".devcontainer",
    ".devcontainer/*",
)
INLINE_PYTHON_UNPACKER = """python3 - <<'PY' < saved-bundle.txt
from __future__ import annotations
import base64
import json
import pathlib
import sys

FORMAT_NAME = "ai-project-bundle-v1"
META_PREFIX = "<<<META "
DIR_PREFIX = "<<<DIR "
FILE_PREFIX = "<<<FILE "
END_BUNDLE = "<<<END_BUNDLE>>>"

lines = sys.stdin.read().splitlines()
root = None
index = 0
while index < len(lines):
    line = lines[index]
    if line.startswith(META_PREFIX):
        meta = json.loads(line[len(META_PREFIX):-3])
        if meta.get("format") == FORMAT_NAME:
            root = meta.get("root_name")
    elif line.startswith(DIR_PREFIX):
        meta = json.loads(line[len(DIR_PREFIX):-3])
        pathlib.Path(meta["path"]).mkdir(parents=True, exist_ok=True)
    elif line.startswith(FILE_PREFIX):
        meta = json.loads(line[len(FILE_PREFIX):-3])
        payload = lines[index + 1:index + 1 + meta["line_count"]]
        path = pathlib.Path(meta["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        if meta["encoding"] == "base64":
            data = base64.b64decode("".join(payload).encode("ascii"))
        else:
            text = "\\n".join(payload)
            if meta["trailing_newline"]:
                text += "\\n"
            data = text.encode("utf-8")
        path.write_bytes(data)
        path.chmod(int(meta["mode"], 8))
        index += meta["line_count"]
    elif line == END_BUNDLE:
        break
    index += 1

if root is None:
    raise SystemExit("No bundle metadata found.")
print(f"Reconstructed {root}")
PY"""


@dataclass(frozen=True)
class DirEntry:
    path: str


@dataclass(frozen=True)
class FileEntry:
    path: str
    encoding: str
    mode: str
    trailing_newline: bool
    payload_lines: tuple[str, ...]


@dataclass(frozen=True)
class GitContext:
    repo_root: Path
    relative_target: PurePosixPath


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bundle a project directory into a single AI-friendly text file or extract one."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=".",
        help="Directory to bundle. Defaults to the current directory.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write bundle text to this file instead of stdout.",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Glob pattern to exclude. Can be provided multiple times.",
    )
    parser.add_argument(
        "--no-default-excludes",
        action="store_true",
        help="Disable built-in source-focused excludes for generated files, hidden local state, and common secrets.",
    )
    parser.add_argument(
        "--extract",
        type=Path,
        help="Extract a bundle file instead of creating one.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.extract is not None:
        extract_bundle(args.extract)
        return 0

    target = Path(args.target).expanduser().resolve()
    if not target.exists():
        raise SystemExit(f"Target does not exist: {target}")

    exclude_patterns = list(args.exclude)
    use_default_excludes = not args.no_default_excludes

    writer: TextIO
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        writer = args.output.open("w", encoding="utf-8", newline="\n")
    else:
        writer = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")

    try:
        write_bundle(
            target=target,
            writer=writer,
            exclude_patterns=exclude_patterns,
            use_default_excludes=use_default_excludes,
            output_path=args.output.resolve() if args.output is not None else None,
        )
    finally:
        writer.close()
    return 0


def write_bundle(
    target: Path,
    writer: TextIO,
    exclude_patterns: list[str],
    use_default_excludes: bool,
    output_path: Path | None,
) -> None:
    root_name = target.name if target.is_dir() else f"{target.stem}-bundle-root"
    dir_entries, file_entries = collect_entries(
        target=target,
        root_name=root_name,
        exclude_patterns=exclude_patterns,
        use_default_excludes=use_default_excludes,
        output_path=output_path,
    )
    tree_lines = render_tree(root_name=root_name, dir_entries=dir_entries, file_entries=file_entries)

    writer.write(f"AI PROJECT BUNDLE FORMAT: {FORMAT_NAME}\n")
    writer.write(f"ROOT DIRECTORY: {root_name}\n")
    writer.write("\n")
    writer.write("GENERAL INSTRUCTIONS FOR AI AGENTS\n")
    writer.write("- This is a plain-text reconstruction bundle for a directory tree.\n")
    writer.write("- Read the TREE section first to understand the structure quickly.\n")
    writer.write("- Directory entries start with a line beginning with <<<DIR and include a JSON path.\n")
    writer.write("- File entries start with a line beginning with <<<FILE and include path, mode, encoding, and line_count.\n")
    writer.write("- The next line_count lines belong to that file's payload.\n")
    writer.write("- encoding=utf-8 means the payload is literal text.\n")
    writer.write("- encoding=base64 means decode the payload before writing the file.\n")
    writer.write("- When the target is inside a Git repo, file selection respects .gitignore and .git/info/exclude via Git itself.\n")
    writer.write("- Built-in defaults also skip common generated folders, local hidden state, and common secret-shaped files.\n")
    writer.write("- Recreate paths exactly as written.\n")
    writer.write("\n")
    writer.write("PORTABLE PYTHON UNPACK COMMAND\n")
    writer.write(INLINE_PYTHON_UNPACKER)
    writer.write("\n\n")
    writer.write("PORTABLE BASH UNPACK COMMAND\n")
    writer.write("bash -lc '")
    writer.write(INLINE_PYTHON_UNPACKER.replace("'", "'\"'\"'"))
    writer.write("'\n\n")
    writer.write("TREE\n")
    for line in tree_lines:
        writer.write(f"{line}\n")
    writer.write("\n")
    writer.write(
        f'{META_PREFIX}{json.dumps({"format": FORMAT_NAME, "root_name": root_name}, sort_keys=True)}>>>\n'
    )

    for entry in dir_entries:
        writer.write(f'{DIR_PREFIX}{json.dumps({"path": entry.path}, sort_keys=True)}>>>\n')

    for entry in file_entries:
        writer.write(
            f'{FILE_PREFIX}{json.dumps({"encoding": entry.encoding, "line_count": len(entry.payload_lines), "mode": entry.mode, "path": entry.path, "trailing_newline": entry.trailing_newline}, sort_keys=True)}>>>\n'
        )
        for line in entry.payload_lines:
            writer.write(f"{line}\n")

    writer.write(f"{END_BUNDLE}\n")


def collect_entries(
    target: Path,
    root_name: str,
    exclude_patterns: list[str],
    use_default_excludes: bool,
    output_path: Path | None,
) -> tuple[list[DirEntry], list[FileEntry]]:
    if target.is_file():
        return [DirEntry(path=root_name)], [make_file_entry(target, f"{root_name}/{target.name}")]

    git_context = discover_git_context(target)
    if git_context is not None:
        return collect_entries_with_git(
            target=target,
            root_name=root_name,
            git_context=git_context,
            exclude_patterns=exclude_patterns,
            use_default_excludes=use_default_excludes,
            output_path=output_path,
        )

    return collect_entries_with_walk(
        target=target,
        root_name=root_name,
        exclude_patterns=exclude_patterns,
        use_default_excludes=use_default_excludes,
        output_path=output_path,
    )


def collect_entries_with_git(
    target: Path,
    root_name: str,
    git_context: GitContext,
    exclude_patterns: list[str],
    use_default_excludes: bool,
    output_path: Path | None,
) -> tuple[list[DirEntry], list[FileEntry]]:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(git_context.repo_root),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
            "--full-name",
        ],
        capture_output=True,
        text=False,
        check=True,
    )
    excluded_output = compute_excluded_output(target=target, output_path=output_path)
    included_relative_paths: list[PurePosixPath] = []

    for raw_path in result.stdout.split(b"\0"):
        if not raw_path:
            continue
        repo_relative = PurePosixPath(raw_path.decode("utf-8"))
        if git_context.relative_target != PurePosixPath(".") and not is_within_relative_target(
            repo_relative=repo_relative,
            relative_target=git_context.relative_target,
        ):
            continue
        relative_to_target = (
            repo_relative.relative_to(git_context.relative_target)
            if git_context.relative_target != PurePosixPath(".")
            else repo_relative
        )
        relative_path = relative_to_target.as_posix()
        if excluded_output is not None and relative_path == excluded_output:
            continue
        if should_exclude_path(
            relative_path=relative_path,
            is_dir=False,
            exclude_patterns=exclude_patterns,
            use_default_excludes=use_default_excludes,
        ):
            continue
        included_relative_paths.append(relative_to_target)

    dir_entries = build_dir_entries(root_name=root_name, relative_paths=included_relative_paths)
    file_entries = [
        make_file_entry(target / relative_path, f"{root_name}/{relative_path.as_posix()}")
        for relative_path in sorted(included_relative_paths)
    ]
    return dir_entries, file_entries


def collect_entries_with_walk(
    target: Path,
    root_name: str,
    exclude_patterns: list[str],
    use_default_excludes: bool,
    output_path: Path | None,
) -> tuple[list[DirEntry], list[FileEntry]]:
    dir_entries: list[DirEntry] = [DirEntry(path=root_name)]
    file_entries: list[FileEntry] = []
    excluded_output = compute_excluded_output(target=target, output_path=output_path)

    for directory, subdirs, filenames in os.walk(target):
        current_dir = Path(directory)
        relative_dir = current_dir.relative_to(target)
        relative_dir_str = "." if relative_dir == Path(".") else relative_dir.as_posix()
        current_path = root_name if relative_dir == Path(".") else f"{root_name}/{relative_dir.as_posix()}"

        if current_path != root_name:
            dir_entries.append(DirEntry(path=current_path))

        subdirs[:] = [
            name
            for name in sorted(subdirs)
            if not should_exclude_path(
                relative_path=(relative_dir / name).as_posix(),
                is_dir=True,
                exclude_patterns=exclude_patterns,
                use_default_excludes=use_default_excludes,
            )
        ]

        for filename in sorted(filenames):
            relative_file = relative_dir / filename
            relative_path = relative_file.as_posix() if relative_dir_str != "." else filename
            if excluded_output is not None and relative_path == excluded_output:
                continue
            if should_exclude_path(
                relative_path=relative_path,
                is_dir=False,
                exclude_patterns=exclude_patterns,
                use_default_excludes=use_default_excludes,
            ):
                continue
            file_entries.append(
                make_file_entry(
                    current_dir / filename,
                    f"{root_name}/{relative_path}",
                )
            )

    return dir_entries, file_entries


def discover_git_context(target: Path) -> GitContext | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None

    repo_root = Path(result.stdout.strip()).resolve()
    relative_target = PurePosixPath(target.relative_to(repo_root).as_posix() or ".")
    return GitContext(repo_root=repo_root, relative_target=relative_target)


def is_within_relative_target(
    repo_relative: PurePosixPath,
    relative_target: PurePosixPath,
) -> bool:
    if relative_target == PurePosixPath("."):
        return True
    return repo_relative == relative_target or relative_target in repo_relative.parents


def compute_excluded_output(target: Path, output_path: Path | None) -> str | None:
    if output_path is None:
        return None
    try:
        return output_path.relative_to(target).as_posix()
    except ValueError:
        return None


def build_dir_entries(
    root_name: str,
    relative_paths: Iterable[PurePosixPath],
) -> list[DirEntry]:
    directories = {root_name}
    for relative_path in relative_paths:
        for parent in relative_path.parents:
            if parent == PurePosixPath("."):
                continue
            directories.add(f"{root_name}/{parent.as_posix()}")
    return [DirEntry(path=path) for path in sorted(directories)]


def should_exclude_path(
    relative_path: str,
    is_dir: bool,
    exclude_patterns: Iterable[str],
    use_default_excludes: bool,
) -> bool:
    posix_path = PurePosixPath(relative_path)
    basename = posix_path.name
    candidates = [relative_path, basename]
    if is_dir:
        candidates.extend([f"{relative_path}/", f"{basename}/"])
    if any(
        fnmatch.fnmatch(candidate, pattern)
        for pattern in exclude_patterns
        for candidate in candidates
    ):
        return True
    if not use_default_excludes:
        return False
    if any(part in DEFAULT_EXCLUDED_DIR_NAMES for part in posix_path.parts[:-1] if part not in ("", ".")):
        return True
    if is_dir and basename in DEFAULT_EXCLUDED_DIR_NAMES:
        return True
    if not is_dir and any(
        fnmatch.fnmatch(candidate, pattern)
        for pattern in DEFAULT_EXCLUDED_FILE_PATTERNS
        for candidate in candidates
    ):
        return True
    if has_hidden_path_component(posix_path) and not is_hidden_allowlisted(relative_path):
        return True
    return False


def has_hidden_path_component(path: PurePosixPath) -> bool:
    return any(part.startswith(".") for part in path.parts if part not in ("", "."))


def is_hidden_allowlisted(relative_path: str) -> bool:
    return any(
        fnmatch.fnmatch(relative_path, pattern)
        for pattern in DEFAULT_HIDDEN_PATH_ALLOWLIST
    )


def make_file_entry(source_path: Path, bundle_path: str) -> FileEntry:
    data = source_path.read_bytes()
    mode = f"{source_path.stat().st_mode & 0o777:04o}"
    try:
        text = data.decode("utf-8")
        if "\x00" in text:
            raise UnicodeDecodeError("utf-8", data, 0, 1, "NUL byte present")
        payload_lines = tuple(text.splitlines())
        trailing_newline = text.endswith("\n")
        return FileEntry(
            path=bundle_path,
            encoding="utf-8",
            mode=mode,
            trailing_newline=trailing_newline,
            payload_lines=payload_lines,
        )
    except UnicodeDecodeError:
        encoded = base64.b64encode(data).decode("ascii")
        payload_lines = tuple(split_fixed_width(encoded, width=88))
        return FileEntry(
            path=bundle_path,
            encoding="base64",
            mode=mode,
            trailing_newline=False,
            payload_lines=payload_lines,
        )


def split_fixed_width(value: str, width: int) -> Iterator[str]:
    for index in range(0, len(value), width):
        yield value[index:index + width]


def render_tree(
    root_name: str,
    dir_entries: list[DirEntry],
    file_entries: list[FileEntry],
) -> list[str]:
    children: dict[str, list[tuple[str, str]]] = {root_name: []}
    for entry in dir_entries:
        children.setdefault(entry.path, [])
    for entry in dir_entries:
        if entry.path == root_name:
            continue
        parent = str(Path(entry.path).parent).replace("\\", "/")
        if parent == ".":
            parent = root_name
        children.setdefault(parent, []).append(("dir", Path(entry.path).name))
    for entry in file_entries:
        parent = str(Path(entry.path).parent).replace("\\", "/")
        children.setdefault(parent, []).append(("file", Path(entry.path).name))

    for key in children:
        children[key] = sorted(children[key], key=lambda item: (item[0] != "dir", item[1].lower(), item[1]))

    lines = [f"{root_name}/"]

    def walk(parent: str, prefix: str) -> None:
        entries = children.get(parent, [])
        for index, (entry_type, name) in enumerate(entries):
            is_last = index == len(entries) - 1
            branch = "└── " if is_last else "├── "
            lines.append(f"{prefix}{branch}{name}{'/' if entry_type == 'dir' else ''}")
            if entry_type == "dir":
                next_prefix = f"{prefix}{'    ' if is_last else '│   '}"
                child_path = f"{parent}/{name}" if parent != root_name else f"{root_name}/{name}"
                walk(child_path, next_prefix)

    walk(root_name, "")
    return lines


def extract_bundle(bundle_path: Path) -> None:
    lines = bundle_path.read_text(encoding="utf-8").splitlines()
    root_name: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith(META_PREFIX):
            meta = json.loads(line[len(META_PREFIX):-3])
            if meta.get("format") == FORMAT_NAME:
                root_name = str(meta["root_name"])
        elif line.startswith(DIR_PREFIX):
            meta = json.loads(line[len(DIR_PREFIX):-3])
            Path(str(meta["path"])).mkdir(parents=True, exist_ok=True)
        elif line.startswith(FILE_PREFIX):
            meta = json.loads(line[len(FILE_PREFIX):-3])
            line_count = int(meta["line_count"])
            payload = lines[index + 1:index + 1 + line_count]
            write_file_from_payload(
                path=Path(str(meta["path"])),
                encoding=str(meta["encoding"]),
                mode=str(meta["mode"]),
                trailing_newline=bool(meta["trailing_newline"]),
                payload=payload,
            )
            index += line_count
        elif line == END_BUNDLE:
            break
        index += 1
    if root_name is None:
        raise SystemExit("No bundle metadata found.")
    print(f"Reconstructed {root_name}")


def write_file_from_payload(
    path: Path,
    encoding: str,
    mode: str,
    trailing_newline: bool,
    payload: list[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if encoding == "base64":
        data = base64.b64decode("".join(payload).encode("ascii"))
    else:
        text = "\n".join(payload)
        if trailing_newline:
            text += "\n"
        data = text.encode("utf-8")
    path.write_bytes(data)
    path.chmod(int(mode, 8))


if __name__ == "__main__":
    raise SystemExit(main())
