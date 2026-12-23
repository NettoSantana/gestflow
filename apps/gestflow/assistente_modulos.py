# Caminho: GESTFLOW/apps/gestflow/assistente_modulos.py
# Último recode: 2026-12-22T21:48:28-03:00
# Motivo: Aceitar valores com centavos na etapa de preço e correção explícita de equipe/custos.
"""Interpret only explicit, unambiguous operations. Unknown fields are not filled by guesses."""
import copy
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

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


def data(s, hoje, feriados=()):
    t = norm(s).strip(". ")
    if t in ("hoje", "amanha", "ontem"):
        return (hoje + timedelta(days={"hoje": 0, "amanha": 1, "ontem": -1}[t])).isoformat()
    m = re.fullmatch(r"(?:daqui a |em )?(\d{1,3}) dias?( util| uteis| corridos?)?", t)
    if m:
        restante = int(m[1])
        if m[2] and m[2].strip().startswith("ut"):
            dias_folga = {str(x).strip()[:10] for x in feriados}
            dia = hoje
            while restante:
                dia += timedelta(days=1)
                if dia.weekday() < 5 and dia.isoformat() not in dias_folga:
                    restante -= 1
            return dia.isoformat()
        return (hoje + timedelta(days=restante)).isoformat()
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
    if re.match(r"^(?:nao|se|e se|caso|quero (?:criar|cadastrar|alterar|lancar|registrar|incluir)|nova|novo|criar|crie|cadastre|cadastrar|lancar|registre|inclua|incluir|baixar|baixa|paguei|recebi|gastei|iniciar|finalizar|execucao|pdf|foto)\b", t):
        return None
    leitura = re.search(r"\b(?:como|lista|listar|liste|mostrar|mostre|ver|consult\w*|busc\w*|procur\w*|quant\w*|qto|total|soma\w*|saldo|qual|quais|detalh\w*|temos|tenho|existe\w*|ultimo\w*|minhas|meus)\b", t)
    if re.search(r"\b(?:a pagar|a receber|titulos?|financeiro|recebimentos?|despesas?)\b", t) and (
            leitura or re.fullmatch(r"(?:e |agora |e agora )?(?:as |os |minhas |meus )?(?:contas|titulos)?\s*a (?:pagar|receber)", t) or re.search(r"\b(?:vencid\w*|em atraso|em aberto)\b", t)):
        return financeiro.consulta(c, t)
    if (re.search(r"\bord(?:em|ens) de servico\b|\bos(?:-\d|\s+(?:#?\d|da |do |de |para |abert|finaliz|cancel|em andamento|tecnico|hoje|amanha|venc|neste|no mes))", t) or re.search(r"\b(?:listar|liste|mostrar|mostre|consultar|ver|minhas|quantas) (?:as )?os$",t)) and leitura:
        return ordem.consulta(c, t)
    if (leitura or re.match(r"^(?:clientes?|fornecedores?|funcionarios?|produtos?|servicos?)\s+(?:chamad[oa]s?|nome|codigo|id)\b",t)) and re.search(r"\b(?:clientes?|fornecedores?|funcionarios?|produtos?|servicos?|cadastros?)\b", t):
        # A reference to a technical service is not a catalogue query unless the
        # caller explicitly asks for the catalogue or the draft is not in progress.
        if m in ("os", "gerador", "lancamento") and not re.search(r"\b(?:cadastrados?|cadastradas?|cadastros?)\b", t):
            if not re.match(r"^(?:listar|liste|mostrar|mostre|consultar|busque|quantos|quantas)\b", t):
                return None
        return cadastro.consulta(c, t)
    return None


def contexto_consulta(t):
    """Remember only the query domain, never a previous mutation or message."""
    if re.search(r"\b(?:a pagar|a receber|titulos?|financeiro|recebimentos?|despesas?)\b",t):
        pagar=bool(re.search(r"\b(?:a pagar|despesas?)\b",t))
        receber=bool(re.search(r"\b(?:a receber|recebimentos?)\b",t))
        return "contas a pagar" if pagar and not receber else "contas a receber" if receber and not pagar else "titulos financeiros"
    if re.search(r"\bordens? de servico\b|\bos\b",t):
        return "ordens de servico"
    tipos=[k for k in ("clientes","fornecedores","funcionarios","produtos","servicos") if re.search(r"\b"+k+r"\b",t)]
    return tipos[0] if len(tipos)==1 else ""


def complementar(t, anterior):
    if anterior not in ("contas a pagar","contas a receber","titulos financeiros","ordens de servico","clientes","fornecedores","funcionarios","produtos","servicos"):
        return ""
    filtro=re.fullmatch(r"(?:e|agora|e agora) (?:so |apenas |somente )?(?:as |os )?(vencid[oa]s?|atrasad[oa]s?|em atraso|em aberto|pag[oa]s?|liquidad[oa]s?|abert[oa]s?|finalizad[oa]s?|cancelad[oa]s?|em andamento|ativ[oa]s?|inativ[oa]s?|(?:de )?(?:hoje|amanha|ontem)|(?:do |neste |no )?mes(?: passado| atual| proximo)?|(?:da |nesta |na )?semana(?: passada| atual| proxima)?)",t)
    if not filtro:
        return ""
    f=filtro[1]
    if anterior in ("clientes","fornecedores","funcionarios","produtos","servicos") and not re.fullmatch(r"(?:in)?ativ[oa]s?",f):
        return ""
    if anterior=="ordens de servico" and re.fullmatch(r"(?:pag|liquidad|ativ|inativ|vencid)[oa]s?",f):
        return ""
    if anterior in ("contas a pagar","contas a receber","titulos financeiros") and re.fullmatch(r"(?:finalizad|ativ|inativ)[oa]s?",f):
        return ""
    return "liste "+anterior+" "+f


TIPOS = {"cliente": "cliente", "fornecedor": "fornecedor", "funcionario": "funcionario",
         "produto": "produto", "servico": "servico"}
ALIAS = {
    "os": {
        "cliente": "cliente", "tecnico": "tecnico", "responsavel tecnico": "tecnico",
        "previsao": "data_previsao", "data prevista": "data_previsao", "data": "data_previsao",
        "data de realizacao": "data_previsao", "agendamento": "data_previsao", "quando": "data_previsao",
        "prazo": "data_previsao", "prazo de entrega": "data_previsao",
        "data de entrega": "data_previsao", "escopo": "relato_cliente", "descricao do servico": "relato_cliente",
        "relato do cliente": "relato_cliente", "local do servico": "local_servico", "observacao": "observacoes",
        "hora": "hora_entrada", "horario": "hora_entrada", "atividade": "relato_cliente",
        "relato": "relato_cliente", "servico": "relato_cliente", "equipamento": "equipamento",
        "local": "local_servico", "diagnostico": "diagnostico", "observacoes": "observacoes",
    },
    "cadastro": {k.replace("_", " "): k for k in cadastro.MODELO if k != "tipo"},
    "gerador": {
        "cliente": "cliente", "tipo de servico": "tipo_servico", "servico": "tipo_servico",
        "prazo": "prazo", "validade": "validade", "pagamento": "forma_pagamento", "pagto": "forma_pagamento",
        "prazo de entrega": "prazo", "validade da proposta": "validade", "valor total": "preco",
        "forma de pagamento": "forma_pagamento", "escopo": "escopo", "preco": "preco",
        "valor global": "preco", "valor de venda": "preco", "lucro desejado": "lucro_desejado",
        **{k.replace("_", " "): k for k in gerador.PARAM},
        "imposto": "imposto_percentual", "reserva": "reserva_percentual",
        "administrativo": "administrativo_percentual", "margem material": "margem_material",
    },
    "lancamento": {
        "tipo": "tipo", "situacao": "status", "status": "status", "descricao": "descricao",
        "valor": "valor", "valor global": "valor", "pessoa": "pessoa", "cliente": "pessoa", "fornecedor": "pessoa",
        "valor total": "valor", "data de vencimento": "data", "vence": "data", "venc": "data",
        "data do pagamento": "data", "forma pagto": "forma", "pagto": "forma", "obs": "observacoes",
        "referencia": "documento", "historico": "descricao", "descr": "descricao",
        "categoria": "categoria", "atividade": "atividade", "vencimento": "data",
        "data": "data", "forma": "forma", "forma de pagamento": "forma",
        "pagamento": "forma", "documento": "documento", "observacoes": "observacoes",
    },
}
ALIAS["cadastro"].update({"e-mail": "email", "cnpj": "documento", "telefone": "telefone",
                         "celular": "telefone", "preco de custo": "preco_custo",
                         "preco de venda": "preco_venda", "valor de venda": "valor_venda",
                         "salario": "salario_base", "razao social": "nome", "nome completo": "nome",
                         "cpf/cnpj": "documento", "fone": "telefone", "tel": "telefone",
                         "obs": "observacoes", "observacao": "observacoes", "funcao": "cargo", "cod": "codigo", "email": "email"})
EDIT = r"(?:(?:altere|mude|troque|corrija|corrigindo|ajuste|defina|coloque|atualize|edite|substitua|informe|preencha)\s+)?(?:(?:apenas|somente|so)\s+)?(?:o |a |os |as )?"


def introducao(s):
    return re.sub(r"^(?:(?:por favor[, ]+)|(?:(?:eu )?(?:quero|preciso|gostaria de|vamos|pode)\s+))+", "", s, flags=re.I)


def identificar(t):
    t = introducao(t)
    if re.search(r"\b(?:gerador|orcamentista|composicao de custos|calcul\w* (?:um )?orcamento|simul\w* (?:um )?orcamento)\b", t):
        return "gerador"
    if re.match(r"^(?:financeiro|novo financeiro|nova despesa|novo recebimento|nova conta a (?:pagar|receber)|(?:lanc\w*|registr\w*|cri\w*|inclu\w*) (?:uma? )?(?:nov[oa] )?(?:conta a (?:pagar|receber)|despesa|recebimento)|paguei|gastei|recebi)\b", t):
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


def moeda_validada(v, positivo=False):
    valor = str(moeda_textual(v)).strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", valor):
        valor=valor.replace(".","")
    if not re.fullmatch(r"\d{1,12}(?:,\d{1,2})?", valor):
        # Existing BRL parser also accepts a decimal point in explicit values.
        if not re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", valor):
            raise ValueError("valor")
        valor = valor.replace(".", ",")
    try:
        numero = Decimal(valor.replace(",", "."))
    except InvalidOperation:
        raise ValueError("valor")
    if numero < 0 or (positivo and numero <= 0):
        raise ValueError("valor")
    return valor


def editar_texto(m, raw, d):
    """Apply a single explicit change to an existing textual field; never guess a field."""
    texto, t = texto_normal(raw)
    op = re.fullmatch(r"(substitua|troque|remova|retire|exclua|inclua|adicione|acrescente|insira)\s+(?:(?:somente|apenas|so)\s+)?(?:a |o |uma |um )?(.+)", t.strip(" .!"))
    if not op:
        return None
    padrao = {"os":"relato_cliente", "gerador":"escopo", "lancamento":"observacoes", "cadastro":"observacoes"}[m]
    campos_texto = {"os":{"relato_cliente","diagnostico","observacoes"}, "gerador":{"escopo"},
                    "lancamento":{"descricao","observacoes"}, "cadastro":{"observacoes"}}[m]
    trecho = texto[op.start(2):].strip(" .!")
    chave = padrao
    # "no diagnóstico", "nas observações", etc. are explicit destinations.
    destino = re.search(r"\s+(?:(?:no|na|nas|nos|em)\s+)(diagnostico|relato|escopo|descricao|observacoes|observacao)$", norm(trecho))
    if destino:
        chave = ALIAS[m].get(destino[1], "")
        if chave not in campos_texto:
            raise ValueError("campo")
        trecho = trecho[:destino.start()].strip(" .!")
    elif m in ("lancamento","cadastro"):
        # Only an explicit textual destination is accepted in these modules.
        raise ValueError("indique o campo")
    if m=="cadastro" and chave not in cadastro.CAMPOS.get(d.get("tipo"), "").split():
        raise ValueError("campo")
    atual, sombra = texto_normal(str(d.get(chave) or ""))
    if op[1] in ("inclua","adicione","acrescente","insira"):
        if not trecho:
            raise ValueError("texto")
        if not re.search(r"(?<!\w)"+re.escape(norm(trecho))+r"(?!\w)", sombra):
            d[chave] = (atual.rstrip(" .;") + "; " if atual else "") + trecho + "."
        return d
    partes = re.split(r"\s+(?:por|pelo|pela)\s+", trecho, maxsplit=1, flags=re.I) if op[1] in ("substitua","troque") else [trecho]
    if op[1] in ("substitua","troque") and len(partes)!=2:
        raise ValueError("texto")
    alvo = norm(partes[0])
    padrao_alvo = r"(?<!\w)"+re.escape(alvo).replace(r"\ de\ ",r"\ (?:de|do|da)\ ")+r"(?!\w)"
    ocorrencias=list(re.finditer(padrao_alvo, sombra))
    if len(ocorrencias)!=1:
        raise ValueError("texto ambíguo")
    pos=ocorrencias[0]
    if len(partes)==2:
        novo=re.sub(r"^(?:a|o)\s+", "", partes[1].strip(" ."),flags=re.I)
        if not novo or (norm(novo)!=alvo and re.search(r"(?<!\w)"+re.escape(norm(novo))+r"(?!\w)", sombra)):
            raise ValueError("texto duplicado")
        d[chave]=atual[:pos.start()]+novo+atual[pos.end():]
        return d
    # A removable fragment has to be an entire clause or an explicit conjunction.
    inicio=max(atual.rfind(x,0,pos.start()) for x in (".",";","\n"))+1
    fim=min([atual.find(x,pos.end()) for x in (".",";","\n") if atual.find(x,pos.end())>=0] or [len(atual)])
    antes=atual[inicio:pos.start()]
    depois=atual[pos.end():fim]
    if not antes.strip(" ,.-•") and not depois.strip(" ,.-"):
        d[chave]=(atual[:inicio]+atual[min(fim+1,len(atual)):]).strip(" ;.")
    elif not depois.strip(" ,.-") and (j:=re.search(r"(?:,\s*|\s+)(?:e|com)\s+(?:a |o )?$",antes,re.I)):
        d[chave]=(atual[:inicio+j.start()]+atual[pos.end():]).strip()
    elif not antes.strip(" ,.-•") and (j:=re.match(r"\s*(?:,\s*)?(?:e|com)\s+",depois,re.I)):
        d[chave]=(atual[:pos.start()]+atual[pos.end()+j.end():]).strip()
    else:
        raise ValueError("texto ambíguo")
    return d


def campos(m, texto, antes, hoje, feriados=()):
    """Partial patch, retaining supplied original text, or None if ambiguous."""
    d = copy.deepcopy(antes)
    raw, t = texto_normal(introducao(texto))
    # Spontaneous corrections retain the previous field values.
    correcao = re.match(r"^(?:na verdade|quer dizer|ops|corrigindo|melhor dizendo|retificando)[, :]+", t)
    if correcao:
        raw, t = texto_normal(raw[correcao.end():])
    t = t.strip("!?. ")
    aliases = ALIAS[m]
    prefixo_nome = False
    if m == "cadastro":
        tipo = re.search(r"^(?:(?:novo|nova|cadastrar|cadastre|cadastro(?: de)?) )?(cliente|fornecedor|funcionario|produto|servico)\b", t)
        if tipo:
            if d.get("tipo") and d["tipo"] != tipo[1]:
                raise ValueError("tipo")
            d["tipo"] = tipo[1]
            prefixo_nome = True
            raw = raw[tipo.end():].strip(" ,:;")
            raw, t = texto_normal(raw)
    if m == "lancamento":
        op = re.match(r"^(?:(?:nova|novo|lan[cç]ar|registre|registrar|criar|crie|incluir) (?:uma? )?(?:nov[oa] )?)?(conta a pagar|conta a receber|despesa|recebimento|paguei|gastei|recebi)\b", t)
        if op:
            tipo, status = ("receber" if op[1] in ("conta a receber", "recebimento", "recebi") else "pagar",
                            "aberto" if op[1].startswith("conta") else "pago")
            if d.get("tipo") and (d["tipo"], d.get("status")) != (tipo, status):
                raise ValueError("tipo")
            d.update(tipo=tipo, status=status)
            raw, t = texto_normal(raw[op.end():].strip(" ,:;"))
            conta = re.fullmatch(r"(?:de )?r\$\s*([\d.]+(?:,\d{1,2})?) referente (?:a|ao|à) ([^,;\n]+)", raw, re.I)
            if op[1].startswith("conta") and conta and not d.get("valor"):
                d.update(valor=moeda_validada(conta[1], positivo=True), descricao=conta[2].strip(" ."))
                return d
            if op[1] in ("paguei","gastei","recebi"):
                dinheiro=re.match(r"^(?:r\$\s*)?([\d.,]+)\s+(?:reais?\s+)?(?:de |em |por |para )?(.+)$",t,re.S)
                if dinheiro:
                    d["valor"]=moeda_validada(dinheiro[1], positivo=True)
                    descricao = raw[dinheiro.start(2):].strip(" .")
                    raw, t = texto_normal(descricao)
                    prefixo_nome = True
                sozinho=moeda_textual(raw) if not dinheiro else ""
                if re.fullmatch(r"\d+(?:[.,]\d+)*",str(sozinho)):
                    d["valor"]=moeda_validada(sozinho, positivo=True)
                    return d
        elif not d.get("tipo") and t in ("1", "2", "3", "4"):
            d.update(tipo="pagar" if t in ("1", "3") else "receber", status="pago" if t in ("1", "2") else "aberto")
            return d
    if m == "os":
        pedido = re.match(r"^(?:(?:criar|crie|abrir|abra|nova)\s+(?:uma )?)?(?:OS|ordem de serviço)\b\s+para\s+(.+)$",raw,re.I)
        if pedido and not re.search(r"[;:,]",pedido[1]) and not re.search(r"\b(?:tecnico|servico|atividade|previsao)\b",norm(pedido[1])):
            d["cliente"]=pedido[1].strip(" .")
            return d
        prefixo_nome = bool(re.match(r"^(?:(?:criar|crie|abrir|abra|nova)\s+(?:uma )?)?(?:os|ordem de servico)\b\s+para\s+", t))
        raw = re.sub(r"^(?:(?:criar|crie|abrir|abra|nova)\s+(?:uma )?)?(?:OS|ordem de serviço)\b\s*(?:para\s+)?", "", raw, flags=re.I)
        raw, t = texto_normal(raw)
    if m == "gerador":
        raw = re.sub(r"^(?:gerador(?: de orçamentos)?|composição de custos)\b\s*[:,;]?", "", raw, flags=re.I)
        raw, t = texto_normal(raw)
        equipe = re.fullmatch(r"serviço de ([^,.;\n]+?) com (equipe de \d+ [\wáéíóúç]+(?: por \d+ (?:dias?|horas?))?)(?:\. (sem materiais))?\.?", raw, re.I)
        if equipe and not d.get("escopo") and not d.get("tipo_servico"):
            d["tipo_servico"] = equipe[1].strip()
            d["escopo"] = "ATIVIDADES INFORMADAS:\n\n" + d["tipo_servico"]
            if equipe[3]:
                d["escopo"] += "\n\nMATERIAIS:\n\n" + equipe[3]
            d["escopo"] += "\n\nEQUIPE INFORMADA:\n\n" + equipe[2]
            return d
    t = t.strip("!?. ")
    if not t:
        return d if d != antes else None
    if m == "gerador":
        equipe = gerador.equipe_explicita(raw,d)
        if equipe is not None:
            return equipe
        # Uma narrativa com composição explícita não é somente o valor do campo serviço.
        if not d.get("atividades") and re.search(r"\bequipe (?:de )?\d+.+?\bcusto por\b",t) and not re.match(r"^servico\s*:",t):
            return None
        # Distinguish technical activities from cost items and commercial fields.
        # Natural scope edits must update the structured composition as well.
        alteracao = re.match(r"^(substitua|substituir|troque|remova|retire|exclua|inclua|adicione|acrescente|insira)\s+(?:(?:somente|apenas|so)\s+)?(?:a |o |uma |um )?(?:atividade(?: de|:)?\s+)?(.+)$", t)
        if alteracao and not re.match(r"^(?:material|mao de obra|adicional|custo)\b", alteracao[2]) and not re.match(r"^(?:"+"|".join(sorted(map(re.escape,aliases),key=len,reverse=True))+r")\b\s*(?::|para\b|pra\b|por\b)", alteracao[2]):
            op = alteracao[1]
            trecho = raw[alteracao.start(2):].strip(" .")
            trecho = re.split(r"[.!]\s*(?:preserve|mantenha|nao altere|não altere)\b", trecho, maxsplit=1, flags=re.I)[0].strip(" .")
            atual = str(d.get("escopo") or "")
            sombra = norm(trecho)
            atividades = d.setdefault("atividades", [])
            def atividade(nome):
                return dict(nome=nome, descricao="", quantidade=1, **{k: [] for k in gerador.GRUPOS})
            def inserir(texto, exclusao=False):
                if norm(texto).rstrip(".") in norm(atual):
                    return atual
                # Insert the clause in the right section, never in Prazo.
                limites = list(re.finditer(r"(?im)^\s*(?:materiais|limites|exclus[oõ]es|prazo|condi[cç][oõ]es)\s*:", atual))
                if exclusao:
                    pos = next((x.start() for x in limites if norm(x[0]).startswith("prazo")), len(atual))
                    clausula = "Exclusão comercial: " + texto.rstrip(".") + "."
                else:
                    pos = limites[0].start() if limites else len(atual)
                    clausula = texto.rstrip(".") + "."
                return (atual[:pos].rstrip() + "\n\n" + clausula + "\n\n" + atual[pos:].lstrip()).strip()
            if op in ("inclua","adicione","acrescente","insira"):
                if re.match(r"^(?:como )?exclusao(?: comercial)?\b", sombra):
                    trecho = re.sub(r"^(?:como )?exclus[aã]o(?: comercial)?(?: que)?\s*[: ]*","",trecho,flags=re.I)
                    if not trecho:
                        raise ValueError("exclusão")
                    d["escopo"] = inserir(trecho, True)
                else:
                    if not any(norm(x.get("nome", "")) == sombra for x in atividades):
                        atividades.append(atividade(trecho))
                    # Explicit legacy "inclua atividade:" composes costs; do not duplicate an existing scope.
                    if not re.match(r"^(?:inclua|adicione|insira) (?:uma? )?atividade\s*:", t):
                        d["escopo"] = inserir(trecho)
                return d
            partes = re.split(r"\s+(?:por|pelo|pela)\s+", trecho, maxsplit=1, flags=re.I) if op in ("substitua","substituir","troque") else [trecho]
            if op in ("substitua","substituir","troque") and len(partes) != 2:
                raise ValueError("atividade")
            alvo = re.sub(r"\b(?:do|da)\b", "de", norm(partes[0]))
            alvos = [x for x in atividades if re.search(r"(?<!\w)"+re.escape(alvo)+r"(?!\w)", re.sub(r"\b(?:do|da)\b", "de", norm(x.get("nome",""))))]
            if len(alvos) != 1:
                # Scope-only edits in a draft without composition remain supported by the editor below.
                if atividades or op in ("substitua","substituir","troque"):
                    raise ValueError("atividade")
            else:
                antigo = alvos[0]
                orig, normal = texto_normal(atual)
                # Uma referência abreviada só pode representar a ficha completa se
                # for prefixo inequívoco e o nome integral estiver confirmado no escopo.
                nome_canonico = re.sub(r"\b(?:do|da)\b", "de", norm(antigo.get("nome", "")))
                abreviado = re.fullmatch(re.escape(alvo)+r"\s+([a-z]+(?: [a-z]+)?)", nome_canonico)
                if len(alvo.split()) >= 2 and abreviado and not re.search(r"\b(?:e|ou|com|sem|de|do|da|dos|das|em|para|por)\b", abreviado.group(1)):
                    completo_pat = re.escape(nome_canonico).replace(r"\ de\ ", r"\ (?:de|do|da)\ ")
                    if len(re.findall(r"(?<!\w)"+completo_pat+r"(?!\w)", normal)) == 1:
                        alvo = nome_canonico
                alvo_pat = re.escape(alvo).replace(r"\ de\ ", r"\ (?:de|do|da)\ ")
                ocorrencias = list(re.finditer(r"(?<!\w)"+alvo_pat+r"(?!\w)", normal))
                nome_original, nome_normal = texto_normal(str(antigo.get("nome", "")))
                composto = None
                complemento_individual = ""
                individual = re.fullmatch(alvo_pat+r"\s+((?:de|do|da|dos|das)\s+[^,.;!?]+)", nome_normal)
                if individual and not re.search(r"\b(?:e|com)\b", individual.group(1)):
                    complemento = nome_original[individual.start(1):individual.end(1)]
                    equipamento = re.sub(r"^(?:de|do|da|dos|das)\s+", "", norm(complemento))
                    # O objeto deve estar na mesma cláusula técnica da atividade solicitada.
                    # Uma ficha produzida pela IA, isoladamente, não comprova o objeto.
                    comprovado = any(re.search(r"(?<!\w)(?:de|do|da|dos|das)(?:\s+(?:um|uma|uns|umas))?\s+"+
                                               re.escape(equipamento)+r"(?!\w)", clausula)
                                     and re.search(r"(?<!\w)"+alvo_pat+r"(?!\w)", clausula)
                                     for clausula in re.split(r"[.;!?\n]",normal))
                    # IA pode rotular a ficha isolada com um complemento genérico
                    # ("das instalações") que não individualiza outro equipamento.
                    generico = equipamento in ("instalacoes", "instalacao") and any(
                        re.search(r"\binstalacao\b", clausula) and re.search(r"\b(?:e|com)\s+"+alvo_pat+r"(?!\w)", clausula)
                        for clausula in re.split(r"[.;!?\n]",normal))
                    if (not comprovado and not generico) or len(ocorrencias) != 1:
                        raise ValueError("qualificador de atividade ambíguo")
                    complemento_individual = complemento
                if not complemento_individual and not re.fullmatch(alvo_pat, nome_normal):
                    # Only split an explicit conjunction. Never discard costs for the retained activity.
                    sufixo = re.fullmatch(r"(.+?)\s*[, ]+?(?:e|com)\s+"+alvo_pat+
                                          r"(?:\s+((?:de|do|da|dos|das)\s+[^,.;!?]+))?", nome_normal)
                    prefixo = re.fullmatch(alvo_pat+r"\s*[, ]+?(?:e|com)\s+(.+)", nome_normal)
                    resto = sufixo or prefixo
                    if not resto:
                        raise ValueError("atividade composta ambígua")
                    composto = nome_original[resto.start(1):resto.end(1)].strip(" ,.")
                    if sufixo and sufixo.group(2):
                        complemento = nome_original[sufixo.start(2):sufixo.end(2)]
                        equipamento = re.sub(r"^(?:de|do|da|dos|das)\s+", "", norm(complemento))
                        # Só transfira o qualificador compartilhado se o texto técnico
                        # confirmar explicitamente o objeto da atividade remanescente.
                        comprovacao = (r"(?<!\w)" + re.escape(norm(composto)) +
                                       r"\s+(?:de|do|da|dos|das)(?:\s+(?:um|uma|uns|umas))?\s+" +
                                       re.escape(equipamento) + r"(?!\w)")
                        if not equipamento or not re.search(comprovacao, norm(atual)):
                            raise ValueError("qualificador de atividade ambíguo")
                        composto += " " + complemento
                    if not composto or any(x is not antigo and norm(x.get("nome","")) == norm(composto) for x in atividades):
                        raise ValueError("atividade composta ambígua")
                if len(partes) == 2:
                    novo_nome = re.sub(r"^(?:a|o)\s+", "", partes[1].strip(" ."), flags=re.I)
                    if not novo_nome or any(x is not antigo and norm(x.get("nome","")) == norm(novo_nome) for x in atividades):
                        raise ValueError("atividade duplicada")
                    if composto:
                        antigo["nome"] = composto
                        # A descrição da ficha precificada continua ligada ao serviço mantido.
                        # O escopo integral conserva a redação técnica; o novo item exige composição.
                        if re.search(alvo_pat, norm(antigo.get("descricao") or "")):
                            antigo["descricao"] = composto
                        atividades.insert(atividades.index(antigo)+1, atividade(novo_nome))
                    else:
                        atividades[atividades.index(antigo)] = atividade(novo_nome)
                    titulo = str(d.get("tipo_servico") or "")
                    if titulo:
                        orig_titulo, norm_titulo = texto_normal(titulo)
                        for achado in reversed(list(re.finditer(r"(?<!\w)"+alvo_pat+r"(?!\w)",norm_titulo))):
                            orig_titulo = orig_titulo[:achado.start()]+novo_nome+orig_titulo[achado.end():]
                        d["tipo_servico"] = orig_titulo
                    # Do not transfer estimated labor or prices to an unrelated activity.
                    if ocorrencias:
                        for achado in reversed(ocorrencias):
                            orig = orig[:achado.start()] + novo_nome + orig[achado.end():]
                        d["escopo"] = orig
                    else:
                        d["escopo"] = inserir(novo_nome)
                else:
                    # Remove only the activity's own clause or an entire standalone line.
                    if complemento_individual:
                        # Inclua o complemento na remoção apenas quando ele estiver escrito junto ao alvo.
                        ocorrencias = list(re.finditer(r"(?<!\w)"+alvo_pat+
                            r"(?:\s+"+re.escape(norm(complemento_individual))+r")?(?!\w)", normal))
                    for achado in reversed(ocorrencias):
                        ini = max(orig.rfind("\n",0,achado.start()),orig.rfind(".",0,achado.start()))+1
                        fim = min([x for x in (orig.find("\n",achado.end()),orig.find(".",achado.end())) if x>=0] or [len(orig)])
                        linha = orig[ini:fim]
                        if re.sub(r"\b(?:do|da)\b","de",norm(linha).strip(" -•:")) in (alvo, re.sub(r"\b(?:do|da)\b","de",norm(nome_original)) if complemento_individual else alvo):
                            orig = orig[:ini] + orig[min(fim+1,len(orig)):]
                        elif re.search(r"(?i)(?:,\s*|\s+)(?:e|com)\s+$", orig[ini:achado.start()]) and not orig[achado.end():fim].strip():
                            inicio = ini + re.search(r"(?i)(?:,\s*|\s+)(?:e|com)\s+$",orig[ini:achado.start()]).start()
                            orig = orig[:inicio]+orig[achado.end():]
                        else:
                            raise ValueError("escopo ambíguo")
                    if composto:
                        antigo["nome"] = composto
                        if re.search(alvo_pat, norm(antigo.get("descricao") or "")):
                            antigo["descricao"] = composto
                        titulo, titulo_norm = texto_normal(str(d.get("tipo_servico") or ""))
                        trecho_titulo = re.fullmatch(r"(.+?)\s+(?:e|com)\s+"+alvo_pat, titulo_norm)
                        if trecho_titulo:
                            d["tipo_servico"] = titulo[trecho_titulo.start(1):trecho_titulo.end(1)].strip(" ,.")
                    else:
                        atividades.remove(antigo)
                        titulo, titulo_norm = texto_normal(str(d.get("tipo_servico") or ""))
                        complemento_pat = (r"(?:\s+"+re.escape(norm(complemento_individual))+r")?") if complemento_individual else ""
                        trecho_titulo = re.fullmatch(r"(.+?)\s*[, ]+?(?:e|com)\s+"+alvo_pat+
                            complemento_pat, titulo_norm)
                        if trecho_titulo:
                            d["tipo_servico"] = titulo[trecho_titulo.start(1):trecho_titulo.end(1)].strip(" ,.")
                    d["escopo"] = orig.strip()
                return d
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
    # Labelled field corrections take priority over changes to a technical clause.
    # A free-form clause is edited only when the target is uniquely identified.
    labels = "|".join(sorted(map(re.escape, aliases), key=len, reverse=True))
    comando_campo = re.match(rf"^{EDIT}(?:{labels})\b\s*(?::|para\b|pra\b|por\b)", t)
    if m in ("gerador","os","cadastro","lancamento") and not comando_campo:
        edicao = editar_texto(m, raw, d)
        if edicao is not None:
            return edicao
    labels = "|".join(sorted(map(re.escape, aliases), key=len, reverse=True))
    pat = re.compile(rf"(?:^|[;\n]+\s*|,\s*|\s+e\s+|\s+com\s+){EDIT}({labels})\b(?:\s*:\s*|\s+(?:(?:para|pra|de|em|por|eh|e)\s+)?)(?=\S)")
    matches = list(pat.finditer(t))
    if prefixo_nome and (not matches or matches[0].start() > 0):
        prefixo = raw[:matches[0].start() if matches else len(raw)].strip(" ,.;!")
        chave = {"cadastro":"nome","os":"cliente","lancamento":"descricao"}.get(m)
        if prefixo and chave:
            d[chave] = prefixo
            if not matches:
                return d
    if matches and (matches[0].start() == 0 or prefixo_nome):
        vistos = set()
        for i, match in enumerate(matches):
            k = aliases[match[1]]
            if k in vistos:
                raise ValueError("campo repetido")
            vistos.add(k)
            v = raw[match.end():matches[i+1].start() if i+1 < len(matches) else len(raw)].strip(" ,.;!")
            if not v or re.search(r"\b(?:e|mas)\s+(?:nao|confirme|aprove|cancele)\b", norm(v)):
                raise ValueError(k)
            if m == "cadastro" and d.get("tipo") and k not in cadastro.CAMPOS[d["tipo"]].split():
                raise ValueError(k)
            if m == "cadastro" and k == "cidade":
                v = re.sub(r",\s*(?:UF|estado)\s*[: ]\s*[A-Z]{2}$", "", v, flags=re.I).strip(" ,")
            if k in ("data", "data_previsao"):
                v = data(v, hoje, feriados)
            elif k == "hora_entrada":
                h = re.fullmatch(r"(\d{1,2})(?:h|:)(\d{2})?", norm(v))
                if not h or int(h[1]) > 23 or int(h[2] or 0) > 59:
                    raise ValueError(k)
                v = f"{int(h[1]):02d}:{int(h[2] or 0):02d}"
            elif m == "gerador" and k in gerador.PARAM:
                v = v.rstrip("% ")
                gerador.numero(v)
            elif m == "gerador" and k == "preco":
                v = moeda_validada(v, positivo=True)
                d["lucro_desejado"] = ""
            elif k in ("valor","lucro_desejado","preco_custo","preco_venda","valor_venda","custo","salario_base"):
                v = moeda_validada(v, positivo=k in ("valor","valor_venda","preco_venda"))
            elif m == "lancamento" and k in ("tipo","status"):
                v = norm(v)
                v = {"a pagar":"pagar","a receber":"receber","em aberto":"aberto","pendente":"aberto","quitado":"pago","recebido":"pago"}.get(v,v)
                if v not in (("pagar","receber") if k=="tipo" else ("aberto","pago")):
                    raise ValueError(k)
            if not v or len(str(v))>5000 or re.search(r"<[a-zA-Z/!]|\x00", str(v)):
                raise ValueError(k)
            d[k] = v
        return d
    if m=="os" and d.get("cliente") and d.get("tecnico") and raw and not re.match(r"^(?:alter|mud|corrig|remov|retir|inclu|confirm|aprov|cancel|menu|voltar|continuar|previa|listar|consult|bom|boa)\b",t):
        if not d.get("data_previsao"):
            try:
                d["data_previsao"]=data(raw,hoje,feriados)
                return d
            except ValueError:
                pass
        if not d.get("relato_cliente") and not re.search(r"[?;]",raw):
            d["relato_cliente"]=raw.strip(" .")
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
                d[k] = data(raw,hoje) if k == "data" else moeda_validada(raw, positivo=True) if k=="valor" else raw.strip(" .")
                return d
    if m == "cadastro" and d.get("tipo") and d.get("nome") and not re.search(r"[:;]",raw):
        obrig = {"fornecedor":["categoria"],"funcionario":["cargo"],"servico":["unidade","valor_venda"],"produto":["unidade","preco_venda"]}
        k = next((k for k in obrig.get(d["tipo"],[]) if not d.get(k)),None)
        if k and not re.match(r"^(?:alter|mud|corrig|remov|retir|inclu|confirm|aprov|cancel|menu|voltar|continuar|previa)",t):
            if k not in ("valor_venda","preco_venda") and "," in raw:
                return None
            d[k]=moeda_validada(raw, positivo=True) if k in ("valor_venda","preco_venda") else raw.strip(" .")
            return d
    return d if d != antes and not t else None


def preservar(modelo, antes, novos):
    # A partial AI extraction may fill blanks, never replace an already supplied field.
    # Explicit edits must pass the deterministic editor or be clarified.
    d = copy.deepcopy(antes)
    for k in modelo:
        if k in novos and novos[k] not in ("", None, [], {}) and d.get(k) in ("",None,[],{}):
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
