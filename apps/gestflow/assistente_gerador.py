# Caminho: GESTFLOW/apps/gestflow/assistente_gerador.py
# Último recode: 2026-12-22T21:48:28-03:00
# Motivo: Validar equipe explicitamente informada e impedir o lançamento duplicado do custo diário.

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
Cada atividade contém insumos por unidade da atividade. Listas sem itens devem ser []. Não duplique custos. Preserve a composição de uma atividade composta quando só uma parte for editada; separe a nova atividade sem custo até confirmação.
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
    if ajuste and re.search(r"\b(?:exclua|remova|retire) os outros custos\b|\bnao ha outros custos\b",normal):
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
                rotulo = linha.get("descricao", linha.get("funcao", ""))
                if not rotulo:
                    faltam.append("descrição de " + grupo)
                if grupo == "material":
                    if not linha["valor_unitario"] and c.pode("produtos"):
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
                    if not linha["custo_unitario"] and c.pode("funcionarios"):
                        r = c.unico("funcionarios", "nome", rotulo) or c.unico(
                            "funcionarios", "cargo", rotulo
                        )
                        if r and un in ("dia", "hora"):
                            linha["custo_unitario"] = numero(r["custo_" + un])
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
