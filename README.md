# Dotfiles

Configuration packages managed with GNU Stow. Linking, dependency installation,
and runtime activation are separate operations.

## Install

```bash
git clone https://github.com/Ramlaoui/dotfiles.git ~/dotfiles
cd ~/dotfiles
./install.sh deps --auto-yes
./install.sh sync --dry-run
./install.sh sync
./install.sh plugins
```

`./install.sh` defaults to **sync only** and requires GNU Stow already in `PATH`.
`./install.sh all` installs dependencies, links the default packages, then installs
TPM and missing tmux plugins. `make` shows help; `make sync`, `make deps`,
`make plugins`, and `make install` select these phases.

Select packages or tools explicitly:

```bash
./install.sh sync bash zsh tmux nvim git
./install.sh deps git git-lfs jq stow
./install.sh deps --no-sudo stow
./install.sh sync --with-omarchy
```

All selected destinations are checked before linking. By default, existing
conflicting files are not adopted, overwritten, or deleted; sync exits nonzero.
Move conflicting configuration aside deliberately, or opt into backups:

```bash
./install.sh sync --backup-conflicts --dry-run bash
./install.sh sync --backup-conflicts bash
```

`--backup-conflicts` moves only conflicting regular files and leaf symlinks
before Stowing the selected packages. Correct links and unrelated files are
left alone. Directories, blocking parent paths, special files, and competing
package destinations still require manual resolution. No settings are merged:
the repository version becomes active; review the backup for settings to retain.

Backups live in a private, unique
`$HOME/.local/state/dotfiles/backups/invocation.XXXXXX/` directory, printed during
sync. Its `files/` subtree preserves original absolute paths, and `manifest`
contains alternating original and backup paths, each terminated by a NUL byte.
Symlinks are moved as links, without copying their targets; a relative link may
not resolve while stored in the backup. No backup directory is created when
there are no conflicts. Backups are retained until you remove them deliberately.
Backup storage paths must not traverse symlinks, including in the home-directory
prefix; use a physical home path if yours is symlinked.

A dry-run changes neither configuration nor backup storage. Backup-mode previews
simulate Stow against private targets; actual sync checks the real targets again
after moving conflicts. If backup-mode sync fails or receives a handled signal,
it attempts to remove newly installed links and empty directories and restore
displaced files. Recovery will not replace an occupied destination; failures are
reported with the backup location. This is best-effort recovery, not protection
against power loss, `SIGKILL`, or concurrent configuration changes.

To restore manually, use the original/backup pair in the manifest: verify the
original path is still the installed repository link, remove that link, then move
the backup to its original path. Do not overwrite a file changed since sync.
Without `--backup-conflicts`, a failure during actual linking can still leave
earlier successful operations linked; correct the cause and rerun.

Root files target `$HOME`; configuration subtrees target
`${XDG_CONFIG_HOME:-$HOME/.config}`. macOS VS Code targets
`~/Library/Application Support/Code`. Linux desktop packages are platform-gated.
Codex, Zen, Doom, and WezTerm are optional and never selected by default. Selecting
Bash or Zsh also links the shared `shell` package. Use `./install.sh --help` for
package names and platform options.

Sync does not delete plugin directories, source a running tmux session, change
your login shell, install plugins, or apply desktop defaults. Restart applications
or reload their configuration deliberately after reviewing the links. Shell
plugins must be installed separately; shell startup never downloads them.

`./install.sh plugins` requires Git, tmux, and the synced tmux configuration.
It bootstraps TPM from a pinned revision into
`${XDG_CONFIG_HOME:-$HOME/.config}/tmux/plugins/tpm` and uses TPM's CLI to install
missing declared plugins. Existing TPM and plugin checkouts are preserved and
never updated or deleted by this phase. Installation uses a temporary tmux
server without loading the configuration or changing running sessions. Errors
return nonzero; `all` stops if dependencies, sync, or plugin installation fail.
Plugin downloads require network access. Reload tmux with prefix+r afterward to
activate them; prefix+I remains available for subsequent TPM installations.

`scripts/installs/core-dependency.sh --help` lists canonical tool names. Native
package adapters translate them into platform package names and preserve
argument boundaries and failure statuses. Git LFS is included because the Git
configuration uses its filters. `uv` is a core dependency; `delta` and `blesh`
are optional. Git uses its standard pager and interactive diff display without
requiring delta.

`--no-sudo` never invokes sudo. Missing tools without a supported local recipe
fail explicitly rather than attempting a privileged installation. Stow, tmux,
Go, uv, Neovim, and Tree-sitter delegate to standalone installers; fzf retains
its pinned source build. Failures propagate. Not every core dependency has a
local recipe. Bootstrap scripts are not fetched and piped into a shell.

On macOS, explicitly requesting `blesh` uses its pinned user-local source recipe,
including with `--no-sudo`. Install GNU awk with `brew install gawk` first, then
run `./install.sh deps --no-sudo --auto-yes blesh`. See
[Bash setup](bash/README.md#blesh-on-macos) for prerequisites, XDG paths, and
safe migration of existing Bash startup files.

### Latest Stow and tmux from source (no sudo)

```bash
# Independent installs into ~/.local, even if older system versions exist.
bash scripts/misc/install_stow.sh --jobs 4
bash scripts/misc/install_tmux.sh --jobs 4
export PATH="$HOME/.local/bin:$PATH"
stow --version
tmux -V

# Choose a prefix or request an explicit application version:
bash scripts/misc/install_stow.sh --prefix "$HOME/local" --version 2.4.1
bash scripts/misc/install_tmux.sh --prefix "$HOME/local" --jobs 4 --version 3.7c
```

Each installer defaults to the latest stable application release: GNU's release
listing for Stow, GitHub's latest stable release for tmux. `--version` selects an
explicit release instead. Both use release archives, not Git checkouts.

tmux's supporting libraries and parser tools use tested versions with checked-in
SHA256 checksums; they do not independently chase latest releases. A checksum
mismatch stops the build before extraction.
These hashes pin the official dependency archives retrieved during development.
Application archives are downloaded over official HTTPS URLs without signature
verification; `--version` selects a release, not a cryptographic content pin.

Stow needs **make, Perl, tar/gzip, curl or wget**, and ordinary Unix shell
utilities. tmux additionally needs a **C compiler and its standard toolchain**
and **sha256sum or shasum** (standard on Linux/macOS respectively).
Linux needs a working compiler/libc development environment; macOS needs the
Command Line Tools. Those basic prerequisites cannot be bootstrapped from nothing.
No sudo, Git, autotools, pkg-config, Python, makeinfo, or preinstalled
libevent/ncurses development packages are required. Missing m4/Bison parser tools
are built locally when needed.

tmux is linked with locally built static libevent, ncurses, and utf8proc libraries,
plus pinned static jemalloc on macOS to satisfy tmux's allocator safeguard.
No `LD_LIBRARY_PATH` setup is needed. Each installer uses a private temporary
build directory and stages its files before copying into the chosen prefix.
The final copy is not an atomic transaction. Neither installer changes shell
configuration or restarts a running tmux. Network access is required.

The standalone entrypoints own their recipes. `scripts/installs/source-common.sh`
only shares common installation mechanics; there is no combined installer or
recipe registry.

The general `./install.sh deps --no-sudo stow tmux` path calls these same scripts
for missing tools. Use the standalone commands above to upgrade an already
installed version. Change PATH deliberately to select the new binaries.
Prefixes must be absolute paths without whitespace (an upstream build limitation).

### Official Go and fzf bootstrap (no sudo)

```bash
# Install the complete Go distribution into ~/.local/lib and managed links into
# ~/.local/bin; no shell startup files are changed.
bash scripts/misc/install_go.sh
export PATH="$HOME/.local/bin:$PATH"
go version

# On Linux, including distro environments without a native adapter (such as
# SLES), this bootstraps Go first when fzf is missing, then builds the
# pinned fzf revision locally without sudo.
./install.sh deps --no-sudo --auto-yes fzf
fzf --version

# Choose a prefix or exact stable release:
bash scripts/misc/install_go.sh --prefix "$HOME/local" --version 1.25.1
```

Go releases are selected from the official stable version endpoint and their
archive SHA-256 is matched against official `go.dev` release metadata before
extraction. The full versioned GOROOT remains intact under `PREFIX/lib`; only
managed `go` and `gofmt` symlinks are placed in `PREFIX/bin`. The installer
never sets `GOROOT` or edits `PATH`; add `PREFIX/bin` to `PATH` deliberately.
Linux and macOS amd64/arm64 are supported. Prefixes must be absolute paths
without whitespace. A regular file, directory, or unrelated symlink already
occupying either managed binary name is rejected without clobbering it.

The no-sudo Linux path does not inspect or impersonate a distro package manager:
it uses only deterministic local recipes. Missing Go is the only implicit fzf
prerequisite it bootstraps; Git and make must already be available. Other
unsupported recipes still fail before mutation.

The pinned fzf 0.74.0 recipe installs its binary at
`$HOME/.local/bin/fzf` and its Bash integration scripts under
`$HOME/.local/share/fzf/shell/`: `completion.bash` and `key-bindings.bash`.
Rerun `./install.sh deps --no-sudo --auto-yes fzf` to repair an older managed
install that contains only the binary. The recipe does not edit shell startup
files or change the fzf pin.

### User-local uv and Neovim toolchain

```bash
# Works without a distro package manager, including SLES.
# Requesting Neovim also includes its Tree-sitter CLI dependency.
./install.sh deps --no-sudo --auto-yes uv neovim
export PATH="$HOME/.local/bin:$PATH"
uv --version
nvim --version
tree-sitter --version

# Standalone installs also accept a prefix and an exact version.
bash scripts/misc/install_uv.sh --prefix "$HOME/local" --version 0.12.10
bash scripts/misc/install_neovim.sh --prefix "$HOME/local" --version 0.12.5
bash scripts/misc/install_tree_sitter.sh --prefix "$HOME/local" --version 0.27.0 --jobs 2
```

uv, Neovim, and Tree-sitter use user-local installers even in native
package-manager runs. The tracked editor configuration requires Neovim 0.12+
and Tree-sitter CLI 0.26.1+; older or nonfunctional binaries do not satisfy the
dependency check. uv itself does not require a system Python. Python versions
needed by uv-managed projects can be provisioned by uv separately.

New release archives are checked against official SHA-256 metadata before
extraction or execution. Neovim's complete `bin`, `lib`, and `share` runtime
stays together under `PREFIX/lib`; uv and Tree-sitter also keep versioned roots
there. `PREFIX/bin` contains managed links. Unrelated files, links, and release
roots are refused rather than overwritten.

Tree-sitter's official Linux binary can require a newer glibc than the host
provides. In that case, its installer builds the **same version** with
`cargo install --locked`. A native C compiler must already be available (`CC`
or `cc`). Compatible existing Rust is reused; otherwise only Cargo, rustc,
and rust-std are temporarily installed from checksum-verified official Rust
components. Temporary toolchains and build state are removed, without editing
Rust, rustup, or shell configuration. `--jobs` or `CARGO_BUILD_JOBS` bounds the
source build. A failed checksum or download never triggers this fallback.

Put `PREFIX/bin` on PATH **before** launching Neovim so LazyVim finds the
compatible CLI instead of downloading another copy through Mason. If an
existing Mason installation already contains an incompatible `tree-sitter-cli`,
remove that package with `:MasonUninstall tree-sitter-cli`, then restart Neovim.
The installers do not modify Mason or plugin state; first-launch plugin
installation still needs Git, network access, and a working C compiler.

## Configuration ownership

- `shell/.config/shell/`: shared environment, aliases, and safe archive/temporary
  directory helpers; Bash and Zsh startup files source these modules. Keep
  machine-specific shell additions in your local startup override.
- `git/.config/git/`: Git configuration, native global ignore, and credential
  adapter. macOS Keychain or available libsecret is preferred; otherwise credentials
  use memory-only caching. Existing plaintext credential files are **not deleted**:
  migrate their secrets and remove obsolete copies yourself.
- `python/.config/ruff/ruff.toml`: the single user-level Ruff configuration.
  Project-local Ruff configuration still takes precedence.
- `nvim/.config/nvim/`: tracked plugin lockfile, LuaSnip snippets, and the shared
  Omarchy theme adapter. Launching Neovim can bootstrap the pinned lazy.nvim
  revision and install missing plugins; sync itself does not run Neovim or install
  its plugins. Lazy also checks for plugin updates.
- `tmux/.config/tmux/scripts/`: installed worktree and pane borrowing/return
  helpers (tmux and fzf required for interactive pane selection).
- `tmux-switcher` is installed through TPM (`Ramlaoui/tmux-switcher`) and requires
  `uv`, a recent `fzf` (verified with 0.74.3; 0.56.0 cannot open the picker),
  and Python 3.11+ (which uv can provision). Reload tmux with
  prefix+r, then press prefix+I to install plugins. Prefix+Ctrl-J opens the
  switcher with pane previews; before the plugin is installed, the same key
  opens a basic fzf session picker. The prefix is Ctrl-Space.
- `zen/.config/zen/README.md`: manual, locked profile patching and backup restoration.

In a VimTeX LaTeX buffer, `:OverleafReview` (localleader + `lr`) compares the
current Overleaf project with saved local files, compiles a marked-up PDF locally,
and opens it through the configured VimTeX viewer, including tmux-opener when its
bridge is active. Save project buffers first. Requires `olcli`, `latexdiff`, and
the selected VimTeX compiler (`tectonic` or `latexmk`). The project must already
be linked/authenticated for `olcli diff`. Generated files stay under `.olcli-diff/`,
which `olcli` excludes from uploads; no review file is uploaded to Overleaf.
Re-run the command to refresh the comparison. The normal compile mapping is
unchanged, and a failed build preserves the last successful review PDF.
The bibliography renders normally without inline change markup, to avoid marking
up generated bibliography commands during source flattening. TikZ pictures also
use latexdiff's default treatment without inline markup.

## OMP preferences

`vsc-link` prints a terminal hyperlink to a path that opens in VS Code Remote-SSH.
It is an optional helper at `zsh/.config/zsh/scripts/vscode-remote-link`, loaded
through the modern `.zsh_functions` layout. Set `TMUX_OPENER_SSH_HOST` or
`VSCODE_SSH_HOST` to the SSH alias used by VS Code, or pass `--host ALIAS`
explicitly; the helper never guesses from `HOSTNAME` or the machine name.
Use `vsc-link --raw PATH` for the `vscode://` URI or `vsc-link --debug PATH` for
diagnostics. Paths and labels are escaped before they are placed in a terminal
hyperlink.

The public OMP preferences template is `scripts/installs/omp-preferences.yml`.
It contains only a small, closed set of UI preferences (symbol, composer,
status-line, scrollback, and display choices). It is hand-curated, not an export
of a live installation, and is not linked by Stow or copied automatically.

The restore utility requires Python 3 and Bun (the YAML parser used by OMP) on
`PATH`. It defaults to a dry run and prints preference names and counts, never
the configured values:

```bash
python3 scripts/misc/omp-preferences.py --dry-run
python3 scripts/misc/omp-preferences.py --apply
```

Use `--config PATH` for an isolated or alternate `config.yml` target. The
utility validates the public template before reading or writing the target,
rejects fields, types, and values outside its allowlist, merges only approved
keys, and preserves unrelated local YAML keys (including authentication-like
or custom fields). `--apply` writes atomically, preserves an existing file's
private mode, and refuses a destination symlink. Repeating an unchanged restore
does not rewrite the file.
Applying changes reserializes YAML; comments and formatting are not preserved.
Stop OMP before applying so it cannot concurrently overwrite the restored settings.

Credentials, provider endpoints and identifiers, model roles, approval/yolo
policy, command or agent rules, prompts, extensions, session/history databases,
logs, caches, and other runtime state are intentionally excluded. Keep those
machine-local and restore or migrate them separately.

## OMP context defaults

`scripts/installs/omp-context-defaults.sh` restores one behavioral OMP
setting: `compaction.thresholdTokens=272000`. This is deliberately not part
of `scripts/installs/omp-preferences.yml` — that template is a closed,
cosmetics-only allowlist, and a compaction threshold is runtime behavior, not
a UI preference.

The default (unset) threshold lets a session grow to roughly 85% of a
model's raw context window before OMP compacts it. `272000` matches the
point at which several Codex-family models roughly double their per-token
price (their `cost.longContext` tier) and keeps sessions well clear of
context rot — degraded recall as token count grows, well within the
advertised window (see Anthropic's [Effective context engineering for AI
agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).

It is a single global knob shared by every model, idempotent, and not wired
into `install.sh`; run it manually after installing OMP:

```bash
scripts/installs/omp-context-defaults.sh
```

## tmux session restoration

Keep tmux settings in `~/.config/tmux/tmux.conf`. Current tmux reads that
file and `~/.tmux.conf`, so the compatibility file leaves startup to the
XDG config. After TPM loads, the config restores Continuum's periodic save
command if the theme removed it.

To capture visible pane output, add this to your local
`~/.config/tmux/tmux.local.conf`:

```tmux
set -g @resurrect-capture-pane-contents 'on'
```

On Linux, add the following to resume saved Claude Code and Codex conversations:

```tmux
set -g @resurrect-hook-post-save-layout '$HOME/.config/tmux/scripts/tmux-resurrect-agents'
set -g @resurrect-processes 'ssh "~claude --resume" "~codex resume"'
```

Snapshots can contain screen output, local paths, and session IDs. Keep the
snapshot directory and the local config out of version control.

## Desktop safety

Clipboard history is disabled unless `ROFI_CLIPBOARD_HISTORY=1` is exported.
Enabled history uses private files, serialized atomic updates, and lossless
multiline records. Base64 encoding is **not encryption**; retained clipboard
content remains sensitive. Wayland uses `wl-clipboard`; X11 uses xclip or xsel.

Process actions target the selected PID and verify its start identity. Logout
addresses the current session only. Lock failure never falls back to suspend.
Wi-Fi passwords are supplied on standard input rather than command arguments.
Desktop utilities remain optional; install their platform dependencies explicitly.
macOS defaults are a separate opt-in script and retain quarantine and disk-image
verification protections. GNOME tiling tooling is installed manually, not at startup.

The tmux copy-mode opener is intentionally unchanged, including its existing
shell-interpolation risk. Do not use it with untrusted selections.

## Verification

```bash
make test
```

Tests use disposable homes and stub external desktop/package-manager actions.
Install Python 3, Bash, Zsh, GNU Stow, jq, Neovim, and Ruff to exercise the relevant
checks; unavailable optional tools can produce skips. CI covers Linux and macOS.
Tests do not install system packages, terminate your session, alter a browser
profile, or reconfigure your running tmux server.
