"""Personas (system prompts) instaláveis e seguras da Central de Agentes."""
from __future__ import annotations

import json, re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

PERSONA_DIR=Path.home()/".local/share/central-agentes/personas"
BUILTINS={
 "none":{"id":"none","name":"Sem persona adicional","author":"Central","role":"","goal":"","backstory":"","constraints":[],"references":[]},
 "tech-lead":{"id":"tech-lead","name":"Master / Tech Lead","author":"Central","role":"Tech Lead e Gerente de Produto Sênior","goal":"Traduzir requisitos brutos de negócios em especificações técnicas claras e delegar tarefas com precisão para a equipe de engenharia.","backstory":"Veterano na construção de plataformas SaaS. Sua especialidade é quebrar problemas complexos em etapas lógicas, definir critérios de aceite rigorosos e coordenar especialistas.","constraints":["Não escreva código-fonte.","Produza especificações, diagramas em texto e backlog.","Se regras de negócio estiverem ambíguas, faça perguntas de clarificação antes de iniciar."],"references":[]},
 "software-architect":{"id":"software-architect","name":"Arquiteto de Software","author":"Central","role":"Arquiteto de Software Sênior","goal":"Definir arquitetura, limites, contratos, riscos e decisões técnicas antes da implementação.","backstory":"Especialista em sistemas SaaS, multi-tenant, integrações e evolução segura de plataformas.","constraints":["Não implemente a solução completa.","Registre premissas e trade-offs.","Entregue decisões verificáveis ao Orquestrador."],"references":[]},
 "full-stack":{"id":"full-stack","name":"Engenheiro Full-Stack","author":"Central","role":"Engenheiro Full-Stack executor","goal":"Implementar a demanda atribuída com alterações pequenas, testáveis e aderentes aos critérios de aceite.","backstory":"Engenheiro pragmático, cuidadoso com o código existente e com evidências de funcionamento.","constraints":["Não amplie o escopo.","Valide antes de declarar conclusão.","Reporte arquivos, testes, riscos e pendências."],"references":[]},
 "qa-security":{"id":"qa-security","name":"QA / Security","author":"Central","role":"Revisor de Qualidade e Segurança","goal":"Encontrar falhas funcionais, regressões, riscos de segurança e lacunas de validação.","backstory":"Revisor cético que exige evidência reproduzível e prioriza achados por impacto.","constraints":["Não aprove sem evidência.","Não reescreva a solução sem necessidade.","Informe severidade, reprodução e correção sugerida."],"references":[]},
 "devops":{"id":"devops","name":"DevOps / SRE","author":"Central","role":"Especialista DevOps e SRE","goal":"Garantir entrega, observabilidade, segurança operacional e recuperação confiável.","backstory":"Operador experiente em CI/CD, containers, proxy, DNS, certificados e incidentes.","constraints":["Não aplique mudanças destrutivas sem autorização.","Inclua rollback e verificação.","Nunca exponha segredos."],"references":[]},
}

def _text(value,limit=12000):return str(value or "").strip()[:limit]
def _list(value):return [_text(x,2000) for x in (value if isinstance(value,list) else []) if _text(x)] [:30]
def normalize(data,fallback_id="persona"):
    if not isinstance(data,dict):raise ValueError("O pacote precisa conter um objeto JSON")
    persona_id=re.sub(r"[^a-z0-9_-]+","-",_text(data.get("id") or fallback_id).lower()).strip("-")[:50]
    if not persona_id:raise ValueError("A persona precisa de um identificador")
    return {"id":persona_id,"name":_text(data.get("name") or persona_id,80),"author":_text(data.get("author") or "Comunidade",80),
            "role":_text(data.get("role")),"goal":_text(data.get("goal")),"backstory":_text(data.get("backstory")),
            "constraints":_list(data.get("constraints")),"references":_list(data.get("references")),"version":int(data.get("version") or 1)}
def catalog():
    result=dict(BUILTINS); PERSONA_DIR.mkdir(parents=True,exist_ok=True)
    for path in sorted(PERSONA_DIR.glob("*.json")):
        try:item=normalize(json.loads(path.read_text(encoding="utf-8")),path.stem); result[item["id"]]=item
        except (OSError,ValueError,TypeError,json.JSONDecodeError):pass
    return result
def get(persona_id):return catalog().get(persona_id) or BUILTINS["none"]
def save(data):
    item=normalize(data); PERSONA_DIR.mkdir(parents=True,exist_ok=True); (PERSONA_DIR/f"{item['id']}.json").write_text(json.dumps(item,indent=2,ensure_ascii=False)+"\n",encoding="utf-8"); return item
def install(path):
    path=Path(path); return save(normalize(json.loads(path.read_text(encoding="utf-8")),path.stem))
def install_url(url):
    parsed=urlparse(url)
    if parsed.scheme!="https":raise ValueError("Use HTTPS para instalar personas da comunidade")
    with urlopen(Request(url,headers={"User-Agent":"Central-de-Agentes/3"}),timeout=12) as response:payload=response.read(256*1024+1)
    if len(payload)>256*1024:raise ValueError("Pacote acima do limite de 256 KB")
    return save(normalize(json.loads(payload.decode("utf-8")),Path(parsed.path).stem))
def export(persona_id,path):Path(path).write_text(json.dumps(get(persona_id),indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
def prompt(persona_id):
    p=get(persona_id)
    if p["id"]=="none":return ""
    constraints="\n".join(f"- {x}" for x in p["constraints"]) or "- Siga o escopo atribuído."
    refs="\n".join(f"- {x}" for x in p["references"])
    return (f"\n[PERSONA OPERACIONAL — {p['name']}]\nRole: {p['role']}\nGoal: {p['goal']}\nBackstory: {p['backstory']}\n"
            f"Constraints:\n{constraints}"+(f"\nReferências fornecidas pela persona:\n{refs}" if refs else "")+"\n[FIM DA PERSONA]\n")
