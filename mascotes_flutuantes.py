#!/usr/bin/env python3
"""Widget independente, sempre no topo, com o estado, o consumo e o controle dos agentes da Central."""
from __future__ import annotations

import fcntl, json, os, socket, sys, threading, time
from pathlib import Path
import gi
gi.require_version("Gdk","3.0"); gi.require_version("Gtk","3.0")
from gi.repository import Gdk, GLib, Gtk, Pango
import mascote

APP_DIR=Path(__file__).resolve().parent
DATA_DIR=Path(os.environ.get("CENTRAL_AGENTS_DATA_DIR","/usr/share/central-agents"))
if not DATA_DIR.is_dir():DATA_DIR=APP_DIR
STATE_FILE=Path.home()/".local/state/central-agentes/mascotes.json"
LOCK_FILE=Path(f"/tmp/central-agentes-mascotes-{os.getuid()}.lock")
SOCKET_PADRAO=Path(f"/tmp/central-agentes-{os.getuid()}.sock")

STATUS_ROTULO={"ativo":"ativo","preparando":"preparando workspace","encerrando":"encerrando…","encerrado":"encerrado"}

def short_num(value):
    value=float(value or 0)
    if value>=1e9:return f"{value/1e9:.1f} bi"
    if value>=1e6:return f"{value/1e6:.1f} mi"
    if value>=1e3:return f"{value/1e3:.1f} mil"
    return str(int(value))

def duracao(desde):
    if not desde:return "—"
    segundos=max(0,int(time.time()-float(desde)))
    if segundos<60:return f"{segundos}s"
    if segundos<3600:return f"{segundos//60} min"
    return f"{segundos//3600}h{(segundos%3600)//60:02d}"

def talk(caminho,request,timeout=8):
    """Fala com o socket de controle da Central (mesmo protocolo do central-agentes)."""
    client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); client.settimeout(timeout)
    try:
        client.connect(str(caminho)); client.sendall(json.dumps(request).encode()); client.shutdown(socket.SHUT_WR)
        pedacos=[]
        while True:
            dados=client.recv(65536)
            if not dados:break
            pedacos.append(dados)
        return json.loads(b"".join(pedacos).decode())
    finally: client.close()

class FloatingMascots(Gtk.Window):
    def __init__(self):
        super().__init__(title="Mascotes dos agentes")
        self.set_decorated(False); self.set_keep_above(True); self.set_skip_taskbar_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY); self.set_default_size(330,430)
        self.set_resizable(True); self.get_style_context().add_class("floating-mascots")
        self.cards={}; self.grupos={}; self.started=time.monotonic()
        self.theme=None; self.skin="classic"
        self.socket_path=SOCKET_PADRAO; self.agentes={}; self.aberto=None; self.ocupado=False; self.antiga=False
        outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4); self.add(outer)
        bar=Gtk.EventBox(); bar.get_style_context().add_class("floating-titlebar")
        header=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0,margin=5)
        linha=Gtk.Box(spacing=6)
        title=Gtk.Label(label="AGENT WATCH",xalign=0); title.get_style_context().add_class("floating-title")
        close=Gtk.Button(label="×"); close.get_style_context().add_class("floating-close")
        close.set_tooltip_text("Fecha só este painel; a Central e os agentes continuam abertos")
        close.connect("clicked",lambda *_:Gtk.main_quit())
        linha.pack_start(title,True,True,6); linha.pack_end(close,False,False,0)
        self.resumo=Gtk.Label(xalign=0,margin_start=6); self.resumo.get_style_context().add_class("floating-summary")
        self.resumo.set_ellipsize(Pango.EllipsizeMode.END)
        header.pack_start(linha,False,False,0); header.pack_start(self.resumo,False,False,0)
        bar.add(header); outer.pack_start(bar,False,False,0)
        bar.add_events(Gdk.EventMask.BUTTON_PRESS_MASK); bar.connect("button-press-event",self.drag)
        self.lista=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6,margin=4)
        self.scroll=Gtk.ScrolledWindow(); self.scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        self.scroll.add(self.lista); outer.pack_start(self.scroll,True,True,0)
        self.empty=Gtk.Label(label="Central offline · nenhum agente",margin=18)
        self.empty.set_line_wrap(True); self.empty.get_style_context().add_class("floating-empty")
        outer.pack_start(self.empty,False,False,0)
        self.aviso=Gtk.Label(xalign=0,margin=5); self.aviso.set_ellipsize(Pango.EllipsizeMode.END)
        self.aviso.get_style_context().add_class("floating-aviso"); self.aviso.set_no_show_all(True)
        outer.pack_start(self.aviso,False,False,0)
        self.connect("destroy",lambda *_:Gtk.main_quit()); self.show_all()
        # O arquivo de estado agora recebe heartbeat a cada segundo; ler 3x mais rápido só
        # repetia JSON, reconstrução de labels e desenhos idênticos.
        GLib.timeout_add_seconds(1,self.refresh); GLib.timeout_add(250,self.animate); self.refresh()

    # ---------- janela ----------
    def drag(self,_widget,event):
        if event.button==1:self.begin_move_drag(event.button,int(event.x_root),int(event.y_root),event.time)
        return True
    def animate(self):
        phase=time.monotonic()-self.started
        for card in self.cards.values():card["mascot"].fase=phase; card["mascot"].queue_draw()
        return True
    def read_state(self):
        try:return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError,ValueError):return {"heartbeat":0,"agents":[],"panels":[]}

    # ---------- montagem ----------
    def create_group(self,panel_id):
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        titulo=Gtk.Label(xalign=0); titulo.set_ellipsize(Pango.EllipsizeMode.END)
        titulo.get_style_context().add_class("floating-group")
        corpo=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
        box.pack_start(titulo,False,False,0); box.pack_start(corpo,False,False,0)
        self.lista.pack_start(box,False,False,0)
        return {"box":box,"titulo":titulo,"corpo":corpo}
    def linha_detalhe(self,grade,linha,rotulo):
        chave=Gtk.Label(label=rotulo,xalign=0); chave.get_style_context().add_class("detalhe-chave")
        valor=Gtk.Label(xalign=0); valor.set_ellipsize(Pango.EllipsizeMode.MIDDLE); valor.set_max_width_chars(26)
        valor.set_selectable(True); valor.get_style_context().add_class("detalhe-valor")
        grade.attach(chave,0,linha,1,1); grade.attach(valor,1,linha,1,1)
        return valor
    def create_detail(self,agent_id):
        """Detalhe fica dentro do painel: popover era recortado pela borda da janela flutuante."""
        caixa=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=7,margin=8)
        caixa.get_style_context().add_class("floating-detalhe")
        grade=Gtk.Grid(row_spacing=2,column_spacing=8)
        campos=("estado","situacao","janela","conta","pasta","branch","tokens","tempo","chefe")
        rotulos=("Estado","Situação","Janela","Conta","Pasta","Branch","Consumo","Ativo há","Responde a")
        valores={campo:self.linha_detalhe(grade,i,rotulo) for i,(campo,rotulo) in enumerate(zip(campos,rotulos))}
        caixa.pack_start(grade,False,False,0)
        sair=Gtk.Button(label="👋 Sai daqui, seu seboso!"); sair.get_style_context().add_class("botao-seboso")
        sair.set_tooltip_text("Encerra o processo deste agente no quadrante dele")
        sair.connect("clicked",lambda *_:self.enviar(agent_id,"close"))
        focar=Gtk.Button(label="🎯 Focar na grade")
        focar.set_tooltip_text("Traz a janela da grade para a frente com este quadrante focado")
        focar.connect("clicked",lambda *_:self.enviar(agent_id,"focus"))
        remover=Gtk.Button(label="🗑 Encerrar e tirar da grade")
        remover.set_tooltip_text("Mata o que restou e apaga o quadrante deste agente")
        remover.connect("clicked",lambda *_:self.enviar(agent_id,"close",remove=True))
        copiar=Gtk.Button(label=f"⧉ Copiar id {agent_id}")
        copiar.connect("clicked",lambda *_:self.copiar(agent_id))
        for botao in (sair,focar,remover,copiar):caixa.pack_start(botao,False,False,0)
        revelador=Gtk.Revealer(); revelador.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        revelador.set_transition_duration(140); revelador.add(caixa); revelador.set_reveal_child(False)
        return {"revelador":revelador,"valores":valores,"sair":sair,"remover":remover}
    def create_card(self,agent_id,grupo):
        container=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0)
        evento=Gtk.EventBox(); evento.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        box=Gtk.Box(spacing=2); box.get_style_context().add_class("floating-card"); evento.add(box)
        drawing=mascote.Mascote(); drawing.set_valign(Gtk.Align.START); drawing.set_margin_top(1); drawing.set_margin_end(1)
        # o mascote some sozinho no hover (util sobre o terminal, atrapalha aqui): devolve a opacidade
        drawing.connect("enter-notify-event",lambda w,_e:w.set_opacity(1.0) or False)
        texto=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0,margin_top=6)
        name=Gtk.Label(xalign=0); name.set_ellipsize(Pango.EllipsizeMode.END); name.set_max_width_chars(15)
        name.get_style_context().add_class("floating-name")
        role=Gtk.Label(xalign=0); role.set_ellipsize(Pango.EllipsizeMode.END); role.set_max_width_chars(17)
        role.get_style_context().add_class("floating-role")
        estado=Gtk.Label(xalign=0); estado.set_ellipsize(Pango.EllipsizeMode.END); estado.set_max_width_chars(17)
        estado.get_style_context().add_class("floating-state")
        tokens=Gtk.Label(xalign=0); tokens.get_style_context().add_class("floating-tokens")
        for widget in (name,role,estado,tokens):texto.pack_start(widget,False,False,0)
        box.pack_start(drawing,False,False,0); box.pack_start(texto,True,True,0)
        evento.connect("button-press-event",self.card_clicked,agent_id)
        detalhe=self.create_detail(agent_id)
        container.pack_start(evento,False,False,0); container.pack_start(detalhe["revelador"],False,False,0)
        grupo["corpo"].pack_start(container,False,False,0)
        card={"container":container,"evento":evento,"box":box,"mascot":drawing,"name":name,"role":role,
              "estado":estado,"tokens":tokens,"grupo":grupo}
        card.update(detalhe); return card

    # ---------- atualização ----------
    def refresh(self):
        data=self.read_state(); online=time.time()-float(data.get("heartbeat",0))<2.5
        theme=data.get("theme","dracula")
        skin=data.get("mascot_skin","classic")
        if skin!=self.skin:
            self.skin=skin
            for card in self.cards.values():card["mascot"].definir_skin(skin)
        if theme!=self.theme:
            context=self.get_style_context()
            for name in ("theme-dracula","theme-abyss","theme-inferno"):context.remove_class(name)
            context.add_class("theme-"+(theme if theme in ("dracula","abyss","inferno") else "dracula")); self.theme=theme
        self.socket_path=Path(data.get("socket") or SOCKET_PADRAO)
        # v1 e a Central sem consumo por agente nem os controles: avisa em vez de mostrar tudo vazio
        self.antiga=online and int(data.get("version",1) or 1)<2
        agents=data.get("agents",[]); painels=data.get("panels",[])
        self.agentes={str(a.get("id")):a for a in agents}
        ordem={}
        for agent in agents: ordem.setdefault(str(agent.get("panel") or "—"),[]).append(agent)
        for panel_id in set(self.grupos)-set(ordem):
            self.lista.remove(self.grupos.pop(panel_id)["box"])
        for agent_id in set(self.cards)-set(self.agentes):
            card=self.cards.pop(agent_id); card["grupo"]["corpo"].remove(card["container"])
            if self.aberto==agent_id: self.aberto=None
        dados_painel={str(p.get("id")):p for p in painels}
        for panel_id,membros in ordem.items():
            grupo=self.grupos.get(panel_id)
            if grupo is None: grupo=self.grupos[panel_id]=self.create_group(panel_id)
            info=dados_painel.get(panel_id,{})
            tokens=info.get("tokens") or sum(int(a.get("tokens") or 0) for a in membros)
            vivos=info.get("alive",sum(1 for a in membros if a.get("status")!="encerrado"))
            ciclo=int(info.get("cycle_left") or 0)
            resto=f" · ciclo {(ciclo+59)//60} min" if ciclo and online else ""
            grupo["titulo"].set_text(f"▸ {info.get('project') or membros[0].get('project') or 'Grade'} "
                                    f"· {vivos}/{len(membros)} vivos · {short_num(tokens)} tk{resto}")
            grupo["titulo"].set_tooltip_text(info.get("directory") or "")
            for agent in membros:
                agent_id=str(agent.get("id"))
                card=self.cards.get(agent_id)
                if card is not None and card["grupo"] is not grupo:
                    card["grupo"]["corpo"].remove(card["container"]); self.cards.pop(agent_id); card=None
                if card is None: card=self.cards[agent_id]=self.create_card(agent_id,grupo)
                self.pintar_card(card,agent,online)
        vivos=[a for a in agents if a.get("status")!="encerrado"]
        total=sum(int(a.get("tokens") or 0) for a in agents)
        self.resumo.set_text(f"{len(vivos)}/{len(agents)} agentes vivos · {len(ordem)} janela(s) · {short_num(total)} tokens"
                             if agents else ("Central aberta · abra uma grade" if online else "Central fechada"))
        contexto=self.resumo.get_style_context(); contexto.remove_class("floating-aviso-erro")
        if self.antiga and agents:
            contexto.add_class("floating-aviso-erro")
            self.resumo.set_text(self.resumo.get_text()+" · ⚠ Central antiga")
            self.resumo.set_tooltip_text("Esta Central ainda roda a versão sem consumo por agente nem os "
                                         "controles do painel: feche e reabra a Central de Agentes.")
        else: self.resumo.set_tooltip_text("")
        self.empty.set_visible(not agents)
        self.empty.set_text("Central aberta · nenhum agente na grade" if online
                            else "Central offline · abra a Central de Agentes para ver a grade")
        self.lista.show_all()
        for agent_id,card in self.cards.items():
            card["revelador"].set_reveal_child(agent_id==self.aberto)
        return True

    def pintar_card(self,card,agent,online):
        state=agent.get("state","offline") if online else "offline"
        if state not in mascote.ESTADOS:state="offline"
        detail=agent.get("detail","") if online else "Central desconectada"
        card["mascot"].definir_skin(agent.get("skin_id") or self.skin); card["mascot"].definir(state,detail)
        card["name"].set_text(agent.get("name") or agent.get("agent") or "Agente")
        card["role"].set_text(agent.get("role") or agent.get("project") or "")
        rotulo=mascote.ESTADOS[state][0]; status=agent.get("status","ativo")
        card["estado"].set_text(f"{rotulo}{' · '+detail if detail else ''}" if status=="ativo"
                                else STATUS_ROTULO.get(status,status))
        card["tokens"].set_text(f"{short_num(agent.get('tokens') or 0)} tk · {duracao(agent.get('started'))}")
        contexto=card["box"].get_style_context()
        for classe in ("card-encerrado","card-ativo","card-aberto"):contexto.remove_class(classe)
        contexto.add_class("card-encerrado" if status in ("encerrado","encerrando") else "card-ativo")
        if self.aberto==str(agent.get("id")):contexto.add_class("card-aberto")
        card["evento"].set_tooltip_text(f"{agent.get('name','')} · {agent.get('agent','')} {agent.get('model','')}\n"
                                        f"{agent.get('role','')}\nClique para detalhes e controles")
        alvo=card["valores"]
        alvo["estado"].set_text(f"{rotulo}{' · '+detail if detail else ''}")
        alvo["situacao"].set_text(STATUS_ROTULO.get(status,status)+(" · modo auto" if agent.get("auto_mode") else "")
                                  +(" · navegador" if agent.get("browser") else ""))
        alvo["janela"].set_text(agent.get("panel_title") or agent.get("project") or "—")
        alvo["conta"].set_text(" · ".join(x for x in (agent.get("agent"),agent.get("account"),agent.get("model")) if x))
        alvo["pasta"].set_text(agent.get("cwd") or "—"); alvo["pasta"].set_tooltip_text(agent.get("cwd") or "")
        alvo["branch"].set_text(agent.get("branch") or "sem worktree isolada")
        nota=agent.get("tokens_note") or ("sem dado: reabra a Central" if self.antiga else "sem consumo registrado")
        alvo["tokens"].set_text(f"{short_num(agent.get('tokens') or 0)} • {nota}")
        alvo["tokens"].set_tooltip_text(f"{int(agent.get('tokens') or 0)} tokens somados nesta pasta")
        alvo["tempo"].set_text(duracao(agent.get("started")))
        alvo["chefe"].set_text(agent.get("parent_name") or "ninguém: fala com você")
        encerrado=status in ("encerrado","encerrando")
        card["sair"].set_sensitive(not encerrado)
        card["remover"].set_label("🗑 Tirar o quadrante da grade" if encerrado else "🗑 Encerrar e tirar da grade")

    # ---------- detalhe e controles ----------
    def card_clicked(self,_widget,event,agent_id):
        if event.type!=Gdk.EventType.BUTTON_PRESS or event.button!=1:return False
        self.aberto=None if self.aberto==agent_id else agent_id
        for outro,card in self.cards.items():
            card["revelador"].set_reveal_child(outro==self.aberto)
            contexto=card["box"].get_style_context()
            contexto.remove_class("card-aberto")
            if outro==self.aberto:contexto.add_class("card-aberto")
        if self.aberto:GLib.timeout_add(180,self.rolar_ate,self.aberto)
        return True
    def rolar_ate(self,agent_id):
        """O detalhe abre embaixo do cartao: sem isso ele nasce fora da area visivel do painel."""
        card=self.cards.get(agent_id)
        if card is None or self.aberto!=agent_id:return False
        alocacao=card["container"].get_allocation(); ajuste=self.scroll.get_vadjustment()
        alvo=min(alocacao.y,max(0,ajuste.get_upper()-ajuste.get_page_size()))
        ajuste.set_value(max(0,alvo)); return False
    def copiar(self,agent_id):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(agent_id,-1); self.dizer(f"id {agent_id} copiado")
    def dizer(self,texto,erro=False,motivo=""):
        self.aviso.set_text(texto); self.aviso.set_tooltip_text(motivo or texto)
        contexto=self.aviso.get_style_context()
        contexto.remove_class("floating-aviso-erro")
        if erro:contexto.add_class("floating-aviso-erro")
        self.aviso.set_no_show_all(False); self.aviso.show()
        if getattr(self,"_aviso_timer",None):GLib.source_remove(self._aviso_timer)
        self._aviso_timer=GLib.timeout_add_seconds(6,self.calar)
    def calar(self):
        self._aviso_timer=None; self.aviso.hide(); return False
    def enviar(self,agent_id,acao,remove=False):
        """Pedido ao socket da Central numa thread: resposta lenta nao pode congelar o painel."""
        if self.ocupado:return
        agent=self.agentes.get(agent_id)
        if not agent:return
        self.ocupado=True; self.dizer("falando com a Central…")
        pedido={"action":acao,"panel":agent.get("panel"),"parent":agent_id,"agent":agent_id}
        if remove:pedido["remove"]=True
        caminho=self.socket_path
        def trabalhar():
            try: resposta=talk(caminho,pedido)
            except OSError as erro:
                resposta={"ok":False,"error":"a Central não respondeu (grade fechada?)","motivo":str(erro)}
            except ValueError as erro:
                resposta={"ok":False,"error":"resposta ilegível da Central","motivo":str(erro)}
            GLib.idle_add(concluir,resposta)
        def concluir(resposta):
            self.ocupado=False
            if not resposta.get("ok"):
                self.dizer(f"não deu: {resposta.get('error','falha desconhecida')}",erro=True,motivo=resposta.get("motivo",""))
            elif acao=="focus": self.dizer("grade trazida para a frente")
            elif resposta.get("removed"): self.dizer("quadrante removido da grade"); self.aberto=None
            else: self.dizer("agente mandado embora")
            return False
        threading.Thread(target=trabalhar,daemon=True).start()

def main():
    lock=LOCK_FILE.open("w")
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return 0
    css=Gtk.CssProvider(); css.load_from_path(str(DATA_DIR/"theme.css"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window=FloatingMascots(); window._lock=lock; Gtk.main(); return 0

if __name__=="__main__":sys.exit(main())
