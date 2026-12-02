# PokeLab Setup Wizard
# WinForms GUI installer. Runs on stock Windows (no Python needed) and installs
# the whole stack into WSL Ubuntu.
#
#   powershell -ExecutionPolicy Bypass -File installer\PokeLab-Installer.ps1
#
# or just double-click Install-PokeLab.bat

[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

# ---------------------------------------------------------------- state
$script:Root      = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$script:Distro    = ""
$script:Engines   = @("core")
$script:Target    = "~/pokelab"
$script:Installed = $false
$script:Cancel    = $false
$script:Page      = 0
$script:ChecksOk  = $false
$script:LastExit  = 0
$script:Proc      = $null
$script:OutFile   = ""
$script:ErrFile   = ""
$script:StdinFile = ""
$script:RunShWin  = ""
$script:Pos       = @{ OutPos = 0; ErrPos = 0 }
$script:StartTime = $null
$script:LastOutput = $null
$script:Timer     = $null

$C = @{
  Bg     = [System.Drawing.Color]::FromArgb(15, 17, 21)
  Panel  = [System.Drawing.Color]::FromArgb(23, 26, 33)
  Fg     = [System.Drawing.Color]::FromArgb(230, 230, 230)
  Mut    = [System.Drawing.Color]::FromArgb(154, 160, 170)
  Acc    = [System.Drawing.Color]::FromArgb(122, 162, 247)
  Good   = [System.Drawing.Color]::FromArgb(158, 206, 106)
  Bad    = [System.Drawing.Color]::FromArgb(247, 118, 142)
  Warn   = [System.Drawing.Color]::FromArgb(224, 175, 104)
}

function New-Label($text, $x, $y, $w, $h, $color, $size, $bold) {
  $l = New-Object System.Windows.Forms.Label
  $l.Text = $text; $l.Location = New-Object System.Drawing.Point($x, $y)
  $l.Size = New-Object System.Drawing.Size($w, $h)
  $l.ForeColor = $color; $l.BackColor = [System.Drawing.Color]::Transparent
  $style = if ($bold) { [System.Drawing.FontStyle]::Bold } else { [System.Drawing.FontStyle]::Regular }
  $l.Font = New-Object System.Drawing.Font("Segoe UI", $size, $style)
  return $l
}

# ---------------------------------------------------------------- form
$form = New-Object System.Windows.Forms.Form
$form.Text = "PokeLab Setup"
$form.Size = New-Object System.Drawing.Size(720, 560)
$form.StartPosition = "CenterScreen"
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.BackColor = $C.Bg

# header
$header = New-Object System.Windows.Forms.Panel
$header.Size = New-Object System.Drawing.Size(720, 72)
$header.Location = New-Object System.Drawing.Point(0, 0)
$header.BackColor = $C.Panel
$form.Controls.Add($header)

$hTitle = New-Label "PokeLab" 24 14 400 28 $C.Acc 16 $true
$hSub   = New-Label "Local Pokemon team testing lab" 26 44 500 18 $C.Mut 9 $false
$header.Controls.Add($hTitle); $header.Controls.Add($hSub)

$stepLbl = New-Label "" 520 44 170 18 $C.Mut 9 $false
$stepLbl.TextAlign = "MiddleRight"
$header.Controls.Add($stepLbl)

# body host
$body = New-Object System.Windows.Forms.Panel
$body.Size = New-Object System.Drawing.Size(720, 392)
$body.Location = New-Object System.Drawing.Point(0, 72)
$body.BackColor = $C.Bg
$form.Controls.Add($body)

# footer
$footer = New-Object System.Windows.Forms.Panel
$footer.Size = New-Object System.Drawing.Size(720, 60)
$footer.Location = New-Object System.Drawing.Point(0, 464)
$footer.BackColor = $C.Panel
$form.Controls.Add($footer)

function New-Button($text, $x, $w, $accent) {
  $b = New-Object System.Windows.Forms.Button
  $b.Text = $text
  $b.Location = New-Object System.Drawing.Point($x, 14)
  $b.Size = New-Object System.Drawing.Size($w, 32)
  $b.FlatStyle = "Flat"; $b.FlatAppearance.BorderSize = 0
  if ($accent) {
    $b.BackColor = $C.Acc; $b.ForeColor = [System.Drawing.Color]::Black
    $b.Font = New-Object System.Drawing.Font("Segoe UI", 9.5, [System.Drawing.FontStyle]::Bold)
  } else {
    $b.BackColor = [System.Drawing.Color]::FromArgb(45, 50, 62); $b.ForeColor = $C.Fg
    $b.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
  }
  return $b
}

$btnNext   = New-Button "Next >"  580 110 $true
$btnBack   = New-Button "< Back"  462 110 $false
$btnCancel = New-Button "Cancel"   24 100 $false
$footer.Controls.AddRange(@($btnNext, $btnBack, $btnCancel))

# ---------------------------------------------------------------- pages
$pages = @()
for ($i = 0; $i -lt 6; $i++) {
  $p = New-Object System.Windows.Forms.Panel
  $p.Size = New-Object System.Drawing.Size(720, 392)
  $p.Location = New-Object System.Drawing.Point(0, 0)
  $p.BackColor = $C.Bg
  $p.Visible = $false
  $body.Controls.Add($p)
  $pages += $p
}

# --- page 0: welcome
$pages[0].Controls.Add((New-Label "Welcome" 40 30 500 30 $C.Fg 15 $true))
$welcomeText = @"
This installs PokeLab and everything it needs into WSL Ubuntu on this PC.

Windows stays your main OS. The lab runs inside WSL, and the control hub
window appears on your Windows desktop like any other program.

Installing into WSL avoids the Windows problems entirely:
  - no cross-boundary networking to the Showdown server
  - no Windows/Linux virtual environment mismatch
  - Metamon (the humanlike bot) is supported here

What gets installed:
  - Python environment, Node.js, and the Pokemon Showdown server
  - PokeLab itself
  - Optionally: foul-play (MCTS bot) and Metamon (humanlike bot)

Nothing outside WSL is modified except a desktop shortcut.
"@
$pages[0].Controls.Add((New-Label $welcomeText 40 76 620 260 $C.Mut 10 $false))

# --- page 1: requirements check
$pages[1].Controls.Add((New-Label "System check" 40 24 500 28 $C.Fg 14 $true))
$pages[1].Controls.Add((New-Label "Verifying that WSL is available." 40 58 600 20 $C.Mut 9.5 $false))

$chkList = New-Object System.Windows.Forms.ListView
$chkList.Location = New-Object System.Drawing.Point(40, 88)
$chkList.Size = New-Object System.Drawing.Size(620, 150)
$chkList.View = "Details"; $chkList.FullRowSelect = $true; $chkList.GridLines = $false
$chkList.BackColor = $C.Panel; $chkList.ForeColor = $C.Fg; $chkList.BorderStyle = "None"
$chkList.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
[void]$chkList.Columns.Add("Component", 260)
[void]$chkList.Columns.Add("Status", 100)
[void]$chkList.Columns.Add("Detail", 250)
$pages[1].Controls.Add($chkList)

$chkHint = New-Label "" 40 248 620 76 $C.Warn 9.5 $false
$pages[1].Controls.Add($chkHint)

$btnFixWsl = New-Button "Install WSL + Ubuntu" 40 200 $false
$btnFixWsl.Location = New-Object System.Drawing.Point(40, 330)
$btnFixWsl.Visible = $false
$pages[1].Controls.Add($btnFixWsl)

$btnRecheck = New-Button "Re-check" 260 110 $false
$btnRecheck.Location = New-Object System.Drawing.Point(252, 330)
$pages[1].Controls.Add($btnRecheck)

# --- page 2: options
$pages[2].Controls.Add((New-Label "Choose components" 40 24 500 28 $C.Fg 14 $true))
$pages[2].Controls.Add((New-Label "The core is required. Bots are optional and can be added later." 40 58 600 20 $C.Mut 9.5 $false))

function New-Check($text, $y, $checked, $enabled) {
  $c = New-Object System.Windows.Forms.CheckBox
  $c.Text = $text
  $c.Location = New-Object System.Drawing.Point(44, $y)
  $c.Size = New-Object System.Drawing.Size(600, 24)
  $c.ForeColor = $C.Fg; $c.BackColor = [System.Drawing.Color]::Transparent
  $c.Font = New-Object System.Drawing.Font("Segoe UI", 10, [System.Drawing.FontStyle]::Bold)
  $c.Checked = $checked; $c.Enabled = $enabled
  return $c
}

$cbCore = New-Check "Core lab  (required)" 96 $true $false
$pages[2].Controls.Add($cbCore)
$pages[2].Controls.Add((New-Label "Showdown server, PokeLab, scripted bots. ~600 MB, ~10 min." 66 120 580 18 $C.Mut 9 $false))

$cbMeta = New-Check "Metamon  -  humanlike bot (recommended)" 152 $true $true
$pages[2].Controls.Add($cbMeta)
$pages[2].Controls.Add((New-Label "Learned from real human ladder replays. Cheap per battle. ~4 GB, +15 min." 66 176 580 18 $C.Mut 9 $false))

$cbFoul = New-Check "foul-play  -  MCTS search bot" 208 $false $true
$pages[2].Controls.Add($cbFoul)
$pages[2].Controls.Add((New-Label "Tactically strong but slow (15-40 s/battle). Compiles Rust. ~1 GB, +20 min." 66 232 580 18 $C.Mut 9 $false))

$pages[2].Controls.Add((New-Label "Install location (inside WSL)" 44 274 300 18 $C.Mut 9 $false))
$txtTarget = New-Object System.Windows.Forms.TextBox
$txtTarget.Location = New-Object System.Drawing.Point(44, 296)
$txtTarget.Size = New-Object System.Drawing.Size(400, 26)
$txtTarget.Text = "~/pokelab"
$txtTarget.BackColor = $C.Panel; $txtTarget.ForeColor = $C.Fg; $txtTarget.BorderStyle = "FixedSingle"
$txtTarget.Font = New-Object System.Drawing.Font("Consolas", 10)
$pages[2].Controls.Add($txtTarget)
$pages[2].Controls.Add((New-Label "Keep this on the Linux filesystem. /mnt/c paths are ~10x slower." 44 328 600 18 $C.Warn 9 $false))

# --- page 3: install progress
$pages[3].Controls.Add((New-Label "Installing" 40 20 400 28 $C.Fg 14 $true))
$lblStage = New-Label "Preparing..." 40 54 620 20 $C.Acc 9.5 $false
$pages[3].Controls.Add($lblStage)

$bar = New-Object System.Windows.Forms.ProgressBar
$bar.Location = New-Object System.Drawing.Point(40, 80)
$bar.Size = New-Object System.Drawing.Size(620, 18)
$bar.Style = "Continuous"; $bar.Minimum = 0; $bar.Maximum = 100
$pages[3].Controls.Add($bar)

$lblHeartbeat = New-Label "" 40 100 620 16 $C.Mut 8.5 $false
$pages[3].Controls.Add($lblHeartbeat)

$log = New-Object System.Windows.Forms.TextBox
$log.Location = New-Object System.Drawing.Point(40, 122)
$log.Size = New-Object System.Drawing.Size(620, 238)
$log.Multiline = $true; $log.ScrollBars = "Vertical"; $log.ReadOnly = $true
$log.BackColor = $C.Panel; $log.ForeColor = $C.Mut; $log.BorderStyle = "FixedSingle"
$log.Font = New-Object System.Drawing.Font("Consolas", 8.5)
$pages[3].Controls.Add($log)

# --- page 4: finish
$pages[4].Controls.Add((New-Label "Installation complete" 40 40 500 30 $C.Good 15 $true))
$lblFinish = New-Label "" 40 90 620 130 $C.Mut 10 $false
$pages[4].Controls.Add($lblFinish)

$cbShortcut = New-Check "Create a desktop shortcut" 236 $true $true
$cbShortcut.Font = New-Object System.Drawing.Font("Segoe UI", 10)
$pages[4].Controls.Add($cbShortcut)

$cbLaunch = New-Check "Launch PokeLab now" 268 $true $true
$cbLaunch.Font = New-Object System.Drawing.Font("Segoe UI", 10)
$pages[4].Controls.Add($cbLaunch)

# --- page 5: failure
$pages[5].Controls.Add((New-Label "Installation did not complete" 40 40 560 30 $C.Bad 15 $true))
$lblFail = New-Label "" 40 90 620 200 $C.Mut 10 $false
$pages[5].Controls.Add($lblFail)
$btnSaveLog = New-Button "Save log to Desktop" 40 200 $false
$btnSaveLog.Location = New-Object System.Drawing.Point(40, 310)
$pages[5].Controls.Add($btnSaveLog)

# ---------------------------------------------------------------- helpers
function Add-Log($text) {
  if ($null -eq $text) { return }
  $clean = ($text -replace "`e\[[0-9;]*m", "") -replace "\x1b\[[0-9;]*m", ""
  # A TextBox stops rendering at the first NUL. wsl.exe writes its own errors
  # in UTF-16LE, which arrive here as "T`0h`0e`0..." -- strip so they are legible.
  $clean = $clean -replace "\u0000", ""
  if ($clean.Trim().Length -eq 0 -and $text.Length -gt 0) { return }
  $log.AppendText($clean + "`r`n")
  [System.Windows.Forms.Application]::DoEvents()
}

function Set-Stage($pct, $msg) {
  if ($pct -ge 0 -and $pct -le 100) { $bar.Value = $pct }
  if ($msg) { $lblStage.Text = $msg }
  [System.Windows.Forms.Application]::DoEvents()
}

# Output is written to files and polled by a WinForms Timer on the UI thread.
# Reading the pipe directly is not an option: StreamReader.EndOfStream BLOCKS
# while the child is silent, so DoEvents never runs and Windows paints the
# window "Not Responding" during apt/npm/PyTorch (silent for minutes).
function Read-NewText([string]$path, [ref]$pos) {
  if (-not (Test-Path $path)) { return "" }
  try {
    $fs = [System.IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
    if ($fs.Length -le $pos.Value) { $fs.Close(); return "" }
    [void]$fs.Seek($pos.Value, 'Begin')
    $sr = New-Object System.IO.StreamReader($fs)
    $txt = $sr.ReadToEnd()
    $pos.Value = $fs.Position
    $sr.Close(); $fs.Close()
    return $txt
  } catch { return "" }
}

function Pump-Output {
  foreach ($pair in @(@($script:OutFile, 'OutPos'), @($script:ErrFile, 'ErrPos'))) {
    $path = $pair[0]; $key = $pair[1]
    if (-not $path) { continue }
    $pos = $script:Pos[$key]
    $ref = [ref]$pos
    $chunk = Read-NewText $path $ref
    $script:Pos[$key] = $ref.Value
    if ($chunk) {
      $script:LastOutput = Get-Date
      foreach ($line in ($chunk -split "`r?`n")) {
        if ($line.Trim().Length -eq 0) { continue }
        if ($line -match '^PROGRESS:(\d+):(.*)$') {
          Set-Stage ([int]$Matches[1]) $Matches[2]
        } else {
          Add-Log $line
        }
      }
    }
  }
}

function Stop-InstallProcess {
  if ($script:Proc -and -not $script:Proc.HasExited) {
    try { Start-Process "wsl.exe" -ArgumentList @("-d", $script:Distro, "--", "bash", "-lc", "pkill -f setup-wsl.sh") -NoNewWindow -Wait -ErrorAction SilentlyContinue } catch {}
    try { $script:Proc.Kill() } catch {}
  }
}

function Clean-Name([string]$s) {
  if ($null -eq $s) { return "" }
  # NUL, BOM, zero-width space, LTR/RTL marks, replacement char
  return ($s -replace "[\u0000\uFEFF\u200B\u200E\u200F\uFFFD]", "").Trim()
}

function Get-WslInfo {
  $info = @{ WslPresent = $false; Distros = @(); Default = ""; Version2 = $false }
  $wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
  if (-not $wsl) { return $info }
  $info.WslPresent = $true
  # wsl.exe emits UTF-16LE; force the console to read it correctly
  $prev = [Console]::OutputEncoding
  try {
    [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
    $raw = & wsl.exe --list --quiet 2>$null
    $names = @()
    foreach ($r in $raw) {
      # wsl.exe emits UTF-16LE with a BOM. Decoded, the BOM becomes an
      # INVISIBLE U+FEFF stuck to the name: it prints as "Ubuntu", compares
      # equal to "Ubuntu" in PowerShell, and survives .Trim() -- but wsl.exe
      # rejects it with "There is no distribution with the supplied name."
      $n = (Clean-Name $r)
      if ($n) { $names += $n }
    }
    $info.Distros = $names
    $info.Version2 = $true
    if ($names.Count -gt 0) { $info.Default = $names[0] }
  } catch {
  } finally {
    [Console]::OutputEncoding = $prev
  }
  return $info
}

function Update-Checks {
  $chkList.Items.Clear()
  $ok = $true
  $hint = ""
  $info = Get-WslInfo

  function AddRow($name, $good, $detail) {
    $it = New-Object System.Windows.Forms.ListViewItem($name)
    [void]$it.SubItems.Add($(if ($good) { "OK" } else { "MISSING" }))
    [void]$it.SubItems.Add($detail)
    $it.ForeColor = $(if ($good) { $C.Good } else { $C.Bad })
    [void]$chkList.Items.Add($it)
  }

  $winOk = [Environment]::OSVersion.Version.Major -ge 10
  AddRow "Windows 10/11" $winOk ([Environment]::OSVersion.VersionString)
  if (-not $winOk) { $ok = $false }

  AddRow "WSL installed" $info.WslPresent $(if ($info.WslPresent) { "wsl.exe found" } else { "not found" })
  if (-not $info.WslPresent) {
    $ok = $false
    $hint = "WSL is not installed. Click the button below - it runs 'wsl --install -d Ubuntu'.`nA RESTART is usually required afterwards, then run this installer again."
  }

  $ubuntu = $info.Distros | Where-Object { $_ -match "Ubuntu" } | Select-Object -First 1
  $hasUbuntu = [bool]$ubuntu
  AddRow "Ubuntu distribution" $hasUbuntu $(if ($hasUbuntu) { $ubuntu } else { "no Ubuntu distro registered" })
  if ($info.WslPresent -and -not $hasUbuntu) {
    $ok = $false
    $hint = "WSL is present but no Ubuntu distribution is installed.`nClick below to install it, then complete the Ubuntu first-run (it asks for a username and password)."
  }
  if ($hasUbuntu) { $script:Distro = (Clean-Name $ubuntu) }

  if ($hasUbuntu) {
    $probe = & wsl.exe -d $ubuntu -- bash -lc "echo READY" 2>$null
    $reachable = ($probe -join "") -match "READY"
    AddRow "Ubuntu responds" $reachable $(if ($reachable) { "shell OK" } else { "distro registered but not starting" })
    if (-not $reachable) {
      $ok = $false
      $hint = "Ubuntu is registered but its shell did not respond.`nOpen the Ubuntu app from the Start Menu once to finish first-run setup, then re-check."
    } else {
      $du = & wsl.exe -d $ubuntu -- bash -lc "df -BG --output=avail `$HOME | tail -1 | tr -d ' G'" 2>$null
      $free = 0; [int]::TryParse((($du -join "").Trim()), [ref]$free) | Out-Null
      $spaceOk = $free -ge 10
      AddRow "Free space in WSL" $spaceOk "$free GB available"
      if (-not $spaceOk -and $free -gt 0) {
        $hint = "Low disk space. Metamon's PyTorch and checkpoints need several GB."
      }
    }
  }

  if ($script:Root -match "\s") {
    AddRow "Install source path" $false "contains spaces: $($script:Root)"
    $ok = $false
    $hint = "The folder you extracted to contains a space:`n  $($script:Root)`n`nwsl.exe mishandles quoted paths. Move the folder somewhere without spaces (for example C:\PokeLab) and run the installer again."
  }

  $btnFixWsl.Visible = (-not $info.WslPresent) -or (-not $hasUbuntu)
  $chkHint.Text = $hint
  $btnNext.Enabled = $ok
  $script:ChecksOk = $ok
}

function Show-Page($n) {
  $script:Page = $n
  for ($i = 0; $i -lt $pages.Count; $i++) { $pages[$i].Visible = ($i -eq $n) }
  $names = @("Welcome", "System check", "Components", "Installing", "Finished", "Failed")
  $stepLbl.Text = "Step $([Math]::Min($n + 1, 5)) of 5  -  $($names[$n])"

  switch ($n) {
    0 { $btnBack.Enabled = $false; $btnNext.Text = "Next >"; $btnNext.Enabled = $true }
    1 { $btnBack.Enabled = $true;  $btnNext.Text = "Next >"; Update-Checks }
    2 { $btnBack.Enabled = $true;  $btnNext.Text = "Install"; $btnNext.Enabled = $true }
    3 { $btnBack.Enabled = $false; $btnNext.Enabled = $false; $btnNext.Text = "Installing..."
        $btnCancel.Enabled = $true }
    4 { $btnBack.Enabled = $false; $btnNext.Enabled = $true; $btnNext.Text = "Finish"
        $btnCancel.Enabled = $false }
    5 { $btnBack.Enabled = $true;  $btnNext.Enabled = $false; $btnNext.Text = "Finish" }
  }
}

function Start-Install {
  Show-Page 3
  $script:Engines = @("core")
  if ($cbMeta.Checked) { $script:Engines += "metamon" }
  if ($cbFoul.Checked) { $script:Engines += "foulplay" }
  $script:Target = $txtTarget.Text.Trim()
  if (-not $script:Target) { $script:Target = "~/pokelab" }
  $englist = ($script:Engines -join ",")

  $log.Clear()
  Add-Log "PokeLab installer"
  Add-Log "distro:   $($script:Distro)"
  Add-Log "engines:  $englist"
  Add-Log "target:   $($script:Target)"
  Add-Log "source:   $($script:Root)"
  Add-Log ("-" * 70)

  # Translate the Windows source path into a WSL path.
  Set-Stage 1 "Locating source files"
  $drive  = $script:Root.Substring(0, 1).ToLower()
  $rest   = $script:Root.Substring(2) -replace "\\", "/"
  $srcWsl = "/mnt/$drive$rest"
  $check  = (& wsl.exe -d "$($script:Distro)" -- bash -lc "test -f '$srcWsl/pokelab.py' && echo FOUND" 2>$null) -join ""
  if ($check -notmatch "FOUND") {
    $alt = (& wsl.exe -d "$($script:Distro)" -- wslpath -a $script:Root 2>$null) -join ""
    if ($alt.Trim()) { $srcWsl = $alt.Trim() }
  }
  Add-Log "source (WSL path): $srcWsl"

  if (-not (Test-Path (Join-Path $script:Root "setup\setup-wsl.sh"))) {
    Add-Log "!! setup/setup-wsl.sh not found next to the installer."
    $lblFail.Text = "The installer could not find setup/setup-wsl.sh.`n`nMake sure you extracted the FULL zip and are running Install-PokeLab.bat from inside the extracted folder - not from inside the zip viewer."
    Show-Page 5
    return
  }

  # Round-trip test: proves the distro name is usable before committing to a
  # 30-minute install. This is what would have caught the BOM problem instantly.
  Set-Stage 2 "Testing WSL connection"
  $codes = ($script:Distro.ToCharArray() | ForEach-Object { "U+{0:X4}" -f [int]$_ }) -join " "
  Add-Log "distro codepoints: $codes"
  $rt = (& wsl.exe -d "$($script:Distro)" -- bash -lc "echo POKELAB_RT_OK" 2>&1) -join ""
  $rt = $rt -replace "\u0000", ""
  if ($rt -notmatch "POKELAB_RT_OK") {
    Add-Log "!! WSL round-trip failed. Raw reply: '$rt'"
    $lblFail.Text = "Could not run a command inside WSL.`n`nDistro tried: '$($script:Distro)'`nWSL replied: $rt`n`nTry from a console:`n    wsl -l -v`n    wsl -d Ubuntu -- echo hello`n`nIf 'wsl -l -v' lists Ubuntu but the installer cannot use it, run the`ncommand-line install instead (docs/INSTALL.md, 'Command line' section)."
    Show-Page 5
    return
  }
  Add-Log "WSL round-trip OK"
  if ($script:Distro -match "\s") {
    Add-Log "!! distro name contains a space: '$($script:Distro)'"
    $lblFail.Text = "The WSL distribution name contains a space:`n  '$($script:Distro)'`n`nwsl.exe cannot be given a quoted distro name reliably. Install from the command line instead:`n`n    wsl -d ""$($script:Distro)""`n    cd $srcWsl`n    bash setup/setup-wsl.sh --yes --engines $englist"
    Show-Page 5
    return
  }

  # sudo needs a password on first use; tell the user rather than appearing hung.
  Add-Log ""
  Add-Log "NOTE: if this pauses, switch to the Ubuntu window - sudo may be"
  Add-Log "      asking for your WSL password."
  Add-Log ""

  # wsl.exe does NOT strip quotes around the -d value when it parses its own
  # command line. Passing -d "Ubuntu" via ProcessStartInfo.Arguments makes it
  # look for a distro literally named  "Ubuntu"  (quotes included) and fail with
  # WSL_E_DISTRO_NOT_FOUND -- even though the identical PowerShell-native call
  # works, because PowerShell omits quotes when the value has no spaces.
  #
  # So: no quoting at all on the command line. The whole bash command goes into
  # a generated script file instead, which also removes every nested quote.
  $script:RunShWin = Join-Path $script:Root ".pokelab-run.sh"
  $runShWsl = "$srcWsl/.pokelab-run.sh"

  # sudo needs a password and there is no terminal attached, so a plain run
  # would hang forever with no output. Pre-authenticate over stdin instead.
  $needPw = $false
  $sudoTest = (& wsl.exe -d $script:Distro -- bash -lc "sudo -n true 2>/dev/null && echo NOPW || echo NEEDPW" 2>&1) -join ""
  $sudoTest = $sudoTest -replace "\u0000", ""
  if ($sudoTest -match "NEEDPW") { $needPw = $true }
  Add-Log $(if ($needPw) { "sudo requires a password" } else { "sudo is passwordless" })

  $pw = ""
  if ($needPw) {
    $pw = Get-SudoPassword
    if ($null -eq $pw) {
      Add-Log "cancelled at password prompt"
      $lblFail.Text = "Installation needs your WSL (Ubuntu) password to install system packages with sudo.`n`nThis is the password you set the first time you opened Ubuntu - not your Windows password."
      Show-Page 5
      return
    }
  }

  $lines = @(
    "#!/usr/bin/env bash",
    "cd '$srcWsl' || exit 1",
    "if ! sudo -n true 2>/dev/null; then",
    "  # sudo -S reads the password line straight from THIS script's stdin,",
    "  # which the installer has pointed at the password file. No printf, no",
    "  # read, no shell escaping - an earlier version mangled the newline here",
    "  # and made every correct password look wrong.",
    "  if sudo -S -v >/dev/null 2>&1; then",
    "    echo 'SUDO_OK'",
    "  else",
    "    echo 'SUDO_AUTH_FAILED'",
    "    exit 9",
    "  fi",
    "  ( while true; do sudo -n -v >/dev/null 2>&1; sleep 60; done ) &",
    "  KEEPALIVE=`$!",
    "  trap 'kill `$KEEPALIVE 2>/dev/null' EXIT",
    "fi",
    "# stdin is closed for the installer proper so nothing consumes stray input",
    "bash setup/setup-wsl.sh --yes --engines '$englist' --target '$($script:Target)' --src '$srcWsl' </dev/null 2>&1",
    "exit `$?"
  )
  [System.IO.File]::WriteAllText($script:RunShWin, (($lines -join "`n") + "`n"),
                                 (New-Object System.Text.UTF8Encoding($false)))

  # The password goes to the child on stdin, never on the command line and
  # never into the log. The file is deleted as soon as the process starts.
  $script:StdinFile = [System.IO.Path]::GetTempFileName()
  [System.IO.File]::WriteAllText($script:StdinFile, "$pw`n",
                                 (New-Object System.Text.UTF8Encoding($false)))
  $pw = $null

  $script:OutFile = [System.IO.Path]::GetTempFileName()
  $script:ErrFile = [System.IO.Path]::GetTempFileName()
  $script:Pos = @{ OutPos = 0; ErrPos = 0 }
  $script:StartTime = Get-Date
  $script:LastOutput = Get-Date

  Add-Log "command: wsl.exe -d $($script:Distro) -e bash $runShWsl"
  Add-Log ("-" * 70)

  try {
    $script:Proc = Start-Process -FilePath "wsl.exe" `
      -ArgumentList @("-d", $script:Distro, "-e", "bash", $runShWsl) `
      -RedirectStandardOutput $script:OutFile `
      -RedirectStandardError  $script:ErrFile `
      -RedirectStandardInput  $script:StdinFile `
      -NoNewWindow -PassThru
  } catch {
    Add-Log "!! could not start wsl.exe: $_"
    $lblFail.Text = "Could not launch wsl.exe.`n`n$_"
    Show-Page 5
    return
  }

  # Timer ticks on the UI thread, so the window stays responsive no matter how
  # long the child stays silent.
  $script:Timer = New-Object System.Windows.Forms.Timer
  $script:Timer.Interval = 300
  $script:Timer.Add_Tick({ On-Tick })
  $script:Timer.Start()
}

function On-Tick {
  Pump-Output

  $elapsed = (Get-Date) - $script:StartTime
  $quiet = (Get-Date) - $script:LastOutput
  $hb = "elapsed {0:mm\:ss}" -f $elapsed
  if ($quiet.TotalSeconds -gt 20) {
    $hb += ("  -  working, no output for {0:N0}s (normal during npm and PyTorch)" -f $quiet.TotalSeconds)
  }
  $lblHeartbeat.Text = $hb

  if ($script:Cancel -and $script:Proc -and -not $script:Proc.HasExited) {
    Add-Log "cancelling..."
    Stop-InstallProcess
  }

  if ($script:Proc -and $script:Proc.HasExited) {
    $script:Timer.Stop()
    Start-Sleep -Milliseconds 250
    Pump-Output                      # drain anything written just before exit
    $script:LastExit = $script:Proc.ExitCode
    Finish-Install
  }
}

function Finish-Install {
  foreach ($f in @($script:StdinFile, $script:RunShWin)) {
    if ($f) { Remove-Item $f -Force -ErrorAction SilentlyContinue }
  }
  $lblHeartbeat.Text = ""
  $text = $log.Text

  if ($script:Cancel) {
    $lblFail.Text = "Installation was cancelled.`n`nNothing outside WSL was changed. Re-running the installer resumes rather than starting over."
    Show-Page 5
    return
  }
  if ($text -match "SUDO_AUTH_FAILED") {
    $lblFail.Text = "sudo rejected the password.`n`nCheck it by hand in a console:`n    wsl -d $($script:Distro)`n    sudo -v`n`nIf that works but the installer does not, skip the GUI and install directly:`n    wsl -d $($script:Distro)`n    cd $srcWsl`n    bash setup/setup-wsl.sh --yes --engines $englist`n`nTo reset the Ubuntu password:`n    wsl -d $($script:Distro) -u root passwd <your-ubuntu-username>"
    Show-Page 5
    return
  }
  if ($text -match "INSTALL_PATH:(.+)") {
    $script:Target = $Matches[1].Trim()   # absolute, tilde already expanded
  }
  if ($text -match "INSTALL_RESULT:SUCCESS") {
    $script:Installed = $true
    Set-Stage 100 "Complete"
    $extra = ""
    if ($text -match "optional components that did not install: (.*)") {
      $extra = "`n`nNote: these optional parts failed and can be retried later:`n  $($Matches[1])`nPokeLab still works without them - the scripted engine needs none."
    }
    $lblFinish.Text = "PokeLab is installed in WSL at $($script:Target).`n`nThe control hub opens as a normal window on your Windows desktop.`n`nFirst steps:`n  1. Teams tab - paste your Pokepaste URL, save it`n  2. Teams tab - generate a meta team gauntlet`n  3. Run tab - press Start$extra"
    Show-Page 4
  } else {
    $lblFail.Text = "The install did not report success (exit code $($script:LastExit)).`n`nThe log above shows where it stopped. Common causes:`n  - no internet connection inside WSL`n  - out of disk space`n  - a package download failed`n`nRe-running is safe: completed steps are skipped."
    Show-Page 5
  }
}

function Get-SudoPassword {
  $dlg = New-Object System.Windows.Forms.Form
  $dlg.Text = "WSL password"
  $dlg.Size = New-Object System.Drawing.Size(440, 230)
  $dlg.StartPosition = "CenterParent"
  $dlg.FormBorderStyle = "FixedDialog"
  $dlg.MaximizeBox = $false; $dlg.MinimizeBox = $false
  $dlg.BackColor = $C.Bg

  $dlg.Controls.Add((New-Label "Ubuntu needs your password" 20 18 380 24 $C.Fg 11 $true))
  $dlg.Controls.Add((New-Label "Installing system packages requires sudo. This is the password`nyou set when you first opened Ubuntu - NOT your Windows password.`nIt is sent straight to sudo and never written to the log." 20 46 400 60 $C.Mut 9 $false))

  $tb = New-Object System.Windows.Forms.TextBox
  $tb.Location = New-Object System.Drawing.Point(20, 112)
  $tb.Size = New-Object System.Drawing.Size(390, 26)
  $tb.UseSystemPasswordChar = $true
  $tb.BackColor = $C.Panel; $tb.ForeColor = $C.Fg; $tb.BorderStyle = "FixedSingle"
  $dlg.Controls.Add($tb)

  $okB = New-Object System.Windows.Forms.Button
  $okB.Text = "Continue"; $okB.Location = New-Object System.Drawing.Point(230, 150)
  $okB.Size = New-Object System.Drawing.Size(85, 30)
  $okB.FlatStyle = "Flat"; $okB.FlatAppearance.BorderSize = 0
  $okB.BackColor = $C.Acc; $okB.ForeColor = [System.Drawing.Color]::Black
  $okB.DialogResult = [System.Windows.Forms.DialogResult]::OK
  $dlg.Controls.Add($okB)

  $cxB = New-Object System.Windows.Forms.Button
  $cxB.Text = "Cancel"; $cxB.Location = New-Object System.Drawing.Point(325, 150)
  $cxB.Size = New-Object System.Drawing.Size(85, 30)
  $cxB.FlatStyle = "Flat"; $cxB.FlatAppearance.BorderSize = 0
  $cxB.BackColor = [System.Drawing.Color]::FromArgb(45, 50, 62); $cxB.ForeColor = $C.Fg
  $cxB.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
  $dlg.Controls.Add($cxB)

  $dlg.AcceptButton = $okB; $dlg.CancelButton = $cxB
  $r = $dlg.ShowDialog($form)
  $val = $tb.Text
  $dlg.Dispose()
  if ($r -eq [System.Windows.Forms.DialogResult]::OK) { return $val }
  return $null
}

function New-Shortcut {
  try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $lnk = Join-Path $desktop "PokeLab.lnk"
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($lnk)
    $sc.TargetPath = "wsl.exe"
    # A tilde inside single quotes does NOT expand, which is why the previous
    # shortcut silently did nothing. $script:Target is now the absolute path
    # reported by the install script.
    $t = $script:Target -replace "^~", "`$HOME"
    $sc.Arguments = "-d $($script:Distro) -- bash -lc `"cd $t && ./start-pokelab.sh`""
    $sc.IconLocation = "$env:SystemRoot\System32\wsl.exe,0"
    $sc.Description = "PokeLab - local Pokemon team testing lab"
    $sc.WindowStyle = 7
    $sc.Save()
    return $true
  } catch {
    return $false
  }
}

function Start-PokeLab {
  $t = $script:Target -replace "^~", "`$HOME"
  Start-Process "wsl.exe" -ArgumentList @(
    "-d", $script:Distro, "--", "bash", "-lc",
    "cd $t && ./start-pokelab.sh"
  ) -WindowStyle Hidden
}

function Write-Launcher {
  # Regenerate PokeLab.bat with the distro and path actually used.
  $t = $script:Target -replace "^~", "`$HOME"
  $bat = @(
    "@echo off",
    "REM Launch PokeLab (installed in WSL). Generated by the installer.",
    "wsl.exe -d $($script:Distro) -- bash -lc `"cd $t && ./start-pokelab.sh`"",
    "if errorlevel 1 (",
    "    echo.",
    "    echo PokeLab did not start. Diagnose with:",
    "    echo   wsl -d $($script:Distro)",
    "    echo   cd $t ^&^& source .venv/bin/activate ^&^& python pokelab.py --doctor",
    "    pause",
    ")"
  )
  try {
    [System.IO.File]::WriteAllText((Join-Path $script:Root "PokeLab.bat"),
      (($bat -join "`r`n") + "`r`n"), [System.Text.Encoding]::ASCII)
  } catch { }
}

# ---------------------------------------------------------------- events
$btnNext.Add_Click({
  switch ($script:Page) {
    0 { Show-Page 1 }
    1 { Update-Checks; if ($script:ChecksOk) { Show-Page 2 } }
    2 { Start-Install }
    4 {
        if ($cbShortcut.Checked) {
          if (New-Shortcut) { } else { [System.Windows.Forms.MessageBox]::Show("Could not create the desktop shortcut.", "PokeLab") | Out-Null }
        }
        Write-Launcher
        if ($cbLaunch.Checked) { Start-PokeLab }
        $form.Close()
      }
    default { }
  }
})

$btnBack.Add_Click({
  if ($script:Page -eq 5) { Show-Page 2 }
  elseif ($script:Page -gt 0) { Show-Page ($script:Page - 1) }
})

$btnCancel.Add_Click({
  if ($script:Page -eq 3) {
    $r = [System.Windows.Forms.MessageBox]::Show(
      "Cancel the installation?", "PokeLab",
      [System.Windows.Forms.MessageBoxButtons]::YesNo)
    if ($r -eq "Yes") { $script:Cancel = $true; $lblStage.Text = "Cancelling..." }
  } else {
    $form.Close()
  }
})

$btnRecheck.Add_Click({ Update-Checks })

$btnFixWsl.Add_Click({
  $msg = "This runs:`n`n    wsl --install -d Ubuntu`n`nIt needs administrator rights and usually requires a RESTART.`n`nAfter restarting, open Ubuntu once from the Start Menu to set your username and password, then run this installer again.`n`nProceed?"
  $r = [System.Windows.Forms.MessageBox]::Show($msg, "Install WSL",
        [System.Windows.Forms.MessageBoxButtons]::YesNo)
  if ($r -eq "Yes") {
    try {
      Start-Process "powershell.exe" -Verb RunAs -ArgumentList @(
        "-NoExit", "-Command", "wsl --install -d Ubuntu")
    } catch {
      [System.Windows.Forms.MessageBox]::Show("Could not elevate. Open PowerShell as administrator and run:  wsl --install -d Ubuntu", "PokeLab") | Out-Null
    }
  }
})

$btnSaveLog.Add_Click({
  try {
    $p = Join-Path ([Environment]::GetFolderPath("Desktop")) "pokelab-install-log.txt"
    $log.Text | Out-File -FilePath $p -Encoding UTF8
    [System.Windows.Forms.MessageBox]::Show("Saved to:`n$p", "PokeLab") | Out-Null
  } catch {
    [System.Windows.Forms.MessageBox]::Show("Could not save the log.", "PokeLab") | Out-Null
  }
})

$form.Add_FormClosing({
  param($eventSender, $e)
  if ($script:Page -eq 3 -and -not $script:Installed -and -not $script:Cancel) {
    $r = [System.Windows.Forms.MessageBox]::Show(
      "Installation is still running. Quit anyway?", "PokeLab",
      [System.Windows.Forms.MessageBoxButtons]::YesNo)
    if ($r -eq "No") { $e.Cancel = $true } else { $script:Cancel = $true; Stop-InstallProcess }
  }
})

Show-Page 0
[void]$form.ShowDialog()
