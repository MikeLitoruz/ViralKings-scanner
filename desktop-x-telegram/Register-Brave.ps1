$ErrorActionPreference = 'Stop'
$manifest = (Resolve-Path -LiteralPath "$PSScriptRoot\platforms\brave\host.json").Path
$registry = 'HKCU:\Software\Google\Chrome\NativeMessagingHosts\nl.videokings.scanner'
if (Test-Path -LiteralPath $registry) {
    $old = (Get-Item -LiteralPath $registry).GetValue('')
    if ($old -and $old -ne $manifest) { throw 'Another scanner owns this registration.' }
}
New-Item -Path $registry -Force | Out-Null
Set-Item -LiteralPath $registry -Value $manifest
if ((Get-Item -LiteralPath $registry).GetValue('') -ne $manifest) { throw 'Host registration failed.' }
Write-Output 'Registered in the shared Chrome / Brave host namespace for this Windows user. Load brave-extension in Brave.'
