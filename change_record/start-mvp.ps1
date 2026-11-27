param(
    [Parameter(Mandatory=$true)][string]$MemoryModel,
    [string]$MemoryBaseUrl = '',
    [string]$ConfigPath = '',
    [string]$ProfilePath = '',
    [int]$RecentTurns = 4,
    [int]$MemoryTokens = 4000,
    [int]$UnitTokens = 1000,
    [int]$UnitMaxTokens = 2000,
    [int]$UnitIdleSeconds = 60,
    [int]$WriterWorkers = 2,
    [int]$DreamNotes = 8,
    [int]$DreamWaitSeconds = 900,
    [ValidateSet('dense','hybrid')][string]$RetrievalMode = 'hybrid',
    [ValidateSet('json_schema','json_object')][string]$JsonMode = 'json_schema',
    [ValidateSet('max_completion_tokens','max_tokens')][string]$TokenField = 'max_completion_tokens',
    [switch]$PrepareOnly,
    [switch]$EnableDream,
    [switch]$DownloadModels
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$project = Split-Path -Parent $repo
if (-not $ProfilePath) { $ProfilePath = Join-Path $project 'MemoryMVP' }
$ProfilePath = [System.IO.Path]::GetFullPath($ProfilePath)
$nativePython = Join-Path $repo '.venv\Scripts\python.exe'
$flexPython = Join-Path $project 'Flex-Amem\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $flexPython)) { throw 'Install the Flex-Amem environment first.' }
$prepareArgs = @((Join-Path $PSScriptRoot 'prepare_mvp.py'), '--profile', $ProfilePath, '--memory-model', $MemoryModel)
$prepareArgs += @('--json-mode', $JsonMode, '--token-field', $TokenField)
if ($ConfigPath) { $prepareArgs += @('--source-config', $ConfigPath) }
if ($MemoryBaseUrl) { $prepareArgs += @('--memory-base-url', $MemoryBaseUrl) }
& $nativePython @prepareArgs
if ($LASTEXITCODE -ne 0) { throw 'MVP profile preparation failed.' }
$env:NANOBOT_MEMORY_MODE = 'flexamem'
$env:NANOBOT_FLEX_PYTHON = $flexPython
$env:NANOBOT_FLEX_RECENT_TURNS = [string]$RecentTurns
$env:NANOBOT_FLEX_MEMORY_TOKENS = [string]$MemoryTokens
$env:NANOBOT_FLEX_UNIT_TARGET = [string]$UnitTokens
$env:NANOBOT_FLEX_UNIT_MAX = [string]$UnitMaxTokens
$env:NANOBOT_FLEX_UNIT_IDLE = [string]$UnitIdleSeconds
$env:NANOBOT_FLEX_WRITER_WORKERS = [string]$WriterWorkers
$env:NANOBOT_FLEX_DREAM_THRESHOLD = [string]$DreamNotes
$env:NANOBOT_FLEX_DREAM_WAIT = [string]$DreamWaitSeconds
$env:NANOBOT_FLEX_RETRIEVAL = $RetrievalMode
$env:NANOBOT_FLEX_DREAM = if ($EnableDream) { '1' } else { '0' }
$env:FLEXAMEM_MODELS = Join-Path $ProfilePath 'memory-models.json'
$cacheRoot = Join-Path $ProfilePath 'workspace\.flexamem\cache'
$env:HF_HOME = Join-Path $cacheRoot 'huggingface'
$env:TIKTOKEN_CACHE_DIR = Join-Path $cacheRoot 'tiktoken'
if ($DownloadModels) {
    New-Item -ItemType Directory -Force -Path $cacheRoot | Out-Null
    & $flexPython (Join-Path $project 'Flex-Amem\prepare_models.py') --cache-root $cacheRoot
    if ($LASTEXITCODE -ne 0) { throw 'Tokenizer or embedding-model download failed.' }
}
if ($PrepareOnly) { Write-Host 'Profile prepared; no model API was called.'; return }
if (-not $env:FLEXAMEM_API_KEY) { throw 'Set FLEXAMEM_API_KEY for the memory model in this terminal first. Do not put it in source files.' }
Set-Location -LiteralPath $repo
& $nativePython -m nanobot webui --config (Join-Path $ProfilePath 'nanobot.json') --workspace (Join-Path $ProfilePath 'workspace') --port 8766 --gateway-port 18767 --no-open
if ($LASTEXITCODE -ne 0) { throw 'MVP WebUI stopped with an error.' }
