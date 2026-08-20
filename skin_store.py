"""Catálogo aberto de skins dos mascotes.

Cada skin é um manifesto JSON pequeno. Arquivos colocados em
~/.local/share/central-agentes/skins aparecem automaticamente na Central.
"""
from __future__ import annotations

import json, re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SKIN_DIR=Path.home()/".local/share/central-agentes/skins"
BUILTINS={
    "classic":{"id":"classic","name":"Clássico","author":"Central","personality":"friendly","primary":"#59b89e","background":"#071212"},
    "evil":{"id":"evil","name":"Malvado","author":"Central","personality":"evil","primary":"#ff3218","background":"#180301"},
    "specter":{"id":"specter","name":"Espectro","author":"Central","personality":"ghost","primary":"#bd93f9","background":"#090514"},
    "toxic":{"id":"toxic","name":"Tóxico","author":"Central","personality":"toxic","primary":"#50fa7b","background":"#031009"},
}

def _valid_color(value, fallback):
    return value if isinstance(value,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",value) else fallback

def normalize(data, fallback_id="custom"):
    if not isinstance(data,dict):raise ValueError("O pacote precisa conter um objeto JSON")
    skin_id=re.sub(r"[^a-z0-9_-]+","-",str(data.get("id") or fallback_id).lower()).strip("-")[:40]
    if not skin_id:raise ValueError("A skin precisa de um identificador")
    personality=str(data.get("personality") or "friendly")
    if personality not in ("friendly","evil","ghost","toxic"):personality="friendly"
    return {"id":skin_id,"name":str(data.get("name") or skin_id)[:60],"author":str(data.get("author") or "Comunidade")[:60],
            "personality":personality,"primary":_valid_color(data.get("primary"),"#59b89e"),
            "background":_valid_color(data.get("background"),"#071212"),"version":int(data.get("version") or 1)}

def catalog():
    result=dict(BUILTINS); SKIN_DIR.mkdir(parents=True,exist_ok=True)
    for path in sorted(SKIN_DIR.glob("*.json")):
        try:
            item=normalize(json.loads(path.read_text(encoding="utf-8")),path.stem); result[item["id"]]=item
        except (OSError,ValueError,TypeError,json.JSONDecodeError):pass
    return result

def get(skin_id):return catalog().get(skin_id) or BUILTINS["classic"]

def save(data):
    item=normalize(data); SKIN_DIR.mkdir(parents=True,exist_ok=True)
    (SKIN_DIR/f"{item['id']}.json").write_text(json.dumps(item,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    return item

def install(path):
    path=Path(path); item=normalize(json.loads(path.read_text(encoding="utf-8")),path.stem)
    return save(item)

def install_url(url):
    """Instala um manifesto mantido pela comunidade sem executar código do pacote."""
    parsed=urlparse(url)
    if parsed.scheme!="https":raise ValueError("Use um endereço HTTPS para instalar skins da comunidade")
    request=Request(url,headers={"User-Agent":"Central-de-Agentes/3"})
    with urlopen(request,timeout=12) as response:
        payload=response.read(128*1024+1)
    if len(payload)>128*1024:raise ValueError("Pacote acima do limite de 128 KB")
    return save(normalize(json.loads(payload.decode("utf-8")),Path(parsed.path).stem))

def export(skin_id,path):
    item=get(skin_id); Path(path).write_text(json.dumps(item,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
