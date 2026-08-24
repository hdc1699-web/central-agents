[CmdletBinding()]
param(
    [string]$PacoteDeb,
    [string]$ArquivoDistribuicao,
    [switch]$Remover,
    [switch]$VerificarSomente
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ArquivoDistribuicao) {
    $ArquivoDistribuicao = Join-Path $PSScriptRoot "distribuicao-wsl.txt"
}

function Get-WslDistributions {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        return @()
    }

    $output = & wsl.exe --list --quiet 2>$null
    if ($LASTEXITCODE -ne 0) {
        return @()
    }

    return @(
        $output |
            ForEach-Object { ($_ -replace "`0", "").Trim() } |
            Where-Object { $_ }
    )
}

function Get-UbuntuDistribution {
    param([string[]]$Distributions)

    if (Test-Path -LiteralPath $ArquivoDistribuicao) {
        $saved = (Get-Content -Raw -LiteralPath $ArquivoDistribuicao).Trim()
        if ($saved -and $Distributions -contains $saved) {
            return $saved
        }
    }

    $exact = $Distributions | Where-Object { $_ -eq "Ubuntu" } | Select-Object -First 1
    if ($exact) {
        return $exact
    }

    return $Distributions |
        Where-Object { $_ -like "Ubuntu*" } |
        Select-Object -First 1
}

function Install-Ubuntu {
    Write-Host "O Ubuntu ainda não está disponível no WSL." -ForegroundColor Yellow
    Write-Host "O Windows solicitará permissão de administrador para prepará-lo."

    $process = Start-Process -FilePath "$env:SystemRoot\System32\wsl.exe" `
        -ArgumentList @("--install", "-d", "Ubuntu") `
        -Verb RunAs -Wait -PassThru

    if ($process.ExitCode -ne 0) {
        throw "A instalação do WSL/Ubuntu terminou com o código $($process.ExitCode)."
    }

    Write-Host "WSL preparado. Reinicie o Windows quando solicitado e execute" -ForegroundColor Yellow
    Write-Host "'Concluir ou reparar instalação' no menu Iniciar."
    exit 3010
}

function Initialize-Distribution {
    param([string]$Distribution)

    & wsl.exe -d $Distribution -- /bin/true 2>$null
    if ($LASTEXITCODE -eq 0) {
        return
    }

    Write-Host "Conclua a criação do usuário Ubuntu na janela que será aberta."
    Start-Process -FilePath "$env:SystemRoot\System32\wsl.exe" `
        -ArgumentList @("-d", $Distribution) -Wait

    & wsl.exe -d $Distribution -- /bin/true
    if ($LASTEXITCODE -ne 0) {
        throw "O Ubuntu ainda não concluiu a configuração inicial."
    }
}

function Test-WslGui {
    param([string]$Distribution)

    & wsl.exe -d $Distribution -- /bin/sh -lc 'test -n "$WAYLAND_DISPLAY" -o -n "$DISPLAY"' 2>$null
    return $LASTEXITCODE -eq 0
}

function ConvertTo-WslPath {
    param([string]$WindowsPath)

    if ($WindowsPath -notmatch '^([A-Za-z]):\\(.*)$') {
        throw "O pacote .deb deve estar em uma unidade local do Windows, como C:\\."
    }

    $drive = $Matches[1].ToLowerInvariant()
    $relativePath = $Matches[2] -replace '\\', '/'
    return "/mnt/$drive/$relativePath"
}

$distributions = Get-WslDistributions
$distribution = Get-UbuntuDistribution -Distributions $distributions

if (-not $distribution) {
    if ($VerificarSomente) {
        Write-Host "Ubuntu no WSL: não encontrado" -ForegroundColor Yellow
        exit 2
    }
    Install-Ubuntu
}

Initialize-Distribution -Distribution $distribution

if ($VerificarSomente) {
    & wsl.exe -d $distribution -- dpkg -s central-agents *> $null
    $packageInstalled = $LASTEXITCODE -eq 0

    [pscustomobject]@{
        Distribuicao = $distribution
        WSLg = Test-WslGui -Distribution $distribution
        PacoteInstalado = $packageInstalled
    } | Format-List
    exit 0
}

if ($Remover) {
    Write-Host "Removendo a Central de Agentes do $distribution..."
    & wsl.exe -d $distribution -u root -- apt-get remove -y central-agents
    if ($LASTEXITCODE -ne 0) {
        throw "Não foi possível remover o pacote central-agents."
    }

    if (Test-Path -LiteralPath $ArquivoDistribuicao) {
        Remove-Item -LiteralPath $ArquivoDistribuicao -Force
    }
    exit 0
}

if (-not $PacoteDeb) {
    throw "Informe o caminho do pacote .deb com -PacoteDeb."
}

$resolvedDeb = (Resolve-Path -LiteralPath $PacoteDeb).Path
$wslDeb = ConvertTo-WslPath -WindowsPath $resolvedDeb

Write-Host "Atualizando a lista de pacotes do $distribution..."
& wsl.exe -d $distribution -u root -- apt-get update
if ($LASTEXITCODE -ne 0) {
    throw "Não foi possível atualizar a lista de pacotes do Ubuntu."
}

Write-Host "Instalando a Central de Agentes..."
& wsl.exe -d $distribution -u root -- apt-get install -y $wslDeb
if ($LASTEXITCODE -ne 0) {
    throw "A instalação do pacote central-agents falhou."
}

Set-Content -LiteralPath $ArquivoDistribuicao -Value $distribution `
    -Encoding utf8 -NoNewline

if (-not (Test-WslGui -Distribution $distribution)) {
    Write-Warning "O ambiente gráfico do WSL não foi detectado. Execute 'wsl --update' e tente novamente."
}

Write-Host "Central de Agentes instalada com sucesso no $distribution." -ForegroundColor Green
