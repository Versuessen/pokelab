# PokeLab automated setup - Windows (PowerShell)
# Run:  powershell -ExecutionPolicy Bypass -File setup\setup.ps1
# Full: powershell -ExecutionPolicy Bypass -File setup\setup.ps1 -Full
param([switch]$Full)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Ok($m)   { Write-Host "[ok]   $m"   -ForegroundColor Green }
function Warn($m) { Write-Host "[warn] $m"   -ForegroundColor Yellow }
function Fail($m) { Write-Host "[fail] $m"   -ForegroundColor Red }
function Step($m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }

Step "Checking prerequisites"

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if (-not $py) { Fail "Python not found. Install 3.11 or 3.12 from python.org (tick 'Add to PATH')."; exit 1 }
$pyv = & $py.Source -c "import sys;print('%d.%d'%sys.version_info[:2])"
Ok "python $pyv"
$verOk = & $py.Source -c "import sys;print(1 if sys.version_info>=(3,10) else 0)"
if ($verOk -ne "1") { Fail "Python 3.10+ required"; exit 1 }

if (Get-Command node -ErrorAction SilentlyContinue) {
    Ok "node $(node --version)"
} else {
    Fail "Node.js not found. Install Node 20 or 22 LTS from https://nodejs.org and re-run."
    exit 1
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Fail "git not found. Install Git for Windows."; exit 1
}
Ok "git present"

Step "Python virtual environment"
if (-not (Test-Path ".venv")) {
    & $py.Source -m venv .venv
    Ok "created .venv"
} else { Ok ".venv already exists" }
$vpy = Join-Path $Root ".venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip wheel --quiet
& $vpy -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -eq 0) { Ok "installed python dependencies" } else { Warn "pip reported errors" }

Step "Pokemon Showdown server"
New-Item -ItemType Directory -Force -Path external | Out-Null
if (-not (Test-Path "external\pokemon-showdown\.git")) {
    git clone --depth 1 https://github.com/smogon/pokemon-showdown.git external\pokemon-showdown
    Ok "cloned pokemon-showdown"
} else { Ok "pokemon-showdown already cloned" }

Push-Location external\pokemon-showdown
if (-not (Test-Path "node_modules")) {
    Write-Host "running npm install (a few minutes)..."
    npm install --no-audit --no-fund
    Ok "npm dependencies installed"
} else { Ok "npm dependencies present" }
if (-not (Test-Path "config\config.js")) {
    Copy-Item "config\config-example.js" "config\config.js"
    Ok "created config/config.js"
}
$cfg = Get-Content "config\config.js" -Raw
if ($cfg -notmatch "exports\.logchallenges = true") {
    Add-Content "config\config.js" "`n// added by pokelab: battle logs are our telemetry source`nexports.logchallenges = true;"
    Ok "enabled logchallenges"
} else { Ok "logchallenges already enabled" }
Pop-Location

Step "Directories"
foreach ($d in @("teams\mine","teams\meta","data\replays","data\worker_logs","data\usage","reports","config")) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
Ok "project directories ready"

if ($Full) {
    Step "Optional engine: foul-play (MCTS, needs Rust + MSVC build tools)"
    if (Get-Command cargo -ErrorAction SilentlyContinue) {
        if (-not (Test-Path "external\foul-play\.git")) {
            git clone --depth 1 https://github.com/pmariglia/foul-play.git external\foul-play
            Ok "cloned foul-play"
        }
        & $py.Source -m venv external\foul-play\.venv-foulplay
        $fpy = Join-Path $Root "external\foul-play\.venv-foulplay\Scripts\python.exe"
        & $fpy -m pip install --upgrade pip --quiet
        & $fpy -m pip install -r external\foul-play\requirements.txt --quiet
        Write-Host "Building poke-engine for gen9 (5-20 min)..."
        & $fpy -m pip uninstall -y poke-engine --quiet 2>$null
        & $fpy -m pip install -v --force-reinstall --no-cache-dir poke-engine `
            --config-settings="build-args=--features poke-engine/gen9 --no-default-features"
        if ($LASTEXITCODE -eq 0) {
            Ok "poke-engine built for gen9"
        } else {
            Warn "poke-engine build failed. Install 'Desktop development with C++' from"
            Warn "Visual Studio Build Tools, then re-run. Or use WSL2 for this engine."
        }
        Write-Host ""
        Write-Host "Set in PokeLab Settings -> foul-play python:" -ForegroundColor Cyan
        Write-Host "  $fpy"
    } else {
        Warn "cargo not found - skipping foul-play. Install Rust from https://rustup.rs"
    }

    Step "Optional engine: Metamon"
    Warn "Metamon's README states it is written and tested for unix only."
    Warn "Recommended: install it inside WSL2 and point PokeLab at that interpreter."
    Warn "See docs/SETUP.md section 6 for the WSL2 walkthrough."
}

Step "Verifying"
& $vpy pokelab.py --doctor

Write-Host ""
Ok "Setup complete."
Write-Host ""
Write-Host "  Start PokeLab:  .venv\Scripts\python.exe pokelab.py" -ForegroundColor Cyan
Write-Host "  Or double-click: Start-PokeLab.bat" -ForegroundColor Cyan
if (-not $Full) {
    Write-Host "  Optional engines: powershell -ExecutionPolicy Bypass -File setup\setup.ps1 -Full"
}
Write-Host ""
