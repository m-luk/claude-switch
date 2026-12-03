"""claude-switch: pick the Claude Code account/config by working folder.

Each profile = one CLAUDE_CONFIG_DIR (own login, settings, history).
Folders (or named folder groups) are bound to profiles; the longest
matching folder wins. `claude-switch run` launches claude with the right profile.
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from . import __version__

WINDOWS = os.name == "nt"
HOME = Path.home()
CFG_DIR = Path(os.environ.get("CLAUDE_SWITCH_HOME", HOME / ".config" / "claude-switch"))
CFG_FILE = CFG_DIR / "config.json"
PROFILES_ROOT = HOME / ".claude-profiles"
DEFAULT = "default"  # maps to ~/.claude
NATIVE_DIR = HOME / ".claude"
# Files copied (never credentials) when cloning a profile.
CLONE_ITEMS = ["settings.json", "CLAUDE.md", "skills", "agents", "commands", "plugins"]
SHELLS = ["bash", "zsh", "powershell"]


def load():
    if CFG_FILE.exists():
        return json.loads(CFG_FILE.read_text(encoding="utf-8"))
    return {"profiles": {DEFAULT: str(NATIVE_DIR)}, "groups": {}, "bindings": {}, "fallback": DEFAULT}


def save(cfg):
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def norm(p):
    return os.path.realpath(os.path.expanduser(p))


def die(msg):
    sys.exit(f"claude-switch: {msg}")


def need_profile(cfg, name):
    if name not in cfg["profiles"]:
        die(f"unknown profile '{name}' (see: claude-switch profile list)")


def key(p):
    """Comparison key. Windows paths and WSL drive mounts (/mnt/c/...) are case-insensitive."""
    if WINDOWS:
        return os.path.normcase(p)
    return p.lower() if p.startswith("/mnt/") and len(p) > 6 and p[6:7] == "/" else p


def under(cwd, path):
    c, p = key(cwd), key(path)
    if c == p:
        return True
    return c.startswith(p if p.endswith(os.sep) else p + os.sep)


def is_native(d):
    return key(norm(d)) == key(norm(NATIVE_DIR))


def resolve(cfg, cwd):
    """Return (profile, matched_path, source). Longest folder prefix wins."""
    rules = []  # (path, profile, source)
    for path, prof in cfg["bindings"].items():
        if path.startswith("@"):
            for g in cfg["groups"].get(path[1:], []):
                rules.append((g, prof, f"group {path[1:]}"))
        else:
            rules.append((path, prof, "folder"))
    best = None
    for path, prof, src in rules:
        if under(cwd, path):
            if best is None or len(path) > len(best[1]):
                best = (prof, path, src)
    if best and best[0] in cfg["profiles"]:
        return best
    return cfg["fallback"], None, "fallback"


def default_shell():
    if WINDOWS:
        return "powershell"
    return "zsh" if os.environ.get("SHELL", "").endswith("zsh") else "bash"


# ---------- commands ----------
def cmd_profile(a, cfg):
    if a.action != "list" and not a.name:
        die(f"profile {a.action}: name required")
    if a.action == "list":
        for n, d in cfg["profiles"].items():
            mark = "*" if n == cfg["fallback"] else " "
            print(f"{mark} {n:<16} {d}")
    elif a.action == "add":
        if a.name in cfg["profiles"]:
            die("profile exists")
        d = Path(a.dir).expanduser() if a.dir else PROFILES_ROOT / a.name
        d.mkdir(parents=True, exist_ok=True)
        if a.clone:
            need_profile(cfg, a.clone)
            src = Path(cfg["profiles"][a.clone])
            for item in CLONE_ITEMS:
                s = src / item
                if s.is_dir():
                    shutil.copytree(s, d / item, dirs_exist_ok=True)
                elif s.is_file():
                    shutil.copy2(s, d / item)
        cfg["profiles"][a.name] = str(d)
        save(cfg)
        print(f"added '{a.name}' -> {d}\nlog in: claude-switch run -p {a.name} -- /login")
    elif a.action == "remove":
        need_profile(cfg, a.name)
        if a.name == DEFAULT:
            die("cannot remove default")
        del cfg["profiles"][a.name]
        cfg["bindings"] = {k: v for k, v in cfg["bindings"].items() if v != a.name}
        if cfg["fallback"] == a.name:
            cfg["fallback"] = DEFAULT
        save(cfg)
        print(f"removed '{a.name}' (config dir left on disk)")


def cmd_bind(a, cfg):
    need_profile(cfg, a.profile)
    for t in a.targets:
        if t.startswith("@"):
            if t[1:] not in cfg["groups"]:
                die(f"unknown group '{t[1:]}'")
            k = t
        else:
            k = norm(t)
        cfg["bindings"][k] = a.profile
        print(f"{k} -> {a.profile}")
    save(cfg)


def cmd_unbind(a, cfg):
    for t in a.targets:
        k = t if t.startswith("@") else norm(t)
        if cfg["bindings"].pop(k, None) is None:
            print(f"not bound: {k}")
    save(cfg)


def cmd_group(a, cfg):
    g = cfg["groups"]
    if a.action != "list" and not a.name:
        die(f"group {a.action}: name required")
    if a.action == "list":
        for n, paths in g.items():
            print(f"@{n}")
            for p in paths:
                print(f"    {p}")
    elif a.action == "add":  # add/extend a group
        g.setdefault(a.name, [])
        for p in a.paths:
            p = norm(p)
            if p not in g[a.name]:
                g[a.name].append(p)
        save(cfg)
    elif a.action == "remove":
        if a.paths:
            drop = {key(norm(p)) for p in a.paths}
            g[a.name] = [p for p in g.get(a.name, []) if key(p) not in drop]
        else:
            g.pop(a.name, None)
            cfg["bindings"].pop("@" + a.name, None)
        save(cfg)


def cmd_list(a, cfg):
    print("Bindings (folder/group -> profile):")
    for k, v in sorted(cfg["bindings"].items()):
        print(f"  {k:<50} {v}")
    print(f"Fallback profile: {cfg['fallback']}")


def cmd_which(a, cfg):
    cwd = norm(a.dir or os.getcwd())
    prof, path, src = resolve(cfg, cwd)
    print(f"{prof}\t{cfg['profiles'][prof]}\t({src}{': ' + path if path else ''})")


def cmd_use(a, cfg):
    """Set fallback profile, or bind current folder when --here."""
    need_profile(cfg, a.profile)
    if a.here:
        k = norm(os.getcwd())
        cfg["bindings"][k] = a.profile
        print(f"{k} -> {a.profile}")
    else:
        cfg["fallback"] = a.profile
        print(f"fallback profile: {a.profile}")
    save(cfg)


def real_claude():
    """First `claude` on PATH (honours PATHEXT: claude.exe / claude.cmd on Windows), never ourselves."""
    me = Path(sys.argv[0]).resolve()
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        c = shutil.which("claude", path=d)
        if c and Path(c).resolve() != me:
            return c
    die("claude binary not found in PATH")


def run_claude(prof, args, cfg):
    d = cfg["profiles"][prof]
    Path(d).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=d, CLAUDE_SWITCH_PROFILE=prof)
    if is_native(d):
        env.pop("CLAUDE_CONFIG_DIR")  # native default location (~/.claude + ~/.claude.json)
    exe = real_claude()
    if not os.environ.get("CLAUDE_SWITCH_QUIET"):
        print(f"[claude-switch] profile: {prof}  ({d})", file=sys.stderr)
    if WINDOWS:
        # No real exec on Windows: run as child, let it own Ctrl+C, pass its exit code.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        sys.exit(subprocess.run([exe, *args], env=env).returncode)
    os.execve(exe, [exe, *args], env)


def cmd_run(argv, cfg):
    """run [-p PROFILE] [--] [claude args...]. Parsed by hand so claude flags pass through untouched."""
    prof = None
    if argv[:1] in (["-p"], ["--profile"]):
        if len(argv) < 2:
            die("run: -p needs a profile name")
        prof, argv = argv[1], argv[2:]
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if prof:
        need_profile(cfg, prof)
    else:
        prof = resolve(cfg, norm(os.getcwd()))[0]
    run_claude(prof, argv, cfg)


def cmd_pick(a, cfg):
    """Interactive menu: choose profile and what to do with the current folder."""
    names = list(cfg["profiles"])
    cwd = norm(os.getcwd())
    cur, _, _ = resolve(cfg, cwd)
    print(f"Folder: {cwd}\nActive: {cur}\n")
    for i, n in enumerate(names, 1):
        print(f"  {i}) {n}{'  <- active' if n == cur else ''}")
    try:
        prof = names[int(input("Profile #: ")) - 1]
        print("  1) launch claude now (no change)\n  2) bind this folder\n  3) bind this folder + set as fallback")
        act = input("Action #: ").strip()
    except (ValueError, IndexError, EOFError, KeyboardInterrupt):
        die("cancelled")
    if act in ("2", "3"):
        cfg["bindings"][cwd] = prof
    if act == "3":
        cfg["fallback"] = prof
    save(cfg)
    if act == "1":
        run_claude(prof, [], cfg)


SHELL_INIT = {
    "posix": r'''# claude-switch: wrap `claude` so the profile follows the working folder
claude() { command claude-switch run -- "$@"; }
claude-use() { eval "$(command claude-switch env --shell posix "$@")"; }  # export profile in this shell
''',
    "powershell": r'''# claude-switch: wrap `claude` so the profile follows the working folder
function claude { claude-switch run -- @args }
function claude-use { claude-switch env --shell powershell @args | Out-String | Invoke-Expression }
''',
}


def shell_kind(name):
    return "powershell" if name == "powershell" else "posix"


def cmd_shell_init(a, cfg):
    print(SHELL_INIT[shell_kind(a.shell or default_shell())], end="")


def cmd_env(a, cfg):
    prof = a.profile or resolve(cfg, norm(os.getcwd()))[0]
    need_profile(cfg, prof)
    d = cfg["profiles"][prof]
    if shell_kind(a.shell or default_shell()) == "powershell":
        q = lambda s: "'" + s.replace("'", "''") + "'"
        cfgdir = ("Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue" if is_native(d)
                  else f"$env:CLAUDE_CONFIG_DIR = {q(d)}")
        print(f"{cfgdir}; $env:CLAUDE_SWITCH_PROFILE = {q(prof)}")
    else:
        q = lambda s: "'" + s.replace("'", "'\\''") + "'"
        cfgdir = "unset CLAUDE_CONFIG_DIR" if is_native(d) else f"export CLAUDE_CONFIG_DIR={q(d)}"
        print(f"{cfgdir}; export CLAUDE_SWITCH_PROFILE={q(prof)}")


# ---------- setup: shell integration ----------
BEGIN, END = "# >>> claude-switch >>>", "# <<< claude-switch <<<"
RC_LINE = {
    "posix": 'eval "$(claude-switch shell-init --shell posix)"',
    "powershell": "claude-switch shell-init --shell powershell | Out-String | Invoke-Expression",
}


def powershell_profiles():
    """$PROFILE of each installed PowerShell (Windows PowerShell 5.1 and/or pwsh 7)."""
    found = []
    for exe in ("powershell", "pwsh"):
        if not shutil.which(exe):
            continue
        try:
            out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", "$PROFILE.CurrentUserCurrentHost"],
                                 capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if out and Path(out) not in found:
            found.append(Path(out))
    return found


def rc_files():
    """(file, kind, create_if_missing)"""
    if WINDOWS:
        return [(p, "powershell", True) for p in powershell_profiles()]
    return [(HOME / ".zshrc", "posix", False), (HOME / ".bashrc", "posix", False)]


def strip_block(text):
    if BEGIN in text and END in text:
        a, b = text.index(BEGIN), text.index(END) + len(END)
        return text[:a].rstrip("\n") + "\n" + text[b:].lstrip("\n")
    return text


def cmd_setup(a, cfg):
    files = rc_files()
    if not files:
        die("no shell profile found (PowerShell not on PATH?)")
    for rc, kind, create in files:
        exists = rc.exists()
        if a.uninstall:
            if exists and BEGIN in rc.read_text(encoding="utf-8"):
                rc.write_text(strip_block(rc.read_text(encoding="utf-8")), encoding="utf-8")
                print(f"cleaned {rc}")
            continue
        if not exists and not create:
            continue
        rc.parent.mkdir(parents=True, exist_ok=True)
        text = strip_block(rc.read_text(encoding="utf-8")) if exists else ""
        block = f"{BEGIN}\n{RC_LINE[kind]}\n{END}\n"
        rc.write_text((text.rstrip("\n") + "\n\n" if text.strip() else "") + block, encoding="utf-8")
        print(f"updated {rc}")
    if a.uninstall:
        print(f"Config kept in {CFG_DIR} and {PROFILES_ROOT}.")
        return
    if WINDOWS:
        print("If PowerShell blocks the profile script, run once:\n"
              "  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned")
    print("Open a new shell. Then run: claude-switch")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = load()
    if argv[:1] == ["run"]:  # bypass argparse: claude's own flags must pass through
        return cmd_run(argv[1:], cfg)

    p = argparse.ArgumentParser(prog="claude-switch", description=__doc__.split("\n")[0])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("profile", help="manage profiles")
    s.add_argument("action", choices=["list", "add", "remove"])
    s.add_argument("name", nargs="?")
    s.add_argument("--dir", help="custom config dir")
    s.add_argument("--clone", metavar="PROFILE", help="copy settings/skills (not login) from PROFILE")
    s.set_defaults(f=cmd_profile)

    s = sub.add_parser("bind", help="bind folders or @groups to a profile")
    s.add_argument("profile")
    s.add_argument("targets", nargs="+")
    s.set_defaults(f=cmd_bind)

    s = sub.add_parser("unbind", help="remove bindings")
    s.add_argument("targets", nargs="+")
    s.set_defaults(f=cmd_unbind)

    s = sub.add_parser("group", help="manage folder groups")
    s.add_argument("action", choices=["list", "add", "remove"])
    s.add_argument("name", nargs="?")
    s.add_argument("paths", nargs="*")
    s.set_defaults(f=cmd_group)

    s = sub.add_parser("list", help="show bindings")
    s.set_defaults(f=cmd_list)

    s = sub.add_parser("which", help="show profile for a folder")
    s.add_argument("dir", nargs="?")
    s.set_defaults(f=cmd_which)

    s = sub.add_parser("use", help="set fallback profile (or --here: bind cwd)")
    s.add_argument("profile")
    s.add_argument("--here", action="store_true")
    s.set_defaults(f=cmd_use)

    sub.add_parser("run", help="launch claude with the resolved profile: run [-p PROFILE] [--] [claude args]")

    s = sub.add_parser("env", help="print commands that set the profile in the current shell")
    s.add_argument("profile", nargs="?")
    s.add_argument("--shell", choices=SHELLS + ["posix"])
    s.set_defaults(f=cmd_env)

    s = sub.add_parser("shell-init", help="print shell wrapper (bash/zsh: eval; PowerShell: Invoke-Expression)")
    s.add_argument("--shell", choices=SHELLS + ["posix"])
    s.set_defaults(f=cmd_shell_init)

    s = sub.add_parser("setup", help="add (or --uninstall: remove) the wrapper in your shell profile(s)")
    s.add_argument("--uninstall", action="store_true")
    s.set_defaults(f=cmd_setup)

    s = sub.add_parser("pick", help="interactive selection")
    s.set_defaults(f=cmd_pick)

    a = p.parse_args(argv)
    if not a.cmd:
        a = p.parse_args(["pick"])
    a.f(a, cfg)
