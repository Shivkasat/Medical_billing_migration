"""The update flow (PLAN S6b). One run = check -> download -> verify -> ask 'safe?' -> backup -> keep the old program folder -> silent upgrade ->
health + migration check -> (on any failure) roll back the program folder and, when the database changed, the database.

Result states written to <home>\\updates\\last_update_result.json:
  up_to_date | update_available (check only) | success | deferred (not safe now; nothing changed) | failed_no_change (stopped before touching the PC)
  | rolled_back (the new version failed; the old one runs again) | rollback_failed (needs a person; the message says where the backup is) | needs_manual
Rules: ProgramData\\Medverse\\{data,config,license,backups,logs} are never written by this module (the backup is made by the app's own `db backup`, which writes to backups\\);
the updater itself writes only under <home>\\updates\\ and replaces only the program folder."""
from __future__ import annotations

import json
import re
import shutil
import time
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import net, state, disk_budget, payload_inventory
from . import verify as V
from .authenticode import AuthenticodeError


@dataclass
class Config:
    home: Path                       # ...\ProgramData\Medverse
    app_dir: Path                    # ...\Program Files\Medverse
    base_url: str                    # https://downloads.<domain>
    keys: dict                       # kid -> raw public key (V.load_public_keys)
    channel: str = "stable"
    health_timeout: float = 300.0
    health_interval: float = 2.0
    safe_wait_seconds: float = 0.0   # how long to wait for 'safe' before deferring
    min_free_factor: float = 1.3     # free disk needed = factor x size of the program folder (+ installer)

    @property
    def updates(self) -> Path:
        return self.home / "updates"


@dataclass
class Ports:
    health: object                   # .get(path) -> dict | None   (loopback JSON)
    service: object                  # .stop() / .start()
    backup: object                   # .create() -> path, .verify(path), .restore(path)
    installer: object                # .run(exe, log) -> exit code
    authenticode: object             # .verify(path) raises AuthenticodeError
    opener: object = None            # urllib opener (tests: a loopback server)
    sleep: Callable = time.sleep
    clock: Callable = time.monotonic
    disk_free: Callable = lambda p: shutil.disk_usage(p).free


class UpdateAbort(Exception):
    def __init__(self, state_: str, code: str, message: str):
        super().__init__(message)
        self.state, self.code, self.message = state_, code, message


def _rev_num(r):
    return int(r) if isinstance(r, str) and re.fullmatch(r"\d+", r) else None


def installed_info(home: Path) -> dict:
    p = Path(home) / "config" / "install.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        V.parse_version(doc["version"])
    except (OSError, ValueError, KeyError, V.UpdateError):
        raise UpdateAbort("needs_manual", "no_install_marker", "The installed version could not be read (install.json). Nothing was changed.") from None
    return doc


def _tree_size(p: Path) -> int:
    return sum(f.stat().st_size for f in Path(p).rglob("*") if f.is_file())


class Updater:
    def __init__(self, cfg: Config, ports: Ports, *, notes_cb: Callable[[str], None] | None = None,
                 progress_cb: Callable[[int, int], None] | None = None, confirm_cb: Callable[[], bool] | None = None):
        self.cfg, self.p = cfg, ports
        self.notes_cb, self.progress_cb, self.confirm_cb = notes_cb, progress_cb, confirm_cb
        self.log = state.UpdateLog(cfg.updates / state.LOG_NAME)
        self.pre_revision = None
        self.found = None

    # ── step 1 to 3 ─────────────────────────────────────────────
    def check(self) -> tuple[dict, dict]:
        """(installed marker, verified payload). Raises UpdateAbort. Changes nothing."""
        inst = installed_info(self.cfg.home)
        name = "latest-stable.json" if self.cfg.channel == "stable" else "beta.json"
        try:
            raw = net.fetch_small(f"{self.cfg.base_url.rstrip('/')}/channels/{name}", opener=self.p.opener)
            payload = V.verify_manifest_document(raw, self.cfg.keys, expected_channel=self.cfg.channel)
        except net.NetError as exc:
            raise UpdateAbort("failed_no_change", "manifest_unreachable", f"Could not read the update information ({exc.code}).") from None
        except V.UpdateError as exc:
            raise UpdateAbort("failed_no_change", f"manifest_{exc.code}", f"The update information was refused ({exc.code}).") from None
        try:
            decision = V.check_update(payload, inst["version"])
        except V.UpdateError as exc:
            st = "needs_manual" if exc.code == "installed_below_min_supported" else "failed_no_change"
            raise UpdateAbort(st, exc.code, {"not_newer": "The server offers an OLDER version than the installed one; refused.",
                                              "installed_below_min_supported": "This version is too old to update directly. Install the full installer from the website."}.get(exc.code, exc.code)) from None
        if decision == "up_to_date":
            raise UpdateAbort("up_to_date", "up_to_date", "Medverse is up to date.")
        cur_rev = (self.p.health.get("/healthz") or {}).get("database", {}).get("revision")
        self.pre_revision = cur_rev
        a, b = _rev_num(cur_rev), _rev_num(payload["db_schema_revision"])
        if a is None or b is None:
            raise UpdateAbort("failed_no_change", "db_revision_unknown", "Could not verify the database revision. Start Medverse and try again.")
        if a is not None and b is not None and a > b:
            raise UpdateAbort("failed_no_change", "db_newer_than_release", "The database is newer than this release; refused.")
        return inst, payload

    # ── the whole run ───────────────────────────────────────────
    def run(self, *, check_only: bool = False) -> dict:
        started = state.now_iso()
        res = {"state": "failed_no_change", "from_version": None, "to_version": None, "started_at": started, "rolled_back": False,
               "log_file": str(self.log.path), "message": ""}
        try:
            with state.UpdateLock(self.cfg.updates / state.LOCK_NAME):
                try:
                    self._run_locked(res, check_only)
                except UpdateAbort as exc:
                    res.update(state=exc.state, code=exc.code, message=exc.message)
        except state.Busy as exc:
            res.update(state="failed_no_change", code="busy", message=str(exc))
            self.log.event("busy"); return res          # do not overwrite the result of the run that is going on
        res["finished_at"] = state.now_iso()
        self.log.event("result", **{k: v for k, v in res.items() if k != "log_file"})
        if not check_only or res["state"] not in ("update_available", "up_to_date"):
            state.write_result(self.cfg.updates, res)
        self._update_available_file(res, check_only)
        return res

    def _update_available_file(self, res: dict, check_only: bool) -> None:
        """S6c: `check` says 'a new version exists' in updates\\available.json (never in last_update_result.json: a check must not hide a failed update).
        It is removed when the PC is up to date or an update succeeded; a failed check (no network ...) leaves it as it was."""
        st = res["state"]
        if check_only and st == "update_available" and self.found:
            state.write_available(self.cfg.updates, version=self.found["version"], installed_version=res["from_version"], channel=self.cfg.channel,
                                  notes=self.found.get("notes", ""), released_at=self.found.get("released_at"))
        elif st in ("up_to_date", "success"):
            state.clear_available(self.cfg.updates)

    def _run_locked(self, res: dict, check_only: bool) -> None:
        inst, payload = self.check()
        self.found = payload
        res.update(from_version=inst["version"], to_version=payload["version"])
        self.log.event("update_found", from_version=inst["version"], to_version=payload["version"], channel=self.cfg.channel)
        if self.notes_cb:
            self.notes_cb(payload["notes"])
        if check_only:
            raise UpdateAbort("update_available", "update_available", f"Version {payload['version']} is available.")
        exe = self._download_and_verify(payload)
        self._wait_until_safe()
        backup, snap = self._prepare_rollback(inst)
        res.update(backup_file=backup)
        self.log.event("installing", backup=backup)
        try:
            V.verify_installer_bytes(exe, payload)
            self.p.authenticode.verify(str(exe))
            code = self.p.installer.run(str(exe), str(self.cfg.updates / "installer.log"))
            self.log.event("installer_exit", code=code)
            if code != 0:
                raise RuntimeError(f"installer exit code {code}")
            ok, why = self._wait_healthy(payload["version"], payload["db_schema_revision"])
            if not ok:
                raise RuntimeError(why)
        except Exception as exc:                          # ANY failure after the backup: go back
            self.log.event("failure", reason=str(exc)[:300])
            self._rollback(res, inst, backup, snap, reason=str(exc)[:200])
            return
        res.update(state="success", message=f"Updated {inst['version']} -> {payload['version']}.")
        try:
            self._cleanup(snap)
        except OSError:
            # Housekeeping is not an installation failure after health passed.
            self.log.event("cleanup_deferred", reason="Recovery/download files remain; review on the next maintenance run.")

    # ── download ────────────────────────────────────────────────
    def _download_and_verify(self, payload: dict) -> Path:
        inst = payload["installer"]
        dest = self.cfg.updates / "downloads" / f"Medverse_Setup-{payload['version']}.exe"
        url = f"{self.cfg.base_url.rstrip('/')}/{inst['path']}"
        need = inst["size"] * 2
        self.cfg.updates.mkdir(parents=True, exist_ok=True)
        if self.p.disk_free(self.cfg.updates) < need:
            raise UpdateAbort("failed_no_change", "disk_full", "Not enough free disk space to download the update.")
        try:
            net.download(url, dest, expected_size=inst["size"], opener=self.p.opener, progress=self.progress_cb)
        except net.NetError as exc:
            raise UpdateAbort("failed_no_change", f"download_{exc.code}", f"Download failed ({exc.code}). Run the update again to continue.") from None
        try:
            V.verify_installer_bytes(dest, payload)
        except V.UpdateError as exc:
            dest.unlink(missing_ok=True)                  # never keep a file that failed its hash
            raise UpdateAbort("failed_no_change", exc.code, f"The downloaded installer is not the one that was signed ({exc.code}). It was deleted.") from None
        try:
            self.p.authenticode.verify(str(dest))
        except AuthenticodeError as exc:
            dest.unlink(missing_ok=True)
            raise UpdateAbort("failed_no_change", "authenticode", f"The installer's Windows signature was refused: {exc}") from None
        self.log.event("download_verified", file=dest.name)
        return dest

    # ── safe to update? ─────────────────────────────────────────
    def _wait_until_safe(self) -> None:
        end = self.p.clock() + self.cfg.safe_wait_seconds
        while True:
            ans = self.p.health.get("/api/update/safe")
            if ans is None:
                raise UpdateAbort("deferred", "safe_unknown", "Medverse did not answer the 'safe to update' question. Try again in a few minutes.")
            if ans.get("safe") is True and (self.confirm_cb is None or self.confirm_cb()):
                return
            if ans.get("safe") is True:
                raise UpdateAbort("deferred", "not_confirmed", "The update was postponed.")
            if self.p.clock() >= end:
                raise UpdateAbort("deferred", "not_safe", "Medverse is busy (" + ", ".join(ans.get("reasons") or ["unknown"]) + "). The update will be tried again later.")
            self.p.sleep(min(5.0, max(0.1, end - self.p.clock())))

    # ── backup + old program folder ─────────────────────────────
    def _prepare_rollback(self, inst: dict) -> tuple[str, Path]:
        app = self.cfg.app_dir
        if not app.is_dir():
            raise UpdateAbort("failed_no_change", "no_app_dir", "The program folder was not found. Nothing was changed.")
        size = _tree_size(app)
        try:
            plan = self.p.backup.capacity_plan()
            # The manifest describes compressed installer bytes, not expanded
            # program bytes. Reserve conservative expansion/recovery headroom.
            # These are estimates; runtime backup verification/rollback remain mandatory.
            installer_size = int((self.found or {}).get("installer", {}).get("size") or 0)
            expanded = max(size * 2, installer_size * 8)
            data = max(int(plan["data_bytes"]), disk_budget.MIN_RESERVE)
            disk_budget.check([
                (self.cfg.updates, size * self.cfg.min_free_factor),
                (app.parent, expanded * 2),
                (Path(tempfile.gettempdir()), expanded * 2 + installer_size),
                (Path(plan["data_dir"]), data * 2),
                (Path(plan["backup_dir"]), data * 2),
            ], self.p.disk_free)
        except (OSError, ValueError) as exc:
            raise UpdateAbort("failed_no_change", "disk_full", str(exc)) from None
        except Exception:
            raise UpdateAbort("failed_no_change", "capacity_unknown", "Storage capacity could not be verified. Nothing was stopped or changed. Use the full installer or ask support.") from None
        try:
            self.p.service.stop()
            backup = self.p.backup.create()
            self.p.backup.verify(backup)
        except Exception as exc:
            self.p.service.start()
            raise UpdateAbort("failed_no_change", "backup_failed", f"The safety backup failed ({str(exc)[:150]}). Nothing was changed.") from None
        # A new recovery set never overwrites the last known-good one mid-copy.
        snap = self.cfg.updates / "previous_app" / (inst["version"] + '-' + uuid.uuid4().hex)
        inventory_file = snap.with_name(snap.name + '.inventory.json')
        try:
            expected = payload_inventory.inventory(app)
            shutil.copytree(app, snap, symlinks=True)
            payload_inventory.verify(snap, expected)
            payload_inventory.save(inventory_file, expected)
            self._previous_install_marker = (self.cfg.home / "config" / "install.json").read_bytes()
        except (OSError, payload_inventory.InventoryError) as exc:
            shutil.rmtree(snap, ignore_errors=True)
            inventory_file.unlink(missing_ok=True)
            self.p.service.start()
            raise UpdateAbort("failed_no_change", "snapshot_failed", f"Could not keep a copy of the old program ({exc}). Nothing was changed.") from None
        self.log.event("rollback_ready", backup=backup, snapshot=str(snap))
        return backup, snap

    # ── health ──────────────────────────────────────────────────
    def _wait_healthy(self, version: str, revision: str) -> tuple[bool, str]:
        end = self.p.clock() + self.cfg.health_timeout
        last = "no answer from Medverse"
        while True:
            h = self.p.health.get("/healthz")
            if h and h.get("status") == "ok":
                try:
                    same = V.parse_version(str(h.get("version"))) == V.parse_version(version)
                except V.UpdateError:
                    same = False
                rev = (h.get("database") or {}).get("revision")
                if same and (revision is None or rev == revision):
                    return True, ""
                last = f"running version {h.get('version')!r} with database revision {rev!r}, expected {version!r} / {revision!r}"
            elif h:
                last = f"health check says {h.get('status')!r}"
            if self.p.clock() >= end:
                return False, "the new version did not become healthy: " + last
            self.p.sleep(self.cfg.health_interval)

    # ── rollback ────────────────────────────────────────────────
    def _rollback(self, res: dict, inst: dict, backup: str, snap: Path, *, reason: str) -> None:
        self.log.event("rollback_start", reason=reason)
        app = self.cfg.app_dir
        try:
            self.p.service.stop()
            expected = payload_inventory.load(snap.with_name(snap.name + '.inventory.json'))
            payload_inventory.verify(snap, expected)
            close_launcher = getattr(self.p.service, "close_launcher", None)
            if close_launcher is not None:
                close_launcher(app)
            failed = app.with_name(app.name + ".failed-update")
            if failed.exists():
                shutil.rmtree(failed)
            if app.exists():
                app.rename(failed)
            shutil.copytree(snap, app, symlinks=True)
            payload_inventory.verify(app, expected)
            # The service is stopped, so nobody writes while the safety backup goes back. Restoring is always done: after a failed upgrade the database may be
            # half migrated, and nothing was written by the shop since the backup (the installer stopped the service for the upgrade).
            self.p.backup.restore(backup)
            marker = self.cfg.home / "config" / "install.json"
            marker_tmp = marker.with_suffix(".rollback.tmp")
            marker_tmp.write_bytes(self._previous_install_marker)
            marker_tmp.replace(marker)
            self.p.service.start()
            ok, why = self._wait_healthy(inst["version"], self.pre_revision)
            if not ok:
                raise RuntimeError(why)
            shutil.rmtree(failed, ignore_errors=True)
            res.update(state="rolled_back", rolled_back=True,
                       message=f"The update to the new version failed ({reason}). Medverse {inst['version']} was put back with your data from before the update.")
        except Exception as exc:
            self.log.event("rollback_failed", reason=str(exc)[:300])
            res.update(state="rollback_failed", rolled_back=False,
                       message=f"The update failed and the automatic roll back also failed ({str(exc)[:150]}). Do not reinstall. Your safety backup: {backup}. "
                               f"The old program is in {snap}. Contact support.")

    def _cleanup(self, keep: Path) -> None:
        root = self.cfg.updates / "previous_app"
        for d in root.iterdir() if root.exists() else []:
            if d == keep or not d.is_dir() or d.is_symlink():
                continue
            # Only retire complete, verified recovery sets created by this flow.
            # Legacy or damaged sets may be the only useful support evidence.
            manifest = d.with_name(d.name + '.inventory.json')
            try:
                payload_inventory.verify(d, payload_inventory.load(manifest))
                shutil.rmtree(d)
            except (OSError, payload_inventory.InventoryError):
                self.log.event("recovery_set_preserved", snapshot=d.name)
                continue
            manifest.unlink(missing_ok=True)
        for f in (self.cfg.updates / "downloads").glob("*.exe"):
            f.unlink(missing_ok=True)
