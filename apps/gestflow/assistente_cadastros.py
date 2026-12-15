# Caminho: apps/gestflow/assistente_cadastros.py
# Último recode: 2026-12-15 01:25:09 (America/Bahia)
# Motivo: Validar novos cadastros com as rotinas oficiais da empresa.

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
    return "Cadastro concluído • " + reg["nome"]
