[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Versao = "0.1.0",
    [string]$PacoteDeb
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $PacoteDeb) {
    $PacoteDeb = Join-Path $PSScriptRoot "..\..\..\central-agents_${Versao}_all.deb"
}

$script = Join-Path $PSScriptRoot "CentralAgents.iss"
$deb = Get-Item -LiteralPath $PacoteDeb -ErrorAction Stop

$compilerCommand = Get-Command ISCC.exe -ErrorAction SilentlyContinue
$compilerCandidates = @(
    if ($compilerCommand) { $compilerCommand.Source }
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

$compiler = $compilerCandidates | Select-Object -First 1
if (-not $compiler) {
    throw "Inno Setup não encontrado. Instale com: winget install --id JRSoftware.InnoSetup --exact"
}

Write-Host "Construindo o instalador da Central de Agentes $Versao..."
& $compiler "/DAppVersion=$Versao" "/DDebPackage=$($deb.FullName)" $script

if ($LASTEXITCODE -ne 0) {
    throw "O compilador do Inno Setup terminou com o código $LASTEXITCODE."
}

$output = Join-Path $PSScriptRoot "output\Central-de-Agentes-Setup-$Versao.exe"
if (-not (Test-Path -LiteralPath $output)) {
    throw "O instalador não foi encontrado em $output."
}

Write-Host "Instalador criado: $output" -ForegroundColor Green
