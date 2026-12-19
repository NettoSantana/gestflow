# Caminho: GESTFLOW/apps/gestflow/assistente_modulos.py
# Último recode: 2026-12-19 19:59 (America/Bahia)
# Motivo: Interpretação determinística e edição contextual, incluindo valores por extenso e centavos conforme Orçamentos.
"""Interpret only explicit, unambiguous operations. Unknown fields are not filled by guesses."""
import copy
import re
import unicodedata
from datetime import date, timedelta

import assistente_cadastros as cadastro
import assistente_financeiro as financeiro
import assistente_gerador as gerador
import assistente_os as ordem


def norm(s):
    return " ".join(unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().split())


def texto_normal(s):
    # Preserve offsets for names and descriptions, including accents.
    s = re.sub(r"[ \t]+", " ", s.strip())
    return s, "".join(unicodedata.normalize("NFKD", ch)[0].lower() for ch in s)


def data(s, hoje):
    t = norm(s).strip(". ")
    if t in ("hoje", "amanha", "ontem"):
        return (hoje + timedelta(days={"hoje": 0, "amanha": 1, "ontem": -1}[t])).isoformat()
    m = re.fullmatch(r"(?:daqui a |em )?(\d{1,3}) dias?", t)
    if m:
        return (hoje + timedelta(days=int(m[1]))).isoformat()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", t)
    if m:
        return date(int(m[3] or hoje.year), int(m[2]), int(m[1])).isoformat()
    return date.fromisoformat(t).isoformat()


def periodo(t, hoje):
    m = re.search(r"\b(?:de|entre) (\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}) (?:a|ate|e) (\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b", t)
    if m:
        return data(m[1], hoje), data(m[2], hoje)
    m = re.search(r"\bprox(?:imos?|imas?) (\d{1,3}) dias\b|\b(\d{1,3}) dias\b", t)
    if m:
        return hoje.isoformat(), (hoje + timedelta(days=int(m[1] or m[2]))).isoformat()
    if "hoje" in t or "amanha" in t or "ontem" in t:
        dia = next(x for x in ("hoje", "amanha", "ontem") if x in t)
        return (data(dia, hoje),) * 2
    if "semana" in t:
        inicio = hoje - timedelta(days=hoje.weekday())
        if "proxima" in t:
            inicio += timedelta(days=7)
        if "passada" in t:
            inicio -= timedelta(days=7)
        return inicio.isoformat(), (inicio + timedelta(days=6)).isoformat()
    m = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])\b", t)
    if m or re.search(r"\bmes\b", t):
        inicio = date(int(m[1]), int(m[2]), 1) if m else hoje.replace(day=1)
        if not m and "passado" in t:
            inicio = (inicio - timedelta(days=1)).replace(day=1)
        if not m and "proximo" in t:
            inicio = (inicio + timedelta(days=32)).replace(day=1)
        return inicio.isoformat(), ((inicio + timedelta(days=32)).replace(day=1) - timedelta(days=1)).isoformat()
    return "0000-00-00", "9999-12-31"


def consulta(c, t, m):
    if re.search(r"\b(?:orcamentos?|propostas?)\b", t) and not re.search(r"\bgerador\b", t):
        return None
    if re.match(r"^(?:nao|se|e se|caso|quero (?:criar|cadastrar|alterar)|nova|novo|criar|crie|cadastre|cadastrar|lancar|registre|inclua|incluir|baixar|baixa|paguei|recebi|gastei|iniciar|finalizar|execucao|pdf|foto)\b", t):
        return None
    leitura = re.search(r"\b(?:lista|listar|liste|mostrar|mostre|ver|consult\w*|busc\w*|quant\w*|qto|total|soma\w*|saldo|qual|quais|detalh\w*|temos|tenho|existe\w*|ultimo\w*|minhas|meus)\b", t)
    if re.search(r"\b(?:a pagar|a receber|titulos?|financeiro|recebimentos?|despesas?)\b", t) and (
            leitura or t in ("contas a pagar", "contas a receber") or re.search(r"\b(?:vencid\w*|em atraso|em aberto)\b", t)):
        return financeiro.consulta(c, t)
    if (re.search(r"\bord(?:em|ens) de servico\b|\bos(?:-\d|\s+(?:#?\d|da |do |de |para |abert|finaliz|cancel|em andamento|tecnico|hoje|amanha|venc|neste|no mes))", t) or re.search(r"\b(?:listar|liste|mostrar|mostre|consultar|ver|minhas|quantas) (?:as )?os$",t)) and leitura:
        return ordem.consulta(c, t)
    if leitura and re.search(r"\b(?:clientes?|fornecedores?|funcionarios?|produtos?|servicos?|cadastros?)\b", t):
        # A reference to a technical service is not a catalogue query unless the
        # caller explicitly asks for the catalogue or the draft is not in progress.
        if m in ("os", "gerador", "lancamento") and not re.search(r"\b(?:cadastrados?|cadastradas?|cadastros?)\b", t):
            if not re.match(r"^(?:listar|liste|mostrar|mostre|consultar|busque|quantos|quantas)\b", t):
                return None
        return cadastro.consulta(c, t)
    return None


TIPOS = {"cliente": "cliente", "fornecedor": "fornecedor", "funcionario": "funcionario",
         "produto": "produto", "servico": "servico"}
ALIAS = {
    "os": {
        "cliente": "cliente", "tecnico": "tecnico", "responsavel tecnico": "tecnico",
        "previsao": "data_previsao", "data prevista": "data_previsao", "data": "data_previsao",
        "hora": "hora_entrada", "horario": "hora_entrada", "atividade": "relato_cliente",
        "relato": "relato_cliente", "servico": "relato_cliente", "equipamento": "equipamento",
        "local": "local_servico", "diagnostico": "diagnostico", "observacoes": "observacoes",
    },
    "cadastro": {k.replace("_", " "): k for k in cadastro.MODELO if k != "tipo"},
    "gerador": {
        "cliente": "cliente", "tipo de servico": "tipo_servico", "servico": "tipo_servico",
        "prazo": "prazo", "validade": "validade", "pagamento": "forma_pagamento",
        "forma de pagamento": "forma_pagamento", "escopo": "escopo", "preco": "preco",
        "valor global": "preco", "valor de venda": "preco", "lucro desejado": "lucro_desejado",
        **{k.replace("_", " "): k for k in gerador.PARAM},
        "imposto": "imposto_percentual", "reserva": "reserva_percentual",
        "administrativo": "administrativo_percentual", "margem material": "margem_material",
    },
    "lancamento": {
        "tipo": "tipo", "situacao": "status", "status": "status", "descricao": "descricao",
        "valor": "valor", "pessoa": "pessoa", "cliente": "pessoa", "fornecedor": "pessoa",
        "categoria": "categoria", "atividade": "atividade", "vencimento": "data",
        "data": "data", "forma": "forma", "forma de pagamento": "forma",
        "pagamento": "forma", "documento": "documento", "observacoes": "observacoes",
    },
}
ALIAS["cadastro"].update({"e-mail": "email", "cnpj": "documento", "telefone": "telefone",
                         "celular": "telefone", "preco de custo": "preco_custo",
                         "preco de venda": "preco_venda", "valor de venda": "valor_venda",
                         "salario": "salario_base"})
EDIT = r"(?:(?:altere|mude|troque|corrija|corrigindo|ajuste|defina|coloque|atualize|edite)\s+)?(?:(?:apenas|somente|so)\s+)?(?:o |a |os |as )?"


def introducao(s):
    return re.sub(r"^(?:(?:por favor[, ]+)|(?:(?:eu )?(?:quero|preciso|gostaria de|vamos|pode)\s+))+", "", s, flags=re.I)


def identificar(t):
    t = introducao(t)
    if re.search(r"\b(?:gerador|orcamentista|composicao de custos|calcul\w* (?:um )?orcamento|simul\w* (?:um )?orcamento)\b", t):
        return "gerador"
    if re.match(r"^(?:financeiro|novo financeiro|nova despesa|novo recebimento|nova conta a (?:pagar|receber)|(?:lanc\w*|registr\w*|cri\w*|inclu\w*) (?:uma? )?(?:conta a (?:pagar|receber)|despesa|recebimento)|paguei|gastei|recebi)\b", t):
        return "lancamento"
    if re.search(r"\b(?:cadastro|cadastros|cadastrar|cadastre|cadastra|nov[oa] (?:cliente|fornecedor|produto|funcionario|servico))\b", t):
        return "cadastro"
    if re.search(r"\b(?:ordem de servico|(?:nova|abrir|abra|crie|criar) (?:uma )?os)\b", t):
        return "os"
    return ""


def cautela(t):
    return bool(re.match(r"^(?:nao\b|aguarde\b|e se\b|se\b|caso\b|como\b|por que\b|porque\b|qual\b|quais\b|quanto\b|quantos\b|posso\b|seria\b|teria\b|poderia\b.*\?)", t)
                or re.search(r"\b(?:sem (?:autoriza|permiss)|outra empresa|outro usuario)\w*\b", t))


def moeda_textual(v):
    # Reuse the budget assistant's validated BRL vocabulary, including centavos.
    from assistente_whatsapp_ia import numero_comercial
    return numero_comercial(re.sub(r"^R\$\s*", "", str(v).strip(), flags=re.I))


def campos(m, texto, antes, hoje):
    """Partial patch, retaining supplied original text, or None if ambiguous."""
    d = copy.deepcopy(antes)
    raw, t = texto_normal(introducao(texto))
    t = t.strip("!?. ")
    aliases = ALIAS[m]
    if m == "cadastro":
        tipo = re.search(r"^(?:(?:novo|nova|cadastrar|cadastre|cadastro(?: de)?) )?(cliente|fornecedor|funcionario|produto|servico)\b", t)
        if tipo:
            if d.get("tipo") and d["tipo"] != tipo[1]:
                raise ValueError("tipo")
            d["tipo"] = tipo[1]
            raw = raw[tipo.end():].strip(" ,:;")
            raw, t = texto_normal(raw)
    if m == "lancamento":
        op = re.match(r"^(?:(?:nova|novo|lan[cç]ar|registre|registrar|criar|crie|incluir) (?:uma? )?)?(conta a pagar|conta a receber|despesa|recebimento|paguei|gastei|recebi)\b", t)
        if op:
            tipo, status = ("receber" if op[1] in ("conta a receber", "recebimento", "recebi") else "pagar",
                            "aberto" if op[1].startswith("conta") else "pago")
            if d.get("tipo") and (d["tipo"], d.get("status")) != (tipo, status):
                raise ValueError("tipo")
            d.update(tipo=tipo, status=status)
            raw, t = texto_normal(raw[op.end():].strip(" ,:;"))
            if op[1] in ("paguei","gastei","recebi"):
                dinheiro=re.match(r"^(?:r\$\s*)?([\d.,]+)\s+(?:reais?\s+)?(?:de |em |por |para )?(.+)$",t,re.S)
                if dinheiro:
                    d["valor"]=dinheiro[1]
                    d["descricao"]=raw[dinheiro.start(2):].strip(" .")
                    return d
                sozinho=moeda_textual(raw)
                if re.fullmatch(r"\d+(?:[.,]\d+)*",str(sozinho)):
                    d["valor"]=sozinho
                    return d
        elif not d.get("tipo") and t in ("1", "2", "3", "4"):
            d.update(tipo="pagar" if t in ("1", "3") else "receber", status="pago" if t in ("1", "2") else "aberto")
            return d
    if m == "os":
        pedido = re.match(r"^(?:(?:criar|crie|abrir|abra|nova)\s+(?:uma )?)?(?:OS|ordem de serviço)\b\s+para\s+(.+)$",raw,re.I)
        if pedido and not re.search(r"[;:,]",pedido[1]) and not re.search(r"\b(?:tecnico|servico|atividade|previsao)\b",norm(pedido[1])):
            d["cliente"]=pedido[1].strip(" .")
            return d
        raw = re.sub(r"^(?:(?:criar|crie|abrir|abra|nova)\s+(?:uma )?)?(?:OS|ordem de serviço)\b\s*(?:para\s+)?", "", raw, flags=re.I)
        raw, t = texto_normal(raw)
    if m == "gerador":
        raw = re.sub(r"^(?:gerador(?: de orçamentos)?|composição de custos)\b\s*[:,;]?", "", raw, flags=re.I)
        raw, t = texto_normal(raw)
    t = t.strip("!?. ")
    if not t:
        return d if d != antes else None
    if m == "gerador":
        # An item must be associated with exactly one activity. No implicit prices.
        at = re.fullmatch(r"(?:inclua|adicione|insira) (?:uma? )?atividade\s*[: ]\s*(.+)", raw, re.I)
        if at:
            nome = at[1].strip(" .")
            atividades = d.setdefault("atividades", [])
            if not any(norm(x["nome"]) == norm(nome) for x in atividades):
                atividades.append(dict(nome=nome, descricao="", quantidade=1, **{k: [] for k in gerador.GRUPOS}))
            return d
        at = re.fullmatch(r"(?:remova|retire|exclua) (?:a |somente a |apenas a )?atividade\s*[: ]\s*(.+)", raw, re.I)
        if at:
            nome = norm(at[1].strip(" ."))
            ativos = d.get("atividades", [])
            if sum(norm(x["nome"]) == nome for x in ativos) != 1:
                raise ValueError("atividade")
            d["atividades"] = [x for x in ativos if norm(x["nome"]) != nome]
            return d
        # Cost groups: address the exact activity and item; never guess the quantity or price.
        grupos={"material":"material","mao de obra":"mao","adicional":"adicional","custo":"custo"}
        original, sombra=texto_normal(raw)
        item=re.match(r"^(inclua|adicione|remova|retire|altere|ajuste) (?:um |uma |o |a )?(material|mao de obra|adicional|custo)\s*[: ]\s*(.+)",sombra,re.S)
        if item:
            grupo=grupos[item[2]]
            partes=[x.strip() for x in original[item.start(3):].split(";")]
            nome=partes[0].strip(" .")
            attrs={}
            for parte in partes[1:]:
                k,sep,v=parte.partition(":")
                if not sep or not v.strip():
                    raise ValueError("campo de custo")
                attrs[norm(k).replace(" ","_")]=v.strip(" .")
            atividade=attrs.pop("atividade","")
            ativos=d.get("atividades",[])
            escolhas=[x for x in ativos if not atividade or norm(x["nome"])==norm(atividade)]
            if len(escolhas)!=1:
                raise ValueError("atividade")
            itens=escolhas[0].setdefault(grupo,[])
            chave="funcao" if grupo=="mao" else "descricao"
            existentes=[x for x in itens if norm(x.get(chave,""))==norm(nome)]
            if item[1] in ("remova","retire"):
                if len(existentes)!=1 or attrs:
                    raise ValueError("item")
                itens.remove(existentes[0])
                return d
            if set(attrs)-set(gerador.GRUPOS[grupo].split()) or chave in attrs:
                raise ValueError("campo de custo")
            for k,v in attrs.items():
                if k not in ("descricao","funcao","unidade"):
                    attrs[k]=moeda_textual(v.rstrip("% ")) if k in ("valor","valor_unitario","custo_unitario","alimentacao_dia","transporte_dia") else v.rstrip("% ")
                    gerador.numero(attrs[k])
            if item[1] in ("altere","ajuste"):
                if len(existentes)!=1 or not attrs:
                    raise ValueError("item")
                existentes[0].update(attrs)
            elif existentes:
                if len(existentes)!=1 or any(str(existentes[0].get(k,"")) != str(v) and not (
                    k not in ("descricao","funcao","unidade") and gerador.numero(existentes[0].get(k))==gerador.numero(v)) for k,v in attrs.items()):
                    raise ValueError("item duplicado")
            else:
                itens.append({chave:nome,**attrs})
            return d
    if m in ("gerador","os") and re.match(r"^(?:substitua|troque|remova|retire|inclua|adicione|acrescente)\b",t):
        chave="escopo" if m=="gerador" else "relato_cliente"
        atual=str(d.get(chave,""))
        sub=re.fullmatch(r"(?:substitua|troque) (?:a |o )?(.+?) (?:por|pelo|pela) (.+)",raw,re.I)
        rem=re.fullmatch(r"(?:remova|retire) (?:(?:apenas|somente) )?(?:a |o )?(.+)",raw,re.I)
        add=re.fullmatch(r"(?:inclua|adicione|acrescente) (.+)",raw,re.I)
        if sub or rem:
            trecho=(sub or rem)[1].strip(" .")
            orig, sombra=texto_normal(atual)
            _, alvo=texto_normal(trecho)
            matches=list(re.finditer(r"(?<!\w)"+re.escape(alvo)+r"(?!\w)",sombra,re.I))
            if len(matches)!=1:
                raise ValueError("escopo ambiguo")
            pos=matches[0]
            d[chave]=(orig[:pos.start()]+(sub[2].strip(" .") if sub else "")+orig[pos.end():]).strip()
            return d
        if add:
            trecho=add[1].strip(" .")
            if norm(trecho) not in norm(atual):
                d[chave]=(atual.rstrip(" .")+"; " if atual else "")+trecho+"."
            return d
    labels = "|".join(sorted(map(re.escape, aliases), key=len, reverse=True))
    pat = re.compile(rf"(?:^|[;\n]+\s*|,\s*|\s+e\s+){EDIT}({labels})\b(?:\s*:\s*|\s+(?:(?:para|pra|de|em|por)\s+)?)(?=\S)")
    matches = list(pat.finditer(t))
    if matches and matches[0].start() == 0:
        for i, match in enumerate(matches):
            k = aliases[match[1]]
            v = raw[match.end():matches[i+1].start() if i+1 < len(matches) else len(raw)].strip(" ,.;!")
            if not v or re.search(r"\b(?:e|mas)\s+(?:nao|confirme|aprove|cancele)\b", norm(v)):
                raise ValueError(k)
            if m == "cadastro" and d.get("tipo") and k not in cadastro.CAMPOS[d["tipo"]].split():
                raise ValueError(k)
            if k in ("data", "data_previsao"):
                v = data(v, hoje)
            elif k == "hora_entrada":
                h = re.fullmatch(r"(\d{1,2})(?:h|:)(\d{2})?", norm(v))
                if not h or int(h[1]) > 23 or int(h[2] or 0) > 59:
                    raise ValueError(k)
                v = f"{int(h[1]):02d}:{int(h[2] or 0):02d}"
            elif m == "gerador" and k in gerador.PARAM:
                v = v.rstrip("% ")
                gerador.numero(v)
            elif m == "gerador" and k == "preco":
                v = moeda_textual(v)
                d["lucro_desejado"] = ""
            elif k in ("valor","lucro_desejado","preco_custo","preco_venda","valor_venda","custo","salario_base"):
                v = moeda_textual(v)
            d[k] = v
        return d
    if d != antes and not antes.get("nome") and m == "cadastro" and not re.search(r"[:,;]", raw):
        d["nome"] = raw.strip(" .")
        return d
    if m == "cadastro" and d.get("tipo") and not d.get("nome") and not re.search(r"[:,;]", raw):
        if not re.match(r"^(?:alter|mud|corrig|remov|retir|inclu|confirm|aprov)", t):
            d["nome"] = raw.strip(" .")
            return d
    if m == "lancamento" and d.get("tipo") and raw and not re.search(r"[;\n]", raw):
        if not re.match(r"^(?:alter|mud|corrig|remov|retir|inclu|confirm|aprov|gerar|cancel|menu|voltar|continuar|previa|baixar|listar|consult)", t):
            k = next((k for k in ("descricao","valor","pessoa","categoria","atividade","data","forma","documento") if not d.get(k)), None)
            if k:
                d[k] = data(raw,hoje) if k == "data" else moeda_textual(raw) if k=="valor" else raw.strip(" .")
                return d
    if m == "cadastro" and d.get("tipo") and d.get("nome") and not re.search(r"[:,;]",raw):
        obrig = {"fornecedor":["categoria"],"funcionario":["cargo"],"servico":["unidade","valor_venda"],"produto":["unidade","preco_venda"]}
        k = next((k for k in obrig.get(d["tipo"],[]) if not d.get(k)),None)
        if k and not re.match(r"^(?:alter|mud|corrig|remov|retir|inclu|confirm|aprov|cancel|menu|voltar|continuar|previa)",t):
            d[k]=moeda_textual(raw) if k in ("valor_venda","preco_venda") else raw.strip(" .")
            return d
    return d if d != antes and not t else None


def preservar(modelo, antes, novos):
    # A partial AI extraction has no authority to erase already validated values.
    # Explicit list removals must pass the deterministic editor or be clarified.
    d = copy.deepcopy(antes)
    for k in modelo:
        if k in novos and novos[k] not in ("", None, [], {}):
            d[k] = novos[k]
    return d


def comando_operacional(c, texto, t):
    m=re.fullmatch(r"(?:(?:de|dar) baixa (?:no |na |em )?(?:titulo|conta)|baixar (?:o )?(?:titulo|conta))\s+#?(\d{1,10})",t)
    if m:
        return "baixar titulo "+m[1]
    m=re.fullmatch(r"(inicie|iniciar|finalize|finalizar|pdf (?:da|de)) (?:a )?(?:os|ordem de servico)\s+(#?\d{1,10}|os-\d{4}-\d+)",t)
    if m:
        c.exigir("ordens_servico")
        acao={"inicie":"iniciar","iniciar":"iniciar","finalize":"finalizar","finalizar":"finalizar","pdf da":"pdf","pdf de":"pdf"}[m[1]]
        ref=m[2].lstrip("#")
        if ref.startswith("os-"):
            row=c.conn.execute("SELECT id FROM ordens_servico WHERE empresa_id=? AND lower(numero)=?",(c.eid,ref)).fetchone()
            if not row:
                raise ValueError("OS não localizada")
            ref=str(row[0])
        return acao+" os "+ref
    return texto
