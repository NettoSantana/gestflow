# Caminho: apps/gestflow/assistente_financeiro.py
# Último recode: 2026-12-15 01:25:09 (America/Bahia)
# Motivo: Consultar títulos e confirmar baixas sem duplicar os lançamentos existentes.

import re
from datetime import timedelta
from painel_orcamento_whatsapp import br


def consulta(c, t):
    c.exigir("financeiro")
    hoje = c.a.hoje_empresa()
    inicio = "0000-00-00"
    fim = "9999-12-31"
    filtro = "status IN ('aberto','vencido')"
    if "vencid" in t or "atras" in t:
        fim = (hoje - timedelta(days=1)).isoformat()
    elif "hoje" in t:
        inicio = fim = hoje.isoformat()
    elif "amanha" in t:
        inicio = fim = (hoje + timedelta(days=1)).isoformat()
    elif "mes" in t:
        ini = hoje.replace(day=1)
        inicio = ini.isoformat()
        fim = ((ini + timedelta(days=32)).replace(day=1) - timedelta(days=1)).isoformat()
    elif "semana" in t:
        inicio = (hoje - timedelta(days=hoje.weekday())).isoformat()
        fim = (hoje + timedelta(days=6 - hoje.weekday())).isoformat()
    elif "30 dias" in t:
        inicio = hoje.isoformat()
        fim = (hoje + timedelta(days=30)).isoformat()
    msg = []
    for tipo in ("pagar", "receber"):
        if ("pagar" in t or "receber" in t) and tipo not in t:
            continue
        linhas = c.conn.execute(
            f"""SELECT * FROM financeiro_titulos WHERE empresa_id=? AND tipo=? AND {filtro}
            AND coalesce(data_vencimento,'') BETWEEN ? AND ? ORDER BY data_vencimento,id""",
            (c.eid, tipo, inicio, fim),
        ).fetchall()
        total = sum(c.a._converter_valor_brl(r["valor"]) for r in linhas)
        msg.append(f"*A {tipo} • {len(linhas)} • {br(total)}*")
        for r in linhas[:15]:
            msg.append(resumo(c, r))
        if len(linhas) > 15:
            msg.append("Exibindo os 15 primeiros.")
    return "\n".join(msg) + "\nPara dar baixa, envie BAIXAR TÍTULO e o ID."


def resumo(c, r):
    return f"#{r['id']} · {r['data_vencimento']} · {r['pessoa'] or ''} · {r['descricao']} · {br(c.a._converter_valor_brl(r['valor']))}"


def preparar(c, d):
    c.exigir("financeiro", "aprovar")
    r = c.conn.execute(
        "SELECT * FROM financeiro_titulos WHERE empresa_id=? AND id=?", (c.eid, d["id"])
    ).fetchone()
    if not r or r["status"] not in ("aberto", "vencido"):
        return "Título indisponível para baixa.", False, None
    return "*Baixa integral hoje • " + r["tipo"] + "*\n" + resumo(c, r), True, dict(r)


def gravar(c, r):
    c.a.baixar_financeiro_titulo_db(r["id"])
    return "Baixa registrada • " + resumo(c, r)
