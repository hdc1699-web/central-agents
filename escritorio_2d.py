#!/usr/bin/env python3
"""Escritório 2D leve: visualiza e conversa com agentes sem duplicar seus processos."""
from __future__ import annotations

import fcntl, json, math, os, random, socket, threading, time
from pathlib import Path

import gi
gi.require_version("Gtk","3.0"); gi.require_version("Gdk","3.0"); gi.require_version("PangoCairo","1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

STATE_FILE=Path.home()/".local/state/central-agentes/mascotes.json"
LOCK_FILE=Path(f"/tmp/central-agentes-escritorio-{os.getuid()}.lock")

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
        GLib.timeout_add(80,self.animate)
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
        usable_w=max(500,w-330); top=190; cols=max(2,min(4,int(usable_w//235))); positions=[]
        for index,_agent in enumerate(agents):
            col=index%cols; row=index//cols; cell_w=usable_w/cols
            positions.append((55+col*cell_w+cell_w*.45,top+row*190+92))
        return positions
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
        if moving or int(self.phase*4)%4==0:self.queue_draw()
        return True
    def draw_person(self,cr,agent,x,y,moving):
        color=self.color_for(agent); state=agent.get("state","ocioso"); pulse=.65+.35*math.sin(self.phase*5)
        # sombra, pernas, corpo, cabeça e cabelo/acessório em pixel art vetorial
        cr.set_source_rgba(0,0,0,.28); cr.ellipse if False else None; cr.save(); cr.translate(x,y+24); cr.scale(1,.35); cr.arc(0,0,18,0,math.tau); cr.fill(); cr.restore()
        step=4*math.sin(self.phase*10) if moving else 0
        cr.set_line_width(6); cr.set_source_rgb(.15,.12,.23); cr.move_to(x-5,y+9); cr.line_to(x-7-step,y+25); cr.move_to(x+5,y+9); cr.line_to(x+7+step,y+25); cr.stroke()
        self.rounded(cr,x-13,y-18,26,31,6,color)
        cr.set_source_rgb(.96,.72,.56); cr.arc(x,y-27,13,0,math.tau); cr.fill()
        cr.set_source_rgb(.18,.12,.25); cr.rectangle(x-12,y-37,24,8); cr.rectangle(x-13,y-32,5,8); cr.fill()
        cr.set_source_rgb(.12,.09,.18); cr.arc(x-5,y-28,1.7,0,math.tau); cr.arc(x+5,y-28,1.7,0,math.tau); cr.fill()
        status=STATE_COLORS.get(state,(.55,.55,.7)); cr.set_source_rgba(*status,.35+.45*pulse); cr.arc(x,y-27,20,0,math.tau); cr.set_line_width(2); cr.stroke()
        if "orquestr" in agent.get("name","").lower():
            cr.set_source_rgb(1,.8,.2); cr.move_to(x-12,y-42); cr.line_to(x-5,y-49); cr.line_to(x,y-42); cr.line_to(x+6,y-49); cr.line_to(x+12,y-42); cr.close_path(); cr.fill()
        self.text(cr,agent.get("name","Agente"),x-70,y+31,10,(.95,.95,1),True,140,Pango.Alignment.CENTER)
        self.text(cr,state,x-50,y+46,8,status,True,100,Pango.Alignment.CENTER)
        self.hitboxes[agent["id"]]=(x-25,y-50,50,110)
    def draw(self,_widget,cr):
        w,h=self.get_allocated_width(),self.get_allocated_height(); self.hitboxes={}
        # parede e piso colorido
        cr.set_source_rgb(.12,.10,.20); cr.paint(); cr.set_source_rgb(.18,.14,.30); cr.rectangle(0,0,w,145); cr.fill()
        cr.set_source_rgb(.16,.13,.24); cr.rectangle(0,145,w,h-145); cr.fill()
        cr.set_line_width(1)
        for y in range(145,h,42):
            for x in range(-42,w,84):
                offset=42 if (y//42)%2 else 0; cr.set_source_rgba(.55,.4,.9,.10); cr.rectangle(x+offset,y,82,40); cr.stroke()
        # janelas da cidade
        for x in range(35,max(36,w-360),180):
            self.rounded(cr,x,28,135,75,6,(.055,.07,.16),(.35,.55,.9));
            for bx in range(x+12,x+125,23):
                for by in range(40,89,18):cr.set_source_rgba(1,.4,.75,.45 if (bx+by)%3 else .12); cr.rectangle(bx,by,9,7); cr.fill()
        agents=self.room_agents(); positions=self.targets(w,h,agents)
        # sala de reunião / pipeline
        board_x=max(500,w-315); self.rounded(cr,board_x,25,280,110,10,(.08,.12,.18),(.35,.9,.85)); self.text(cr,"SALA DE REUNIÃO // PIPELINE",board_x+14,38,11,(.35,1,.85),True)
        states={};
        for a in agents:states[a.get("state","ocioso")]=states.get(a.get("state","ocioso"),0)+1
        columns=[("BACKLOG",len(agents)),("FAZENDO",states.get("pensando",0)+states.get("digitando",0)),("REVISÃO",states.get("mensagem",0)),("OK",states.get("ocioso",0))]
        for i,(label,count) in enumerate(columns):
            x=board_x+12+i*66; self.rounded(cr,x,65,58,52,5,(.12,.17,.24)); self.text(cr,label,x+4,72,7,(.7,.72,.9),True,50,Pango.Alignment.CENTER); self.text(cr,count,x+4,88,15,(1,.55,.8),True,50,Pango.Alignment.CENTER)
        # mesas e personagens
        for agent,(tx,ty) in zip(agents,positions):
            self.rounded(cr,tx-75,ty-48,150,72,8,(.27,.19,.32),(.45,.32,.62)); self.rounded(cr,tx+18,ty-39,43,29,4,(.055,.07,.12),(.35,.85,1)); cr.set_source_rgb(.35,.85,1); cr.rectangle(tx+24,ty-33,31,3); cr.fill()
            actor=self.actors.get(agent["id"],{"x":tx,"y":ty}); moving=math.hypot(actor.get("tx",tx)-actor["x"],actor.get("ty",ty)-actor["y"])>2; self.draw_person(cr,agent,actor["x"]-42,actor["y"],moving)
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
        self.state={"panels":[],"agents":[]}; self.panel_id=None; self.selected_id=None; self.room_buttons={}; self.busy=False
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
        self.scene.queue_draw(); return True
    def rebuild_rooms(self):
        for child in list(self.rooms.get_children()):self.rooms.remove(child)
        self.room_buttons={}
        for panel in self.state.get("panels",[]):
            button=Gtk.ToggleButton(label=f"{panel.get('project','Projeto')}  ·  {panel.get('alive',0)} agentes"); button.get_style_context().add_class("room-tab"); button.set_active(panel.get("id")==self.panel_id); button.connect("clicked",self.change_room,panel.get("id")); self.rooms.pack_start(button,False,False,0); self.room_buttons[panel.get("id")]=button
        self.rooms.show_all()
    def change_room(self,button,panel_id):
        if not button.get_active():button.set_active(True); return
        self.panel_id=panel_id; self.selected_id=None
        for pid,other in self.room_buttons.items():
            if pid!=panel_id:other.set_active(False)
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
    except KeyboardInterrupt:
        if window.get_visible():window.destroy()
    return 0

if __name__=="__main__":raise SystemExit(main())
