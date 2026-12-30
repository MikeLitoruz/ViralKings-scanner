param(
 [Parameter(Position=0)][string]$Video,
 [switch]$ShowBrowser,
 [string]$Out,
 [string]$BravePath,
 [switch]$UseBraveCookies,
 [string]$CookiesFile,
 [int]$SearchSeconds=300,
 [switch]$UpdateDownloader,
 [string]$DownloadUrl,
 [string]$Referer
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$mediaBin = Join-Path $PSScriptRoot 'bin'
if ((Test-Path -LiteralPath (Join-Path $mediaBin 'ffmpeg.exe') -PathType Leaf) -and
    (Test-Path -LiteralPath (Join-Path $mediaBin 'ffprobe.exe') -PathType Leaf)) {
    $env:PATH = $mediaBin + [IO.Path]::PathSeparator + $env:PATH
}

function Run-Checked([string]$Bin,[string[]]$Arguments) {
 & $Bin @Arguments
 if ($LASTEXITCODE -ne 0) {
   throw "Opdracht is mislukt (code $LASTEXITCODE): $Bin"
 }
}

try {
 foreach ($bin in @('ffmpeg','ffprobe')) {
   if (-not (Get-Command $bin -ErrorAction SilentlyContinue)) {
     throw "Ontbreekt in PATH: $bin"
   }
 }
 $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
 if (-not (Test-Path -LiteralPath $python)) {
   $py = Get-Command py.exe -ErrorAction SilentlyContinue
   if ($py) {
     Run-Checked 'py.exe' @('-3','-m','venv','.venv')
   } elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
     Run-Checked 'python.exe' @('-m','venv','.venv')
   } else {
     throw 'Python 3 ontbreekt. Installeer Python 3.11 of nieuwer.'
   }
 }
 $requirements = Join-Path $PSScriptRoot 'requirements.txt'
 $sha = [System.Security.Cryptography.SHA256]::Create()
 try {
   $digest = [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($requirements))) -replace '-',''
 } finally {
   $sha.Dispose()
 }
 $stamp = Join-Path $PSScriptRoot '.venv\requirements.sha256'
 if (-not (Test-Path -LiteralPath $stamp) -or (Get-Content -Raw $stamp).Trim() -ne $digest) {
   Write-Host '[INSTALL] Dependencies worden eenmalig geïnstalleerd...'
   Run-Checked $python @('-m','pip','install','-r',$requirements)
   [IO.File]::WriteAllText($stamp,$digest)
 }
 # A cached requirements stamp says nothing about deleted/corrupted modules.
 # This import check is lightweight and does not execute any development tests.
 $missingDependencies = $false
 try {
   & $python -c 'import yt_dlp,patchright,cv2,numpy,PIL' 2>$null | Out-Null
   if ($LASTEXITCODE -ne 0) { $missingDependencies = $true }
 } catch { $missingDependencies = $true }
 if ($missingDependencies) {
   Write-Host '[INSTALL] Een of meer Python-pakketten ontbreken; dependencies worden hersteld.'
   Run-Checked $python @('-m','pip','install','-r',$requirements)
 }
 if ($UpdateDownloader) {
   Write-Host '[UPDATE] yt-dlp en yt-dlp-ejs worden op verzoek bijgewerkt...'
   Run-Checked $python @('-m','pip','install','--upgrade','yt-dlp','yt-dlp-ejs')
 }
 if ($BravePath) { $env:VSF_BRAVE_PATH = $BravePath }
 if ($UseBraveCookies) { $env:VSF_USE_BRAVE_COOKIES = '1' }
 if ($CookiesFile) {
   $env:VSF_COOKIE_FILE = (Resolve-Path -LiteralPath $CookiesFile -ErrorAction Stop).Path
 }
 if ($DownloadUrl) {
   $parameters = @('main.py','--download-url',$DownloadUrl)
   if ($Out) { $parameters += @('--out',$Out) }
   if ($Referer) { $parameters += @('--referer',$Referer) }
   Run-Checked $python $parameters
   exit 0
 }
 if ([string]::IsNullOrWhiteSpace($Video)) {
   throw 'Gebruik: .\run.cmd "C:\Videos\video.mp4" [-ShowBrowser] [-UpdateDownloader]'
 }
 $path = (Resolve-Path -LiteralPath $Video -ErrorAction Stop).Path
 $parameters = @('main.py',$path,'--search-seconds',"$SearchSeconds")
 if ($ShowBrowser) { $parameters += '--show-browser' }
 if ($Out) { $parameters += @('--out',$Out) }
 Run-Checked $python $parameters
} catch {
 [Console]::Error.WriteLine('FOUT: ' + $_.Exception.Message)
 exit 1
}
