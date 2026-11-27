param(
    [string]$Checkout = 'E:\workspace\MemNanobot-share'
)
$ErrorActionPreference = 'Stop'
$Checkout = [IO.Path]::GetFullPath($Checkout)
if (-not (Test-Path -LiteralPath (Join-Path $Checkout '.git'))) {
    throw "Prepared publishing checkout not found: $Checkout"
}
$remote = git -C $Checkout remote get-url origin
if ($LASTEXITCODE -ne 0 -or $remote.TrimEnd('/') -notin @('https://github.com/LanLeZ/MemNanobot.git','https://github.com/LanLeZ/MemNanobot')) {
    throw 'Unexpected origin; refusing to publish to a different repository.'
}
Write-Host 'Publishing the prepared source snapshot to LanLeZ/MemNanobot (main).'
git -C $Checkout push --set-upstream origin main
if ($LASTEXITCODE -ne 0) {
    throw 'Push failed. Sign in using your Git credential manager and retry. No force push was used.'
}
