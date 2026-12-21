# Caminho: GESTFLOW/apps/gestflow/assistente_os.py
# Último recode: 2026-12-21T20:16:17-03:00
# Motivo: Filtrar OS em aberto pelos status não concluídos e não cancelados da empresa.

import io, re
from datetime import date, time
from assistente_gerador import numero

MODELO = dict.fromkeys(
    "cliente tecnico data_previsao hora_entrada relato_cliente equipamento local_servico diagnostico observacoes".split(),
    "",
)
MODELO["itens"] = [
    {"tipo": "produto ou servico", "descricao": "", "quantidade": "", "valor_unitario": ""}
]
REGRAS = """Nova ordem de serviço. data_previsao em AAAA-MM-DD e hora_entrada HH:MM. Não invente técnico.
Use relato_cliente para o trabalho pedido. Itens somente quando informados, sem preços presumidos."""


def preparar(c, d):
    a = c.a
    c.exigir("ordens_servico", "criar")
    c.exigir("clientes")
    cli = c.cliente(c.texto(d, "cliente"))
    if not cli:
        return "Qual o nome exato do cliente ativo da OS?", False, None
    d["cliente"] = cli["nome"]
    f = {"os_" + k: c.texto(d, k) for k in MODELO if k != "itens"}
    if not f["os_tecnico"]:
        return "Informe o técnico ativo.", False, None
    if not f["os_relato_cliente"]:
        return "Informe o serviço solicitado.", False, None
    try:
        if not f["os_data_previsao"]:
            return "Informe a previsão da OS.", False, None
        date.fromisoformat(f["os_data_previsao"])
        if f["os_hora_entrada"]:
            time.fromisoformat(f["os_hora_entrada"])
    except ValueError:
        return "Confira data e horário da OS.", False, None
    f.update(os_responsavel=c.v["usuario_nome"], os_data_abertura=a.hoje_empresa().isoformat())
    itens = []
    totais = {"produto": 0, "servico": 0}
    for i in c.lista(d, "itens"):
        q = numero(i.get("quantidade"))
        p = numero(i.get("valor_unitario"))
        tipo = c.norm(c.texto(i, "tipo"))
        nome = c.texto(i, "descricao")
        if not q or tipo not in totais or not nome or not str(i.get("valor_unitario", "")).strip():
            return "Informe tipo, quantidade e descrição de cada item.", False, None
        sub = round(q * p, 2)
        totais[tipo] += sub
        itens.append(
            dict(
                tipo_item=tipo,
                descricao=nome,
                quantidade=str(q),
                valor_unitario=str(p),
                desconto="0",
                subtotal=str(sub),
                detalhes="",
            )
        )
    f.update(
        os_total_produtos=str(totais["produto"]),
        os_total_servicos=str(totais["servico"]),
        os_valor_total=f"{sum(totais.values()):.2f}",
    )
    os = c.form(f, a.montar_ordem_servico_formulario)
    erro = a.validar_ordem_servico_para_salvar(os, itens, permitir_dados_equipamento=True)
    if erro:
        return erro, False, None
    msg = "*Nova OS*\n" + "\n".join(k[3:].replace("_", " ") + " · " + v for k, v in f.items() if v)
    for i in itens:
        msg += f"\n{i['descricao']} × {i['quantidade']} · R$ {i['subtotal']}"
    return msg, True, os, itens


def gravar(c, os, itens):
    oid = c.a.salvar_ordem_servico_db(os, itens)
    return f"{os['numero']} criada. ID {oid}. Para o relatório envie PDF OS {oid}."


def listar(c):
    c.exigir("ordens_servico")
    rows = c.conn.execute(
        "SELECT id,numero,cliente,status,data_previsao FROM ordens_servico WHERE empresa_id=? ORDER BY id DESC LIMIT 15",
        (c.eid,),
    )
    return (
        "*Últimas OS*\n"
        + "\n".join(f"ID {r[0]} • {r[1]} • {r[2]} • {r[3]} • {r[4] or ''}" for r in rows)
        + "\nUse PDF OS, INICIAR OS, EXECUÇÃO OS ou FINALIZAR OS seguido do ID."
    )


def revisar(c, d):
    a = c.a
    acao = d["acao"]
    c.exigir("ordens_servico", "editar" if acao in ("execucao", "foto") else "aprovar")
    os = a.buscar_ordem_servico_por_id(d["id"])
    if (
        not os
        or int(os["empresa_id"]) != c.eid
        or os.get("finalizado_em")
        or a.status_final_operacional("ordens_servico", os["status"])
    ):
        return "OS indisponível ou já finalizada.", False, None
    msg = f"*{os['numero']} • {os['cliente']} • {os['status']}*\n"
    if acao in ("execucao", "foto"):
        return msg + d["nota"], True, os, d
    opcoes = a.listar_status_operacional_configurados("ordens_servico")
    validos = [
        r
        for r in opcoes
        if (
            r.get("final")
            if acao == "finalizar"
            else not r.get("final") and re.search("execu|andamento|iniciad", c.norm(r["nome"]))
        )
    ]
    if d.get("nota"):
        validos = [r for r in validos if c.norm(d["nota"]) in (c.norm(r["nome"]), c.norm(r["codigo"]))]
    if len(validos) != 1:
        return (
            "Indique o status exato após o ID ou utilize o painel. Opções: "
            + ", ".join(r["nome"] for r in validos),
            False,
            None,
        )
    msg += "Alterar para " + validos[0]["nome"]
    if acao == "finalizar":
        msg += ". A conclusão dispara as integrações configuradas da OS."
    return msg, True, os, validos[0]["codigo"]


def atualizar(c, os, valor):
    a = c.a
    oid = os["id"]
    if isinstance(valor, dict):
        if valor["acao"] == "execucao":
            c.conn.execute(
                "UPDATE ordens_servico SET servico_executado=? WHERE empresa_id=? AND id=?",
                ((str(os.get("servico_executado") or "") + "\n" + valor["nota"]).strip(), c.eid, oid),
            )
            return "Execução registrada na " + os["numero"]
        blob, mime = a._wa_baixar_midia(valor["mid"], valor["phone"], True)
        if mime not in ("image/jpeg", "image/png"):
            raise ValueError("foto")
        data = {
            "foto": (io.BytesIO(blob), "foto." + mime.split("/")[1]),
            "tipo": valor["lado"],
            "titulo": valor["nota"],
        }
        resp = c.form(data, lambda: a.upload_foto_ordem_servico_edicao(oid))
    else:
        resp = c.form(
            {"status": valor, "confirmar_finalizacao": "sim"},
            lambda: a.atualizar_status_ordem_servico(oid),
        )
    if isinstance(resp, tuple) or not resp.get_json().get("ok"):
        raise ValueError("OS")
    return resp.get_json().get("mensagem") or "OS atualizada."


def pdf(c, oid):
    c.exigir("ordens_servico", "exportar")
    os = c.a.buscar_ordem_servico_por_id(oid)
    if not os or int(os["empresa_id"]) != c.eid:
        return "OS não encontrada."
    return "__WA_OS_PDF__:" + str(oid)


def consulta(c, t):
    from assistente_modulos import periodo, norm
    c.exigir("ordens_servico")
    try:
        inicio, fim = periodo(t, c.a.hoje_empresa())
    except ValueError:
        return "Confira o período."
    if inicio > fim:
        return "Confira a ordem das datas."
    rows = [dict(r) for r in c.conn.execute(
        "SELECT id,numero,cliente,status,data_previsao,data_abertura,tecnico,relato_cliente FROM ordens_servico WHERE empresa_id=? ORDER BY id DESC", (c.eid,))]
    estados = c.a.listar_status_operacional_configurados("ordens_servico")
    codigos = {norm(str(e["codigo"]).replace("_"," ")): e["codigo"] for e in estados}
    codigos.update({norm(e["nome"]): e["codigo"] for e in estados})
    em_aberto = bool(re.search(r"\bem aberto\b", t))
    abertos = {str(e["codigo"]) for e in estados if not e.get("final") and not re.search(r"cancel|finaliz|conclu", norm(str(e["codigo"])+" "+str(e["nome"])))}
    status = next((v for k,v in sorted(codigos.items(),key=lambda x:len(x[0]),reverse=True) if re.search(r"\b"+re.escape(k)+r"(?:s)?\b",t)), "")
    if not status:
        aliases = {"aberta":"aberto", "abertas":"aberto", "finalizada":"finalizado", "finalizadas":"finalizado",
                   "cancelada":"cancelado", "canceladas":"cancelado", "em andamento":"em andamento"}
        status = next((codigos[v] for k,v in aliases.items() if k in t and v in codigos), "")
    numero = re.search(r"\b(os-\d{4}-\d+|os\s+#?\d{1,10}|id\s+\d{1,10})\b", t)
    nomes = sorted({norm(r["cliente"]) for r in rows if r["cliente"]}, key=len, reverse=True)
    cliente = next((n for n in nomes if re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",t)), "")
    if not cliente:
        m = re.search(r"\b(?:os|ordens? de servico) (?:da|do|de|para|cliente) (.+?)(?=\s+(?:hoje|amanha|ontem|neste|no mes|na semana|abertas|finalizadas|em andamento|de \d)|$)",t)
        if m:
            cliente=m[1].strip()
    if numero:
        ref=numero[1].split()[-1].lstrip("#")
        rows=[r for r in rows if ref in (str(r["id"]), norm(r["numero"]))]
    tecnico = re.search(r"\btecnico (.+?)(?=\s+(?:hoje|amanha|neste|no mes|na semana)|$)",t)
    encontrados=[r for r in rows if (not cliente or cliente in norm(r["cliente"] or ""))
                 and (str(r["status"]) in abertos if em_aberto else not status or str(r["status"]) == status)
                 and (not tecnico or tecnico[1] in norm(r["tecnico"] or ""))
                 and (inicio=="0000-00-00" and fim=="9999-12-31" or inicio <= str(r["data_abertura"] if "abertura" in t else r["data_previsao"] or "") <= fim)]
    if not encontrados:
        return "Nenhuma OS encontrada para esta consulta."
    msg=f"*Ordens de serviço — {len(encontrados)} registro(s)*"
    if re.search(r"\b(?:quantos|quantas|quantidade|total)\b", t):
        return msg
    if numero and len(encontrados)==1:
        r=encontrados[0]
        return (f"{r['numero']} • ID {r['id']} • {r['cliente']} • {r['status']}\nTécnico: {r['tecnico'] or 'Não informado'}"
                f"\nPrevisão: {r['data_previsao'] or 'Não informada'}\nServiço: {r['relato_cliente'] or 'Não informado'}")
    return msg+"\n"+"\n".join(f"ID {r['id']} • {r['numero']} • {r['cliente']} • {r['status']} • {r['data_previsao'] or '-'}" for r in encontrados[:15]) + ("\nRefine os filtros para ver outros registros." if len(encontrados)>15 else "")+"\nEnvie PDF OS e o ID para o relatório."
