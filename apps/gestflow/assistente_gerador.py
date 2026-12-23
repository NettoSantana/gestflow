# Caminho: GESTFLOW/apps/gestflow/assistente_gerador.py
# Último recode: 2026-12-22T22:20:13-03:00
# Motivo: Selecionar recursos cadastrados e editar a composição do Gerador sem IA nos cálculos.

import json, re, math, copy, unicodedata
from werkzeug.datastructures import MultiDict
from painel_orcamento_whatsapp import br

CAMPOS = "cliente tipo_servico prazo validade forma_pagamento escopo".split()
PARAM = "margem_material margem_mao_obra margem_custos imposto_percentual administrativo_percentual reserva_percentual".split()
GRUPOS = {
    "material": "descricao unidade quantidade valor_unitario perda_percentual",
    "mao": "funcao pessoas tempo unidade custo_unitario alimentacao_dia transporte_dia",
    "adicional": "descricao funcao valor_unitario percentual",
    "custo": "descricao valor",
}
MODELO = {k: "" for k in CAMPOS + PARAM + ["preco", "lucro_desejado"]}
MODELO["atividades"] = [
    {
        "nome": "",
        "descricao": "",
        "quantidade": 1,
        **{k: [dict.fromkeys(v.split(), "")] for k, v in GRUPOS.items()},
    }
]
REGRAS = """Como orçamentista, redija escopo técnico claro com objetivo, atividades, materiais, limites e prazo.
Não inclua preços, custos, margens, HTML nem comentários internos no escopo. Não acrescente relatórios, registros de resultados, testes, exclusões, reparos ou demais entregas sem solicitação explícita. Não invente fatos, medidas,
datas, diagnósticos ou preços. Liste materiais e funções necessários, deixe valores desconhecidos vazios.
Cada atividade contém insumos por unidade da atividade. Quantidade da atividade é a repetição explícita da composição inteira, nunca dias, pessoas, horas ou quantidade de materiais. Se não houver repetição expressa, use 1. Listas sem itens devem ser []. Não duplique custos. Preserve a composição de uma atividade composta quando só uma parte for editada; separe a nova atividade sem custo até confirmação.
Não presuma que o equipamento seja fornecido pelo cliente só porque ele fornece materiais de consumo. Não assuma equipe, horas, quantidades de recursos, exclusões ou prazos; deixe campos não confirmados vazios. mao.unidade é dia, hora, semana ou mes. Adicional usa percentual da mão de obra ou valor_unitario total fixo.
preco é recomendado, minimo, ideal ou número de venda global. lucro_desejado é líquido em reais, esvazie ao
mudar o preço diretamente. Percentuais em pontos. Mantenha os parâmetros da empresa salvo pedido expresso.
Se o cliente fornece materiais descreva no escopo e retire-os dos custos. Preservar itens sem alteração."""


def numero(x):
    s = str(x if x is not None else "").strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,6})?", s):
        raise ValueError("número")
    return float(s)


def equipe_explicita(texto, ficha, *, extracao=False):
    """Aplique somente quantidade, duração e diária comprovadas pelo texto."""
    normal = " ".join(unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower().split())
    dinheiro = r"(\d{1,9}(?:\.\d{3})*(?:,\d{1,2})?)"
    unidade = r"(dias?|horas?|semanas?|mes(?:es)?)"
    inicial = re.compile(r"\bequipe (?:de )?(\d+) ([a-z]+(?: [a-z]+){0,2}?) por (\d+(?:[.,]\d+)?) "+unidade+
                         r"[,;]? custo por (dia|hora|semana|mes)(?: de)?\s+(?:r\$\s*)?"+dinheiro+r"(?![\d,])")
    ajuste = re.fullmatch(r"([a-z]+(?: [a-z]+){0,2}):\s*(\d+) pessoas?,\s*(\d+(?:[.,]\d+)?) "+unidade+
                          r",\s*custo por pessoa(?: por (dia|hora|semana|mes))?\s+(?:r\$\s*)?"+dinheiro+
                          r"\.?\s*(?:(?:exclua|remova|retire) os outros custos[,.;]?\s*(?:nao ha outros custos\.?)?|nao ha outros custos\.?)?",normal)
    matches = list(inicial.finditer(normal))
    if ajuste and not extracao:
        funcao, pessoas, tempo, un, un_custo, custo = ajuste.groups()
    elif len(matches)==1 and (extracao or matches[0].span()==(0,len(normal.rstrip(".")))):
        pessoas, funcao, tempo, un, un_custo, custo = matches[0].groups()
    else:
        return None
    un = {"dias":"dia","horas":"hora","semanas":"semana","meses":"mes"}.get(un,un)
    if un_custo and un_custo!=un:
        raise ValueError("unidade de custo")
    pessoas, tempo, custo = numero(pessoas), numero(tempo), numero(custo)
    if not pessoas or not tempo or not custo:
        raise ValueError("equipe")
    d=copy.deepcopy(ficha)
    atividades=d.get("atividades") or []
    if len(atividades)!=1:
        if extracao:
            return None
        raise ValueError("atividade da equipe")
    at=atividades[0]
    # A duração explícita da equipe não é o multiplicador da atividade.
    if extracao and len(matches)==1 and numero(at.get("quantidade",1))==tempo:
        antes_equipe=normal[:matches[0].start()]
        if not re.search(r"\d|\b(?:dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|vezes|unidades)\b",antes_equipe):
            at["quantidade"]=1
    itens=at.setdefault("mao",[])
    def chave(s):
        return " ".join(unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().lower().split()).rstrip("s")
    alvo=[i for i in itens if chave(i.get("funcao",""))==chave(funcao)]
    if len(alvo)>1 or (extracao and itens and not alvo):
        if extracao:
            return None
        raise ValueError("função ambígua")
    if not alvo:
        alvo=[{"funcao":funcao.capitalize()}]
        itens.extend(alvo)
    alvo[0].update(pessoas=pessoas,tempo=tempo,unidade=un,custo_unitario=custo)
    # Só excluir custos expressamente descartados pelo usuário; na extração,
    # retirar unicamente a duplicação inequívoca da mesma diária/função.
    if (ajuste or (extracao and len(re.findall(r"\br\$\s*\d",normal))==1)) and re.search(r"\b(?:exclua|remova|retire) os outros custos\b|\bnao ha outros custos\b",normal):
        at["custo"]=[]
    elif extracao and len(itens)==1 and len(re.findall(r"\br\$\s*\d",normal))==1:
        rotulos={f"custo diario {chave(funcao)}",f"custo diario de {chave(funcao)}",
                 f"custo por {un} {chave(funcao)}",f"custo por {un} de {chave(funcao)}",
                 f"diaria {chave(funcao)}",f"diaria de {chave(funcao)}"}
        at["custo"]=[i for i in at.get("custo",[]) if not (
            chave(i.get("descricao","")) in rotulos and numero(i.get("valor"))==custo)]
    return d


def calcular(c, d):
    a = c.a
    c.exigir("gerador_orcamentos", "criar")
    c.exigir("orcamentos", "criar")
    c.exigir("clientes")
    faltam = []
    f = MultiDict()
    for k in CAMPOS:
        v = c.texto(d, k)
        if not v:
            faltam.append(k.replace("_", " "))
        f["gerador_" + k] = v
    cliente = c.cliente(f["gerador_cliente"])
    if not cliente:
        faltam.append("nome exato de um cliente ativo")
    else:
        d["cliente"] = f["gerador_cliente"] = cliente["nome"]
    f["gerador_responsavel"] = c.v["usuario_nome"]
    f["gerador_modo_apresentacao"] = "global"
    f["gerador_data"] = a.hoje_empresa().isoformat()
    for k, default in a.buscar_configuracao_gerador_empresa().items():
        if k in PARAM:
            v = numero(d[k] if str(d.get(k) or "").strip() or d.get(k) == 0 else default)
            if v > 1000 or (k == "imposto_percentual" and v >= 100):
                raise ValueError("percentual")
            f[k] = str(v)
            d[k] = v
    detalhes = []
    for i, at in enumerate(c.lista(d, "atividades"), 1):
        nome = c.texto(at, "nome")
        if not nome:
            faltam.append("nome da atividade")
        aid = f"atividade-{i}"
        qtd = numero(at.get("quantidade", 1))
        if not qtd:
            faltam.append("quantidade de " + nome)
        for k, v in {
            "id": aid,
            "nome": nome,
            "descricao": c.texto(at, "descricao"),
            "quantidade": qtd,
            "ordem": i,
        }.items():
            f.add("atividade_" + k, str(v))
        detalhes.append(f"*{nome}* × {qtd:g}")
        if not any(c.lista(at, grupo) for grupo in GRUPOS):
            faltam.append("composição ou custo confirmado de " + nome)
        for grupo, campos in GRUPOS.items():
            for item in c.lista(at, grupo):
                linha = {}
                for k in campos.split():
                    linha[k] = (
                        c.texto(item, k)
                        if k in {"descricao", "funcao", "unidade"}
                        else numero(item.get(k))
                    )
                if grupo in ("material", "mao") and item.get("cadastro_id"):
                    # Any catalog-backed cost is resolved again on preview/approval.
                    # Never silently use a stale price, a sales price or another tenant.
                    r = cadastro_recurso(c, grupo, item["cadastro_id"])
                    if r:
                        linha.update(dados_recurso(grupo,r,linha["unidade"]))
                    else:
                        linha["valor_unitario" if grupo=="material" else "custo_unitario"]=0
                        faltam.append("cadastro ativo ou permissão para "+grupo)
                rotulo = linha.get("descricao", linha.get("funcao", ""))
                if not rotulo:
                    faltam.append("descrição de " + grupo)
                if grupo == "material":
                    if not item.get("cadastro_id") and not linha["valor_unitario"] and c.pode("produtos"):
                        r = c.unico("produtos", "nome", rotulo)
                        if r and (
                            not linha["unidade"] or linha["unidade"].lower() == r["unidade"].lower()
                        ):
                            linha["valor_unitario"] = numero(r["preco_custo"])
                            linha["unidade"] = r["unidade"]
                    if not all(linha[k] for k in ("unidade", "quantidade", "valor_unitario")):
                        faltam.append("unidade, quantidade e custo de " + rotulo)
                if grupo == "mao":
                    un = linha["unidade"]
                    if not item.get("cadastro_id") and not linha["custo_unitario"] and c.pode("funcionarios"):
                        r = c.unico("funcionarios", "nome", rotulo) or c.unico(
                            "funcionarios", "cargo", rotulo
                        )
                        if r and un in ("dia", "hora", "semana", "mes"):
                            linha["custo_unitario"] = custo_funcionario(r,un)
                    if un not in ("dia", "hora", "semana", "mes") or not all(
                        linha[k] for k in ("tempo", "pessoas", "custo_unitario")
                    ):
                        faltam.append("pessoas, duração, unidade e custo por pessoa de " + rotulo)
                if grupo == "adicional":
                    if bool(linha["percentual"]) == bool(linha["valor_unitario"]):
                        faltam.append("percentual ou custo fixo de " + rotulo)
                    linha.update(
                        tipo="outro",
                        forma_calculo="percentual_mao_obra" if linha["percentual"] else "fixo",
                        exibir_cliente="nao",
                    )
                if grupo == "custo" and not linha["valor"]:
                    faltam.append("valor de " + rotulo)
                item.update({k: v for k, v in linha.items() if k in campos.split()})
                detalhes.append(
                    " • "
                    + rotulo
                    + " · "
                    + ", ".join(
                        k.replace("_", " ") + " " + str(v)
                        for k, v in item.items()
                        if v and k in campos.split() and k != "descricao" and k != "funcao"
                    )
                )
                f.add(grupo + "_atividade_id", aid)
                for k, v in linha.items():
                    f.add(grupo + "_" + k, str(v))
    preco = str(d.get("preco") or "recomendado")
    if preco in ("minimo", "ideal", "recomendado"):
        f["valor_escolhido_tipo"] = preco
    else:
        f.update({"valor_escolhido_tipo": "customizado", "valor_customizado": str(numero(preco))})
        if not numero(preco):
            faltam.append("preço positivo")
    g = c.form(f, a.montar_gerador_orcamento_formulario)
    if numero(d.get("lucro_desejado")):
        valor = (
            g["custo_total"]
            + g["administrativo_valor"]
            + g["reserva_valor"]
            + numero(d["lucro_desejado"])
        ) / (1 - g["imposto_percentual"] / 100)
        f["valor_escolhido_tipo"] = "customizado"
        f["valor_customizado"] = f"{valor:.2f}"
        g = c.form(f, a.montar_gerador_orcamento_formulario)
    if g["custo_total"] <= 0:
        faltam.append("composição dos custos")
    if len(g["adicionais_mao_obra"]) != len(f.getlist("adicional_descricao")):
        faltam.append("base dos adicionais")
    if not math.isfinite(g["valor_escolhido"]) or g["valor_escolhido"] > 999999999:
        raise ValueError("total")
    resumo = "\n".join(
        [
            f"*{g['cliente']} • {g['tipo_servico']}*",
            g["escopo"],
            *detalhes,
            "Prazo · "
            + g["prazo"]
            + " | Validade · "
            + (f["gerador_validade"] or "pendente")
            + " | Pagamento · "
            + g["forma_pagamento"],
            "Acréscimos e encargos • " + ", ".join(k.replace("_", " ") + f" {g[k]:g}%" for k in PARAM),
            "Mínimo "
            + br(g["valor_minimo"])
            + " | Recomendado "
            + br(g["valor_recomendado"])
            + " | Ideal "
            + br(g["valor_ideal"]),
            "*Total "
            + br(g["valor_escolhido"])
            + " • Resultado líquido "
            + br(g["lucro_estimado"])
            + "*",
        ]
    )
    if faltam:
        resumo += "\n*Simulação parcial*. Confira ou informe " + ", ".join(dict.fromkeys(faltam)) + "."
    return resumo, not faltam, g, dict(cliente) if cliente else None


def gravar(c, g, cliente):
    oid = c.a.gerar_orcamento_por_gerador_db(g)
    c.conn.execute(
        """CREATE TABLE IF NOT EXISTS whatsapp_orcamento_rascunhos (
        telefone TEXT NOT NULL,usuario_id INTEGER NOT NULL,empresa_id INTEGER NOT NULL,
        sessao_versao INTEGER NOT NULL,vinculado_em INTEGER NOT NULL,etapa TEXT NOT NULL,
        dados_json TEXT NOT NULL,atualizado_em INTEGER NOT NULL,PRIMARY KEY(telefone,usuario_id,empresa_id))"""
    )
    c.conn.execute(
        """INSERT OR REPLACE INTO whatsapp_orcamento_rascunhos
        (telefone,usuario_id,empresa_id,sessao_versao,vinculado_em,etapa,dados_json,atualizado_em)
        VALUES (?,?,?,?,?,'criado',?,?)""",
        (
            *c.key,
            json.dumps(
                {
                    "orcamento_id": oid,
                    "cliente_id": cliente["id"],
                    "pagamento": g["forma_pagamento"],
                    "prazo": g["prazo"],
                    "validade": g["validade"],
                    "cliente": cliente["nome"],
                    "valor": g["valor_escolhido"],
                }
            ),
            c.a._wa_vinculo_agora(),
        ),
    )
    return "__WA_ORCAMENTO_CRIADO__:" + str(oid)


# Composição guiada: somente modifica a ficha privada; os cadastros são leitura.
RECURSOS = {"mao": ("funcionarios","nome,cargo,custo_dia,custo_hora,custo_mensal"),
            "material": ("produtos","nome,codigo,unidade,preco_custo")}
ROTULOS = {"mao":"Mão de obra","material":"Materiais","atividade":"Atividades"}
UNIDADES = {"hora":"Hora","dia":"Dia","semana":"Semana","mes":"Mês"}


def custo_funcionario(row, unidade):
    campo={"hora":"custo_hora","dia":"custo_dia","semana":"custo_dia","mes":"custo_mensal"}.get(unidade)
    return numero(row[campo])*(5 if unidade=="semana" else 1) if campo else 0


def cadastro_recurso(c, grupo, oid):
    tabela,campos=RECURSOS[grupo]
    if not c.pode(tabela) or not str(oid).isdigit():
        return None
    return c.conn.execute(f"SELECT id,{campos} FROM {tabela} WHERE empresa_id=? AND id=? AND lower(trim(status))='ativo'",
                          (c.eid,int(oid))).fetchone()


def dados_recurso(grupo,row,unidade):
    if grupo=="material":
        return dict(descricao=row["nome"],unidade=row["unidade"],valor_unitario=numero(row["preco_custo"]))
    return dict(funcao=row["nome"],custo_unitario=custo_funcionario(row,unidade))


def permitido_menu(c, estado):
    grupo=estado.get("grupo")
    return (c.info.get("m")=="gerador" and c.pode("clientes") and c.pode("gerador_orcamentos","criar")
            and c.pode("orcamentos","criar") and (grupo not in RECURSOS or c.pode(RECURSOS[grupo][0])))


def menu_composicao(c, op, aviso=""):
    c.acesso("gerador")
    escolhas=[("atividade","Atividades","")]
    escolhas += [(g,ROTULOS[g],"Cadastro ativo") for g,(t,_) in RECURSOS.items() if c.pode(t)]
    escolhas += [("previa","Visualizar prévia",""),("sair","Dados da proposta","Prazo, pagamento, validade e escopo")]
    return op.mostrar(c,(aviso+"\n" if aviso else "")+"*Gerador • Composição*\nCliente: "+str(c.info.get("d",{}).get("cliente") or "pendente"),
                      escolhas,passo="gerador_inicio",mod="gerador",rascunho=op.estado_rascunho(c))


def tratar_composicao(c, op, estado, texto, tipo):
    """Menu por atividade e ID; nonce e assinatura impedem escolhas atrasadas."""
    t=op.norm(texto).strip("!?. ")
    if tipo!="text":
        return "Use texto ou as opções da composição.",None
    if t in ("composicao","menu composicao"):
        return menu_composicao(c,op)
    from assistente_whatsapp_ia import saudacao, pergunta_campos, resposta_campos
    if saudacao(texto):
        return saudacao(texto)+" A composição foi preservada. Continue a etapa ou envie COMPOSIÇÃO.",None
    if pergunta_campos(texto):
        return resposta_campos(),None
    if t=="gerar orcamento" and estado["passo"]!="gerador_inicio":
        return "Conclua a seleção ou envie CONTINUAR para revisar antes de gerar.",None
    if t in ("menu","menu principal","continuar","retomar","cancelar","descartar","cancelar rascunho"):
        op.limpar(c)
        return None
    c.travar()
    if not permitido_menu(c,estado):
        op.limpar(c)
        return "Acesso à composição indisponível. Nenhum cadastro alterado.",None
    if estado.get("rascunho")!=op.estado_rascunho(c):
        op.limpar(c)
        return "Opção expirada. Envie COMPOSIÇÃO para consultar o rascunho atual.",None
    passo=estado["passo"].removeprefix("gerador_")
    d=copy.deepcopy(c.info.get("d",{})); atividades=d.setdefault("atividades",[])
    grupo=estado.get("grupo"); ai=estado.get("ai",0); ix=estado.get("ix",0)
    pagina=estado.get("pagina",0)
    match=re.fullmatch(r"gf-op:([a-f0-9]{24}):(\d{1,2})",t)
    if t.startswith("gf-op:") and (not match or match[1]!=estado["nonce"]):
        return "Opção expirada. Envie COMPOSIÇÃO.",None
    pos=int(match[2] if match else t) if match or re.fullmatch(r"\d{1,2}",t) else 0
    escolha=estado["opcoes"][pos-1][0] if 1<=pos<=len(estado["opcoes"]) else ""
    if t=="voltar": escolha="voltar"
    def mostrar(p,titulo,escolhas,**kwargs):
        resposta=op.mostrar(c,titulo,escolhas,passo="gerador_"+p,mod="gerador",
                          rascunho=op.estado_rascunho(c),**kwargs)
        # A digit such as 1 is a quantity, not a numbered navigation option.
        if p in ("nome","qtd_at","busca","quantidade"):
            return titulo+" Envie VOLTAR para retornar.",None
        return resposta
    def salvar():
        nonlocal c
        hist=(c.info.get("hist",[])+[copy.deepcopy(c.info.get("d",{}))])[-4:]
        c.salvar(dict(c.info,d=d,hist=hist,assinatura=""))
        c=op.contexto_atual(c)
    def voltar():
        return menu_composicao(c,op)
    def paginar(escolhas,p):
        linhas=escolhas[p*6:p*6+6]
        if p: linhas.append(("anterior","Página anterior",""))
        if len(escolhas)>(p+1)*6: linhas.append(("proxima","Mais opções",""))
        return linhas
    def listar_atividades(g,p=0):
        linhas=paginar([("at:"+str(i),str(a.get("nome") or "Atividade"),"Quantidade "+str(a.get("quantidade",1)))
                        for i,a in enumerate(atividades)],p)
        linhas += [("incluir","Criar atividade",""),("voltar","Voltar","")]
        return mostrar("atividades","*Escolha a atividade*",linhas,grupo=g,pagina=p)
    def atividade_menu():
        at=atividades[ai]
        return mostrar("atividade",f"*{at['nome']}* • Quantidade {at.get('quantidade',1)}",
                       [("qtd","Editar quantidade","Repetições da atividade inteira"),("nome","Editar nome",""),
                        ("excluir","Excluir atividade","Da composição, com seus itens"),("voltar","Voltar","")],
                       grupo="atividade",ai=ai)
    def itens(p=0,aviso=""):
        lst=atividades[ai].setdefault(grupo,[])
        linhas=paginar([("item:"+str(i),str(x.get("funcao" if grupo=="mao" else "descricao") or "Item"),
                        ("Pessoas "+str(x.get("pessoas",""))+" / "+str(x.get("tempo",""))+" "+str(x.get("unidade",""))) if grupo=="mao"
                        else "Qtd "+str(x.get("quantidade",""))+" "+str(x.get("unidade","")))
                       for i,x in enumerate(lst)],p)
        linhas += [("incluir","Adicionar do cadastro",""),("voltar","Voltar","")]
        return mostrar("itens",(aviso+"\n" if aviso else "")+f"*{ROTULOS[grupo]} • {atividades[ai]['nome']}*",linhas,
                       grupo=grupo,ai=ai,pagina=p)
    def catalogo(busca="",p=0):
        tabela,campos=RECURSOS[grupo]; c.exigir(tabela)
        rs=c.conn.execute(f"SELECT id,{campos} FROM {tabela} WHERE empresa_id=? AND lower(trim(status))='ativo' ORDER BY nome,id",
                          (c.eid,)).fetchall()
        linhas=[]
        for r in rs:
            if busca and not any(op.norm(busca) in op.norm(x) for x in (r["nome"],r["cargo" if grupo=="mao" else "codigo"],str(r["id"]))):
                continue
            custo=custo_funcionario(r,"dia") if grupo=="mao" else numero(r["preco_custo"])
            detalhe=(br(custo)+(" / dia" if grupo=="mao" else " / "+str(r["unidade"])) if custo else "Sem custo")
            detalhe+=" • #"+str(r["id"])
            referencia=r["cargo" if grupo=="mao" else "codigo"]
            if referencia: detalhe+=" • "+str(referencia)
            linhas.append(("cad:"+str(r["id"]),r["nome"],detalhe))
        ops=paginar(linhas,p)+[("buscar","Buscar cadastro",""),("voltar","Voltar","")]
        return mostrar("catalogo","*Selecione um cadastro ativo*"+(" — nenhum encontrado" if not linhas else ""),ops,
                       grupo=grupo,ai=ai,busca=busca,pagina=p)
    def item_menu():
        x=atividades[ai][grupo][ix]
        nome=x.get("funcao" if grupo=="mao" else "descricao","")
        campos="pessoas tempo unidade custo_unitario" if grupo=="mao" else "quantidade unidade valor_unitario"
        return mostrar("item","*"+str(nome)+"*\n"+"\n".join(k.replace("_"," ")+": "+str(x.get(k,"")) for k in campos.split()),
                       [("editar","Editar quantidade/tempo",""),("excluir","Excluir item","Apenas do rascunho"),("voltar","Voltar","")],
                       grupo=grupo,ai=ai,ix=ix)
    def quantidade(oid,indice=None):
        return mostrar("quantidade","Informe pessoas e duração (ex.: 2 3)." if grupo=="mao" else "Informe a quantidade do material.",
                       [("voltar","Voltar","")],grupo=grupo,ai=ai,oid=oid,ix=indice)
    def finalizar(oid,values,indice=None):
        r=cadastro_recurso(c,grupo,oid)
        if not r: return itens(aviso="Cadastro não disponível. Nenhum item alterado.")
        values.update(dados_recurso(grupo,r,values.get("unidade","")))
        if not values.get("custo_unitario" if grupo=="mao" else "valor_unitario") or (grupo=="material" and not values.get("unidade")):
            return itens(aviso="Cadastro sem custo/unidade para esta escolha. Confira o cadastro no painel.")
        lst=atividades[ai].setdefault(grupo,[])
        if indice is None:
            if any(str(x.get("cadastro_id"))==str(oid) or op.norm(x.get("funcao" if grupo=="mao" else "descricao"))==op.norm(r["nome"]) for x in lst):
                return itens(aviso="Item já existente. Selecione-o para editar.")
            lst.append(dict(values,cadastro_id=int(oid)))
        else:
            lst[indice].update(values,cadastro_id=int(oid))
        salvar()
        return itens(aviso="Item atualizado no rascunho.")
    if passo=="inicio":
        if escolha in ROTULOS: return listar_atividades(escolha)
        if escolha in ("previa","sair"):
            op.limpar(c)
            return c.revisar("gerador",d,c.info.get("hist",[])) if escolha=="previa" else ("Informe serviço, escopo, prazo, validade, pagamento ou outros custos. Envie COMPOSIÇÃO para voltar às escolhas.",None)
        if not match and not t.isdigit() and t!="voltar":
            op.limpar(c); return None
        return voltar()
    if passo=="atividades":
        if escolha=="voltar": return voltar()
        if escolha in ("proxima","anterior"): return listar_atividades(grupo,pagina+(1 if escolha=="proxima" else -1))
        if escolha=="incluir": return mostrar("nome","Digite o nome da nova atividade.",[("voltar","Voltar","")],grupo=grupo,ai=None)
        if escolha.startswith("at:"):
            ai=int(escolha[3:])
            return atividade_menu() if grupo=="atividade" else itens()
    if passo=="nome":
        if escolha=="voltar" and (match or t=="voltar"): return listar_atividades(grupo)
        if not match and 2<=len(texto.strip())<=150 and not any(ch in texto for ch in "\n\r") and not texto.strip().isdigit():
            nome=texto.strip()
            if any(i!=ai and op.norm(at["nome"])==op.norm(nome) for i,at in enumerate(atividades)):
                return "Atividade já existente. Informe outro nome ou VOLTAR.",None
            if ai is None:
                atividades.append(dict(nome=nome,descricao="",quantidade=1,**{g:[] for g in GRUPOS}))
                ai=len(atividades)-1
            else: atividades[ai]["nome"]=nome
            salvar()
            return atividade_menu() if grupo=="atividade" else itens()
    if passo=="atividade":
        if escolha=="voltar": return listar_atividades(grupo)
        if escolha=="nome": return mostrar("nome","Digite o novo nome.",[("voltar","Voltar","")],grupo=grupo,ai=ai)
        if escolha=="qtd": return mostrar("qtd_at","Digite quantas vezes a atividade inteira se repete. Não é o prazo.",[("voltar","Voltar","")],grupo=grupo,ai=ai)
        if escolha=="excluir": return mostrar("excluir_atividade","Excluir esta atividade e sua composição do rascunho?",[("confirmar","Excluir atividade",""),("voltar","Voltar","")],grupo=grupo,ai=ai)
    if passo=="qtd_at":
        if escolha=="voltar" and (match or t=="voltar"): return atividade_menu()
        try: n=numero(texto)
        except ValueError: n=0
        if n>0:
            atividades[ai]["quantidade"]=n; salvar(); return atividade_menu()
    if passo=="excluir_atividade":
        if escolha=="confirmar": atividades.pop(ai); salvar(); return listar_atividades(grupo)
        if escolha=="voltar": return atividade_menu()
    if passo=="itens":
        if escolha=="voltar": return listar_atividades(grupo)
        if escolha in ("proxima","anterior"): return itens(pagina+(1 if escolha=="proxima" else -1))
        if escolha=="incluir": return catalogo()
        if escolha.startswith("item:"): ix=int(escolha[5:]); return item_menu()
    if passo=="catalogo":
        if escolha=="voltar": return itens()
        if escolha in ("proxima","anterior"): return catalogo(estado["busca"],pagina+(1 if escolha=="proxima" else -1))
        if escolha=="buscar": return mostrar("busca","Digite nome, cargo, código ou ID.",[("voltar","Voltar","")],grupo=grupo,ai=ai)
        if escolha.startswith("cad:"): return quantidade(int(escolha[4:]))
    if passo=="busca":
        if escolha=="voltar" and (match or t=="voltar"): return catalogo()
        if not match and 1<=len(texto.strip())<=120: return catalogo(texto.strip())
    if passo=="item":
        if escolha=="voltar": return itens()
        if escolha=="excluir": return mostrar("excluir_item","Excluir somente este item do rascunho?",[("confirmar","Excluir item",""),("voltar","Voltar","")],grupo=grupo,ai=ai,ix=ix)
        if escolha=="editar":
            oid=atividades[ai][grupo][ix].get("cadastro_id")
            if not oid: return "Item manual. Edite pelo comando de texto existente ou exclua e selecione o cadastro.",None
            return quantidade(oid,ix)
    if passo=="excluir_item":
        if escolha=="voltar": return item_menu()
        if escolha=="confirmar": atividades[ai][grupo].pop(ix); salvar(); return itens(aviso="Item removido somente do rascunho.")
    if passo=="quantidade":
        if escolha=="voltar" and (match or t=="voltar"): return itens()
        if not match:
            try: nums=[numero(x) for x in texto.split()]
            except ValueError: nums=[]
            if grupo=="material" and len(nums)==1 and nums[0]>0:
                return finalizar(estado["oid"],dict(quantidade=nums[0]),estado["ix"])
            if grupo=="mao" and len(nums)==2 and nums[0]>0 and nums[0].is_integer() and nums[1]>0:
                return mostrar("unidade","Selecione a unidade de duração.",[(k,v,"") for k,v in UNIDADES.items()]+[("voltar","Voltar","")],
                               grupo=grupo,ai=ai,oid=estado["oid"],ix=estado["ix"],valores=dict(pessoas=nums[0],tempo=nums[1]))
    if passo=="unidade":
        if escolha=="voltar": return quantidade(estado["oid"],estado["ix"])
        if escolha in UNIDADES: return finalizar(estado["oid"],dict(estado["valores"],unidade=escolha),estado["ix"])
    return "Escolha uma opção exibida ou informe o valor solicitado. Nenhum registro oficial alterado.",None
