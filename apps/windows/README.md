# Central de Agentes para Windows

Esta pasta contém a aplicação nativa para Windows. Ela é independente da
interface GTK usada no Linux e não depende do Ubuntu ou do WSL.

## Estado atual

O primeiro protótipo oferece:

- janela nativa criada com PySide6;
- identificação clara da edição Windows;
- orientação de primeiro uso para criar ou abrir um projeto;
- criação segura em `Documentos\Central de Agentes\Projetos`;
- nomes alternativos automáticos, sem substituir pastas existentes;
- seleção de uma pasta de projeto pelo explorador do sistema;
- restauração automática do último projeto e acesso a pastas recentes;
- abertura da pasta atual no Explorer;
- PowerShell incorporado com ConPTY e xterm.js;
- entrada, saída, cores e redimensionamento de terminal;
- múltiplas sessões independentes organizadas em abas;
- renomeação das abas com clique duplo e encerramento individual;
- criação de agentes com nome, função, missão, ferramenta e modelo opcional;
- filtro suspenso de modelos que muda conforme Codex, Claude, Gemini ou PowerShell;
- identificação de agente principal e agentes especialistas;
- detecção local de Codex, Claude, Gemini e PowerShell;
- painel de diagnóstico com guias oficiais para configurar cada CLI;
- nova verificação das ferramentas sem reiniciar, instalar ou armazenar credenciais;
- inicialização da CLI escolhida com o contexto básico do agente;
- detecção do estado Git do projeto antes de iniciar agentes;
- criação opcional de branch e worktree exclusivos para cada agente;
- preparação do worktree em segundo plano, sem congelar a interface;
- ativação de histórico Git local para pastas comuns, mediante confirmação;
- primeiro checkpoint local sem configurar GitHub ou qualquer outro remoto;
- caminho de dados preparado para `%LOCALAPPDATA%\Central de Agentes`.

Comunicação entre agentes e empacotamento serão adicionados em etapas separadas
para manter as mudanças fáceis de testar e revisar.

## Ferramentas de agentes

A Central detecta somente ferramentas disponíveis e capazes de responder no
Windows. PowerShell acompanha o sistema; Codex, Claude e Gemini precisam ter
suas respectivas CLIs instaladas e autenticadas pelo usuário. A aplicação não
armazena senhas, chaves ou tokens dessas ferramentas.

O botão **Ferramentas de IA** diferencia a CLI externa dos aplicativos gráficos,
mostra o caminho que foi detectado e abre a documentação oficial de cada
fornecedor. A autenticação continua sendo concluída diretamente na própria
ferramenta; a Central apenas inicia a sessão depois disso.

A atualização da verificação relê os caminhos salvos no Windows, procura as
instalações nativas mais comuns e ignora executáveis privados que acompanham
aplicativos gráficos. Assim, uma CLI instalada depois de abrir a Central pode
ser encontrada sem reiniciar o programa.

Ao criar um agente, a lista **Modelo** mostra somente opções pertinentes à CLI
selecionada. **Padrão da ferramenta** é a escolha recomendada porque respeita o
modelo liberado para a conta. Seleções manuais são atalhos documentados, mas o
acesso final ainda é validado pelo fornecedor quando a sessão começa.

## Isolamento Git

Em um repositório Git, a opção de worktree cria uma branch no formato
`central/windows/<agente>-<sessão>` e uma pasta privada em
`%LOCALAPPDATA%\Central de Agentes\worktrees`. O agente trabalha nessa cópia sem
disputar os mesmos arquivos com os demais.

O worktree sempre parte do último commit. Alterações ainda não commitadas na
pasta original não são copiadas, e a interface avisa quando essa situação é
detectada. Fechar um agente não apaga seu worktree, evitando perda de trabalho.

Pastas que ainda não usam Git recebem o botão **Ativar histórico local**. A ação
cria um primeiro checkpoint apenas com arquivos não ignorados. Nenhum repositório
remoto é criado e nenhuma informação é enviada para a internet. O código já
procura primeiro uma instalação privada do Git ao lado do executável; esse
runtime será incluído posteriormente durante o empacotamento do instalador.

## Primeiro projeto

Quando não há um projeto salvo, a tela inicial oferece **Criar meu primeiro
projeto** e **Abrir projeto existente**. A primeira opção cria uma pasta e um
`README.md` inicial em `Documentos\Central de Agentes\Projetos`. Se o nome já
existir, um número é acrescentado; arquivos anteriores nunca são substituídos.

O histórico Git local é opcional e pode ser marcado durante a criação. Essa
escolha também não cria conta, repositório remoto ou publicação no GitHub.

## Executar durante o desenvolvimento

No PowerShell, dentro desta pasta:

```powershell
$venv = "$env:LOCALAPPDATA\CentralAgentsDev\.venv"
py -3 -m venv $venv
& "$venv\Scripts\python.exe" -m pip install -e .
& "$venv\Scripts\python.exe" -m central_agents_windows
```

Requisitos: Windows 10 ou 11 e Python 3.11 ou mais recente.

O ambiente virtual fica fora do repositório para evitar o limite de caminhos
longos do Windows ao instalar os componentes internos do Qt.

## Executar os testes

```powershell
& "$venv\Scripts\python.exe" -m unittest discover -s tests -v
```

## Alterar a aparência do terminal

Os arquivos-fonte do terminal ficam em `frontend`. O JavaScript e o CSS
gerados já acompanham o projeto, portanto esta etapa não é necessária para
simplesmente executar o aplicativo.

Quem alterar esses arquivos precisa ter Node.js e pnpm instalados e executar:

```powershell
cd frontend
pnpm install
pnpm run build
```

As versões das dependências ficam registradas no arquivo `pnpm-lock.yaml` para
que todos os colaboradores gerem o mesmo resultado.
