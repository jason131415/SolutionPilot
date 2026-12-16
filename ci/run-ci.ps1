# Sprint 27 T3 — one-shot local CI pipeline for SolutionPilot (Windows/PowerShell).
# Sprint 31 (5a-5d) — removed the machine-specific hardcoding.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1                  # full
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1 -SkipBaseline    # skip DB baseline check
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1 -ResetBaseline   # re-record the DB baseline
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1 -FrontendOnly    # tsc + eslint + build
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1 -BackendOnly     # pytest only
#   powershell -ExecutionPolicy Bypass -File ci\run-ci.ps1 -BaselineOnly    # dev DB residue check only
#
# Steps: backend pytest (junit) -> frontend tsc -> frontend eslint -> frontend
# production build -> dev DB residue check. Fails (exit 1) if any gate fails.
#
# All artifacts go to .tmp/ci/ (gitignored). The script used to write into
# docs/acceptance-2026-09-10-sprint27/ — a path belonging to one Sprint's
# acceptance evidence, which a general-purpose script has no business owning.

param(
    [switch]$FrontendOnly,
    [switch]$BackendOnly,
    [switch]$BaselineOnly,
    [switch]$SkipBaseline,
    [switch]$ResetBaseline
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
# 5b: CI artifacts are build output, not Sprint evidence — keep them in .tmp/.
$ciDir = Join-Path $root ".tmp\ci"
$junit = Join-Path $ciDir "junit_ci.xml"
$report = Join-Path $ciDir "ci-run-report.md"
$pytestLog = Join-Path $ciDir "pytest.log"
# 5a: the DB baseline is machine state, not source — recorded once, then compared.
$baselineFile = Join-Path $root ".tmp\db_baseline.json"

# 5c: SECRET_KEY / INITIAL_ADMIN_* used to be exported here. Since Sprint 31
# core/config.py resolves .env from __file__ rather than the CWD, running pytest
# from backend/ picks up the repo-root .env on its own. Hardcoding a test secret
# in a committed script was also exactly what §7 forbids; CI still injects its
# own values via the workflow env block.

$results = @()  # @{ step = ...; ok = $true/$false; detail = ... }
$sw = [System.Diagnostics.Stopwatch]::StartNew()

function Add-Result($step, $ok, $detail) {
    $script:results += @{ step = $step; ok = $ok; detail = $detail }
    Write-Host ("[{0}] {1} :: {2}" -f ($(if ($ok) { "PASS" } else { "FAIL" })), $step, $detail)
}

function Invoke-Native {
    # PowerShell 5.1 promotes *any* native stderr line to a terminating error
    # while $ErrorActionPreference is 'Stop', so a tool that merely prints a
    # warning aborts the run (pip-audit's venv-redirect notice did exactly
    # that). Relax the preference for the duration of the call and report the
    # real exit code instead — which is what every caller here actually checks.
    param([string]$Exe, [string[]]$Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $Exe @Arguments 2>&1
        return [pscustomobject]@{ Output = @($out); ExitCode = $LASTEXITCODE }
    } finally {
        $ErrorActionPreference = $prev
    }
}

New-Item -ItemType Directory -Force $ciDir | Out-Null

if (-not $FrontendOnly -and -not $BaselineOnly) {
    # ---- backend lint (Sprint 31, 4a) -----------------------------------------
    # Runs before pytest so a lint break is reported in seconds. Mirrors the
    # remote gate in .github/workflows/ci.yml.
    $t0 = Get-Date
    Push-Location $backend
    try {
        $lintOut = & .\.venv\Scripts\python.exe -m ruff check app tests 2>&1
        $lintExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    Add-Result "backend lint (ruff)" ($lintExit -eq 0) "exit=$lintExit ($([int]($t1-$t0).TotalSeconds)s)"
    if ($lintExit -ne 0) { $lintOut | Select-Object -First 15 | ForEach-Object { Write-Host "  $_" } }

    # ---- backend dependency audit (Sprint 31, 4c) — ADVISORY, never fails ----
    # Mirrors the `continue-on-error: true` step in ci.yml. Exit code is ignored
    # on purpose so a future finding reports honestly instead of forcing the gate
    # off. (The original pypdf finding was fixed in Sprint 32; audit is clean.)
    $t0 = Get-Date
    $auditOut = @()
    Push-Location $backend
    try {
        $auditRes = Invoke-Native ".\.venv\Scripts\python.exe" @("-m", "pip_audit", "-r", "requirements.txt", "--progress-spinner", "off")
        $auditOut = $auditRes.Output
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    # The 3rd column must look like an advisory id (PYSEC-/CVE-/GHSA-…) — a plain
    # four-column match also picks up the table's own "Name Version ID Fix"
    # header and separator rows, which then showed up as fake package names.
    $auditRows = @($auditOut | Where-Object { "$_" -match '^[A-Za-z0-9_.\-]+\s+\S+\s+[A-Z][A-Z0-9]*-\S+\s+\S+' })
    $auditPkgs = @($auditRows | ForEach-Object { ($_ -split '\s+')[0] } | Sort-Object -Unique)
    Add-Result "backend deps audit (advisory)" $true "$($auditRows.Count) advisories across $($auditPkgs.Count) package(s): $($auditPkgs -join ', ') - non-blocking, see CLAUDE.md §9 ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- backend type check (Sprint 31, 4b → Sprint 45: BLOCKING) ------------
    # mypy hit 0 errors in Sprint 43 (149 → 90 → 48 → 22 → 10 → 5 → 0 over
    # S37C–S43), so this gate now fails the run when any type error appears.
    # Config lives in backend/pyproject.toml.
    $t0 = Get-Date
    $mypyOut = @()
    Push-Location $backend
    try {
        $mypyRes = Invoke-Native ".\.venv\Scripts\python.exe" @("-m", "mypy", "app")
        $mypyOut = $mypyRes.Output
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    $mypySummary = @($mypyOut | Where-Object { "$_" -match '^Found \d+ error' } | Select-Object -Last 1)
    if (-not $mypySummary) { $mypySummary = @($mypyOut | Where-Object { "$_" -match 'Success|error' } | Select-Object -Last 1) }
    $mypyOk = ($mypySummary -match 'Success')
    Add-Result "backend type check" $mypyOk "$(if ($mypySummary) { "$mypySummary".Trim() } else { 'no summary line' }) ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- backend regression --------------------------------------------------
    $t0 = Get-Date
    Push-Location $backend
    try {
        # 5d: the old version sent every byte to $null, so a failing pytest gave
        # you "exit=1" and nothing else. Capture it instead, and surface the tail
        # on failure.
        & .\.venv\Scripts\python.exe -m pytest -q -p no:warnings --junitxml=$junit *> $pytestLog
        $pytestExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    if ($pytestExit -eq 0 -and (Test-Path $junit)) {
        $line = Select-String -Path $junit -Pattern '<testsuite name="pytest"' | Select-Object -First 1
        $tests = "0"; $errors = "1"; $failures = "1"; $skipped = "0"
        if ($line.Line -match 'tests="(\d+)"') { $tests = $matches[1] }
        if ($line.Line -match 'errors="(\d+)"') { $errors = $matches[1] }
        if ($line.Line -match 'failures="(\d+)"') { $failures = $matches[1] }
        if ($line.Line -match 'skipped="(\d+)"') { $skipped = $matches[1] }
        if ($line) {
            $ok = ($failures -eq "0" -and $errors -eq "0")
            Add-Result "backend pytest" $ok "tests=$tests errors=$errors failures=$failures skipped=$skipped ($([int]($t1-$t0).TotalSeconds)s)"
        } else {
            Add-Result "backend pytest" $false "junit written but unparseable"
        }
    } else {
        Add-Result "backend pytest" $false "pytest exit=$pytestExit — see .tmp\ci\pytest.log"
        if (Test-Path $pytestLog) {
            Write-Host "---- last 30 lines of pytest.log ----"
            Get-Content $pytestLog -Tail 30 | ForEach-Object { Write-Host "  $_" }
            Write-Host "-------------------------------------"
        }
    }
}

if (-not $BackendOnly -and -not $BaselineOnly) {
    # ---- frontend tsc ---------------------------------------------------------
    $t0 = Get-Date
    Push-Location $frontend
    try {
        $null = & npx tsc --noEmit 2>&1
        $tscExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    Add-Result "frontend tsc" ($tscExit -eq 0) "exit=$tscExit ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- frontend eslint ------------------------------------------------------
    $t0 = Get-Date
    Push-Location $frontend
    try {
        $null = & npx eslint src --max-warnings 0 2>&1
        $eslintExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    Add-Result "frontend eslint" ($eslintExit -eq 0) "exit=$eslintExit ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- frontend unit tests (Sprint 58, P2-25) --------------------------------
    # vitest：lib 纯逻辑 + 组件冒烟（jsdom），不依赖 live 栈。
    # E2E（Playwright, e2e/）需要 live 栈 + 本机 Edge，本地 `npm run test:e2e` 执行。
    $t0 = Get-Date
    Push-Location $frontend
    try {
        $null = & npx vitest run --reporter=basic 2>&1
        $vitestExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    Add-Result "frontend vitest" ($vitestExit -eq 0) "exit=$vitestExit ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- frontend production build (Sprint 31, 4d) ----------------------------
    $t0 = Get-Date
    Push-Location $frontend
    try {
        $null = & npm run build 2>&1
        $buildExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    Add-Result "frontend build" ($buildExit -eq 0) "exit=$buildExit ($([int]($t1-$t0).TotalSeconds)s)"

    # ---- frontend dependency audit (Sprint 31, 4c) — ADVISORY, never fails ---
    $t0 = Get-Date
    $npmAuditOut = @()
    Push-Location $frontend
    try {
        # --registry is pinned deliberately: this host's npm resolved to a mirror
        # that does not implement /-/npm/v1/security/advisories/bulk, and the
        # failed lookup was indistinguishable from a clean result in the summary
        # line. A security check that cannot run must never read as "passed".
        $npmRes = Invoke-Native "npm" @("audit", "--audit-level=high", "--registry=https://registry.npmjs.org")
        $npmAuditOut = $npmRes.Output
    } finally {
        Pop-Location
    }
    $t1 = Get-Date
    $npmLines = @($npmAuditOut | ForEach-Object { "$_".Trim() } | Where-Object { $_ -ne "" })
    if ($npmLines.Count -eq 0) {
        $npmSummary = "no output (exit=$($npmRes.ExitCode))"
    } elseif ($npmRes.ExitCode -eq 0) {
        $npmSummary = $npmLines[-1]
    } else {
        $npmSummary = "UNAVAILABLE (exit=$($npmRes.ExitCode)): $($npmLines[-1])"
    }
    Add-Result "frontend deps audit (advisory)" $true "$npmSummary - non-blocking ($([int]($t1-$t0).TotalSeconds)s)"
}

if (-not $FrontendOnly -and -not $BackendOnly -and -not $SkipBaseline) {
    # ---- dev DB residue check (also the only step under -BaselineOnly) ---------
    # Sprint 27 workbuddy P2-1: some hosts only ship the legacy `docker-compose`
    # binary; probe which one exists and use it.
    try {
        $null = & docker compose version 2>&1
        $usePlugin = ($LASTEXITCODE -eq 0)
    } catch {
        $usePlugin = $false
    }
    if ($usePlugin) {
        $composeCmd = "docker"
        $composePre = @("compose")
    } else {
        Write-Host "[info] 'docker compose' unavailable on this host; falling back to docker-compose"
        $composeCmd = "docker-compose"
        $composePre = @()
    }
    # psql args live in an array so the docker / docker-compose branches differ
    # only by the command prefix (a `-T` flag would otherwise be swallowed as a
    # parameter name by any PowerShell wrapper function).
    $psqlBase = @("exec", "-T", "db", "psql", "-U", "solutionpilot", "-d", "solutionpilot", "-t", "-A")

    # Tables whose row count moves with ordinary use rather than with a test or
    # acceptance run. Counting them makes the check cry wolf on a running
    # environment — and a check that cries wolf gets switched off, which is the
    # failure mode this rewrite exists to fix. Everything else is still covered.
    $volatileTables = @(
        "refresh_tokens"   # one row minted per login, revoked rows are kept
    )

    try {
        # 5a: snapshot EVERY table instead of five hand-picked counts. The old
        # version hardcoded 579/579/234/27/0, so it passed only on the machine
        # that produced those numbers and failed everywhere else — a residue
        # check that cannot run is worse than none. Covering all tables also
        # catches residue the five-count list never looked at.
        $tables = @(
            & $composeCmd @composePre @psqlBase `
                -c "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT LIKE 'alembic%' ORDER BY tablename" 2>&1 |
                ForEach-Object { "$_".Trim() } |
                Where-Object { $_ -match '^[a-z_][a-z0-9_]*$' } |
                Where-Object { $volatileTables -notcontains $_ }
        )
        if ($tables.Count -eq 0) { throw "no tables returned — is the db container up?" }

        $union = ($tables | ForEach-Object { "SELECT '$_' AS t, count(*) AS n FROM $_" }) -join " UNION ALL "
        $raw = & $composeCmd @composePre @psqlBase -F'|' -c $union 2>&1

        $snapshot = [ordered]@{}
        foreach ($line in $raw) {
            $parts = "$line".Trim() -split '\|'
            if ($parts.Count -eq 2 -and $parts[0] -ne "") {
                $snapshot[$parts[0]] = [int]$parts[1]
            }
        }
        if ($snapshot.Count -eq 0) { throw "baseline query returned no rows" }

        if ($ResetBaseline -or -not (Test-Path $baselineFile)) {
            New-Item -ItemType Directory -Force (Split-Path $baselineFile) | Out-Null
            # Written BOM-less: PowerShell 5.1's Set-Content -Encoding utf8 emits a
            # BOM, which round-trips badly through ConvertFrom-Json.
            [System.IO.File]::WriteAllText(
                $baselineFile,
                ($snapshot | ConvertTo-Json),
                (New-Object System.Text.UTF8Encoding($false))
            )
            $why = if ($ResetBaseline) { "re-recorded" } else { "recorded (first run)" }
            Add-Result "dev db baseline" $true "$why $($snapshot.Count) tables -> .tmp\db_baseline.json"
        } else {
            $expected = [System.IO.File]::ReadAllText($baselineFile) | ConvertFrom-Json
            $diffs = @()
            $missing = @()
            foreach ($key in $snapshot.Keys) {
                if ($null -eq $expected.$key) { $missing += $key; continue }
                if ([int]$expected.$key -ne $snapshot[$key]) {
                    $diffs += "$key $($expected.$key)->$($snapshot[$key])"
                }
            }
            if ($diffs.Count -gt 0) {
                Add-Result "dev db baseline" $false "residue: $($diffs -join ', ')"
            } elseif ($missing.Count -gt 0) {
                # A migration added tables — not residue, but the baseline is stale.
                Add-Result "dev db baseline" $true "unchanged; $($missing.Count) new table(s) not in baseline ($($missing -join ', ')) — rerun with -ResetBaseline"
            } else {
                Add-Result "dev db baseline" $true "unchanged across $($snapshot.Count) tables"
            }
        }
    } catch {
        Add-Result "dev db baseline" $false $_.Exception.Message
    }
}

$sw.Stop()
$passed = @($results | Where-Object { $_.ok }).Count
$failed = @($results | Where-Object { -not $_.ok }).Count
$total = $results.Count

$reportLines = @()
$reportLines += "# Local CI run ($(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))"
$reportLines += ""
$reportLines += "## Summary"
$reportLines += ""
$reportLines += "| Step | Result | Detail |"
$reportLines += ""
$reportLines += "|---|---|---|"
foreach ($r in $results) {
    $reportLines += "| $($r.step) | $(if ($r.ok) { 'PASS' } else { 'FAIL' }) | $($r.detail) |"
}
$reportLines += "", "**$passed / $total passed** ($([int]$sw.Elapsed.TotalSeconds)s). Exit code: $(if ($failed -eq 0) { 0 } else { 1 })."
Set-Content -Path $report -Value $reportLines -Encoding utf8

Write-Host ""
Write-Host "================================"
Write-Host "CI summary: $passed/$total passed ($([int]$sw.Elapsed.TotalSeconds)s)"
Write-Host "Report: $report"
Write-Host "================================"
exit $(if ($failed -eq 0) { 0 } else { 1 })
