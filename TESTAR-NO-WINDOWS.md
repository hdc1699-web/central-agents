# Testar no Windows 11

A Central usa GTK 3, VTE e WebKitGTK. Portanto, esta versão não é um programa
Windows nativo. O caminho suportado para teste no Windows 11 é o **WSL 2 com
WSLg**, que permite abrir a janela Linux diretamente no desktop do Windows.

## 1. Preparar o Windows

Abra o PowerShell como administrador e execute:

```powershell
wsl --install -d Ubuntu
```

Reinicie o computador quando solicitado e conclua a criação do usuário Ubuntu.

## 2. Baixar e instalar a Central

No terminal Ubuntu do WSL:

```bash
git clone https://github.com/BRL4528/central-agents.git
cd central-agents
chmod +x abrir-central.sh abrir-mascotes.sh instalar-wsl.sh central_agents_ctl.py
./instalar-wsl.sh
```

## 3. Instalar os agentes

Instale e autentique pelo menos uma ferramenta de terminal compatível:

- Claude Code (`claude`)
- OpenAI Codex (`codex`)
- Gemini/Antigravity (`agy` ou `gemini`)

As contas e sessões não vêm no repositório. Cada pessoa conecta as próprias
contas pela tela **Contas e consumo**.

## 4. Abrir

```bash
./abrir-central.sh
```

Se a janela não aparecer, confirme que o Windows 11 e o WSL estão atualizados:

```powershell
wsl --update
```

## Limitações deste teste

- Integrações que dependam do chaveiro ou navegador podem pedir autenticação
  novamente dentro do Ubuntu/WSL.
- Projetos do Windows funcionam melhor quando clonados dentro do filesystem do
  WSL (`~/projetos`) em vez de `/mnt/c`.
- Uma distribuição nativa `.exe` exigirá uma futura migração da interface e do
  terminal incorporado para tecnologias multiplataforma.
