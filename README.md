# claude-switch

Selects the Claude Code account and config by working folder. It uses one `CLAUDE_CONFIG_DIR` per profile. Each profile has its own login, settings and history. Python 3.8+, standard library only. Works on Linux, WSL, macOS and Windows.

## Install

Install with [uv](https://docs.astral.sh/uv/) (recommended) or pipx. Both put `claude-switch` (`claude-switch.exe` on Windows) on PATH.

```sh
uv tool install <path-or-git-url>       # or: pipx install <path-or-git-url>
uv tool update-shell                    # only if uv says its bin folder is not on PATH
claude-switch setup                     # adds the `claude` wrapper to your shell profile
```

`setup` edits these files:

| OS | Files |
|---|---|
| Linux / WSL / macOS | `~/.zshrc`, `~/.bashrc` (only if they exist) |
| Windows | `$PROFILE` of Windows PowerShell 5.1 and PowerShell 7 (if installed) |

Open a new shell after `setup`. On Windows, if PowerShell blocks the profile script, run once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

For development, use an editable install: `uv tool install -e .`

### Uninstall

```sh
claude-switch setup --uninstall
uv tool uninstall claude-switch         # or: pipx uninstall claude-switch
```

Config and profiles stay on disk.

## Use

```sh
claude-switch profile add work --clone default   # copies settings, skills, plugins (no login)
claude-switch run -p work -- /login              # log in once per profile

claude-switch group add clients ~/src/acme ~/src/globex   # folder group
claude-switch bind work @clients                          # group -> profile
claude-switch bind personal ~/projects                    # single folder -> profile
claude-switch use personal                                # fallback for unbound folders

claude-switch which          # profile for the current folder
claude-switch list           # all bindings
claude-switch                # interactive picker
claude                       # launches with the matching profile (needs `setup`)
claude-use [profile]         # sets the profile in the current shell only
```

Without the shell wrapper (for example in `cmd.exe`), use `claude-switch run [-p PROFILE] [-- claude args]`.

## Rules

- The longest matching folder wins. A subfolder binding overrides its parent.
- Unbound folders use the fallback profile (`default` = `~/.claude`). For `default`, `CLAUDE_CONFIG_DIR` is unset, so Claude Code uses its native locations.
- Folder matching ignores case on Windows and on WSL drive mounts (`/mnt/c/...`).
- Config is stored in `~/.config/claude-switch/config.json` (on Windows: `%USERPROFILE%\.config\claude-switch`). Set `CLAUDE_SWITCH_HOME` to change it. Logins stay in each profile's directory.
- Windows and WSL have different home folders, so each has its own config and profiles.
- `run` sends all arguments after `--` to `claude` without change. PowerShell removes a bare `--` from function arguments, so `claude ... -- x` arrives without it.
- Set `CLAUDE_SWITCH_QUIET=1` to hide the profile banner.

## Layout

```
pyproject.toml                  package metadata, entry point claude-switch -> claude_switch.cli:main
src/claude_switch/cli.py        all logic
src/claude_switch/__main__.py   python -m claude_switch
```
