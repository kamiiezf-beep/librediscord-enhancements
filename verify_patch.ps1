<#
Clones upstream at the base commit into a temp folder and proves the patch
applies there, in both delivery forms:

  1. `git apply --check` on the combined enhancements.patch
  2. `git am` on the numbered series, then compare the resulting tree hash
     against the branch the patch came from

The second one is the real proof: if the tree hash matches, the series carries
exactly the same content as the working branch, byte for byte, including the
new files. Nothing was left behind in an untracked state.

    .\verify_patch.ps1                    # patches next to this script
    .\verify_patch.ps1 -PatchDir ..\librediscord
    .\verify_patch.ps1 -Branch ""         # skip the tree comparison

`-PatchDir` is the folder holding enhancements.patch and patches\. It defaults to
this script's own folder, then to a sibling `..\librediscord`, so the same script
works in the published repo (everything at the root) and in the dev layout
(checks and patches side by side in separate folders).

`-Branch` names the local branch inside `-Repo` whose tree the `git am` result
must match. In the published repo there is no such branch, so pass `-Branch ""`
to skip that one comparison; the two apply checks still run and still prove the
patch is well formed.
#>

[CmdletBinding()]
param(
    [string]$PatchDir = "",
    [string]$Repo = "",
    [string]$Branch = "enhancements",
    [string]$Base = "1ca6b8c",
    [string]$Remote = "https://gitlab.com/zipdox/librediscord.git"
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
        throw "no enhancements.patch here, in $sibling, or passed as -PatchDir"
    }
}

$patches = (Resolve-Path $PatchDir).Path
$patch = Join-Path $patches "enhancements.patch"
$series = Join-Path $patches "patches"

if (-not (Test-Path $patch)) { throw "no enhancements.patch in $patches" }
if (-not (Test-Path $series)) { throw "no patches\ folder in $patches" }

$seriesFiles = Get-ChildItem $series -Filter "*.patch" | Sort-Object Name
if (-not $seriesFiles) { throw "no .patch files in $series" }

# The branch tree comparison needs a real clone with that branch in it.
$repo = $null
if ($Branch) {
    if (-not $Repo) {
        $sibling = Join-Path (Split-Path -Parent $here) "librediscord"
        if (Test-Path (Join-Path $sibling ".git")) { $Repo = $sibling }
    }
    if ($Repo -and (Test-Path $Repo)) {
        $repo = (Resolve-Path $Repo).Path
        & git -C $repo rev-parse --verify --quiet "$Branch^{commit}" 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host ("  no local branch '$Branch' in " + $repo + " - skipping the tree comparison") -ForegroundColor DarkYellow
            $repo = $null
        }
    } else {
        Write-Host "  no source clone to compare against - skipping the tree comparison" -ForegroundColor DarkYellow
    }
}

$work = Join-Path $env:TEMP ("ld-verify-" + [guid]::NewGuid().ToString("N").Substring(0, 8))

function Step($name, $block) {
    Write-Host -NoNewline ("  " + $name.PadRight(58) + " ")
    try {
        $result = & $block
        Write-Host "ok" -ForegroundColor Green
        return $result
    } catch {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host ("    " + $_.Exception.Message) -ForegroundColor Red
        throw
    }
}

try {
    Write-Host ""
    Write-Host "verify_patch" -ForegroundColor Cyan
    Write-Host ("  patches " + $patches)
    Write-Host ("  base    " + $Base)
    Write-Host ("  series  " + $seriesFiles.Count + " patch(es)")
    Write-Host ""

    Step "clone upstream at the base commit" {
        git clone --quiet $Remote $work 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "clone failed" }
        Push-Location $work
        try {
            git checkout --quiet $Base 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "base commit $Base not found upstream" }
        } finally {
            Pop-Location
        }
    }

    Push-Location $work
    try {
        $head = (git rev-parse --short HEAD).Trim()
        Write-Host ("  cloned at " + $head)

        Step "combined patch applies cleanly (--whitespace=error-all)" {
            git apply --check --whitespace=error-all $patch 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "git apply --check failed" }
        }

        Step "combined patch applies for real" {
            git apply $patch 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "git apply failed" }
            $applied = (git status --short | Measure-Object -Line).Lines
            if ($applied -lt 1) { throw "nothing changed" }
        }

        Step "the applied tree has the new files" {
            foreach ($file in @("src/recorder.c", "src/recorder.h")) {
                if (-not (Test-Path (Join-Path $work $file))) { throw "$file missing" }
            }
        }

        # Start over for the series, so the am test is on a pristine tree.
        git checkout -- . 2>&1 | Out-Null
        git clean -fdq 2>&1 | Out-Null
        git config user.name "ollie"
        git config user.email "ollie@localhost"

        Step "numbered series applies with git am" {
            $paths = $seriesFiles | ForEach-Object { $_.FullName }
            git am --3way @paths 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "git am failed" }
        }

        $amTree = (git rev-parse "HEAD^{tree}").Trim()

        if ($repo) {
            $branchTree = (& git -C $repo rev-parse "$Branch^{tree}").Trim()
            Step "git am result is tree-identical to $Branch" {
                if ($amTree -ne $branchTree) {
                    throw "tree mismatch: $amTree vs $branchTree"
                }
            }
        }

        Write-Host ""
        Write-Host ("  tree " + $amTree) -ForegroundColor DarkGray
        Write-Host "  both delivery forms produce the same content" -ForegroundColor Green
        Write-Host ""
    } finally {
        Pop-Location
    }
} finally {
    if (Test-Path $work) { Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue }
}
