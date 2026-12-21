# Caminho: GESTFLOW/apps/gestflow/assistente_financeiro.py
# Último recode: 2026-12-21T20:41:04-03:00
# Motivo: Mostrar dados coletados em prévia financeira incompleta sem habilitar a confirmação.

import re
from datetime import date
from painel_orcamento_whatsapp import br


def consulta(c, t):
    from assistente_modulos import periodo, norm
    from decimal import Decimal
    c.exigir("financeiro")
    hoje = c.a.hoje_empresa()
    try:
        inicio, fim = periodo(t, hoje)
    except ValueError:
        return "Confira o período da consulta."
    if inicio > fim:
        return "O início do período deve ser anterior ao fim."
    vencidos = bool(re.search(r"\b(?:vencid\w*|atrasad\w*|atraso)\b", t))
    pagos = bool(re.search(r"\b(?:pag[oa]s?|liquidad\w*|recebid\w*)\b", t))
    todos = bool(re.search(r"\b(?:todos|todas|historico|movimentacao)\b", t))
    cancelados = "cancelad" in t and "sem cancelad" not in t
    oid = re.search(r"(?:#|(?:titulo|conta|id)\s+)(\d{1,10})\b", t)
    tipos = ("pagar", "receber")
    if bool(re.search(r"\b(?:pagar|despesas?)\b", t)) != bool(re.search(r"\b(?:receber|recebimentos?)\b", t)):
        tipos = ("pagar",) if re.search(r"\b(?:pagar|despesas?)\b", t) else ("receber",)
    rows = [dict(r) for r in c.conn.execute(
        "SELECT * FROM financeiro_titulos WHERE empresa_id=? ORDER BY data_vencimento,id", (c.eid,))]
    pessoas = sorted({norm(r["pessoa"]) for r in rows if r["pessoa"]}, key=len, reverse=True)
    pessoa = next((n for n in pessoas if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", t)), "")
    if not pessoa:
        m = re.search(r"\b(?:cliente|fornecedor|pessoa)\s+(.+?)(?=\s+(?:hoje|amanha|ontem|neste|nesse|no mes|na semana|vencid|em aberto|pagos?|de \d)|$)", t)
        pessoa = m[1].strip() if m else ""
    if not pessoa:
        m = re.search(r"\b(?:a pagar|a receber|titulos?|despesas?|recebimentos?) (?:da|do|de|para) (.+)$", t)
        if m and not re.match(r"(?:hoje|amanha|ontem|\d|mes|semana|todos|todas)", m[1]):
            pessoa = m[1].strip()
    msg = []
    totais = {}
    total_apenas = bool(re.search(r"\b(?:total|soma|saldo|quanto|quantos|quantas|qto)\b", t)) and not oid
    for tipo in tipos:
        linhas = []
        for r in rows:
            if r["tipo"] != tipo or (oid and int(oid[1]) != r["id"]) or (pessoa and pessoa not in norm(r["pessoa"] or "")):
                continue
            st = r["status"]
            venc = str(r["data_vencimento"] or "")
            efetivo = "vencido" if st in ("aberto", "vencido") and venc and venc < hoje.isoformat() else st
            if not oid and (cancelados and st != "cancelado" or not cancelados and st == "cancelado"
                            or pagos and st != "pago" or vencidos and efetivo != "vencido"
                            or not (todos or pagos or cancelados or vencidos) and st not in ("aberto", "vencido")):
                continue
            dt = str(r["data_pagamento"] or "") if pagos else venc
            if not inicio <= dt <= fim:
                continue
            linhas.append(r)
        total = sum((c.a._decimal_moeda(r["valor"]) for r in linhas), Decimal("0"))
        totais[tipo] = total
        msg.append(f"*A {tipo} • {len(linhas)} • {br(total)}*" + (" (cancelados)" if cancelados else ""))
        if not total_apenas:
            msg.extend(resumo(c, r) + " · " + str(r["status"]) for r in linhas[:15])
            if len(linhas) > 15:
                msg.append("Exibindo os 15 primeiros. Refine por pessoa, ID ou período.")
    if not any(totais.values()) and oid:
        return "Título não localizado para esta empresa e filtros."
    if "saldo" in t and len(totais) == 2 and not cancelados and not pagos and not todos:
        msg.append("Diferença entre a receber e a pagar: " + br(totais["receber"]-totais["pagar"]) + " (não é saldo bancário).")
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


class Lancamento:
    MODELO = dict.fromkeys("tipo status descricao valor pessoa categoria atividade data forma documento observacoes".split(), "")
    REGRAS = """Rascunho de título financeiro. tipo pagar ou receber; status aberto ou pago somente
quando explicitamente informado. Nunca presuma quitação. Valor BRL positivo, data AAAA-MM-DD.
Use sem pessoa, sem atividade e sem documento somente se informados. Nunca invente comprovantes."""

    @staticmethod
    def preparar(c, d):
        from assistente_modulos import data, norm
        c.exigir("financeiro", "criar")
        campos = {k: c.texto(d, k) for k in Lancamento.MODELO}
        tipo, status = campos["tipo"], campos["status"]
        if tipo not in ("pagar", "receber") or status not in ("aberto", "pago"):
            return "Qual lançamento? 1 — Despesa paga; 2 — Recebimento realizado; 3 — Conta a pagar; 4 — Conta a receber.", False, None
        if status == "pago":
            c.exigir("financeiro", "aprovar")
        obrig = ["descricao", "valor", "pessoa", "categoria", "atividade", "data", "forma", "documento"]
        pendentes = [k for k in obrig if not campos[k]]
        if pendentes:
            msg = "Informe " + pendentes[0] + ". Use SEM PESSOA, SEM ATIVIDADE, NÃO DEFINIDA ou SEM DOCUMENTO quando aplicável."
            rotulos = {"descricao": "Descrição", "valor": "Valor", "pessoa": "Pessoa", "categoria": "Categoria",
                       "atividade": "Atividade", "data": "Vencimento" if status == "aberto" else "Data do pagamento/recebimento",
                       "forma": "Forma", "documento": "Documento", "observacoes": "Observações"}
            preenchidos = []
            for k in (*obrig, "observacoes"):
                v = campos[k]
                if not v:
                    continue
                if k == "valor" and re.fullmatch(r"(?:R\$\s*)?(?:\d{1,12}|\d{1,3}(?:\.\d{3}){1,3})(?:,\d{1,2})?", v):
                    v = br(c.a._decimal_moeda(v))
                elif k == "data":
                    try:
                        v = date.fromisoformat(v).strftime("%d/%m/%Y")
                    except ValueError:
                        pass
                preenchidos.append(rotulos[k] + ": " + v)
            if preenchidos:
                msg += "\n\n*Prévia parcial — " + tipo.upper() + " / " + status + "*\n" + "\n".join(preenchidos)
                msg += "\nPendências: " + ", ".join(rotulos[k] for k in pendentes) + ". Nada foi gravado."
            return msg, False, None
        try:
            if not re.fullmatch(r"(?:R\$\s*)?(?:\d{1,12}|\d{1,3}(?:\.\d{3}){1,3})(?:,\d{1,2})?", campos["valor"]):
                raise ValueError("valor")
            valor = c.a._decimal_moeda(campos["valor"])
            if valor <= 0:
                raise ValueError("valor")
            data_titulo = data(campos["data"], c.a.hoje_empresa())
            if status == "pago" and data_titulo > c.a.hoje_empresa().isoformat():
                return "Um pagamento/recebimento realizado não pode ter data futura.", False, None
        except ValueError:
            return "Confira valor positivo e data válida.", False, None
        categoria = {norm(x): x for x in ("Material","Fornecedor","Funcionário","Aluguel","Energia","Internet","Imposto","Transporte","Manutenção","Outros")}.get(norm(campos["categoria"]))
        if not categoria:
            return "Informe uma categoria válida: Material, Fornecedor, Funcionário, Aluguel, Energia, Internet, Imposto, Transporte, Manutenção ou Outros.", False, None
        forma = "" if norm(campos["forma"]) in ("nao definida", "sem forma") else campos["forma"]
        if status == "pago" and not forma:
            return "Informe a forma do pagamento efetivamente realizado.", False, None
        atividade_id = centro = None
        atividade_nome = "Sem atividade"
        if norm(campos["atividade"]) != "sem atividade":
            rows = c.conn.execute("SELECT id,codigo,nome,centro_custo_id FROM atividades_financeiras WHERE empresa_id=? AND status='ativo'", (c.eid,)).fetchall()
            busca = norm(campos["atividade"])
            candidatos = [r for r in rows if busca in (str(r["id"]), norm(r["codigo"]), norm(r["nome"]))]
            if len(candidatos) != 1:
                return "Atividade não encontrada ou ambígua. Informe o ID/código exato ou SEM ATIVIDADE.", False, None
            atividade_id, centro, atividade_nome = candidatos[0]["id"], candidatos[0]["centro_custo_id"], candidatos[0]["nome"]
        titulo = dict(tipo=tipo, status=status, descricao=campos["descricao"],
                      valor=c.a._formatar_decimal_brl(valor), pessoa="" if norm(campos["pessoa"])=="sem pessoa" else campos["pessoa"],
                      categoria=categoria, atividade_financeira_id=atividade_id, centro_custo_id=centro,
                      origem="manual", origem_id=None, documento="" if norm(campos["documento"])=="sem documento" else campos["documento"],
                      data_emissao=c.a.hoje_empresa().isoformat(), data_vencimento=data_titulo,
                      data_pagamento=data_titulo if status=="pago" else "", forma_pagamento=forma,
                      observacoes=campos["observacoes"] or "Lançado pelo assistente WhatsApp.")
        if c.conn.execute("""SELECT 1 FROM financeiro_titulos WHERE empresa_id=? AND tipo=? AND descricao=?
            AND pessoa=? AND valor=? AND data_vencimento=? AND status=? AND COALESCE(atividade_financeira_id,0)=?
            AND COALESCE(documento,'')=? LIMIT 1""",
            (c.eid,tipo,titulo["descricao"],titulo["pessoa"],titulo["valor"],data_titulo,status,atividade_id or 0,titulo["documento"])).fetchone():
            return "Possível duplicidade. Confira o título existente; nada foi gravado.", False, None
        msg = "*Prévia financeira — " + tipo.upper() + " / " + status + "*\n" + "\n".join(
            k.replace("_"," ") + ": " + str(v or "—") for k,v in titulo.items()
            if k not in ("origem","origem_id","centro_custo_id","atividade_financeira_id"))
        return msg + "\nAtividade: " + atividade_nome, True, titulo

    @staticmethod
    def gravar(c, titulo):
        tid = c.a.salvar_financeiro_titulo_db(titulo)
        return f"Lançamento #{tid} registrado. R$ {titulo['valor']}."
