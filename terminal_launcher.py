#!/usr/bin/env python3
"""Central de Agentes: terminais em grade e consumo local por conta."""
from __future__ import annotations

import hashlib, json, math, os, re, shlex, shutil, signal, socket, subprocess, sys, threading, time, traceback, unicodedata, uuid
from datetime import datetime, timezone
from dataclasses import asdict
from pathlib import Path

# No WSLg, janelas GTK podem encerrar com erro de protocolo Wayland.
# XWayland mantém o launcher e suas janelas auxiliares independentes e estáveis.
if os.environ.get("WSL_DISTRO_NAME"):os.environ["GDK_BACKEND"]="x11"

import gi
gi.require_version("Gdk", "3.0"); gi.require_version("GdkPixbuf", "2.0"); gi.require_version("Gtk", "3.0"); gi.require_version("Vte", "2.91")
gi.require_version("WebKit2","4.1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, Vte, WebKit2
from central_agents.models import Profile, Project
from central_agents.paths import existing_config_file, user_config_dir
import mascote
import skin_store
import persona_store

def run_once(callback,*args):
    """Executa callback de timer uma vez quando usado em GLib.idle_add.

    Muitos callbacks periódicos retornam True para manter seu timeout. Repassar esse retorno
    ao idle loop cria uma repetição sem intervalo e pode ocupar 100% da CPU.
    """
    callback(*args); return False

def recv_all(connection, limite=8*1024*1024):
    """Drena o socket ate EOF. O cliente faz shutdown(SHUT_WR) depois de enviar, entao um
    recv() unico truncava — ou derrubava com RST — payload grande: spawn --prompt e
    send --message longos passavam de 64 KB e o agente so via "nao foi possivel falar"."""
    pedacos=[]; total=0
    while True:
        pedaco=connection.recv(65536)
        if not pedaco:break
        pedacos.append(pedaco); total+=len(pedaco)
        if total>limite:raise ValueError(f"Mensagem acima de {limite//(1024*1024)} MB")
    return b"".join(pedacos)

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("CENTRAL_AGENTS_DATA_DIR", "/usr/share/central-agents"))
if not DATA_DIR.is_dir():
    DATA_DIR = APP_DIR
USER_CONFIG_DIR = user_config_dir()
PROFILES_FILE = USER_CONFIG_DIR / "perfis.json"
STATE_FILE = USER_CONFIG_DIR / "estado.json"
LEGACY_PROFILES_FILE = APP_DIR / "perfis.json"
LEGACY_STATE_FILE = APP_DIR / "estado.json"
MASCOT_STATE_FILE = Path.home()/".local/state/central-agentes/mascotes.json"
FLOATING_MASCOTS = APP_DIR/"mascotes_flutuantes.py"
OFFICE_2D = APP_DIR/"escritorio_2d.py"
CLAUDE_STABLE = Path.home()/".local/share/central-agentes/claude-runtime/node_modules/.bin/claude"
ACCOUNT_BASE = Path.home()/".config/central-agentes/contas"
# Únicos destinos aceitos para config dir de conta (incidente 18/08/2026: config_dir solto virou pasta com token dentro de um repositório).
AGENT_HOME_DIRS = {"claude": Path.home()/".claude", "codex": Path.home()/".codex"}
CLIPBOARD_IMAGE_DIR = Path.home()/".local/share/central-agentes/imagens-coladas"
BROWSER_SHOT_DIR = Path.home()/".local/share/central-agentes/browser-shots"
ENV_CONTEXT_BASE = Path.home()/".local/share/central-agentes/contextos"
RESUME_BASE = Path.home()/".local/share/central-agentes/retomadas"
KANBAN_FILE = Path.home()/".local/share/central-agentes/kanban.json"
WORKSPACE_USAGE_FILE = Path.home()/".local/share/central-agentes/consumo-workspaces.json"
ARTIFACT_BASE = Path.home()/".local/share/central-agentes/arquivos"
ARTIFACT_EXTENSIONS = {".md",".txt",".pdf",".doc",".docx",".odt",".xls",".xlsx",".ods",".csv",".ppt",".pptx",".odp",".html",".htm",".png",".jpg",".jpeg",".webp",".svg",".json",".yaml",".yml"}
LIVE_OUTPUT_IGNORED = re.compile(r"^(?:[›>❯]\s*$|auto mode on|\? for shortcuts|paste again|esc to interrupt|\s*$)",re.I)
KANBAN_STAGES = (("backlog","BACKLOG"),("ready","PRONTO"),("doing","EM ANDAMENTO"),
                 ("review","REVISÃO"),("done","CONCLUÍDO"))
ESPERA_DIGITACAO = 0.30       # s entre tentativas de entregar num quadrante sendo digitado
TETO_ESPERA_DIGITACAO = 5.0   # s de espera maxima: passando disso entrega mesmo assim, para nao perder a mensagem
SOCKET_PATH = Path(f"/tmp/central-agentes-{os.getuid()}.sock")
CONTROL_COMMAND = shutil.which("central-agentes") or str(Path.home() / ".local/bin/central-agentes")
MAX_AGENTS_PER_PANEL = 24
LOCK_CONTEXT = threading.Lock()
LOCK_WORKTREE = threading.Lock()   # git worktree add concorrente no mesmo repo colide no index.lock
LOCK_WORKSPACE_USAGE = threading.RLock()
MODEL_OPTIONS = {
    "claude": [
        ("", "Padrão automático"), ("opus", "Claude Opus"),
        ("sonnet", "Claude Sonnet"), ("haiku", "Claude Haiku"),
        ("claude-fable-5", "Claude Fable 5"), ("claude-opus-5", "Claude Opus 5"),
        ("claude-sonnet-5", "Claude Sonnet 5"),
    ],
    "codex": [
        ("", "Padrão automático"), ("gpt-5.6-sol", "GPT-5.6 Sol"),
        ("gpt-5.6-terra", "GPT-5.6 Terra"), ("gpt-5.6-luna", "GPT-5.6 Luna"),
        ("gpt-5.5", "GPT-5.5"), ("gpt-5.4", "GPT-5.4"),
        ("gpt-5.3-codex", "GPT-5.3 Codex"),
    ],
    "gemini": [
        ("", "Antigravity automático (recomendado)"), ("pro", "Gemini Pro"),
        ("flash", "Gemini Flash"), ("flash-lite", "Gemini Flash Lite"),
        ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview"),
        ("gemini-3-flash-preview", "Gemini 3 Flash Preview"),
        ("gemini-2.5-pro", "Gemini 2.5 Pro"), ("gemini-2.5-flash", "Gemini 2.5 Flash"),
    ],
}
TEAM_TEMPLATE = [
    ("Orquestrador", "Líder: entende o objetivo, estima o orçamento, divide o trabalho e fala com você.", ("claude","codex")),
    ("Arquiteto de Software", "Estrategista: arquitetura, multi-tenant, APIs, mensageria e componentes.", ("codex","claude")),
    ("Engenheiro Full-Stack", "Executor: implementa arquivos, componentes, regras, rotas e testes.", ("codex","claude")),
    ("Revisor QA / Security", "Crítico: procura bugs, riscos, falhas de validação e performance.", ("claude","codex")),
    ("Especialista DevOps", "Operador: infraestrutura, proxy, CI/CD, DNS e certificados.", ("gemini","codex","claude")),
]
ORCHESTRATION_POLICIES = {
    "economy": ("Economia máxima", "Use o menor modelo adequado e abra somente os papéis indispensáveis. Prefira 1 executor; revisão focada."),
    "balanced": ("Equilibrado", "Equilibre custo e segurança. Delegue apenas tarefas independentes e limite trabalho duplicado."),
    "quality": ("Qualidade máxima", "Priorize robustez. Permita arquitetura e revisão mais profundas quando o risco justificar."),
}

def create_model_combo(agent,value=""):
    combo=Gtk.ComboBoxText()
    fill_model_combo(combo,agent,value)
    return combo

def fill_model_combo(combo,agent,value=""):
    combo.remove_all()
    options=list(MODEL_OPTIONS.get(agent,[("","Padrão automático")]))
    if value and all(model_id!=value for model_id,_label in options):options.append((value,f"Modelo salvo: {value}"))
    for model_id,label in options:combo.append(model_id,label)
    combo.set_active_id(value if any(model_id==value for model_id,_ in options) else "")

def create_skin_combo(value="classic"):
    combo=Gtk.ComboBoxText(); skins=skin_store.catalog()
    for skin_id,item in skins.items():combo.append(skin_id,f"{item['name']} · {item['author']}")
    combo.set_active_id(value if value in skins else "classic"); combo.set_tooltip_text("Aparência individual deste mascote")
    return combo

def create_persona_combo(value="none"):
    combo=Gtk.ComboBoxText(); personas=persona_store.catalog()
    for persona_id,item in personas.items():combo.append(persona_id,f"{item['name']} · {item['author']}")
    combo.set_active_id(value if value in personas else "none"); combo.set_tooltip_text("System prompt / postura operacional deste agente")
    return combo

def infer_persona(role):
    text=normalize(role)
    if any(x in text for x in ("orquestr", "tech lead", "product manager", "gerente")):return "tech-lead"
    if any(x in text for x in ("arquitet", "architect")):return "software-architect"
    if any(x in text for x in ("qa", "security", "seguranca", "revisor", "review")):return "qa-security"
    if any(x in text for x in ("devops", "sre", "infra", "operador")):return "devops"
    if any(x in text for x in ("engenheir", "full", "backend", "frontend", "executor", "developer")):return "full-stack"
    return "none"

def defaults():
    return [Profile("Claude principal", "claude", str(AGENT_HOME_DIRS["claude"])),
            Profile("Codex principal", "codex", str(AGENT_HOME_DIRS["codex"]))]

def load_profiles():
    try:
        source=existing_config_file(PROFILES_FILE,LEGACY_PROFILES_FILE)
        profiles=[Profile(**x) for x in json.loads(source.read_text(encoding="utf-8"))]; changed=False
        for profile in profiles:
            # Incidente 18/08/2026: config_dir relativo ou fora de ACCOUNT_BASE fez o Claude Code gravar .credentials.json dentro do repositório aberto.
            safe=account_dir(profile)
            if safe!=profile.config_dir:profile.config_dir=safe; changed=True
        if changed or source!=PROFILES_FILE:save_profiles(profiles)
        return profiles
    except (OSError, ValueError, TypeError):
        data = defaults(); save_profiles(data); return data

def save_profiles(profiles):
    PROFILES_FILE.parent.mkdir(parents=True,exist_ok=True)
    PROFILES_FILE.write_text(json.dumps([asdict(p) for p in profiles], indent=2, ensure_ascii=False), encoding="utf-8")

def load_state():
    try:
        source=existing_config_file(STATE_FILE,LEGACY_STATE_FILE)
        raw=json.loads(source.read_text(encoding="utf-8")); projects=[Project(**p) for p in raw.get("projects",[])]
        result=(projects,raw.get("last_project"),raw.get("grid_agents",[]),raw.get("orchestration",{}))
        if source!=STATE_FILE:save_state(*result)
        return result
    except (OSError,ValueError,TypeError):
        project=Project(uuid.uuid4().hex[:8],"Projeto atual",[str(Path.cwd())]); return [project],project.id,[],{}

def save_state(projects,last_project,grid_agents,orchestration=None):
    STATE_FILE.parent.mkdir(parents=True,exist_ok=True)
    STATE_FILE.write_text(json.dumps({"projects":[asdict(p) for p in projects],"last_project":last_project,"grid_agents":grid_agents,
                                      "orchestration":orchestration or {}},indent=2,ensure_ascii=False), encoding="utf-8")

def load_kanban():
    try:
        raw=json.loads(KANBAN_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw,dict) else {"version":1,"projects":{}}
    except (OSError,ValueError,TypeError):return {"version":1,"projects":{}}

def save_kanban(data):
    KANBAN_FILE.parent.mkdir(parents=True,exist_ok=True)
    temporary=KANBAN_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf-8")
    os.replace(temporary,KANBAN_FILE)

def resume_path(project_id,session_id):
    return RESUME_BASE/f"{project_id}__{session_id}.json"

def resume_brief_path(project_id,session_id):
    return RESUME_BASE/f"{project_id}__{session_id}-briefing.md"

def _ler_resume(path):
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data,dict) and data.get("agents") else None
    except (OSError,ValueError,TypeError):return None

def list_resumes(project_id):
    """Todas as sessões salvas de um Ambiente (uma por painel aberto/fechado), mais recentes primeiro.
    Cada sessão grava em seu próprio arquivo desde que sessões concorrentes do mesmo projeto passaram
    a existir (18/19-08/2026); sem isso, duas sessões vivas do mesmo Ambiente sobrescreviam o
    checkpoint uma da outra a cada 120s."""
    if not RESUME_BASE.is_dir():return []
    found=[]
    for path in RESUME_BASE.glob(f"{project_id}__*.json"):
        data=_ler_resume(path)
        if data:found.append(data)
    legado=_ler_resume(RESUME_BASE/f"{project_id}.json")
    if legado and not any(item.get("session_id")==legado.get("session_id") for item in found):
        legado.setdefault("session_id","legado"); legado.setdefault("session_name","Sessão anterior (formato antigo)")
        found.append(legado)
    found.sort(key=lambda item:item.get("saved_at",0),reverse=True)
    return found

def load_resume_session(project_id,session_id):
    if session_id=="legado":return _ler_resume(RESUME_BASE/f"{project_id}.json")
    return _ler_resume(resume_path(project_id,session_id))

def delete_resume_session(project_id,session_id):
    paths=[resume_brief_path(project_id,session_id)]
    paths.append(RESUME_BASE/f"{project_id}.json" if session_id=="legado" else resume_path(project_id,session_id))
    for path in paths:
        try:path.unlink()
        except OSError:pass

def short_num(value):
    value = float(value)
    if value >= 1e9: return f"{value/1e9:.1f} bi"
    if value >= 1e6: return f"{value/1e6:.1f} mi"
    if value >= 1e3: return f"{value/1e3:.1f} mil"
    return str(int(value))

_CACHE_ARQUIVOS = {}   # (parser, path) -> ((mtime_ns, tamanho), resultado do parse)

def por_arquivo(path, ler):
    """Resultado do parse de um jsonl, reaproveitado enquanto mtime e tamanho nao mudarem.
    Os historicos sao append-only e a leitura reprocessava tudo a cada 10 s (medido: ~195 ms
    de varredura por ciclo com 13 MB de jsonl Claude e 37 MB de sessoes Codex)."""
    try: st=path.stat()
    except OSError: return None
    cache_key=(getattr(ler,"__name__",str(ler)),str(path)); chave=(st.st_mtime_ns,st.st_size); guardado=_CACHE_ARQUIVOS.get(cache_key)
    if guardado is not None and guardado[0]==chave: return guardado[1]
    try: resultado=ler(path)
    except OSError: return None
    _CACHE_ARQUIVOS[cache_key]=(chave,resultado)
    return resultado

def _claude_arquivo(path):
    """(chamadas com id, sessoes, tokens sem id, quantos sem id) de um jsonl do Claude Code."""
    chamadas=[]; sessoes=set(); tokens_sem_id=0; quantos_sem_id=0
    for line in path.open(errors="replace"):
        try:event=json.loads(line)
        except ValueError:continue
        message=event.get("message") or {}
        usage=message.get("usage") if message.get("role")=="assistant" else None
        if not isinstance(usage,dict):continue
        tokens=sum(int(usage.get(key,0) or 0) for key in ("input_tokens","output_tokens","cache_creation_input_tokens","cache_read_input_tokens"))
        session_id=event.get("sessionId") or event.get("session_id")
        if session_id:sessoes.add(session_id)
        call_id=event.get("requestId") or message.get("id") or event.get("uuid")
        # sem id nao da para deduplicar: contabiliza. Antes o primeiro evento sem id colocava
        # None em seen_calls e todo evento sem id seguinte era descartado em silencio
        if call_id is None: tokens_sem_id+=tokens; quantos_sem_id+=1
        else: chamadas.append((call_id,tokens))
    return chamadas,sessoes,tokens_sem_id,quantos_sem_id

def claude_usage(folder):
    """Soma o uso gravado pelo Claude Code atual, sem contar eventos repetidos."""
    tokens=0; sem_id=0; seen_calls=set(); seen_sessions=set(); projects=folder/"projects"
    for path in projects.rglob("*.jsonl") if projects.exists() else ():
        lido=por_arquivo(path,_claude_arquivo)
        if lido is None:continue
        chamadas,sessoes,tokens_sem_id,quantos_sem_id=lido
        for call_id,valor in chamadas:
            if call_id in seen_calls:continue      # dedup entre arquivos continua valendo
            seen_calls.add(call_id); tokens+=valor
        seen_sessions |= sessoes; tokens+=tokens_sem_id; sem_id+=quantos_sem_id
    if seen_calls or sem_id:
        nota=f" (+{sem_id} sem id)" if sem_id else ""
        return tokens,f"{len(seen_sessions)} sessões • {len(seen_calls)+sem_id} chamadas contabilizadas{nota}","Cota oficial do plano: consulte /status (ou /usage, conforme a versão)"
    try:
        data = json.loads((folder/"stats-cache.json").read_text())
        tokens, cost = 0, 0.0
        for usage in data.get("modelUsage", {}).values():
            tokens += sum(int(usage.get(k, 0) or 0) for k in
                          ("inputTokens", "outputTokens", "cacheCreationInputTokens", "cacheReadInputTokens"))
            cost += float(usage.get("costUSD", 0) or 0)
        return tokens, f"{data.get('totalSessions', 0)} sessões • custo estimado US$ {cost:.2f}", "Cota oficial do plano: consulte /status (ou /usage, conforme a versão)"
    except (OSError, ValueError, TypeError):
        return 0, "Nenhum consumo local registrado", "O limite aparecerá depois do primeiro uso"

def _claude_janelas_arquivo(path):
    events=[]
    for line in path.open(errors="replace"):
        try:event=json.loads(line)
        except ValueError:continue
        message=event.get("message") or {}; usage=message.get("usage") if message.get("role")=="assistant" else None
        if not isinstance(usage,dict):continue
        stamp=event.get("timestamp")
        try:ts=datetime.fromisoformat(str(stamp).replace("Z","+00:00")).timestamp()
        except (ValueError,TypeError):continue
        input_direct=int(usage.get("input_tokens",0) or 0); cache_create=int(usage.get("cache_creation_input_tokens",0) or 0); cache_read=int(usage.get("cache_read_input_tokens",0) or 0); output=int(usage.get("output_tokens",0) or 0)
        events.append({"id":event.get("requestId") or message.get("id") or event.get("uuid"),"session":event.get("sessionId") or event.get("session_id") or path.stem,
            "ts":ts,"model":message.get("model") or "automático","input":input_direct,"cache_create":cache_create,"cache_read":cache_read,"output":output,
            "context":input_direct+cache_create+cache_read,"total":input_direct+cache_create+cache_read+output})
    return events

def claude_windows(folder):
    """Métricas exatas dos logs locais. Não tenta adivinhar a cota secreta do plano Pro/Max."""
    now=time.time(); events=[]; seen=set(); projects=folder/"projects"
    for path in projects.rglob("*.jsonl") if projects.exists() else ():
        for event in por_arquivo(path,_claude_janelas_arquivo) or []:
            key=event.get("id") or (event["session"],event["ts"],event["total"])
            if key in seen:continue
            seen.add(key); events.append(event)
    def window(seconds):
        selected=[e for e in events if e["ts"]>=now-seconds]
        return {"tokens":sum(e["total"] for e in selected),"input":sum(e["context"] for e in selected),"output":sum(e["output"] for e in selected),
                "calls":len(selected),"sessions":len({e["session"] for e in selected})}
    latest_by_session={}
    for event in events:
        if event["session"] not in latest_by_session or event["ts"]>latest_by_session[event["session"]]["ts"]:latest_by_session[event["session"]]=event
    latest=max(events,key=lambda e:e["ts"],default=None); week=[e for e in events if e["ts"]>=now-7*86400]; denominator=sum(e["input"]+e["cache_create"]+e["cache_read"] for e in week); cache=sum(e["cache_read"] for e in week)
    return {"five_hours":window(5*3600),"seven_days":window(7*86400),"today":window(24*3600),"latest":latest,
            "active_contexts":sorted(latest_by_session.values(),key=lambda e:e["ts"],reverse=True)[:8],"cache_percent":100*cache/denominator if denominator else 0.0}

def _codex_arquivo(path):
    """(ultimo total de tokens da sessao, timestamp mais novo com rate_limits, rate_limits)."""
    last=None; newest=""; limits={}
    for line in path.open(errors="replace"):
        try: event = json.loads(line)
        except ValueError: continue
        payload = event.get("payload", {})
        if event.get("type") != "event_msg" or payload.get("type") != "token_count": continue
        usage = (payload.get("info") or {}).get("total_token_usage") or {}
        if "total_tokens" in usage: last = int(usage.get("total_tokens", 0) or 0)
        stamp = str(event.get("timestamp", ""))
        if payload.get("rate_limits") and stamp >= newest:
            newest, limits = stamp, payload["rate_limits"]
    return last,newest,limits

def codex_usage(folder):
    total = sessions = 0; newest = ""; limits = {}
    files = []
    for sub in ("sessions", "archived_sessions"):
        if (folder/sub).exists(): files += list((folder/sub).rglob("*.jsonl"))
    for path in files:
        lido=por_arquivo(path,_codex_arquivo)
        if lido is None:continue
        last,stamp,rate=lido
        if rate and stamp>=newest: newest,limits=stamp,rate
        if last is not None: total += last; sessions += 1
    limit = "Limite do plano ainda não informado"
    primary = limits.get("primary") or {}
    if primary.get("used_percent") is not None:
        minutes = int(primary.get("window_minutes", 0) or 0)
        period = f"{minutes//60}h" if minutes < 1440 else f"{minutes//1440} dias"
        limit = f"{primary['used_percent']:.0f}% do limite usado ({period})"
    return total, f"{sessions} sessões contabilizadas", limit

def gemini_usage(folder):
    gemini_dir=folder/".gemini"
    sessions=sum(1 for _ in gemini_dir.rglob("*.json")) if gemini_dir.exists() else 0
    return 0,f"{sessions} arquivos locais de sessão/configuração","Uso e plano são exibidos pelo Antigravity CLI"

def _slug_claude(caminho):
    """Nome da pasta que o Claude Code usa em <config>/projects para um cwd."""
    return re.sub(r"[^a-zA-Z0-9]","-",str(caminho))

def claude_agent_usage(config_dir,cwd):
    """Consumo de UM agente: cada quadrante roda no proprio worktree, e o Claude Code guarda o
    historico por cwd, entao a pasta projects/<slug do cwd> so tem sessoes daquele agente."""
    base=Path(config_dir)/"projects"/_slug_claude(cwd)
    tokens=0; sem_id=0; vistos=set(); sessoes=set()
    if not base.is_dir(): return 0,"nenhuma sessão gravada nesta pasta"
    for path in base.glob("*.jsonl"):
        lido=por_arquivo(path,_claude_arquivo)
        if lido is None:continue
        chamadas,ses,tokens_sem_id,quantos_sem_id=lido
        for call_id,valor in chamadas:
            if call_id in vistos:continue
            vistos.add(call_id); tokens+=valor
        sessoes|=ses; tokens+=tokens_sem_id; sem_id+=quantos_sem_id
    if not (vistos or sem_id): return 0,"nenhuma chamada contabilizada ainda"
    return tokens,f"{len(sessoes) or 1} sessão(ões) • {len(vistos)+sem_id} chamadas"

def _codex_sessao(path):
    """(ultimo total de tokens, cwd) de um rollout do Codex — o cwd identifica o agente dono."""
    total=None; cwd=""
    for line in path.open(errors="replace"):
        try:event=json.loads(line)
        except ValueError:continue
        payload=event.get("payload") if isinstance(event.get("payload"),dict) else {}
        if not cwd:
            for fonte in (payload,event,payload.get("info") if isinstance(payload.get("info"),dict) else {}):
                if isinstance(fonte,dict) and fonte.get("cwd"):cwd=str(fonte["cwd"]);break
        if event.get("type")=="event_msg" and payload.get("type")=="token_count":
            usage=(payload.get("info") or {}).get("total_token_usage") or {}
            if "total_tokens" in usage:total=int(usage.get("total_tokens",0) or 0)
    return total,cwd

def codex_index(config_dir):
    """cwd -> (tokens, nota). Montado uma vez por ciclo: cada agente Codex so consulta o dicionario."""
    indice={}
    for sub_dir in ("sessions","archived_sessions"):
        raiz=Path(config_dir)/sub_dir
        for path in raiz.rglob("*.jsonl") if raiz.is_dir() else ():
            lido=por_arquivo(path,_codex_sessao)
            if lido is None:continue
            total,cwd=lido
            if total is None or not cwd:continue
            tokens,sessoes=indice.get(cwd,(0,0)); indice[cwd]=(tokens+total,sessoes+1)
    return {cwd:(tokens,f"{sessoes} sessão(ões) desta pasta") for cwd,(tokens,sessoes) in indice.items()}

def normalize(text):
    stripped=unicodedata.normalize("NFKD",str(text or ""))
    return "".join(c for c in stripped if not unicodedata.combining(c)).casefold().strip()

def safe_name(text):
    return re.sub(r"[^a-zA-Z0-9_-]+","-",text).strip("-")[:40] or "repo"

def _load_workspace_usage_unlocked():
    try:
        data=json.loads(WORKSPACE_USAGE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data,dict) and isinstance(data.get("workspaces"),dict) else {"version":1,"workspaces":{}}
    except (OSError,ValueError,TypeError):return {"version":1,"workspaces":{}}

def load_workspace_usage():
    with LOCK_WORKSPACE_USAGE:return _load_workspace_usage_unlocked()

def record_workspace_usage(targets,results,now=None):
    """Persiste o maior total observado por conta+worktree e amostras esparsas.

    O ID visual muda ao retomar uma grade; a chave estável evita somar novamente o
    histórico da mesma pasta. Amostras são limitadas e gravadas no máximo uma vez
    por minuto durante consumo, ou a cada 15 minutos quando não há mudança.
    """
    now=float(now or time.time()); changed=False
    with LOCK_WORKSPACE_USAGE:
        data=_load_workspace_usage_unlocked(); workspaces=data.setdefault("workspaces",{})
        for target in targets:
            tokens=max(0,int((results.get(target["id"]) or (0,""))[0] or 0))
            stable="\0".join((target["agent"],str(target["config"]),str(Path(target["cwd"]).resolve())))
            record_id=hashlib.sha256(stable.encode()).hexdigest()[:20]
            workspace=workspaces.setdefault(target["project_id"],{"name":target["project_name"],"folders":target["project_folders"],"records":{},"created_at":now})
            workspace.update(name=target["project_name"],folders=target["project_folders"],updated_at=now)
            records=workspace.setdefault("records",{}); record=records.get(record_id)
            if record is None:
                record={"id":record_id,"agent":target["agent"],"account":target["account"],"model":target["model"],"name":target["name"],"role":target["role"],
                        "cwd":target["cwd"],"first_seen":now,"last_seen":now,"tokens":0,"samples":[]}
                records[record_id]=record; changed=True
            record.update(agent=target["agent"],account=target["account"],model=target["model"],name=target["name"],role=target["role"],cwd=target["cwd"],last_seen=now)
            previous=max(0,int(record.get("tokens",0) or 0)); current=max(previous,tokens)
            samples=record.setdefault("samples",[]); last_at=float(samples[-1]["at"] if samples else 0); last_sample_tokens=int(samples[-1]["tokens"] if samples else 0)
            if not samples or (current>last_sample_tokens and now-last_at>=60) or now-last_at>=900:
                samples.append({"at":now,"tokens":current,"delta":max(0,current-last_sample_tokens)}); del samples[:-500]
                record["tokens"]=current; changed=True
        if changed:
            WORKSPACE_USAGE_FILE.parent.mkdir(parents=True,exist_ok=True); temporary=WORKSPACE_USAGE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8"); os.replace(temporary,WORKSPACE_USAGE_FILE)
    return data

def workspace_usage_summary(data,now=None):
    now=float(now or time.time()); summaries=[]
    for workspace_id,workspace in (data.get("workspaces") or {}).items():
        records=list((workspace.get("records") or {}).values()); total=sum(int(r.get("tokens",0) or 0) for r in records)
        recent=sum(int(s.get("delta",0) or 0) for r in records for s in r.get("samples",[]) if float(s.get("at",0) or 0)>=now-7*86400)
        by_role={}; by_model={}
        for record in records:
            role=record.get("name") or record.get("role") or "Agente"; model=record.get("model") or "automático"; tokens=int(record.get("tokens",0) or 0)
            by_role[role]=by_role.get(role,0)+tokens; by_model[model]=by_model.get(model,0)+tokens
        summaries.append({"id":workspace_id,"name":workspace.get("name",workspace_id),"total":total,"recent":recent,"sessions":len(records),
                          "roles":sorted(by_role.items(),key=lambda item:item[1],reverse=True),"models":sorted(by_model.items(),key=lambda item:item[1],reverse=True)})
    return sorted(summaries,key=lambda item:item["total"],reverse=True)

def default_account_dir(agent,name):
    """Caminho canônico da conta dentro de ACCOUNT_BASE (mesmo slug do diálogo de conta)."""
    return ACCOUNT_BASE/(agent or "claude")/(safe_name(name).lower() or "conta")

def account_dir_is_safe(path,agent):
    """Aceita só ACCOUNT_BASE ou o home padrão do agente; qualquer outro lugar pode ser repositório."""
    try:resolved=Path(path).expanduser().resolve()
    except (OSError,RuntimeError,ValueError):return False
    home=AGENT_HOME_DIRS.get(agent)
    return resolved.is_relative_to(ACCOUNT_BASE.resolve()) or (home is not None and resolved==home.resolve())

def unsafe_account_reason(path,agent,project_folders=()):
    """Motivo pelo qual a pasta não serve como config dir (vazio = pode usar)."""
    raw=Path(path).expanduser()
    if not raw.is_absolute():return "caminho relativo"
    if not account_dir_is_safe(raw,agent):return f"fora de {ACCOUNT_BASE}"
    resolved=raw.resolve()
    if (resolved/".git").exists():return "contém repositório Git"
    for folder in project_folders or ():
        try:other=Path(folder).expanduser().resolve()
        except (OSError,RuntimeError,ValueError):continue
        if resolved==other or resolved.is_relative_to(other):return f"pasta de projeto ({folder})"
    return ""

def account_dir(profile):
    """Config dir seguro do perfil: o gravado só se for absoluto e dentro de ACCOUNT_BASE/home do agente, senão o canônico.

    Existe por causa do incidente de 18/08/2026, em que CLAUDE_CONFIG_DIR foi exportado verbatim com o cwd num repositório.
    """
    raw=Path(profile.config_dir or "").expanduser()
    if raw.is_absolute() and account_dir_is_safe(raw,profile.agent):return str(raw.resolve())
    return str(default_account_dir(profile.agent,profile.name))

def prepare_workspaces(folders,panel_id,session_id):
    """Cria um worktree por repositório e remapeia todas as pastas selecionadas."""
    selected=[Path(p).expanduser().resolve() for p in folders]; roots={}; plain=[]
    for folder in selected:
        result=subprocess.run(["git","-C",str(folder),"rev-parse","--show-toplevel"],text=True,capture_output=True)
        if result.returncode==0: roots.setdefault(Path(result.stdout.strip()).resolve(),[]).append(folder)
        else: plain.append(folder)
    mapped_by_source={}; worktrees=[]
    base=Path.home()/".local/share/central-agentes/worktrees"/panel_id/session_id
    for root,items in roots.items():
        target=base/safe_name(root.name); branch=f"central/{panel_id}/{session_id}-{safe_name(root.name)}"
        target.parent.mkdir(parents=True,exist_ok=True)
        result=subprocess.run(["git","-C",str(root),"worktree","add","-b",branch,str(target),"HEAD"],text=True,capture_output=True)
        if result.returncode!=0: raise RuntimeError(result.stderr.strip() or "Falha ao criar worktree")
        worktrees.append({"repo":str(root),"path":str(target),"branch":branch})
        for item in items:mapped_by_source[item]=str(target/item.relative_to(root))
    for item in plain:mapped_by_source[item]=str(item)
    return [mapped_by_source[item] for item in selected],worktrees,[str(p) for p in plain]

def _run_text(args,cwd=None,limit=24000):
    try:
        result=subprocess.run(args,cwd=cwd,text=True,capture_output=True,timeout=12)
        return result.stdout.strip()[:limit] if result.returncode==0 else ""
    except (OSError,subprocess.TimeoutExpired):return ""

def _context_fingerprint(project):
    """Assinatura barata: Git HEAD + estado de trabalho; sem reler conteúdo quando nada mudou."""
    pieces=["context-v2",project.id,project.name]
    for raw in project.folders:
        folder=Path(raw).expanduser().resolve(); pieces.append(str(folder))
        root=_run_text(["git","-C",str(folder),"rev-parse","--show-toplevel"])
        if root:
            status=_run_text(["git","-C",root,"status","--porcelain=v1","--untracked-files=normal"],limit=16000)
            pieces.extend((_run_text(["git","-C",root,"rev-parse","HEAD"]),status))
            for line in status.splitlines()[:500]:
                relative=line[3:].split(" -> ")[-1]
                try:
                    stat=(Path(root)/relative).stat(); pieces.append(f"{relative}:{stat.st_mtime_ns}:{stat.st_size}")
                except OSError:pieces.append(f"{relative}:removido")
        else:
            try:
                stat=folder.stat(); pieces.append(f"{stat.st_mtime_ns}:{stat.st_size}")
                for name in ("README.md","package.json","pyproject.toml","requirements.txt","docker-compose.yml","compose.yml"):
                    path=folder/name
                    if path.exists():pieces.append(f"{name}:{path.stat().st_mtime_ns}:{path.stat().st_size}")
            except OSError:pieces.append("indisponivel")
    return hashlib.sha256("\n".join(pieces).encode()).hexdigest()

def _project_snapshot(folder):
    """Mapa determinístico e curto; é orientação, não uma cópia do repositório."""
    files=_run_text(["rg","--files","-g","!node_modules/**","-g","!.git/**","-g","!dist/**","-g","!build/**",
                     "-g","!.venv/**","-g","!__pycache__/**","-g","!graphify-out/**","-g","!*.bak-*"],cwd=str(folder),limit=50000).splitlines()
    files=sorted(files[:500],key=lambda name:(name.count("/"),name.casefold())); extensions={}
    for filename in files:
        suffix=Path(filename).suffix.lower() or "[sem extensão]"; extensions[suffix]=extensions.get(suffix,0)+1
    common=", ".join(f"{ext} ({count})" for ext,count in sorted(extensions.items(),key=lambda x:-x[1])[:12]) or "não identificado"
    important=[]
    preferred=("README.md","package.json","pyproject.toml","requirements.txt","Cargo.toml","go.mod","docker-compose.yml","compose.yml","Dockerfile","Makefile","AGENTS.md","CLAUDE.md")
    lower={name.lower():name for name in files}
    for name in preferred:
        found=lower.get(name.lower())
        if found:important.append(found)
    top=[]
    for filename in files:
        first=filename.split("/",1)[0]
        if first not in top:top.append(first)
        if len(top)>=35:break
    details=[]
    package=folder/"package.json"
    if package.exists():
        try:
            data=json.loads(package.read_text(errors="replace")); scripts=data.get("scripts") or {}; deps={**(data.get("dependencies") or {}),**(data.get("devDependencies") or {})}
            details.append("Scripts: "+", ".join(f"{k}={v}" for k,v in list(scripts.items())[:18]))
            details.append("Dependências principais: "+", ".join(list(deps)[:35]))
        except (OSError,ValueError,TypeError):pass
    readme=next((folder/name for name in ("README.md","readme.md","README") if (folder/name).exists()),None)
    if readme:
        try:
            headings=[line.strip() for line in readme.read_text(errors="replace").splitlines() if line.lstrip().startswith("#")][:24]
            if headings:details.append("Seções do README: "+" | ".join(headings))
        except OSError:pass
    git_root=_run_text(["git","-C",str(folder),"rev-parse","--show-toplevel"])
    branch=_run_text(["git","-C",str(folder),"branch","--show-current"]) if git_root else "não é Git"
    return (f"### {folder.name}\n- Pasta original: `{folder}`\n- Git/branch: `{git_root or 'não'}` / `{branch}`\n"
            f"- Entradas principais: {', '.join(top) or 'vazio'}\n- Tipos predominantes: {common}\n"
            f"- Arquivos de orientação/configuração: {', '.join(important) or 'nenhum detectado'}\n"+
            "".join(f"- {line}\n" for line in details))

def ensure_environment_context(project):
    """Cria/reutiliza o contexto compartilhado do Ambiente e devolve o caminho legível pelos agentes."""
    target=ENV_CONTEXT_BASE/safe_name(project.id); context=target/"contexto-ambiente.md"; metadata=target/"metadata.json"
    with LOCK_CONTEXT:
        fingerprint=_context_fingerprint(project)
        try:
            old=json.loads(metadata.read_text())
            if old.get("fingerprint")==fingerprint and context.exists():return context
        except (OSError,ValueError,TypeError):pass
        target.mkdir(parents=True,exist_ok=True)
        sections=[_project_snapshot(Path(raw).expanduser().resolve()) for raw in project.folders]
        text=(f"# Contexto persistente — {project.name}\n\n"
              f"Gerado em {time.strftime('%Y-%m-%d %H:%M:%S')}. Ambiente com {len(project.folders)} pasta(s).\n\n"
              "## Como usar\n\nEste mapa evita exploração repetitiva. Consulte-o primeiro, depois leia somente os arquivos "
              "necessários para a tarefa. Confirme no código qualquer detalhe que possa ter mudado. Não trate este resumo como "
              "substituto de testes ou validação.\n\n## Pastas e estrutura\n\n"+"\n".join(sections)+
              "\n## Memória operacional\n\nDecisões e checkpoints ficam em `.central-agentes/handoffs/` nos worktrees. "
              "Prefira referências a caminhos e diffs em vez de repetir arquivos inteiros entre agentes.\n")
        temporary=context.with_suffix(".tmp"); temporary.write_text(text[:30000],encoding="utf-8"); os.replace(temporary,context)
        metadata.write_text(json.dumps({"fingerprint":fingerprint,"generated_at":time.time(),"folders":project.folders},indent=2),encoding="utf-8")
        return context

def set_frame_label(frame,text):
    """Título elíptico: funções longas não podem impor uma largura mínima gigante à grade."""
    compact=getattr(frame,"_central_title_label",None)
    if isinstance(compact,Gtk.Label):
        compact.set_text(text); compact.set_tooltip_text(text)
        return
    label=frame.get_label_widget()
    if not isinstance(label,Gtk.Label):
        label=Gtk.Label(xalign=0); label.set_ellipsize(Pango.EllipsizeMode.END); label.set_max_width_chars(42)
        frame.set_label_widget(label)
    label.set_text(text); label.set_tooltip_text(text)

class BrowserPane(Gtk.Box):
    """WebKit compartilhado: controle manual do usuário e automação dos agentes."""
    def __init__(self,on_close,on_refresh=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=0); self.get_style_context().add_class("browser-pane")
        self.on_refresh=on_refresh; self.updating_apps=False; self.apps=[]
        appbar=Gtk.Box(spacing=5,margin_start=5,margin_end=5,margin_top=5); appbar.get_style_context().add_class("browser-appbar")
        self.target=Gtk.Label(label="◉ APLICAÇÕES"); self.target.get_style_context().add_class("browser-title")
        self.apps_combo=Gtk.ComboBoxText(); self.apps_combo.append("","Nenhuma aplicação detectada"); self.apps_combo.set_active(0); self.apps_combo.set_hexpand(True); self.apps_combo.connect("changed",self.application_changed)
        refresh=Gtk.Button(label="↻ Detectar"); refresh.set_tooltip_text("Procurar servidores iniciados pelos agentes"); refresh.connect("clicked",lambda *_:self.on_refresh() if self.on_refresh else None)
        close=Gtk.Button(label="×"); close.set_tooltip_text("Fechar painel de aplicações"); close.connect("clicked",lambda *_:on_close())
        appbar.pack_start(self.target,False,False,4); appbar.pack_start(self.apps_combo,True,True,0); appbar.pack_end(close,False,False,0); appbar.pack_end(refresh,False,False,0)
        bar=Gtk.Box(spacing=4,margin_start=5,margin_end=5,margin_top=4,margin_bottom=5); self.actor=Gtk.Label(label="controle manual",xalign=0); self.url=Gtk.Entry(); self.url.set_placeholder_text("Digite uma URL, por exemplo localhost:3000")
        back=Gtk.Button(label="‹"); forward=Gtk.Button(label="›"); reload_button=Gtk.Button(label="↻"); external=Gtk.Button(label="↗"); go=Gtk.Button(label="IR")
        back.set_tooltip_text("Voltar"); forward.set_tooltip_text("Avançar"); reload_button.set_tooltip_text("Recarregar"); external.set_tooltip_text("Abrir no navegador do sistema")
        back.connect("clicked",lambda *_:self.go_back()); forward.connect("clicked",lambda *_:self.go_forward()); reload_button.connect("clicked",lambda *_:self.reload()); external.connect("clicked",self.open_external); go.connect("clicked",lambda *_:self.open_url(self.url.get_text()))
        self.url.connect("activate",lambda *_:self.open_url(self.url.get_text()))
        bar.pack_start(back,False,False,0); bar.pack_start(forward,False,False,0); bar.pack_start(reload_button,False,False,0); bar.pack_start(self.url,True,True,0); bar.pack_start(go,False,False,0); bar.pack_start(external,False,False,0); bar.pack_end(self.actor,False,False,5)
        # WebKit é caro mesmo em about:blank. Com várias sessões, criar um WebView por painel
        # antecipadamente reservava centenas de MB. Ele nasce somente no primeiro uso.
        self.web=None; self.web_host=Gtk.Box(); self.web_host.set_hexpand(True); self.web_host.set_vexpand(True)
        self.web_placeholder=Gtk.Label(label="Selecione uma aplicação ou digite uma URL",justify=Gtk.Justification.CENTER); self.web_placeholder.get_style_context().add_class("browser-placeholder"); self.web_host.pack_start(self.web_placeholder,True,True,0)
        self.pack_start(appbar,False,False,0); self.pack_start(bar,False,False,0); self.pack_start(self.web_host,True,True,0)
    def ensure_web(self):
        if self.web is not None:return self.web
        self.web_host.remove(self.web_placeholder); self.web=WebKit2.WebView(); self.web.set_hexpand(True); self.web.set_vexpand(True)
        settings=self.web.get_settings(); settings.set_enable_developer_extras(True)
        self.web.connect("notify::uri",lambda view,_p:self.url.set_text(view.get_uri() or "")); self.web_host.pack_start(self.web,True,True,0); self.web_host.show_all(); return self.web
    def current_uri(self):return self.web.get_uri() if self.web is not None else ""
    def go_back(self):
        if self.web is not None and self.web.can_go_back():self.web.go_back()
    def go_forward(self):
        if self.web is not None and self.web.can_go_forward():self.web.go_forward()
    def reload(self):
        if self.web is not None:self.web.reload()
    def set_apps(self,apps):
        current=self.apps_combo.get_active_id(); self.updating_apps=True; self.apps=list(apps); self.apps_combo.remove_all()
        if apps:
            for app in apps:self.apps_combo.append(app["url"],app["label"])
            self.apps_combo.set_active_id(current if any(app["url"]==current for app in apps) else apps[0]["url"])
        else:self.apps_combo.append("","Nenhuma aplicação detectada"); self.apps_combo.set_active(0)
        self.updating_apps=False
    def application_changed(self,combo):
        url=combo.get_active_id()
        if not self.updating_apps and url:self.actor.set_text("selecionada por você"); self.open_url(url)
    def open_url(self,url):
        url=(url or "about:blank").strip()
        if "://" not in url and not url.startswith("about:"):url="http://"+url
        self.ensure_web().load_uri(url)
    def open_external(self,_button):
        url=self.current_uri() or self.url.get_text()
        if url:
            try:subprocess.Popen(["xdg-open",url],start_new_session=True)
            except OSError as error:print(f"Não foi possível abrir {url}: {error}",file=sys.stderr)
    def javascript(self,script,callback):
        def finished(view,result,_data=None):
            try:callback({"ok":True,"result":view.evaluate_javascript_finish(result).to_string()})
            except Exception as error:callback({"ok":False,"error":str(error)})
        self.ensure_web().evaluate_javascript(script,-1,None,None,None,finished,None)
    def execute(self,request,callback):
        command=request.get("browser_command")
        if command=="open":self.open_url(request.get("url")); callback({"ok":True,"url":request.get("url")}); return
        if command=="reload":self.reload(); callback({"ok":True}); return
        if command=="back":
            self.go_back()
            callback({"ok":True}); return
        if command=="snapshot":
            script="""(()=>JSON.stringify({title:document.title,url:location.href,elements:[...document.querySelectorAll('a,button,input,textarea,select,[role=button]')].slice(0,120).map((e,i)=>({i,tag:e.tagName.toLowerCase(),text:(e.innerText||e.value||e.getAttribute('aria-label')||e.placeholder||'').trim().slice(0,160),selector:e.id?'#'+CSS.escape(e.id):e.tagName.toLowerCase()+':nth-of-type('+([...e.parentElement.children].filter(x=>x.tagName===e.tagName).indexOf(e)+1)+')'}))}))()"""
            self.javascript(script,callback); return
        selector=json.dumps(str(request.get("selector") or ""))
        if command=="click":script=f"(()=>{{const e=document.querySelector({selector});if(!e)return 'elemento não encontrado';e.click();return 'clicado'}})()"
        elif command=="type":
            value=json.dumps(str(request.get("text") or "")); script=f"(()=>{{const e=document.querySelector({selector});if(!e)return 'elemento não encontrado';e.focus();e.value={value};e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}));return 'preenchido'}})()"
        elif command=="screenshot":
            BROWSER_SHOT_DIR.mkdir(parents=True,exist_ok=True); path=BROWSER_SHOT_DIR/f"browser-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:5]}.png"
            def shot_done(view,result,_data=None):
                try:view.get_snapshot_finish(result).write_to_png(str(path)); callback({"ok":True,"path":str(path)})
                except Exception as error:callback({"ok":False,"error":str(error)})
            self.ensure_web().get_snapshot(WebKit2.SnapshotRegion.FULL_DOCUMENT,WebKit2.SnapshotOptions.NONE,None,shot_done,None); return
        else:callback({"ok":False,"error":"Comando de navegador desconhecido"}); return
        self.javascript(script,callback)

class ProfileDialog(Gtk.Dialog):
    def __init__(self,parent,profile=None,agent=None):
        super().__init__(title="Adicionar conta", transient_for=parent)
        self.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Salvar", Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, margin=18); self.get_content_area().add(grid)
        self.project_folders=[f for p in (getattr(parent,"projects",None) or []) for f in p.folders]
        self.name=Gtk.Entry(text=profile.name if profile else ""); self.agent=Gtk.ComboBoxText(); self.folder=Gtk.Entry(text=profile.config_dir if profile else ""); self.folder.set_editable(False)
        self.agent.append("claude", "Claude Code"); self.agent.append("codex", "Codex"); self.agent.append("gemini", "Google Antigravity"); self.agent.set_active(0)
        if profile:self.agent.set_active_id(profile.agent)
        if agent:self.agent.set_active_id(agent); self.agent.set_sensitive(False)
        current_agent=profile.agent if profile else (agent or "claude")
        self.model=create_model_combo(current_agent,profile.default_model if profile else "")
        self.submodel=create_model_combo(current_agent,profile.subagent_model if profile else "")
        self.agent.connect("changed",self.change_model_options)
        if not profile:
            self.name.connect("changed",self.update_auto_folder); self.agent.connect("changed",self.update_auto_folder); self.update_auto_folder()
        for y, text in enumerate(("Nome da conta", "Agente", "Armazenamento automático", "Modelo padrão", "Modelo dos subordinados")):
            grid.attach(Gtk.Label(label=text, xalign=0), 0, y, 1, 1)
        grid.attach(self.name,1,0,2,1); grid.attach(self.agent,1,1,2,1)
        grid.attach(self.folder,1,2,2,1)
        grid.attach(self.model,1,3,2,1); grid.attach(self.submodel,1,4,2,1)
        grid.attach(Gtk.Label(label="Deixe o modelo vazio para usar o padrão da conta.", xalign=0),0,5,3,1)
        self.show_all()
    def change_model_options(self,combo):
        agent=combo.get_active_id(); fill_model_combo(self.model,agent); fill_model_combo(self.submodel,agent)
    def update_auto_folder(self,*_args):
        agent=self.agent.get_active_id() or "claude"
        self.folder.set_text(str(default_account_dir(agent,self.name.get_text())))
    def result(self):
        if not self.name.get_text().strip() or not self.folder.get_text().strip(): return None
        name=self.name.get_text().strip(); agent=self.agent.get_active_id(); chosen=Path(self.folder.get_text()).expanduser()
        # Incidente 18/08/2026: pasta de conta em repositório/projeto vira depósito de token — nesses casos cai no canônico e avisa no stderr.
        reason=unsafe_account_reason(chosen,agent,self.project_folders)
        if reason:
            fallback=default_account_dir(agent,name)
            print(f"[central-agentes] pasta de conta recusada ({reason}): {chosen} — usando {fallback}",file=sys.stderr)
            chosen=fallback
        return Profile(name,agent,str(chosen.resolve()),self.model.get_active_id() or "",self.submodel.get_active_id() or "")

class ProjectDialog(Gtk.Dialog):
    def __init__(self,parent,project=None):
        super().__init__(title="Ambiente de projeto",transient_for=parent); self.set_default_size(600,400)
        self.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Salvar",Gtk.ResponseType.OK)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10,margin=16); self.get_content_area().add(box)
        self.name=Gtk.Entry(text=project.name if project else ""); box.pack_start(Gtk.Label(label="Nome do ambiente",xalign=0),False,False,0); box.pack_start(self.name,False,False,0)
        add=Gtk.Button(label="Adicionar pasta (API, front, serviços…)"); add.connect("clicked",self.add_folder); box.pack_start(add,False,False,0)
        self.list=Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE); scroll=Gtk.ScrolledWindow(); scroll.add(self.list); box.pack_start(scroll,True,True,0)
        for folder in (project.folders if project else []):self.append(folder)
        remove=Gtk.Button(label="Remover pasta selecionada"); remove.connect("clicked",lambda _b:self.list.remove(self.list.get_selected_row()) if self.list.get_selected_row() else None); box.pack_start(remove,False,False,0)
        self.project_id=project.id if project else uuid.uuid4().hex[:8]; self.show_all()
    def append(self,folder):
        row=Gtk.ListBoxRow(); row.folder=folder; row.add(Gtk.Label(label=folder,xalign=0,margin=8)); self.list.add(row); self.list.show_all()
    def add_folder(self,_button):
        dlg=Gtk.FileChooserDialog(title="Adicionar pasta",transient_for=self,action=Gtk.FileChooserAction.SELECT_FOLDER); dlg.set_select_multiple(True)
        dlg.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Adicionar",Gtk.ResponseType.OK)
        if dlg.run()==Gtk.ResponseType.OK:
            existing={r.folder for r in self.list.get_children()}
            for folder in dlg.get_filenames():
                if folder not in existing:self.append(folder)
        dlg.destroy()
    def result(self):
        folders=[r.folder for r in self.list.get_children()]; name=self.name.get_text().strip()
        return Project(self.project_id,name,folders) if name and folders else None

class TerminalPanel(Gtk.Box):
    def __init__(self, sessions, project, orchestration=None,profiles=None,resume_snapshot=None,embedded_host=None,session_name=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL); self.embedded_host=embedded_host
        self.get_style_context().add_class("terminal-window")
        # Retomar uma sessão salva reaproveita o mesmo session_id: assim o checkpoint continua no
        # MESMO arquivo (em vez de nascer um 3o arquivo a cada "Retomar") e a sessão mantém identidade.
        self.panel_id=(resume_snapshot or {}).get("session_id") or uuid.uuid4().hex[:10]
        self.session_name=session_name or (resume_snapshot or {}).get("session_name") or "Sessão"
        self.project=project; self.directory=Path(project.folders[0]); self.entries=[]; self.closed=False
        # Feed compacto consumido pelo Escritório 2D. Guarda somente eventos recentes e
        # pequenos trechos já lidos pelo mascote; nunca duplica o scrollback do VTE.
        self.live_events=[]; self.live_event_sequence=0; self.live_output_signatures={}
        self.orchestration=orchestration or {}; self.profiles=list(profiles or [])
        self.roster_signature=""; self.roster_sync_timer=None
        self.cycle_minutes=int(self.orchestration.get("cycle_minutes",45) or 45)
        self.cycle_deadline=time.monotonic()+self.cycle_minutes*60; self.cycle_warning_sent=False
        # Host estável; dentro dele nasce uma árvore de Gtk.Paned. Assim cada divisória pode ser
        # arrastada sem o terminal perder o processo ou o foco, e a árvore pode ser refeita quando
        # a largura pede outra quantidade de colunas.
        self.grid = Gtk.Box(); self.grid.set_hexpand(True); self.grid.set_vexpand(True)
        self.layout_tree=None; self.pane_ratios={}; self.current_columns=0; self.current_layout_signature=None; self.featured_agent_id=None; self.reflow_pending=None
        self.overlay_grade=Gtk.Overlay(); self.overlay_grade.add(self.grid)
        self.browser=BrowserPane(self.hide_browser,self.refresh_running_apps); self.browser.set_no_show_all(True); self.browser.hide()
        self.split=Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL); self.split.pack1(self.overlay_grade,True,False); self.split.pack2(self.browser,True,False)
        panel_shell=Gtk.Box(); panel_shell.get_style_context().add_class("panel-shell")
        panel_content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0,margin=10); panel_content.get_style_context().add_class("panel-content")
        self.artifact_revealer=Gtk.Revealer(); self.artifact_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP); self.artifact_revealer.set_transition_duration(140)
        artifact_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3); artifact_box.get_style_context().add_class("artifact-shelf")
        artifact_header=Gtk.Box(spacing=5); self.artifact_toggle=Gtk.ToggleButton(label="▸  ARQUIVOS DA SESSÃO  0"); self.artifact_toggle.set_tooltip_text("Entregas e documentos produzidos pelos agentes nesta sessão")
        self.artifact_toggle.get_style_context().add_class("artifact-toggle"); self.artifact_toggle.connect("toggled",self.toggle_artifacts)
        artifact_folder=Gtk.Button(label="Abrir pasta"); artifact_folder.set_tooltip_text("Abrir o repositório de arquivos desta sessão"); artifact_folder.get_style_context().add_class("artifact-folder"); artifact_folder.connect("clicked",self.open_artifact_folder)
        self.apps_button=Gtk.Button(label="◉ Aplicações · 0"); self.apps_button.set_tooltip_text("Abrir navegador e alternar entre aplicações executadas pelos agentes"); self.apps_button.get_style_context().add_class("apps-button"); self.apps_button.connect("clicked",self.open_apps_panel)
        artifact_header.pack_start(self.artifact_toggle,True,True,0); artifact_header.pack_end(artifact_folder,False,False,0); artifact_header.pack_end(self.apps_button,False,False,0)
        self.build_artifact_explorer(); self.artifact_revealer.add(self.artifact_explorer)
        self.workspace_pane=Gtk.Paned(orientation=Gtk.Orientation.VERTICAL); self.workspace_pane.pack1(self.split,True,False); self.workspace_pane.pack2(self.artifact_revealer,False,False)
        artifact_box.pack_start(artifact_header,False,False,0); panel_content.pack_start(self.workspace_pane,True,True,0); panel_content.pack_end(artifact_box,False,False,0)
        panel_shell.pack_start(panel_content,True,True,0)
        self.root_overlay=Gtk.Overlay(); self.root_overlay.get_style_context().add_class("panel-root"); self.root_overlay.add(panel_shell)
        self.pack_start(self.root_overlay,True,True,0)
        self.camada_voo=mascote.CamadaVoo(); self.root_overlay.add_overlay(self.camada_voo)
        self.root_overlay.set_overlay_pass_through(self.camada_voo,True)
        self.controladores=[]; self.resume_snapshot=resume_snapshot
        if resume_snapshot:
            id_map={}
            for index,saved in enumerate(resume_snapshot.get("agents",[])):
                profile=next((p for p in self.profiles if p.config_dir==saved.get("profile_dir")),None) or next((p for p in self.profiles if p.agent==saved.get("agent")),None)
                if not profile:continue
                old_parent=saved.get("parent"); parent=id_map.get(old_parent); workspace=(saved.get("folders") or [],saved.get("worktrees") or [],saved.get("plain") or [])
                if not workspace[0] or any(not Path(folder).is_dir() for folder in workspace[0]):workspace=None
                prompt=(f"RETOMADA AUTOMÁTICA de uma sessão interrompida. Leia primeiro o briefing operacional em {resume_snapshot.get('brief_path')}. "
                        f"Depois consulte `{CONTROL_COMMAND} task list --mine`. Não remapeie o projeto inteiro e não peça ao usuário para repetir a missão. "
                        "Confirme ao Orquestrador, em uma mensagem curta, qual tarefa retomará e qual é o próximo passo concreto.")
                new_id=self.add_agent(profile,parent,prompt,saved.get("role","Agente geral"),saved.get("model",""),saved.get("name","Agente"),saved.get("auto_mode",False),saved.get("browser_access",False),index==0,workspace,saved.get("skin_id","classic"),saved.get("persona_id","none"))
                id_map[saved.get("id")]=new_id
            old_featured=(resume_snapshot.get("layout") or {}).get("featured_agent_id")
            self.featured_agent_id=id_map.get(old_featured)
            if self.featured_agent_id:self.reflow()
        else:
            for profile,model,name,role,auto_mode,browser_access,skin_id,persona_id in sessions:
                self.add_agent(profile,model=model,display_name=name,role=role,auto_mode=auto_mode,browser_access=browser_access,skin_id=skin_id,persona_id=persona_id)
        # O próprio painel informa visibilidade ao animador. Usar a MainWindow aqui fazia
        # sessões escondidas no Gtk.Stack continuarem desenhando todos os mascotes.
        self.animador=mascote.Animador(self,self.controladores)
        alternar=Gtk.ToggleButton(label="Mascotes"); alternar.set_active(True)
        alternar.set_tooltip_text("Mostra ou esconde o mascote de estado de cada agente")
        alternar.connect("toggled",self.alternar_mascotes)
        self.overlay_grade.connect("size-allocate",self.window_resized)
        self.connect("destroy",self.panel_destroyed)
        GLib.timeout_add_seconds(15,self.update_cycle_status)
        GLib.timeout_add_seconds(300,self.autosave_resume)
        # idle_add repete IMEDIATAMENTE enquanto o callback devolve True. refresh_artifacts,
        # refresh_running_apps e refresh_agent_tokens são callbacks de timer (True = continuar),
        # portanto precisam ser embrulhados para a primeira execução retornar False.
        self.artifact_signature=None; self.artifact_count=0; self.artifact_scanning=False; self.apps_scanning=False; self.running_apps=[]
        GLib.timeout_add_seconds(15,self.refresh_artifacts); GLib.idle_add(run_once,self.refresh_artifacts)
        GLib.timeout_add_seconds(20,self.refresh_running_apps); GLib.idle_add(run_once,self.refresh_running_apps)
        self.apply_theme(self.orchestration.get("theme","dracula"))
        embedded_host.attach_panel(self)
    def panel_visible(self):
        return not self.closed and self.embedded_host.get_visible()
    def get_title(self):
        """Nome estável usado no estado dos mascotes; o painel não é mais uma Gtk.Window."""
        return f"{self.session_name} — {self.project.name}"
    def apply_theme(self,theme):
        theme=theme if theme in ("dracula","abyss","inferno") else "dracula"
        context=self.get_style_context()
        for name in ("theme-dracula","theme-abyss","theme-inferno"):context.remove_class(name)
        context.add_class("theme-"+theme)
        palettes={"dracula":("#f8f8f2","#191a21","#ff79c6","#8be9fd"),
                  "abyss":("#d9e1ea","#050609","#6f7dff","#9aa8ff"),
                  "inferno":("#ffe3c2","#050200","#ff6a00","#ffb000")}
        for entry in self.entries:
            colors=[]
            for value in palettes[theme]:color=Gdk.RGBA(); color.parse(value); colors.append(color)
            entry["terminal"].set_colors(colors[0],colors[1],[]); entry["terminal"].set_color_cursor(colors[2]); entry["terminal"].set_color_bold(colors[3])
    def autosave_resume(self):
        if not self.panel_visible():return False
        threading.Thread(target=self.save_resume_snapshot,daemon=True).start(); return True
    def panel_destroyed(self,_window):
        if self.closed:return
        self.closed=True
        self.save_resume_snapshot(); self.animador.parar()
    def save_resume_snapshot(self):
        """Checkpoint barato: só lê estado local; nenhuma chamada a modelo ou consumo de tokens."""
        RESUME_BASE.mkdir(parents=True,exist_ok=True); agents=[]
        for entry in self.entries:
            agents.append({"id":entry["id"],"parent":entry.get("parent"),"name":entry.get("name"),"role":entry.get("role"),
                "agent":entry["profile"].agent,"profile_dir":entry["profile"].config_dir,"model":entry.get("model",""),
                "auto_mode":bool(entry.get("auto_mode")),"browser_access":bool(entry.get("browser_access")),"skin_id":entry.get("skin_id","classic"),"persona_id":entry.get("persona_id","none"),
                "folders":entry.get("folders") or [],"worktrees":entry.get("worktrees") or [],"plain":entry.get("plain") or [],"status":entry.get("status")})
        kanban=load_kanban(); tasks=kanban.get("projects",{}).get(self.project.id,{}).get("pipelines",{}).get("default",{}).get("tasks",[]); open_tasks=[t for t in tasks if t.get("stage")!="done"]
        lines=[f"# Retomada operacional — {self.project.name}","",f"Gerado automaticamente: {time.strftime('%Y-%m-%d %H:%M:%S')}","",f"## Objetivo\n{self.orchestration.get('objective') or 'Não informado.'}","","## Demandas abertas"]
        for task in open_tasks:lines.append(f"- [{dict(KANBAN_STAGES).get(task.get('stage'),task.get('stage'))}] {task.get('id')} — {task.get('title')} | responsável: {task.get('assignee') or 'sem responsável'}\n  {task.get('description','')}")
        if not open_tasks:lines.append("- Nenhuma demanda aberta no Pipeline.")
        lines += ["","## Equipe e estado local"]
        for entry in self.entries:
            lines.append(f"### {entry.get('name')} — {entry.get('role')}\n- Provedor/modelo: {entry['profile'].agent} / {entry.get('model') or 'automático'}\n- Estado ao encerrar: {entry.get('status')}\n- Pastas: {', '.join(entry.get('folders') or [])}")
            for folder in entry.get("folders") or []:
                if (Path(folder)/".git").exists() or (Path(folder)/".git").is_file():
                    try:
                        status=subprocess.run(["git","-C",folder,"status","--short"],text=True,capture_output=True,timeout=3).stdout.strip()
                        lines.append("- Alterações locais: "+(status.replace("\n","; ") if status else "nenhuma"))
                    except (OSError,subprocess.TimeoutExpired):lines.append("- Alterações locais: não foi possível verificar")
        brief=resume_brief_path(self.project.id,self.panel_id); brief_tmp=RESUME_BASE/f"{self.project.id}__{self.panel_id}-briefing-{uuid.uuid4().hex[:6]}.tmp"; brief_tmp.write_text("\n".join(lines)+"\n",encoding="utf-8"); os.replace(brief_tmp,brief)
        snapshot={"version":2,"project_id":self.project.id,"project_name":self.project.name,"session_id":self.panel_id,"session_name":self.session_name,
                  "layout":{"featured_agent_id":self.featured_agent_id},
                  "saved_at":time.time(),"brief_path":str(brief),"orchestration":self.orchestration,"agents":agents,"open_tasks":len(open_tasks)}
        target=resume_path(self.project.id,self.panel_id); temporary=RESUME_BASE/f"{self.project.id}__{self.panel_id}-{uuid.uuid4().hex[:6]}.tmp"; temporary.write_text(json.dumps(snapshot,indent=2,ensure_ascii=False),encoding="utf-8"); os.replace(temporary,target)
        if self.embedded_host:GLib.idle_add(self.embedded_host.refresh_sessions_list)
    def alternar_mascotes(self,botao):
        mostrar=botao.get_active(); self.animador.visivel=mostrar
        for controlador in self.controladores:
            # no_show_all evita que o show_all() de um subordinado novo reacenda mascotes desligados
            controlador.widget.set_no_show_all(not mostrar); controlador.widget.set_visible(mostrar)
    def show_browser(self,actor=None):
        self.browser.set_no_show_all(False); self.browser.show_all(); self.browser.actor.set_text(f"por {actor['name']}" if actor else "controle manual")
        def arrange():self.split.set_position(max(430,int(self.get_allocated_width()*.62))); self.reflow(); return False
        GLib.idle_add(arrange)
    def open_apps_panel(self,_button=None):
        self.show_browser(); self.refresh_running_apps()
    @staticmethod
    def process_app_name(cwd,root,process):
        current=cwd
        while True:
            package=current/"package.json"
            if package.is_file():
                try:
                    name=json.loads(package.read_text(encoding="utf-8")).get("name")
                    if name:return name
                except (OSError,ValueError,TypeError):pass
            if current==root or current.parent==current:break
            current=current.parent
        return cwd.name or process
    def detect_running_apps(self):
        """Associa sockets locais ao cwd das worktrees; não exibe serviços alheios."""
        roots=[]
        for entry in self.entries:
            for raw in entry.get("folders") or []:
                try:root=Path(raw).resolve()
                except OSError:continue
                roots.append((entry.get("name") or "Agente",root))
        if not roots:return []
        try:lines=subprocess.run(["ss","-H","-ltnp"],text=True,capture_output=True,timeout=4).stdout.splitlines()
        except (OSError,subprocess.TimeoutExpired):return []
        apps={}
        for line in lines:
            pid_match=re.search(r"pid=(\d+)",line); fields=line.split()
            if not pid_match or len(fields)<4:continue
            local=fields[3]; port_match=re.search(r":(\d+)$",local)
            if not port_match:continue
            port=int(port_match.group(1)); pid=int(pid_match.group(1))
            if port<1024:continue
            try:cwd=Path(f"/proc/{pid}/cwd").resolve(); command=Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip()
            except OSError:continue
            owner=None; matched_root=None
            for agent,root in roots:
                try:inside=cwd==root or cwd.is_relative_to(root)
                except (OSError,ValueError):inside=False
                if inside:owner=agent; matched_root=root; break
            if not owner:continue
            name=self.process_app_name(cwd,matched_root,command); url=f"http://127.0.0.1:{port}"
            apps[url]={"url":url,"port":port,"pid":pid,"process":command,"cwd":str(cwd),"agent":owner,"name":name,"label":f"{name}  ·  :{port}  ·  {owner}"}
        return sorted(apps.values(),key=lambda app:(app["agent"].lower(),app["port"]))
    def refresh_running_apps(self):
        if self.closed:return False
        if self.apps_scanning:return True
        self.apps_scanning=True
        def scan():
            try:apps=self.detect_running_apps()
            except Exception:traceback.print_exc(); apps=[]
            GLib.idle_add(self.apply_running_apps,apps)
        threading.Thread(target=scan,daemon=True).start(); return True
    def apply_running_apps(self,apps):
        self.apps_scanning=False
        if self.closed:return False
        self.running_apps=apps; self.apps_button.set_label(f"◉ Aplicações · {len(apps)}"); current=self.browser.current_uri() or ""
        self.browser.set_apps(apps)
        if self.browser.get_visible() and apps and (not current or current=="about:blank"):self.browser.open_url(apps[0]["url"])
        return False
    def hide_browser(self):
        self.browser.hide(); self.browser.set_no_show_all(True); GLib.idle_add(self.reflow_after_resize)
    def build_artifact_explorer(self):
        """Explorer integrado: entregas + árvores das worktrees + preview local."""
        self.artifact_explorer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0); self.artifact_explorer.set_size_request(-1,360); self.artifact_explorer.get_style_context().add_class("artifact-explorer")
        toolbar=Gtk.Box(spacing=6,margin_start=8,margin_end=6,margin_top=4,margin_bottom=4); toolbar.get_style_context().add_class("artifact-toolbar")
        title=Gtk.Label(label="EXPLORADOR",xalign=0); title.get_style_context().add_class("artifact-title")
        self.artifact_location=Gtk.Label(label="Selecione um arquivo para visualizar",xalign=0); self.artifact_location.set_ellipsize(Pango.EllipsizeMode.MIDDLE); self.artifact_location.get_style_context().add_class("artifact-location")
        self.artifact_copy=Gtk.Button(label="Copiar caminho"); self.artifact_copy.set_sensitive(False); self.artifact_copy.connect("clicked",self.copy_artifact_path)
        self.artifact_external=Gtk.Button(label="Abrir externamente"); self.artifact_external.set_sensitive(False); self.artifact_external.connect("clicked",lambda _b:self.open_artifact(None,self.preview_path) if self.preview_path else None)
        toolbar.pack_start(title,False,False,0); toolbar.pack_start(self.artifact_location,True,True,0); toolbar.pack_end(self.artifact_external,False,False,0); toolbar.pack_end(self.artifact_copy,False,False,0)
        self.artifact_store=Gtk.TreeStore(str,str,str,bool,bool) # ícone, nome, caminho, diretório, carregado
        self.artifact_tree=Gtk.TreeView(model=self.artifact_store); self.artifact_tree.set_headers_visible(False); self.artifact_tree.set_enable_search(True); self.artifact_tree.set_search_column(1); self.artifact_tree.get_style_context().add_class("artifact-tree")
        column=Gtk.TreeViewColumn(); icon=Gtk.CellRendererPixbuf(); text=Gtk.CellRendererText(); text.set_property("ellipsize",Pango.EllipsizeMode.MIDDLE); column.pack_start(icon,False); column.add_attribute(icon,"icon-name",0); column.pack_start(text,True); column.add_attribute(text,"text",1); self.artifact_tree.append_column(column)
        self.artifact_tree.connect("row-expanded",self.expand_artifact_tree); self.artifact_tree.connect("row-activated",self.activate_artifact_tree); self.artifact_tree.connect("cursor-changed",self.select_artifact_tree)
        targets=[Gtk.TargetEntry.new("text/uri-list",0,0),Gtk.TargetEntry.new("x-special/gnome-copied-files",0,1),Gtk.TargetEntry.new("text/plain",0,2),Gtk.TargetEntry.new("UTF8_STRING",0,2)]
        self.artifact_tree.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK,targets,Gdk.DragAction.COPY); self.artifact_tree.connect("drag-data-get",self.artifact_tree_drag_data)
        tree_scroll=Gtk.ScrolledWindow(); tree_scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC); tree_scroll.set_min_content_width(275); tree_scroll.add(self.artifact_tree)
        self.preview_path=None; self.preview_stack=Gtk.Stack(); self.preview_stack.get_style_context().add_class("artifact-preview")
        empty=Gtk.Label(label="Selecione um arquivo na árvore\n\nCódigo, documentos de texto e imagens abrem aqui.",justify=Gtk.Justification.CENTER); empty.get_style_context().add_class("artifact-empty"); self.preview_stack.add_named(empty,"empty")
        self.preview_text=Gtk.TextView(); self.preview_text.set_editable(False); self.preview_text.set_cursor_visible(True); self.preview_text.set_monospace(True); self.preview_text.set_wrap_mode(Gtk.WrapMode.NONE); self.preview_text.set_left_margin(10); self.preview_text.set_right_margin(10); self.preview_text.set_top_margin(8); self.preview_text.get_style_context().add_class("artifact-code")
        text_scroll=Gtk.ScrolledWindow(); text_scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC); text_scroll.add(self.preview_text); self.preview_stack.add_named(text_scroll,"text")
        self.preview_image=Gtk.Image(); image_box=Gtk.Box(); image_box.set_halign(Gtk.Align.CENTER); image_box.set_valign(Gtk.Align.CENTER); image_box.pack_start(self.preview_image,True,True,12); image_scroll=Gtk.ScrolledWindow(); image_scroll.add_with_viewport(image_box); self.preview_stack.add_named(image_scroll,"image")
        self.preview_message=Gtk.Label(justify=Gtk.Justification.CENTER); self.preview_message.set_line_wrap(True); self.preview_stack.add_named(self.preview_message,"message"); self.preview_stack.set_visible_child_name("empty")
        split=Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL); split.pack1(tree_scroll,False,False); split.pack2(self.preview_stack,True,False); split.set_position(320)
        self.artifact_explorer.pack_start(toolbar,False,False,0); self.artifact_explorer.pack_start(split,True,True,0)
    def copy_artifact_path(self,_button):
        if self.preview_path:Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(str(self.preview_path),-1)
    def add_explorer_path(self,parent,label,path,icon=None):
        path=Path(path); is_dir=path.is_dir(); node=self.artifact_store.append(parent,[icon or ("folder-symbolic" if is_dir else self.artifact_icon(path)),label,str(path),is_dir,not is_dir])
        if is_dir:self.artifact_store.append(node,["","","",False,True])
        return node
    def rebuild_artifact_tree(self,artifacts):
        self.artifact_store.clear(); delivery=self.artifact_store.append(None,["folder-documents-symbolic",f"ENTREGAS DA SESSÃO  ({len(artifacts)})","",True,True]); owners={}
        for owner,path,_mtime,_size in artifacts:
            group=owners.get(owner)
            if group is None:group=self.artifact_store.append(delivery,["avatar-default-symbolic",owner,"",True,True]); owners[owner]=group
            self.add_explorer_path(group,path.name,path)
        repos=self.artifact_store.append(None,["folder-symbolic","WORKTREES GIT DOS AGENTES","",True,True]); seen=set()
        for entry in self.entries:
            worktrees=entry.get("worktrees") or []
            roots=[(item.get("path"),item.get("branch")) for item in worktrees] or [(folder,"") for folder in entry.get("folders") or []]
            for raw,branch in roots:
                if not raw or (entry["id"],raw) in seen:continue
                seen.add((entry["id"],raw)); label=f"{entry.get('name','Agente')}  ·  {Path(raw).name}"+(f"  [{branch}]" if branch else "")
                self.add_explorer_path(repos,label,raw,"folder-symbolic")
        self.artifact_tree.expand_row(Gtk.TreePath.new_from_indices([0]),False); self.artifact_tree.expand_row(Gtk.TreePath.new_from_indices([1]),False)
    def expand_artifact_tree(self,_view,tree_iter,_path):
        if self.artifact_store.get_value(tree_iter,4):return
        folder=Path(self.artifact_store.get_value(tree_iter,2)); child=self.artifact_store.iter_children(tree_iter)
        while child:
            self.artifact_store.remove(child); child=self.artifact_store.iter_children(tree_iter)
        ignored={".git","node_modules","dist","build",".next","coverage","__pycache__",".cache","vendor"}
        try:children=sorted((p for p in folder.iterdir() if p.name not in ignored),key=lambda p:(not p.is_dir(),p.name.lower()))
        except OSError:children=[]
        for child_path in children[:800]:self.add_explorer_path(tree_iter,child_path.name,child_path)
        self.artifact_store.set_value(tree_iter,4,True)
    def activate_artifact_tree(self,_view,tree_path,_column):
        tree_iter=self.artifact_store.get_iter(tree_path); raw=self.artifact_store.get_value(tree_iter,2)
        if not raw:return
        path=Path(raw)
        if path.is_dir():
            if self.artifact_tree.row_expanded(tree_path):self.artifact_tree.collapse_row(tree_path)
            else:self.artifact_tree.expand_row(tree_path,False)
        else:self.preview_artifact(path)
    def select_artifact_tree(self,_view):
        model,tree_iter=self.artifact_tree.get_selection().get_selected()
        if not tree_iter:return
        raw=model.get_value(tree_iter,2)
        if raw and Path(raw).is_file():self.preview_artifact(Path(raw))
    def preview_artifact(self,path):
        self.preview_path=path; self.artifact_location.set_text(str(path)); self.artifact_copy.set_sensitive(True); self.artifact_external.set_sensitive(True)
        extension=path.suffix.lower()
        if extension in {".png",".jpg",".jpeg",".webp"}:
            try:
                pixbuf=GdkPixbuf.Pixbuf.new_from_file(str(path)); width,height=pixbuf.get_width(),pixbuf.get_height(); scale=min(1.0,1100/max(width,1),650/max(height,1))
                if scale<1:pixbuf=pixbuf.scale_simple(max(1,int(width*scale)),max(1,int(height*scale)),GdkPixbuf.InterpType.BILINEAR)
                self.preview_image.set_from_pixbuf(pixbuf); self.preview_stack.set_visible_child_name("image"); return
            except GLib.Error:pass
        if extension in ARTIFACT_EXTENSIONS|{".py",".js",".jsx",".ts",".tsx",".css",".scss",".sql",".sh",".toml",".ini",".env",".xml"}:
            try:
                if path.stat().st_size>2*1024*1024:raise ValueError("Arquivo acima de 2 MB")
                content=path.read_text(encoding="utf-8",errors="replace"); numbered="\n".join(f"{number:>5} │ {line}" for number,line in enumerate(content.splitlines(),1)); self.preview_text.get_buffer().set_text(numbered); self.preview_stack.set_visible_child_name("text"); return
            except (OSError,ValueError) as error:self.preview_message.set_text(f"Não foi possível gerar o preview.\n{error}")
        else:self.preview_message.set_text(f"Preview interno indisponível para {extension or 'este tipo de arquivo'}.\nUse “Abrir externamente”.")
        self.preview_stack.set_visible_child_name("message")
    def artifact_tree_drag_data(self,_tree,_context,data,info,_time):
        model,tree_iter=self.artifact_tree.get_selection().get_selected()
        if not tree_iter:return
        raw=model.get_value(tree_iter,2)
        if raw and Path(raw).is_file():self.artifact_drag_data(None,None,data,info,_time,Path(raw))
    def artifact_session_dir(self):
        return ARTIFACT_BASE/f"{safe_name(self.project.name)}-{self.project.id}"/self.panel_id
    def toggle_artifacts(self,button):
        active=button.get_active(); self.artifact_revealer.set_reveal_child(active)
        button.set_label(f"{'▾' if active else '▸'}  EXPLORADOR  ·  {self.artifact_count} ENTREGAS")
        if active:
            height=max(260,min(480,int(self.get_allocated_height()*.42))); self.artifact_explorer.set_size_request(-1,height)
            GLib.idle_add(lambda:(self.workspace_pane.set_position(max(220,self.workspace_pane.get_allocated_height()-height)),False)[1])
            self.artifact_signature=None; self.refresh_artifacts()
    def open_artifact_folder(self,_button=None):
        folder=self.artifact_session_dir(); folder.mkdir(parents=True,exist_ok=True)
        try:subprocess.Popen(["xdg-open",str(folder)],start_new_session=True)
        except OSError as error:print(f"Não foi possível abrir {folder}: {error}",file=sys.stderr)
    def open_artifact(self,_button,path):
        try:subprocess.Popen(["xdg-open",str(path)],start_new_session=True)
        except OSError as error:print(f"Não foi possível abrir {path}: {error}",file=sys.stderr)
    def artifact_drag_data(self,_row,_context,data,info,_time,path):
        """Publica o arquivo como arquivo real (URI), com texto apenas como fallback.

        Chromium/Electron (incluindo Slack) negocia text/uri-list; Nautilus também aceita
        o alvo especial do GNOME. Oferecer os dois evita que o destino receba só o caminho.
        """
        uri=path.resolve().as_uri()
        if info==0:data.set_uris([uri])
        elif info==1:data.set(data.get_target(),8,("copy\n"+uri+"\n").encode("utf-8"))
        else:data.set_text(str(path.resolve()),-1)
    def artifact_drag_begin(self,_row,context,path):
        Gtk.drag_set_icon_name(context,self.artifact_icon(path),12,12)
    def artifact_row_click(self,_row,event,path):
        if event.button==1 and event.type==Gdk.EventType._2BUTTON_PRESS:self.open_artifact(None,path)
        return False
    @staticmethod
    def artifact_icon(path):
        extension=path.suffix.lower()
        if extension in {".png",".jpg",".jpeg",".webp",".svg"}:return "image-x-generic-symbolic"
        if extension==".pdf":return "application-pdf-symbolic"
        if extension in {".xls",".xlsx",".ods",".csv"}:return "x-office-spreadsheet-symbolic"
        if extension in {".ppt",".pptx",".odp"}:return "x-office-presentation-symbolic"
        if extension in {".doc",".docx",".odt"}:return "x-office-document-symbolic"
        if extension in {".html",".htm",".json",".yaml",".yml"}:return "text-x-script-symbolic"
        return "text-x-generic-symbolic"
    def discover_artifacts(self,full_git_scan=False):
        """Entrega oficial + documentos alterados no Git, sem varrer node_modules inteiros."""
        found={}
        session_root=self.artifact_session_dir()
        if session_root.is_dir():
            try:
                for path in session_root.rglob("*"):
                    if not path.is_file() or path.suffix.lower() not in ARTIFACT_EXTENSIONS:continue
                    try:resolved=path.resolve(); stat=resolved.stat(); relative=resolved.relative_to(session_root.resolve())
                    except (OSError,ValueError):continue
                    owner=(relative.parts[0].rsplit("-",1)[0] if len(relative.parts)>1 else "Sessão anterior").replace("-"," ")
                    found[str(resolved)]=(owner,resolved,stat.st_mtime,stat.st_size)
            except OSError:pass
        for entry in self.entries:
            owner=entry.get("name") or entry["profile"].name; paths=[]; output=Path(entry.get("artifact_dir") or self.artifact_session_dir()/f"{safe_name(owner)}-{entry['id']}")
            if output.is_dir():
                try:paths.extend(p for p in output.rglob("*") if p.is_file() and p.suffix.lower() in ARTIFACT_EXTENSIONS)
                except OSError:pass
            if not full_git_scan:
                for path in paths:
                    try:resolved=path.resolve(); stat=resolved.stat()
                    except OSError:continue
                    found[str(resolved)]=(owner,resolved,stat.st_mtime,stat.st_size)
                continue
            roots=set()
            for folder in entry.get("folders") or []:
                try:
                    result=subprocess.run(["git","-C",folder,"rev-parse","--show-toplevel"],text=True,capture_output=True,timeout=2)
                    if result.returncode==0:roots.add(Path(result.stdout.strip()))
                except (OSError,subprocess.TimeoutExpired):pass
            for root in roots:
                try:
                    status=subprocess.run(["git","-C",str(root),"status","--porcelain","--untracked-files=all"],text=True,capture_output=True,timeout=3).stdout
                    for line in status.splitlines():
                        raw=line[3:].strip().strip('"'); raw=raw.split(" -> ")[-1]; candidate=root/raw
                        if candidate.is_file() and candidate.suffix.lower() in ARTIFACT_EXTENSIONS:paths.append(candidate)
                    committed=subprocess.run(["git","-C",str(root),"log",f"--since=@{int(entry.get('started',time.time()))}","--name-only","--pretty=format:"],text=True,capture_output=True,timeout=3).stdout
                    for raw in committed.splitlines():
                        candidate=root/raw.strip()
                        if candidate.is_file() and candidate.suffix.lower() in ARTIFACT_EXTENSIONS:paths.append(candidate)
                except (OSError,subprocess.TimeoutExpired):pass
            for path in paths:
                try:resolved=path.resolve(); stat=resolved.stat()
                except OSError:continue
                found[str(resolved)]=(owner,resolved,stat.st_mtime,stat.st_size)
        return sorted(found.values(),key=lambda item:item[2],reverse=True)
    def refresh_artifacts(self):
        if self.closed:return False
        if self.artifact_scanning:return True
        self.artifact_scanning=True; full_git_scan=self.artifact_toggle.get_active()
        def scan():
            try:artifacts=self.discover_artifacts(full_git_scan)
            except Exception:
                traceback.print_exc(); artifacts=[]
            GLib.idle_add(self.apply_artifacts,artifacts)
        threading.Thread(target=scan,daemon=True).start(); return True
    def apply_artifacts(self,artifacts):
        self.artifact_scanning=False
        if self.closed:return False
        workspace_signature=tuple((entry["id"],tuple(entry.get("folders") or ()),tuple((w.get("path"),w.get("branch")) for w in entry.get("worktrees") or ())) for entry in self.entries)
        signature=(tuple((str(path),mtime,size,owner) for owner,path,mtime,size in artifacts),workspace_signature)
        if signature==self.artifact_signature:return False
        self.artifact_signature=signature
        self.artifact_count=len(artifacts); self.rebuild_artifact_tree(artifacts[:200]); arrow="▾" if self.artifact_toggle.get_active() else "▸"; self.artifact_toggle.set_label(f"{arrow}  EXPLORADOR  ·  {len(artifacts)} ENTREGAS"); self.artifact_explorer.show_all(); return False
    def browser_projectile(self,entry):
        source=entry.get("mascote").widget if entry.get("mascote") else None
        if not source or not source.get_mapped() or not self.browser.target.get_mapped():return
        origin=source.translate_coordinates(self.camada_voo,source.get_allocated_width()/2,source.get_allocated_height()/2)
        target=self.browser.target.translate_coordinates(self.camada_voo,self.browser.target.get_allocated_width()/2,self.browser.target.get_allocated_height()/2)
        if origin and target:
            kinds=("pedra","tomate","pato"); kind=kinds[int(time.monotonic()*10)%len(kinds)]
            self.camada_voo.voar(origin,target,objeto=kind)
    def browser_request(self,request,callback):
        entry=next((e for e in self.entries if e["id"]==request.get("parent")),None)
        if not entry:return callback({"ok":False,"error":"Agente de origem não encontrado"})
        if not entry.get("browser_access"):return callback({"ok":False,"error":"A flag NAVEGADOR não está habilitada para este agente"})
        self.show_browser(entry); self.browser_projectile(entry); self.browser.execute(request,callback)
    def add_agent(self,profile,parent_id=None,prompt="",role="",model="",display_name="",auto_mode=False,browser_access=False,is_master_override=None,workspace_override=None,skin_id="classic",persona_id="none"):
        is_master=not self.entries if is_master_override is None else bool(is_master_override)
        session_id = uuid.uuid4().hex[:10]; prefix = "↳ " if parent_id else "★ "
        display_name=display_name or role or profile.name
        label=f"{prefix}{display_name}"+(f" — {role}" if role and role!=display_name else "")+f" • {profile.agent}"
        frame = Gtk.Frame(); set_frame_label(frame,label); frame.set_hexpand(True); frame.set_vexpand(True)
        # Dez terminais com 20 mil linhas retinham muita memória de glyph/layout. O histórico
        # operacional continua confortável com 8 mil linhas e reduz bastante o custo por sessão.
        term = Vte.Terminal(); term.set_scrollback_lines(8000); term.set_font_scale(.84)
        # VTE 0.76 sempre adapta a visualização ao redimensionar; o setter antigo foi
        # descontinuado e só produzia DeprecationWarning na abertura.
        term.set_size(24,6); term.set_size_request(80,60); term.set_hexpand(True); term.set_vexpand(True)
        foreground=Gdk.RGBA(); foreground.parse("#f8f8f2"); background=Gdk.RGBA(); background.parse("#191a21"); cursor=Gdk.RGBA(); cursor.parse("#ff79c6"); bold=Gdk.RGBA(); bold.parse("#8be9fd")
        term.set_colors(foreground,background,[]); term.set_color_cursor(cursor); term.set_color_bold(bold)
        term.set_tooltip_text("Ctrl+V/Ctrl+Shift+V ou botão direito cola texto; prints são salvos e têm o caminho colado")
        term.connect("key-press-event",self.paste_clipboard)
        term.connect("button-press-event",self.terminal_context_menu)
        config_dir=account_dir(profile)  # nunca o valor cru do perfil: o cwd aqui é a pasta do projeto (incidente 18/08/2026)
        skin_id=skin_store.get(skin_id or self.orchestration.get("mascot_skin","classic"))["id"]
        camada,controlador=mascote.envolver(term,skin_id)  # skin pertence ao agente, não à grade
        shell=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0); toolbar=Gtk.Box(spacing=4,margin=2); toolbar.get_style_context().add_class("live-agent-toolbar")
        compact_title=Gtk.Label(label=label,xalign=0); compact_title.set_ellipsize(Pango.EllipsizeMode.END); compact_title.set_max_width_chars(44)
        compact_title.set_tooltip_text(label); compact_title.get_style_context().add_class("live-agent-title")
        # O título integra a toolbar: elimina a segunda faixa do cabeçalho do Gtk.Frame.
        frame._central_title_label=compact_title; frame.set_label_widget(None)
        live_status=Gtk.Label(label="● ATIVO",xalign=0); live_status.set_tooltip_text("Agente ativo"); live_status.get_style_context().add_class("live-agent-status")
        pause=Gtk.Button(label="⏸"); pause.set_tooltip_text("Pausar agente")
        configure=Gtk.Button(label="⚙"); configure.set_tooltip_text("Configurar ou substituir agente")
        finish=Gtk.Button(label="■"); finish.set_tooltip_text("Encerrar agente")
        # Um mesmo Gtk.Button não pode ser um bom botão de clique e puxador de DnD:
        # ao iniciar o drag o GTK consome o gesto antes de emitir "clicked". As duas
        # ações agora são deliberadamente separadas.
        move=Gtk.Button(label="⠿"); move.set_tooltip_text("Segure e arraste para reposicionar este agente")
        move.get_style_context().add_class("agent-drag-handle")
        feature=Gtk.Button(label="◇ Destaque"); feature.set_tooltip_text("Deixar este agente grande à esquerda e organizar os demais à direita")
        feature.get_style_context().add_class("agent-feature-button")
        pause.set_sensitive(False); configure.set_sensitive(False)
        pause.get_style_context().add_class("live-control"); configure.get_style_context().add_class("live-control"); finish.get_style_context().add_class("live-danger")
        toolbar.pack_start(move,False,False,0); toolbar.pack_start(compact_title,True,True,2); toolbar.pack_start(live_status,False,False,3)
        toolbar.pack_end(finish,False,False,0); toolbar.pack_end(configure,False,False,0); toolbar.pack_end(pause,False,False,0); toolbar.pack_end(feature,False,False,2)
        shell.pack_start(toolbar,False,False,0); shell.pack_start(camada,True,True,0)
        # clicar em qualquer ponto do quadrante (mesmo no mascote) foca o terminal daquele agente
        camada.connect("button-press-event",lambda _w,_e,t=term:t.grab_focus() or False)
        frame.add(shell); self.controladores.append(controlador)
        if not getattr(getattr(self,"animador",None),"visivel",True):
            controlador.widget.set_no_show_all(True)  # subordinado nasce escondido se os mascotes estao desligados
        Path(config_dir).mkdir(parents=True,exist_ok=True)
        active_model=model or profile.default_model
        artifact_dir=self.artifact_session_dir()/f"{safe_name(display_name)}-{session_id}"; artifact_dir.mkdir(parents=True,exist_ok=True)
        # o quadrante entra na grade ja, com status "preparando"; os git worktree add vao para uma
        # thread. Antes rodavam no main loop: medido 0,16 s (repo de 503 MB) e 0,39 s (1,3 GB) por
        # repositorio, ou seja ~6,6 s de UI congelada num spawn --count 12 com dois repos — e
        # passando de 15 s o cliente recebia "Tempo esgotado" enquanto o spawn seguia e concluia
        entry={"id":session_id,"parent":parent_id,"profile":profile,"model":active_model,"folders":[],"worktrees":[],
               "plain":[],"frame":frame,"terminal":term,"label":label,"name":display_name,
               "role":role or "Agente geral","status":"preparando","mascote":controlador,"skin_id":skin_id,"persona_id":persona_store.get(persona_id)["id"],"auto_mode":bool(auto_mode),"browser_access":bool(browser_access),
               "started":time.time(),"pid":None,"pause_button":pause,"configure_button":configure,"live_status":live_status,
               "feature_button":feature,"drag_handle":move,"artifact_dir":str(artifact_dir)}
        reorder_targets=[Gtk.TargetEntry.new("application/x-central-agent",Gtk.TargetFlags.SAME_APP,0)]
        move.drag_source_set(Gdk.ModifierType.BUTTON1_MASK,reorder_targets,Gdk.DragAction.MOVE)
        move.connect("drag-data-get",lambda _w,_ctx,data,_info,_time,s=session_id:data.set_text(s,-1))
        feature.connect("clicked",self.toggle_featured_agent,entry)
        # O VTE e o overlay ocupam o frame inteiro e não propagam DnD para o ancestral.
        # Registrar cada camada torna possível soltar em qualquer ponto visível do quadrante.
        for drop_target in (frame,shell,toolbar,camada,term):
            drop_target.drag_dest_set(Gtk.DestDefaults.ALL,reorder_targets,Gdk.DragAction.MOVE)
            drop_target.connect("drag-data-received",self.reorder_agent_drop,entry)
        pause.connect("clicked",self.toggle_live_agent,entry); configure.connect("clicked",self.configure_live_agent,entry); finish.connect("clicked",self.finish_live_agent,entry)
        self.entries.append(entry); set_frame_label(frame,f"{label} • preparando workspace…"); self.reflow(); self.show_all()
        def preparar():
            try:
                if workspace_override:
                    workspace=workspace_override
                else:
                    with LOCK_WORKTREE:   # serializa o git, sem prender a UI
                        workspace=prepare_workspaces(self.project.folders,self.panel_id,session_id)
                context_path=ensure_environment_context(self.project)
                dados=(workspace,context_path)
            except RuntimeError as error: dados=error
            except Exception as error:
                traceback.print_exc(); dados=RuntimeError(f"Falha ao preparar contexto: {error}")
            GLib.idle_add(concluir,dados)
        def concluir(dados):
            if entry not in self.entries: return False   # quadrante saiu da grade enquanto preparava
            if isinstance(dados,RuntimeError):
                term.feed(f"Falha ao criar worktree: {dados}\r\n".encode())
                folders=list(self.project.folders); worktrees=[]; plain=list(folders)
            else:
                (folders,worktrees,plain),context_path=dados
            entry.update(folders=folders,worktrees=worktrees,plain=plain,status="ativo")
            pause.set_sensitive(True); configure.set_sensitive(True); live_status.set_text("● ATIVO")
            set_frame_label(frame,label)
            iniciar(folders,worktrees,plain,context_path if not isinstance(dados,RuntimeError) else None)
            return False
        def iniciar(folders,worktrees,plain,context_path=None):
            env = GLib.get_environ()
            variable={"claude":"CLAUDE_CONFIG_DIR","codex":"CODEX_HOME"}.get(profile.agent)
            if variable:env = GLib.environ_setenv(env,variable,config_dir,True)
            if profile.agent=="claude":env = GLib.environ_setenv(env,"DISABLE_AUTOUPDATER","1",True)
            for key,value in (("CENTRAL_AGENT_SOCKET",str(SOCKET_PATH)),("CENTRAL_AGENT_PANEL",self.panel_id),
                              ("CENTRAL_AGENT_SESSION",session_id),("CENTRAL_AGENT_TYPE",profile.agent),
                              ("CENTRAL_AGENT_BROWSER","1" if browser_access else "0"),("CENTRAL_AGENTS_OUTPUT_DIR",str(artifact_dir))):
                env = GLib.environ_setenv(env,key,value,True)
            guide = ("Você está na Central de Agentes e pode criar qualquer quantidade de subordinados visíveis. "
                     f"Quando necessário, execute: {CONTROL_COMMAND} spawn --count N --agent same --prompt 'tarefa'. "
                     "Use --roles 'papel 1,papel 2' para especialidades. Os novos agentes aparecerão em quadrantes. "
                     f"Se você for subordinado, reporte ao principal com: {CONTROL_COMMAND} report --message 'resultado'. "
                     "Os agentes já abertos na grade também conversam entre si, e não apenas com subordinados: "
                     f"{CONTROL_COMMAND} list mostra quem está ativo, "
                     f"{CONTROL_COMMAND} send --to 'Nome ou função' --message 'tarefa' delega ou pergunta a um agente da grade "
                     "(repita --to para vários destinos ou use --to all) e "
                     f"{CONTROL_COMMAND} broadcast --message 'aviso' fala com todos os outros.")
            guide += (f" O Pipeline persistente do Ambiente é a fonte oficial das demandas: `{CONTROL_COMMAND} task list` consulta o quadro; "
                      f"`{CONTROL_COMMAND} task list --mine` mostra apenas suas tarefas; "
                      f"`{CONTROL_COMMAND} task move T-ID doing|review|done` atualiza o cartão. Não declare uma demanda concluída sem movê-la para `done`.")
            guide += (f" REPOSITÓRIO DE ARQUIVOS DA SESSÃO: {artifact_dir}. Todo documento ou artefato destinado ao usuário "
                      "(relatório, especificação, PDF, planilha, apresentação, imagem ou HTML) deve ser salvo ou copiado para essa pasta ao concluir. "
                      "Código-fonte continua na worktree. Informe o caminho final na resposta; a Central exibirá o arquivo na gaveta 📎 Arquivos.")
            if is_master:
                policy=self.orchestration.get("policy","balanced"); policy_text=ORCHESTRATION_POLICIES.get(policy,ORCHESTRATION_POLICIES["balanced"])[1]
                objective=self.orchestration.get("objective","").strip() or "Aguarde o objetivo do usuário."
                cycle=int(self.orchestration.get("cycle_minutes",45) or 45)
                roster="\n".join(f"- {member['name']} | função: {member['role']} | tipo: {member['profile'].agent} | id: {member['id']}"
                                 +(" | VOCÊ" if member is entry else "") for member in self.entries)
                compact=(" Use comunicação extremamente compacta: fatos, decisões, caminhos e riscos; sem introduções ou repetição. "
                         "Não compacte código, comandos, erros ou critérios de aceite.") if self.orchestration.get("compact",True) else ""
                guide += (f" Você é o ORQUESTRADOR e o único ponto de contato com o usuário. Objetivo inicial: {objective} "
                          f"Esta equipe JÁ ESTÁ ABERTA na grade da Central:\n{roster}\n"
                          f"A fonte oficial e dinâmica desta equipe é `{CONTROL_COMMAND} list`. Use esse comando antes de afirmar "
                          "que não há agentes e para atualizar o roster. NÃO use ListAgents, Task, agentes customizados de .claude/agents "
                          "ou a lista de subagentes nativos do Claude/Codex para descobrir a equipe da Central: esses recursos pertencem "
                          "a uma camada separada e podem responder 'No reachable agents' mesmo com todos os terminais da grade ativos. "
                          f"Delegue aos membros acima com `{CONTROL_COMMAND} send --to 'Nome' --message 'tarefa'`; não recrie agentes que já estão na grade. "
                          f"Registre cada demanda antes de delegar com `{CONTROL_COMMAND} task add --title 'título' --assignee 'Nome' --description 'critério de aceite' --stage ready`. "
                          "Ao delegar teste visual/UI, determine explicitamente que o agente abra o navegador EMBUTIDO da Central; "
                          "Playwright headless, screenshots em /tmp e testes unitários não contam como evidência visual para o usuário. "
                          "Antes de delegar, apresente uma estimativa em três faixas (pequena/média/grande), papéis necessários, "
                          "risco e orçamento aproximado de contexto; estimativa não é medição exata. "
                          f"Política: {policy_text} Cada ciclo tem no máximo {cycle} minutos. "
                          "Não reinicie um agente no meio de uma escrita. Ao terminar uma etapa ou aproximar-se do limite, peça um "
                          "checkpoint curto com: concluído, arquivos, testes, pendências e próximo passo. Grave handoffs em "
                          ".central-agentes/handoffs/ e só então encerre/substitua a sessão. Especialistas devem responder ao Master, "
                          "não ao usuário. Não abra os cinco papéis automaticamente: ative apenas quem agrega valor à tarefa."+compact)
            else:
                guide += (" Você é especialista subordinado. Não converse diretamente com o usuário nem amplie o escopo. "
                          "Reporte ao Orquestrador com resultado verificável, arquivos alterados, testes, riscos e pendências.")
            if browser_access:
                guide += (f" REGRA OBRIGATÓRIA DE UI: se a tarefa mencionar navegador, frontend, UI, visual ou teste da tela, "
                          f"a PRIMEIRA ação de navegador deve ser `{CONTROL_COMMAND} browser open URL`, pois somente esse comando "
                          "abre a aba visível dentro da Central. Não substitua por Playwright/Puppeteer headless, script próprio ou screenshot em /tmp. "
                          f"Você pode controlar o navegador embutido com: {CONTROL_COMMAND} browser open URL; "
                          f"{CONTROL_COMMAND} browser snapshot; {CONTROL_COMMAND} browser click SELETOR; "
                          f"{CONTROL_COMMAND} browser type SELETOR TEXTO; {CONTROL_COMMAND} browser screenshot. "
                          "Use snapshot antes de interagir e o navegador aparecerá ao lado da grade.")
            identity_note=f"Seu nome nesta grade é '{display_name}'. Sua função é '{role or 'Agente geral'}'."+persona_store.prompt(persona_id)
            workspace_note="Pastas desta sessão: "+", ".join(folders)
            if worktrees:workspace_note += ". Branches isoladas: "+", ".join(w["branch"] for w in worktrees)
            if plain:workspace_note += ". Atenção: estas pastas não são Git e não estão isoladas: "+", ".join(plain)
            if context_path:
                workspace_note += (f". Contexto persistente do Ambiente: {context_path}. Leia esse arquivo antes de mapear o projeto; "
                                   "depois investigue apenas os caminhos relevantes e valide detalhes diretamente no código")
            initial=f"{guide}\n{identity_note}\n{workspace_note}\n\n{prompt}" if prompt else f"{guide}\n{identity_note}\n{workspace_note}"; args=[str(CLAUDE_STABLE) if profile.agent=="claude" and CLAUDE_STABLE.exists() else ("agy" if profile.agent=="gemini" else profile.agent)]
            if active_model:args += ["--model",active_model]
            if profile.agent=="codex" and auto_mode:args += ["--approve-for-me"]
            elif profile.agent=="gemini" and auto_mode:args += ["--dangerously-skip-permissions"]
            extras=folders[1:]
            if context_path:extras.append(str(context_path.parent))
            if profile.agent=="claude" and extras:args += ["--add-dir",*extras]
            elif profile.agent=="codex":
                for folder in extras:args += ["--add-dir",folder]
            elif profile.agent=="gemini":
                for folder in extras:args += ["--add-dir",folder]
            args.append(initial); command="exec "+" ".join(shlex.quote(x) for x in args)
            def nasceu(_terminal,pid,erro,*_extra):
                # sem o pid nao da para encerrar o agente pelo painel flutuante (o "sai daqui")
                entry["pid"]=int(pid) if pid and pid>0 else None
                if erro is not None:term.feed(f"Falha ao iniciar o agente: {erro}\r\n".encode())
                else:self.schedule_roster_sync()
            term.spawn_async(Vte.PtyFlags.DEFAULT,folders[0],["/bin/bash","-lic",command],env,
                             GLib.SpawnFlags.DEFAULT,None,None,-1,None,nasceu)
            term.connect("child-exited",self.agent_exited,entry)
            self.show_all()
        threading.Thread(target=preparar,daemon=True).start()
        return session_id
    def paste_clipboard(self,terminal,event):
        key=Gdk.keyval_name(event.keyval)
        ctrl=bool(event.state&Gdk.ModifierType.CONTROL_MASK)
        shift=bool(event.state&Gdk.ModifierType.SHIFT_MASK)
        if not ctrl or key not in ("v","V") or (key=="V" and not shift):return False
        return self.paste_clipboard_content(terminal)
    def paste_clipboard_content(self,terminal):
        """Cola texto ou materializa um print e cola seu caminho no terminal."""
        clipboard=Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        if clipboard.wait_is_image_available():
            image=clipboard.wait_for_image()
            if image is not None:
                CLIPBOARD_IMAGE_DIR.mkdir(parents=True,exist_ok=True)
                filename=f"print-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.png"
                path=CLIPBOARD_IMAGE_DIR/filename
                try:image.savev(str(path),"png",[],[])
                except GLib.Error as error:
                    # antes era "except GLib.Error: pass" e caia no ramo de texto, que devolve None
                    # para clipboard de imagem: nada acontecia e o usuario nao sabia por que
                    terminal.feed(f"\r\n\x1b[31mCentral: nao consegui salvar o print em {path}: {error.message}\x1b[0m\r\n".encode("utf-8"))
                    return True
                else:
                    terminal.feed_child(shlex.quote(str(path)).encode("utf-8"))
                    return True
        if clipboard.wait_for_text() is None:return False
        # paste_clipboard da propria VTE respeita bracketed paste (\x1b[200~ ... \x1b[201~): o
        # feed_child cru mandava texto multilinha como uma sequencia de Enters, e cada quebra de
        # linha submetia um pedaco do prompt para o agente
        terminal.paste_clipboard()
        return True
    def terminal_context_menu(self,terminal,event):
        if event.button!=Gdk.BUTTON_SECONDARY:return False
        terminal.grab_focus()
        menu=Gtk.Menu(); paste=Gtk.MenuItem(label="Colar")
        paste.set_tooltip_text("Para prints, salva a imagem e cola o caminho do arquivo")
        paste.connect("activate",lambda _item:self.paste_clipboard_content(terminal)); menu.append(paste)
        copy=Gtk.MenuItem(label="Copiar seleção"); copy.set_sensitive(bool(terminal.get_has_selection()))
        copy.connect("activate",lambda _item:terminal.copy_clipboard_format(Vte.Format.TEXT)); menu.append(copy)
        menu.show_all(); menu.connect("deactivate",lambda widget:widget.destroy()); menu.popup_at_pointer(event)
        return True
    def agent_exited(self,_terminal,status,entry):
        entry["status"]="encerrado"; set_frame_label(entry["frame"],f"{entry['label']} • encerrado ({status})")
        if entry.get("live_status"):entry["live_status"].set_text("● ENCERRADO")
        if entry.get("pause_button"):entry["pause_button"].set_sensitive(False)
        if entry.get("configure_button"):entry["configure_button"].set_sensitive(True)
        if entry.get("mascote"):entry["mascote"].marcar_saida()
        self.schedule_roster_sync()
    def toggle_live_agent(self,_button,entry):
        if entry.get("status")=="encerrado":return
        pid=entry.get("pid")
        if not pid:return
        paused=entry.get("status")=="pausado"; sig=signal.SIGCONT if paused else signal.SIGSTOP
        try:os.killpg(os.getpgid(pid),sig)
        except OSError:
            try:os.kill(pid,sig)
            except OSError:return
        entry["status"]="ativo" if paused else "pausado"; entry["pause_button"].set_label("⏸ Pausar" if paused else "▶ Retomar"); entry["live_status"].set_text("● ATIVO" if paused else "● PAUSADO")
        set_frame_label(entry["frame"],entry["label"] if paused else f"{entry['label']} • pausado")
        self.schedule_roster_sync()
    def finish_live_agent(self,_button,entry):
        if entry.get("status")=="encerrado":return self.remove_agent(entry)
        dlg=Gtk.MessageDialog(transient_for=self.embedded_host,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.YES_NO,text=f"Encerrar {entry['name']}?")
        dlg.format_secondary_text("O histórico continuará visível no quadrante. Depois você poderá removê-lo ou substituí-lo.")
        confirmed=dlg.run()==Gtk.ResponseType.YES; dlg.destroy()
        if not confirmed:return
        if entry.get("status")=="pausado":
            try:os.killpg(os.getpgid(entry["pid"]),signal.SIGCONT)
            except OSError:pass
        self.encerrar_processo(entry); entry["status"]="encerrando"; entry["live_status"].set_text("● ENCERRANDO"); set_frame_label(entry["frame"],f"{entry['label']} • encerrando…")
    def configure_live_agent(self,_button,entry):
        dlg=Gtk.Dialog(title=f"Configurar / substituir · {entry['name']}",transient_for=self.embedded_host,modal=True); dlg.set_default_size(620,360)
        dlg.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Substituir agente",Gtk.ResponseType.OK); grid=Gtk.Grid(column_spacing=12,row_spacing=12,margin=16)
        account=Gtk.ComboBoxText()
        for index,profile in enumerate(self.profiles):account.append(str(index),f"{profile.name} · {profile.agent.title()}")
        current=next((str(i) for i,p in enumerate(self.profiles) if p.config_dir==entry["profile"].config_dir),None); account.set_active_id(current or "0")
        model=create_model_combo(entry["profile"].agent,entry.get("model","")); skin=create_skin_combo(entry.get("skin_id","classic")); persona=create_persona_combo(entry.get("persona_id","none")); auto=Gtk.CheckButton(label="AUTO MODE"); auto.set_active(bool(entry.get("auto_mode"))); browser=Gtk.CheckButton(label="NAVEGADOR"); browser.set_active(bool(entry.get("browser_access")))
        note=Gtk.Label(label="A nova sessão mantém nome, função e vínculo com a equipe. O terminal antigo será encerrado.",xalign=0); note.set_line_wrap(True); note.get_style_context().add_class("replacement-note")
        def account_changed(combo):
            if combo.get_active_id() is not None:
                profile=self.profiles[int(combo.get_active_id())]; fill_model_combo(model,profile.agent,profile.default_model); auto.set_sensitive(profile.agent in ("codex","gemini"))
        account.connect("changed",account_changed); account_changed(account)
        for row,(label,widget) in enumerate((("Conta / provedor",account),("Modelo",model),("Persona / System Prompt",persona),("Visual do mascote",skin),("Permissões",auto),("Recursos",browser))):grid.attach(Gtk.Label(label=label,xalign=0),0,row,1,1); grid.attach(widget,1,row,1,1)
        grid.attach(note,0,6,2,1); dlg.get_content_area().add(grid); dlg.show_all()
        if dlg.run()==Gtk.ResponseType.OK and account.get_active_id() is not None:
            profile=self.profiles[int(account.get_active_id())]; old_id=entry["id"]; old_index=self.entries.index(entry); was_master=not entry.get("parent") and old_index==0; parent=entry.get("parent"); name=entry["name"]; role=entry["role"]
            workspace=(list(entry.get("folders") or []),list(entry.get("worktrees") or []),list(entry.get("plain") or []))
            prompt=(f"Você substituiu o agente anterior no papel '{name}'. Continue a função: {role}. "
                    f"Consulte `{CONTROL_COMMAND} task list --mine`, o contexto persistente do Ambiente e os handoffs em .central-agentes/handoffs/. "
                    "Antes de alterar código, identifique a demanda em andamento e informe ao Orquestrador que assumiu o posto.")
            self.remove_agent(entry)
            new_id=self.add_agent(profile,parent,prompt,role,model.get_active_id() or "",name,auto.get_active() if profile.agent in ("codex","gemini") else False,browser.get_active(),was_master,workspace,skin.get_active_id() or "classic",persona.get_active_id() or "none")
            replacement=self.find_entry(new_id); self.entries.remove(replacement); self.entries.insert(min(old_index,len(self.entries)),replacement)
            for child in self.entries:
                if child.get("parent")==old_id:child["parent"]=new_id
            self.roster_signature=""; self.reflow(); self.schedule_roster_sync()
        dlg.destroy()
    def schedule_roster_sync(self):
        if self.roster_sync_timer is not None:GLib.source_remove(self.roster_sync_timer)
        self.roster_sync_timer=GLib.timeout_add_seconds(3,self.sync_roster_to_master)
    def sync_roster_to_master(self):
        self.roster_sync_timer=None
        # Espera todos os processos: enviar enquanto o Claude ainda monta a TUI pode misturar a
        # sincronização com o prompt inicial e fazer exatamente a equipe desaparecer do contexto.
        if any(e.get("status")=="preparando" or (e.get("status")!="encerrado" and not e.get("pid")) for e in self.entries):
            self.schedule_roster_sync(); return False
        master=next((e for e in self.entries if not e.get("parent") and e.get("status")!="encerrado"),None)
        if not master:return False
        active=[e for e in self.entries if e.get("status")!="encerrado"]
        signature="|".join(f"{e['id']}:{e['name']}:{e['role']}:{e['profile'].agent}" for e in active)
        if signature==self.roster_signature:return False
        self.roster_signature=signature
        rows="; ".join(f"{e['name']} [{e['profile'].agent}, id {e['id']}] — {e['role']}" for e in active)
        message=("[CENTRAL — SINCRONIZAÇÃO OBRIGATÓRIA DA EQUIPE] Esta é a equipe REAL e já aberta na grade: "+rows+". "
                 f"Confirme a sincronização citando os nomes. Para consultar mudanças execute `{CONTROL_COMMAND} list`. "
                 "Nunca use ListAgents/Agent tool/.claude/agents para responder sobre esta equipe: eles listam apenas subagentes "
                 "internos do Claude e não representam os terminais da Central. Não recrie membros que já constam acima.")
        self.deliver_text(master["terminal"],message)
        return False
    def desired_columns(self,width=None):
        count=len(self.entries)
        if not count:return 1
        measured=self.overlay_grade.get_allocated_width()
        own=self.get_allocated_width(); width=width or (measured if measured>100 else 0) or (own if own>100 else 1200)
        return max(1,min(math.ceil(math.sqrt(count)),max(1,width//430)))
    def desired_layout_signature(self,width=None):
        measured=self.overlay_grade.get_allocated_width()
        own=self.get_allocated_width(); width=width or (measured if measured>100 else 0) or (own if own>100 else 1200)
        featured=self.find_entry(self.featured_agent_id) if self.featured_agent_id else None
        if featured:
            count=max(0,len(self.entries)-1); right_columns=max(1,min(math.ceil(math.sqrt(count)) if count else 1,max(1,int(width*.64)//430)))
            return ("featured",right_columns)
        return ("grid",self.desired_columns(width))
    def window_resized(self,_window,allocation):
        signature=self.desired_layout_signature(allocation.width)
        if signature==self.current_layout_signature:return
        if self.reflow_pending is not None:GLib.source_remove(self.reflow_pending)
        self.reflow_pending=GLib.timeout_add(100,self.reflow_after_resize)
    def reflow_after_resize(self):
        self.reflow_pending=None; self.reflow(); return False
    def pane_key(self,orientation,left_entries,right_entries):
        side="h" if orientation==Gtk.Orientation.HORIZONTAL else "v"
        return side+":"+",".join(e["id"] for e in left_entries)+"|"+",".join(e["id"] for e in right_entries)
    def remember_pane(self,pane,_param,key):
        if not getattr(pane,"_central_initialized",False) or getattr(pane,"_central_applying",False):return
        size=pane.get_allocated_width() if pane.get_orientation()==Gtk.Orientation.HORIZONTAL else pane.get_allocated_height()
        if size>20:self.pane_ratios[key]=max(.12,min(.88,pane.get_position()/size))
    def size_pane(self,pane,allocation,key,default_ratio):
        size=allocation.width if pane.get_orientation()==Gtk.Orientation.HORIZONTAL else allocation.height
        if size>20 and size!=getattr(pane,"_central_size",0):
            pane._central_size=size; pane._central_applying=True
            pane.set_position(int(size*self.pane_ratios.get(key,default_ratio)))
            pane._central_applying=False; pane._central_initialized=True
    def build_panes(self,groups,orientation):
        """Árvore balanceada: permite redimensionar agentes e grupos sem criar uma coluna dominante."""
        if len(groups)==1:return groups[0][0],groups[0][1]
        middle=(len(groups)+1)//2; left_widget,left_entries=self.build_panes(groups[:middle],orientation); right_widget,right_entries=self.build_panes(groups[middle:],orientation)
        pane=Gtk.Paned(orientation=orientation); pane.set_wide_handle(False); pane.set_hexpand(True); pane.set_vexpand(True)
        pane.pack1(left_widget,True,False); pane.pack2(right_widget,True,False)
        key=self.pane_key(orientation,left_entries,right_entries)
        # Peso pelo número de células deste nível, não pelo total de agentes descendentes.
        # Assim uma linha com 3 agentes e outra com 2 continuam tendo exatamente metade da altura.
        default=middle/len(groups)
        pane.connect("notify::position",self.remember_pane,key); pane.connect("size-allocate",self.size_pane,key,default)
        return pane,left_entries+right_entries
    def reorder_agent_drop(self,target_frame,context,x,y,data,_info,event_time,target_entry):
        source_id=data.get_text(); source=next((e for e in self.entries if e["id"]==source_id),None)
        if source is None or source is target_entry:
            context.finish(False,False,event_time); return
        source_index=self.entries.index(source); target_index=self.entries.index(target_entry)
        self.entries.pop(source_index)
        if source_index<target_index:target_index-=1
        # Metade direita/inferior insere depois; a outra metade insere antes.
        after=(x>max(1,target_frame.get_allocated_width())/2) or (y>max(1,target_frame.get_allocated_height())*.72)
        self.entries.insert(min(len(self.entries),target_index+(1 if after else 0)),source)
        self.pane_ratios.clear(); self.reflow(); self.roster_signature=""; self.schedule_roster_sync()
        context.finish(True,False,event_time)
    def toggle_featured_agent(self,_button,entry):
        self.featured_agent_id=None if self.featured_agent_id==entry["id"] else entry["id"]
        self.pane_ratios.clear(); self.reflow(); threading.Thread(target=self.save_resume_snapshot,daemon=True).start()
    def build_agent_grid(self,entries,columns,prefix="grid"):
        rows=[]
        for row_index,start in enumerate(range(0,len(entries),columns)):
            row_entries=entries[start:start+columns]; row_groups=[(entry["frame"],[entry]) for entry in row_entries]
            # Mantém a geometria da grade antiga: a última linha não estica seus poucos agentes.
            # Slots vazios ocupam a célula restante, deixando todos os quadrantes do mesmo tamanho.
            while len(row_groups)<columns:
                empty=Gtk.Box(); empty.set_hexpand(True); empty.set_vexpand(True); empty.get_style_context().add_class("agent-empty-slot")
                ghost={"id":f"empty-{prefix}-{row_index}-{len(row_groups)}"}; row_groups.append((empty,[ghost]))
            rows.append(self.build_panes(row_groups,Gtk.Orientation.HORIZONTAL) if len(row_groups)>1 else row_groups[0])
        if not rows:return Gtk.Label(label="Nenhum agente na grade")
        return self.build_panes(rows,Gtk.Orientation.VERTICAL)[0] if len(rows)>1 else rows[0][0]
    def build_layout_tree(self,columns):
        featured=self.find_entry(self.featured_agent_id) if self.featured_agent_id else None
        if not featured:return self.build_agent_grid(self.entries,columns)
        others=[entry for entry in self.entries if entry is not featured]
        measured=self.overlay_grade.get_allocated_width(); own=self.get_allocated_width(); width=(measured if measured>100 else 0) or (own if own>100 else 1200)
        right_columns=max(1,min(math.ceil(math.sqrt(len(others))) if others else 1,max(1,int(width*.64)//430)))
        right=self.build_agent_grid(others,right_columns,"featured")
        right_nodes=others or [{"id":"empty-featured"}]
        key=self.pane_key(Gtk.Orientation.HORIZONTAL,[featured],right_nodes); self.pane_ratios.setdefault(key,.36)
        return self.build_panes([(featured["frame"],[featured]),(right,right_nodes)],Gtk.Orientation.HORIZONTAL)[0]
    def reflow(self):
        focused=next((entry["terminal"] for entry in self.entries if entry["terminal"].is_focus()),None)
        for entry in self.entries:
            context=entry["frame"].get_style_context(); context.remove_class("agent-featured")
            featured=entry["id"]==self.featured_agent_id
            if featured:context.add_class("agent-featured")
            button=entry.get("feature_button")
            if button:
                button.set_label("◆ Em destaque" if featured else "◇ Destaque")
                button_context=button.get_style_context()
                (button_context.add_class if featured else button_context.remove_class)("feature-active")
        # Desanexa só os frames; os processos VTE continuam vivos durante a reconstrução.
        for entry in self.entries:
            parent=entry["frame"].get_parent()
            if parent is not None:parent.remove(entry["frame"])
        if self.layout_tree is not None:
            if self.layout_tree.get_parent() is self.grid:self.grid.remove(self.layout_tree)
            # Nunca chamar destroy aqui: com um único agente layout_tree É o próprio frame.
            # Além disso, grid.remove já libera a antiga árvore de Gtk.Paned quando apropriado.
            self.layout_tree=None
        count=len(self.entries); columns=self.desired_columns(); self.current_columns=columns
        self.layout_tree=self.build_layout_tree(columns); self.grid.pack_start(self.layout_tree,True,True,0)
        self.current_layout_signature=self.desired_layout_signature()
        self.update_cycle_status(); self.grid.show_all()
        if focused is not None:GLib.idle_add(lambda:focused.grab_focus() or False)
    def update_cycle_status(self):
        if not self.panel_visible():return False
        remaining=max(0,int(self.cycle_deadline-time.monotonic())); minutes=(remaining+59)//60
        self.embedded_host.update_panel_caption(self,minutes)
        if remaining<=300 and not self.cycle_warning_sent and self.entries:
            self.cycle_warning_sent=True
            warning=(f"[GOVERNADOR DE CONTEXTO] Restam cerca de {minutes} minutos deste ciclo. "
                     "Conclua a operação atômica atual e prepare um checkpoint curto em "
                     ".central-agentes/handoffs/ com concluído, arquivos, testes, pendências e próximo passo. "
                     "Não reinicie nenhum especialista enquanto ele estiver escrevendo ou executando testes.")
            self.deliver_text(self.entries[0]["terminal"],warning)
            set_frame_label(self.entries[0]["frame"],f"{self.entries[0]['label']} • checkpoint solicitado")
        return True
        if foco is not None and foco.get_toplevel() is self: foco.grab_focus()   # depois do show_all, como no teste
    def spawn_request(self,request,all_profiles):
        # a cota conta so quem esta vivo: agentes encerrados ficam na grade (o quadrante segue
        # visivel com o log) e antes travavam o spawn como se ainda ocupassem uma vaga
        ativos=[e for e in self.entries if e.get("status")!="encerrado"]
        available=MAX_AGENTS_PER_PANEL-len(ativos)
        count=min(max(1,int(request.get("count",1))),12,available)
        if count<=0:return {"ok":False,"error":f"Limite de {MAX_AGENTS_PER_PANEL} agentes atingido"}
        parent=next((e for e in self.entries if e["id"]==request.get("parent")),self.entries[0])
        requested=request.get("agent","same")
        if requested=="same" or requested==parent["profile"].agent:profile=parent["profile"]
        else:
            profile=next((p for p in all_profiles if p.agent==requested),None)
            if not profile:return {"ok":False,"error":f"Nenhuma conta {requested} cadastrada"}
        roles=request.get("roles") or []; ids=[]
        for i in range(count):
            role=roles[i] if i<len(roles) else f"Subordinado {i+1}"
            child_prompt=(f"Você é o agente subordinado '{role}'. Seu agente principal é {parent['id']}. "
                          f"Execute esta tarefa e reporte o resultado ao principal: {request.get('prompt') or 'Aguarde instruções do usuário.'}")
            child_model=request.get("model") or profile.subagent_model or parent.get("model") or profile.default_model
            ids.append(self.add_agent(profile,parent["id"],child_prompt,role,child_model,role,
                                      bool(parent.get("auto_mode")) if profile.agent in ("codex","gemini") else False,
                                      bool(parent.get("browser_access")),skin_id=parent.get("skin_id","classic"),persona_id=request.get("persona") or infer_persona(role)))
        return {"ok":True,"created":ids,"panel":self.panel_id}
    def find_entry(self,agent_id):
        return next((e for e in self.entries if e["id"]==agent_id),None)
    def focus_request(self,request):
        """Traz a grade para a frente com o quadrante do agente focado (pedido do painel flutuante)."""
        entry=self.find_entry(request.get("agent"))
        if not entry:return {"ok":False,"error":"Agente não encontrado nesta grade"}
        if self.embedded_host:self.embedded_host.show_panel(self)
        else:self.deiconify(); self.present()
        entry["terminal"].grab_focus(); set_frame_label(entry["frame"],f"{entry['label']} • em foco")
        return {"ok":True,"id":entry["id"]}
    def project_details(self):
        """Snapshot sob demanda para o quadro da sala; nada é varrido no heartbeat."""
        kanban=load_kanban(); project_area=kanban.get("projects",{}).get(self.project.id,{})
        pipeline_id=project_area.get("active_pipeline","default"); pipeline=project_area.get("pipelines",{}).get(pipeline_id,{})
        files=[]
        for owner,path,modified,size in self.discover_artifacts(False)[:200]:
            files.append({"owner":owner,"path":str(path),"name":path.name,"size":size,"modified":modified,"extension":path.suffix.lower()})
        agents=[]
        for entry in self.entries:
            agents.append({"id":entry["id"],"name":entry.get("name",entry["profile"].name),"role":entry.get("role","Agente geral"),
                "agent":entry["profile"].agent,"account":entry["profile"].name,"model":entry.get("model") or "automático",
                "status":entry.get("status","ativo"),"branch":", ".join(worktree.get("branch","") for worktree in entry.get("worktrees") or [])})
        context_file=ENV_CONTEXT_BASE/safe_name(self.project.id)/"contexto-ambiente.md"
        return {"ok":True,"project":{"id":self.project.id,"name":self.project.name,"folders":list(self.project.folders),
            "session_id":self.panel_id,"session_name":self.session_name,"cycle_left":max(0,int(self.cycle_deadline-time.monotonic())),
            "artifact_folder":str(self.artifact_session_dir()),"context_file":str(context_file) if context_file.is_file() else "",
            "objective":self.orchestration.get("objective",""),"policy":self.orchestration.get("policy","balanced"),
            "cycle_minutes":self.cycle_minutes,"compact":bool(self.orchestration.get("compact",True))},
            "pipeline":{"id":pipeline_id,"name":pipeline.get("name","Fluxo padrão"),"tasks":list(pipeline.get("tasks",[]))},
            "files":files,"agents":agents}
    def encerrar_processo(self,entry,forte=False):
        pid=entry.get("pid")
        if not pid:return False
        aviso=signal.SIGKILL if forte else signal.SIGTERM
        try: os.killpg(os.getpgid(pid),aviso); return True
        except OSError:
            try: os.kill(pid,aviso); return True
            except OSError: return False
    def close_request(self,request):
        """Encerra o agente; se ele ja estava encerrado (ou veio remove=1), tira o quadrante da grade."""
        entry=self.find_entry(request.get("agent"))
        if not entry:return {"ok":False,"error":"Agente não encontrado nesta grade"}
        if request.get("remove") or entry.get("status")=="encerrado":
            self.remove_agent(entry); return {"ok":True,"id":entry["id"],"removed":True}
        if not self.encerrar_processo(entry):
            # sem processo vivo (ainda preparando o worktree, por exemplo): so marca e some da grade
            self.remove_agent(entry); return {"ok":True,"id":entry["id"],"removed":True}
        entry["status"]="encerrando"; set_frame_label(entry["frame"],f"{entry['label']} • encerrando…")
        return {"ok":True,"id":entry["id"],"removed":False}
    def remove_agent(self,entry):
        """Tira o quadrante da grade e garante que nada ficou rodando atras dele."""
        self.encerrar_processo(entry,forte=True)
        controlador=entry.get("mascote")
        if controlador in self.controladores:self.controladores.remove(controlador)
        if entry in self.entries:self.entries.remove(entry)
        if self.featured_agent_id==entry.get("id"):self.featured_agent_id=None
        frame=entry["frame"]
        if frame.get_parent() is not None:frame.get_parent().remove(frame)
        frame.destroy(); self.reflow()
    def agent_summary(self,entry,me=None):
        return {"id":entry["id"],"name":entry["name"],"role":entry["role"],"agent":entry["profile"].agent,
                "model":entry.get("model") or "","parent":entry.get("parent"),
                "status":entry.get("status","ativo"),"is_me":entry["id"]==me}
    def list_request(self,request):
        me=request.get("parent")
        return {"ok":True,"panel":self.panel_id,"me":me,
                "agents":[self.agent_summary(e,me) for e in self.entries]}
    def match_agents(self,wanted):
        needle=normalize(wanted)
        if not needle:return []
        exact=[e for e in self.entries if e["id"]==wanted or normalize(e["name"])==needle]
        if exact:return exact
        return [e for e in self.entries if needle in normalize(e["name"]) or needle in normalize(e["role"])]
    def peers(self,sender):
        # "preparando" ainda nao tem processo no pty: entregar la perderia a mensagem em silencio
        return [e for e in self.entries if e is not sender and e.get("status") not in ("encerrado","preparando","pausado","encerrando")]
    def controlador_de(self,terminal):
        return next((c for c in self.controladores if c.terminal is terminal),None)
    def record_live_event(self,kind,source=None,target=None,text=""):
        clean=" ".join(str(text or "").split()).strip()
        if not clean:return
        self.live_event_sequence+=1
        self.live_events.append({"id":f"{self.panel_id}-{self.live_event_sequence}","ts":time.time(),
            "panel":self.panel_id,"kind":kind,"from_id":source.get("id","") if source else "user",
            "from_name":source.get("name","") if source else "Você",
            "to_id":target.get("id","") if target else "","to_name":target.get("name","") if target else "",
            "text":clean[:280]})
        del self.live_events[:-160]
    def capture_live_output(self,entry,controller):
        """Extrai uma fala curta da cauda que o mascote já mantém em memória."""
        raw=getattr(controller,"cauda","") or ""
        lines=[" ".join(line.strip().split()) for line in raw.splitlines() if line.strip()]
        lines=[line for line in lines if not LIVE_OUTPUT_IGNORED.search(line)]
        if not lines:return ""
        excerpt=" ".join(lines[-3:])[-280:]
        signature=(entry["id"],excerpt)
        if self.live_output_signatures.get(entry["id"])==signature:return ""
        self.live_output_signatures[entry["id"]]=signature
        return excerpt
    def injetar(self,terminal,controlador,dados):
        # O sinal "commit" da VTE dispara tambem para feed_child, e e sincrono (confirmado em teste
        # nesta sessao). Sem restaurar digitou_em, a nossa propria entrega marcava "usuario
        # digitando" no mascote do destinatario — falso positivo de estado — e fazia a mensagem
        # seguinte se reagendar em cascata contra a injecao da anterior.
        marca=controlador.digitou_em if controlador is not None else None
        terminal.feed_child(dados)
        if controlador is not None: controlador.digitou_em=marca
    def deliver_text(self,terminal,text,tentativa=0):
        controlador=self.controlador_de(terminal)
        # Nao entregar em cima de quem esta digitando: o feed_child injeta na MESMA linha do prompt
        # e o \r seguinte manda o texto do usuario junto com a mensagem. Era o relato de 19/08
        # ("clico no quadrante de outro agente, digito e nada aparece"): com varios agentes
        # conversando, cada entrega comia o que estava sendo escrito. Espera a pausa e insiste.
        if (controlador is not None and time.monotonic()-controlador.digitou_em<mascote.DIGITANDO
                and tentativa*ESPERA_DIGITACAO<TETO_ESPERA_DIGITACAO):
            def retentar():
                self.deliver_text(terminal,text,tentativa+1); return False
            GLib.timeout_add(int(ESPERA_DIGITACAO*1000),retentar); return
        # feed_child manda o texto como uma rajada só; TUIs baseadas em Ink (claude/codex/gemini)
        # tratam rajada+\n como colar texto multilinha, não como Enter. Por isso o \r vai separado,
        # depois de um respiro, simulando uma tecla de verdade e enviando a mensagem sozinho.
        payload=text.encode("utf-8"); self.injetar(terminal,controlador,payload)
        entry=next((e for e in self.entries if e.get("terminal") is terminal),None)
        is_codex=bool(entry and entry["profile"].agent=="codex")
        # Colagens grandes são processadas assincronamente pelo editor do Codex. O CR
        # fixo em 200 ms podia só encerrar a colagem e deixar a mensagem no input.
        delay=min(3000,250+len(payload)//4)
        def press_enter():
            self.injetar(terminal,controlador,b"\r")
            if is_codex:GLib.timeout_add(450,lambda:self.injetar(terminal,controlador,b"\r") or False)
            return False
        GLib.timeout_add(delay,press_enter)
    def lancar_carta(self,origem_widget,destino_widget,ao_chegar):
        """Anima uma carta voando do mascote de origem até o de destino, atravessando a grade."""
        if not origem_widget.get_mapped() or not destino_widget.get_mapped():return False
        ow,oh=origem_widget.get_allocated_width(),origem_widget.get_allocated_height()
        dw,dh=destino_widget.get_allocated_width(),destino_widget.get_allocated_height()
        origem=origem_widget.translate_coordinates(self.camada_voo,ow/2,oh/2)
        destino=destino_widget.translate_coordinates(self.camada_voo,dw/2,dh/2)
        if not origem or not destino:return False
        self.camada_voo.voar(origem,destino,ao_chegar=ao_chegar)
        return True
    def notificar_chegada(self,origem_entry,destino_entry):
        """Acende o mascote de destino; se der para animar, a carta que faz isso ao pousar."""
        destino_mascote=destino_entry.get("mascote")
        if not destino_mascote:return
        origem_mascote=origem_entry.get("mascote") if origem_entry else None
        if origem_mascote and self.lancar_carta(origem_mascote.widget,destino_mascote.widget,destino_mascote.marcar_mensagem):return
        destino_mascote.marcar_mensagem()
    def send_request(self,request):
        message=" ".join(str(request.get("message","")).split())
        if not message:return {"ok":False,"error":"Mensagem vazia"}
        sender=next((e for e in self.entries if e["id"]==request.get("parent")),None)
        targets=[]
        if request.get("broadcast"):targets=self.peers(sender)
        else:
            for wanted in request.get("to") or []:
                if normalize(wanted) in ("all","todos"):targets += self.peers(sender); continue
                found=self.match_agents(wanted)
                if not found:
                    return {"ok":False,"error":f"Nenhum agente da grade corresponde a '{wanted}'",
                            "agents":[self.agent_summary(e) for e in self.entries]}
                if len(found)>1:
                    nomes=", ".join(f"{e['name']} ({e['id']})" for e in found)
                    return {"ok":False,"error":f"'{wanted}' é ambíguo; escolha um: {nomes}",
                            "agents":[self.agent_summary(e) for e in found]}
                targets.append(found[0])
        unique=[]; vistos=set(); preparando=[]; pausados=[]
        for entry in targets:
            if entry is sender or entry["id"] in vistos:continue
            if entry.get("status")=="encerrado":continue
            if entry.get("status")=="preparando":preparando.append(entry["name"]); continue
            if entry.get("status") in ("pausado","encerrando"):pausados.append(entry["name"]); continue
            vistos.add(entry["id"]); unique.append(entry)
        if not unique:
            if preparando:
                return {"ok":False,"error":"Ainda preparando o workspace: "+", ".join(preparando)+". Tente de novo em alguns segundos."}
            if pausados:return {"ok":False,"error":"Agente pausado ou encerrando: "+", ".join(pausados)+". Retome-o antes de enviar mensagens."}
            return {"ok":False,"error":"Nenhum outro agente ativo para receber a mensagem"}
        origem=f"{sender['name']} — {sender['id']}" if sender else "usuário da Central"
        resposta=(f" Responda com: {CONTROL_COMMAND} send --to '{sender['name']}' --message '...'"
                  if sender else "")
        for entry in unique:
            browser_rule=""
            if entry.get("browser_access") and re.search(r"\b(navegador|browser|frontend|front-end|ui|visual|tela)\b",message,re.I):
                browser_rule=(f" [REGRA AUTOMÁTICA DA CENTRAL] Validação visual exige abrir a aba visível com "
                              f"`{CONTROL_COMMAND} browser open URL`. Playwright/headless e screenshots em /tmp não substituem essa etapa.")
            text=f"[MENSAGEM DE {origem}] {message}{browser_rule}{resposta}"
            self.deliver_text(entry["terminal"],text)
            self.notificar_chegada(sender,entry)
            self.record_live_event("message",sender,entry,message)
            rotulo=sender["name"] if sender else "Central"
            set_frame_label(entry["frame"],f"{entry['label']} • msg de {rotulo}")
        return {"ok":True,"delivered":[{"id":e["id"],"name":e["name"]} for e in unique]}
    def report_request(self,request):
        child=next((e for e in self.entries if e["id"]==request.get("parent")),None)
        if not child or not child.get("parent"):return {"ok":False,"error":"Esta sessão não possui agente principal"}
        parent=next((e for e in self.entries if e["id"]==child["parent"]),None)
        if not parent:return {"ok":False,"error":"Agente principal não encontrado"}
        if parent.get("status")=="pausado":return {"ok":False,"error":"O agente principal está pausado; retome-o antes de enviar o relatório"}
        message=str(request.get("message","")).strip()
        if not message:return {"ok":False,"error":"Relatório vazio"}
        text=f"[RELATÓRIO DO SUBORDINADO {child['id']} — {child['label']}]\n{message}"  # idem: \n inicial removido
        self.deliver_text(parent["terminal"],text)
        self.notificar_chegada(child,parent)
        self.record_live_event("message",child,parent,message)
        set_frame_label(child["frame"],f"{child['label']} • reportou")
        return {"ok":True,"delivered_to":parent["id"]}

class MainWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Central de Agentes"); self.set_default_size(1240,780); self.set_border_width(0)
        self.get_style_context().add_class("central-window")
        self.profiles=load_profiles(); self.projects,self.last_project,self.saved_grid,self.saved_orchestration=load_state(); self.kanban=load_kanban(); self.session_specs=[]; self.panels=[]; self.loading_grid=True
        shell=Gtk.Box(); shell.get_style_context().add_class("dracula-shell"); self.add(shell)
        self.sidebar=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=18,margin=0); self.sidebar.set_size_request(238,-1); self.sidebar.get_style_context().add_class("app-sidebar"); shell.pack_start(self.sidebar,False,False,0)
        brand=Gtk.Box(spacing=9); brand.get_style_context().add_class("brand-block"); self.brand_logo=Gtk.Label(label="C"); self.brand_logo.get_style_context().add_class("brand-logo"); self.brand_text=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=1); brand_name=Gtk.Label(label="Central de Agentes",xalign=0); brand_name.get_style_context().add_class("brand-name"); brand_version=Gtk.Label(label="V3 · LOCAL",xalign=0); brand_version.get_style_context().add_class("brand-version"); self.brand_text.pack_start(brand_name,False,False,0); self.brand_text.pack_start(brand_version,False,False,0); self.sidebar_toggle=Gtk.Button(label="‹"); self.sidebar_toggle.get_style_context().add_class("sidebar-collapse"); self.sidebar_toggle.set_tooltip_text("Recolher ou expandir a barra lateral"); self.sidebar_toggle.connect("clicked",self.toggle_sidebar); brand.pack_start(self.brand_logo,False,False,0); brand.pack_start(self.brand_text,True,True,0); brand.pack_end(self.sidebar_toggle,False,False,0); self.sidebar.pack_start(brand,False,False,0)
        content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL); content.get_style_context().add_class("app-content"); shell.pack_start(content,True,True,0)
        self.topbar=Gtk.Box(spacing=12); self.topbar.get_style_context().add_class("app-topbar"); titles=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2); self.view_title=Gtk.Label(xalign=0); self.view_title.get_style_context().add_class("view-title"); self.view_subtitle=Gtk.Label(xalign=0); self.view_subtitle.get_style_context().add_class("view-subtitle"); titles.pack_start(self.view_title,False,False,0); titles.pack_start(self.view_subtitle,False,False,0)
        floating=Gtk.Button(label="●  Mascotes"); floating.get_style_context().add_class("topbar-action"); floating.set_tooltip_text("Abre uma janela sempre visível somente com os mascotes"); floating.connect("clicked",self.open_floating_mascots)
        self.theme_combo=Gtk.ComboBoxText()
        for key,label in (("dracula","Dracula"),("abyss","Abyss · escuro"),("inferno","Inferno · laranja")):self.theme_combo.append(key,label)
        self.theme_combo.set_active_id(self.saved_orchestration.get("theme","dracula")); self.theme_combo.set_tooltip_text("Tema visual da Central e dos painéis")
        self.theme_combo.connect("changed",self.change_theme)
        self.skin_combo=Gtk.ComboBoxText()
        for key,item in skin_store.catalog().items():self.skin_combo.append(key,f"{item['name']} · {item['author']}")
        self.skin_combo.set_active_id(self.saved_orchestration.get("mascot_skin","classic")); self.skin_combo.set_tooltip_text("Escolha a aparência e o comportamento dos mascotes")
        self.skin_combo.connect("changed",self.change_mascot_skin)
        self.new_environment=Gtk.Button(label="Novo ambiente"); self.new_environment.get_style_context().add_class("suggested-action"); self.new_environment.connect("clicked",lambda _b:self.edit_project(None))
        self.edit_folders=Gtk.Button(label="Editar pastas"); self.edit_folders.connect("clicked",lambda _b:self.edit_project(self.current_project()))
        self.pipeline_add=Gtk.Button(label="＋ Nova tarefa"); self.pipeline_add.get_style_context().add_class("suggested-action"); self.pipeline_add.connect("clicked",self.task_dialog)
        self.pipeline_refresh=Gtk.Button(label="↻ Atualizar"); self.pipeline_refresh.connect("clicked",lambda _b:self.refresh_kanban())
        self.topbar.pack_start(titles,True,True,0); self.topbar.pack_end(self.new_environment,False,False,0); self.topbar.pack_end(self.edit_folders,False,False,0); self.topbar.pack_end(self.pipeline_add,False,False,0); self.topbar.pack_end(self.pipeline_refresh,False,False,0); self.topbar.pack_end(floating,False,False,0); self.topbar.pack_end(self.skin_combo,False,False,0); self.topbar.pack_end(self.theme_combo,False,False,0); content.pack_start(self.topbar,False,False,0)
        self.page_stack=Gtk.Stack(); self.page_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE); self.page_stack.set_transition_duration(140); content.pack_start(self.page_stack,True,True,0)
        pages=(("grade","Configuração","Monte a equipe, escolha contas e defina o objetivo",self.sessions_page()),)
        self.loading_grid=False; self.persist_state()
        pages += (("pipeline","Pipeline","Acompanhe demandas, responsáveis e andamento",self.kanban_page()),("consumo","Contas e consumo","Janelas, contexto e eficiência por conta",self.accounts_page()))
        self.nav_buttons=[]; self.sidebar_nav=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4); self.sidebar_nav.get_style_context().add_class("sidebar-nav"); self.sidebar.pack_start(self.sidebar_nav,False,False,0)
        for key,title_text,subtitle,page in pages:
            view_title="Pipeline operacional" if key=="pipeline" else title_text
            self.page_stack.add_named(page,key); button=Gtk.ToggleButton(label=title_text); button.nav_label=title_text; button.nav_icon={"grade":"⚙","pipeline":"▦","consumo":"◴"}[key]; button.set_tooltip_text(title_text); button.get_style_context().add_class("sidebar-item"); button.connect("clicked",self.select_page,key,view_title,subtitle); self.sidebar_nav.pack_start(button,False,False,0); self.nav_buttons.append((key,button,view_title,subtitle))
        self.office_button=Gtk.Button(label="Escritório 2D"); self.office_button.nav_label="Escritório 2D"; self.office_button.nav_icon="▣"; self.office_button.set_tooltip_text("Abrir o escritório 2D dos agentes"); self.office_button.get_style_context().add_class("sidebar-item"); self.office_button.connect("clicked",self.open_2d_office); self.sidebar_nav.pack_start(self.office_button,False,False,0)
        self.session_card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); self.session_card.get_style_context().add_class("sidebar-session"); session_label=Gtk.Label(label="SESSÃO",xalign=0); session_label.get_style_context().add_class("sidebar-caption"); self.sidebar_status=Gtk.Label(label="●  Nenhum terminal ativo",xalign=0); self.sidebar_status.get_style_context().add_class("sidebar-status"); self.sidebar_path=Gtk.Label(label="Ambiente local",xalign=0); self.sidebar_path.set_line_wrap(True); self.sidebar_path.get_style_context().add_class("sidebar-path"); self.theme_totem=Gtk.Label(xalign=0); self.theme_totem.get_style_context().add_class("theme-totem"); self.session_card.pack_start(session_label,False,False,0); self.session_card.pack_start(self.sidebar_status,False,False,0); self.session_card.pack_start(self.sidebar_path,False,False,0); self.session_card.pack_start(self.theme_totem,False,False,0); self.sidebar.pack_end(self.session_card,False,False,0)
        self.sidebar_collapsed=bool(self.saved_orchestration.get("sidebar_collapsed",False)); self.set_sidebar_collapsed(self.sidebar_collapsed,persist=False)
        self.apply_theme(self.theme_combo.get_active_id() or "dracula",persist=False)
        self.select_page(None,"grade","Configuração","Monte a equipe, escolha contas e defina o objetivo")
        self.control_socket = None; self.control_running = True; self.start_control_server()
        self.connect("destroy", self.stop_control_server)
        GLib.timeout_add_seconds(30, self.refresh_usage)
        GLib.timeout_add_seconds(5,self.refresh_sessions_list_ticker)
        self.agent_tokens={}; self.tokens_running=False
        GLib.timeout_add_seconds(1,self.publish_mascot_state)
        GLib.timeout_add_seconds(30,self.refresh_agent_tokens)
        GLib.idle_add(run_once,self.refresh_agent_tokens)
        self.publish_mascot_state()
    def select_page(self,_button,key,title,subtitle):
        if getattr(self,"selecting_page",False):return
        self.selecting_page=True
        try:
            self.page_stack.set_visible_child_name(key); self.view_title.set_text(title); self.view_subtitle.set_text(subtitle)
            panel_page=key.startswith("panel-"); self.topbar.set_no_show_all(panel_page); self.topbar.set_visible(not panel_page)
            for action in (self.new_environment,self.edit_folders):action.set_no_show_all(key!="grade"); action.set_visible(key=="grade")
            for action in (self.pipeline_add,self.pipeline_refresh):action.set_no_show_all(key!="pipeline"); action.set_visible(key=="pipeline")
            for page_key,button,_title,_subtitle in self.nav_buttons:
                expected=page_key==key
                if button.get_active()!=expected:button.set_active(expected)
            if key=="consumo":self.refresh_usage(); self.refresh_agent_tokens()
        finally:self.selecting_page=False
    def attach_panel(self,panel):
        # O rótulo precisa identificar a sessão, não só o Ambiente: com várias sessões concorrentes
        # do mesmo projeto, "Painel · Projeto" repetido em cada botão tornava impossível distinguir
        # qual sessão era qual na barra lateral.
        key="panel-"+panel.panel_id; title=f"{panel.session_name} · {panel.project.name}"
        subtitle=f"{len(panel.entries)} agentes em execução · ciclo {panel.cycle_minutes} min · {panel.directory}"
        self.page_stack.add_named(panel,key); button=Gtk.ToggleButton(label="▥" if self.sidebar_collapsed else title); button.nav_label=title; button.nav_icon="▥"; button.set_tooltip_text(title); button.get_style_context().add_class("sidebar-item"); button.connect("clicked",self.select_page,key,title,subtitle); self.sidebar_nav.pack_start(button,False,False,0); self.nav_buttons.append((key,button,title,subtitle)); self.sidebar_nav.show_all(); panel.show_all(); self.select_page(button,key,title,subtitle)
        self.refresh_sessions_list()
    def detach_panel(self,panel):
        """Remove o botão e a página do painel encerrado; sem isto o botão ficava órfão na barra
        lateral (apontando para um Gtk.Stack já destruído) para sempre, um por sessão fechada."""
        key="panel-"+panel.panel_id; item=next((item for item in self.nav_buttons if item[0]==key),None)
        if not item:return
        self.nav_buttons.remove(item); _key,button,_title,_subtitle=item
        voltar=self.page_stack.get_visible_child_name()==key
        button.destroy()
        if self.page_stack.get_child_by_name(key):self.page_stack.remove(panel)
        if voltar:self.select_page(None,"grade","Configuração","Monte a equipe, escolha contas e defina o objetivo")
        self.refresh_sessions_list()
    def _panel_closed(self,panel):
        if panel in self.panels:self.panels.remove(panel)
        self.detach_panel(panel)
    def toggle_sidebar(self,_button=None):
        self.set_sidebar_collapsed(not self.sidebar_collapsed)
    def set_sidebar_collapsed(self,collapsed,persist=True):
        self.sidebar_collapsed=bool(collapsed); context=self.sidebar.get_style_context(); context.remove_class("sidebar-collapsed")
        if collapsed:context.add_class("sidebar-collapsed")
        self.sidebar.set_size_request(66 if collapsed else 238,-1); self.brand_logo.set_visible(not collapsed); self.brand_logo.set_no_show_all(collapsed); self.brand_text.set_visible(not collapsed); self.brand_text.set_no_show_all(collapsed); self.session_card.set_visible(not collapsed); self.session_card.set_no_show_all(collapsed); self.sidebar_toggle.set_label("›" if collapsed else "‹")
        for _key,button,_title,_subtitle in self.nav_buttons:button.set_label(button.nav_icon if collapsed else button.nav_label)
        self.office_button.set_label(self.office_button.nav_icon if collapsed else self.office_button.nav_label)
        if persist:self.persist_state()
    def update_panel_caption(self,panel,minutes):
        key="panel-"+panel.panel_id; subtitle=f"{len(panel.entries)} agentes em execução · ciclo {minutes} min · {panel.directory}"
        for index,item in enumerate(self.nav_buttons):
            if item[0]==key:
                self.nav_buttons[index]=(item[0],item[1],item[2],subtitle)
                if self.page_stack.get_visible_child_name()==key:self.view_subtitle.set_text(subtitle)
                break
    def show_panel(self,panel):
        key="panel-"+panel.panel_id
        item=next((item for item in self.nav_buttons if item[0]==key),None)
        if item:self.select_page(item[1],item[0],item[2],item[3]); self.present()
    def change_theme(self,_combo=None):
        self.apply_theme(self.theme_combo.get_active_id() or "dracula")
    def change_mascot_skin(self,_combo=None):
        # Este seletor é o padrão para agentes novos. Cada card pode sobrescrevê-lo.
        self.persist_state(); self.publish_mascot_state()
    def refresh_skin_combos(self):
        values=[self.skin_combo]+[spec["skin"] for spec in self.session_specs if "skin" in spec]
        skins=skin_store.catalog()
        for combo in values:
            active=combo.get_active_id() or "classic"; combo.remove_all()
            for skin_id,item in skins.items():combo.append(skin_id,f"{item['name']} · {item['author']}")
            combo.set_active_id(active if active in skins else "classic")
    def manage_skins(self,_button=None):
        dlg=Gtk.Dialog(title="Biblioteca de skins",transient_for=self,modal=True); dlg.set_default_size(560,260)
        dlg.add_buttons("Fechar",Gtk.ResponseType.CLOSE,"Exportar…",3,"Instalar arquivo…",2,"Instalar por URL…",4,"Criar skin…",1)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=18)
        explanation=Gtk.Label(label="As skins incluídas e os pacotes da comunidade usam o mesmo formato JSON. Pacotes instalados ficam disponíveis em todos os agentes.",xalign=0); explanation.set_line_wrap(True)
        choice=create_skin_combo(self.skin_combo.get_active_id() or "classic"); box.pack_start(explanation,False,False,0); box.pack_start(choice,False,False,0)
        folder=Gtk.Label(label=f"Biblioteca local: {skin_store.SKIN_DIR}",xalign=0); folder.set_selectable(True); folder.get_style_context().add_class("section-note"); box.pack_start(folder,False,False,0)
        dlg.get_content_area().add(box); dlg.show_all()
        while True:
            response=dlg.run()
            if response in (Gtk.ResponseType.CLOSE,Gtk.ResponseType.DELETE_EVENT):break
            try:
                if response==1:
                    created=self.create_skin_dialog(dlg)
                    if created:choice.destroy(); choice=create_skin_combo(created["id"]); box.pack_start(choice,False,False,0); box.reorder_child(choice,1); box.show_all(); self.refresh_skin_combos()
                elif response==2:
                    picker=Gtk.FileChooserDialog(title="Instalar pacote de skin",transient_for=dlg,action=Gtk.FileChooserAction.OPEN); picker.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Instalar",Gtk.ResponseType.OK)
                    file_filter=Gtk.FileFilter(); file_filter.set_name("Pacote de skin JSON"); file_filter.add_pattern("*.json"); picker.add_filter(file_filter)
                    if picker.run()==Gtk.ResponseType.OK:skin_store.install(picker.get_filename()); self.refresh_skin_combos()
                    picker.destroy()
                elif response==3 and choice.get_active_id():
                    picker=Gtk.FileChooserDialog(title="Exportar skin",transient_for=dlg,action=Gtk.FileChooserAction.SAVE); picker.set_current_name(choice.get_active_id()+".json"); picker.set_do_overwrite_confirmation(True); picker.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Exportar",Gtk.ResponseType.OK)
                    if picker.run()==Gtk.ResponseType.OK:skin_store.export(choice.get_active_id(),picker.get_filename())
                    picker.destroy()
                elif response==4:
                    ask=Gtk.Dialog(title="Instalar skin da comunidade",transient_for=dlg,modal=True); ask.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Instalar",Gtk.ResponseType.OK)
                    url=Gtk.Entry(); url.set_placeholder_text("https://…/minha-skin.json"); url.set_width_chars(58)
                    note=Gtk.Label(label="Somente o manifesto visual JSON é baixado; skins não executam código.",xalign=0); note.set_line_wrap(True)
                    content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9,margin=14); content.pack_start(url,False,False,0); content.pack_start(note,False,False,0); ask.get_content_area().add(content); ask.show_all()
                    if ask.run()==Gtk.ResponseType.OK and url.get_text().strip():skin_store.install_url(url.get_text().strip()); self.refresh_skin_combos()
                    ask.destroy()
            except (OSError,ValueError,json.JSONDecodeError) as error:self.message(f"Não foi possível processar a skin: {error}")
        dlg.destroy(); self.persist_state()
    def create_skin_dialog(self,parent):
        dlg=Gtk.Dialog(title="Criar skin própria",transient_for=parent,modal=True); dlg.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Criar",Gtk.ResponseType.OK)
        grid=Gtk.Grid(column_spacing=10,row_spacing=10,margin=14); name=Gtk.Entry(); author=Gtk.Entry(text=os.environ.get("USER","Você")); personality=Gtk.ComboBoxText()
        for key,label in (("friendly","Amigável"),("evil","Malvado"),("ghost","Fantasma"),("toxic","Tóxico")):personality.append(key,label)
        personality.set_active_id("friendly"); primary=Gtk.ColorButton(); primary.set_rgba(Gdk.RGBA(0.31,0.98,0.48,1)); background=Gtk.ColorButton(); background.set_rgba(Gdk.RGBA(0.02,0.04,0.04,1))
        for row,(label,widget) in enumerate((("Nome",name),("Autor",author),("Personalidade",personality),("Cor principal",primary),("Fundo",background))):grid.attach(Gtk.Label(label=label,xalign=0),0,row,1,1); grid.attach(widget,1,row,1,1)
        dlg.get_content_area().add(grid); dlg.show_all(); result=None
        if dlg.run()==Gtk.ResponseType.OK and name.get_text().strip():
            def color(button):
                rgba=button.get_rgba(); return "#%02x%02x%02x"%(round(rgba.red*255),round(rgba.green*255),round(rgba.blue*255))
            result=skin_store.save({"id":name.get_text(),"name":name.get_text(),"author":author.get_text(),"personality":personality.get_active_id(),"primary":color(primary),"background":color(background)})
        dlg.destroy(); return result
    def refresh_persona_combos(self):
        personas=persona_store.catalog()
        for combo in [spec["persona"] for spec in self.session_specs if "persona" in spec]:
            active=combo.get_active_id() or "none"; combo.remove_all()
            for persona_id,item in personas.items():combo.append(persona_id,f"{item['name']} · {item['author']}")
            combo.set_active_id(active if active in personas else "none")
    def manage_personas(self,_button=None):
        dlg=Gtk.Dialog(title="Biblioteca de personas",transient_for=self,modal=True); dlg.set_default_size(680,360)
        dlg.add_buttons("Fechar",Gtk.ResponseType.CLOSE,"Exportar…",3,"Instalar arquivo…",2,"Instalar por URL…",4,"Criar persona…",1)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=18); choice=create_persona_combo("tech-lead")
        preview=Gtk.Label(xalign=0); preview.set_line_wrap(True); preview.set_selectable(True)
        def update_preview(combo):
            p=persona_store.get(combo.get_active_id()); preview.set_text(f"ROLE\n{p['role'] or '—'}\n\nGOAL\n{p['goal'] or '—'}\n\nCONSTRAINTS\n"+("\n".join("• "+x for x in p['constraints']) or "—"))
        choice.connect("changed",update_preview); update_preview(choice)
        scroll=Gtk.ScrolledWindow(); scroll.set_min_content_height(190); scroll.add(preview)
        note=Gtk.Label(label="Pacotes são manifestos JSON de texto. Links HTTPS podem apontar para GitHub Raw ou outro catálogo comunitário.",xalign=0); note.set_line_wrap(True)
        box.pack_start(choice,False,False,0); box.pack_start(scroll,True,True,0); box.pack_start(note,False,False,0); dlg.get_content_area().add(box); dlg.show_all()
        while True:
            response=dlg.run()
            if response in (Gtk.ResponseType.CLOSE,Gtk.ResponseType.DELETE_EVENT):break
            try:
                if response==1:
                    created=self.create_persona_dialog(dlg)
                    if created:self.refresh_persona_combos(); choice.destroy(); choice=create_persona_combo(created["id"]); choice.connect("changed",update_preview); box.pack_start(choice,False,False,0); box.reorder_child(choice,0); update_preview(choice); box.show_all()
                elif response==2:
                    picker=Gtk.FileChooserDialog(title="Instalar persona",transient_for=dlg,action=Gtk.FileChooserAction.OPEN); picker.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Instalar",Gtk.ResponseType.OK); filt=Gtk.FileFilter(); filt.set_name("Persona JSON"); filt.add_pattern("*.json"); picker.add_filter(filt)
                    if picker.run()==Gtk.ResponseType.OK:persona_store.install(picker.get_filename()); self.refresh_persona_combos()
                    picker.destroy()
                elif response==3 and choice.get_active_id():
                    picker=Gtk.FileChooserDialog(title="Exportar persona",transient_for=dlg,action=Gtk.FileChooserAction.SAVE); picker.set_current_name(choice.get_active_id()+".json"); picker.set_do_overwrite_confirmation(True); picker.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Exportar",Gtk.ResponseType.OK)
                    if picker.run()==Gtk.ResponseType.OK:persona_store.export(choice.get_active_id(),picker.get_filename())
                    picker.destroy()
                elif response==4:
                    ask=Gtk.Dialog(title="Instalar persona da comunidade",transient_for=dlg,modal=True); ask.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Instalar",Gtk.ResponseType.OK); url=Gtk.Entry(); url.set_placeholder_text("https://raw.githubusercontent.com/…/persona.json"); url.set_width_chars(64); content=Gtk.Box(margin=14); content.pack_start(url,True,True,0); ask.get_content_area().add(content); ask.show_all()
                    if ask.run()==Gtk.ResponseType.OK and url.get_text().strip():persona_store.install_url(url.get_text().strip()); self.refresh_persona_combos()
                    ask.destroy()
            except (OSError,ValueError,json.JSONDecodeError) as error:self.message(f"Não foi possível processar a persona: {error}")
        dlg.destroy(); self.persist_state()
    def create_persona_dialog(self,parent):
        dlg=Gtk.Dialog(title="Criar persona própria",transient_for=parent,modal=True); dlg.set_default_size(760,680); dlg.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Criar",Gtk.ResponseType.OK)
        grid=Gtk.Grid(column_spacing=10,row_spacing=9,margin=14); name=Gtk.Entry(); author=Gtk.Entry(text=os.environ.get("USER","Você")); role=Gtk.Entry()
        def text_area(placeholder):
            view=Gtk.TextView(); view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); view.set_size_request(540,90); view.set_tooltip_text(placeholder); scroll=Gtk.ScrolledWindow(); scroll.set_min_content_height(90); scroll.add(view); return view,scroll
        goal,goal_box=text_area("Objetivo da persona"); backstory,backstory_box=text_area("Experiência e postura"); constraints,constraints_box=text_area("Uma restrição por linha"); references,references_box=text_area("Um link ou referência por linha")
        widgets=(("Nome",name),("Autor",author),("Role",role),("Goal",goal_box),("Backstory",backstory_box),("Constraints",constraints_box),("Links / referências",references_box))
        for row_index,(label,widget) in enumerate(widgets):grid.attach(Gtk.Label(label=label,xalign=0),0,row_index,1,1); grid.attach(widget,1,row_index,1,1)
        dlg.get_content_area().add(grid); dlg.show_all(); result=None
        def text(view):
            buf=view.get_buffer(); return buf.get_text(buf.get_start_iter(),buf.get_end_iter(),True).strip()
        if dlg.run()==Gtk.ResponseType.OK and name.get_text().strip():
            result=persona_store.save({"id":name.get_text(),"name":name.get_text(),"author":author.get_text(),"role":role.get_text(),"goal":text(goal),"backstory":text(backstory),"constraints":text(constraints).splitlines(),"references":text(references).splitlines()})
        dlg.destroy(); return result
    def apply_theme(self,theme,persist=True):
        theme=theme if theme in ("dracula","abyss","inferno") else "dracula"
        context=self.get_style_context()
        for name in ("theme-dracula","theme-abyss","theme-inferno"):context.remove_class(name)
        context.add_class("theme-"+theme)
        self.brand_logo.set_text({"dracula":"C","abyss":"◈","inferno":"☠"}[theme])
        self.theme_totem.set_text({"dracula":"✦  DRACULA","abyss":"◉  ABYSS","inferno":"☠  INFERNO  🕷"}[theme])
        for panel in self.panels:
            panel.apply_theme(theme)
        if persist:self.persist_state()
    def open_floating_mascots(self,_button=None):
        try:subprocess.Popen([sys.executable,str(FLOATING_MASCOTS)],cwd=str(Path.home()),start_new_session=True)
        except OSError as error:self.message(f"Não foi possível abrir os mascotes: {error}")
    def open_2d_office(self,_button=None):
        if not OFFICE_2D.is_file():
            return self.message("O Escritório 2D não está disponível nesta instalação. Atualize a Central de Agentes e tente novamente.")
        try:subprocess.Popen([sys.executable,str(OFFICE_2D)],cwd=str(Path.home()),start_new_session=True)
        except OSError as error:self.message(f"Não foi possível abrir o Escritório 2D: {error}")
    def refresh_agent_tokens(self):
        """Le o consumo de cada agente numa thread: o parse dos jsonl (medido em ~200 ms com
        historico grande) travava a janela se rodasse no laço principal."""
        if self.tokens_running: return self.control_running
        alvos=[{"id":entry["id"],"agent":entry["profile"].agent,"config":str(account_dir(entry["profile"])),
                "cwd":(entry.get("folders") or [str(panel.directory)])[0],"account":entry["profile"].name,
                "model":entry.get("model") or entry["profile"].default_model or "automático",
                "name":entry.get("name") or entry["profile"].name,"role":entry.get("role") or "Agente geral",
                "project_id":panel.project.id,"project_name":panel.project.name,"project_folders":list(panel.project.folders)}
               for panel in list(self.panels) for entry in panel.entries]
        if not alvos:
            self.agent_tokens={}; return self.control_running
        self.tokens_running=True
        def trabalhar():
            resultado={}; indices={}
            for target in alvos:
                agent_id,agent,config,cwd=target["id"],target["agent"],target["config"],target["cwd"]
                try:
                    if agent=="claude": resultado[agent_id]=claude_agent_usage(config,cwd)
                    elif agent=="codex":
                        if config not in indices: indices[config]=codex_index(config)
                        resultado[agent_id]=indices[config].get(str(Path(cwd)),(0,"nenhuma sessão local ainda"))
                    else: resultado[agent_id]=(0,"este agente não grava consumo local")
                except (OSError,ValueError) as erro: resultado[agent_id]=(0,f"falha ao ler: {erro}")
            try:record_workspace_usage(alvos,resultado)
            except OSError as erro:print(f"Falha ao salvar histórico de tokens: {erro}",file=sys.stderr)
            def aplicar():
                self.agent_tokens=resultado; self.tokens_running=False; self.refresh_workspace_usage_view(); return False
            GLib.idle_add(aplicar)
        threading.Thread(target=trabalhar,daemon=True).start()
        return self.control_running
    def publish_mascot_state(self):
        agents=[]; panels=[]; live_events=[]
        for panel in list(self.panels):
            vivos=[e for e in panel.entries if e.get("status")!="encerrado"]
            panels.append({"id":panel.panel_id,"project":panel.project.name,"project_id":panel.project.id,"folders":list(panel.project.folders),"directory":str(panel.directory),
                           "title":panel.get_title(),"total":len(panel.entries),"alive":len(vivos),
                           "cycle_left":max(0,int(panel.cycle_deadline-time.monotonic())),
                           "tokens":sum(self.agent_tokens.get(e["id"],(0,""))[0] for e in panel.entries)})
            for entry in panel.entries:
                controller=entry.get("mascote")
                state=getattr(controller,"estado","offline") if entry.get("status")!="encerrado" else "offline"
                detail=getattr(getattr(controller,"widget",None),"detalhe","")
                excerpt=panel.capture_live_output(entry,controller) if controller and entry.get("status")!="encerrado" else ""
                if excerpt:panel.record_live_event("output",entry,None,excerpt)
                tokens,tokens_note=self.agent_tokens.get(entry["id"],(0,"lendo consumo…"))
                principal=next((o for o in panel.entries if o["id"]==entry.get("parent")),None)
                agents.append({"id":entry["id"],"panel":panel.panel_id,"project":panel.project.name,
                               "panel_title":panel.get_title(),
                               "name":entry.get("name") or entry["profile"].name,
                               "role":entry.get("role") or "Agente geral","agent":entry["profile"].agent,
                               "account":entry["profile"].name,"model":entry.get("model") or "",
                               "status":entry.get("status","ativo"),"state":state,"detail":detail,
                               "cwd":(entry.get("folders") or [str(panel.directory)])[0],
                               "branch":", ".join(w["branch"] for w in entry.get("worktrees") or []),
                               "tokens":tokens,"tokens_note":tokens_note,"started":entry.get("started",0),
                               "parent":entry.get("parent"),"parent_name":principal["name"] if principal else "",
                               "auto_mode":bool(entry.get("auto_mode")),"browser":bool(entry.get("browser_access")),"skin_id":entry.get("skin_id","classic"),"persona_id":entry.get("persona_id","none")})
            live_events.extend(panel.live_events[-30:])
        payload={"version":2,"heartbeat":time.time(),"running":True,"socket":str(SOCKET_PATH),"theme":self.theme_combo.get_active_id() or "dracula","mascot_skin":self.skin_combo.get_active_id() or "classic",
                 "panels":panels,"agents":agents,"events":sorted(live_events,key=lambda event:event.get("ts",0))[-90:]}
        if hasattr(self,"sidebar_status"):
            alive=sum(1 for agent in agents if agent.get("status") not in ("encerrado","encerrando")); self.sidebar_status.set_text(f"●  {alive} terminal{'ais' if alive!=1 else ''} ativo{'s' if alive!=1 else ''}")
            project=self.current_project() if hasattr(self,"project_combo") else None; self.sidebar_path.set_text((project.name+" · "+str(Path(project.folders[0]))) if project else "Nenhum Ambiente")
        try:
            MASCOT_STATE_FILE.parent.mkdir(parents=True,exist_ok=True)
            temporary=MASCOT_STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
            os.replace(temporary,MASCOT_STATE_FILE)
        except OSError:pass
        return self.control_running
    def socket_ocupado(self):
        """Diz se ja existe uma Central escutando no socket de controle."""
        sonda=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); sonda.settimeout(1)
        try:
            sonda.connect(str(SOCKET_PATH)); return True
        except OSError: return False
        finally: sonda.close()
    def start_control_server(self):
        # O unlink incondicional daqui deixava a segunda Central roubar o socket da primeira:
        # os agentes da grade antiga passavam a falar com a janela nova (spawn/send/report iam
        # para o painel errado) e, ao fechar qualquer uma das duas, o socket sumia para todos.
        # Agora so o socket orfao — sem ninguem escutando — e removido.
        self.socket_proprio=False
        if SOCKET_PATH.exists():
            if self.socket_ocupado():
                aviso=("Outra Central de Agentes ja esta aberta e responde pelo socket de controle.\n"
                       "Esta janela abre normalmente, mas spawn/send/report dos agentes daqui iriam "
                       "para a grade da outra janela.\nFeche a outra Central e reabra esta.")
                print(aviso,file=sys.stderr); GLib.idle_add(self.message,aviso); return
            try: SOCKET_PATH.unlink(missing_ok=True)
            except OSError: pass
        self.control_socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.control_socket.bind(str(SOCKET_PATH)); os.chmod(SOCKET_PATH,0o600); self.control_socket.listen(8)
        self.socket_proprio=True
        self.control_socket.settimeout(1); threading.Thread(target=self.control_loop,daemon=True).start()
    def control_loop(self):
        while self.control_running:
            try: connection,_=self.control_socket.accept()
            except socket.timeout: continue
            except OSError: break
            # uma thread por conexao: um pedido lento (ou parado ate o timeout) nao bloqueia mais
            # o accept(), entao os pedidos dos outros agentes nao enfileiram atras dele
            threading.Thread(target=self.serve_connection,args=(connection,),daemon=True).start()
    def serve_connection(self,connection):
        with connection:
            try:
                connection.settimeout(10)  # cliente pendurado nao segura a thread para sempre
                request=json.loads(recv_all(connection).decode()); done=threading.Event(); holder={}
                GLib.idle_add(self.handle_control_request,request,holder,done); done.wait(15)
                response=holder.get("response",{"ok":False,"error":"Tempo esgotado"})
            except Exception as error: response={"ok":False,"error":str(error)}
            try: connection.sendall((json.dumps(response,ensure_ascii=False)+"\n").encode())
            except OSError: pass
    def resolve_panel(self,request):
        """Acha o painel dono do pedido. O fallback antigo (panels[-1]) mandava a mensagem de um
        agente para a ultima grade aberta sempre que o painel de origem tinha sido fechado ou
        quando o CENTRAL_AGENT_PANEL vinha vazio — o agente falava com estranhos de outro painel."""
        panel=next((p for p in self.panels if p.panel_id==request.get("panel")),None)
        if panel is not None: return panel,None
        parent=request.get("parent")
        if parent:   # painel nao bateu: o id da sessao que pediu diz em qual grade ela vive
            panel=next((p for p in self.panels for e in p.entries if e["id"]==parent),None)
            if panel is not None: return panel,None
        if not self.panels: return None,"Nenhum painel aberto"
        if len(self.panels)==1: return self.panels[0],None
        return None,("Painel de origem nao esta mais aberto; ha varias grades abertas e a Central "
                     "nao tem como adivinhar o destino. Reabra a grade deste agente.")
    def handle_control_request(self,request,holder,done):
        # Sem o try/finally, qualquer excecao aqui deixava done.set() sem ser chamado: o cliente
        # esperava os 15 s inteiros e recebia "Tempo esgotado" (erro enganoso), e o control_loop
        # ficava preso ate la — congelando send/report/list/spawn de todos os agentes juntos.
        response={"ok":False,"error":"Falha interna da Central"}; deferred=False
        def complete(value):holder["response"]=value; done.set()
        try:
            panel,erro=self.resolve_panel(request)
            if panel is None: response={"ok":False,"error":erro}
            elif request.get("action")=="browser":
                panel.browser_request(request,complete); deferred=True
            elif request.get("action")=="project_details":
                deferred=True
                def read_project():
                    try:result=panel.project_details()
                    except Exception as error:
                        traceback.print_exc(); result={"ok":False,"error":f"Não foi possível montar a visão do projeto: {error}"}
                    GLib.idle_add(run_once,complete,result)
                threading.Thread(target=read_project,daemon=True).start()
            elif request.get("action")=="task": response=self.kanban_request(panel,request)
            elif request.get("action")=="spawn": response=panel.spawn_request(request,self.profiles)
            elif request.get("action")=="report": response=panel.report_request(request)
            elif request.get("action")=="list": response=panel.list_request(request)
            elif request.get("action")=="focus": response=panel.focus_request(request)
            elif request.get("action")=="close": response=panel.close_request(request)
            elif request.get("action") in ("send","broadcast"): response=panel.send_request(request)
            else: response={"ok":False,"error":"Ação desconhecida"}
        except Exception as error:
            traceback.print_exc()
            response={"ok":False,"error":f"Falha interna da Central: {error}"}
        finally:
            if not deferred:holder["response"]=response; done.set()
        return False
    def stop_control_server(self,*_args):
        self.escrever_estado()   # o ultimo texto digitado nao pode morrer no debounce
        for panel in list(self.panels):
            try:panel.panel_destroyed(None)
            except (OSError,ValueError):pass
        self.control_running=False
        if self.control_socket:
            try:self.control_socket.close()
            except OSError:pass
        if getattr(self,"socket_proprio",False):   # nunca apagar o socket de outra Central viva
            try:SOCKET_PATH.unlink(missing_ok=True)
            except OSError:pass
    def sessions_page(self):
        viewport=Gtk.ScrolledWindow(); viewport.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); viewport.get_style_context().add_class("configuration-viewport")
        page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=18); page.get_style_context().add_class("page-surface"); viewport.add(page); row=Gtk.Box(spacing=8); row.get_style_context().add_class("section-toolbar")
        self.project_combo=Gtk.ComboBoxText(); self.reload_projects()
        self.project_combo.connect("changed",self.project_changed)
        row.pack_start(Gtk.Label(label="Workspace"),False,False,0); row.pack_start(self.project_combo,True,True,0); page.pack_start(row,False,False,0)
        body=Gtk.Box(spacing=18); left=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12); right=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=16); right.set_size_request(360,-1); right.get_style_context().add_class("config-aside"); body.pack_start(left,True,True,0); body.pack_start(right,False,False,0); page.pack_start(body,True,True,0)
        orchestrator=Gtk.Frame(label="ORQUESTRAÇÃO E ORÇAMENTO"); orchestrator.get_style_context().add_class("config-frame"); orchestrator_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9,margin=12)
        config=Gtk.Box(spacing=8); template=Gtk.Button(label="Aplicar equipe de software"); template.connect("clicked",self.apply_team_template)
        self.policy_combo=Gtk.ComboBoxText()
        for key,(label,_description) in ORCHESTRATION_POLICIES.items():self.policy_combo.append(key,label)
        self.policy_combo.set_active_id(self.saved_orchestration.get("policy","balanced"))
        self.cycle_combo=Gtk.ComboBoxText()
        for minutes in (30,45,60,90):self.cycle_combo.append(str(minutes),f"Ciclo de {minutes} min")
        self.cycle_combo.set_active_id(str(self.saved_orchestration.get("cycle_minutes",45)))
        self.compact_toggle=Gtk.CheckButton(label="Comunicação compacta"); self.compact_toggle.set_active(self.saved_orchestration.get("compact",True))
        config.pack_start(template,False,False,0); config.pack_start(self.policy_combo,False,False,0); config.pack_start(self.cycle_combo,False,False,0); config.pack_start(self.compact_toggle,False,False,0)
        self.objective_entry=Gtk.Entry(text=self.saved_orchestration.get("objective","")); self.objective_entry.set_placeholder_text("Objetivo inicial da equipe (pode deixar vazio e informar no terminal do Master)")
        orchestrator_box.pack_start(config,False,False,0); orchestrator_box.pack_start(self.objective_entry,False,False,0); orchestrator.add(orchestrator_box); left.pack_start(orchestrator,False,False,0)
        for widget,signal in ((self.policy_combo,"changed"),(self.cycle_combo,"changed"),(self.compact_toggle,"toggled"),(self.objective_entry,"changed")):widget.connect(signal,lambda *_:self.persist_state())
        self.cycle_combo.connect("changed",lambda *_:self.refresh_grid_summary())
        bar=Gtk.Box(spacing=8); bar.get_style_context().add_class("section-toolbar")
        for agent,label in (("claude","+ Claude"),("codex","+ Codex"),("gemini","+ Gemini")):
            button=Gtk.Button(label=label); button.connect("clicked",lambda _b,a=agent:self.add_session(a)); bar.pack_start(button,False,False,0)
        personas_button=Gtk.Button(label="Personas…"); personas_button.set_tooltip_text("Criar ou instalar System Prompts da comunidade"); personas_button.connect("clicked",self.manage_personas); bar.pack_start(personas_button,False,False,0)
        skins_button=Gtk.Button(label="Visuais…"); skins_button.set_tooltip_text("Aparência dos mascotes"); skins_button.connect("clicked",self.manage_skins); bar.pack_start(skins_button,False,False,0)
        self.terminal_count_label=Gtk.Label(xalign=0); self.terminal_count_label.get_style_context().add_class("section-note"); bar.pack_start(self.terminal_count_label,True,True,8); left.pack_start(bar,False,False,0)
        self.session_list=Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE); self.session_list.set_activate_on_single_click(True); self.session_list.set_homogeneous(True); self.session_list.set_row_spacing(10); self.session_list.set_column_spacing(10); self.session_list.set_min_children_per_line(1); self.session_list.set_max_children_per_line(4); self.session_list.get_style_context().add_class("agent-card-grid")
        self.session_list.connect("child-activated",lambda _flow,child:self.edit_session_dialog(child._central_spec) if hasattr(child,"_central_spec") else None)
        # A grade precisa declarar sua altura natural. Um ScrolledWindow aninhado era comprimido
        # até quase zero quando a lista de sessões também estava visível.
        left.pack_start(self.session_list,False,False,0)
        launch_row=Gtk.Box(spacing=8); self.session_name_entry=Gtk.Entry(); self.session_name_entry.set_placeholder_text("Nome desta sessão (ex.: Sessão 2 · tarde)"); self.session_name_entry.set_hexpand(True)
        launch_row.pack_start(self.session_name_entry,True,True,0)
        launch=Gtk.Button(label="＋ Abrir nova sessão"); launch.set_tooltip_text("Abre um novo painel dividido; sessões já abertas continuam rodando"); launch.get_style_context().add_class("suggested-action"); launch.connect("clicked",self.launch); launch_row.pack_start(launch,False,False,0)
        left.pack_start(launch_row,False,False,0)
        sessions_frame=Gtk.Frame(label="SESSÕES DESTE AMBIENTE"); sessions_frame.get_style_context().add_class("config-frame")
        sessions_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,margin=12)
        sessions_note=Gtk.Label(xalign=0,label="Cada sessão preserva seus próprios agentes, worktrees e histórico. Abra quantas quiser.")
        sessions_note.set_line_wrap(True); sessions_note.get_style_context().add_class("section-note"); sessions_box.pack_start(sessions_note,False,False,0)
        self.sessions_list_box=Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE); self.sessions_list_box.get_style_context().add_class("agents-scroll")
        sessions_scroll=Gtk.ScrolledWindow(); sessions_scroll.set_min_content_height(220); sessions_scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); sessions_scroll.add(self.sessions_list_box)
        sessions_box.pack_start(sessions_scroll,True,True,0); sessions_frame.add(sessions_box); left.pack_start(sessions_frame,False,False,0)
        summary=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12); summary.get_style_context().add_class("summary-card"); heading=Gtk.Label(label="RESUMO DA GRADE",xalign=0); heading.get_style_context().add_class("summary-heading"); summary.pack_start(heading,False,False,0)
        metrics=Gtk.Grid(column_spacing=10,row_spacing=10); metrics.set_column_homogeneous(True); metrics.set_hexpand(True); self.summary_active=Gtk.Label(); self.summary_paused=Gtk.Label(); self.summary_cycle=Gtk.Label(); self.summary_accounts=Gtk.Label()
        def metric(widget,caption,style):
            box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); box.set_hexpand(True); box.get_style_context().add_class("summary-metric"); widget.set_xalign(0); widget.get_style_context().add_class(style); label=Gtk.Label(label=caption,xalign=0); label.set_line_wrap(True); label.get_style_context().add_class("summary-caption"); box.pack_start(widget,False,False,0); box.pack_start(label,False,False,0); return box
        metrics.attach(metric(self.summary_active,"terminais ativos","metric-green"),0,0,1,1); metrics.attach(metric(self.summary_paused,"em pausa","metric-muted"),1,0,1,1); metrics.attach(metric(self.summary_cycle,"ciclo","metric-cyan"),0,1,1,1); metrics.attach(metric(self.summary_accounts,"contas em uso","metric-purple"),1,1,1,1); summary.pack_start(metrics,False,False,0)
        self.summary_profiles=Gtk.Label(xalign=0); self.summary_profiles.set_line_wrap(True); self.summary_profiles.get_style_context().add_class("summary-profiles"); summary.pack_start(self.summary_profiles,False,False,0); right.pack_start(summary,False,False,0)
        verify=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=11); verify.get_style_context().add_class("summary-card"); verify_title=Gtk.Label(label="VERIFICAÇÃO",xalign=0); verify_title.get_style_context().add_class("summary-heading"); verify.pack_start(verify_title,False,False,0)
        def verification_row():
            row_box=Gtk.Box(spacing=8); icon=Gtk.Label(xalign=.5); icon.set_size_request(18,18); icon.get_style_context().add_class("verification-icon"); text=Gtk.Label(xalign=0); text.set_line_wrap(True); text.get_style_context().add_class("verification-text"); row_box.pack_start(icon,False,False,0); row_box.pack_start(text,True,True,0); verify.pack_start(row_box,False,False,0); return icon,text
        self.verify_accounts_icon,self.verify_accounts_text=verification_row(); self.verify_duplicate_icon,self.verify_duplicate_text=verification_row(); right.pack_start(verify,False,False,0)
        if self.saved_grid:
            for saved in self.saved_grid:self.add_session(saved.get("agent","claude"),saved)
        else:
            for agent in ("claude","codex"):self.add_session(agent)
        self.refresh_sessions_list(); self.refresh_grid_summary()
        return viewport
    def refresh_grid_summary(self):
        if not hasattr(self,"summary_active"):return
        active=[s for s in self.session_specs if s["enabled"].get_active()]; paused=len(self.session_specs)-len(active); accounts=[]
        for spec in active:
            profile_id=spec["account"].get_active_id()
            if profile_id is not None and int(profile_id)<len(self.profiles):accounts.append(self.profiles[int(profile_id)].name)
        self.summary_active.set_text(str(len(active))); self.summary_paused.set_text(str(paused)); self.summary_cycle.set_text(f"{self.cycle_combo.get_active_id() or '45'} min"); self.summary_accounts.set_text(str(len(set(accounts))))
        self.terminal_count_label.set_text(f"TERMINAIS   {len(self.session_specs)} na grade · escolha uma conta para cada terminal")
        self.summary_profiles.set_text("\n".join(f"●  {name}" for name in dict.fromkeys(accounts)) or "Nenhuma conta ativa")
        missing=sum(1 for s in active if s["account"].get_active_id() is None); duplicate=len(accounts)!=len(set(accounts))
        for icon,warning in ((self.verify_accounts_icon,bool(missing)),(self.verify_duplicate_icon,duplicate)):
            icon.set_text("!" if warning else "✓"); context=icon.get_style_context(); context.remove_class("verification-warning");
            if warning:context.add_class("verification-warning")
        self.verify_accounts_text.set_text(f"{missing} terminal(is) sem conta atribuída." if missing else "Todos os terminais têm conta atribuída.")
        self.verify_duplicate_text.set_text("Existem contas repetidas na grade ativa." if duplicate else "Nenhuma conta duplicada entre terminais ativos.")
    def project_changed(self,_combo=None):
        self.persist_state()
        self.refresh_grid_summary()
        if hasattr(self,"kanban_board"):self.refresh_kanban()
        self.refresh_sessions_list()
    def refresh_sessions_list_ticker(self):
        if self.page_stack.get_visible_child_name()=="grade":self.refresh_sessions_list()
        return True
    def refresh_sessions_list(self):
        """Lista as sessões do Ambiente selecionado: as que estão rodando agora (self.panels) e as
        salvas em disco que não estão abertas nesta instância. Sem isto o usuário não tinha como ver,
        distinguir ou reabrir sessões concorrentes do mesmo Ambiente."""
        if not hasattr(self,"sessions_list_box"):return
        for child in list(self.sessions_list_box.get_children()):self.sessions_list_box.remove(child)
        project=self.current_project()
        if not project:
            empty=Gtk.Label(label="Selecione um Ambiente.",margin=10); self.sessions_list_box.add(empty); self.sessions_list_box.show_all(); return
        live=[p for p in self.panels if p.project.id==project.id]; live_ids={p.panel_id for p in live}
        saved=[item for item in list_resumes(project.id) if item.get("session_id") not in live_ids]
        if not live and not saved:
            empty=Gtk.Label(label="Nenhuma sessão aberta ou salva ainda. Abra uma sessão nova acima.",margin=10); empty.set_line_wrap(True); self.sessions_list_box.add(empty)
        for panel in live:
            row=Gtk.ListBoxRow(); card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9,margin=10); card.get_style_context().add_class("environment-session-card")
            ativos=sum(1 for e in panel.entries if e.get("status")not in("encerrado",)); top=Gtk.Box(spacing=8)
            title=Gtk.Label(label=panel.session_name,xalign=0); title.set_ellipsize(Pango.EllipsizeMode.END); title.get_style_context().add_class("environment-session-title")
            state=Gtk.Label(label="● EM EXECUÇÃO"); state.get_style_context().add_class("environment-session-live"); top.pack_start(title,True,True,0); top.pack_end(state,False,False,0); card.pack_start(top,False,False,0)
            info=Gtk.Label(label=f"{ativos} de {len(panel.entries)} agentes ativos   •   ciclo de {panel.cycle_minutes} min   •   sessão independente",xalign=0); info.set_line_wrap(True); info.get_style_context().add_class("section-note"); card.pack_start(info,False,False,0)
            actions=Gtk.Box(spacing=7); open_button=Gtk.Button(label="Abrir painel"); open_button.get_style_context().add_class("suggested-action"); open_button.connect("clicked",lambda _b,p=panel:self.show_panel(p)); actions.pack_start(open_button,False,False,0)
            close_button=Gtk.Button(label="Encerrar e salvar"); close_button.get_style_context().add_class("danger-action"); close_button.connect("clicked",lambda _b,p=panel:self.close_session(p)); actions.pack_start(close_button,False,False,0)
            card.pack_start(actions,False,False,0); row.add(card); self.sessions_list_box.add(row)
        for saved_session in saved:
            row=Gtk.ListBoxRow(); card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9,margin=10); card.get_style_context().add_class("environment-session-card"); card.get_style_context().add_class("agent-disabled")
            when=time.strftime("%d/%m %H:%M",time.localtime(saved_session.get("saved_at",0)))
            top=Gtk.Box(spacing=8); title=Gtk.Label(label=saved_session.get('session_name','Sessão'),xalign=0); title.set_ellipsize(Pango.EllipsizeMode.END); title.get_style_context().add_class("environment-session-title"); state=Gtk.Label(label="○ CHECKPOINT"); state.get_style_context().add_class("environment-session-saved"); top.pack_start(title,True,True,0); top.pack_end(state,False,False,0); card.pack_start(top,False,False,0)
            info=Gtk.Label(label=f"Salva em {when}   •   {len(saved_session.get('agents',[]))} agentes   •   {saved_session.get('open_tasks',0)} demandas abertas",xalign=0); info.set_line_wrap(True); info.get_style_context().add_class("section-note"); card.pack_start(info,False,False,0)
            actions=Gtk.Box(spacing=6); resume_button=Gtk.Button(label="Retomar em nova sessão"); resume_button.get_style_context().add_class("suggested-action"); resume_button.connect("clicked",lambda _b,s=saved_session:self.resume_session(s)); actions.pack_start(resume_button,False,False,0)
            delete_button=Gtk.Button(label="Excluir"); delete_button.get_style_context().add_class("danger-action"); delete_button.connect("clicked",lambda _b,s=saved_session:self.discard_saved_session(s)); actions.pack_start(delete_button,False,False,0)
            card.pack_start(actions,False,False,0); row.add(card); self.sessions_list_box.add(row)
        self.sessions_list_box.show_all()
    def close_session(self,panel):
        dlg=Gtk.MessageDialog(transient_for=self,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.YES_NO,text=f"Encerrar {panel.session_name}?")
        dlg.format_secondary_text("Um checkpoint é salvo automaticamente; você pode retomar esta sessão depois pela lista.")
        confirmed=dlg.run()==Gtk.ResponseType.YES; dlg.destroy()
        if confirmed:panel.destroy()
    def resume_session(self,saved_session):
        project=self.current_project()
        if not project:return
        orchestration=saved_session.get("orchestration") or self.orchestration_state()
        panel=TerminalPanel([],project,orchestration,self.profiles,saved_session,embedded_host=self)
        self.panels.append(panel); panel.connect("destroy",self._panel_closed)
    def discard_saved_session(self,saved_session):
        project=self.current_project()
        if not project:return
        dlg=Gtk.MessageDialog(transient_for=self,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.YES_NO,text=f"Excluir o checkpoint de {saved_session.get('session_name','Sessão')}?")
        dlg.format_secondary_text("Esta ação não pode ser desfeita.")
        confirmed=dlg.run()==Gtk.ResponseType.YES; dlg.destroy()
        if confirmed:delete_resume_session(project.id,saved_session.get("session_id")); self.refresh_sessions_list()
    def default_pipeline(self,project_id):
        area=self.kanban.setdefault("projects",{}).setdefault(project_id,{"active_pipeline":"default","pipelines":{}})
        return area.setdefault("pipelines",{}).setdefault("default",{"id":"default","name":"Fluxo padrão",
            "stages":[{"id":key,"name":label} for key,label in KANBAN_STAGES],"tasks":[]})
    def save_kanban(self):save_kanban(self.kanban)
    def kanban_page(self):
        page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14,margin=18); page.get_style_context().add_class("page-surface")
        filters=Gtk.Box(spacing=9); filters.get_style_context().add_class("kanban-filters"); filters.get_style_context().add_class("pipeline-toolbar")
        self.kanban_flow=Gtk.ToggleButton(label="Fluxo padrão"); self.kanban_flow.set_active(True); self.kanban_flow.get_style_context().add_class("filter-chip")
        self.kanban_blocked=Gtk.ToggleButton(label="Só bloqueados"); self.kanban_blocked.get_style_context().add_class("filter-chip")
        self.kanban_done=Gtk.ToggleButton(label="Concluídas"); self.kanban_done.get_style_context().add_class("filter-chip")
        self.kanban_search=Gtk.SearchEntry(); self.kanban_search.set_placeholder_text("Buscar demandas…"); self.kanban_search.set_width_chars(22)
        self.kanban_agent_filter=Gtk.ComboBoxText(); self.kanban_agent_filter.append("__all__","Todos os agentes")
        self.kanban_stage_filter=Gtk.ComboBoxText(); self.kanban_stage_filter.append("__all__","Todas as etapas")
        for key,label in KANBAN_STAGES:self.kanban_stage_filter.append(key,label.title())
        self.kanban_agent_filter.set_active_id("__all__"); self.kanban_stage_filter.set_active_id("__all__")
        self.kanban_summary=Gtk.Label(xalign=1); self.kanban_summary.get_style_context().add_class("kanban-summary")
        filters.pack_start(self.kanban_flow,False,False,0); filters.pack_start(self.kanban_blocked,False,False,0); filters.pack_start(self.kanban_done,False,False,0); filters.pack_start(self.kanban_agent_filter,False,False,0); filters.pack_start(self.kanban_search,False,False,0); filters.pack_end(self.kanban_summary,True,True,0); page.pack_start(filters,False,False,0)
        self.kanban_search.connect("search-changed",lambda *_:self.refresh_kanban())
        self.kanban_agent_handler=self.kanban_agent_filter.connect("changed",lambda *_:self.refresh_kanban())
        self.kanban_blocked.connect("toggled",lambda *_:self.refresh_kanban()); self.kanban_done.connect("toggled",lambda *_:self.refresh_kanban())
        self.kanban_flow.connect("toggled",lambda button:button.set_active(True) if not button.get_active() else None)
        scroll=Gtk.ScrolledWindow(); scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
        self.kanban_board=Gtk.Box(spacing=14,margin=0); self.kanban_board.set_homogeneous(True); self.kanban_board.get_style_context().add_class("kanban-board"); scroll.add(self.kanban_board); page.pack_start(scroll,True,True,0)
        self.refresh_kanban(); return page
    def clear_kanban_filters(self,_button=None):
        self.kanban_search.set_text(""); self.kanban_agent_filter.set_active_id("__all__"); self.kanban_blocked.set_active(False); self.kanban_done.set_active(False); self.refresh_kanban()
    def task_assignees(self,project_id):
        names=[e.get("name","") for p in self.panels if p.project.id==project_id for e in p.entries if e.get("status")!="encerrado"]
        if not names:names=[s["name"].get_text().strip() for s in self.session_specs if s["enabled"].get_active()]
        return list(dict.fromkeys(x for x in names if x))
    def task_dialog(self,_button=None,task=None):
        project=self.current_project()
        if not project:return self.message("Selecione um Ambiente.")
        dlg=Gtk.Dialog(title="Nova tarefa" if task is None else "Editar tarefa",transient_for=self,modal=True)
        dlg.add_buttons("Cancelar",Gtk.ResponseType.CANCEL,"Salvar",Gtk.ResponseType.OK); grid=Gtk.Grid(column_spacing=10,row_spacing=10,margin=12)
        title=Gtk.Entry(text=(task or {}).get("title","")); description=Gtk.TextView(); description.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); description.set_size_request(520,150); description.get_buffer().set_text((task or {}).get("description","")); assignee=Gtk.ComboBoxText(); assignee.append("","Sem responsável")
        assignees=self.task_assignees(project.id)
        for name in assignees:assignee.append(name,name)
        assignee.set_active_id((task or {}).get("assignee","") if (task or {}).get("assignee","") in assignees else "")
        stage=Gtk.ComboBoxText()
        for key,label in KANBAN_STAGES:stage.append(key,label)
        stage.set_active_id((task or {}).get("stage","backlog"))
        for row,(label,widget) in enumerate((("Título",title),("Descrição",description),("Responsável",assignee),("Etapa",stage))):grid.attach(Gtk.Label(label=label,xalign=0),0,row,1,1); grid.attach(widget,1,row,1,1)
        dlg.get_content_area().add(grid); dlg.show_all()
        if dlg.run()==Gtk.ResponseType.OK and title.get_text().strip():
            buffer=description.get_buffer(); values={"title":title.get_text().strip(),"description":buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),True).strip(),"assignee":assignee.get_active_id() or "","stage":stage.get_active_id() or "backlog"}
            if task:task.update(values,updated_at=time.time())
            else:self.add_kanban_task(project.id,values,"usuário")
            self.save_kanban(); self.refresh_kanban()
        dlg.destroy()
    def task_details_dialog(self,_widget,task):
        dlg=Gtk.Dialog(title=f"{task['id']} · Detalhes da tarefa",transient_for=self,modal=True)
        dlg.set_default_size(760,520); dlg.add_buttons("Excluir",2,"Editar",1,"Fechar",Gtk.ResponseType.CLOSE)
        content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=18); heading=Gtk.Label(xalign=0); heading.set_line_wrap(True); heading.set_markup(f"<span size='x-large' weight='bold'>{GLib.markup_escape_text(task['title'])}</span>")
        stage=dict(KANBAN_STAGES).get(task.get("stage"),task.get("stage","")); meta=Gtk.Label(label=f"{stage}   •   {task.get('assignee') or 'Sem responsável'}   •   criada por {task.get('created_by','Central')}",xalign=0); meta.get_style_context().add_class("task-detail-meta")
        description=Gtk.TextView(); description.set_editable(False); description.set_cursor_visible(False); description.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); description.get_buffer().set_text(task.get("description") or "Sem descrição.")
        scroll=Gtk.ScrolledWindow(); scroll.set_shadow_type(Gtk.ShadowType.IN); scroll.add(description); content.pack_start(heading,False,False,0); content.pack_start(meta,False,False,0); content.pack_start(scroll,True,True,0); dlg.get_content_area().add(content); dlg.show_all()
        response=dlg.run(); dlg.destroy()
        if response==1:self.task_dialog(task=task)
        elif response==2:
            confirm=Gtk.MessageDialog(transient_for=self,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.YES_NO,text=f"Excluir {task['id']}?")
            if confirm.run()==Gtk.ResponseType.YES:
                project=self.current_project(); self.default_pipeline(project.id)["tasks"].remove(task); self.save_kanban(); self.refresh_kanban()
            confirm.destroy()
    def add_kanban_task(self,project_id,values,created_by="Central"):
        task={"id":"T-"+uuid.uuid4().hex[:6].upper(),"title":values.get("title","").strip(),"description":values.get("description","").strip(),
              "assignee":values.get("assignee","").strip(),"stage":values.get("stage","backlog"),"priority":values.get("priority","normal"),
              "created_by":created_by,"created_at":time.time(),"updated_at":time.time()}
        self.default_pipeline(project_id)["tasks"].append(task); return task
    def move_kanban_task(self,project_id,task_id,stage):
        if stage not in dict(KANBAN_STAGES):return None
        task=next((x for x in self.default_pipeline(project_id)["tasks"] if x["id"]==task_id),None)
        if task:task.update(stage=stage,updated_at=time.time()); self.save_kanban(); self.refresh_kanban()
        return task
    def refresh_kanban(self):
        if not hasattr(self,"kanban_board"):return
        for child in self.kanban_board.get_children():self.kanban_board.remove(child)
        project=self.current_project()
        if not project:return
        all_tasks=self.default_pipeline(project.id)["tasks"]
        # Atualiza o filtro sem perder a seleção. Inclui responsáveis históricos, mesmo
        # quando o agente não está na grade atual, para tarefas antigas não desaparecerem.
        selected_agent=self.kanban_agent_filter.get_active_id() or "__all__"; assignees=list(dict.fromkeys(self.task_assignees(project.id)+[t.get("assignee","") for t in all_tasks if t.get("assignee")]))
        self.kanban_agent_filter.handler_block(self.kanban_agent_handler)
        self.kanban_agent_filter.remove_all(); self.kanban_agent_filter.append("__all__","Todos os agentes")
        for name in assignees:self.kanban_agent_filter.append(name,name)
        self.kanban_agent_filter.set_active_id(selected_agent if selected_agent in assignees else "__all__")
        self.kanban_agent_filter.handler_unblock(self.kanban_agent_handler)
        agent=self.kanban_agent_filter.get_active_id() or "__all__"; query=normalize(self.kanban_search.get_text()); completed_mode=self.kanban_done.get_active(); blocked_only=self.kanban_blocked.get_active()
        tasks=[t for t in all_tasks if (agent=="__all__" or t.get("assignee")==agent) and ((t.get("stage")=="done") if completed_mode else (t.get("stage")!="done")) and (not blocked_only or "bloque" in normalize(t.get("description",""))) and (not query or query in normalize(" ".join((t.get("id",""),t.get("title",""),t.get("description",""),t.get("assignee","")))))]
        done_total=sum(1 for t in all_tasks if t.get("stage")=="done"); open_total=len(all_tasks)-done_total; self.kanban_summary.set_text(f"{open_total} abertas  ·  {done_total} concluídas")
        targets=[Gtk.TargetEntry.new("application/x-central-task",Gtk.TargetFlags.SAME_APP,0)]
        visible_stages=[KANBAN_STAGES[-1]] if completed_mode else KANBAN_STAGES[:-1]
        self.kanban_board.set_homogeneous(not completed_mode)
        for stage_id,label in visible_stages:
            column=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10); column.set_size_request(280,-1); column.set_hexpand(True); column.get_style_context().add_class("kanban-column"); column.get_style_context().add_class("stage-"+stage_id)
            count=sum(1 for x in tasks if x.get("stage","backlog")==stage_id); heading=Gtk.Label(xalign=0); heading.set_markup(f"<b>●  {label}</b>   <span alpha='65%'>{count}</span>"); heading.get_style_context().add_class("kanban-column-title"); column.pack_start(heading,False,False,0)
            column.drag_dest_set(Gtk.DestDefaults.ALL,targets,Gdk.DragAction.MOVE); column.connect("drag-data-received",lambda _w,_ctx,_x,_y,data,_info,_time,s=stage_id:self.move_kanban_task(project.id,data.get_text(),s))
            stage_tasks=[x for x in tasks if x.get("stage","backlog")==stage_id]
            if not stage_tasks:
                empty=Gtk.Label(label="nenhuma tarefa",margin=18); empty.get_style_context().add_class("kanban-empty"); column.pack_start(empty,False,False,0)
            for task in stage_tasks:
                card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8); card.get_style_context().add_class("kanban-card")
                title=Gtk.Button(label=task["title"]); title.set_relief(Gtk.ReliefStyle.NONE); title.get_child().set_xalign(0); title.get_child().set_line_wrap(True); title.get_child().set_lines(3); title.set_tooltip_text("Abrir descrição completa"); title.get_style_context().add_class("kanban-card-title"); title.connect("clicked",self.task_details_dialog,task); card.pack_start(title,False,False,0)
                if task.get("description"):
                    preview=" ".join(task["description"].split()); preview=preview[:280]+("…" if len(preview)>280 else "")
                    desc=Gtk.Label(label=preview,xalign=0); desc.set_line_wrap(True); desc.set_lines(5); desc.set_ellipsize(Pango.EllipsizeMode.END); desc.set_max_width_chars(38); desc.get_style_context().add_class("kanban-description"); card.pack_start(desc,False,False,0)
                who=Gtk.Label(label="◉ "+(task.get("assignee") or "Sem responsável")+"  ·  "+task["id"],xalign=0); who.get_style_context().add_class("kanban-assignee"); card.pack_start(who,False,False,0)
                actions=Gtk.Box(spacing=5); details=Gtk.Button(label="Ver detalhes"); details.connect("clicked",self.task_details_dialog,task); actions.pack_start(details,False,False,0); index=[x[0] for x in KANBAN_STAGES].index(stage_id)
                if index>0:
                    left=Gtk.Button(label="←"); left.connect("clicked",lambda _b,t=task,s=KANBAN_STAGES[index-1][0]:self.move_kanban_task(project.id,t["id"],s)); actions.pack_end(left,False,False,0)
                if index<len(KANBAN_STAGES)-1:
                    right=Gtk.Button(label="→"); right.connect("clicked",lambda _b,t=task,s=KANBAN_STAGES[index+1][0]:self.move_kanban_task(project.id,t["id"],s)); actions.pack_end(right,False,False,0)
                card.pack_start(actions,False,False,0); card.drag_source_set(Gdk.ModifierType.BUTTON1_MASK,targets,Gdk.DragAction.MOVE); card.connect("drag-data-get",lambda _w,_ctx,data,_info,_time,t=task:data.set_text(t["id"],-1)); column.pack_start(card,False,False,0)
            self.kanban_board.pack_start(column,False,False,0)
        self.kanban_board.show_all(); self.save_kanban()
    def kanban_request(self,panel,request):
        command=request.get("task_command"); tasks=self.default_pipeline(panel.project.id)["tasks"]; actor=next((e for e in panel.entries if e["id"]==request.get("parent")),None); actor_name=actor.get("name","") if actor else "agente"
        if command=="add":
            if not request.get("title","").strip():return {"ok":False,"error":"Informe o título"}
            task=self.add_kanban_task(panel.project.id,request,actor_name); self.save_kanban(); self.refresh_kanban(); return {"ok":True,"task":task}
        if command=="list":
            result=list(tasks)
            if request.get("mine"):result=[t for t in result if t.get("assignee","").casefold()==actor_name.casefold()]
            return {"ok":True,"tasks":result}
        if command=="move":
            task=self.move_kanban_task(panel.project.id,request.get("task_id",""),request.get("stage","")); return {"ok":bool(task),"task":task,"error":"Tarefa ou etapa não encontrada" if not task else ""}
        return {"ok":False,"error":"Comando de tarefa desconhecido"}
    def apply_team_template(self,_button):
        for spec in list(self.session_specs):self.session_list.remove(spec["row"])
        self.session_specs=[]
        for name,role,preferences in TEAM_TEMPLATE:
            profile=next((p for agent in preferences for p in self.profiles if p.agent==agent),None)
            agent=profile.agent if profile else preferences[0]
            persona_id={"Orquestrador":"tech-lead","Arquiteto de Software":"software-architect","Engenheiro Full-Stack":"full-stack","Revisor QA / Security":"qa-security","Especialista DevOps":"devops"}.get(name,"none")
            saved={"name":name,"role":role,"profile_dir":profile.config_dir if profile else "","model":profile.default_model if profile else "","persona_id":persona_id,
                   "enabled":True,"auto_mode":agent=="codex","browser_access":name in ("Engenheiro Full-Stack","Revisor QA / Security")}
            self.add_session(agent,saved)
        self.persist_state(); self.session_list.show_all()
    def accounts_page(self):
        page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=18); page.get_style_context().add_class("page-surface"); bar=Gtk.Box(spacing=8); bar.get_style_context().add_class("section-toolbar")
        add=Gtk.Button(label="Adicionar conta"); add.connect("clicked",self.add_profile); refresh=Gtk.Button(label="Atualizar consumo"); refresh.connect("clicked",lambda _b:(self.refresh_usage(),self.refresh_agent_tokens()))
        bar.pack_start(add,False,False,0); bar.pack_start(refresh,False,False,0); page.pack_start(bar,False,False,0)
        self.workspace_usage_overview=Gtk.Label(xalign=0); self.workspace_usage_overview.set_line_wrap(True); self.workspace_usage_overview.set_selectable(True); self.workspace_usage_overview.get_style_context().add_class("workspace-usage-overview"); page.pack_start(self.workspace_usage_overview,False,False,0)
        self.claude_overview=Gtk.Label(xalign=0); self.claude_overview.set_line_wrap(True); self.claude_overview.get_style_context().add_class("usage-overview"); page.pack_start(self.claude_overview,False,False,0)
        self.usage_list=Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE); scroll=Gtk.ScrolledWindow(); scroll.add(self.usage_list); page.pack_start(scroll,True,True,0)
        self.refresh_workspace_usage_view(); self.refresh_usage(); return page
    def refresh_workspace_usage_view(self):
        if not hasattr(self,"workspace_usage_overview"):return
        summaries=workspace_usage_summary(load_workspace_usage())
        if not summaries:
            self.workspace_usage_overview.set_markup("<b>CONSUMO POR AMBIENTE</b>\n<span size='small'>O histórico começará quando uma grade registrar sua primeira chamada.</span>")
            return
        lines=["<b>CONSUMO POR AMBIENTE // HISTÓRICO LOCAL</b>"]
        for item in summaries[:8]:
            roles=" · ".join(f"{name}: {short_num(tokens)}" for name,tokens in item["roles"][:3]) or "sem agentes contabilizados"
            models=" · ".join(f"{name}: {short_num(tokens)}" for name,tokens in item["models"][:2])
            lines.append(f"<b>{GLib.markup_escape_text(item['name'])}</b>  {short_num(item['total'])} tokens acumulados · {short_num(item['recent'])} registrados em 7 dias · {item['sessions']} execução(ões)")
            lines.append(f"<span size='small'>Maiores consumos: {GLib.markup_escape_text(roles)}"+(f"   |   Modelos: {GLib.markup_escape_text(models)}" if models else "")+"</span>")
        self.workspace_usage_overview.set_markup("\n".join(lines)); self.workspace_usage_overview.set_tooltip_text(f"Histórico salvo em {WORKSPACE_USAGE_FILE}")
    def reload_projects(self):
        if not hasattr(self,"project_combo"):return
        self.project_combo.remove_all()
        for project in self.projects:self.project_combo.append(project.id,f"{project.name} • {len(project.folders)} pasta(s)")
        self.project_combo.set_active_id(self.last_project or (self.projects[0].id if self.projects else None))
    def current_project(self):
        project_id=self.project_combo.get_active_id(); return next((p for p in self.projects if p.id==project_id),None)
    def edit_project(self,project):
        dlg=ProjectDialog(self,project)
        if dlg.run()==Gtk.ResponseType.OK:
            updated=dlg.result()
            if not updated:self.message("Informe um nome e pelo menos uma pasta.")
            else:
                if project:self.projects=[updated if p.id==project.id else p for p in self.projects]
                else:self.projects.append(updated)
                self.last_project=updated.id; self.reload_projects(); self.persist_state()
        dlg.destroy()
    def add_session(self,agent,saved=None):
        saved=saved or {}; row=Gtk.FlowBoxChild(); row.set_hexpand(False); row.get_style_context().add_class("agent-card-grid-child")
        outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9,margin=12); outer.set_size_request(248,218); outer.set_hexpand(False); outer.get_style_context().add_class("agent-card"); outer.get_style_context().add_class("agent-compact-card"); outer.get_style_context().add_class(f"agent-{agent}")
        combo=Gtk.ComboBoxText()
        for i,p in enumerate(self.profiles):
            if p.agent==agent:combo.append(str(i),p.name)
        saved_profile=next((str(i) for i,p in enumerate(self.profiles) if p.agent==agent and p.config_dir==saved.get("profile_dir")),None)
        if saved_profile is not None:combo.set_active_id(saved_profile)
        else:combo.set_active(0)
        default=saved.get("model",self.profiles[int(combo.get_active_id())].default_model if combo.get_active_id() is not None else "")
        agent_label={"claude":"Claude","codex":"Codex","gemini":"Gemini"}.get(agent,agent.title())
        # 1+contagem repetia nome: removida a 1a de 3 linhas Claude, a proxima voltava a "Claude 3".
        # Agora pega o menor numero livre entre os nomes que ja estao na tela.
        usados={int(achado.group(1)) for x in self.session_specs if x["agent"]==agent
                for achado in [re.fullmatch(rf"{re.escape(agent_label)} (\d+)",x["name"].get_text().strip())] if achado}
        numero=1
        while numero in usados: numero+=1
        model=create_model_combo(agent,default); skin=create_skin_combo(saved.get("skin_id",self.skin_combo.get_active_id() or "classic")); persona=create_persona_combo(saved.get("persona_id","none")); name=Gtk.Entry(text=saved.get("name",f"{agent_label} {numero}")); role=Gtk.Entry(text=saved.get("role","Agente geral"))
        name.set_placeholder_text("Nome do agente"); role.set_placeholder_text("Função / responsabilidade")
        combo.connect("changed",lambda c:fill_model_combo(model,agent,self.profiles[int(c.get_active_id())].default_model) if c.get_active_id() is not None else fill_model_combo(model,agent))
        # o id do combo e o indice em self.profiles, que muda quando uma conta e adicionada ou
        # removida; guardar o config_dir e o que permite reselecionar a MESMA conta no rebuild
        combo.connect("changed",lambda c,e=None:self.lembrar_conta(c))
        provider={"claude":("AI","CLAUDE CODE"),"codex":("⌘","OPENAI CODEX"),"gemini":("✦","GOOGLE ANTIGRAVITY")}.get(agent,("AI",agent.upper()))
        header=Gtk.Box(spacing=8); badge=Gtk.Label(label=provider[0]); badge.get_style_context().add_class("agent-badge")
        provider_label=Gtk.Label(label=provider[1],xalign=0); provider_label.get_style_context().add_class("agent-provider")
        status=Gtk.Label(label="ATIVO"); status.get_style_context().add_class("agent-status")
        enabled=Gtk.Switch(); enabled.set_active(bool(saved.get("enabled",True))); enabled.set_tooltip_text("Habilita ou desabilita este agente na próxima grade")
        auto_mode=Gtk.CheckButton(label="AUTO MODE")
        default_auto=agent in ("codex","gemini")
        auto_mode.set_active(bool(saved.get("auto_mode",default_auto)) if saved.get("auto_mode_explicit") else default_auto)
        auto_mode.set_tooltip_text("Codex aprova no workspace; Gemini pula confirmações. Ative somente em projetos confiáveis.")
        auto_mode.get_style_context().add_class("auto-mode")
        browser_access=Gtk.CheckButton(label="NAVEGADOR")
        inferred=bool(re.search(r"front|full.?stack|qa|design",saved.get("name","")+" "+saved.get("role",""),re.I))
        browser_access.set_active(bool(saved.get("browser_access",inferred))); browser_access.set_tooltip_text("Permite controlar o navegador embutido no painel")
        browser_access.get_style_context().add_class("browser-mode")
        new_account=Gtk.Button(label="＋ Adicionar conta"); new_account.get_style_context().add_class("card-action"); new_account.connect("clicked",self.add_profile_for_agent,agent,combo)
        header.pack_start(badge,False,False,0); header.pack_start(provider_label,True,True,0); header.pack_end(status,False,False,0)
        card_name=Gtk.Label(xalign=0); card_name.set_max_width_chars(27); card_name.set_ellipsize(Pango.EllipsizeMode.END); card_name.get_style_context().add_class("agent-card-name")
        card_role=Gtk.Label(xalign=0); card_role.set_max_width_chars(34); card_role.set_line_wrap(True); card_role.set_lines(2); card_role.set_ellipsize(Pango.EllipsizeMode.END); card_role.get_style_context().add_class("agent-card-role")
        card_account=Gtk.Label(xalign=0); card_account.set_max_width_chars(34); card_account.set_ellipsize(Pango.EllipsizeMode.END); card_account.get_style_context().add_class("agent-card-meta")
        card_model=Gtk.Label(xalign=0); card_model.set_max_width_chars(34); card_model.set_ellipsize(Pango.EllipsizeMode.END); card_model.get_style_context().add_class("agent-card-meta")
        card_persona=Gtk.Label(xalign=0); card_persona.set_max_width_chars(34); card_persona.set_ellipsize(Pango.EllipsizeMode.END); card_persona.get_style_context().add_class("agent-card-meta")
        flags=Gtk.Label(xalign=0); flags.get_style_context().add_class("agent-card-flags")
        hint=Gtk.Label(label="Clique para configurar",xalign=0); hint.get_style_context().add_class("agent-card-hint")
        outer.pack_start(header,False,False,0); outer.pack_start(card_name,False,False,0); outer.pack_start(card_role,False,False,0); outer.pack_start(card_account,False,False,0); outer.pack_start(card_model,False,False,0); outer.pack_start(card_persona,False,False,0); outer.pack_end(hint,False,False,0); outer.pack_end(flags,False,False,0)
        row.add(outer); self.session_list.add(row)
        spec={"agent":agent,"account":combo,"model":model,"name":name,"role":role,"row":row,"enabled":enabled,
              "auto_mode":auto_mode,"skin":skin,"persona":persona,"status_label":status,"card":outer,"editable":(combo,model,name,role,persona,skin,new_account,auto_mode),
              "summary_widgets":(card_name,card_role,card_account,card_model,card_persona,flags),"new_account":new_account}; self.session_specs.append(spec); row._central_spec=spec
        spec["browser_access"]=browser_access; spec["editable"]=spec["editable"]+(browser_access,)
        enabled.connect("notify::active",lambda switch,_prop,s=spec:self.toggle_session(s))
        auto_mode.connect("toggled",lambda *_args,s=spec:(self.refresh_session_card(s),self.persist_state()))
        browser_access.connect("toggled",lambda *_args,s=spec:(self.refresh_session_card(s),self.persist_state()))
        self.lembrar_conta(combo)
        combo.connect("changed",lambda *_args:self.refresh_grid_summary())
        for widget,signal in ((combo,"changed"),(model,"changed"),(persona,"changed"),(skin,"changed"),(name,"changed"),(role,"changed")):widget.connect(signal,lambda *_args,s=spec:(self.refresh_session_card(s),self.persist_state()))
        self.toggle_session(spec,persist=False); self.session_list.show_all(); self.refresh_grid_summary(); self.persist_state()
    def refresh_session_card(self,spec):
        if "summary_widgets" not in spec:return
        card_name,card_role,card_account,card_model,card_persona,flags=spec["summary_widgets"]
        card_name.set_text(spec["name"].get_text().strip() or "Agente sem nome")
        card_role.set_text(spec["role"].get_text().strip() or "Sem função definida")
        card_account.set_text(f"CONTA   {spec['account'].get_active_text() or 'não selecionada'}")
        card_model.set_text(f"MODELO   {spec['model'].get_active_text() or 'automático'}")
        card_persona.set_text(f"PERSONA   {spec['persona'].get_active_text() or 'nenhuma'}")
        active_flags=[]
        if spec["browser_access"].get_active():active_flags.append("NAVEGADOR")
        if spec["agent"] in ("codex","gemini") and spec["auto_mode"].get_active():active_flags.append("AUTO MODE")
        flags.set_text("  •  ".join(active_flags) if active_flags else "CONFIGURAÇÃO PADRÃO")
    def edit_session_dialog(self,spec):
        widgets=(spec["account"],spec["model"],spec["name"],spec["role"],spec["persona"],spec["skin"],spec["enabled"],spec["auto_mode"],spec["browser_access"])
        snapshot=[]
        for widget in widgets:
            if isinstance(widget,Gtk.ComboBox):snapshot.append(widget.get_active_id())
            elif isinstance(widget,Gtk.Entry):snapshot.append(widget.get_text())
            else:snapshot.append(widget.get_active())
        dlg=Gtk.Dialog(title=f"Configurar agente · {spec['name'].get_text()}",transient_for=self,modal=True,destroy_with_parent=True)
        dlg.add_button("Remover agente",1001); dlg.add_button("Cancelar",Gtk.ResponseType.CANCEL); dlg.add_button("Salvar alterações",Gtk.ResponseType.OK); dlg.set_default_size(720,610)
        area=dlg.get_content_area(); area.set_spacing(10); area.set_margin_start(18); area.set_margin_end(18); area.set_margin_top(14); area.set_margin_bottom(14)
        intro=Gtk.Label(label="Conta, modelo, responsabilidade e comportamento deste terminal.",xalign=0); intro.get_style_context().add_class("section-note"); area.pack_start(intro,False,False,0)
        grid=Gtk.Grid(column_spacing=12,row_spacing=10); grid.set_column_homogeneous(True); area.pack_start(grid,True,True,0)
        def attach(label,widget,column,row,width=1):
            box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4); caption=Gtk.Label(label=label.upper(),xalign=0); caption.get_style_context().add_class("field-caption"); box.pack_start(caption,False,False,0); box.pack_start(widget,False,False,0); grid.attach(box,column,row,width,1)
        attach("Conta",spec["account"],0,0); attach("Modelo",spec["model"],1,0); attach("Nome na grade",spec["name"],0,1); attach("Função / responsabilidade",spec["role"],1,1); attach("Persona / System Prompt",spec["persona"],0,2,2); attach("Visual do mascote",spec["skin"],0,3,2)
        options=Gtk.Box(spacing=12); options.pack_start(Gtk.Label(label="Agente ativo"),False,False,0); options.pack_start(spec["enabled"],False,False,0); options.pack_start(spec["browser_access"],False,False,0)
        if spec["agent"] in ("codex","gemini"):options.pack_start(spec["auto_mode"],False,False,0)
        grid.attach(options,0,4,2,1); grid.attach(spec["new_account"],0,5,1,1)
        dlg.show_all(); response=dlg.run()
        # Esses controles pertencem ao agente, não ao diálogo. Solte-os antes de destruir a janela.
        for widget in widgets+(spec["new_account"],):
            parent=widget.get_parent()
            if parent:parent.remove(widget)
        dlg.destroy()
        if response==1001:self.remove_session(None,spec["row"],spec["account"]); return
        if response!=Gtk.ResponseType.OK:
            for widget,value in zip(widgets,snapshot):
                if isinstance(widget,Gtk.ComboBox):widget.set_active_id(value)
                elif isinstance(widget,Gtk.Entry):widget.set_text(value)
                else:widget.set_active(value)
        self.refresh_session_card(spec); self.persist_state()
    def toggle_session(self,spec,persist=True):
        active=spec["enabled"].get_active()
        spec["status_label"].set_text("ATIVO" if active else "PAUSADO")
        context=spec["card"].get_style_context()
        if active:context.remove_class("agent-disabled")
        else:context.add_class("agent-disabled")
        for widget in spec["editable"]:widget.set_sensitive(active)
        self.refresh_session_card(spec)
        self.refresh_grid_summary()
        if persist:self.persist_state()
    def remove_session(self,_button,row,combo):
        self.session_specs=[x for x in self.session_specs if x["account"] is not combo]; self.session_list.remove(row); self.refresh_grid_summary(); self.persist_state()
    def launch(self,_button):
        project=self.current_project()
        if not project or any(not Path(p).is_dir() for p in project.folders):return self.message("O ambiente possui uma pasta inválida.")
        chosen=[]
        for spec in self.session_specs:
            if not spec["enabled"].get_active():continue
            combo,model=spec["account"],spec["model"]
            if combo.get_active_id() is None:return self.message("Cadastre uma conta para cada agente na aba Contas e consumo.")
            chosen.append((self.profiles[int(combo.get_active_id())],model.get_active_id() or "",spec["name"].get_text().strip(),
                           spec["role"].get_text().strip(),spec["auto_mode"].get_active() if spec["agent"] in ("codex","gemini") else False,
                           spec["browser_access"].get_active(),spec["skin"].get_active_id() or "classic",spec["persona"].get_active_id() or "none"))
        if not chosen:return self.message("Ative pelo menos um agente para abrir a grade.")
        self.last_project=project.id; self.persist_state()
        orchestration=self.orchestration_state()
        self.escrever_estado()   # nao deixar a gravacao pendente do debounce para depois
        # Abrir sempre inicia uma sessão NOVA e independente; retomar uma sessão salva é uma ação
        # explícita na lista de Sessões (self.resume_session), não um checkbox ligado ao launch.
        existentes=len([p for p in self.panels if p.project.id==project.id])+len(list_resumes(project.id))
        session_name=self.session_name_entry.get_text().strip() or f"Sessão {existentes+1}"
        panel=TerminalPanel(chosen,project,orchestration,self.profiles,None,embedded_host=self,session_name=session_name)
        self.panels.append(panel); panel.connect("destroy",self._panel_closed)
        self.session_name_entry.set_text("")
    def add_profile(self,_button):
        dlg=ProfileDialog(self)
        if dlg.run()==Gtk.ResponseType.OK:
            profile=dlg.result()
            if not profile:self.message("Preencha o nome e a pasta da conta.")
            elif profile.agent=="gemini" and any(p.agent=="gemini" for p in self.profiles):self.message("O Antigravity suporta uma conta Google ativa por usuário do Ubuntu.")
            elif any(Path(p.config_dir)==Path(profile.config_dir) for p in self.profiles):self.message("Essa pasta já pertence a outra conta.")
            else:
                profile.config_dir=account_dir(profile); Path(profile.config_dir).mkdir(parents=True,exist_ok=True); self.profiles.append(profile); save_profiles(self.profiles); self.rebuild_sessions(); self.refresh_usage()
        dlg.destroy()
    def add_profile_for_agent(self,_button,agent,combo):
        dlg=ProfileDialog(self,agent=agent)
        if dlg.run()==Gtk.ResponseType.OK:
            profile=dlg.result()
            if not profile:self.message("Preencha o nome e a pasta da conta.")
            elif profile.agent=="gemini" and any(p.agent=="gemini" for p in self.profiles):self.message("O Antigravity suporta uma conta Google ativa por usuário do Ubuntu.")
            elif any(Path(p.config_dir)==Path(profile.config_dir) for p in self.profiles):self.message("Essa pasta já pertence a outra conta.")
            else:
                profile.config_dir=account_dir(profile); Path(profile.config_dir).mkdir(parents=True,exist_ok=True); self.profiles.append(profile); save_profiles(self.profiles)
                new_id=str(len(self.profiles)-1); self.rebuild_sessions(); combo.set_active_id(new_id); self.refresh_usage()
        dlg.destroy()
    def edit_profile(self,_button,index):
        dlg=ProfileDialog(self,self.profiles[index])
        if dlg.run()==Gtk.ResponseType.OK:
            profile=dlg.result()
            if profile:self.profiles[index]=profile; save_profiles(self.profiles); self.rebuild_sessions(); self.refresh_usage()
        dlg.destroy()
    def remove_profile(self,_button,index):
        if len(self.profiles)<=1:return self.message("Mantenha pelo menos uma conta cadastrada.")
        self.profiles.pop(index); save_profiles(self.profiles); self.rebuild_sessions(); self.refresh_usage()
    def connect_profile(self,_button,index):
        profile=self.profiles[index]; env=os.environ.copy(); config_dir=account_dir(profile)  # login grava credencial: sanear antes de exportar (incidente 18/08/2026)
        variable={"claude":"CLAUDE_CONFIG_DIR","codex":"CODEX_HOME"}.get(profile.agent)
        if variable:env[variable]=config_dir
        Path(config_dir).mkdir(parents=True,exist_ok=True)
        command={"claude":"claude","codex":"codex login","gemini":"agy"}[profile.agent]
        try:subprocess.Popen(["gnome-terminal","--","bash","-lic",f"exec {command}"],env=env,cwd=str(Path.home()),start_new_session=True)
        except OSError as error:self.message(f"Não foi possível abrir o login: {error}")
    def lembrar_conta(self,combo):
        """Grava no spec o config_dir da conta escolhida naquela linha."""
        spec=next((x for x in self.session_specs if x["account"] is combo),None)
        if spec is None:return
        ativo=combo.get_active_id()
        if ativo is not None and int(ativo)<len(self.profiles):spec["config_dir"]=self.profiles[int(ativo)].config_dir
    def rebuild_sessions(self):
        """Repopula os combos depois de mexer nas contas, sem perder as escolhas de cada linha.

        Antes fazia set_active(0) em todas as linhas e o handler 'changed' persistia isso em
        seguida: adicionar ou editar UMA conta reescrevia a conta de TODOS os quadrantes em
        estado.json. O combo de modelo tambem ficava com a lista da conta anterior."""
        for spec in self.session_specs:
            agent,combo=spec["agent"],spec["account"]
            conta=spec.get("config_dir",""); modelo=spec["model"].get_active_id() or ""
            combo.remove_all()
            for i,p in enumerate(self.profiles):
                if p.agent==agent:combo.append(str(i),p.name)
            alvo=next((str(i) for i,p in enumerate(self.profiles) if p.agent==agent and p.config_dir==conta),None)
            if alvo is not None:combo.set_active_id(alvo)
            else:combo.set_active(0)
            ativo=combo.get_active_id()
            padrao=self.profiles[int(ativo)].default_model if ativo is not None and int(ativo)<len(self.profiles) else ""
            fill_model_combo(spec["model"],agent,modelo or padrao)   # repopula a lista de modelos e devolve a escolha
            self.lembrar_conta(combo)
        self.persist_state()
    def refresh_usage(self):
        """Dispara a leitura de consumo fora do thread da UI. Retorna True: e callback de timer.

        Antes rodava inteira no main loop do GTK (medido: 236 ms de varredura de disco a cada
        10 s, com 24 VTEs animando junto). Agora a leitura vai para uma thread e so a atualizacao
        dos rotulos volta para o main loop."""
        if not hasattr(self,"usage_list"):return True
        # A varredura percorre históricos JSONL de todas as contas; fora da página de
        # consumo ela não traz nenhum benefício visual e só compete com VTE/WebKit por I/O.
        if hasattr(self,"page_stack") and self.page_stack.get_visible_child_name()!="consumo":return True
        if getattr(self,"lendo_uso",False):return True      # ciclo anterior ainda rodando
        self.lendo_uso=True; perfis=list(self.profiles)
        def trabalhar():
            leituras=[]
            for profile in perfis:
                leitor={"claude":claude_usage,"codex":codex_usage,"gemini":gemini_usage}[profile.agent]
                pasta=Path(profile.config_dir)
                try: tokens,detalhe,limite=leitor(pasta)
                except Exception as error: tokens,detalhe,limite=0,f"Falha ao ler o consumo: {error}",""
                try:windows=claude_windows(pasta) if profile.agent=="claude" else None
                except Exception:windows=None
                if profile.agent=="claude":conectada=(pasta/".credentials.json").exists()
                elif profile.agent=="codex":conectada=(pasta/"auth.json").exists()
                else:conectada=True
                leituras.append((tokens,detalhe,limite,conectada,windows))
            GLib.idle_add(self.aplicar_uso,perfis,leituras)
        threading.Thread(target=trabalhar,daemon=True).start()
        return True
    def assinatura_uso(self,perfis):
        return [(p.name,p.config_dir,p.agent,p.default_model,p.subagent_model) for p in perfis]
    def aplicar_uso(self,perfis,leituras):
        """Volta ao main loop so para escrever os rotulos. As linhas sao reaproveitadas: antes o
        ciclo destruia e recriava todos os widgets a cada 10 s, perdendo scroll e foco."""
        self.lendo_uso=False
        if not hasattr(self,"usage_list"):return False
        assinatura=self.assinatura_uso(perfis)
        if assinatura!=self.assinatura_uso(self.profiles):
            return False   # a lista de contas mudou durante a leitura; o proximo ciclo redesenha
        if getattr(self,"assinatura_linhas",None)!=assinatura:
            for child in self.usage_list.get_children():self.usage_list.remove(child)
            self.linhas_uso=[]
            for index,profile in enumerate(perfis):
                row=Gtk.ListBoxRow(); box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3,margin=11)
                titulo=Gtk.Label(xalign=0); estado=Gtk.Label(xalign=0); detalhe=Gtk.Label(xalign=0)
                limite=Gtk.Label(xalign=0); caminho=Gtk.Label(xalign=0); windows=Gtk.Label(xalign=0); windows.set_line_wrap(True); windows.get_style_context().add_class("usage-windows")
                activity=Gtk.LevelBar(); activity.set_min_value(0); activity.set_max_value(1); activity.set_value(0); activity.set_tooltip_text("Atividade relativa nas últimas 5 horas entre as contas Claude cadastradas")
                for widget in (titulo,estado,windows,activity,detalhe,limite,caminho):box.pack_start(widget,False,False,0)
                buttons=Gtk.Box(spacing=6); login=Gtk.Button(label="Conectar/Abrir"); edit=Gtk.Button(label="Editar"); remove=Gtk.Button(label="Remover")
                login.connect("clicked",self.connect_profile,index); edit.connect("clicked",self.edit_profile,index); remove.connect("clicked",self.remove_profile,index)
                for button in (login,edit,remove):buttons.pack_start(button,False,False,0)
                box.pack_start(buttons,False,False,4); row.add(box); self.usage_list.add(row)
                self.linhas_uso.append({"titulo":titulo,"estado":estado,"detalhe":detalhe,"limite":limite,"caminho":caminho,"windows":windows,"activity":activity})
            self.assinatura_linhas=assinatura
        claude_reads=[r for p,r in zip(perfis,leituras) if p.agent=="claude" and r[4]]; max_5h=max([r[4]["five_hours"]["tokens"] for r in claude_reads] or [1]); total_5h=sum(r[4]["five_hours"]["tokens"] for r in claude_reads); total_week=sum(r[4]["seven_days"]["tokens"] for r in claude_reads); calls_5h=sum(r[4]["five_hours"]["calls"] for r in claude_reads)
        self.claude_overview.set_markup(f"<b>CLAUDE CODE // VISÃO CONSOLIDADA</b>   <span foreground='#00cfeb'>últimas 5h: {short_num(total_5h)} tokens · {calls_5h} chamadas</span>   <span foreground='#00f59a'>7 dias: {short_num(total_week)} tokens</span>\n<span size='small'>Métricas exatas dos logs locais. A cota Pro/Max é compartilhada com Claude.ai; a Anthropic não expõe percentual de assinatura por API pública.</span>")
        for profile,leitura,linha in zip(perfis,leituras,self.linhas_uso):
            tokens,detalhe,limite,conectada,windows=leitura
            linha["titulo"].set_markup(f"<b>{GLib.markup_escape_text(profile.name)}</b>  •  {short_num(tokens)} tokens locais")
            status="Login pelo chaveiro do Antigravity" if profile.agent=="gemini" else ("Conectada" if conectada else "Login pendente")
            linha["estado"].set_text(status+f" • modelo: {profile.default_model or 'automático'} • subordinados: {profile.subagent_model or profile.default_model or 'automático'}")
            if windows:
                five,week,latest=windows["five_hours"],windows["seven_days"],windows.get("latest")
                current=(f"{short_num(latest['context'])} contexto + {short_num(latest['output'])} saída · {latest['model']}" if latest else "sem chamada recente")
                contexts=" · ".join(f"{short_num(e['context'])} ({e['model']})" for e in windows.get("active_contexts",[])[:3]) or "nenhum"
                linha["windows"].set_markup(f"<b>JANELA 5H</b>  {short_num(five['tokens'])} tokens · {five['calls']} chamadas · {five['sessions']} sessões    <b>7 DIAS</b>  {short_num(week['tokens'])} tokens · {week['calls']} chamadas\n<b>CONTEXTO MAIS RECENTE</b>  {GLib.markup_escape_text(current)}    <b>CACHE 7D</b>  {windows['cache_percent']:.0f}%\n<b>SESSÕES RECENTES</b>  {GLib.markup_escape_text(contexts)}")
                linha["activity"].set_value(min(1,five["tokens"]/max_5h))
            else:linha["windows"].set_text("Janelas detalhadas disponíveis para contas Claude Code"); linha["activity"].set_value(0)
            linha["detalhe"].set_text(detalhe); linha["limite"].set_text(limite)
            linha["caminho"].set_text(f"Perfil: {profile.config_dir}")
        self.usage_list.show_all(); return False
    def persist_state(self):
        """Agenda a gravacao. Ligado ao 'changed' dos campos de nome/funcao, isto reescrevia o
        estado.json inteiro a cada caractere digitado; agora junta as mudancas em 400 ms."""
        if getattr(self,"loading_grid",False) or not hasattr(self,"project_combo"):return
        if getattr(self,"gravacao_agendada",None) is not None:GLib.source_remove(self.gravacao_agendada)
        self.gravacao_agendada=GLib.timeout_add(400,self.gravar_estado)
    def gravar_estado(self):
        self.gravacao_agendada=None
        self.escrever_estado()
        return False
    def escrever_estado(self):
        """Grava agora, sem esperar o debounce (usado antes de abrir o painel e ao fechar)."""
        if getattr(self,"gravacao_agendada",None) is not None:
            GLib.source_remove(self.gravacao_agendada); self.gravacao_agendada=None
        if getattr(self,"loading_grid",False) or not hasattr(self,"project_combo"):return
        if self.project_combo.get_active_id():self.last_project=self.project_combo.get_active_id()
        grid=[]
        for spec in self.session_specs:
            profile_id=spec["account"].get_active_id(); profile_dir=""
            if profile_id is not None and int(profile_id)<len(self.profiles):profile_dir=self.profiles[int(profile_id)].config_dir
            grid.append({"agent":spec["agent"],"profile_dir":profile_dir,"model":spec["model"].get_active_id() or "",
                         "name":spec["name"].get_text(),"role":spec["role"].get_text(),"enabled":spec["enabled"].get_active(),
                         "auto_mode":spec["auto_mode"].get_active() if spec["agent"] in ("codex","gemini") else False,
                         "auto_mode_explicit":spec["agent"] in ("codex","gemini"),
                         "browser_access":spec["browser_access"].get_active(),"skin_id":spec["skin"].get_active_id() or "classic","persona_id":spec["persona"].get_active_id() or "none"})
        save_state(self.projects,self.last_project,grid,self.orchestration_state())
    def orchestration_state(self):
        if not hasattr(self,"policy_combo"):return getattr(self,"saved_orchestration",{})
        return {"policy":self.policy_combo.get_active_id() or "balanced",
                "cycle_minutes":int(self.cycle_combo.get_active_id() or 45),
                "compact":self.compact_toggle.get_active(),"objective":self.objective_entry.get_text().strip(),
                "theme":self.theme_combo.get_active_id() if hasattr(self,"theme_combo") else self.saved_orchestration.get("theme","dracula"),
                "mascot_skin":self.skin_combo.get_active_id() if hasattr(self,"skin_combo") else self.saved_orchestration.get("mascot_skin","classic"),
                "sidebar_collapsed":getattr(self,"sidebar_collapsed",False)}
    def message(self,text):
        dlg=Gtk.MessageDialog(transient_for=self,message_type=Gtk.MessageType.WARNING,buttons=Gtk.ButtonsType.OK,text=text); dlg.run(); dlg.destroy()

def main():
    css=Gtk.CssProvider(); css.load_from_path(str(DATA_DIR/"theme.css"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window=MainWindow(); window.connect("destroy",Gtk.main_quit); window.maximize(); window.show_all()
    # Alguns gerenciadores ignoram o pedido feito antes do primeiro frame; repita no idle.
    GLib.idle_add(lambda:(window.maximize(),False)[1])
    try:Gtk.main()
    except KeyboardInterrupt:
        # Ctrl+C é encerramento solicitado pelo usuário, não erro da aplicação.
        if window.get_visible():window.destroy()
        return 130
    return 0

if __name__=="__main__": sys.exit(main())
