"""Windows Firewall for the LAN Server (S4a, item 3). Pure command building + parsing; the installer's elevated helper runs it.

    installer_tool firewall add --port 8443 [--program "C:\\Program Files\\Medverse\\medverse_service.exe"]
    installer_tool firewall remove
    installer_tool firewall status

Rules (inbound only, never outbound, never "any"):  TCP <port> and UDP <discovery port>, profile PRIVATE only, remote scope LocalSubnet only.
So a laptop on a cafe Wi-Fi (Public profile) or a VPN peer does not see the server. If the PC's network is set to Public the rule does not apply:
`status` says so and `public_network_steps()` gives the owner the exact clicks to change the network to Private.
Nothing here ever opens the Domain or Public profile and nothing uses a program-less "allow all".
"""
from __future__ import annotations

import json
import subprocess
import sys

from app.desktop.discovery import DISCOVERY_PORT

RULE_TCP = "Medverse LAN Server (HTTPS)"
RULE_UDP = "Medverse LAN Discovery"
RULES = (RULE_TCP, RULE_UDP)


class FirewallError(RuntimeError):
    pass


def _add(name: str, proto: str, port: int, program: str | None) -> list[str]:
    cmd = ["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in", "action=allow", f"protocol={proto}", f"localport={int(port)}",
           "profile=private", "remoteip=localsubnet", "enable=yes", "edge=no"]
    if program:
        cmd.append(f"program={program}")
    return cmd


def _delete(name: str) -> list[str]:
    return ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"]


def add_commands(port: int, discovery_port: int = DISCOVERY_PORT, program: str | None = None) -> list[list[str]]:
    """Delete-then-add, so running the installer twice (upgrade) never leaves two rules or an old port behind."""
    if not (1024 <= int(port) <= 65535 and 1024 <= int(discovery_port) <= 65535):
        raise FirewallError("The ports must be between 1024 and 65535.")
    if program and any(c in program for c in '"\r\n'):
        raise FirewallError("The program path contains characters that are not allowed.")
    return [_delete(RULE_TCP), _delete(RULE_UDP), _add(RULE_TCP, "TCP", port, program), _add(RULE_UDP, "UDP", discovery_port, program)]


def remove_commands() -> list[list[str]]:
    return [_delete(n) for n in RULES]


def run_commands(cmds: list[list[str]], *, run=subprocess.run, ignore_failure_for_delete: bool = True) -> list[dict]:
    if run is subprocess.run and not sys.platform.startswith("win"):
        raise FirewallError("The Windows Firewall can only be changed on Windows.")
    out = []
    for cmd in cmds:
        r = run(cmd, capture_output=True, text=True, timeout=30)
        is_delete = "delete" in cmd
        ok = r.returncode == 0 or (is_delete and ignore_failure_for_delete)       # deleting a rule that does not exist is fine
        out.append({"rule": next((c[5:] for c in cmd if c.startswith("name=")), ""), "action": "delete" if is_delete else "add", "ok": ok})
        if not ok:
            raise FirewallError(f"netsh failed for {out[-1]['rule']!r} (exit {r.returncode}). Run the installer as Administrator.")
    return out


# ── network profile (Public / Private) ─────────────────────────────────────────

PROFILE_COMMAND = ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-NetConnectionProfile | Select-Object Name,NetworkCategory,InterfaceAlias | ConvertTo-Json -Compress"]
_CATEGORY = {0: "Public", 1: "Private", 2: "DomainAuthenticated", "Public": "Public", "Private": "Private", "DomainAuthenticated": "DomainAuthenticated"}


def parse_profiles(text: str) -> list[dict]:
    try:
        doc = json.loads(text or "[]")
    except ValueError:
        return []
    items = doc if isinstance(doc, list) else [doc]
    out = []
    for i in items:
        if isinstance(i, dict):
            out.append({"name": str(i.get("Name", "")), "interface": str(i.get("InterfaceAlias", "")), "category": _CATEGORY.get(i.get("NetworkCategory"), "Unknown")})
    return out


def public_networks(profiles: list[dict]) -> list[dict]:
    return [p for p in profiles if p["category"] == "Public"]


def public_network_steps(network_name: str = "") -> list[str]:
    who = f' "{network_name}"' if network_name else ""
    return [f"This PC's network{who} is set to PUBLIC, so the Windows Firewall hides the Medverse server from the other PCs on purpose.",
            "Windows 11: Settings > Network & internet > Wi-Fi (or Ethernet) > click your network > Network profile type > choose Private.",
            "Windows 10: Settings > Network & Internet > Wi-Fi (or Ethernet) > click your network > Network profile > choose Private.",
            "Only do this on your shop's own network, never on a public Wi-Fi. Then run the Medverse LAN check again."]


def status(*, run=subprocess.run) -> dict:
    """Which of our rules exist, and is any network Public? (Windows only; elsewhere returns {"supported": False}.)"""
    if run is subprocess.run and not sys.platform.startswith("win"):
        return {"supported": False}
    rules = {}
    for name in RULES:
        r = run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"], capture_output=True, text=True, timeout=30)
        rules[name] = r.returncode == 0 and "No rules match" not in (r.stdout or "")
    prof = run(PROFILE_COMMAND, capture_output=True, text=True, timeout=30)
    profiles = parse_profiles(prof.stdout if prof.returncode == 0 else "")
    pub = public_networks(profiles)
    return {"supported": True, "rules": rules, "networks": profiles, "public_networks": [p["name"] for p in pub],
            "steps": public_network_steps(pub[0]["name"]) if pub else []}
