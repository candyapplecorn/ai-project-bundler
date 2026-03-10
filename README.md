# AI Project Bundle

`ai-project-bundle` turns a directory tree into one plain-text bundle that is easy for humans or AI systems to read and can be reconstructed into files later.

The generated bundle includes:

- a tree view of the bundled directory
- plain-language instructions for AI agents
- a portable inline Python unpack command
- a portable inline Bash unpack command
- machine-readable file entries with paths, encodings, modes, and line counts

By default the bundler is source-focused:

- if the target lives inside a Git repo, file discovery respects `.gitignore` and `.git/info/exclude`
- common generated and dependency folders such as `node_modules/`, `dist/`, `build/`, `out/`, caches, and virtualenvs are skipped
- common secret-shaped files such as `.env`, `.env.*`, private keys, keystores, and local credentials files are skipped
- local hidden state such as `.vscode/` is skipped, while a small allowlist of source-relevant hidden config like `.github/` and `.gitignore` is preserved

If you really want everything that is not excluded by explicit `--exclude` flags, add `--no-default-excludes`.

Usage:

```bash
python3 ./project_text_bundle.py . --output /tmp/$(basename "$PWD")-bundle.txt
python3 ./project_text_bundle.py --extract /tmp/your-bundle.txt
```

Install the zsh helper on macOS or Linux:

```bash
bash ./install.sh
source ~/.zshrc
```

The installed `bundleclip` function:

- defaults the target to the current directory
- writes the bundle to `/tmp/<target>-bundle.txt` unless you pass a second argument
- tries `pbcopy`, then `wl-copy`, then `xclip`, then `xsel`
- rings the terminal bell on completion

Examples:

```bash
bundleclip
bundleclip ./some/path
bundleclip ./some/path /tmp/custom-bundle.txt
```

If the script is used through the shell function added to `~/.zshrc`, run:

```bash
bundleclip
bundleclip ./some/path
```
