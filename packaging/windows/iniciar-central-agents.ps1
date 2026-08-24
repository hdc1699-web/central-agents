[CmdletBinding()]
param(
    [string]$ArquivoDistribuicao
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ArquivoDistribuicao) {
    $ArquivoDistribuicao = Join-Path $PSScriptRoot "distribuicao-wsl.txt"
}

Add-Type -AssemblyName PresentationFramework

function Show-ErrorMessage {
    param([string]$Message)

    [System.Windows.MessageBox]::Show(
        $Message,
        "Central de Agentes",
        [System.Windows.MessageBoxButton]::OK,
        [System.Windows.MessageBoxImage]::Error
    ) | Out-Null
}

try {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        throw "O WSL não está instalado. Execute novamente o instalador da Central de Agentes."
    }

    if (-not (Test-Path -LiteralPath $ArquivoDistribuicao)) {
        throw "A instalação no Ubuntu ainda não foi concluída. Use o atalho 'Concluir ou reparar instalação'."
    }

    $distribution = (Get-Content -Raw -LiteralPath $ArquivoDistribuicao).Trim()
    if (-not $distribution) {
        throw "A distribuição Ubuntu registrada é inválida."
    }

    & wsl.exe -d $distribution -- /usr/bin/central-agents-gui
    if ($LASTEXITCODE -ne 0) {
        throw "O Ubuntu não conseguiu abrir a Central de Agentes. Use o atalho de reparação e tente novamente."
    }
}
catch {
    Show-ErrorMessage -Message $_.Exception.Message
    exit 1
}
