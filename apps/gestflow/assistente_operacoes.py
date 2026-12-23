# Caminho: GESTFLOW/apps/gestflow/assistente_operacoes.py
# Último recode: 2026-12-23T04:44:15-03:00
# Motivo: Distinguir cancelamento e remoção definitiva de testes sem vínculos no WhatsApp.
"""Navegação de operações separada dos rascunhos e das consultas naturais."""
import hashlib
import json
import re
import secrets
import sys
import unicodedata

# All table/column identifiers originate here, never from a WhatsApp message.
MODULOS = {
    "orcamento": ("Orçamentos", "orcamentos", "orcamentos", "numero", "cliente"),
    "os": ("Ordens de serviço", "ordens_servico", "ordens_servico", "numero", "cliente"),
    "gerador": ("Gerador de orçamentos", "orcamentos", "gerador_orcamentos", "numero", "cliente"),
    "pagar": ("Contas a pagar", "financeiro_titulos", "financeiro", "descricao", "pessoa"),
    "receber": ("Contas a receber", "financeiro_titulos", "financeiro", "descricao", "pessoa"),
    "cliente": ("Clientes", "clientes", "clientes", "nome", "cidade"),
    "fornecedor": ("Fornecedores", "fornecedores", "fornecedores", "nome", "cidade"),
    "produto": ("Produtos", "produtos", "produtos", "nome", "codigo"),
    "servico": ("Serviços", "servicos", "servicos", "nome", "codigo"),
    "funcionario": ("Funcionários", "funcionarios", "funcionarios", "nome", "cargo"),
}
CADASTROS = ("cliente", "fornecedor", "produto", "servico", "funcionario")
ACOES = ("criar", "editar", "visualizar", "excluir")
FILTRO = " WHERE telefone=? AND usuario_id=? AND empresa_id=? AND versao=? AND vinculo=?"
PREFIXO = "__WA_OPERACOES__:"
TTL = 600


def norm(s):
    return " ".join(unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower().split())


class Resposta(str):
    """The same numbered plain-text fallback is also the body of the interactive message."""
    def __new__(cls, texto, payload):
        obj = super().__new__(cls, texto)
        obj.payload = payload
        return obj


def interativo(titulo, opcoes, nonce):
    # opcoes = [(internal action, label, description)]; labels are untrusted data, never commands.
    assert 1 <= len(opcoes) <= 10
    linhas = [f"{i} · {label[:40]}" + (f" — {desc[:36]}" if desc else "")
              for i, (_, label, desc) in enumerate(opcoes, 1)]
    sufixo = "\n\n" + "\n".join(linhas) + "\n\nToque na opção ou digite o número."
    limite = 1024-len(sufixo)
    aviso = "\n… (resumo; detalhes no painel)"
    corpo = (titulo if len(titulo)<=limite else titulo[:limite-len(aviso)]+aviso) + sufixo
    rows = [dict(id=f"gf-op:{nonce}:{i}", title=f"{i} · {label}"[:24],
                 description=desc[:72]) for i, (_, label, desc) in enumerate(opcoes, 1)]
    if len(rows) <= 3 and all(len(f"{i} · {label}") <= 20 for i,(_,label,_) in enumerate(opcoes,1)):
        payload = {"type":"button","body":{"text":corpo},"action":{"buttons":[
            {"type":"reply","reply":{"id":r["id"],"title":r["title"]}} for r in rows]}}
    else:
        payload = {"type":"list","body":{"text":corpo},"action":{"button":"Escolher opção",
            "sections":[{"title":"GestFlow","rows":[{k:v for k,v in r.items() if v} for r in rows]}]}}
    return Resposta(corpo, payload)


def serializar(msg):
    if isinstance(msg, Resposta):
        return PREFIXO + json.dumps(msg.payload, ensure_ascii=False)
    if isinstance(msg,str) and "*GestFlow • Assistente*" in msg and "8 · Operações" in msg:
        labels = ("Orçamentos","Financeiro","Ordens de serviço","Cadastros","Gerador de orçamentos",
                  "Contas a pagar","Contas a receber","Operações (CRUD)")
        rows=[{"id":f"gf-main:{i}","title":f"{i} · {labels[i-1]}"[:24]} for i in (8,1,2,3,4,5,6,7)]
        return PREFIXO + json.dumps({"type":"list","body":{"text":msg[:1024]},
            "action":{"button":"Escolher módulo","sections":[{"title":"GestFlow","rows":rows}]}},ensure_ascii=False)
    return msg


def autorizar_envio(c,payload):
    # Validate the current nonce and permissions again at queue dispatch, not just at selection.
    if payload.get("type")=="button":
        ids=[r["reply"]["id"] for r in payload["action"]["buttons"]]
    elif payload.get("type")=="list":
        ids=[r["id"] for sec in payload["action"]["sections"] for r in sec["rows"]]
    else:
        return False
    if not ids:
        return False
    if all(re.fullmatch(r"gf-main:[1-8]",i) for i in ids):
        return c.info.get("m")=="menu" and c.versao[1]>c.a._wa_vinculo_agora()-TTL and not carregar(c)
    estado=carregar(c)
    if not estado or not all(re.fullmatch(r"gf-op:"+estado["nonce"]+r":\d{1,2}",i) for i in ids):
        return False
    mod=estado.get("mod")
    if not mod:
        return c.pode("financeiro") if estado["passo"]=="financeiro" else True
    passo=estado["passo"]
    if passo.startswith("gerador_"):
        import assistente_gerador as g
        return g.permitido_menu(c,estado) and estado.get("rascunho")==estado_rascunho(c)
    if passo=="atalhos":
        return estado.get("rascunho")==estado_rascunho(c) and permitido(c,mod,"criar")
    acao=estado.get("acao") or ("editar" if passo in ("edicao","valor_edicao") else "excluir" if passo=="exclusao" else "criar" if passo in ("cliente","busca_cliente") else "visualizar")
    return permitido(c,mod,acao) and (passo not in ("cliente","busca_cliente") or c.pode("clientes"))


def carregar(c):
    if not c.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wa_operacoes_menu'").fetchone():
        return None
    r = c.conn.execute("SELECT estado FROM wa_operacoes_menu"+FILTRO+" AND ts>?",
                       (*c.key,c.a._wa_vinculo_agora()-TTL)).fetchone()
    return json.loads(r[0]) if r else None


def limpar(c):
    if carregar(c):
        c.travar()
        c.conn.execute("DELETE FROM wa_operacoes_menu"+FILTRO,c.key)


def mostrar(c, titulo, opcoes, **estado):
    c.travar()
    c.conn.execute("""CREATE TABLE IF NOT EXISTS wa_operacoes_menu(
        telefone TEXT, usuario_id INTEGER, empresa_id INTEGER, versao INTEGER, vinculo INTEGER,
        estado TEXT NOT NULL, ts INTEGER NOT NULL, PRIMARY KEY(telefone,usuario_id,empresa_id,versao,vinculo))""")
    nonce = secrets.token_hex(12)
    estado.update(nonce=nonce, opcoes=opcoes)
    c.conn.execute("INSERT OR REPLACE INTO wa_operacoes_menu VALUES(?,?,?,?,?,?,?)",
        (*c.key,json.dumps(estado,ensure_ascii=False),c.a._wa_vinculo_agora()))
    return interativo(titulo,opcoes,nonce), None


def permitido(c, mod, acao="visualizar"):
    modulo = MODULOS[mod][2]
    return c.pode(modulo,acao) and (mod!="gerador" or c.pode("orcamentos",acao))


def exigir(c, mod, acao="visualizar"):
    if not permitido(c,mod,acao):
        raise PermissionError


def pendente(c):
    return bool(c.estado[1]["etapas"] or c.info.get("fluxo_suspenso")
                or c.info.get("m") not in (None,"","menu","orc_menu","orc_consulta","os_menu","os_consulta"))


def principal(c):
    op = [(m,MODULOS[m][0],"") for m in ("orcamento","os","gerador","pagar","receber") if permitido(c,m)]
    if any(permitido(c,m) for m in CADASTROS):
        op.insert(min(2,len(op)),("cadastros","Cadastros",""))
    op.append(("sair","Menu principal",""))
    return mostrar(c,"*Operações GestFlow* — escolha um módulo.",op,passo="modulos")


def cadastros(c):
    return mostrar(c,"*Cadastros*",[(m,MODULOS[m][0],"") for m in CADASTROS if permitido(c,m)]+[("voltar","Voltar","")],passo="cadastros")


def modulo(c, mod, mensagem=""):
    exigir(c,mod)
    op = [(a,a.capitalize(),"") for a in ACOES if permitido(c,mod,a)]
    op.append(("voltar","Voltar aos cadastros" if mod in CADASTROS else "Voltar",""))
    if mod in ("os","orcamento"):
        op.append(("mais","Outras opções","Consultas, PDF e ações do módulo"))
    titulo="*"+MODULOS[mod][0]+"* — escolha a operação."
    return mostrar(c,(mensagem+"\n\n" if mensagem else "")+titulo,op,passo="acao",mod=mod)


def financeiro_menu(c, mensagem=""):
    c.exigir("financeiro")
    op=[(mod,MODULOS[mod][0],"") for mod in ("pagar","receber") if permitido(c,mod)]
    op.append(("resumo","Resumo financeiro","Somente consulta"))
    if c.pode("financeiro","criar"):
        op.append(("lancamento","Outros lançamentos","Despesa paga ou recebimento"))
    op.append(("sair","Menu principal",""))
    return mostrar(c,(mensagem+"\n\n" if mensagem else "")+"*Financeiro* — escolha uma opção.",op,passo="financeiro")


def entrada_principal(c,t):
    """Cada opção principal abre o mesmo CRUD, sem interpretar nome do módulo como serviço."""
    if pendente(c):
        return None
    if c.info.get("m")=="menu":
        if t=="2":
            return financeiro_menu(c)
        if t=="4":
            if not any(permitido(c,m) for m in CADASTROS):
                raise PermissionError
            return cadastros(c)
        mod={"1":"orcamento","3":"os","5":"gerador","6":"pagar","7":"receber"}.get(t)
        if mod:
            return modulo(c,mod)
    if c.info.get("m") in ("","menu",None) and re.fullmatch(
            r"(?:novo|criar|quero criar) (?:um )?orcamento (?:pelo|no|usando o) gerador",t):
        return criar(c,"gerador")
    return None


def dados(c, mod, ref=None, busca="", pagina=0):
    exigir(c,mod)
    _,tab,_,nome,extra = MODULOS[mod]
    cond = ["r.empresa_id=?"]
    args = [c.eid]
    if mod in ("pagar","receber"):
        cond.append("r.tipo=?")
        args.append(mod)
    if mod == "gerador":
        cond.append("EXISTS(SELECT 1 FROM orcamento_gerador_dados g WHERE g.empresa_id=r.empresa_id AND g.orcamento_id=r.id)")
    if ref is not None:
        cond.append("r.id=?")
        args.append(int(ref))
    # Use a parameterized SQL filter, not a record id inferred from a displayed title.
    if busca:
        cond.append(f"(CAST(r.id AS TEXT)=? OR instr(lower(COALESCE(r.{nome},'')),lower(?))>0 OR instr(lower(COALESCE(r.{extra},'')),lower(?))>0)")
        args.extend([busca]*3)
    sql=f"SELECT r.* FROM {tab} r WHERE "+" AND ".join(cond)+" ORDER BY r.id DESC LIMIT ? OFFSET ?"
    return [dict(r) for r in c.conn.execute(sql,(*args,7,max(0,pagina)*6))]


def rotulo(mod, r):
    _,_,_,nome,extra=MODULOS[mod]
    identificacao="#"+str(r["id"])
    titulo=identificacao+" · "+str(r.get(nome) or "")
    descricao=" · ".join(str(v) for v in (r.get(extra),r.get("status"),r.get("valor_total") or r.get("valor")) if v)
    return titulo[:48], descricao[:72]


def listar(c, mod, acao, busca="",pagina=0):
    exigir(c,mod,acao)
    rows=dados(c,mod,busca=busca,pagina=pagina)
    op=[("id:"+str(r["id"]),*rotulo(mod,r)) for r in rows[:6]]
    # Six records on each page, plus up to four navigation actions.
    if len(rows)>6:
        op.append(("proxima","Mais registros",""))
    if pagina:
        op.append(("anterior","Página anterior",""))
    op.extend([("buscar","Buscar nome ou ID",""),("voltar","Voltar","")])
    return mostrar(c,MODULOS[mod][0]+" — "+acao.capitalize()+(" • "+busca[:50] if busca else "")+
                   ("\nNenhum registro localizado." if not rows else ""),op,passo="lista",mod=mod,acao=acao,busca=busca,pagina=pagina)


def assinatura(r):
    return hashlib.sha256(json.dumps(r,sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()


def pdf_registro(c,mod,oid):
    exigir(c,mod,"exportar")
    if not dados(c,mod,oid):
        return "Registro não localizado para esta empresa.",None
    if mod=="os":
        return "__WA_OS_PDF__:"+str(oid),None
    if mod in ("orcamento","gerador"):
        return "__WA_ORCAMENTO_CONSULTA_PDF__:"+str(oid),None
    return "__WA_REGISTRO_PDF__:"+json.dumps({"mod":mod,"id":oid}),None


def detalhe(mod,r):
    # Explicit display allowlist: no tax IDs, personal salary or internal/private costing fields.
    campos={
        "orcamento":"numero cliente status valor_total forma_pagamento prazo_entrega validade observacoes",
        "gerador":"numero cliente status valor_total forma_pagamento prazo_entrega validade observacoes",
        "os":"numero cliente status tecnico data_previsao local_servico relato_cliente diagnostico equipamento hora_entrada observacoes",
        "pagar":"descricao pessoa status valor data_vencimento forma_pagamento categoria documento observacoes",
        "receber":"descricao pessoa status valor data_vencimento forma_pagamento categoria documento observacoes",
        "cliente":"nome cidade status telefone email",
        "fornecedor":"nome cidade status telefone email categoria observacoes",
        "produto":"nome codigo unidade status preco_venda categoria observacoes",
        "servico":"nome codigo unidade status valor_venda categoria tempo_estimado observacoes",
        "funcionario":"nome cargo cidade status telefone email observacoes",
    }[mod].split()
    def valor(k):
        v=str(r[k])
        return v if len(v)<=180 else v[:177]+"…"
    return "*"+MODULOS[mod][0]+" #"+str(r["id"])+"*\n"+"\n".join(
        k.replace("_"," ").capitalize()+": "+valor(k) for k in campos if r.get(k) not in (None,""))


def criar(c,mod):
    exigir(c,mod,"criar")
    if pendente(c):
        return "Há um rascunho pendente. Envie CONTINUAR ou CANCELAR antes de criar outro.",None
    if mod in ("orcamento","os","gerador"):
        c.exigir("clientes")
        return listar_clientes(c,mod)
    limpar(c)
    if mod in CADASTROS:
        return c.revisar("cadastro",{"tipo":mod},[])
    if mod in ("pagar","receber"):
        return c.revisar("lancamento",{"tipo":mod,"status":"aberto"},[])
    raise ValueError("módulo")

def listar_clientes(c,mod,busca="",pagina=0):
    exigir(c,mod,"criar")
    c.exigir("clientes")
    rows=c.conn.execute("""SELECT id,nome FROM clientes WHERE empresa_id=? AND lower(status)='ativo'
        AND (instr(lower(nome),lower(?))>0 OR CAST(id AS TEXT)=?) ORDER BY nome,id LIMIT 7 OFFSET ?""",
        (c.eid,busca,busca,pagina*6)).fetchall()
    op=[("cliente:"+str(r["id"]),r["nome"][:48],"#"+str(r["id"])) for r in rows[:6]]
    if len(rows)>6:
        op.append(("proxima","Mais clientes",""))
    if pagina:
        op.append(("anterior","Página anterior",""))
    op.extend([("buscar","Buscar cliente",""),("voltar","Voltar","")])
    return mostrar(c,"*Escolha o cliente ativo*",op,passo="cliente",mod=mod,busca=busca,pagina=pagina)

def criar_cliente_selecionado(c,mod,oid):
    exigir(c,mod,"criar")
    c.exigir("clientes")
    if pendente(c):
        return "Conclua ou cancele o rascunho anterior.",None
    row=c.conn.execute("SELECT nome FROM clientes WHERE empresa_id=? AND id=? AND lower(status)='ativo'",(c.eid,oid)).fetchone()
    if not row or not c.cliente(row["nome"]):
        return "Cliente não localizado ou ambíguo. Escolha outro.",None
    limpar(c)
    if mod=="orcamento":
        c.salvar({})
        c.a._wa_orcamento_receber(c.conn,c.tel,"novo orçamento","text")
        return c.a._wa_orcamento_receber(c.conn,c.tel,row["nome"],"text"),None
    if mod=="os":
        return c.revisar("os",{"cliente":row["nome"]},[])
    c.acesso("gerador")
    c.salvar({"m":"gerador","d":{"cliente":row["nome"]}})
    import assistente_gerador as g
    return g.menu_composicao(contexto_atual(c),sys.modules[__name__],
                            "Informe o serviço e os dados comerciais por texto, ou selecione os itens da composição.")


def editar(c,mod,r):
    exigir(c,mod,"editar")
    if pendente(c):
        return "Há um rascunho pendente. Envie CONTINUAR ou CANCELAR antes de editar.",None
    limpar(c)
    if mod=="orcamento":
        c.info={"consulta":{"id":r["id"]}}
        msg,_=c.editar_oficial("editar","text",iniciar=True)
    else:
        alvo="titulo" if mod in ("pagar","receber") else mod
        msg,_=c.editar_modulo_oficial("editar","text",(alvo,str(r["id"])))
    novo=contexto_atual(c)
    if novo.info.get("m") not in ("orc_edicao","mod_edicao"):
        return msg,None
    return menu_edicao(novo,mod,msg)

def contexto_atual(c):
    from assistente_whatsapp_ia import Contexto
    novo=Contexto(c.a,c.conn,c.tel,c.key[1:])
    novo.estado=c.a._wa_audio_contexto(c.conn,c.tel)
    return novo

CAMPOS_EDICAO={
    "orcamento":("escopo","valor","pagamento","prazo","validade"),
    "gerador":("pagamento","prazo","validade"),
    "os":("relato","diagnostico","observacoes","previsao","hora","equipamento","local"),
    "pagar":("descricao","pessoa","valor","vencimento","forma","documento","observacoes"),
    "receber":("descricao","pessoa","valor","vencimento","forma","documento","observacoes"),
    "cliente":("telefone","email","cidade"),
    "fornecedor":("telefone","email","cidade","observacoes"),
    "funcionario":("telefone","email","cidade","observacoes"),
    "produto":("preco venda","observacoes"),
    "servico":("valor venda","observacoes"),
}

def menu_edicao(c,mod,msg):
    # Never truncate the actual commercial preview to fit a list payload.
    campos=CAMPOS_EDICAO[mod]
    if mod=="orcamento":
        campos=tuple(k for k in campos if k in c.info.get("campos_permitidos",("pagamento","prazo","validade")))
    op=[("campo:"+k,k.capitalize(),"") for k in campos]
    op += [("confirmar","Confirmar edição",""),("desfazer","Desfazer ajuste",""),("cancelar","Cancelar edição","")]
    if len(msg)>550:
        limpar(c)
        return msg,None
    return mostrar(c,msg,op,passo="edicao",mod=mod)

def aplicar_edicao(c,mod,texto):
    exigir(c,mod,"editar")
    limpar(c)
    if c.info.get("m")=="orc_edicao" and mod=="orcamento":
        msg,_=c.editar_oficial(texto,"text")
    elif c.info.get("m")=="mod_edicao" and mod!="orcamento":
        msg,_=c.editar_modulo_oficial(texto,"text")
    else:
        return "Edição não está mais ativa. Envie OPERAÇÕES.",None
    novo=contexto_atual(c)
    if novo.info.get("m") not in ("orc_edicao","mod_edicao"):
        if not pendente(novo) and permitido(novo,mod):
            return modulo(novo,mod,msg)
        return msg,None
    return menu_edicao(novo,mod,msg)


def links(c,tab,col,oid):
    cols={x[1] for x in c.conn.execute("PRAGMA table_info("+tab+")")}
    return bool(col in cols and "empresa_id" in cols and c.conn.execute(
        f"SELECT 1 FROM {tab} WHERE empresa_id=? AND {col}=? LIMIT 1",(c.eid,oid)).fetchone())


def pode_excluir_ou_editar_gerador(c,r):
    return (norm(r.get("status"))=="aberto" and not c.a.status_final_orcamento(r["status"])
            and not any(links(c,tab,"origem_orcamento_id",r["id"]) for tab in ("vendas","ordens_servico")))

def pode_excluir(c,mod,r):
    exigir(c,mod,"excluir")
    if mod in CADASTROS:
        return not c.a.listar_vinculos_exclusao_cadastro(c.conn,MODULOS[mod][1],r["id"],c.eid)
    if mod in ("pagar","receber"):
        return (r.get("status")=="aberto" and r.get("origem")=="manual" and
                not r.get("origem_id") and not r.get("data_pagamento"))
    if mod in ("orcamento","gerador"):
        if norm(r.get("status"))!="aberto" or c.a.status_final_orcamento(r["status"]):
            return False
        if any(links(c,tab,"origem_orcamento_id",r["id"]) for tab in ("vendas","ordens_servico")):
            return False
        internas={"orcamento_itens","orcamento_apresentacao_itens","orcamento_adicionais_mao_obra","orcamento_gerador_dados","orcamento_gerador_historico"}
        for (tab,) in c.conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if tab not in internas and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*",tab) and links(c,tab,"orcamento_id",r["id"]):
                return False
        # The generator automatically creates its own activity. Allow the ERP to remove
        # only an unreferenced activity belonging to this budget; never unlink live records.
        atividades=c.conn.execute("SELECT id FROM atividades_financeiras WHERE empresa_id=? AND origem='orcamento' AND origem_id=?",(c.eid,r["id"])).fetchall()
        if len(atividades)>1:
            return False
        aid=r.get("atividade_financeira_id")
        if aid and (not atividades or int(aid)!=atividades[0]["id"]):
            return False
        if atividades:
            aid=atividades[0]["id"]
            if c.conn.execute("SELECT 1 FROM orcamentos WHERE empresa_id=? AND atividade_financeira_id=? AND id<>?",(c.eid,aid,r["id"])).fetchone():
                return False
            for (tab,) in c.conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                if tab!="orcamentos" and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*",tab) and links(c,tab,"atividade_financeira_id",aid):
                    return False
        return True
    if mod=="os":
        if r.get("finalizado_em") or norm(r.get("status"))!=norm(c.a.status_inicial_operacional("ordens_servico")):
            return False
        if r.get("origem_orcamento_id") or r.get("origem_venda_id") or r.get("atividade_financeira_id") or r.get("servico_executado") or r.get("data_saida"):
            return False
        # Additional dependent rows must not be orphaned on deletion.
        for (tab,) in c.conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if tab not in ("ordem_servico_itens",) and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*",tab) and links(c,tab,"ordem_servico_id",r["id"]):
                return False
        return True
    return False


def teste_cancelado(c,mod,r):
    if mod not in ("os","pagar","receber") or not c.a.usuario_logado_eh_administrador_empresa():
        return False
    if r.get("atividade_financeira_id") or r.get("origem_id"):
        return False
    nome = r.get("cliente" if mod=="os" else "descricao") or ""
    sufixo = "CLIENTE" if mod=="os" else mod.upper()
    if not re.fullmatch(r"GF TESTE [0-9]{6} (?:[A-Z] )?"+sufixo,nome):
        return False
    if mod=="os":
        if r["status"]!="excluida" or r.get("hora_saida") or r.get("laudo"):
            return False
        if links(c,"ordem_servico_itens","ordem_servico_id",r["id"]):
            return False
        return pode_excluir(c,mod,dict(r,status=c.a.status_inicial_operacional("ordens_servico")))
    if r["status"]!="cancelado" or r["tipo"]!=mod or r.get("data_pagamento") or r["origem"]!="manual":
        return False
    for (tab,) in c.conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if tab!="financeiro_titulo_historico" and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*",tab):
            if any(links(c,tab,col,r["id"]) for col in ("titulo_id","financeiro_titulo_id","titulo_financeiro_id")):
                return False
    historico=c.conn.execute("""SELECT acao,descricao FROM financeiro_titulo_historico
        WHERE empresa_id=? AND titulo_id=? ORDER BY id""",(c.eid,r["id"])).fetchall()
    return bool(historico and historico[-1]["acao"]=="cancelado"
                and historico[-1]["descricao"]=="Título cancelado pela regra de exclusão lógica."
                and all(h["acao"] in ("criado","editado") for h in historico[:-1]))


def confirmar_exclusao(c,mod,r):
    if pendente(c):
        return "Há um rascunho pendente. Conclua ou cancele antes de excluir.",None
    exigir(c,mod,"excluir")
    if teste_cancelado(c,mod,r):
        aviso=f"\nExcluir definitivamente este teste? Ação irreversível. Digite EXCLUIR DEFINITIVAMENTE {r['id']}."
        return mostrar(c,detalhe(mod,r)+aviso,[("voltar","Não excluir","")],
                       passo="exclusao",mod=mod,ref=r["id"],snapshot=assinatura(r),definitiva=True)
    if not pode_excluir(c,mod,r):
        return "Registro protegido ou vinculado. Exclusão não permitida pelo WhatsApp.",None
    logica=mod in ("os","pagar","receber") and c.a.configuracao_bool("gerais","exclusao_logica",True)
    aviso="Confirmar exclusão lógica? O registro será apenas cancelado e mantido no sistema." if logica else "Confirmar exclusão?"
    return mostrar(c,detalhe(mod,r)+"\n"+aviso+" Se não puder usar o botão, digite CONFIRMAR EXCLUSÃO.",
        [("confirmar","Confirmar",""),("voltar","Não excluir","")],
        passo="exclusao",mod=mod,ref=r["id"],snapshot=assinatura(r))


def excluir(c,estado):
    mod=estado["mod"]
    exigir(c,mod,"excluir")
    if pendente(c):
        limpar(c)
        return "Rascunho pendente; exclusão não executada.",None
    c.travar()
    definitivo=estado.get("definitiva",False)
    validar=teste_cancelado if definitivo else pode_excluir
    rows=dados(c,mod,estado["ref"])
    if not rows or assinatura(rows[0])!=estado["snapshot"] or not validar(c,mod,rows[0]):
        limpar(c)
        return "Registro alterado, protegido ou indisponível. Exclusão não executada.",None
    r=rows[0]; oid=r["id"]; tab=MODULOS[mod][1]
    import assistente_whatsapp_ia as wa
    token=wa.transacao.set(wa.Unidade(c.conn))
    try:
        if definitivo:
            if mod in ("pagar","receber"):
                c.a.registrar_historico_financeiro_titulo_db(oid,"excluido","Teste cancelado removido pelo administrador.",dados_anteriores=r,conn=c.conn)
            cur=c.conn.execute(f"DELETE FROM {tab} WHERE empresa_id=? AND id=? AND status=?",(c.eid,oid,r["status"]))
            if cur.rowcount!=1:
                raise ValueError("Registro alterado")
        elif mod in CADASTROS:
            ok,msg=getattr(c.a,"excluir_"+mod+"_db")(oid)
            if not ok:
                limpar(c)
                return msg,None
        elif mod in ("pagar","receber"):
            if not c.a.excluir_financeiro_titulo_db(oid):
                limpar(c)
                return "Título protegido. Nada foi excluído.",None
        elif mod=="os":
            c.a.excluir_ordem_servico_db(oid)
        else:
            c.a.excluir_orcamento_db(oid)
        restou=dados(c,mod,oid)
        if restou and restou[0].get("status")==r.get("status"):
            raise ValueError("exclusão não realizada")
        c.a.registrar_atividade_usuario("exclusao",MODULOS[mod][2],"Operação confirmada no WhatsApp",
                                       "/assistente/whatsapp/interno",registro_id=oid)
        limpar(c)
        return modulo(contexto_atual(c),mod,"Registro #"+str(oid)+(" cancelado pela regra do ERP." if restou else " excluído."))
    finally:
        wa.transacao.reset(token)


def estado_rascunho(c):
    return assinatura([c.info,c.estado[0]])

def confirmacao_gerador(c,msg):
    """A prévia e o gráfico continuam completos; a escolha vem em mensagem própria."""
    c=contexto_atual(c)
    if (c.info.get("m")!="gerador" or not c.info.get("assinatura")
            or "Para gravar, digite *GERAR ORÇAMENTO*" not in msg or not permitido(c,"gerador","criar")):
        return None
    return mostrar(c,"Confira a prévia do Gerador antes de gravar.",
        [("GERAR ORÇAMENTO","Gerar orçamento",""),("voltar","Desfazer",""),("cancelar","Cancelar","")],
        passo="atalhos",mod="gerador",rascunho=estado_rascunho(c))[0]


def sugestoes(c,msg):
    """Offer existing draft commands as choices. Large previews stay complete in text."""
    if not isinstance(msg,str) or isinstance(msg,Resposta) or msg.startswith("__WA_") or len(msg)>1024:
        return msg
    # A fresh context sees the saved state produced by the actual business handler.
    c=contexto_atual(c)
    if carregar(c):
        return msg
    m=c.info.get("m")
    d=c.info.get("d",{})
    op=[]; mod=None
    if m in ("cadastro","os","lancamento","gerador"):
        mod={"cadastro":d.get("tipo"),"os":"os","lancamento":d.get("tipo"),"gerador":"gerador"}[m]
        comando={"cadastro":"CONFIRMAR CADASTRO","os":"CONFIRMAR OS","lancamento":"CONFIRMAR LANÇAMENTO","gerador":"GERAR ORÇAMENTO"}[m]
        if c.info.get("assinatura") and ("Para gravar, digite *"+comando+"*") in msg:
            op=[(comando,"Confirmar gravação",""),("voltar","Desfazer",""),("cancelar","Cancelar","")]
        elif m=="os" and ("Selecione um técnico:" in msg or "Qual cliente cadastrado?" in msg):
            nomes=c.info.get("tecnicos_opcoes",[]) if not c.info.get("clientes_opcoes") else c.info.get("clientes_opcoes",[])
            if nomes and len(nomes)<=8:
                msg=msg.split("Selecione um técnico:")[0].split("Qual cliente cadastrado?")[0].strip()+"\nSelecione a opção."
                op=[(str(i),n,"") for i,n in enumerate(nomes,1)]+[("cancelar","Cancelar","")]
        elif m=="lancamento":
            campos=("descricao","valor","pessoa","categoria","atividade","data","forma","documento")
            campo=next((k for k in campos if not d.get(k)),"")
            if not msg.startswith("Informe "+campo+"."):
                return msg
            valores={
                "pessoa":["SEM PESSOA"],
                "categoria":["Material","Fornecedor","Funcionário","Aluguel","Energia","Internet","Imposto","Transporte","Manutenção","Outros"],
                "atividade":["SEM ATIVIDADE"],
                "data":["Hoje","Amanhã"],
                "forma":["Pix","Boleto","Transferência","Dinheiro","Cartão","NÃO DEFINIDA"],
                "documento":["SEM DOCUMENTO"],
            }.get(campo,[])
            op=[(campo+": "+v,v,"") for v in valores]
    elif not m and not c.info.get("fluxo_suspenso"):
        etapa=c.estado[1]["etapas"].get("orcamentos")
        mod="orcamento"
        valores={
            "pagamento":["Pix","À vista","Faturado 30 dias","Faturado 45 dias"],
            "prazo":["5 dias úteis","10 dias úteis","15 dias","30 dias"],
            "validade":["10 dias","15 dias","20 dias","30 dias"],
        }.get(etapa,[])
        pergunta=c.a._WA_ORCAMENTO_PERGUNTAS.get(etapa,"")
        if pergunta and msg.strip()==pergunta:
            op=[(v,v,"") for v in valores]
        if etapa=="escopo_revisao" and "8 — Aprovar escopo" in msg:
            msg=msg.replace("8 — Aprovar escopo","")
            op=[("APROVAR ESCOPO","Aprovar escopo",""),("CANCELAR","Cancelar","")]
        if etapa=="confirmacao" and "*Prévia do orçamento — rascunho*" in msg and "Digite o número da opção:" in msg:
            msg=msg.split("Digite o número da opção:",1)[0].rstrip()
            op=[(str(i),label,"") for i,label in enumerate(("Gerar orçamento","Editar escopo","Editar valor","Editar pagamento","Editar prazo","Editar validade","Cancelar"),1)]
    if not op or mod not in MODULOS or not permitido(c,mod,"criar"):
        return msg
    # Retain all preview text; if the interactive format cannot fit, use the full existing text.
    sufixo="\n\n"+"\n".join(f"{i} · {label[:40]}"+(f" — {desc[:36]}" if desc else "") for i,(_,label,desc) in enumerate(op,1))+"\n\nToque na opção ou digite o número."
    if len(msg)+len(sufixo)>1024:
        return msg
    return mostrar(c,msg,op,passo="atalhos",mod=mod,rascunho=estado_rascunho(c))[0]

def tratar(c,texto,tipo):
    """Return None to preserve the original router. No operation on stale interactive IDs."""
    t=norm(texto).strip("!?. ")
    estado=carregar(c)
    if c.info.get("m")=="gerador" and tipo=="text" and t in ("composicao","menu composicao"):
        import assistente_gerador as g
        return g.menu_composicao(c,sys.modules[__name__])
    if estado and estado["passo"].startswith("gerador_"):
        import assistente_gerador as g
        return g.tratar_composicao(c,sys.modules[__name__],estado,texto,tipo)
    if tipo!="text":
        return ("Use texto ou as opções do menu.",None) if estado else None
    novo=re.fullmatch(r"(?:criar|crie) (?:um |uma )?(cliente|fornecedor|funcionario|produto|servico)",t)
    if novo:
        if estado and estado["passo"] in ("exclusao","edicao","valor_edicao"):
            return "Conclua ou cancele a operação anterior.",None
        return criar(c,novo[1])
    pdf=re.fullmatch(r"(?:pdf|enviar pdf) (?:do |da |de )?(cliente|fornecedor|funcionario|produto|servico|conta a pagar|conta a receber) (?:id )?#?(\d{1,10})",t)
    if pdf:
        mod={"conta a pagar":"pagar","conta a receber":"receber"}.get(pdf[1],pdf[1])
        return pdf_registro(c,mod,int(pdf[2]))
    if t in ("operacoes","menu operacoes") or (t=="8" and c.info.get("m")=="menu" and not estado):
        return principal(c)
    if not estado:
        if t.startswith("gf-op:"):
            return "Opção expirada. Envie OPERAÇÕES.",None
        return entrada_principal(c,t)
    c.travar()
    if carregar(c)!=estado:
        return "Menu alterado. Envie OPERAÇÕES.",None
    if t in ("menu","menu principal","continuar","retomar"):
        limpar(c)
        return None
    passo=estado["passo"]
    mod=estado.get("mod")
    if t in ("cancelar","descartar"):
        if passo=="atalhos":
            limpar(c)
            return None
        if passo in ("edicao","valor_edicao"):
            return aplicar_edicao(c,mod,"cancelar")
        limpar(c)
        return "Operação cancelada. Nenhum registro oficial alterado.",None
    if passo=="valor_edicao":
        if t.startswith("gf-op:"):
            return "Digite o novo conteúdo do campo, ou VOLTAR.",None
        if t=="voltar":
            return menu_edicao(c,mod,"Escolha outro campo.")
        if not texto.strip() or t in ("sim","ok","confirmado","confirmar edicao"):
            return "Informe o novo valor do campo selecionado.",None
        k=estado["campo"]
        comando=(f"Altere {k} para {texto}" if mod=="orcamento" else f"{k}: {texto}")
        return aplicar_edicao(c,mod,comando)
    if passo in ("busca","busca_cliente"):
        if not t or len(texto)>100 or t.startswith("gf-op:"):
            return "Informe um nome, número ou ID válido.",None
        return listar_clientes(c,mod,texto.strip()) if passo=="busca_cliente" else listar(c,mod,estado["acao"],texto.strip(),0)
    match=re.fullmatch(r"gf-op:([a-f0-9]{24}):(\d{1,2})",t)
    if match and match[1]!=estado["nonce"]:
        return "Opção expirada. Envie OPERAÇÕES.",None
    pos=int(match[2] if match else t) if match or re.fullmatch(r"\d{1,2}",t) else 0
    if not pos and t=="voltar":
        pos=next((i for i,(k,*_) in enumerate(estado["opcoes"],1) if k=="voltar"),0)
    if passo=="exclusao" and estado.get("definitiva"):
        if t==f"excluir definitivamente {estado['ref']}":
            return excluir(c,estado)
        if pos==1:
            return modulo(c,mod)
        return "Confirmação inválida. Nada foi excluído. Use o comando com o ID exibido.",None
    if not pos and t=="confirmar exclusao" and passo=="exclusao":
        pos=1
    if passo=="exclusao" and pos==1 and not match and t!="confirmar exclusao":
        return "Toque em Confirmar ou digite CONFIRMAR EXCLUSÃO. Nada foi excluído.",None
    if passo=="edicao" and t=="confirmar edicao":
        return aplicar_edicao(c,mod,"confirmar edição")
    if not 1<=pos<=len(estado["opcoes"]):
        if t.startswith("gf-op:"):
            return "Opção expirada ou inválida. Envie OPERAÇÕES.",None
        if passo!="exclusao" and t not in ("sim","ok","confirmado"):
            # Leave navigation for free-form legacy queries, without feeding button IDs to IA.
            limpar(c)
            return None
        return "Escolha uma opção exibida. Nada foi gravado.",None
    escolha=estado["opcoes"][pos-1][0]
    if passo=="atalhos":
        if estado.get("rascunho")!=estado_rascunho(c):
            limpar(c)
            return "Opção expirada. Envie CONTINUAR.",None
        exigir(c,mod,"criar")
        limpar(c)
        return c.executar(escolha,"text","","")
    if passo=="financeiro":
        if escolha=="sair":
            limpar(c)
            return c.executar("MENU","text","","")
        if escolha=="resumo":
            from assistente_financeiro import consulta
            return financeiro_menu(c,consulta(c,"total financeiro"))
        if escolha=="lancamento":
            limpar(c)
            return c.executar("financeiro","text","","")
        return modulo(c,escolha)
    if passo=="modulos":
        if escolha=="sair":
            limpar(c)
            return c.executar("MENU","text","","")
        if escolha=="cadastros":
            return cadastros(c)
        return modulo(c,escolha)
    if passo=="cadastros":
        return principal(c) if escolha=="voltar" else modulo(c,escolha)
    if passo=="acao":
        if escolha=="voltar":
            return cadastros(c) if mod in CADASTROS else principal(c)
        if escolha=="criar":
            return criar(c,mod)
        if escolha=="mais":
            if pendente(c):
                return "Há um rascunho pendente. Envie CONTINUAR ou CANCELAR.",None
            limpar(c)
            return c.executar("menu os" if mod=="os" else "menu orcamentos","text","","")
        return listar(c,mod,escolha)
    if passo=="cliente":
        if escolha=="voltar":
            return modulo(c,mod)
        if escolha=="buscar":
            c.conn.execute("UPDATE wa_operacoes_menu SET estado=?"+FILTRO,(json.dumps(dict(estado,passo="busca_cliente")),*c.key))
            return "Digite nome ou ID do cliente.",None
        if escolha in ("proxima","anterior"):
            return listar_clientes(c,mod,estado["busca"],estado["pagina"]+(1 if escolha=="proxima" else -1))
        return criar_cliente_selecionado(c,mod,int(escolha.split(":")[1]))
    if passo=="edicao":
        if escolha=="confirmar":
            return aplicar_edicao(c,mod,"confirmar edição")
        if escolha in ("desfazer","cancelar"):
            return aplicar_edicao(c,mod,"voltar" if escolha=="desfazer" else "cancelar")
        k=escolha.split(":",1)[1]
        c.conn.execute("UPDATE wa_operacoes_menu SET estado=?"+FILTRO,(json.dumps(dict(estado,passo="valor_edicao",campo=k)),*c.key))
        return "Informe o novo valor de "+k+". VOLTAR mantém o anterior.",None
    if passo=="lista":
        acao=estado["acao"]
        exigir(c,mod,acao)
        if escolha=="voltar":
            return modulo(c,mod)
        if escolha=="buscar":
            # Empty choices intentionally prohibited: prompt is textual with persisted search state.
            c.conn.execute("UPDATE wa_operacoes_menu SET estado=?"+FILTRO,(json.dumps(dict(estado,passo="busca")), *c.key))
            return "Digite nome, número ou ID para buscar. CANCELAR volta ao menu.",None
        if escolha in ("proxima","anterior"):
            return listar(c,mod,acao,estado["busca"],estado["pagina"]+(1 if escolha=="proxima" else -1))
        rows=dados(c,mod,int(escolha.split(":")[1]))
        if not rows:
            return "Registro não localizado. Envie OPERAÇÕES.",None
        r=rows[0]
        if acao=="editar":
            return editar(c,mod,r)
        if acao=="excluir":
            return confirmar_exclusao(c,mod,r)
        op=[(a,a.capitalize(),"") for a in ("editar","excluir") if permitido(c,mod,a)]
        if permitido(c,mod,"exportar"):
            op.insert(0,("pdf","Enviar PDF","Somente para seu WhatsApp"))
        op.append(("voltar","Voltar",""))
        return mostrar(c,detalhe(mod,r),op,passo="detalhe",mod=mod,ref=r["id"])
    if passo=="detalhe":
        if escolha=="voltar":
            return listar(c,mod,"visualizar")
        rows=dados(c,mod,estado["ref"])
        if not rows:
            return "Registro não localizado. Envie OPERAÇÕES.",None
        if escolha=="pdf":
            return pdf_registro(c,mod,rows[0]["id"])
        return editar(c,mod,rows[0]) if escolha=="editar" else confirmar_exclusao(c,mod,rows[0])
    if passo=="exclusao":
        return excluir(c,estado) if escolha=="confirmar" else modulo(c,mod)
    return "Menu indisponível. Envie OPERAÇÕES.",None
