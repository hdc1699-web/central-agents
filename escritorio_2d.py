#!/usr/bin/env python3
"""Escritório 2D leve: visualiza e conversa com agentes sem duplicar seus processos."""
from __future__ import annotations

import fcntl, json, math, os, random, re, socket, subprocess, threading, time
from pathlib import Path

# O backend Wayland do WSLg pode encerrar janelas GTK com erro de protocolo.
# XWayland faz parte do WSLg e mantém o escritório independente.
if os.environ.get("WSL_DISTRO_NAME"):os.environ["GDK_BACKEND"]="x11"

import gi
gi.require_version("Gtk","3.0"); gi.require_version("Gdk","3.0"); gi.require_version("PangoCairo","1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

STATE_FILE=Path.home()/".local/state/central-agentes/mascotes.json"
LOCK_FILE=Path(f"/tmp/central-agentes-escritorio-{os.getuid()}.lock")
APP_DIR=Path(__file__).resolve().parent
DATA_DIR=Path(os.environ.get("CENTRAL_AGENTS_DATA_DIR","/usr/share/central-agents"))
if not (DATA_DIR/"assets/office2d").is_dir():DATA_DIR=APP_DIR
OFFICE_BACKGROUND=DATA_DIR/"assets/office2d/cyber-office-v1.png"
TEAM_SPRITES=DATA_DIR/"assets/office2d/team-sprites-v1.png"
KANBAN_FILE=Path.home()/".local/share/central-agentes/kanban.json"
CONFIG_FILE=Path.home()/".config/central-agentes/estado.json"
ARTIFACT_BASE=Path.home()/".local/share/central-agentes/arquivos"

CSS=b"""
window { background:#151323; color:#f8f8f2; }
.office-top { background:#201a35; border-bottom:2px solid #7c5cff; padding:9px 12px; }
.office-brand { font-size:18px; font-weight:900; color:#ff79c6; }
.office-subtitle { color:#8be9fd; font-size:10px; }
.room-tab { background:#2b2444; border:1px solid #564887; border-radius:9px; padding:8px 12px; }
.room-tab:checked { background:#6246b8; border-color:#bd93f9; color:white; }
.office-side { background:#1b182a; border-left:1px solid #514572; padding:16px; }
.agent-name { font-size:19px; font-weight:900; color:#f8f8f2; }
.agent-role { color:#b9b1d1; font-size:11px; }
.agent-state { background:#2c2642; border-radius:12px; padding:6px 10px; color:#50fa7b; font-weight:bold; }
.info-label { color:#7f75a3; font-size:9px; font-weight:bold; letter-spacing:1px; }
.info-value { color:#e8e4f4; font-size:11px; }
.feed-title { color:#ff79c6; font-size:11px; font-weight:900; letter-spacing:1px; }
.feed-card { background:#242039; border:1px solid #443b69; border-radius:8px; padding:8px; }
.feed-meta { color:#8be9fd; font-size:9px; font-weight:bold; }
.feed-text { color:#ddd8eb; font-size:10px; }
.office-side list, .office-side row { background:transparent; }
.chat-entry { background:#100e19; border:1px solid #6654a3; border-radius:8px; padding:9px; color:white; }
.send-button { background:#ff4fa3; border-radius:8px; color:#160b13; font-weight:bold; padding:9px 14px; }
.focus-button { background:#30294a; border:1px solid #6f5caf; border-radius:8px; padding:8px; }
.office-toast { color:#8be9fd; font-size:10px; }
.hub-title { color:#f8f8f2; font-size:22px; font-weight:900; }
.hub-subtitle { color:#8be9fd; font-size:10px; }
.hub-metric { background:#242039; border:1px solid #514572; border-radius:10px; padding:13px; }
.hub-metric-value { color:#50fa7b; font-size:20px; font-weight:900; }
.hub-section { color:#bd93f9; font-size:11px; font-weight:900; letter-spacing:1px; }
.hub-card { background:#242039; border:1px solid #514572; border-radius:9px; padding:10px; }
.hub-card-title { color:#f8f8f2; font-size:11px; font-weight:bold; }
.hub-card-text { color:#aaa2c4; font-size:9px; }
.hub-column { background:#191625; border:1px solid #3b3455; border-radius:10px; padding:10px; }
.hub-column-title { color:#8be9fd; font-size:11px; font-weight:900; }
.hub-open { background:#30294a; border:1px solid #6654a3; border-radius:7px; padding:6px 10px; }
"""

ROLE_COLORS={"orquestrador":(1,.45,.75),"arquitet":(.55,.45,1),"revisor":(1,.55,.25),
             "security":(1,.35,.35),"devops":(.35,.85,1),"engenheir":(.3,1,.55),"designer":(1,.75,.3)}
STATE_COLORS={"pensando":(1,.72,.2),"digitando":(.25,1,.55),"mensagem":(.3,.85,1),
              "erro":(1,.25,.3),"ocioso":(.55,.55,.7),"offline":(.35,.35,.4)}

def short_num(value):
    value=float(value or 0)
    if value>=1e9:return f"{value/1e9:.1f} bi"
    if value>=1e6:return f"{value/1e6:.1f} mi"
    if value>=1e3:return f"{value/1e3:.1f} mil"
    return str(int(value))

def talk(path,request,timeout=10):
    client=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); client.settimeout(timeout)
    try:
        client.connect(str(path)); client.sendall(json.dumps(request).encode()); client.shutdown(socket.SHUT_WR)
        chunks=[]
        while True:
            data=client.recv(65536)
            if not data:break
            chunks.append(data)
        return json.loads(b"".join(chunks).decode())
    finally:client.close()

class OfficeScene(Gtk.DrawingArea):
    def __init__(self,window):
        super().__init__(); self.window=window; self.set_hexpand(True); self.set_vexpand(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("draw",self.draw); self.connect("button-press-event",self.clicked)
        self.actors={}; self.hitboxes={}; self.board_rect=None; self.flights=[]; self.seen_flights=set(); self.phase=0.; self.last=time.monotonic()
        self.background=GdkPixbuf.Pixbuf.new_from_file(str(OFFICE_BACKGROUND)); self.sprite_sheet=GdkPixbuf.Pixbuf.new_from_file(str(TEAM_SPRITES)); self.render_cache={}
        # 8 FPS somente durante deslocamentos; parado, o heartbeat de 1 s redesenha a sala.
        # Assim três grades cheias não ganham um quarto consumidor constante de CPU.
        GLib.timeout_add(120,self.animate)
    def color_for(self,agent):
        text=(agent.get("name","")+" "+agent.get("role","")).lower()
        return next((color for key,color in ROLE_COLORS.items() if key in text),(.35,.75,1))
    def text(self,cr,value,x,y,size=11,color=(1,1,1),bold=False,width=-1,align=Pango.Alignment.LEFT):
        layout=PangoCairo.create_layout(cr); layout.set_text(str(value),-1); layout.set_alignment(align)
        if width>0:layout.set_width(int(width*Pango.SCALE)); layout.set_ellipsize(Pango.EllipsizeMode.END)
        desc=Pango.FontDescription(f"Sans {'Bold' if bold else ''} {size}"); layout.set_font_description(desc)
        cr.set_source_rgb(*color); cr.move_to(x,y); PangoCairo.show_layout(cr,layout)
    def rounded(self,cr,x,y,w,h,r,color,stroke=None):
        cr.new_path(); cr.arc(x+w-r,y+r,r,-math.pi/2,0); cr.arc(x+w-r,y+h-r,r,0,math.pi/2); cr.arc(x+r,y+h-r,r,math.pi/2,math.pi); cr.arc(x+r,y+r,r,math.pi,math.pi*1.5); cr.close_path(); cr.set_source_rgb(*color); cr.fill_preserve()
        if stroke:cr.set_source_rgb(*stroke); cr.set_line_width(1.5); cr.stroke()
        else:cr.new_path()
    def room_agents(self):return self.window.room_agents()
    def targets(self,w,h,agents):
        # Pontos de circulação alinhados às mesas e à sala de reunião do cenário isométrico.
        anchors=((.20,.43),(.78,.48),(.17,.71),(.35,.82),(.68,.78),(.53,.47),(.47,.61),(.62,.62),(.52,.73),(.29,.57),(.73,.64),(.42,.48))
        return [(w*anchors[i%len(anchors)][0],h*anchors[i%len(anchors)][1]) for i,_agent in enumerate(agents)]
    def animate(self):
        now=time.monotonic(); dt=min(.15,now-self.last); self.last=now; self.phase+=dt
        agents=self.room_agents(); allocation=self.get_allocation(); targets=self.targets(allocation.width,allocation.height,agents)
        alive={a["id"] for a in agents}
        for actor_id in list(self.actors):
            if actor_id not in alive:self.actors.pop(actor_id,None)
        moving=False
        for agent,target in zip(agents,targets):
            actor=self.actors.setdefault(agent["id"],{"x":target[0]+random.randint(-70,70),"y":target[1]+random.randint(-40,40),"tx":target[0],"ty":target[1],"state":agent.get("state"),"pose":"walking","pose_since":now,"facing":1})
            state=agent.get("state","ocioso")
            if actor["state"]!=state:
                actor["state"]=state
                if state in ("mensagem","digitando"):actor["tx"],actor["ty"]=allocation.width*.52,115
                else:actor["tx"],actor["ty"]=target
            elif state not in ("mensagem","digitando"):
                actor["tx"],actor["ty"]=target
            dx,dy=actor["tx"]-actor["x"],actor["ty"]-actor["y"]; dist=math.hypot(dx,dy)
            if dist>1.5:
                speed=min(dist,110*dt); actor["facing"]=1 if dx>=0 else -1; actor["x"]+=dx/dist*speed; actor["y"]+=dy/dist*speed; actor["pose"]="walking"; moving=True
            else:
                new_pose="talking" if state in ("mensagem","digitando") else "sitting"
                if actor.get("pose")!=new_pose:actor["pose"]=new_pose; actor["pose_since"]=now; moving=True
                elif new_pose=="sitting" and now-actor.get("pose_since",now)<.5:moving=True
        for flight in list(self.flights):
            flight["progress"]+=dt/1.15; moving=True
            if flight["progress"]>=1:self.flights.remove(flight)
        if moving:self.queue_draw()
        return True
    def sync_message_flights(self,events):
        agents={a["id"] for a in self.room_agents()}
        for event in events:
            event_id=event.get("id")
            if event_id in self.seen_flights:continue
            self.seen_flights.add(event_id)
            if event.get("kind")=="message" and event.get("from_id") in agents and event.get("to_id") in agents:
                self.flights.append({"id":event_id,"source":event["from_id"],"target":event["to_id"],"progress":0.0})
        if len(self.seen_flights)>500:self.seen_flights=set(list(self.seen_flights)[-300:])
    def sprite_index(self,agent):
        text=(agent.get("name","")+" "+agent.get("role","")).lower()
        if "orquestr" in text:return 0
        if "arquitet" in text:return 1
        if "revisor" in text or "security" in text or "qa" in text:return 3
        if "devops" in text or "infra" in text:return 4
        return 2
    def sprite(self,index):
        key=(index,96,136)
        if key not in self.render_cache:
            cell=self.sprite_sheet.get_width()//5; source=self.sprite_sheet.new_subpixbuf(index*cell,0,cell if index<4 else self.sprite_sheet.get_width()-index*cell,self.sprite_sheet.get_height())
            self.render_cache[key]=source.scale_simple(key[1],key[2],GdkPixbuf.InterpType.NEAREST)
        return self.render_cache[key]
    def draw_walking_legs(self,cr,agent):
        """Pernas articuladas leves: dois segmentos e botas, sem outro atlas em memória."""
        base=self.color_for(agent); pants=tuple(.065+channel*.11 for channel in base); stride=math.sin(self.phase*10)
        for side in (-1,1):
            swing=stride*side; cr.save(); cr.translate(side*11,22); cr.rotate(swing*.42)
            cr.set_source_rgb(*pants); cr.rectangle(-7,0,14,24); cr.fill(); cr.set_source_rgb(*base); cr.rectangle(-7,18,14,3); cr.fill(); cr.translate(0,21); cr.rotate(-swing*.62)
            cr.set_source_rgb(*pants); cr.rectangle(-6,0,12,23); cr.fill(); cr.translate(0,20)
            cr.set_source_rgb(.035,.03,.065); foot_shift=5 if swing>0 else -2; cr.rectangle(-8+foot_shift,0,19,9); cr.fill()
            cr.set_source_rgb(*base); cr.rectangle(-5+foot_shift,1,10,2); cr.fill(); cr.restore()
        # Pequeno brilho no quadril torna a alternância legível mesmo em personagens escuros.
        cr.set_source_rgb(*pants); cr.rectangle(-19,17,38,8); cr.fill(); cr.set_source_rgba(*base,.8); cr.rectangle(-15,20,30,2); cr.fill()
    def draw_person(self,cr,agent,x,y,moving):
        state=agent.get("state","ocioso"); status=STATE_COLORS.get(state,(.55,.55,.7)); actor=self.actors.get(agent["id"],{}); pose=actor.get("pose","sitting")
        bob=(4*abs(math.sin(self.phase*10))) if moving else (math.sin(self.phase*3)*1.4 if pose=="talking" else 0)
        cr.save(); cr.translate(x,y+8); cr.scale(1,.32); cr.set_source_rgba(0,0,0,.42); cr.arc(0,0,31,0,math.tau); cr.fill(); cr.restore()
        pixbuf=self.sprite(self.sprite_index(agent)); cr.save(); cr.translate(x,y-56-bob); cr.scale(actor.get("facing",1),1)
        if pose=="walking":
            cr.rotate(math.sin(self.phase*10)*.045); self.draw_walking_legs(cr,agent)
            # O tronco original permanece fiel à skin; as pernas estáticas do atlas são
            # recortadas e substituídas pelos membros articulados acima.
            cr.rectangle(-48,-68,96,99); cr.clip()
        elif pose=="sitting":
            progress=min(1,(time.monotonic()-actor.get("pose_since",0))/.45); progress=progress*progress*(3-2*progress); cr.scale(1,1-.12*progress)
        Gdk.cairo_set_source_pixbuf(cr,pixbuf,-48,-68); cr.paint(); cr.restore()
        if pose=="sitting" and not moving:
            # Frente discreta da cadeira/mesa cria a leitura de personagem sentado,
            # sem carregar outro atlas de animação na memória.
            self.rounded(cr,x-38,y-35,76,23,6,(.075,.065,.13),(.35,.28,.55))
        pulse=.55+.4*math.sin(self.phase*5); cr.set_source_rgba(*status,pulse); cr.arc(x,y-64-bob,51,0,math.tau); cr.set_line_width(2); cr.stroke()
        label=agent.get("name","Agente"); self.rounded(cr,x-76,y+13,152,37,8,(.055,.045,.10),status); self.text(cr,label,x-70,y+18,10,(.97,.97,1),True,140,Pango.Alignment.CENTER); self.text(cr,state,x-55,y+34,8,status,True,110,Pango.Alignment.CENTER)
        latest=self.window.latest_by_agent.get(agent["id"])
        if latest:
            bubble=latest.get("text",""); age=time.time()-latest.get("ts",0)
            if age<16:
                bx=max(8,min(self.get_allocated_width()-292,x-138)); by=max(145,y-185)
                self.rounded(cr,bx,by,276,58,11,(.97,.97,1),status); self.text(cr,bubble,bx+12,by+10,9,(.10,.08,.18),False,252)
                cr.set_source_rgb(*status); cr.move_to(x-7,by+58); cr.line_to(x+8,by+58); cr.line_to(x,by+69); cr.close_path(); cr.fill()
        self.hitboxes[agent["id"]]=(x-52,y-130,104,182)
    def draw(self,_widget,cr):
        w,h=self.get_allocated_width(),self.get_allocated_height(); self.hitboxes={}
        cache_key=("background",w,h)
        if cache_key not in self.render_cache:self.render_cache={key:value for key,value in self.render_cache.items() if key[0]!="background"}; self.render_cache[cache_key]=self.background.scale_simple(w,h,GdkPixbuf.InterpType.NEAREST)
        Gdk.cairo_set_source_pixbuf(cr,self.render_cache[cache_key],0,0); cr.paint()
        # HUD translúcido sobre o quadro real da sala de reunião.
        agents=self.room_agents(); positions=self.targets(w,h,agents); board_x=max(20,w-400); self.board_rect=(board_x,28,365,105); self.rounded(cr,board_x,28,365,105,12,(.035,.045,.09),(.25,1,.9)); self.text(cr,"PIPELINE OPERACIONAL // AO VIVO",board_x+16,40,11,(.35,1,.9),True); self.text(cr,"CLIQUE PARA ABRIR O PROJECT HUB",board_x+16,118,7,(.55,.7,.9),True)
        states={};
        for a in agents:states[a.get("state","ocioso")]=states.get(a.get("state","ocioso"),0)+1
        columns=[("BACKLOG",len(agents)),("FAZENDO",states.get("pensando",0)+states.get("digitando",0)),("REVISÃO",states.get("mensagem",0)),("OK",states.get("ocioso",0))]
        for i,(label,count) in enumerate(columns):
            x=board_x+14+i*85; self.rounded(cr,x,67,76,48,6,(.11,.14,.24)); self.text(cr,label,x+5,73,7,(.7,.72,.9),True,66,Pango.Alignment.CENTER); self.text(cr,count,x+5,89,15,(1,.55,.8),True,66,Pango.Alignment.CENTER)
        # Personagens reais caminham sobre o cenário; o mobiliário permanece no bitmap.
        for agent,(tx,ty) in zip(agents,positions):
            actor=self.actors.get(agent["id"],{"x":tx,"y":ty}); moving=math.hypot(actor.get("tx",tx)-actor["x"],actor.get("ty",ty)-actor["y"])>2; self.draw_person(cr,agent,actor["x"],actor["y"],moving)
        # Mensagens reais cruzam a sala como envelopes luminosos entre remetente e destino.
        for flight in self.flights:
            source=self.actors.get(flight["source"]); target=self.actors.get(flight["target"])
            if not source or not target:continue
            p=flight["progress"]; x=source["x"]+(target["x"]-source["x"])*p; y=source["y"]+(target["y"]-source["y"])*p-70-math.sin(p*math.pi)*90
            cr.set_source_rgba(.55,.95,1,.35); cr.arc(x,y,18,0,math.tau); cr.fill(); self.rounded(cr,x-11,y-8,22,16,3,(.95,.97,1),(.35,1,.95)); cr.set_source_rgb(.35,.18,.65); cr.move_to(x-10,y-7); cr.line_to(x,y+1); cr.line_to(x+10,y-7); cr.stroke()
        if not agents:self.text(cr,"Esta sala ainda não tem agentes visíveis",60,210,18,(.65,.6,.8),True)
        return False
    def clicked(self,_widget,event):
        if event.button!=1:return False
        if self.board_rect:
            x,y,w,h=self.board_rect
            if x<=event.x<=x+w and y<=event.y<=y+h:self.window.open_project_hub(); return True
        for agent_id,(x,y,w,h) in self.hitboxes.items():
            if x<=event.x<=x+w and y<=event.y<=y+h:
                self.window.select_agent(agent_id)
                if event.type==Gdk.EventType._2BUTTON_PRESS:self.window.focus_agent()
                return True
        return False

class OfficeWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Central de Agentes · Escritório 2D"); self.set_default_size(1380,840); self.set_resizable(True)
        self.state={"panels":[],"agents":[]}; self.panel_id=None; self.selected_id=None; self.room_buttons={}; self.busy=False; self.changing_room=False; self.scene_signature=None
        self.known_events=set(); self.latest_by_agent={}; self.visible_events=[]
        root=Gtk.Box(orientation=Gtk.Orientation.VERTICAL); self.add(root)
        top=Gtk.Box(spacing=8); top.get_style_context().add_class("office-top"); brand=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0)
        title=Gtk.Label(label="PIXEL OPS // ESCRITÓRIO 2D",xalign=0); title.get_style_context().add_class("office-brand"); self.subtitle=Gtk.Label(label="Conectando à Central…",xalign=0); self.subtitle.get_style_context().add_class("office-subtitle"); brand.pack_start(title,False,False,0); brand.pack_start(self.subtitle,False,False,0); top.pack_start(brand,False,False,10)
        self.rooms=Gtk.Box(spacing=6); top.pack_start(self.rooms,True,True,12)
        close=Gtk.Button(label="Fechar visualização"); close.connect("clicked",lambda *_:self.destroy())
        self.size_button=Gtk.Button(label="□ Maximizar"); self.size_button.connect("clicked",self.toggle_window_size)
        minimize=Gtk.Button(label="— Minimizar"); minimize.connect("clicked",lambda *_:self.iconify())
        top.pack_end(close,False,False,0); top.pack_end(self.size_button,False,False,0); top.pack_end(minimize,False,False,0); root.pack_start(top,False,False,0)
        body=Gtk.Box(); self.scene=OfficeScene(self); body.pack_start(self.scene,True,True,0); self.side=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8); self.side.set_size_request(390,-1); self.side.get_style_context().add_class("office-side"); body.pack_end(self.side,False,False,0); root.pack_start(body,True,True,0)
        self.agent_name=Gtk.Label(label="Selecione um agente",xalign=0); self.agent_name.set_line_wrap(True); self.agent_name.get_style_context().add_class("agent-name"); self.agent_role=Gtk.Label(xalign=0); self.agent_role.set_line_wrap(True); self.agent_role.get_style_context().add_class("agent-role"); self.agent_state=Gtk.Label(label="—",xalign=0); self.agent_state.get_style_context().add_class("agent-state")
        self.side.pack_start(self.agent_name,False,False,0); self.side.pack_start(self.agent_role,False,False,0); self.side.pack_start(self.agent_state,False,False,0)
        self.info={}
        for key,label in (("agent","PROVEDOR"),("model","MODELO"),("account","CONTA"),("tokens","TOKENS LOCAIS"),("branch","WORKTREE / BRANCH")):
            caption=Gtk.Label(label=label,xalign=0); caption.get_style_context().add_class("info-label"); value=Gtk.Label(xalign=0); value.set_line_wrap(True); value.set_lines(2); value.set_ellipsize(Pango.EllipsizeMode.MIDDLE); value.get_style_context().add_class("info-value"); self.side.pack_start(caption,False,False,0); self.side.pack_start(value,False,False,0); self.info[key]=value
        feed_header=Gtk.Label(label="ATIVIDADE DA SALA // TEMPO REAL",xalign=0); feed_header.get_style_context().add_class("feed-title"); self.side.pack_start(feed_header,False,False,4)
        self.feed=Gtk.ListBox(); self.feed.set_selection_mode(Gtk.SelectionMode.NONE)
        feed_scroll=Gtk.ScrolledWindow(); feed_scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); feed_scroll.set_min_content_height(180); feed_scroll.add(self.feed); self.side.pack_start(feed_scroll,True,True,0); self.feed_scroll=feed_scroll
        self.side.pack_start(Gtk.Separator(),False,False,6); chat_label=Gtk.Label(label="CONVERSAR COM ESTE AGENTE",xalign=0); chat_label.get_style_context().add_class("info-label"); self.side.pack_start(chat_label,False,False,0)
        self.message=Gtk.Entry(); self.message.set_placeholder_text("Digite uma orientação…"); self.message.get_style_context().add_class("chat-entry"); self.message.connect("activate",lambda *_:self.send_message()); self.side.pack_start(self.message,False,False,0)
        actions=Gtk.Box(spacing=7); send=Gtk.Button(label="Enviar mensagem"); send.get_style_context().add_class("send-button"); send.connect("clicked",lambda *_:self.send_message()); focus=Gtk.Button(label="Abrir terminal"); focus.get_style_context().add_class("focus-button"); focus.connect("clicked",lambda *_:self.focus_agent()); actions.pack_start(send,True,True,0); actions.pack_start(focus,False,False,0); self.side.pack_start(actions,False,False,0)
        self.toast=Gtk.Label(xalign=0); self.toast.set_line_wrap(True); self.toast.get_style_context().add_class("office-toast"); self.side.pack_end(self.toast,False,False,4)
        self.connect("window-state-event",self.window_state_changed); self.connect("destroy",lambda *_:Gtk.main_quit()); GLib.timeout_add_seconds(1,self.refresh); self.refresh(); self.rebuild_feed(); self.show_all()
    def window_state_changed(self,_window,event):
        maximized=bool(event.new_window_state & Gdk.WindowState.MAXIMIZED)
        self.size_button.set_label("❐ Restaurar" if maximized else "□ Maximizar")
        return False
    def toggle_window_size(self,_button=None):
        window=self.get_window(); maximized=bool(window and window.get_state() & Gdk.WindowState.MAXIMIZED)
        if maximized:self.unmaximize()
        else:self.maximize()
    def read_state(self):
        try:return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError,ValueError):return {"panels":[],"agents":[],"heartbeat":0}
    def room_agents(self):return [a for a in self.state.get("agents",[]) if a.get("panel")==self.panel_id and a.get("status")!="encerrado"]
    def ingest_events(self,events):
        added=False; initial=not self.known_events
        for event in events:
            event_id=event.get("id")
            if not event_id or event_id in self.known_events:continue
            self.known_events.add(event_id); added=True
            if event.get("kind") in ("output","message") and event.get("from_id") not in ("","user"):
                self.latest_by_agent[event["from_id"]]=event
                GLib.timeout_add_seconds(16,lambda:self.scene.queue_draw() or False)
        self.visible_events=[event for event in events if event.get("panel")==self.panel_id][-80:]
        if initial:self.scene.seen_flights.update(event.get("id") for event in self.visible_events if event.get("id"))
        self.scene.sync_message_flights(self.visible_events)
        if added:self.rebuild_feed()
    def rebuild_feed(self):
        for child in list(self.feed.get_children()):self.feed.remove(child)
        if not self.visible_events:
            empty=Gtk.Label(label="Aguardando a próxima atividade da equipe…",xalign=0); empty.set_margin_top(12); empty.set_margin_start(8); empty.get_style_context().add_class("feed-text"); row=Gtk.ListBoxRow(); row.add(empty); self.feed.add(row)
        for event in self.visible_events[-35:]:
            card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3); card.get_style_context().add_class("feed-card")
            destination=f"  →  {event.get('to_name')}" if event.get("to_name") else ""
            stamp=time.strftime("%H:%M:%S",time.localtime(event.get("ts",time.time())))
            meta=Gtk.Label(label=f"{stamp}  ·  {event.get('from_name','Agente')}{destination}",xalign=0); meta.set_ellipsize(Pango.EllipsizeMode.END); meta.get_style_context().add_class("feed-meta")
            text_label=Gtk.Label(label=event.get("text",""),xalign=0); text_label.set_line_wrap(True); text_label.set_lines(3); text_label.set_ellipsize(Pango.EllipsizeMode.END); text_label.get_style_context().add_class("feed-text")
            card.pack_start(meta,False,False,0); card.pack_start(text_label,False,False,0); row=Gtk.ListBoxRow(); row.add(card); self.feed.add(row)
        self.feed.show_all()
        adjustment=self.feed_scroll.get_vadjustment(); GLib.idle_add(lambda:adjustment.set_value(adjustment.get_upper()) or False)
    def refresh(self):
        new=self.read_state(); changed=json.dumps(new.get("panels",[]),sort_keys=True)!=json.dumps(self.state.get("panels",[]),sort_keys=True); self.state=new
        panels=new.get("panels",[])
        if not self.panel_id or not any(p.get("id")==self.panel_id for p in panels):self.panel_id=panels[0].get("id") if panels else None; changed=True
        if changed:self.rebuild_rooms()
        self.ingest_events(new.get("events",[]))
        if self.panel_id and not self.selected_id:
            leader=next((a for a in self.room_agents() if not a.get("parent") and "orquestr" in a.get("name","").lower()),None)
            if leader:self.select_agent(leader["id"],redraw=False)
        heartbeat=time.time()-new.get("heartbeat",0); total=len([a for a in new.get("agents",[]) if a.get("status")!="encerrado"]); self.subtitle.set_text(f"{len(panels)} salas · {total} agentes conectados" if heartbeat<4 else "Central sem atualização")
        if self.selected_id:self.select_agent(self.selected_id,redraw=False)
        # O estado continua sendo lido a cada segundo, mas o cenário grande só é
        # repintado quando algo visível muda. Em repouso o escritório custa quase zero.
        signature=tuple((a.get("id"),a.get("panel"),a.get("status"),a.get("state"),a.get("detail")) for a in new.get("agents",[]))
        signature+=tuple(event.get("id") for event in self.visible_events[-8:])
        signature+=(self.panel_id,)
        if signature!=self.scene_signature:
            self.scene_signature=signature; self.scene.queue_draw()
        return True
    def rebuild_rooms(self):
        for child in list(self.rooms.get_children()):self.rooms.remove(child)
        self.room_buttons={}
        for panel in self.state.get("panels",[]):
            button=Gtk.ToggleButton(label=f"{panel.get('project','Projeto')}  ·  {panel.get('alive',0)} agentes"); button.get_style_context().add_class("room-tab"); button.set_active(panel.get("id")==self.panel_id); button.connect("clicked",self.change_room,panel.get("id")); self.rooms.pack_start(button,False,False,0); self.room_buttons[panel.get("id")]=button
        self.rooms.show_all()
    def change_room(self,button,panel_id):
        if self.changing_room:return
        if not button.get_active():
            self.changing_room=True; button.set_active(True); self.changing_room=False; return
        self.changing_room=True
        self.panel_id=panel_id; self.selected_id=None
        for pid,other in self.room_buttons.items():
            if pid!=panel_id:other.set_active(False)
        self.changing_room=False
        self.visible_events=[event for event in self.state.get("events",[]) if event.get("panel")==self.panel_id][-80:]; self.rebuild_feed()
        leader=next((a for a in self.room_agents() if not a.get("parent") and "orquestr" in a.get("name","").lower()),None)
        if leader:self.select_agent(leader["id"])
        else:self.agent_name.set_text("Selecione um agente")
        self.scene.queue_draw()
    def local_project_details(self):
        """Compatibilidade com Centrais já abertas antes do Project Hub existir."""
        panel=next((item for item in self.state.get("panels",[]) if item.get("id")==self.panel_id),{})
        try:config=json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError,ValueError):config={}
        projects=config.get("projects",[]); project=next((item for item in projects if item.get("id")==panel.get("project_id")),None)
        if not project:project=next((item for item in projects if item.get("name")==panel.get("project")),{})
        project_id=panel.get("project_id") or project.get("id",""); name=panel.get("project") or project.get("name","Projeto")
        folders=panel.get("folders") or project.get("folders") or [panel.get("directory","")]
        try:kanban=json.loads(KANBAN_FILE.read_text(encoding="utf-8"))
        except (OSError,ValueError):kanban={}
        area=kanban.get("projects",{}).get(project_id,{}); pipeline_id=area.get("active_pipeline","default"); pipeline=area.get("pipelines",{}).get(pipeline_id,{})
        slug=(re.sub(r"[^a-zA-Z0-9_-]+","-",name).strip("-")[:40] or "repo")
        artifact_folder=ARTIFACT_BASE/f"{slug}-{project_id}"/str(self.panel_id); files=[]
        if artifact_folder.is_dir():
            try:
                paths=sorted((path for path in artifact_folder.rglob("*") if path.is_file()),key=lambda path:path.stat().st_mtime,reverse=True)[:200]
                for path in paths:
                    stat=path.stat(); relative=path.relative_to(artifact_folder); files.append({"name":path.name,"path":str(path),"owner":relative.parts[0] if len(relative.parts)>1 else "Sessão","size":stat.st_size,"modified":stat.st_mtime,"extension":path.suffix.lower()})
            except OSError:pass
        agents=[{"id":agent.get("id"),"name":agent.get("name"),"role":agent.get("role"),"agent":agent.get("agent"),"account":agent.get("account"),"model":agent.get("model") or "automático","status":agent.get("status"),"branch":agent.get("branch","")} for agent in self.room_agents()]
        return {"ok":True,"project":{"id":project_id,"name":name,"folders":folders,"session_id":self.panel_id,
            "session_name":panel.get("title","Sessão"),"cycle_left":panel.get("cycle_left",0),"artifact_folder":str(artifact_folder),
            "objective":"","policy":"","cycle_minutes":0,"compact":True,"context_file":""},
            "pipeline":{"id":pipeline_id,"name":pipeline.get("name","Fluxo padrão"),"tasks":pipeline.get("tasks",[])},"files":files,"agents":agents}
    @staticmethod
    def open_path(path):
        try:subprocess.Popen(["xdg-open",str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        except OSError:pass
    @staticmethod
    def scroll_page(child,horizontal=False):
        scroll=Gtk.ScrolledWindow(); scroll.set_policy(Gtk.PolicyType.AUTOMATIC if horizontal else Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); scroll.add(child); return scroll
    def hub_label(self,text,style="hub-card-text",wrap=True):
        label=Gtk.Label(label=str(text or "—"),xalign=0); label.set_line_wrap(wrap); label.set_selectable(True); label.get_style_context().add_class(style); return label
    def populate_project_hub(self,holder,result):
        for child in list(holder.get_children()):holder.remove(child)
        if not result.get("ok"):
            holder.pack_start(self.hub_label(result.get("error","Não foi possível carregar o projeto."),"hub-card-title"),False,False,20); holder.show_all(); return False
        project=result.get("project",{}); tasks=result.get("pipeline",{}).get("tasks",[]); files=result.get("files",[]); agents=result.get("agents",[])
        notebook=Gtk.Notebook(); holder.pack_start(notebook,True,True,0)
        # Visão geral
        overview=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14,margin=18); metrics=Gtk.Box(spacing=10)
        for value,caption in ((len(agents),"agentes"),(len([task for task in tasks if task.get('stage')!='done']),"demandas abertas"),(len(files),"arquivos"),(f"{max(0,int(project.get('cycle_left',0)))//60} min","ciclo restante")):
            card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4); card.set_hexpand(True); card.get_style_context().add_class("hub-metric"); card.pack_start(self.hub_label(value,"hub-metric-value"),False,False,0); card.pack_start(self.hub_label(caption),False,False,0); metrics.pack_start(card,True,True,0)
        overview.pack_start(metrics,False,False,0); overview.pack_start(self.hub_label("OBJETIVO E OPERAÇÃO","hub-section"),False,False,0); overview.pack_start(self.hub_label(project.get("objective") or "Objetivo informado diretamente ao Orquestrador."),False,False,0)
        overview.pack_start(self.hub_label(f"Sessão: {project.get('session_name','Sessão')}  ·  Política: {project.get('policy') or 'configuração atual'}  ·  Comunicação compacta: {'sim' if project.get('compact') else 'não'}"),False,False,0)
        overview.pack_start(self.hub_label("PASTAS DO AMBIENTE","hub-section"),False,False,0)
        for folder in project.get("folders",[]):overview.pack_start(self.hub_label(folder),False,False,0)
        if project.get("context_file"):overview.pack_start(self.hub_label(f"Contexto persistente: {project['context_file']}"),False,False,0)
        notebook.append_page(self.scroll_page(overview),Gtk.Label(label="Visão geral"))
        # Pipeline
        board=Gtk.Box(spacing=12,margin=14); stages=(("backlog","BACKLOG"),("ready","PRONTO"),("doing","EM ANDAMENTO"),("review","REVISÃO"),("done","CONCLUÍDO"))
        for stage_id,title in stages:
            column=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8); column.set_size_request(235,-1); column.get_style_context().add_class("hub-column"); matches=[task for task in tasks if task.get("stage","backlog")==stage_id]; column.pack_start(self.hub_label(f"{title}   {len(matches)}","hub-column-title"),False,False,0)
            for task in matches:
                card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); card.get_style_context().add_class("hub-card"); card.pack_start(self.hub_label(task.get("title","Sem título"),"hub-card-title"),False,False,0); card.pack_start(self.hub_label(task.get("description","")),False,False,0); card.pack_start(self.hub_label(f"● {task.get('assignee') or 'Sem responsável'}  ·  {task.get('id','')}"),False,False,0); column.pack_start(card,False,False,0)
            board.pack_start(column,False,False,0)
        notebook.append_page(self.scroll_page(board,True),Gtk.Label(label=f"Pipeline · {len(tasks)}"))
        # Arquivos
        file_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=7,margin=14); file_box.pack_start(self.hub_label(f"REPOSITÓRIO DA SESSÃO  ·  {project.get('artifact_folder','')}","hub-section"),False,False,0)
        if not files:file_box.pack_start(self.hub_label("Nenhuma entrega publicada nesta sessão."),False,False,12)
        for item in files:
            row=Gtk.Box(spacing=10); row.get_style_context().add_class("hub-card"); icon=Gtk.Label(label="▧"); name_box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2); name_box.pack_start(self.hub_label(item.get("name"),"hub-card-title"),False,False,0); name_box.pack_start(self.hub_label(f"{item.get('owner','Sessão')}  ·  {int(item.get('size',0))/1024:.1f} KB  ·  {item.get('path','')}"),False,False,0); open_button=Gtk.Button(label="Abrir"); open_button.get_style_context().add_class("hub-open"); open_button.connect("clicked",lambda _button,path=item.get("path",""):self.open_path(path)); row.pack_start(icon,False,False,0); row.pack_start(name_box,True,True,0); row.pack_end(open_button,False,False,0); file_box.pack_start(row,False,False,0)
        notebook.append_page(self.scroll_page(file_box),Gtk.Label(label=f"Arquivos · {len(files)}"))
        # Equipe
        team=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,margin=14)
        for agent in agents:
            row=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3); row.get_style_context().add_class("hub-card"); row.pack_start(self.hub_label(f"{agent.get('name')}  ·  {agent.get('status','ativo').upper()}","hub-card-title"),False,False,0); row.pack_start(self.hub_label(f"{agent.get('role')}  ·  {agent.get('agent','').upper()} / {agent.get('model')}  ·  conta {agent.get('account')}"),False,False,0); row.pack_start(self.hub_label(agent.get("branch") or "Sem branch isolada"),False,False,0); team.pack_start(row,False,False,0)
        notebook.append_page(self.scroll_page(team),Gtk.Label(label=f"Equipe · {len(agents)}")); holder.show_all(); return False
    def open_project_hub(self):
        panel=next((item for item in self.state.get("panels",[]) if item.get("id")==self.panel_id),{})
        dialog=Gtk.Dialog(title=f"Project Hub · {panel.get('project','Projeto')}",transient_for=self,modal=True,destroy_with_parent=True); dialog.set_default_size(1240,780); dialog.add_button("Fechar",Gtk.ResponseType.CLOSE); dialog.connect("response",lambda widget,_response:widget.destroy())
        content=dialog.get_content_area(); header=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3,margin=16); header.pack_start(self.hub_label(panel.get("project","Projeto"),"hub-title"),False,False,0); header.pack_start(self.hub_label("Visão operacional completa da sala · carregada somente ao abrir","hub-subtitle"),False,False,0); content.pack_start(header,False,False,0); holder=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,margin=8); spinner=Gtk.Spinner(); spinner.start(); holder.pack_start(spinner,True,False,30); content.pack_start(holder,True,True,0); dialog.show_all()
        path=Path(self.state.get("socket",f"/tmp/central-agentes-{os.getuid()}.sock"))
        def load():
            try:result=talk(path,{"action":"project_details","panel":self.panel_id},timeout=12)
            except (OSError,ValueError):result={"ok":False}
            if not result.get("ok"):result=self.local_project_details()
            GLib.idle_add(self.populate_project_hub,holder,result)
        threading.Thread(target=load,daemon=True).start()
    def select_agent(self,agent_id,redraw=True):
        agent=next((a for a in self.state.get("agents",[]) if a.get("id")==agent_id),None)
        if not agent:return
        self.selected_id=agent_id; self.agent_name.set_text(agent.get("name","Agente")); self.agent_role.set_text(agent.get("role","")); self.agent_state.set_text(f"● {agent.get('state','ocioso').upper()}  {agent.get('detail','')}")
        self.info["agent"].set_text(agent.get("agent","").upper()); self.info["model"].set_text(agent.get("model") or "automático"); self.info["account"].set_text(agent.get("account","") ); self.info["tokens"].set_text(f"{short_num(agent.get('tokens'))} · {agent.get('tokens_note','')}"); self.info["branch"].set_text(agent.get("branch") or agent.get("cwd",''));
        if redraw:self.scene.queue_draw()
    def selected(self):return next((a for a in self.state.get("agents",[]) if a.get("id")==self.selected_id),None)
    def request(self,payload,success):
        if self.busy:return
        self.busy=True; self.toast.set_text("Falando com a Central…"); path=Path(self.state.get("socket",f"/tmp/central-agentes-{os.getuid()}.sock"))
        def work():
            try:result=talk(path,payload)
            except (OSError,ValueError) as error:result={"ok":False,"error":str(error)}
            GLib.idle_add(done,result)
        def done(result):self.busy=False; self.toast.set_text(success if result.get("ok") else f"Não foi possível: {result.get('error','erro')}"); return False
        threading.Thread(target=work,daemon=True).start()
    def send_message(self):
        agent=self.selected(); message=self.message.get_text().strip()
        if not agent or not message:self.toast.set_text("Selecione um agente e escreva a mensagem."); return
        self.request({"action":"send","panel":agent["panel"],"to":[agent["id"]],"message":message},f"Mensagem entregue a {agent['name']}"); self.message.set_text("")
    def focus_agent(self):
        agent=self.selected()
        if agent:self.request({"action":"focus","panel":agent["panel"],"parent":agent["id"],"agent":agent["id"]},"Terminal trazido para frente")

def main():
    lock=open(LOCK_FILE,"w")
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return 0
    css=Gtk.CssProvider(); css.load_from_data(CSS); Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window=OfficeWindow(); GLib.idle_add(lambda:(window.maximize(),False)[1])
    try:Gtk.main()
    except KeyboardInterrupt:pass
    return 0

if __name__=="__main__":raise SystemExit(main())
