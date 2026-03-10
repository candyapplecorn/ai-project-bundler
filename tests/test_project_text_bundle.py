from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path


SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent / "project_text_bundle.py"
)
SPEC = importlib.util.spec_from_file_location("project_text_bundle", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_collect_entries_respects_gitignore_and_info_exclude(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "ignored.txt").write_text("skip me\n", encoding="utf-8")
    (repo / "excluded.log").write_text("skip me too\n", encoding="utf-8")
    (repo / "notes.md").write_text("# notes\n", encoding="utf-8")
    (repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True)
    info_exclude = repo / ".git" / "info" / "exclude"
    info_exclude.write_text(info_exclude.read_text(encoding="utf-8") + "\nexcluded.log\n", encoding="utf-8")

    dir_entries, file_entries = MODULE.collect_entries(
        target=repo,
        root_name=repo.name,
        exclude_patterns=[],
        use_default_excludes=True,
        output_path=None,
    )

    assert any(entry.path == f"{repo.name}/src" for entry in dir_entries)
    bundled_paths = {entry.path for entry in file_entries}
    assert f"{repo.name}/src/app.py" in bundled_paths
    assert f"{repo.name}/notes.md" in bundled_paths
    assert f"{repo.name}/.gitignore" in bundled_paths
    assert f"{repo.name}/ignored.txt" not in bundled_paths
    assert f"{repo.name}/excluded.log" not in bundled_paths


def test_default_excludes_generated_and_secret_like_paths(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "node_modules" / "leftpad").mkdir(parents=True)
    (project / "dist").mkdir(parents=True)
    (project / ".vscode").mkdir(parents=True)
    (project / ".github" / "workflows").mkdir(parents=True)

    (project / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (project / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (project / "node_modules" / "leftpad" / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
    (project / "dist" / "bundle.js").write_text("compiled\n", encoding="utf-8")
    (project / ".vscode" / "settings.json").write_text("{}\n", encoding="utf-8")
    (project / ".github" / "workflows" / "ci.yml").write_text("name: ci\n", encoding="utf-8")

    _, file_entries = MODULE.collect_entries(
        target=project,
        root_name=project.name,
        exclude_patterns=[],
        use_default_excludes=True,
        output_path=None,
    )

    bundled_paths = {entry.path for entry in file_entries}
    assert f"{project.name}/src/main.py" in bundled_paths
    assert f"{project.name}/.github/workflows/ci.yml" in bundled_paths
    assert f"{project.name}/.env" not in bundled_paths
    assert f"{project.name}/node_modules/leftpad/index.js" not in bundled_paths
    assert f"{project.name}/dist/bundle.js" not in bundled_paths
    assert f"{project.name}/.vscode/settings.json" not in bundled_paths


def test_extract_roundtrip_preserves_file_content_and_mode(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "script.sh").write_text("#!/bin/bash\necho hello\n", encoding="utf-8")
    (source / "script.sh").chmod(0o755)
    (source / "data.bin").write_bytes(bytes([0, 1, 2, 255]))

    bundle_path = tmp_path / "bundle.txt"
    with bundle_path.open("w", encoding="utf-8", newline="\n") as handle:
        MODULE.write_bundle(
            target=source,
            writer=handle,
            exclude_patterns=[],
            use_default_excludes=False,
            output_path=bundle_path,
        )

    extract_root = tmp_path / "extract"
    extract_root.mkdir()
    current_dir = Path.cwd()
    try:
        os.chdir(extract_root)
        MODULE.extract_bundle(bundle_path)
    finally:
        os.chdir(current_dir)

    restored = extract_root / source.name
    assert (restored / "script.sh").read_text(encoding="utf-8") == (source / "script.sh").read_text(encoding="utf-8")
    assert (restored / "data.bin").read_bytes() == (source / "data.bin").read_bytes()
    assert (restored / "script.sh").stat().st_mode & 0o777 == 0o755


def test_install_script_appends_bundleclip_once(tmp_path: Path) -> None:
    install_script = SCRIPT_PATH.parent / "install.sh"
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    fake_zshrc = fake_home / ".zshrc"

    first_run = subprocess.run(
        ["bash", str(install_script)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(fake_home), "ZSHRC_PATH": str(fake_zshrc)},
    )
    second_run = subprocess.run(
        ["bash", str(install_script)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(fake_home), "ZSHRC_PATH": str(fake_zshrc)},
    )

    zshrc_text = fake_zshrc.read_text(encoding="utf-8")
    assert "function bundleclip()" in zshrc_text
    assert "alias aibundle='bundleclip'" in zshrc_text
    assert zshrc_text.count("function bundleclip()") == 1
    assert "Installed bundleclip" in first_run.stdout
    assert "leaving it unchanged" in second_run.stdout


def test_install_script_creates_missing_zshrc_parent(tmp_path: Path) -> None:
    install_script = SCRIPT_PATH.parent / "install.sh"
    fake_home = tmp_path / "home"
    fake_zshrc = fake_home / ".config" / "zsh" / ".zshrc"

    result = subprocess.run(
        ["bash", str(install_script)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(fake_home), "ZSHRC_PATH": str(fake_zshrc)},
    )

    assert fake_zshrc.exists()
    assert "function bundleclip()" in fake_zshrc.read_text(encoding="utf-8")
    assert "Installed bundleclip" in result.stdout
