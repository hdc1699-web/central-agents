#!/usr/bin/env python3
"""Escritório 2D leve: visualiza e conversa com agentes sem duplicar seus processos."""
from __future__ import annotations

import fcntl, json, math, os, random, socket, threading, time
from pathlib import Path

import gi
gi.require_version("Gtk","3.0"); gi.require_version("Gdk","3.0"); gi.require_version("PangoCairo","1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

STATE_FILE=Path.home()/".local/state/central-agentes/mascotes.json"
LOCK_FILE=Path(f"/tmp/central-agentes-escritorio-{os.getuid()}.lock")
APP_DIR=Path(__file__).resolve().parent
OFFICE_BACKGROUND=APP_DIR/"assets/office2d/cyber-office-v1.png"
TEAM_SPRITES=APP_DIR/"assets/office2d/team-sprites-v1.png"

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
.chat-entry { background:#100e19; border:1px solid #6654a3; border-radius:8px; padding:9px; color:white; }
.send-button { background:#ff4fa3; border-radius:8px; color:#160b13; font-weight:bold; padding:9px 14px; }
.focus-button { background:#30294a; border:1px solid #6f5caf; border-radius:8px; padding:8px; }
.office-toast { color:#8be9fd; font-size:10px; }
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
        self.actors={}; self.hitboxes={}; self.phase=0.; self.last=time.monotonic()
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
            actor=self.actors.setdefault(agent["id"],{"x":target[0]+random.randint(-70,70),"y":target[1]+random.randint(-40,40),"tx":target[0],"ty":target[1],"state":agent.get("state")})
            state=agent.get("state","ocioso")
            if actor["state"]!=state:
                actor["state"]=state
                if state in ("mensagem","digitando"):actor["tx"],actor["ty"]=allocation.width*.52,115
                else:actor["tx"],actor["ty"]=target
            elif state not in ("mensagem","digitando"):
                actor["tx"],actor["ty"]=target
            dx,dy=actor["tx"]-actor["x"],actor["ty"]-actor["y"]; dist=math.hypot(dx,dy)
            if dist>1.5:
                speed=min(dist,110*dt); actor["x"]+=dx/dist*speed; actor["y"]+=dy/dist*speed; moving=True
        if moving:self.queue_draw()
        return True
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
    def draw_person(self,cr,agent,x,y,moving):
        state=agent.get("state","ocioso"); status=STATE_COLORS.get(state,(.55,.55,.7)); bob=(3*abs(math.sin(self.phase*8))) if moving else math.sin(self.phase*2)*1.2
        cr.save(); cr.translate(x,y+8); cr.scale(1,.32); cr.set_source_rgba(0,0,0,.42); cr.arc(0,0,31,0,math.tau); cr.fill(); cr.restore()
        pixbuf=self.sprite(self.sprite_index(agent)); Gdk.cairo_set_source_pixbuf(cr,pixbuf,x-48,y-124-bob); cr.paint()
        pulse=.55+.4*math.sin(self.phase*5); cr.set_source_rgba(*status,pulse); cr.arc(x,y-64-bob,51,0,math.tau); cr.set_line_width(2); cr.stroke()
        label=agent.get("name","Agente"); self.rounded(cr,x-76,y+13,152,37,8,(.055,.045,.10),status); self.text(cr,label,x-70,y+18,10,(.97,.97,1),True,140,Pango.Alignment.CENTER); self.text(cr,state,x-55,y+34,8,status,True,110,Pango.Alignment.CENTER)
        if state in ("mensagem","digitando"):
            self.rounded(cr,x+35,y-130,86,30,10,(.96,.96,1),status); self.text(cr,"falando…",x+42,y-122,9,(.12,.09,.2),True,72,Pango.Alignment.CENTER)
        self.hitboxes[agent["id"]]=(x-52,y-130,104,182)
    def draw(self,_widget,cr):
        w,h=self.get_allocated_width(),self.get_allocated_height(); self.hitboxes={}
        cache_key=("background",w,h)
        if cache_key not in self.render_cache:self.render_cache={key:value for key,value in self.render_cache.items() if key[0]!="background"}; self.render_cache[cache_key]=self.background.scale_simple(w,h,GdkPixbuf.InterpType.NEAREST)
        Gdk.cairo_set_source_pixbuf(cr,self.render_cache[cache_key],0,0); cr.paint()
        # HUD translúcido sobre o quadro real da sala de reunião.
        agents=self.room_agents(); positions=self.targets(w,h,agents); board_x=max(20,w-400); self.rounded(cr,board_x,28,365,105,12,(.035,.045,.09),(.25,1,.9)); self.text(cr,"PIPELINE OPERACIONAL // AO VIVO",board_x+16,40,11,(.35,1,.9),True)
        states={};
        for a in agents:states[a.get("state","ocioso")]=states.get(a.get("state","ocioso"),0)+1
        columns=[("BACKLOG",len(agents)),("FAZENDO",states.get("pensando",0)+states.get("digitando",0)),("REVISÃO",states.get("mensagem",0)),("OK",states.get("ocioso",0))]
        for i,(label,count) in enumerate(columns):
            x=board_x+14+i*85; self.rounded(cr,x,67,76,48,6,(.11,.14,.24)); self.text(cr,label,x+5,73,7,(.7,.72,.9),True,66,Pango.Alignment.CENTER); self.text(cr,count,x+5,89,15,(1,.55,.8),True,66,Pango.Alignment.CENTER)
        # Personagens reais caminham sobre o cenário; o mobiliário permanece no bitmap.
        for agent,(tx,ty) in zip(agents,positions):
            actor=self.actors.get(agent["id"],{"x":tx,"y":ty}); moving=math.hypot(actor.get("tx",tx)-actor["x"],actor.get("ty",ty)-actor["y"])>2; self.draw_person(cr,agent,actor["x"],actor["y"],moving)
        if not agents:self.text(cr,"Esta sala ainda não tem agentes visíveis",60,210,18,(.65,.6,.8),True)
        return False
    def clicked(self,_widget,event):
        if event.button!=1:return False
        for agent_id,(x,y,w,h) in self.hitboxes.items():
            if x<=event.x<=x+w and y<=event.y<=y+h:
                self.window.select_agent(agent_id)
                if event.type==Gdk.EventType._2BUTTON_PRESS:self.window.focus_agent()
                return True
        return False

class OfficeWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Central de Agentes · Escritório 2D"); self.set_default_size(1380,840); self.maximize()
        self.state={"panels":[],"agents":[]}; self.panel_id=None; self.selected_id=None; self.room_buttons={}; self.busy=False; self.changing_room=False; self.scene_signature=None
        root=Gtk.Box(orientation=Gtk.Orientation.VERTICAL); self.add(root)
        top=Gtk.Box(spacing=8); top.get_style_context().add_class("office-top"); brand=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=0)
        title=Gtk.Label(label="PIXEL OPS // ESCRITÓRIO 2D",xalign=0); title.get_style_context().add_class("office-brand"); self.subtitle=Gtk.Label(label="Conectando à Central…",xalign=0); self.subtitle.get_style_context().add_class("office-subtitle"); brand.pack_start(title,False,False,0); brand.pack_start(self.subtitle,False,False,0); top.pack_start(brand,False,False,10)
        self.rooms=Gtk.Box(spacing=6); top.pack_start(self.rooms,True,True,12); close=Gtk.Button(label="Fechar visualização"); close.connect("clicked",lambda *_:self.destroy()); top.pack_end(close,False,False,0); root.pack_start(top,False,False,0)
        body=Gtk.Box(); self.scene=OfficeScene(self); body.pack_start(self.scene,True,True,0); self.side=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10); self.side.set_size_request(310,-1); self.side.get_style_context().add_class("office-side"); body.pack_end(self.side,False,False,0); root.pack_start(body,True,True,0)
        self.agent_name=Gtk.Label(label="Selecione um agente",xalign=0); self.agent_name.set_line_wrap(True); self.agent_name.get_style_context().add_class("agent-name"); self.agent_role=Gtk.Label(xalign=0); self.agent_role.set_line_wrap(True); self.agent_role.get_style_context().add_class("agent-role"); self.agent_state=Gtk.Label(label="—",xalign=0); self.agent_state.get_style_context().add_class("agent-state")
        self.side.pack_start(self.agent_name,False,False,0); self.side.pack_start(self.agent_role,False,False,0); self.side.pack_start(self.agent_state,False,False,0)
        self.info={}
        for key,label in (("agent","PROVEDOR"),("model","MODELO"),("account","CONTA"),("tokens","TOKENS LOCAIS"),("branch","WORKTREE / BRANCH")):
            caption=Gtk.Label(label=label,xalign=0); caption.get_style_context().add_class("info-label"); value=Gtk.Label(xalign=0); value.set_line_wrap(True); value.set_lines(2); value.set_ellipsize(Pango.EllipsizeMode.MIDDLE); value.get_style_context().add_class("info-value"); self.side.pack_start(caption,False,False,0); self.side.pack_start(value,False,False,0); self.info[key]=value
        self.side.pack_start(Gtk.Separator(),False,False,6); chat_label=Gtk.Label(label="CONVERSAR COM ESTE AGENTE",xalign=0); chat_label.get_style_context().add_class("info-label"); self.side.pack_start(chat_label,False,False,0)
        self.message=Gtk.Entry(); self.message.set_placeholder_text("Digite uma orientação…"); self.message.get_style_context().add_class("chat-entry"); self.message.connect("activate",lambda *_:self.send_message()); self.side.pack_start(self.message,False,False,0)
        actions=Gtk.Box(spacing=7); send=Gtk.Button(label="Enviar mensagem"); send.get_style_context().add_class("send-button"); send.connect("clicked",lambda *_:self.send_message()); focus=Gtk.Button(label="Abrir terminal"); focus.get_style_context().add_class("focus-button"); focus.connect("clicked",lambda *_:self.focus_agent()); actions.pack_start(send,True,True,0); actions.pack_start(focus,False,False,0); self.side.pack_start(actions,False,False,0)
        self.toast=Gtk.Label(xalign=0); self.toast.set_line_wrap(True); self.toast.get_style_context().add_class("office-toast"); self.side.pack_end(self.toast,False,False,4)
        self.connect("destroy",lambda *_:Gtk.main_quit()); GLib.timeout_add_seconds(1,self.refresh); self.refresh(); self.show_all()
    def read_state(self):
        try:return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError,ValueError):return {"panels":[],"agents":[],"heartbeat":0}
    def room_agents(self):return [a for a in self.state.get("agents",[]) if a.get("panel")==self.panel_id and a.get("status")!="encerrado"]
    def refresh(self):
        new=self.read_state(); changed=json.dumps(new.get("panels",[]),sort_keys=True)!=json.dumps(self.state.get("panels",[]),sort_keys=True); self.state=new
        panels=new.get("panels",[])
        if not self.panel_id or not any(p.get("id")==self.panel_id for p in panels):self.panel_id=panels[0].get("id") if panels else None; changed=True
        if changed:self.rebuild_rooms()
        if self.panel_id and not self.selected_id:
            leader=next((a for a in self.room_agents() if not a.get("parent") and "orquestr" in a.get("name","").lower()),None)
            if leader:self.select_agent(leader["id"],redraw=False)
        heartbeat=time.time()-new.get("heartbeat",0); total=len([a for a in new.get("agents",[]) if a.get("status")!="encerrado"]); self.subtitle.set_text(f"{len(panels)} salas · {total} agentes conectados" if heartbeat<4 else "Central sem atualização")
        if self.selected_id:self.select_agent(self.selected_id,redraw=False)
        # O estado continua sendo lido a cada segundo, mas o cenário grande só é
        # repintado quando algo visível muda. Em repouso o escritório custa quase zero.
        signature=tuple((a.get("id"),a.get("panel"),a.get("status"),a.get("state"),a.get("detail")) for a in new.get("agents",[]))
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
        leader=next((a for a in self.room_agents() if not a.get("parent") and "orquestr" in a.get("name","").lower()),None)
        if leader:self.select_agent(leader["id"])
        else:self.agent_name.set_text("Selecione um agente")
        self.scene.queue_draw()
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
