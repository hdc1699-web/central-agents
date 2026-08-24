# Instalador para Windows

O instalador Windows empacota o mesmo arquivo `.deb` usado no Ubuntu. Ele não
é uma versão nativa da interface: a Central continua executando no Ubuntu pelo
WSL 2 e exibe a janela no desktop do Windows por meio do WSLg.

## Experiência de instalação

- Se Ubuntu e WSLg já estiverem prontos, o instalador configura o pacote e cria
  os atalhos **Central de Agentes** e **Concluir ou reparar instalação**.
- Se o WSL ainda não estiver ativo, o Windows solicitará permissão de
  administrador. Uma reinicialização pode ser necessária.
- A primeira inicialização do Ubuntu ainda exige que o usuário escolha o nome e
  a senha da conta Linux. Depois disso, o atalho de reparação conclui o pacote.
- A desinstalação remove o pacote do Ubuntu, mas preserva as configurações
  pessoais da Central.

## Construir o `.exe`

Requisitos:

- Windows 10 versão 2004 ou mais recente, ou Windows 11;
- pacote `central-agents_0.1.0_all.deb` já construído;
- Inno Setup.

Instale o compilador:

```powershell
winget install --id JRSoftware.InnoSetup --exact
```

Na raiz do repositório, execute:

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\construir-instalador.ps1 `
  -PacoteDeb "C:\caminho\central-agents_0.1.0_all.deb"
```

O resultado será criado em:

```text
packaging\windows\output\Central-de-Agentes-Setup-0.1.0.exe
```

## Verificar os pré-requisitos sem alterar o sistema

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\windows\instalar-no-wsl.ps1 `
  -VerificarSomente
```

## Testes manuais previstos

1. Windows com Ubuntu, WSL 2 e WSLg já configurados.
2. Windows com WSL ativo, mas sem Ubuntu.
3. Windows sem WSL, incluindo reinicialização.
4. Atualização sobre uma versão anterior.
5. Remoção pelo painel **Aplicativos instalados**.
