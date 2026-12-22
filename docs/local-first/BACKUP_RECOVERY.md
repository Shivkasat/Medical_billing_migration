# Desktop backup and recovery

Use this guide for the managed desktop PostgreSQL service. Cloud SaaS and the
Cloudflare licence database have separate operator backup responsibilities;
these desktop endpoints are not registered in cloud mode.

## Owner workflow

Open **Settings → Backup & Recovery** on the shop server or an authorized LAN
counter. Only the owner of a dedicated single-shop installation can use full
recovery. Shared databases and databases containing platform administrators
require installation administration; a tenant owner cannot download them.
Owner history and restore selection include only snapshots of that exact shop.
Empty snapshots taken before activation, foreign shops and unclassified older
snapshots do not count as that owner's current protection.

1. Choose **Back up now**. Ordinary billing can continue during a snapshot.
2. Create a recovery key using the current owner password. Save a separate copy
   outside the shop PC. The key is not a Gmail password and is never silently
   regenerated. Losing both the PC and this key makes encrypted copies unusable.
3. Select a removable drive. The server probes the destination using its actual
   service identity. The fixed folder is `MediverseBackups`; the browser cannot
   supply arbitrary server paths. A different USB volume on the same drive letter
   is not silently accepted.
4. Make a new backup and check **local backup**, **portable bundle** and
   **external copy** results separately. A local database backup alone cannot
   protect against loss of the whole PC. Store the key separately from the USB.
5. Run **Test restore** periodically. This restores into a disposable database;
   it does not replace the live shop. Only that exact recovery point gets a
   restore-tested timestamp. Archive creation/verification is not a restore drill.

Settings shows failures, overdue state, storage use and persistent operation
history. The app also warns the owner about failed/overdue local protection or a
pending external copy. History is metadata, not a repeated full archive scan;
restore and drill recompute checksums before using an archive.
Restore preview identifies the shop, snapshot time and originating app version;
an unsupported database revision is refused. After recovery, every counter must
sign in again so old sessions and pending forms cannot silently continue against
the restored database.

## Automatic policy and storage

- The service checks every 30 minutes, including startup. A verified recovery
  point younger than 24 hours satisfies the daily interval. Nothing runs while
  the computer is off; sleep, errors and a stopped service extend the interval.
- At 03:00–03:59 **server local time**, the next weekly recovery point is created
  if seven days elapsed. It substitutes for that pass's daily backup. A weekly
  restore drill is attempted in this quiet window; owner activity takes priority.
- Keep 14 scheduled, four weekly, five pre-migration and three pre-restore
  points. Preserve the newest overall, a verified current keeper and the latest
  successfully drilled recovery point. Prejoin safety copies are not aged out.
- Owner UI allows at most 20 manual points. It does not silently delete manual
  backups. Administrator-reviewed cleanup requires a newer verified backup and
  refuses points pinned by a drill or an unfinished operation.
- External copies have a separate, conservative policy: **no automatic deletion**.
  The owner/admin reviews USB capacity and old encrypted copies after proving a
  newer copy restores. Disconnects never delete the last external recovery point.
  Manual local cleanup does not delete external copies.
- Old live databases retained after restores and updater program snapshots are
  separate storage. Review them with support; never delete an in-use recovery
  database or an unfinished update's rollback files to make space.

## Coverage and portability

The existing `BackupService` still creates full `pg_dump -Fc` archives. New
manifests inventory all non-system application tables, including tables outside
the ORM, their column definitions, deterministic row-content digests, row
counts, sequences, extensions, database locale and dependency metadata. Content
is read in bounded batches from the same exported database snapshot. Sequence
values come from the saved archive because PostgreSQL sequences are not MVCC
snapshots. Normal concurrent billing therefore does not cause a false sequence
mismatch. Schema verification covers constraints, indexes, views, routines,
triggers and related objects through the normalized schema dump.

The local dump/manifest remain in the existing protected backup directory for
migrations and fast support recovery. `.mvrecovery` files use the maintained
PyCA `cryptography` implementation of authenticated AES-256-GCM, streamed to
disk. Off-PC copies contain the encrypted full archive, its private manifest,
and a whitelisted configuration inventory:

| Item | Recovery action |
|---|---|
| Database business/operational tables and database-backed assets | Logical restore, content/catalog/schema verification |
| `secret.key` | Restore original application encryption/session identity offline |
| `db.key`, `pg_admin.key` | Protected reference for original physical cluster; fresh logical recovery keeps its freshly provisioned DB credentials |
| `medverse.env` | Protected configuration reference; review machine paths/settings before reusing |
| LAN TLS identity | Regenerate and trust the replacement machine through supported installation steps |
| Licence | Supported reactivation/rebinding; copied licence files are not a substitute |
| Gmail service-bound tokens | Reconnect Google on the replacement service identity |
| Sync device identity/numbering | Restore database identity and use existing old-backup recovery; never invent a new identity to bypass it |

Supported desktop assets currently live in database fields. Unknown installation
config files, unsupported extensions/tablespaces/routine dependencies, missing
required files, changed config during capture or failed verification prevent a
successful portable-protection result. They do not silently narrow the full
database dump. Future file-backed business assets must be added to the recovery
inventory before release. Vendor signing keys, unrelated machine files, local
backup encryption keys and mutable job state are never swept into the bundle.

Existing legacy dumps retain their explicitly limited verification status. They
are not relabelled fully inventoried or restore-tested. Support can recover
verified historical dumps using the CLI and supported migrations. The incomplete
JSON import/export endpoints return **410**, preserve data, and have no buttons
or assignable permissions in the new UI.

## Restoring the current installation

Select a verified, fully inventoried recovery point, enter the owner password,
preview the timestamp/scope, then type the exact replacement confirmation.
**Data created after that recovery point will be lost.** All LAN counters
disconnect. Owner credentials revert to those in the backup.

The supervisor handles restoration outside the HTTP request: persist maintenance,
deny new writes, stop scheduler/web/sync/email workers, check for remaining
database connections, dispose application pools, create a safety backup, restore
and verify a fresh database, swap database names atomically, migrate if required,
then restart. The prior database remains available. Failed/interrupted recovery
does not silently resume billing on restart. Operation evidence is outside the
restored database. Licence or sync recovery may still require its supported
reauthentication/rebinding flow.

## Administrator commands

Run from an **Administrator PowerShell**. Examples use the installed service
binary; source development equivalent is `python -m app.desktop` from `backend`.
Never place keys/passwords directly in shell arguments or support chat.

```powershell
$env:MEDVERSE_HOME = 'C:\ProgramData\Medverse'
$tool = 'C:\Program Files\Medverse\service\medverse_service.exe'
& $tool db list-backups
& $tool db backup --reason manual
& $tool db verify 'FULL_PATH_TO_SELECTED.dump'
& $tool db drill --file 'FULL_PATH_TO_SELECTED.dump'
```

For an approved external SSD/network destination not detected as removable:

```powershell
& $tool db backup-config --external-directory 'E:\MediverseBackups'
```

Use a genuinely independent device/storage destination, not another partition on
the same disk. The Windows service needs access; user-mapped drives/credentials
do not automatically exist in its session. Copy/read-back failures remain visible
and retry on scheduler passes. No hosted service or cloud-storage spend is enabled.

Replacement-PC recovery: install the matching/newer supported desktop release,
stop its service, retain the separately saved key file, then:

```powershell
Stop-Service Medverse
& $tool db recover-bundle --file 'E:\MediverseBackups\SELECTED.mvrecovery' --key-file 'F:\Mediverse-recovery-key.txt' --yes
if ($LASTEXITCODE -ne 0) { throw 'Recovery failed. Review support logs and retained databases before starting billing.' }
Start-Service Medverse
```

This uses only managed PostgreSQL/bootstrap roles provisioned by the installation;
`pg_dump` does not contain global PostgreSQL role definitions. It restores the
original app secret, keeps fresh cluster passwords, verifies data and migrates
the restored copy. Reconfigure/reconnect/rebind integrations as listed above.

After a failed/interrupted operation, review the actual database and business
totals with support. To acknowledge an exact recorded operation after review:

```powershell
Stop-Service Medverse
& $tool db recovery-ack --job-id 'EXACT_32_HEX_OPERATION_ID' --yes
if ($LASTEXITCODE -ne 0) { throw 'Recovery review did not pass.' }
Start-Service Medverse
```

Acknowledgement takes and drills a fresh backup before clearing that operation.
A successful explicit offline replacement supersedes older failed restores with
a recorded reference. Reviewed local cleanup:

```powershell
& $tool db backup-delete --id 'EXACT_MANUAL_BACKUP_ID_FROM_LIST' --yes
```

## Release acceptance

Reproduce the isolated source checks from the repository's `backend` directory
with the existing PostgreSQL runtime and installed Chrome. These commands create
scratch databases and browser profiles; they do not use the installed shop:

```powershell
$pgBin = (Resolve-Path 'build\pgsql-pilot-runtime\bin').Path
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$env:MEDVERSE_TEST_PG_BIN = $pgBin
& '..\.venv\Scripts\python.exe' -m pytest tests/test_desktop_recovery.py tests/test_desktop_backup_migrate.py tests/test_desktop_pg_real.py -q --basetemp "build\qa-backup-$stamp"
if ($LASTEXITCODE -ne 0) { throw 'Recovery regression failed.' }
& '..\.venv\Scripts\python.exe' -m scripts.validate_desktop_ui --work "build\qa-backup-ui-$stamp" --pg-bin $pgBin --chrome 'C:\Program Files\Google\Chrome\Application\chrome.exe'
if ($LASTEXITCODE -ne 0) { throw 'Owner recovery acceptance failed.' }
```

Build the current desktop frontend before the browser check. The dated desktop
audit evidence records the actual commands' artifacts and the candidate version.

Source tests and two isolated PostgreSQL clusters are not a physical replacement
Windows PC or a real USB service-identity test. Before claiming PC-loss protection
complete, test the shipped installer/service on a clean replacement PC, recover
using only the separately retained bundle/key, compare business totals and
attachments, test licence/sync/Gmail recovery as applicable, and record measured
recovery time. No fixed RTO or unlimited free remote storage is promised.
