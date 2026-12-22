# Caminho: GESTFLOW/apps/gestflow/assistente_cadastros.py
# Último recode: 2026-12-22T20:30:03-03:00
# Motivo: Apresentar o ID real após criação de cadastro, sem mudar o método de gravação.

import re

TIPOS = {
    "cliente": "clientes",
    "fornecedor": "fornecedores",
    "produto": "produtos",
    "servico": "servicos",
    "funcionario": "funcionarios",
}
CAMPOS = {
    "cliente": "nome documento telefone email cidade",
    "fornecedor": "nome documento telefone email cidade categoria observacoes",
    "funcionario": "nome cpf telefone email cidade cargo salario_base observacoes",
    "produto": "nome codigo unidade categoria preco_custo preco_venda observacoes",
    "servico": "nome codigo unidade categoria custo valor_venda tempo_estimado observacoes",
}
MODELO = {
    "tipo": "cliente | fornecedor | funcionario | produto | servico",
    **dict.fromkeys(sorted(set(" ".join(CAMPOS.values()).split())), ""),
}
REGRAS = "Novo cadastro. Use só os campos aplicáveis. Nunca preencha um dado por suposição. Valores monetários em reais com vírgula decimal sem milhar."


def preparar(c, d):
    tipo = c.texto(d, "tipo")
    if tipo not in TIPOS:
        return (
            "Qual cadastro deseja criar? Cliente, fornecedor, produto, serviço ou funcionário?",
            False,
            None,
        )
    tabela = TIPOS[tipo]
    c.exigir(tabela, "criar")
    campos = {k: c.texto(d, k) for k in CAMPOS[tipo].split()}
    campos["status"] = "ativo"
    obrig = {
        "fornecedor": ["categoria"],
        "funcionario": ["cargo"],
        "servico": ["unidade", "valor_venda"],
        "produto": ["unidade", "preco_venda"],
    }
    for k in ["nome"] + obrig.get(tipo, []):
        if not campos[k]:
            return "Informe " + k.replace("_", " ") + " para o cadastro.", False, None
    for k in ("salario_base", "preco_custo", "preco_venda", "custo", "valor_venda"):
        if campos.get(k) and not re.fullmatch(r"\d{1,9}([,.]\d{1,2})?", campos[k]):
            return "Confira o valor de " + k + ".", False, None
    mapa = {k.replace("_", " "): i for i, k in enumerate(campos)}
    reg = getattr(c.a, "montar_" + tipo + "_importado")(list(campos.values()), mapa)
    erro = getattr(c.a, "validar_" + tipo + "_para_salvar")(reg)
    if erro:
        return erro, False, None
    for k in ("nome", "codigo", "documento", "cpf"):
        if not campos.get(k):
            continue

        def norm(t):
            return re.sub(r"\D", "", t) if k in ("cpf", "documento") else c.norm(t)

        recebido = norm(campos[k])
        if not recebido or norm(str(reg.get(k) or "")) != recebido:
            return "Confira " + k + " antes de salvar.", False, None
        if any(
            norm(str(r[0] or "")) == recebido
            for r in c.conn.execute(f"SELECT {k} FROM {tabela} WHERE empresa_id=?", (c.eid,))
        ):
            return "Já existe cadastro com esse " + k + ". Corrija ou envie CANCELAR.", False, None
    return (
        "*Cadastro de "
        + tipo
        + "*\n"
        + "\n".join(k.replace("_", " ") + " · " + str(reg.get(k, "")) for k, v in campos.items() if v),
        True,
        (tipo, reg),
    )


def gravar(c, par):
    tipo, reg = par
    getattr(c.a, "salvar_" + tipo + "_db")(reg)
    ids=c.conn.execute(f"SELECT id FROM {TIPOS[tipo]} WHERE empresa_id=? AND nome=?",
                       (c.eid,reg["nome"])).fetchall()
    identificacao=" • ID "+str(ids[0]["id"]) if len(ids)==1 else ""
    return "Cadastro concluído • " + reg["nome"] + identificacao


def consulta(c, t):
    from assistente_modulos import norm
    tipos = {"cliente": r"clientes?", "fornecedor": r"fornecedores?|fornecedor", "produto": r"produtos?",
             "servico": r"servicos?", "funcionario": r"funcionarios?"}
    selecionados = [k for k,v in tipos.items() if re.search(r"\b(?:"+v+r")\b", t)]
    if not selecionados:
        generico = (re.search(r"\bcadastros? (?:de |da |do )(.+)$", t)
                    or re.search(r"\b(?:empresa|pessoa)\s+(.+?)\s+(?:nos?|nas?) (?:meus? |minhas? )?cadastros?\b", t))
        if generico:
            nome = generico[1].strip(" .?!")
            resultados = []
            for chave, tabela in TIPOS.items():
                if not c.pode(tabela):
                    continue
                if any(nome in norm(r[0] or "") for r in c.conn.execute(
                        f"SELECT nome FROM {tabela} WHERE empresa_id=?", (c.eid,))):
                    resultados.append(chave)
            if len(resultados) == 1:
                return consulta(c, "consulte " + resultados[0] + " " + nome)
    if len(selecionados)!=1:
        return "Informe qual cadastro deseja consultar: clientes, fornecedores, produtos, serviços ou funcionários."
    tipo=selecionados[0]
    tabela=TIPOS[tipo]
    c.exigir(tabela)
    # Explicit allowlist: never disclose CPF, remuneration, or account credentials in a query.
    cols=["id","nome","status"] + (["codigo","unidade"] if tipo in ("produto","servico") else ["cidade"] if tipo in ("cliente","fornecedor","funcionario") else [])
    if tipo=="funcionario":
        cols.append("cargo")
    rows=[dict(r) for r in c.conn.execute(f"SELECT {','.join(cols)} FROM {tabela} WHERE empresa_id=? ORDER BY nome,id",(c.eid,))]
    busca=re.search(r"\b(?:nome|chamad[oa]s?|codigo|id)\s*[:#]?\s+(.+)$",t)
    nomes=sorted({norm(r["nome"]) for r in rows if r["nome"]},key=len,reverse=True)
    filtro=busca[1].strip() if busca else next((n for n in nomes if re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",t)), "")
    if not filtro:
        busca=re.search(r"\b(?:"+tipos[tipo]+r")\s+(?:de |da |do )?(.+)$",t)
        if busca and not re.fullmatch(r"(?:(?:esta|estao|sao)\s+(?=(?:cadastrad|(?:in)?ativ)))?(?:(?:ativos?|ativas?|inativos?|inativas?|cadastrad[oa]s?|todos|todas|existem|temos|tenho|eu|no sistema|da empresa)\s*)+",busca[1]):
            filtro=busca[1].strip()
    status="inativo" if re.search(r"\binativ",t) else "ativo" if re.search(r"\bativ",t) else ""
    encontrados=[r for r in rows if (not filtro or filtro in norm(r["nome"]) or filtro==str(r["id"]) or filtro==norm(r.get("codigo","")))
                 and (not status or norm(r["status"])==status)]
    if not encontrados:
        return "Nenhum cadastro encontrado para esta consulta."
    titulo = {"servico": "Serviços", "funcionario": "Funcionários"}.get(tipo, tabela.capitalize())
    msg=f"*{titulo} — {len(encontrados)} registro(s)*"
    if re.search(r"\b(?:quantos|quantas|quantidade|total)\b",t):
        return msg
    return msg+"\n"+"\n".join(" • ".join(str(r[k]) for k in cols if r[k] not in (None,"")) for r in encontrados[:20]) + ("\nRefine por nome ou ID." if len(encontrados)>20 else "")
