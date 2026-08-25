# Central de Agentes

Uma interface para abrir várias sessões do Claude Code, Codex e Gemini CLI no Ubuntu.
Os terminais ficam incorporados em uma única tela e são divididos
automaticamente em grade. Quatro agentes aparecem em quatro quadrantes.

A interface usa um tema cyberpunk escuro próprio, com acentos em verde/ciano e
uma textura de teias digitais em bits. O tema fica em `theme.css` e o fundo em
`assets/digital-web.png`.

## Contas e consumo

- Cada conta usa uma pasta de perfil independente.
- Para contas Google individuais, o agente Gemini usa o Antigravity CLI (`agy`),
  sucessor oficial do Gemini CLI. A autenticação fica no chaveiro do sistema e,
  atualmente, suporta uma conta Google ativa por usuário do Ubuntu.
- O Gemini CLI legado permanece instalado para API key, Vertex AI e licenças
  empresariais, mas não aceita mais OAuth de contas individuais.
- O primeiro terminal de um perfil novo solicitará o login dessa conta.
- A aba **Contas e consumo** soma os tokens registrados localmente por perfil.
- Para Claude Code, o painel também separa as janelas móveis de 5 horas e 7 dias,
  chamadas, sessões, contexto da chamada mais recente, contextos recentes e taxa
  de leitura de cache. Os números vêm dos logs locais e são marcados separadamente
  da cota Pro/Max, cujo percentual não possui API pública oficial da Anthropic.
- O painel atualiza automaticamente a cada 10 segundos.
- A Central também mantém um histórico independente por Ambiente em
  `~/.local/share/central-agentes/consumo-workspaces.json`. Cada execução é
  identificada por provedor, conta e worktree para que retomar a mesma missão
  não conte os tokens novamente. O resumo mostra total acumulado, registros dos
  últimos 7 dias, papéis/agentes e modelos que mais consumiram.
- As amostras são gravadas no máximo uma vez por minuto durante atividade e a
  cada 15 minutos sem mudança, evitando crescimento desnecessário do arquivo.
  São métricas locais: Claude e Codex são contabilizados pelos logs; Gemini/
  Antigravity continuará sem tokens até o CLI oferecer esse dado localmente.
- Contas podem ser conectadas, editadas e removidas na tela inicial.
- Cada conta guarda um modelo padrão e um modelo padrão para subordinados,
  escolhidos em listas compatíveis com Claude ou Codex.
- Cada terminal também possui uma lista para substituir o modelo daquela sessão.
- A composição da grade é persistente: quantidade, tipo, conta, modelo, nome e
  função de cada agente voltam automaticamente ao reabrir a Central.
- Cada card possui uma chave Ativo/Pausado. Agentes pausados continuam salvos,
  mas não abrem terminal, worktree ou sessão e não consomem tokens.
- Cards do Codex e Gemini possuem **AUTO MODE**. No Codex, a sessão inicia com
  `--approve-for-me`: pedidos são revisados e aprovados automaticamente dentro
  do sandbox de escrita do workspace, sem liberar acesso irrestrito ao sistema.
- No Gemini/Antigravity, o AUTO MODE usa `--dangerously-skip-permissions`, que
  elimina as confirmações “Yes”. Use somente em Ambientes confiáveis, pois essa
  permissão é mais ampla que o modo automático do Codex.
- O nome e a função aparecem no título do quadrante e são informados ao agente
  no início da sessão.
- Com a grade aberta, cada quadrante possui controles para **Pausar/Retomar**,
  **Encerrar** e **Configurar/substituir**. A pausa suspende de fato o processo;
  a substituição permite trocar conta, provedor e modelo, preservando nome,
  função, vínculo hierárquico, Pipeline e contexto persistente do Ambiente.
- Ao fechar uma grade, a Central gera gratuitamente um briefing de retomada com
  objetivo, Pipeline, equipe, worktrees e alterações locais. Na próxima abertura,
  a opção **Retomar missão interrompida** reconstrói a equipe nos mesmos worktrees
  e manda cada agente ler apenas esse resumo e suas tarefas, evitando remapeamento
  completo do projeto e repetição da explicação pelo usuário.
- O checkpoint também é atualizado a cada dois minutos em segundo plano, sem IA,
  para sobreviver a desligamentos inesperados com perda mínima de estado.

## Ambientes e worktrees

- Um ambiente persistente pode reunir várias pastas, como API e frontend.
- Cada agente recebe um `git worktree` e uma branch exclusivos para cada
  repositório selecionado.
- Subpastas do mesmo monorepo compartilham o mesmo worktree daquela sessão.
- Pastas que não são Git são disponibilizadas, mas não podem ser isoladas.
- Os worktrees ficam em `~/.local/share/central-agentes/worktrees/` e não são
  apagados automaticamente, preservando o trabalho produzido.

## Contexto persistente do Ambiente

Antes de iniciar os agentes, a Central cria um mapa curto em
`~/.local/share/central-agentes/contextos/<ambiente>/contexto-ambiente.md`.
Ele registra pastas, branches, tecnologias predominantes, entradas principais,
scripts, dependências e documentos de orientação. Todos os worktrees do mesmo
Ambiente compartilham esse mapa.

Uma impressão digital baseada no commit e no estado do Git evita reconstruções
quando nada mudou. O agente é instruído a consultar o mapa primeiro e depois ler
somente os arquivos relevantes. O contexto é orientação: detalhes que afetam a
alteração ainda devem ser confirmados no código e pelos testes.

## Mascote de estado por agente

Cada quadrante ganha um mascote no canto superior direito que reage ao que o
agente está fazendo. Ele é desenhado em vetor (cairo) com a paleta do
`theme.css`, sem arquivos de imagem, e vive em `mascote.py`.

Estados reconhecidos:

| Mascote | Quando aparece |
| --- | --- |
| `codificando` | edições e escrita de arquivo (`Update(`, `Write(`, `applied patch`, `+12 -3`) |
| `lendo` | leitura e busca (`Read(`, `Grep(`, `listed N directories`, `WebFetch`) |
| `executando` | comandos de shell (`Bash(`, `ran N shell commands`, `npm`, `pytest`) |
| `pensando` | raciocínio em andamento (`Crunched for`, `esc to interrupt`) |
| `confirme!` | o agente parou esperando você (`Do you trust`, `1. Yes`, `Enter to confirm`) |
| `você digita` | você digitou no terminal há menos de 1,4 s |
| `mensagem` | chegou `send`, `broadcast` ou `report` de outro agente |
| `erro` | `Traceback`, `error:`, `permission denied`, `command not found` |
| `ocioso` | nada mudou na tela; mostra há quantos segundos |
| `offline` | o processo do agente terminou |

A detecção lê as últimas 18 linhas visíveis da VTE, sem depender de internals do
Claude, Codex ou Antigravity — por isso funciona igual nos três. A regra central
é que estado de trabalho só vale enquanto a saída está mudando: se a tela ficou
parada, o mascote vai para `ocioso` mesmo que o rodapé ainda mostre
`Read 1 file, listed 1 directory`.

Detalhes de uso:

- Passar o mouse por cima deixa o mascote quase transparente, para ler o texto
  que estiver embaixo dele.
- O botão **Mascotes** na barra de título do painel liga e desliga todos; quando
  desligados, a animação para de consumir CPU.
- Um único timer de 12 fps atende todos os mascotes e congela quando a janela do
  painel não está visível. A leitura de tela é limitada a uma vez a cada 300 ms
  por terminal e só ocorre se houve saída nova.

## AGENT WATCH (painel flutuante)

O botão **◉ Mascotes flutuantes** abre `mascotes_flutuantes.py`: uma janela sem
bordas, sempre no topo, que mostra a grade inteira sem precisar trocar de janela.
Ela lê `~/.local/state/central-agentes/mascotes.json` (publicado pela Central a
cada 400 ms) e fala com o socket de controle para agir.

- O topo resume tudo: agentes vivos, quantas janelas de grade estão abertas e o
  total de tokens somados.
- Os cartões são agrupados por janela/grade, com projeto, vivos/total, consumo do
  grupo e o tempo restante do ciclo.
- Cada cartão traz mascote, nome, função, estado atual (com o detalhe lido do
  terminal), tokens gastos e há quanto tempo o agente está de pé.
- Clicar no cartão abre o detalhe ali mesmo: estado, situação, janela, conta e
  modelo, pasta de trabalho, branch da worktree, consumo com a origem da conta,
  tempo ativo e a quem o agente responde. Junto vêm os controles:
  **👋 Sai daqui, seu seboso!** (encerra o processo do agente),
  **🎯 Focar na grade** (traz a janela da grade para a frente com o quadrante em
  foco), **🗑 Encerrar e tirar da grade** (mata e remove o quadrante) e
  **⧉ Copiar id**.
- O consumo é por agente, não por conta: como cada quadrante roda na própria
  worktree, o histórico daquela pasta (`projects/<cwd>` no Claude Code, `cwd` da
  sessão no Codex) pertence só àquele agente. A leitura roda em thread, com cache
  por mtime, e é atualizada a cada 6 s.

## Colar prints no terminal

Quando o clipboard contém uma imagem, `Ctrl+V` ou `Ctrl+Shift+V` salva o print
automaticamente em `~/.local/share/central-agentes/imagens-coladas/` e cola o
caminho do PNG no terminal em foco. Quando o clipboard contém texto, a colagem
normal do terminal é preservada.

O total local é informativo. O limite oficial é definido pelo serviço; quando o
Codex registra o percentual do plano, ele também aparece no painel.

## Repositório de arquivos da sessão

O rodapé do painel possui a gaveta compacta **📎 Arquivos**. Ela reúne, por
agente, documentos e artefatos criados ou alterados na worktree, inclusive
arquivos ainda não commitados e arquivos presentes nos commits feitos durante a
sessão. Relatórios, PDFs, documentos Office, planilhas, apresentações, imagens,
HTML e arquivos de texto são reconhecidos.

A gaveta usa uma lista compacta no estilo do Explorer do VS Code. A linha
inteira representa o arquivo e pode ser arrastada para uma pasta, navegador ou
Slack. O sistema publica o arquivo real, não apenas o texto do caminho.

Ao expandir a gaveta, ela se transforma em um **Explorer integrado e
redimensionável**:

- **Entregas da sessão** agrupa documentos pelo agente que os produziu.
- **Worktrees Git dos agentes** mostra a árvore real de código de cada terminal,
  identificada pelo nome do agente e pela branch isolada.
- Pastas são carregadas somente quando expandidas; `.git`, `node_modules`,
  builds e caches não são varridos.
- Código e textos abrem em preview interno com numeração de linhas; imagens são
  exibidas dentro da Central.
- O cabeçalho do preview permite copiar o caminho ou abrir no aplicativo
  externo. Arraste o divisor superior para dar mais ou menos espaço ao Explorer.

Cada agente também recebe a variável `CENTRAL_AGENTS_OUTPUT_DIR` e uma instrução
para copiar entregas destinadas ao usuário para a pasta oficial da sessão em
`~/.local/share/central-agentes/arquivos/`. Código-fonte permanece na worktree.

- Dê clique duplo em um arquivo para abri-lo no aplicativo padrão.
- Use **Abrir pasta** para acessar o repositório da sessão no gerenciador de
  arquivos.
- Arraste um item da gaveta para o Nautilus, navegador ou Slack.

## Navegador embutido

Cada card possui a flag **NAVEGADOR**. Quando habilitada, o agente pode usar
`central-agentes browser` para abrir páginas, obter uma visão curta dos elementos
interativos, clicar, preencher campos e tirar screenshots. O WebKit aparece na
mesma janela, à direita, e o divisor pode ser arrastado; a grade se reorganiza no
espaço restante. Antes de cada ação, o mascote responsável lança uma pedra,
tomate ou patinho em direção à aba.

O usuário também pode abrir o painel pelo botão permanente **Aplicações** no
rodapé da grade. O painel oferece voltar, avançar, recarregar, URL manual e
abertura no navegador do sistema.

A Central procura, a cada poucos segundos, servidores TCP iniciados dentro das
worktrees da sessão. O seletor **Aplicações em execução** mostra o nome obtido do
`package.json`, a porta e o agente responsável, permitindo alternar rapidamente
entre vários fronts. Processos fora das pastas dos agentes não são exibidos.

## Desempenho com várias sessões

A Central limita trabalho periódico para que o custo não cresça de forma
agressiva ao abrir mais grades:

- callbacks iniciais executam uma única vez; timers posteriores respeitam seus
  intervalos, sem loops de `idle` ocupando um núcleo inteiro;
- apenas o painel visível anima mascotes a 4 fps; sessões ocultas atualizam o
  estado uma vez por segundo e não redesenham;
- o WebKit do navegador só é criado quando o navegador é realmente aberto;
- cada VTE mantém até 8 mil linhas de histórico;
- varreduras Git completas só ocorrem com o Explorer aberto;
- consumo, aplicações locais, checkpoints e estado dos mascotes usam intervalos
  desacoplados e mais econômicos.

```bash
central-agentes browser open http://localhost:3000
central-agentes browser snapshot
central-agentes browser click '#salvar'
central-agentes browser type '#nome' 'Bruno'
central-agentes browser screenshot
```

Screenshots ficam em `~/.local/share/central-agentes/browser-shots/`. O controle
é recusado para agentes sem a flag, mesmo que tentem chamar o comando diretamente.

## Agentes subordinados dinâmicos

O Orquestrador recebe no prompt inicial o roster completo dos terminais já
abertos, incluindo nome, função, tipo e id. A equipe visível da Central é
consultada com `central-agentes list`. Ferramentas internas como `ListAgents` ou
subagentes nativos do Claude/Codex representam outra camada e não são usadas
para decidir se a equipe da grade está disponível.

### Modelo de equipe e economia de contexto

O botão **Aplicar equipe de software** prepara cinco papéis editáveis:
Orquestrador, Arquiteto, Engenheiro Full-Stack, Revisor QA/Security e DevOps.
Isso é um modelo, não uma obrigação de manter cinco processos ativos. O Master
recebe instruções para estimar a complexidade e acionar somente os especialistas
necessários.

Na tela inicial também ficam persistidos o objetivo, a política de economia, a
duração do ciclo e o modo de comunicação compacta. O encerramento de um ciclo
deve gerar um handoff em `.central-agentes/handoffs/` antes de substituir uma
sessão. A estimativa inicial do Master é uma faixa de planejamento; o consumo
real continua sendo contabilizado pelos registros locais de cada conta.

O modo compacto segue a ideia do Caveman para texto entre agentes, mas preserva
literalmente código, comandos, erros e critérios de aceite. Ele não instala nem
encaminha credenciais para um proxy externo.

Todo terminal aberto pela Central recebe permissão para solicitar novos
quadrantes. A quantidade é dinâmica, de 1 a 12 por solicitação, com limite de 24
agentes por painel. Exemplo:

```bash
central-agentes spawn --count 5 --agent same \
  --roles "frontend,backend,banco,testes,revisão" \
  --model "modelo-desejado" \
  --prompt "Construa a aplicação e reporte ao agente principal"
```

O agente principal já recebe uma instrução explicando esse comando. Os filhos
herdam a mesma conta por padrão; use `--agent claude` ou `--agent codex` para
escolher outro tipo cadastrado. A grade se reorganiza automaticamente.

Um subordinado entrega o resultado ao terminal principal com:

```bash
central-agentes report --message "Tarefa concluída; estes foram os resultados..."
```

## Conversa entre os agentes da grade

Os quadrantes já abertos falam entre si, e não apenas com os próprios
subordinados. Qualquer agente pode delegar uma tarefa a outro agente ativo.

Ver quem está na grade:

```bash
central-agentes list
```

```
ID          NOME            FUNÇÃO                                TIPO    ESTADO
aaa1111111  Agent Master    Responsavel por coordenar equipe      claude  ativo (você)
bbb2222222  Agent Designer  Responsavel pelo designer da aplicação codex   ativo
```

Falar com um agente específico:

```bash
central-agentes send --to "Agent Designer" --message "Ajuste o contraste do tema"
```

O destino em `--to` aceita o id da sessão, o nome do quadrante ou um trecho da
função, sem diferenciar acentos ou maiúsculas. Repita `--to` para vários
destinos e use `--to all` para todos. Destinos ambíguos ou inexistentes são
recusados com a lista de agentes disponíveis, sem entregar nada.

Falar com todos os outros de uma vez:

```bash
central-agentes broadcast --message "Reunião de status: enviem o progresso"
```

## Pipeline de tarefas

A aba **Pipeline** mantém um Kanban persistente para cada Ambiente com as etapas
Backlog, Pronto, Em andamento, Revisão e Concluído. Crie cartões, atribua um agente
e mova-os pelas setas ou arrastando entre as colunas. Os dados ficam fora dos
repositórios, em `~/.local/share/central-agentes/kanban.json`, e o formato já
separa pipelines para permitir várias frentes por Ambiente futuramente.

Os cartões mostram apenas um resumo compacto. Clique no título ou em **Ver detalhes**
para abrir a descrição completa, editar ou excluir a demanda. A barra superior
permite combinar busca textual, filtro por agente e filtro por etapa; ao escolher
uma etapa, ela ocupa toda a largura disponível para facilitar a leitura.

Na visualização padrão, o quadro prioriza as quatro etapas operacionais — Backlog,
Pronto, Em andamento e Revisão — para manter cartões largos e legíveis. Demandas
concluídas ficam na visão **Concluídas**, sem consumir permanentemente uma quinta
coluna. Os chips também permitem mostrar somente bloqueios, filtrar por agente e
buscar demandas sem perder o contexto do fluxo.

Os agentes usam o mesmo quadro pela Central:

```bash
central-agentes task add --title "Implementar login" --assignee "Engenheiro Full-Stack" --description "Login e testes" --stage ready
central-agentes task list
central-agentes task list --mine
central-agentes task move T-ABC123 doing
central-agentes task move T-ABC123 review
central-agentes task move T-ABC123 done
```

A mensagem chega no terminal do destino já identificando o remetente e o
comando de resposta, e o título do quadrante mostra `• msg de <remetente>`.
Quebras de linha viram espaços para não disparar envios parciais no prompt do
agente. Agentes encerrados ficam fora de `broadcast` e de `--to all`.

## Instalar no Ubuntu

O pacote Debian instala a interface, o comando de controle e o atalho **Central
de Agentes** no menu de aplicativos. No terminal, entre na pasta que contém o
arquivo `.deb` e execute:

```bash
sudo apt install ./central-agents_0.1.0_all.deb
```

O `apt` também instala as dependências declaradas pelo pacote. Depois, abra pelo
menu ou execute explicitamente o lançador instalado:

```bash
/usr/bin/central-agents-gui
```

Para atualizar, instale o arquivo `.deb` da versão nova com o mesmo comando. O
gerenciador de pacotes substituirá os arquivos do programa sem apagar as
configurações do usuário.

Para remover o programa:

```bash
sudo apt remove central-agents
```

Os dados pessoais em `~/.config/central-agents/` permanecem disponíveis para
uma instalação futura.

### Construir o pacote a partir do código-fonte

Instale as ferramentas de construção:

```bash
sudo apt update
sudo apt install -y build-essential debhelper lintian desktop-file-utils
```

Na raiz do repositório, gere e valide o pacote:

```bash
dpkg-buildpackage -b -us -uc
lintian ../central-agents_0.1.0_amd64.changes
```

O arquivo instalável será criado na pasta acima do repositório como
`central-agents_0.1.0_all.deb`.

No WSL, mantenha o repositório no filesystem do Ubuntu, por exemplo em
`~/projetos/central-agents`. Pastas montadas a partir do Windows, como `/mnt/c`,
podem não representar corretamente as permissões exigidas pelo empacotador.

### Migrar uma instalação manual anterior

Versões anteriores do instalador para WSL criavam lançadores em `~/.local/bin`.
Confira se eles ainda têm prioridade sobre os comandos do pacote:

```bash
type -a central-agents-gui
type -a central-agentes
```

Se o primeiro resultado estiver em `~/.local/bin`, preserve os lançadores
antigos como backup e atualize o cache do shell:

```bash
mv ~/.local/bin/central-agents-gui ~/.local/bin/central-agents-gui.anterior
mv ~/.local/bin/central-agentes ~/.local/bin/central-agentes.anterior
hash -r
```

Depois disso, os comandos devem apontar para `/usr/bin`.

### Executar sem instalar

Durante o desenvolvimento, a Central também pode ser iniciada diretamente da
raiz do repositório:

```bash
./abrir-central.sh
```

## Testar no Windows 11

A implementação atual depende de GTK/VTE do Linux. No Windows 11, use WSL 2
com WSLg seguindo o guia [TESTAR-NO-WINDOWS.md](TESTAR-NO-WINDOWS.md). Os
arquivos pessoais `perfis.json` e `estado.json` não fazem parte do repositório;
cada usuário conecta suas próprias contas e escolhe suas próprias pastas.

## Interface Dracula

A janela principal usa uma navegação lateral persistente e um cabeçalho contextual
para separar claramente **Configuração**, **Pipeline** e **Contas e consumo**. A
paleta segue o Dracula Theme (`#282a36`, `#bd93f9`, `#ff79c6`, `#8be9fd` e
`#50fa7b`), com cores de provedor usadas apenas como informação de estado. Os
terminais também usam fundo e contraste Dracula, incluindo cursor rosa e texto
em destaque ciano.

O redesign preserva todas as funções existentes da Central e reorganiza a
configuração em uma interface mais clara e profissional.

O seletor no cabeçalho oferece três temas persistentes:

- **Dracula**: tema padrão, roxo, rosa e ciano.
- **Abyss**: quase preto, frio e discreto, com sinais índigo.
- **Inferno**: carvão, ferrugem e laranja, com caveira e aranha na identidade.

A troca também alcança os painéis já abertos, as cores dos terminais e o widget
flutuante dos mascotes. A escolha fica salva no estado da Central.

A configuração segue a composição do protótipo: edição da equipe à esquerda e
um resumo vivo à direita, com terminais ativos, pausados, ciclo, contas usadas e
verificações da grade. O painel dividido reutiliza a navegação lateral e a faixa
de contexto da Central para manter continuidade visual entre configuração e
execução.

O painel dividido abre dentro da janela principal, como uma página adicional na
barra lateral. É possível visitar Configuração ou Pipeline e voltar à grade sem
encerrar processos, perder o conteúdo dos terminais ou abrir uma segunda janela.
Na página dos agentes, o cabeçalho contextual é ocultado para ampliar a grade.
A barra lateral pode ser recolhida pelo botão no topo; no modo compacto, mostra
somente ícones com tooltips. A preferência é persistida entre reinicializações.

## Colocar no menu de aplicativos

```bash
mkdir -p ~/.local/share/applications
cp central-de-agentes.desktop ~/.local/share/applications/
```

Depois, procure por **Central de Agentes** no menu do Ubuntu.

## Requisitos

- Ubuntu com GTK 3 e VTE
- Python 3 com PyGObject e pycairo (`python3-gi-cairo`), usado pelo mascote
- `claude` e/ou `codex` configurados no shell do usuario
