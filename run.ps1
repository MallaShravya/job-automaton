# Job Automaton daily runner (Windows)
# Windows equivalent of run.sh — run via Task Scheduler.
# Paths resolve relative to this script, so the repo can be moved freely.
#
#   .\run.ps1            # real run: scrape, screen, send to Telegram
#   .\run.ps1 -DryRun    # safe test: log results without consuming jobs

param([switch]$DryRun)

$ErrorActionPreference = "Continue"

$RepoDir = $PSScriptRoot
$LogFile = Join-Path $RepoDir "cron.log"

Set-Location $RepoDir

# Prefer a venv python if one exists, else whatever python is on PATH
$Python = Join-Path $RepoDir ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
}

if (-not $Python) {
    Add-Content -Path $LogFile -Value "$(Get-Date -Format s) FATAL: no python found on PATH" -Encoding utf8
    exit 1
}

Add-Content -Path $LogFile -Value "==============================" -Encoding utf8
Add-Content -Path $LogFile -Value "Run: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -Encoding utf8

# A run takes many minutes. If the machine sleeps partway through, Task Scheduler
# kills it (result 0x40010004) and nothing is sent. Ask Windows to stay awake --
# ES_CONTINUOUS | ES_SYSTEM_REQUIRED. The display may still switch off.
$sleepBlocker = @'
using System;
using System.Runtime.InteropServices;
public static class SleepBlocker {
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern uint SetThreadExecutionState(uint esFlags);
    public const uint ES_CONTINUOUS = 0x80000000;
    public const uint ES_SYSTEM_REQUIRED = 0x00000001;
    public static void KeepAwake() { SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED); }
    public static void Release()   { SetThreadExecutionState(ES_CONTINUOUS); }
}
'@
try {
    Add-Type -TypeDefinition $sleepBlocker -ErrorAction Stop
    [SleepBlocker]::KeepAwake()
} catch {
    Add-Content -Path $LogFile -Value "warning: could not block sleep - $($_.Exception.Message)" -Encoding utf8
}

# Python emits UTF-8; PowerShell must also DECODE the child's stdout as UTF-8,
# or it falls back to the console codepage and turns "—" into "ΓÇö".
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Unbuffered, or Python block-buffers when stdout is a pipe and the log stays
# empty until the whole run ends — useless for watching a slow scheduled run.
$env:PYTHONUNBUFFERED = "1"

# Use AI screening only if the claude CLI is available
$PyArgs = @("main.py")
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Add-Content -Path $LogFile -Value "claude CLI not available, running without AI screening" -Encoding utf8
    $PyArgs += "--no-ai"
}
if ($DryRun) { $PyArgs += "--dry-run" }

# Not "*>> $LogFile": PowerShell 5.1 writes UTF-16 that way. Stringify each line
# (stderr arrives as ErrorRecord objects) and append as UTF-8.
& $Python $PyArgs 2>&1 |
    ForEach-Object { $_.ToString() } |
    Out-File -FilePath $LogFile -Append -Encoding utf8

try { [SleepBlocker]::Release() } catch { }

Add-Content -Path $LogFile -Value "Done: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -Encoding utf8
Add-Content -Path $LogFile -Value "" -Encoding utf8
