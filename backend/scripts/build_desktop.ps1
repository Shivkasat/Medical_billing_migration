<#
.SYNOPSIS
  Build the Medverse desktop program with Nuitka in standalone folder mode.

.DESCRIPTION
  Run from the backend folder in a NORMAL PowerShell (administrator is not needed):
    powershell -ExecutionPolicy Bypass -File .\scripts\build_desktop.ps1 -Target service -Version 0.0.0-spike
  What it does, in order (it stops at the first failure):
    1  checks Windows, 64-bit Python 3.12, free disk space, a C compiler (Visual Studio 2022 Build Tools, or -Compiler mingw64)
    2  makes build\venv and installs the PINNED Nuitka (from scripts\desktop_build\manifest.py) + requirements.txt (+ requirements-desktop.txt for the launcher)
    3  stages the source into build\stage: the Super Admin / Sales Exec / Storefront / Website Manager / marketing modules are DELETED there,
       the support-handoff handler and the other Super Admin helpers are cut out, docstrings are removed, app\_build_info.py gets the version
    4  runs the release check on the staged source (must pass)
    5  runs Nuitka (the long step, 10 to 60 minutes the first time; Nuitka may ask to download a compiler helper: the script answers yes)
    6  moves the result to build\dist\<target>, optionally copies -FrontendDist into <dist>\frontend
    7  runs the release check on the build folder, with Nuitka's module list (build\nuitka\<target>-compilation-report.xml)
    2b -FrontendDist given: release check of the frontend bundle alone (fails in seconds instead of after the compile)
    8  -PgBin given and Target service: runs the smoke test of the compiled service (healthz, migrations, 404 for the panel URLs, stop)
  Never prints a secret. Writes build\build-report.txt (sizes, times, check results).

.PARAMETER Target      service | launcher | updater | all   (default service; 'updater' = medverse_updater.exe, S6c; 'all' builds the three)
.PARAMETER Version     version text, e.g. 0.0.0-spike (goes into app\_build_info.py and the exe properties)
.PARAMETER Compiler    msvc (default) | mingw64
.PARAMETER PythonExe   full path of a 64-bit Python 3.12 python.exe (default: the "py -3.12" launcher, then python on PATH)
.PARAMETER PgBin       folder with the PostgreSQL 16 programs (initdb.exe): runs the smoke test after the build
.PARAMETER FrontendDist  optional DESKTOP frontend bundle (cd frontend; npm ci; npm run build:desktop -> frontend\dist-desktop). It is checked BEFORE the long compile (no Super Admin / Sales Exec / storefront pages, no source maps, minified, desktop marker), copied to <dist>\frontend, and checked again with the whole folder. The normal frontend\dist (cloud bundle) is refused.
.PARAMETER DistRoot    directory for the service, launcher and updater outputs (default build\dist, relative paths resolve from backend)
.PARAMETER Jobs        parallel C compile jobs (default: all cores)
.PARAMETER Clean       delete build\ first
#>
param(
    [ValidateSet('service', 'launcher', 'updater', 'all')][string]$Target = 'service',
    [string]$Version = '0.0.0-spike',
    [ValidateSet('msvc', 'mingw64')][string]$Compiler = 'msvc',
    [string]$PythonExe,
    [string]$PgBin,
    [string]$FrontendDist,
    [string]$DistRoot,
    [int]$Jobs = 0,
    [switch]$Production,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$backend = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build   = Join-Path $backend 'build'
if (-not $DistRoot) { $DistRoot = Join-Path $build 'dist' }
$report  = Join-Path $build 'build-report.txt'
$lines   = New-Object System.Collections.ArrayList

function Say([string]$Text) { Write-Host $Text; [void]$lines.Add($Text) }
function Fail([string]$Text) { Write-Host "STOP: $Text" -ForegroundColor Red; [void]$lines.Add("STOP: $Text"); Save-Report; exit 1 }
function Save-Report { if (Test-Path $build) { Set-Content -Path $report -Value $lines -Encoding UTF8 } }
function Step([string]$Title) { Say ''; Say "=== $Title" }

Set-Location $backend
$DistRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DistRoot)
if (-not (Test-Path (Join-Path $backend 'app\main.py'))) { Fail "Run this from the backend folder (app\main.py not found in $backend)." }
if ($env:OS -ne 'Windows_NT') { Fail 'This script is for Windows. (On Linux use: python -m scripts.desktop_build plan --platform linux)' }
if ($Clean -and (Test-Path $build)) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Force -Path $build | Out-Null

# 1 --- preconditions
Step '1. checks'
if (-not $PythonExe) {
    $found = $null
    try { $found = (& py -3.12 -c 'import sys; print(sys.executable)' 2>$null) } catch { }
    if (-not $found) { try { $found = (& python -c 'import sys; print(sys.executable)' 2>$null) } catch { } }
    $PythonExe = $found
}
if (-not $PythonExe -or -not (Test-Path $PythonExe)) { Fail 'No Python found. Install 64-bit Python 3.12 from python.org (for all users) or pass -PythonExe.' }
$pyInfo = (& $PythonExe -c 'import sys,struct; print(''%d.%d %d'' % (sys.version_info[0], sys.version_info[1], struct.calcsize(''P'')*8))').Trim()
Say "Python: $PythonExe ($pyInfo)"
if ($pyInfo -ne '3.12 64') { Fail "Need 64-bit Python 3.12 (found '$pyInfo'). Nuitka is pinned and tested against 3.12 only." }
if ($PgBin) {
    if (-not (Test-Path -LiteralPath (Join-Path $PgBin 'initdb.exe') -PathType Leaf)) { Fail "No initdb.exe found in -PgBin '$PgBin'." }
    $PgBin = (Resolve-Path -LiteralPath $PgBin).Path
}
$free = ([System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($backend))).AvailableFreeSpace
Say ("Free disk space: {0:N1} GB" -f ($free / 1GB))
if ($free -lt 6GB) { Fail 'Less than 6 GB free on the drive of the project. The build folder needs about 3 GB.' }
if ($Compiler -eq 'msvc') {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $vs = $null
    if (Test-Path $vswhere) { $vs = (& $vswhere -latest -products * -version '[17.0,)' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath) }
    if (-not $vs) { Fail 'Visual Studio 2022 or later with the "Desktop development with C++" workload was not found. Install it or run again with -Compiler mingw64 (Nuitka then downloads its own compiler).' }
    Say "Visual Studio: $vs"
} else { Say 'Compiler: mingw64 (Nuitka downloads it on first use)' }

# 2 --- build environment
Step '2. build environment (build\venv)'
$venv = Join-Path $build 'venv'
$py   = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) { & $PythonExe -m venv $venv; if ($LASTEXITCODE -ne 0) { Fail 'python -m venv failed.' } }
$pin = (& $py -c "import sys; sys.path.insert(0, r'$backend'); from scripts.desktop_build import manifest as M; print(M.NUITKA_VERSION)").Trim()
Say "Nuitka pin: $pin"
& $py -m pip install --disable-pip-version-check -q --upgrade pip
& $py -m pip install --disable-pip-version-check -q "nuitka==$pin" zstandard ordered-set -r requirements.txt
if ($LASTEXITCODE -ne 0) { Fail 'pip install failed (see the lines above).' }
$targets = if ($Target -eq 'all') { @('service', 'launcher', 'updater') } else { @($Target) }
if ($Production -and ($targets -contains 'service') -and -not $PgBin) { Fail 'Production service builds require -PgBin for protected Windows-service acceptance.' }
if ($targets -contains 'launcher') {
    & $py -m pip install --disable-pip-version-check -q -r requirements-desktop.txt
    if ($LASTEXITCODE -ne 0) { Fail 'pip install of requirements-desktop.txt failed.' }
}
$nv = (& $py -m nuitka --version 2>&1 | Select-Object -First 1)
Say "Nuitka installed: $nv"

# 2b --- frontend bundle: fail now, not after an hour of compiling
if ($FrontendDist) {
    Step '2b. release check of the frontend bundle'
    if (-not (Test-Path $FrontendDist)) { Fail "-FrontendDist $FrontendDist does not exist. Build it first: cd frontend; npm ci; npm run build:desktop (output: frontend\dist-desktop)." }
    $feOut = & $py -m scripts.desktop_build check --frontend $FrontendDist --quiet 2>&1
    $feExit = $LASTEXITCODE
    $feOut | ForEach-Object { Say $_ }
    Set-Content -Path (Join-Path $build 'release-check-frontend.txt') -Value $feOut -Encoding UTF8
    if ($feExit -ne 0) { Fail 'the frontend bundle is not a clean desktop bundle (see the lines above). Use frontend\dist-desktop from npm run build:desktop, not frontend\dist. Nothing was compiled.' }
}

# 3 + 4 --- stage + check the staged source
Step '3. stage the source (panel code is removed here)'
$stage = Join-Path $build 'stage'
$stageExtra = @()
if ($targets -contains 'updater') { $stageExtra = @('--require-updater') }   # S6c: updater\medverse_updater is copied into the stage
if ($Production) { $stageExtra += '--production' }
& $py -m scripts.desktop_build stage --backend . --out $stage --version $Version @stageExtra 2>&1 | ForEach-Object { Say $_ }
if ($LASTEXITCODE -ne 0) { Fail 'staging failed.' }
Step '4. release check of the staged source'
& $py -m scripts.desktop_build check --stage $stage --quiet 2>&1 | ForEach-Object { Say $_ }
if ($LASTEXITCODE -ne 0) { Fail 'the staged source holds Super Admin / Sales Exec code (see the lines above). Nothing was compiled.' }

# 5..7 --- per target
foreach ($t in $targets) {
    Step "5. Nuitka, target $t"
    $out = Join-Path $build 'nuitka'
    $rep = Join-Path $out "$t-compilation-report.xml"
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $icon = Join-Path (Split-Path -Parent $backend) 'installer\branding\medverse.ico'
    $planArgs = @('-m', 'scripts.desktop_build', 'plan', '--json', '--target', $t, '--stage', $stage, '--out', $out, '--version', $Version, '--compiler', $Compiler, '--icon', $icon)
    if ($Jobs -gt 0) { $planArgs += @('--jobs', "$Jobs") }
    $json = (& $py @planArgs) -join ''
    [string[]]$nuitkaArgs = ConvertFrom-Json -InputObject ($json -join "`n")
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    Push-Location $stage                     # compile from the staged folder so no path of the repository is baked in
    try { & $py -m nuitka @nuitkaArgs } finally { Pop-Location }
    $nuitkaExit = $LASTEXITCODE
    $sw.Stop()
    Say ("Nuitka exit code {0}, {1:N1} minutes" -f $nuitkaExit, $sw.Elapsed.TotalMinutes)
    if ($nuitkaExit -ne 0) { Fail "Nuitka failed for target $t (exit $nuitkaExit). Bring back the last 60 lines above." }

    $entry = @{ service = 'entry_service.dist'; launcher = 'entry_launcher.dist'; updater = 'entry_updater.dist' }[$t]
    $dist  = Join-Path $DistRoot $t
    if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
    New-Item -ItemType Directory -Force -Path (Split-Path $dist) | Out-Null
    Move-Item -Path (Join-Path $out $entry) -Destination $dist
    if ($t -eq 'service') {
        # Alembic loads these scripts by path. Nuitka's data-directory option skips Python files.
        $migrationDist = Join-Path $dist 'alembic'
        $revisionDist = Join-Path $migrationDist 'versions'
        New-Item -ItemType Directory -Force -Path $revisionDist | Out-Null
        Copy-Item -LiteralPath (Join-Path $stage 'alembic/env.py') -Destination $migrationDist
        Copy-Item -Path (Join-Path $stage 'alembic/versions/*.py') -Destination $revisionDist
    }
    if ($FrontendDist -and $t -eq 'service') {
        if (-not (Test-Path $FrontendDist)) { Fail "-FrontendDist $FrontendDist does not exist." }
        Copy-Item -Recurse -Force $FrontendDist (Join-Path $dist 'frontend')
        Say "Frontend copied from $FrontendDist"
    }
    $exeName = @{ service = 'medverse_service.exe'; launcher = 'medverse_launcher.exe'; updater = 'medverse_updater.exe' }[$t]
    $exe = Join-Path $dist $exeName
    if (-not (Test-Path $exe)) { Fail "$exeName is not in $dist." }
    if ($Production) {
        $catalogArgs = @('-m','scripts.desktop_build','catalog','--dist',$dist,'--role',$t,'--version',$Version)
        if ($t -eq 'service') { $catalogArgs += @('--pg-root',(Split-Path -Parent $PgBin),'--winsw','C:\Tools\WinSW-x64.exe') }
        & $py @catalogArgs
        if ($LASTEXITCODE -ne 0) { Fail "Signed release catalogue failed for $t; do not distribute this build." }
    }
    $files = @(Get-ChildItem -Recurse -File $dist)
    $size  = ($files | Measure-Object Length -Sum).Sum
    Say ("{0}: {1:N1} MB program, {2:N0} MB folder, {3} files" -f $exeName, ((Get-Item $exe).Length / 1MB), ($size / 1MB), $files.Count)

    Step "7. release check of $dist"
    $checkExtra = @()
    if ($Production) { $checkExtra += '--production' }
    $checkOut = & $py -m scripts.desktop_build check $dist --report $rep --role $t @checkExtra 2>&1
    $checkExit = $LASTEXITCODE
    $checkOut | ForEach-Object { Say $_ }
    Set-Content -Path (Join-Path $build "release-check-$t.txt") -Value $checkOut -Encoding UTF8
    if ($checkExit -ne 0) { Fail "release check FAILED for $t. This build must not be given to anyone." }
}

# 8 --- smoke test
if ($PgBin -and ($targets -contains 'service')) {
    Step '8. smoke test of the compiled service'
    if ($Production) {
        # Production binaries must reject user-writable execution/data trees.
        # Compile unprivileged; elevate only the isolated protected QA fixture.
        $qaScript = (Resolve-Path (Join-Path $backend '../scripts/validate-native-service.ps1')).Path
        $qaReport = Join-Path $build ('native-production-' + [guid]::NewGuid().ToString('N') + '.json')
        $qaArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + $qaScript + '" -DistRoot "' + $DistRoot + '" -PgRoot "' + (Split-Path -Parent $PgBin) + '" -Version "' + $Version + '" -ReportPath "' + $qaReport + '"'
        Say 'Windows UAC approval is needed for an isolated QA service; the installed shop is not used.'
        try { $qa = Start-Process powershell.exe -ArgumentList $qaArgs -Verb RunAs -WindowStyle Normal -PassThru -Wait } catch { Fail 'Protected QA did not start. Approve the Windows UAC prompt and rerun validation; do not distribute this candidate yet.' }
        if ($qa.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $qaReport)) { Fail 'Protected Windows-service acceptance failed or was cancelled.' }
        $acceptance = Get-Content -LiteralPath $qaReport -Raw | ConvertFrom-Json
        if (-not $acceptance.ok -or -not $acceptance.service_removed) { Fail "Protected Windows-service acceptance failed; see $qaReport" }
        Say "PASS protected production service acceptance: $qaReport"
    } else {
        $smokeReport = Join-Path $build 'smoke-report.txt'
        & $py -m scripts.desktop_build smoke --dist (Join-Path $DistRoot 'service') --pg-bin $PgBin --expect-version $Version --report $smokeReport 2>&1 | ForEach-Object { Say $_ }
        if ($LASTEXITCODE -ne 0) { Fail 'the smoke test failed (see FAIL lines above).' }
    }
} elseif ($targets -contains 'service') {
    Say ''; Say 'Smoke test skipped (no -PgBin).'
}

Step 'Done'
Say "Build report: $report"
Save-Report
exit 0
