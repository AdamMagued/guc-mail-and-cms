"""Register local MCP clients and store a GUC password in the system keyring."""
import argparse
import getpass
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

from guc_mail import SERVICE, credentials

CONFIGS = {
    "antigravity": (".gemini/config/mcp_config.json", ".gemini/antigravity/mcp_config.json"),
    "gemini-cli": (".gemini/settings.json",),
}
if sys.platform == "darwin":
    CONFIGS["claude-desktop"] = ("Library/Application Support/Claude/claude_desktop_config.json",)
elif sys.platform == "win32":
    CONFIGS["claude-desktop"] = (str(Path(os.environ["APPDATA"]) / "Claude/claude_desktop_config.json"),)

COMMANDS = {"claude-code": "claude", "codex": "codex"}


def register(path, entry):
    path.parent.mkdir(parents=True, exist_ok=True)
    current = json.loads(path.read_text()) if path.exists() else {}
    servers = current.setdefault("mcpServers", {})
    if servers.get(SERVICE) == entry:
        return
    if SERVICE in servers:
        raise SystemExit(f"A different {SERVICE} entry already exists in {path}.")
    servers[SERVICE] = entry
    if path.exists():
        backup = path.with_name(path.name + ".before-guc-mail")
        if not backup.exists():
            shutil.copy2(path, backup)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            json.dump(current, temp, indent=2)
            temp.write("\n")
            temp.flush()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def store_password(user, password):
    if not password or any(ord(char) < 32 for char in user + password):
        raise SystemExit("The username and password must be nonempty and contain no control characters.")
    os.environ["GUC_USERNAME"] = user
    os.environ.pop("GUC_PASSWORD", None)
    if sys.platform == "darwin":
        command = shlex.join(["add-generic-password", "-U", "-s", SERVICE, "-a", user, "-w", password])
        subprocess.run(
            ["/usr/bin/security", "-i"], input=command + "\n", text=True, capture_output=True, timeout=30,
        )
    else:
        import keyring
        from keyring.errors import KeyringError

        try:
            keyring.set_password(SERVICE, user, password)
        except KeyringError:
            raise SystemExit("Unlock or configure a system keyring, then run setup again.") from None
    if credentials()[1] != password:
        raise SystemExit("The password could not be verified in the system keyring.")


def register_command(client, username, server):
    executable = COMMANDS[client]
    get_options = ["--json"] if client == "codex" else []
    current = subprocess.run([executable, "mcp", "get", SERVICE, *get_options], capture_output=True, text=True)
    if current.returncode == 0:
        if server not in current.stdout or username not in current.stdout:
            raise SystemExit(f"A different {SERVICE} entry already exists in {client}.")
        return
    options = {
        "claude-code": ["--scope", "user", "--transport", "stdio", SERVICE, "-e", f"GUC_USERNAME={username}"],
        "codex": ["--env", f"GUC_USERNAME={username}", SERVICE],
    }
    subprocess.run([executable, "mcp", "add", *options[client], "--", sys.executable, server], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username", nargs="?")
    parser.add_argument("clients", nargs="*", metavar="CLIENT", help=", ".join((*CONFIGS, *COMMANDS)))
    parser.add_argument("--password-only", action="store_true", help="Update the stored password only")
    args = parser.parse_args()
    if args.username is None:
        args.username = input("GUC webmail username: ").strip()
        print("Clients: " + ", ".join((*CONFIGS, *COMMANDS)))
        args.clients = input("Clients to configure (separate names with spaces): ").lower().split()
    if not args.username:
        parser.error("Enter your GUC webmail username.")
    if set(args.clients) - (CONFIGS.keys() | COMMANDS.keys()):
        parser.error("Unknown client. Choose from " + ", ".join((*CONFIGS, *COMMANDS)))
    for client in args.clients:
        if client in COMMANDS and not shutil.which(COMMANDS[client]):
            parser.error(f"{COMMANDS[client]} must be installed and on PATH.")
    password = os.environ.get("GUC_PASSWORD") or getpass.getpass("GUC webmail password: ")
    store_password(args.username, password)
    if not args.password_only:
        server = str(Path(__file__).resolve().with_name("guc_mail.py"))
        entry = {"command": sys.executable, "args": [server], "env": {"GUC_USERNAME": args.username}}
        for client in args.clients:
            if client in COMMANDS:
                register_command(client, args.username, server)
                continue
            for relative in CONFIGS[client]:
                path = Path.home() / relative
                if relative == ".gemini/antigravity/mcp_config.json" and not path.exists():
                    continue
                register(path, entry)
                print(f"Registered {client}: {path}")
