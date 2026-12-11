param(
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$WorkDir = (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)),
    [int]$Disk = -1,
    [double]$SizeGb = 0
)

$log = Join-Path $WorkDir 'tools\dump_run.log'
function Log([string]$m) { Add-Content -Path $log -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $m) }

Set-Content -Path $log -Value "=== dump_elevated ==="
$isAdmin = [bool](New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Log "admin: $isAdmin"
if (-not $isAdmin) { Log "ERRORE: serve elevazione"; exit 1 }

$python = 'C:\Python315\python.exe'
$args = @('tools\dump.py')
if ($Disk -ge 0) { $args += @('dump', '--disk', "$Disk") }
else {
    $args += @('auto')
    if ($SizeGb -gt 0) { $args += @('--size-gb', "$SizeGb") }
}
$args += @('--out', $Out)

Log "comando: python $($args -join ' ')"
$p = Start-Process -FilePath $python -ArgumentList $args -NoNewWindow -Wait -PassThru `
    -WorkingDirectory $WorkDir `
    -RedirectStandardOutput (Join-Path $WorkDir 'tools\dump.out.txt') `
    -RedirectStandardError (Join-Path $WorkDir 'tools\dump.err.txt')

Log "exit: $($p.ExitCode)"
Get-Content (Join-Path $WorkDir 'tools\dump.out.txt') -ErrorAction SilentlyContinue | ForEach-Object { Log "  $_" }
Get-Content (Join-Path $WorkDir 'tools\dump.err.txt') -ErrorAction SilentlyContinue | ForEach-Object { Log "  ERR $_" }
Log "=== fine ==="
