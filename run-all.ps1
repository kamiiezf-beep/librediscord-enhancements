<#
Runs every check that does not need a C compiler or a running Discord session.

    .\run-all.ps1                          # static checks, patch files next to this script
    .\run-all.ps1 -Source C:\path\to\librediscord   # point the source checks at a clone
    .\run-all.ps1 -Network                 # also clone upstream and prove the patch applies

Exit code 0 means everything passed. Anything else means something printed a
FAIL line above it.

-Source is a LibreDiscord checkout: the structure and brace checks read the real
.c/.h files out of it. Without it those two sections are skipped and said so,
because there is nothing to read.

What this does not do, and cannot do here: compile the client. There is no C
toolchain on this machine (no Windows SDK, no MSYS2, no clang), so the C is
checked structurally and the WAV writer is checked by transliterating it into
Python and reading the result back with the standard wave module.
#>

[CmdletBinding()]
param(
    [string]$Source = "",
    [string]$PatchDir = "",
    [switch]$Network
)

$ErrorActionPreference = "Stop"

# $PSScriptRoot is not reliable while parameter defaults are being evaluated.
$here = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }

if (-not $PatchDir) {
    $own = Join-Path $here "enhancements.patch"
    $sibling = Join-Path (Split-Path -Parent $here) "librediscord"
    if (Test-Path $own) {
        $PatchDir = $here
    } elseif (Test-Path (Join-Path $sibling "enhancements.patch")) {
        $PatchDir = $sibling
    } else {
        $PatchDir = $here
    }
}

if (-not $Source) {
    $sibling = Join-Path (Split-Path -Parent $here) "librediscord"
    if (Test-Path (Join-Path $sibling "src")) { $Source = $sibling }
}

$failed = @()
$sections = 0

function Section($name) {
    Write-Host ""
    Write-Host $name -ForegroundColor Cyan
    Write-Host ("-" * $name.Length) -ForegroundColor DarkGray
}

function Run($label, $block) {
    $script:sections++
    $code = & $block
    if ($LASTEXITCODE -ne 0) {
        Write-Host ("  >> " + $label + " reported a failure") -ForegroundColor Red
        $script:failed += $label
    }
    return $code
}

function Skipped($why) {
    Write-Host ("  skipped - " + $why) -ForegroundColor DarkYellow
}

Write-Host ""
Write-Host "LibreDiscord enhancement checks" -ForegroundColor White
Write-Host ("patches " + (Resolve-Path $PatchDir).Path) -ForegroundColor DarkGray
if ($Source) { Write-Host ("source  " + (Resolve-Path $Source).Path) -ForegroundColor DarkGray }

$hasSource = $Source -and (Test-Path (Join-Path $Source "src"))

Section "structure"
if ($hasSource) {
    Run "structure_check" {
        python (Join-Path $here "structure_check.py") $Source
    }
} else {
    Skipped "no LibreDiscord checkout; pass -Source with the path to one"
}

Section "brace balance"
if ($hasSource) {
    # Every C file the enhancement touches, plus the two new ones.
    $files = @(
        "src/client.c", "src/client.h",
        "src/gui.c", "src/gui.h",
        "src/voice_receiver.c",
        "src/recorder.c", "src/recorder.h"
    ) | ForEach-Object { Join-Path $Source $_ }

    $missing = $files | Where-Object { -not (Test-Path $_) }
    if ($missing) {
        Write-Host ("  >> missing source files: " + (($missing | ForEach-Object { Split-Path -Leaf $_ }) -join ", ")) -ForegroundColor Red
        $failed += "brace balance"
    } else {
        Run "balance_check" {
            python (Join-Path $here "balance_check.py") @files
        }
    }
} else {
    Skipped "no LibreDiscord checkout; pass -Source with the path to one"
}

Section "WAV writer"
Run "wav_check" {
    python (Join-Path $here "wav_check.py")
}

Section "ghost mode"
Run "ghost_check" {
    python (Join-Path $here "ghost_check.py") (Join-Path $PatchDir "enhancements.patch")
}

Section "patch delivery"
if ($Network) {
    Run "verify_patch" {
        & (Join-Path $here "verify_patch.ps1") -PatchDir $PatchDir
    }
} else {
    Skipped "pass -Network to clone upstream and apply the patch there"
}

Write-Host ""
if ($failed.Count -eq 0) {
    Write-Host "all checks passed" -ForegroundColor Green
    exit 0
} else {
    Write-Host ("failed: " + ($failed -join ", ")) -ForegroundColor Red
    exit 1
}
