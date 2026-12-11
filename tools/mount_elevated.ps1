param(
    [Parameter(Mandatory = $true)][string]$Tibx,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$WorkDir = (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)),
    [int]$WaitSeconds = 120
)

$ErrorActionPreference = 'Continue'
$log = Join-Path $WorkDir 'tools\mount.log'
function Log([string]$m) {
    $line = "{0:HH:mm:ss} {1}" -f (Get-Date), $m
    Add-Content -Path $log -Value $line
    Write-Host $line
}

Set-Content -Path $log -Value "=== mount_elevated start ==="
Log "tibx       : $Tibx"
Log "out        : $Out"
$isAdmin = [bool](New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Log "admin      : $isAdmin"
if (-not $isAdmin) {
    Log "ERRORE: questa console NON e' elevata. Avvia 'Terminal (Admin)' e rilancia il comando."
    Log "=== mount_elevated end ==="
    exit 1
}

if (-not (Test-Path -LiteralPath $Tibx)) { Log "ERRORE: file non trovato"; exit 2 }

# 1. avvia il servizio Tib Mounter
try {
    $svc = Get-Service -Name 'Tib Mounter Service' -ErrorAction Stop
    if ($svc.Status -ne 'Running') {
        Log "avvio servizio Tib Mounter..."
        Start-Service -Name 'Tib Mounter Service' -ErrorAction Stop
        Start-Sleep -Seconds 3
    }
    Log "servizio   : $((Get-Service -Name 'Tib Mounter Service').Status)"
} catch {
    Log "ERRORE servizio: $($_.Exception.Message)"
}

$before = @(Get-PSDrive -PSProvider FileSystem | Select-Object -ExpandProperty Name)
Log "drive prima: $($before -join ',')"

# 2. mount via CLI di True Image
$ti = 'C:\Program Files\Acronis\TrueImageHome\TrueImage.exe'
$launched = $false
foreach ($arg in @('/mount_image', '/mount')) {
    try {
        Start-Process -FilePath $ti -ArgumentList @($arg, "`"$Tibx`"") -ErrorAction Stop
        Log "avviato TrueImage.exe $arg"
        $launched = $true
        break
    } catch {
        Log "TrueImage.exe $arg fallito: $($_.Exception.Message)"
    }
}
if (-not $launched) { Log "ERRORE: impossibile avviare TrueImage.exe"; exit 3 }

# 3. attende la comparsa di nuovi volumi
$new = @()
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 3
    $now = @(Get-PSDrive -PSProvider FileSystem | Select-Object -ExpandProperty Name)
    $new = @($now | Where-Object { $_ -notin $before })
    if ($new.Count -gt 0) { break }
}
Log "drive dopo : $((@(Get-PSDrive -PSProvider FileSystem | Select-Object -ExpandProperty Name)) -join ',')"
Log "nuovi      : $($new -join ',')"

if ($new.Count -eq 0) {
    Log "NESSUN NUOVO VOLUME: il mount non e' avvenuto."
    exit 4
}

# 4. mappa volume -> disco fisico e copia
$python = 'C:\Python315\python.exe'
$dumped = $false
foreach ($letter in $new) {
    $diskNum = $null
    try {
        $part = Get-Partition -DriveLetter $letter -ErrorAction Stop
        $diskNum = $part.DiskNumber
        Log "volume $letter -> PhysicalDrive$diskNum"
    } catch {
        Log "impossibile mappare $letter : $($_.Exception.Message)"
    }

    $target = if ($new.Count -eq 1) { $Out } else { [IO.Path]::ChangeExtension($Out, ".$letter.img") }
    Log "copia $letter -> $target"

    $args = @('tools\dump.py', 'dump', '--out', $target)
    if ($diskNum -ne $null) { $args += @('--disk', "$diskNum") } else { $args += @('--volume', $letter) }

    $p = Start-Process -FilePath $python -ArgumentList $args -NoNewWindow -Wait -PassThru `
        -WorkingDirectory $WorkDir `
        -RedirectStandardOutput (Join-Path $WorkDir 'tools\dump.out.txt') `
        -RedirectStandardError (Join-Path $WorkDir 'tools\dump.err.txt')
    Log "dump exit=$($p.ExitCode)"
    Get-Content (Join-Path $WorkDir 'tools\dump.out.txt') -ErrorAction SilentlyContinue | ForEach-Object { Log "  $_" }
    Get-Content (Join-Path $WorkDir 'tools\dump.err.txt') -ErrorAction SilentlyContinue | ForEach-Object { Log "  ERR $_" }
    if ((Test-Path -LiteralPath $target) -and ((Get-Item -LiteralPath $target).Length -gt 0)) { $dumped = $true }
}

if ($dumped) { Log "COMPLETATO" } else { Log "DUMP FALLITO" }
Log "=== mount_elevated end ==="
