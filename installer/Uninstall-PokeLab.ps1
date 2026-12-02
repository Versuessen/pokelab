# PokeLab Uninstaller
# Removes the WSL installation and the desktop shortcut.
# Does NOT remove WSL, Ubuntu, or Node — those may be used by other things.

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$distro = "Ubuntu"
$target = "~/pokelab"

$raw = & wsl.exe --list --quiet 2>$null
$found = @()
foreach ($r in $raw) { $n = ($r -replace "\0", "").Trim(); if ($n) { $found += $n } }
$ubuntu = $found | Where-Object { $_ -match "Ubuntu" } | Select-Object -First 1
if ($ubuntu) { $distro = $ubuntu }

$msg = @"
Remove PokeLab?

This deletes the install folder inside WSL:
    $distro : $target

That includes your teams, battle database and reports.

It does NOT remove WSL, Ubuntu, Node.js or Python.

Continue?
"@

$r = [System.Windows.Forms.MessageBox]::Show(
    $msg, "Uninstall PokeLab",
    [System.Windows.Forms.MessageBoxButtons]::YesNo,
    [System.Windows.Forms.MessageBoxIcon]::Warning)

if ($r -ne "Yes") { exit 0 }

$keep = [System.Windows.Forms.MessageBox]::Show(
    "Keep a backup of your teams and reports on the Desktop first?",
    "Backup", [System.Windows.Forms.MessageBoxButtons]::YesNo)

if ($keep -eq "Yes") {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $dest = Join-Path $desktop "pokelab-backup-$stamp"
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $destWsl = "/mnt/" + $dest.Substring(0,1).ToLower() + ($dest.Substring(2) -replace "\\","/")
    & wsl.exe -d "$distro" -- bash -lc "cp -r $target/teams $target/reports '$destWsl/' 2>/dev/null; echo done"
    [System.Windows.Forms.MessageBox]::Show("Backup saved to:`n$dest", "PokeLab") | Out-Null
}

& wsl.exe -d "$distro" -- bash -lc "rm -rf $target && echo REMOVED"

$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "PokeLab.lnk"
if (Test-Path $lnk) { Remove-Item $lnk -Force }

[System.Windows.Forms.MessageBox]::Show(
    "PokeLab has been removed.`n`nWSL, Ubuntu and their packages were left in place.",
    "Uninstall complete") | Out-Null
