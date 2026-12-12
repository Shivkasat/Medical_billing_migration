"""The one command. Steps that really run on Linux (preflight, manifest, SHA-256, signature, layout, report) and steps that run only on
Windows (frontend via npm is possible anywhere, Nuitka, Inno Setup, Authenticode). On Linux the Windows steps are replaced by a FAKE
placeholder installer that carries a big 'FAKE - DO NOT UPLOAD' mark, a marker file and fake=true in the signed manifest; the upload
script refuses all three, each on its own."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import guard, signing
from . import manifest as M
from . import update_verify as V

REPO = signing.REPO_ROOT
BANNER = "FAKE - DO NOT UPLOAD"


@dataclass
class Step:
    name: str
    where: str                 # "linux-real" | "windows-only"
    status: str = "PENDING"    # RAN | NOT RUN | FAKE | FAILED
    detail: str = ""


@dataclass
class Report:
    steps: list[Step] = field(default_factory=list)

    def add(self, name: str, where: str, status: str, detail: str = "") -> None:
        self.steps.append(Step(name, where, status, detail))

    def as_dict(self) -> dict:
        return {"steps": [s.__dict__ for s in self.steps]}


def fake_installer_bytes(version: str) -> bytes:
    line = f"{BANNER} - placeholder for Medverse_Setup.exe v{version}, built on a machine that cannot run Inno Setup.\n"
    return (line * 40).encode("ascii")


def _run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=str(cwd), check=True)


def finalize_release(out: Path, installer: Path, *, version: str, channel: str, min_supported: str, notes: str,
                     key, kid: str, fake: bool, public_b64: str | None = None, repo: Path = REPO,
                     report: Report | None = None, updater_version: str | None = None,
                     production_licensing: bool = False) -> dict:
    """Layout + SHA-256 + manifest + signature. Everything here is real on every OS."""
    report = report or Report()
    out = Path(out)
    rel = out / "releases" / f"v{version}"
    if rel.exists():
        raise FileExistsError(f"{rel} already exists: a released version is never rebuilt in place (use a new version or a new out folder)")
    rel.mkdir(parents=True)
    shutil.copyfile(installer, rel / M.INSTALLER_NAME)
    exe = rel / M.INSTALLER_NAME
    head = M.alembic_head(repo / "backend" / "alembic" / "versions")
    authenticode = "not_run" if fake else ("signed" if guard.has_pe_certificate_table(exe) else "unsigned")
    payload = M.build_payload(version=version, channel=channel, min_supported_version=min_supported, db_schema_revision=head,
                              notes=notes, installer=exe, fake=fake, authenticode=authenticode, updater_version=updater_version)
    payload["production_licensing"] = production_licensing and not fake
    doc = signing.sign_payload(payload, key, kid)
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    (rel / "manifest.json").write_text(text, encoding="utf-8")
    chan = {"stable": "channels/latest-stable.json", "beta": "channels/beta.json"}[channel]
    (out / chan).parent.mkdir(parents=True, exist_ok=True)
    (out / chan).write_text(text, encoding="utf-8")
    (out / "Medverse_Setup.sha256.txt").write_text(f"{payload['installer']['sha256']}  {M.INSTALLER_NAME}\n", encoding="ascii")
    report.add("layout + SHA-256 + manifest + Ed25519 signature", "linux-real", "RAN", f"{M.INSTALLER_NAME} {payload['installer']['size']} bytes, sha256 {payload['installer']['sha256'][:16]}..., alembic head {head}")
    if fake:
        (out / "FAKE_DO_NOT_UPLOAD.txt").write_text(f"{BANNER}\nThis folder was made by a dry run without Windows. The installer is a text placeholder.\n")
        if public_b64:
            (out / "FAKE_public_key.json").write_text(json.dumps({"purpose": "update", "keys": [{"kid": kid, "alg": "Ed25519", "public_key_b64": public_b64, "status": "active"}]}, indent=2))
    (out / "release_report.json").write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
    return payload


def build(*, out: Path, version: str, channel: str, min_supported: str, notes: str, key, kid: str, public_b64: str | None = None,
          fake_windows: bool = False, windows: dict | None = None, repo: Path = REPO, system: str | None = None) -> Report:
    system = system or platform.system()
    report = Report()
    production = False
    V.parse_version(version)
    if not notes.strip():
        raise ValueError("release notes are required")
    head = M.alembic_head(repo / "backend" / "alembic" / "versions")
    report.add("preflight (version, notes, Alembic head)", "linux-real", "RAN", f"head {head}")
    if system == "Windows" and not fake_windows:
        w = windows or {}
        for need in ("pg_dist", "winsw", "update_base_url", "trusted_thumbprints", "license_server_url"):     # the last two: an installer that cannot update must not be built (S6c)
            if not w.get(need):
                raise ValueError(f"--{need.replace('_', '-')} is required on Windows")
        ps = ["powershell", "-ExecutionPolicy", "Bypass", "-File"]
        backend = repo / "backend"
        dist = backend / "build" / "dist"
        service_dist = w.get("service_dist") or str(dist / "service")
        launcher_dist = w.get("launcher_dist") or str(dist / "launcher")
        updater_dist = w.get("updater_dist") or str(dist / "updater")
        if not w.get("skip_frontend"):
            _run(["npm", "ci"], repo / "frontend")
            _run(["npm", "run", "build:desktop"], repo / "frontend")
            report.add("frontend desktop bundle", "windows-only", "RAN")
        production = channel == "stable" or (w.get("update_channel") or "stable") == "stable"
        if production and w.get("nuitka_done"):
            raise ValueError("Stable releases must compile an audited production build. Remove --nuitka-done.")
        if not w.get("nuitka_done"):
            for target in ("service", "launcher", "updater"):
                cmd = ps + [str(backend / "scripts" / "build_desktop.ps1"), "-Target", target, "-Version", version]
                if production:
                    cmd.append("-Production")
                if target == "service":
                    cmd += ["-FrontendDist", str(repo / "frontend" / "dist-desktop")]
                    if production:
                        cmd += ["-PgBin", str((repo / w["pg_dist"]).resolve() / "bin")]
                _run(cmd, backend)
            report.add("Nuitka service + launcher + updater", "windows-only", "RAN")
        else:
            report.add("Nuitka service + launcher + updater", "windows-only", "NOT RUN", "--nuitka-done: the folders you pass were built earlier by you")
        outdir = out / "_installer_work"
        _run(ps + [str(repo / "installer" / "build_installer.ps1"), "-Version", version, "-ServiceDist", service_dist, "-LauncherDist", launcher_dist,
                   "-UpdaterDist", updater_dist, "-UpdateBaseUrl", w["update_base_url"], "-LicenseServerUrl", w["license_server_url"], "-TrustedThumbprints", w["trusted_thumbprints"],
                   "-UpdateChannel", w.get("update_channel") or "stable",
                   "-PgDist", w["pg_dist"], "-WinSwExe", w["winsw"], "-OutDir", str(outdir)], repo)
        report.add("Inno Setup compile + Authenticode signing", "windows-only", "RAN")
        installer, fake = outdir / M.INSTALLER_NAME, False
    elif fake_windows:
        for n in ("frontend desktop bundle", "Nuitka service + launcher + updater", "Inno Setup compile", "Authenticode signing (signtool)"):
            report.add(n, "windows-only", "NOT RUN", "needs Windows")
        work = Path(out) / "_fake_work"
        work.mkdir(parents=True, exist_ok=True)
        installer, fake = work / M.INSTALLER_NAME, True
        installer.write_bytes(fake_installer_bytes(version))
        report.add("FAKE placeholder installer", "linux-real", "FAKE", BANNER)
    else:
        raise RuntimeError("The Windows steps (Nuitka, Inno Setup, signtool) cannot run on this machine. For a dry run use --fake-windows.")
    payload = finalize_release(out, installer, version=version, channel=channel, min_supported=min_supported, notes=notes, key=key, kid=kid,
                               fake=fake, public_b64=public_b64, repo=repo, report=report, updater_version=version,
                               production_licensing=production)
    shutil.rmtree(Path(out) / ("_fake_work" if fake else "_installer_work"), ignore_errors=True)
    (Path(out) / "release_report.json").write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
    return report
