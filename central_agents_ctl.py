#!/usr/bin/env python3
"""Controle local usado pelos agentes para criar subordinados e conversar com a grade."""
import argparse, json, os, socket, sys
from pathlib import Path

def talk(request):
    path=Path(os.environ.get("CENTRAL_AGENT_SOCKET",f"/tmp/central-agentes-{os.getuid()}.sock"))
    client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        client.connect(str(path)); client.sendall(json.dumps(request).encode()); client.shutdown(socket.SHUT_WR)
        chunks=[]
        while True:
            data=client.recv(65536)
            if not data:break
            chunks.append(data)
        return json.loads(b"".join(chunks).decode())
    finally: client.close()

def show_agents(agents):
    if not agents:
        print("Nenhum agente na grade."); return
    rows=[("ID","NOME","FUNÇÃO","TIPO","ESTADO")]
    for a in agents:
        estado=a.get("status","ativo")
        if a.get("is_me"):estado+=" (você)"
        if a.get("parent"):estado+=" · subordinado"
        rows.append((a["id"],a.get("name",""),a.get("role",""),a.get("agent",""),estado))
    widths=[max(len(r[i]) for r in rows) for i in range(5)]
    for row in rows:
        print("  ".join(value.ljust(widths[i]) for i,value in enumerate(row)).rstrip())

def show_tasks(tasks):
    if not tasks:print("Nenhuma tarefa encontrada."); return
    labels={"backlog":"BACKLOG","ready":"PRONTO","doing":"EM ANDAMENTO","review":"REVISÃO","done":"CONCLUÍDO"}
    for task in tasks:
        print(f"{task['id']}  [{labels.get(task.get('stage'),task.get('stage',''))}]  {task.get('title','')}  → {task.get('assignee') or 'sem responsável'}")

def main():
    parser=argparse.ArgumentParser(prog="central-agentes",description="Controla a Central de Agentes")
    commands=parser.add_subparsers(dest="action",required=True)
    spawn=commands.add_parser("spawn",help="cria agentes subordinados visíveis")
    spawn.add_argument("--count","-n",type=int,default=1,help="quantidade entre 1 e 12 por solicitação")
    spawn.add_argument("--agent",choices=("same","claude","codex","gemini"),default="same")
    spawn.add_argument("--prompt","-p",default="",help="tarefa inicial dos subordinados")
    spawn.add_argument("--roles",default="",help="papéis separados por vírgula")
    spawn.add_argument("--model",default="",help="modelo dos subordinados; vazio usa o padrão da conta")
    report=commands.add_parser("report",help="envia resultado ao agente principal")
    report.add_argument("--message","-m",required=True,help="resultado a entregar")
    listing=commands.add_parser("list",aliases=["agents"],help="lista os agentes ativos na grade")
    listing.add_argument("--json",action="store_true",help="imprime a resposta bruta em JSON")
    send=commands.add_parser("send",aliases=["msg"],help="fala com outro agente da grade")
    send.add_argument("--to","-t",action="append",required=True,
                      help="destino por id, nome ou função; repita para vários; use 'all' para todos")
    send.add_argument("--message","-m",required=True,help="texto entregue ao destino")
    broadcast=commands.add_parser("broadcast",help="fala com todos os outros agentes da grade")
    broadcast.add_argument("--message","-m",required=True,help="texto entregue a todos")
    browser=commands.add_parser("browser",help="controla o navegador embutido")
    browser.add_argument("browser_command",choices=("open","snapshot","click","type","screenshot","reload","back"))
    browser.add_argument("value",nargs="?",default="",help="URL ou seletor CSS")
    browser.add_argument("text",nargs="?",default="",help="texto para o comando type")
    task=commands.add_parser("task",help="consulta e atualiza o Pipeline do Ambiente")
    task_commands=task.add_subparsers(dest="task_command",required=True)
    task_add=task_commands.add_parser("add",help="cria e atribui uma tarefa")
    task_add.add_argument("--title",required=True); task_add.add_argument("--description",default=""); task_add.add_argument("--assignee",default="")
    task_add.add_argument("--stage",choices=("backlog","ready","doing","review","done"),default="backlog")
    task_list=task_commands.add_parser("list",help="lista tarefas"); task_list.add_argument("--mine",action="store_true",help="somente as atribuídas a mim")
    task_move=task_commands.add_parser("move",help="move um cartão"); task_move.add_argument("task_id"); task_move.add_argument("stage",choices=("backlog","ready","doing","review","done"))
    args=parser.parse_args()
    action={"agents":"list","msg":"send"}.get(args.action,args.action)
    if action=="spawn" and args.count<1:
        parser.error("--count deve ser pelo menos 1")
    request={"action":action,"panel":os.environ.get("CENTRAL_AGENT_PANEL"),
             "parent":os.environ.get("CENTRAL_AGENT_SESSION")}
    if action=="spawn":
        request.update(count=args.count,agent=args.agent,prompt=args.prompt,model=args.model,
                       roles=[x.strip() for x in args.roles.split(",") if x.strip()])
    elif action=="send":
        request.update(to=args.to,message=args.message)
    elif action=="broadcast":
        request.update(broadcast=True,message=args.message)
    elif action=="report":
        request["message"]=args.message
    elif action=="browser":
        request["browser_command"]=args.browser_command
        if args.browser_command=="open":request["url"]=args.value
        elif args.browser_command in ("click","type"):request.update(selector=args.value,text=args.text)
    elif action=="task":
        request["task_command"]=args.task_command
        if args.task_command=="add":request.update(title=args.title,description=args.description,assignee=args.assignee,stage=args.stage)
        elif args.task_command=="list":request["mine"]=args.mine
        elif args.task_command=="move":request.update(task_id=args.task_id,stage=args.stage)
    try: response=talk(request)
    except (OSError,ValueError) as error:
        print(f"Não foi possível falar com a Central: {error}",file=sys.stderr); return 1
    if not response.get("ok"):
        print(response.get("error","Falha desconhecida"),file=sys.stderr)
        if response.get("agents"):
            print("Agentes disponíveis:",file=sys.stderr); show_agents(response["agents"])
        return 1
    if action=="spawn":
        print(f"Central criou {len(response['created'])} agente(s) subordinado(s): {', '.join(response['created'])}")
    elif action=="report":
        print(f"Relatório entregue ao agente principal {response['delivered_to']}")
    elif action=="list":
        if args.json: print(json.dumps(response,ensure_ascii=False,indent=2))
        else: show_agents(response.get("agents",[]))
    elif action=="browser":
        result=response.get("result")
        if result:
            try:print(json.dumps(json.loads(result),ensure_ascii=False,indent=2))
            except (ValueError,TypeError):print(result)
        elif response.get("path"):print(response["path"])
        else:print("Navegador atualizado.")
    elif action=="task":
        if args.task_command=="list":show_tasks(response.get("tasks",[]))
        else:
            item=response.get("task",{}); print(f"Pipeline atualizado: {item.get('id')} · {item.get('title')} · {item.get('stage')}")
    else:
        nomes=", ".join(f"{d['name']} ({d['id']})" for d in response.get("delivered",[]))
        print(f"Mensagem entregue a {len(response.get('delivered',[]))} agente(s): {nomes}")
    return 0

if __name__=="__main__": raise SystemExit(main())
