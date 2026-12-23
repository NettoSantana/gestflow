# Caminho: GESTFLOW/apps/gestflow/test_whatsapp_operacoes.py
# Último recode: 2026-12-23T07:43:00-03:00
# Motivo: Testar troca, escopo, edição e operações por voz em base isolada.
import json
import unittest
from datetime import timedelta
from test_whatsapp_modulos_regression import ModFixture, TEL, a, w
from test_whatsapp_audit_regression import BASE
import assistente_operacoes as op

CRIAR = {
    "cliente": ("nome Cliente Fictício; cidade Salvador; telefone 71912345678",),
    "fornecedor": ("nome Fornecedor Fictício; categoria Material; cidade Salvador",),
    "funcionario": ("nome Pessoa Fictícia; cargo Eletricista; cidade Salvador",),
    "produto": ("nome Cabo Fictício; unidade m; preço de venda 150",),
    "servico": ("nome Inspeção Fictícia; unidade hora; valor de venda 250; tempo estimado 1 hora",),
    "pagar": ("Descrição: Material Fictício; valor 1200,45; vencimento amanhã",
              "pessoa: Fornecedor Alfa; categoria: Material; atividade: SEM ATIVIDADE; forma: boleto; documento: SEM DOCUMENTO"),
    "receber": ("Descrição: Receita Fictícia; valor 1234,45; vencimento amanhã",
                "pessoa: Cliente Alfa; categoria: Outros; atividade: SEM ATIVIDADE; forma: pix; documento: SEM DOCUMENTO"),
    "os": ("técnico TECNICO ALFA", "previsão amanhã; atividade: Inspeção visual; local: Galpão"),
    "gerador": ("serviço: limpeza; prazo 5 dias; validade 10 dias; pagamento pix; escopo: Limpeza de painel",
                "inclua atividade: Limpeza","adicione custo: Insumo; valor: 100","preço 300"),
    "orcamento": (BASE,"Valor global 4200, pagamento faturado em 30 dias.","Prazo de 5 dias úteis.","Validade de 20 dias.","APROVAR ESCOPO"),
}
CAMPOS = {
    "cliente": ("cidade","Camaçari","cidade","Camaçari"),
    "fornecedor": ("cidade","Camaçari","cidade","Camaçari"),
    "funcionario": ("cidade","Camaçari","cidade","Camaçari"),
    "produto": ("preco venda","175,50","preco_venda","175,50"),
    "servico": ("valor venda","275,50","valor_venda","275,50"),
    "pagar": ("valor","1250,50","valor","1.250,50"),
    "receber": ("valor","1250,50","valor","1.250,50"),
    "os": ("local","Oficina Fictícia","local_servico","Oficina Fictícia"),
    "gerador": ("prazo","8 dias","prazo_entrega","8 dias"),
    "orcamento": ("prazo","8 dias","prazo_entrega","8 dias"),
}

def state(f):
    ctx=w.Contexto(a,f.conn,TEL,f.key)
    w.session.update(ctx.sess)
    return op.carregar(ctx)

def choose(f,key,numero=False):
    st=state(f)
    assert st, "menu indisponível"
    indexes=[i for i,row in enumerate(st["opcoes"],1) if row[0]==key]
    assert len(indexes)==1, (key,st)
    i=indexes[0]
    return f.send(str(i)) if numero else f.send_type("gf-op:"+st["nonce"]+":"+str(i),"interactive")

def nav(f,mod,acao):
    f.send("OPERAÇÕES")
    if mod in op.CADASTROS:
        choose(f,"cadastros")
    choose(f,mod)
    return choose(f,acao)

def nav_menu(f,mod,acao,numero=False):
    """Entrar pelo MENU oferecido ao usuário, não pelo atalho OPERAÇÕES."""
    f.send("MENU")
    principal={"orcamento":1,"os":3,"gerador":5,"pagar":6,"receber":7}.get(mod,4)
    resp=f.send(str(principal)) if numero else f.send_type("gf-main:"+str(principal),"interactive")
    if mod in op.CADASTROS:
        resp=choose(f,mod,numero)
    assert state(f)["passo"]=="acao" and state(f)["mod"]==mod,resp
    assert [r[0] for r in state(f)["opcoes"][:4]]==list(op.ACOES),resp
    return choose(f,acao,numero)


def registro(f,mod,oid):
    tab=op.MODULOS[mod][1]
    row=f.conn.execute(f"SELECT * FROM {tab} WHERE empresa_id=1 AND id=?",(oid,)).fetchone()
    return dict(row) if row else None

def criar(f,mod,navegar=nav):
    tab=op.MODULOS[mod][1]
    antes=f.count_table(tab)
    navegar(f,mod,"criar")
    if mod in ("os","orcamento","gerador"):
        choose(f,"cliente:1")
    for msg in CRIAR[mod]:
        f.send(msg)
    assert f.count_table(tab)==antes,(mod,"gravou sem confirmação")
    cmd={"orcamento":"APROVAR RASCUNHO","gerador":"GERAR ORÇAMENTO","os":"CONFIRMAR OS",
         "pagar":"CONFIRMAR LANÇAMENTO","receber":"CONFIRMAR LANÇAMENTO"}.get(mod,"CONFIRMAR CADASTRO")
    resp=f.send(cmd)
    assert f.count_table(tab)==antes+1,(mod,resp,f.draft(),f.state())
    oid=f.conn.execute(f"SELECT max(id) FROM {tab} WHERE empresa_id=1").fetchone()[0]
    return oid,cmd

class Operacoes(unittest.TestCase):
    def test_menu_transporte(self):
        with ModFixture() as f:
            msg=f.send("MENU")
            payload=json.loads(op.serializar(msg)[len(op.PREFIXO):])
            self.assertEqual(payload["type"],"list")
            self.assertEqual(payload["action"]["sections"][0]["rows"][0]["id"],"gf-main:8")
            self.assertIn("Operações",f.send_type("gf-main:8","interactive"))
            st=state(f)
            self.assertEqual(st["passo"],"modulos")
            self.assertIn("criar",choose(f,"orcamento",numero=True).lower())

    def test_payload_limites(self):
        with ModFixture() as f:
            for i in range(9):
                f.conn.execute("INSERT INTO clientes(empresa_id,nome,status,cidade) VALUES(1,?,'ativo',?)",
                               ("Cliente "+str(i)+" X"*60,"Cidade "*40))
            f.conn.commit()
            msg=nav(f,"cliente","visualizar")
            payload=msg.payload
            self.assertLessEqual(len(payload["body"]["text"]),1024)
            rows=payload["action"]["sections"][0]["rows"]
            self.assertLessEqual(len(rows),10)
            self.assertTrue(all(len(r["title"])<=24 and len(r.get("description",""))<=72 for r in rows))
            self.assertTrue(all(r["id"].startswith("gf-op:") for r in rows))

    def test_isolamento_busca(self):
        with ModFixture() as f:
            nav(f,"cliente","visualizar")
            choose(f,"buscar")
            resp=f.send("CLIENTE PRIVADO")
            self.assertIn("Nenhum registro",resp)
            self.assertNotIn("id:2",[x[0] for x in state(f)["opcoes"]])
            self.assertEqual(f.count_table("clientes"),1)

    def test_paginacao_sem_saltar(self):
        with ModFixture() as f:
            for i in range(14):
                f.conn.execute("INSERT INTO clientes(empresa_id,nome,status) VALUES(1,?,'ativo')",(f"Cliente {i}",))
            f.conn.commit()
            nav(f,"cliente","visualizar")
            ids=[]
            for _ in range(3):
                st=state(f); ids += [r[0] for r in st["opcoes"] if r[0].startswith("id:")]
                if any(r[0]=="proxima" for r in st["opcoes"]):
                    choose(f,"proxima")
            self.assertEqual(len(ids),15)
            self.assertEqual(len(set(ids)),15)

    def test_exclusao_replay(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","excluir"); choose(f,"id:"+str(oid))
            st=state(f); clique="gf-op:"+st["nonce"]+":1"
            self.assertIn("Nada foi excluído",f.send("1"))
            self.assertIsNotNone(registro(f,"cliente",oid))
            self.assertIn("excluído",f.send_type(clique,"interactive"))
            self.assertIsNone(registro(f,"cliente",oid))
            self.assertIn("expirada",f.send_type(clique,"interactive"))

    def test_exclusao_concorrencia(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","excluir"); choose(f,"id:"+str(oid))
            f.conn.execute("UPDATE clientes SET cidade='Outra' WHERE id=?",(oid,))
            f.conn.commit()
            self.assertIn("não executada",choose(f,"confirmar"))
            self.assertIsNotNone(registro(f,"cliente",oid))

    def test_exclusao_cancelar(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","excluir");choose(f,"id:"+str(oid))
            antes=registro(f,"cliente",oid)
            self.assertIn("cancelada",f.send("CANCELAR"))
            self.assertEqual(registro(f,"cliente",oid),antes)

    def test_exclusao_pago(self):
        with ModFixture() as f:
            oid,_=criar(f,"pagar")
            f.conn.execute("UPDATE financeiro_titulos SET status='pago',data_pagamento=? WHERE id=?",(f.today_s,oid))
            f.conn.commit()
            nav(f,"pagar","excluir")
            self.assertIn("protegido",choose(f,"id:"+str(oid)))
            self.assertEqual(registro(f,"pagar",oid)["status"],"pago")

    def test_permissao_revogada(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","excluir");choose(f,"id:"+str(oid))
            f.conn.execute("UPDATE empresas SET modulos_ativos=? WHERE id=1",(json.dumps({"assistente_whatsapp":True,"orcamentos":True,"clientes":False}),))
            f.conn.commit()
            with self.assertRaises(PermissionError):
                choose(f,"confirmar")
            self.assertIsNotNone(registro(f,"cliente",oid))

    def test_rascunho_preservado(self):
        with ModFixture() as f:
            f.finance()
            antes=f.draft()
            nav(f,"cliente","visualizar")
            choose(f,"id:1")
            self.assertEqual(f.draft(),antes)
            self.assertIn("rascunho pendente",choose(f,"editar"))
            self.assertEqual(f.draft(),antes)

    def test_menu_expirado(self):
        with ModFixture() as f:
            f.send("OPERAÇÕES")
            stale="gf-op:"+state(f)["nonce"]+":1"
            f.conn.execute("UPDATE wa_operacoes_menu SET ts=ts-1000")
            f.conn.commit()
            self.assertIn("expirada",f.send_type(stale,"interactive"))
            self.assertEqual(f.count(),0)
        with ModFixture() as f:
            f.send("MENU")
            f.conn.execute("UPDATE wa_agentes SET ts=ts-1000")
            f.conn.commit()
            self.assertIn("Menu expirado",f.send("3"))
            self.assertIn("Operações GestFlow",f.send("OPERAÇÕES"))
            self.assertIn("Clientes",f.send("3"))
            self.assertIn("Criar",f.send("1"))
            f.conn.execute("UPDATE wa_operacoes_menu SET ts=ts-1000")
            f.conn.commit()
            self.assertIn("Menu expirado",f.send("1"))
            self.assertEqual(f.count(),0)

    def test_fila_interativa_autorizacao(self):
        with ModFixture() as f:
            msg=nav(f,"cliente","visualizar")
            c=w.Contexto(a,f.conn,TEL,f.key)
            self.assertTrue(op.autorizar_envio(c,msg.payload))
            choose(f,"id:1")
            c=w.Contexto(a,f.conn,TEL,f.key)
            self.assertFalse(op.autorizar_envio(c,msg.payload))

    def test_webhook_preserva_id(self):
        row={"type":"interactive","interactive":{"list_reply":{"id":"gf-op:"+"a"*24+":1","title":"Outro título"}}}
        self.assertEqual(a._texto_mensagem_whatsapp(row),row["interactive"]["list_reply"]["id"])

def ciclo_completo(f, mod, oid, before, navegar=nav):
    """Comprova o mesmo registro por seleção, edição, releitura e exclusão."""
    tab=op.MODULOS[mod][1]
    outros=lambda: [tuple(r) for r in f.conn.execute(
        f"SELECT * FROM {tab} WHERE id<>? ORDER BY id",(oid,))]
    preservados=outros()
    navegar(f,mod,"visualizar")
    resp=choose(f,"id:"+str(oid))
    assert "#"+str(oid) in resp, resp
    assert registro(f,mod,oid)==before
    assert "Edição" in choose(f,"editar")
    k,v,col,esperado=CAMPOS[mod]
    choose(f,"campo:"+k)
    f.send(v)
    assert registro(f,mod,oid)==before, "Alterou antes de confirmar"
    assert "atualizado" in choose(f,"confirmar").lower()
    alterado=registro(f,mod,oid)
    assert alterado[col]==esperado, (col,alterado[col],esperado)
    navegar(f,mod,"visualizar")
    resp=choose(f,"id:"+str(oid))
    assert esperado in resp, resp
    assert registro(f,mod,oid)==alterado
    assert "Confirmar exclusão" in choose(f,"excluir")
    assert registro(f,mod,oid)==alterado
    choose(f,"voltar")
    assert registro(f,mod,oid)==alterado, "Cancelamento alterou o registro"
    navegar(f,mod,"excluir")
    assert "Confirmar exclusão" in choose(f,"id:"+str(oid))
    assert registro(f,mod,oid)==alterado
    st=state(f)
    clique="gf-op:"+st["nonce"]+":1"
    resp=f.send_type(clique,"interactive")
    restou=registro(f,mod,oid)
    assert restou is None or restou["status"] in ("cancelado","excluida"),resp
    assert "expirada" in f.send_type(clique,"interactive")
    assert registro(f,mod,oid)==restou
    assert outros()==preservados, "Outro registro foi alterado"
    navegar(f,mod,"visualizar")
    choose(f,"buscar")
    resp=f.send(str(oid))
    if restou is None:
        assert "id:"+str(oid) not in [r[0] for r in state(f)["opcoes"]],resp
    else:
        resp=choose(f,"id:"+str(oid))
        assert restou["status"] in resp,resp


def criar_teste(mod,acao):
    def teste(self):
        with ModFixture() as f:
            oid,cmd=criar(f,mod,nav_menu)
            before=registro(f,mod,oid)
            self.assertIsNotNone(before)
            if acao=="criar":
                f.send(cmd)
                self.assertEqual(registro(f,mod,oid),before)
                return
            if acao=="excluir":
                ciclo_completo(f,mod,oid,before,nav_menu)
                return
            nav_menu(f,mod,acao)
            resp=choose(f,"id:"+str(oid))
            if acao=="visualizar":
                self.assertIn("#"+str(oid),resp)
                self.assertNotIn("PRIVADO",resp)
                self.assertEqual(registro(f,mod,oid),before)
                if mod in ("funcionario","servico"):
                    f.send("MENU")
                    self.assertIn(op.MODULOS[mod][0],f.send("Liste "+op.MODULOS[mod][0].lower()))
            elif acao=="editar":
                k,v,col,esperado=CAMPOS[mod]
                self.assertIn("Edição",resp)
                choose(f,"campo:"+k)
                f.send(v)
                self.assertEqual(registro(f,mod,oid),before)
                resp=choose(f,"confirmar")
                self.assertIn("atualizado",resp.lower())
                self.assertEqual(registro(f,mod,oid)[col],esperado)
                if mod=="gerador":
                    self.assertEqual(f.conn.execute("SELECT prazo FROM orcamento_gerador_dados WHERE orcamento_id=?",(oid,)).fetchone()[0],esperado)
                    self.assertEqual(registro(f,mod,oid)["valor_total"],before["valor_total"])
    teste.__name__="test_"+mod+"_"+acao
    return teste

for mod in CRIAR:
    for acao in op.ACOES:
        teste=criar_teste(mod,acao)
        setattr(Operacoes,teste.__name__,teste)

def sugestao(f,msg):
    c=w.Contexto(a,f.conn,TEL,f.key)
    w.session.update(c.sess)
    r=op.sugestoes(c,msg)
    f.conn.commit()
    return r

def _confirmar_com_botao(self):
    with ModFixture() as f:
        nav(f,"cliente","criar")
        resposta=f.send("nome Cliente Botão; cidade Salvador")
        menu=sugestao(f,resposta)
        self.assertIsInstance(menu,op.Resposta)
        self.assertEqual(f.count_table("clientes"),1)
        self.assertIn("concluído",choose(f,"CONFIRMAR CADASTRO"))
        self.assertEqual(f.count_table("clientes"),2)

def _categoria_por_lista(self):
    with ModFixture() as f:
        nav(f,"pagar","criar")
        msg=f.send("Descrição: Serviço; valor 100; pessoa: Fornecedor Alfa")
        menu=sugestao(f,msg)
        self.assertIsInstance(menu,op.Resposta)
        self.assertEqual(len(menu.payload["action"]["sections"][0]["rows"]),10)
        choose(f,"categoria: Manutenção")
        self.assertEqual(f.draft()["d"]["categoria"],"Manutenção")
        self.assertEqual(f.count_table("financeiro_titulos"),0)

def _orcamento_previa_opcoes(self):
    with ModFixture() as f:
        f.start(True)
        msg=f.send("CONTINUAR")
        menu=sugestao(f,msg)
        self.assertIsInstance(menu,op.Resposta)
        self.assertIn("Editar valor",menu)
        choose(f,"3")
        self.assertEqual(f.state()[0],"valor")
        self.assertEqual(f.count(),0)

def _exclusao_gerador_vinculado(self):
    with ModFixture() as f:
        oid,_=criar(f,"gerador")
        aid=registro(f,"gerador",oid)["atividade_financeira_id"]
        f.conn.execute("INSERT INTO financeiro_titulos(empresa_id,tipo,descricao,atividade_financeira_id,status) VALUES(1,'receber','FICTICIO',?,'aberto')",(aid,))
        f.conn.commit()
        nav(f,"gerador","excluir")
        self.assertIn("protegido",choose(f,"id:"+str(oid)))
        self.assertIsNotNone(registro(f,"gerador",oid))
        self.assertEqual(f.count_table("financeiro_titulos"),1)

Operacoes.test_confirmar_com_botao=_confirmar_com_botao
Operacoes.test_categoria_por_lista=_categoria_por_lista
Operacoes.test_orcamento_previa_opcoes=_orcamento_previa_opcoes
Operacoes.test_exclusao_gerador_vinculado=_exclusao_gerador_vinculado

def _fila_envio_real_mock(self):
    from unittest.mock import patch
    with ModFixture() as f:
        msg=nav(f,"cliente","visualizar")
        row={"kind":"interactive","payload":json.dumps(msg.payload),"identity":json.dumps(f.key),
             "origin":TEL,"recipient":TEL}
        self.assertTrue(a._wa_outbox_autorizado(row))
        with patch.object(a,"enviar_payload_whatsapp",return_value=(True,"",{"messages":[{"id":"wamid.fake"}]})) as send:
            self.assertTrue(a._wa_outbox_enviar(row)[0])
            args,kwargs=send.call_args
            self.assertEqual(args,(TEL,msg.payload))
            self.assertEqual(kwargs["tipo"],"interactive")
        row["recipient"]="5599999999999"
        self.assertFalse(a._wa_outbox_autorizado(row))

def _sugestao_antiga(self):
    with ModFixture() as f:
        nav(f,"cliente","criar")
        msg=f.send("nome Cliente Fictício; cidade Salvador")
        sugestao(f,msg)
        old="gf-op:"+state(f)["nonce"]+":1"
        f.send("cidade Camaçari")
        self.assertIn("expirada",f.send_type(old,"interactive"))
        self.assertEqual(f.count_table("clientes"),1)
        self.assertEqual(f.draft()["d"]["cidade"],"Camaçari")

Operacoes.test_fila_envio_real_mock=_fila_envio_real_mock
Operacoes.test_sugestao_antiga=_sugestao_antiga


class OperacoesReal(unittest.TestCase):
    """Regressões do WhatsApp real de 22/12; somente banco fictício e transporte mockado."""

    def resposta_financeira(self,f,mod):
        nav(f,mod,"criar")
        f.send("Manutenção fictícia")
        resposta=w.processar(a,TEL,f.key,("123,45","text","wamid.fake.123","000"))
        self.assertTrue(resposta.startswith(op.PREFIXO),resposta)
        payload=json.loads(resposta[len(op.PREFIXO):])
        self.assertIn("SEM PESSOA",json.dumps(payload))
        self.assertEqual(f.draft()["d"]["valor"],"123,45")
        return dict(kind="interactive",payload=json.dumps(payload),identity=json.dumps(f.key),
                    origin=TEL,recipient=TEL)

    def verificar_entrega(self,f,mod):
        from unittest.mock import patch
        row=self.resposta_financeira(f,mod)
        self.assertTrue(a._wa_outbox_autorizado(row))
        with patch.object(a,"enviar_payload_whatsapp",return_value=(True,"",{"messages":[{"id":"wamid.fake"}]})) as send:
            self.assertTrue(a._wa_outbox_enviar(row)[0])
            send.assert_called_once()
        choose(f,"pessoa: SEM PESSOA")
        self.assertEqual(f.draft()["d"]["valor"],"123,45")
        self.assertEqual(f.count_table("financeiro_titulos"),0)

    def test_pagar_centavos_entrega(self):
        with ModFixture() as f:
            self.verificar_entrega(f,"pagar")

    def test_receber_centavos_entrega(self):
        with ModFixture() as f:
            self.verificar_entrega(f,"receber")

    def test_fila_rascunho_alterado(self):
        with ModFixture() as f:
            row=self.resposta_financeira(f,"pagar")
            self.assertTrue(a._wa_outbox_autorizado(row))
            choose(f,"pessoa: SEM PESSOA")
            self.assertFalse(a._wa_outbox_autorizado(row))

    def test_fila_rascunho_cancelado(self):
        with ModFixture() as f:
            row=self.resposta_financeira(f,"receber")
            f.send("CANCELAR")
            self.assertFalse(a._wa_outbox_autorizado(row))
            self.assertEqual(f.count_table("financeiro_titulos"),0)

    def test_fila_destinatario_isolado(self):
        with ModFixture() as f:
            row=self.resposta_financeira(f,"pagar")
            row["recipient"]="5599999999999"
            self.assertFalse(a._wa_outbox_autorizado(row))

    def web_orcamento(self,f):
        oid,_=criar(f,"orcamento")
        f.conn.execute("UPDATE orcamentos SET origem='manual',modo_apresentacao='detalhado' WHERE id=?",(oid,))
        f.conn.execute("INSERT INTO orcamento_itens(empresa_id,orcamento_id,tipo_item,descricao,quantidade,valor_unitario,subtotal) VALUES(1,?,'produto','Cabo',2,'12,00','24,00')",(oid,))
        f.conn.commit()
        return oid

    def itens(self,f,oid):
        return [tuple(r) for tabela in ("orcamento_itens","orcamento_apresentacao_itens","orcamento_adicionais_mao_obra")
                for r in f.conn.execute("SELECT * FROM "+tabela+" WHERE empresa_id=1 AND orcamento_id=? ORDER BY id",(oid,))]

    def editar_web(self,f,oid):
        nav(f,"orcamento","editar")
        msg=choose(f,"id:"+str(oid))
        self.assertIn("Edição de",msg)
        self.assertEqual([r[0] for r in state(f)["opcoes"] if r[0].startswith("campo:")],
                         ["campo:pagamento","campo:prazo","campo:validade"])

    def test_orcamento_web_condicoes(self):
        with ModFixture() as f:
            oid=self.web_orcamento(f)
            antes=registro(f,"orcamento",oid)
            itens=self.itens(f,oid)
            self.editar_web(f,oid)
            choose(f,"campo:prazo")
            f.send("12 dias")
            self.assertEqual(registro(f,"orcamento",oid),antes)
            choose(f,"campo:pagamento")
            f.send("Faturado 45 dias")
            choose(f,"campo:validade")
            f.send("25 dias")
            self.assertIn("atualizado com sucesso",choose(f,"confirmar"))
            depois=registro(f,"orcamento",oid)
            self.assertEqual(depois["prazo_entrega"],"12 dias")
            self.assertIn("45 dias",depois["forma_pagamento"])
            self.assertEqual(depois["validade"],(f.today+timedelta(days=25)).isoformat())
            self.assertEqual(depois["versao"],antes["versao"]+1)
            self.assertEqual(self.itens(f,oid),itens)
            self.assertEqual({k:v for k,v in depois.items() if k not in ("prazo_entrega","forma_pagamento","validade","versao","atualizado_em")},
                             {k:v for k,v in antes.items() if k not in ("prazo_entrega","forma_pagamento","validade","versao","atualizado_em")})
            self.assertEqual(f.count(),1)

    def test_orcamento_web_valor_protegido(self):
        with ModFixture() as f:
            oid=self.web_orcamento(f)
            antes=registro(f,"orcamento",oid)
            self.editar_web(f,oid)
            self.assertIn("painel",f.send("Altere valor para 5000"))
            self.assertEqual(f.draft()["d"],{})
            self.assertEqual(registro(f,"orcamento",oid),antes)

    def test_orcamento_web_escopo_protegido(self):
        with ModFixture() as f:
            oid=self.web_orcamento(f)
            antes=registro(f,"orcamento",oid)
            self.editar_web(f,oid)
            self.assertIn("painel",f.send("Altere escopo para Troca de cabos"))
            self.assertEqual(f.draft()["d"],{})
            self.assertEqual(registro(f,"orcamento",oid),antes)

    def test_orcamento_web_cancelar(self):
        with ModFixture() as f:
            oid=self.web_orcamento(f)
            antes=registro(f,"orcamento",oid)
            self.editar_web(f,oid)
            choose(f,"campo:prazo")
            f.send("12 dias")
            choose(f,"cancelar")
            self.assertEqual(registro(f,"orcamento",oid),antes)

    def test_orcamento_web_concorrencia(self):
        with ModFixture() as f:
            oid=self.web_orcamento(f)
            self.editar_web(f,oid)
            choose(f,"campo:prazo")
            f.send("12 dias")
            f.conn.execute("UPDATE orcamentos SET versao=versao+1 WHERE id=?",(oid,))
            f.conn.commit()
            antes=registro(f,"orcamento",oid)
            self.assertIn("outra sessão",choose(f,"confirmar"))
            self.assertEqual(registro(f,"orcamento",oid),antes)

    def test_cadastros_voltar_submenu(self):
        with ModFixture() as f:
            f.send("OPERAÇÕES")
            choose(f,"cadastros")
            for mod in op.CADASTROS:
                choose(f,mod)
                choose(f,"voltar")
                self.assertEqual(state(f)["passo"],"cadastros")

    def test_cadastros_voltar_numerico(self):
        with ModFixture() as f:
            f.send("OPERAÇÕES")
            choose(f,"cadastros",numero=True)
            choose(f,"cliente",numero=True)
            choose(f,"visualizar",numero=True)
            choose(f,"voltar",numero=True)
            choose(f,"voltar",numero=True)
            self.assertEqual(state(f)["passo"],"cadastros")
            choose(f,"fornecedor",numero=True)
            self.assertEqual(state(f)["mod"],"fornecedor")


class CrudMenuPrincipal(unittest.TestCase):
    def test_ciclo_completo_pelo_menu_todos_modulos(self):
        for mod in CRIAR:
            for numero in (False,True):
                with self.subTest(mod=mod,entrada="número" if numero else "botão"), ModFixture() as f:
                    navegar=lambda x,m,a: nav_menu(x,m,a,numero)
                    oid,_=criar(f,mod,navegar)
                    ciclo_completo(f,mod,oid,registro(f,mod,oid),navegar)

    def test_gerador_atalho_nao_vira_equipamento(self):
        with ModFixture() as f:
            resp=f.send("Novo orçamento pelo gerador")
            self.assertIn("Escolha o cliente",resp)
            self.assertEqual(state(f)["mod"],"gerador")
            self.assertEqual(f.count(),0)
            self.assertFalse(f.draft().get("d"))
            resp=choose(f,"cliente:1")
            self.assertIn("CLIENTE ALFA",resp)
            self.assertEqual(f.draft()["d"],{"cliente":"CLIENTE ALFA"})

    def test_gerador_confirmacao_preserva_previa_grafico_e_estado(self):
        with ModFixture() as f:
            nav_menu(f,"gerador","criar"); choose(f,"cliente:1")
            for msg in CRIAR["gerador"][:-1]:
                f.send(msg)
            resp=w.processar(a,TEL,f.key,(CRIAR["gerador"][-1],"text","100","000"))
            self.assertTrue(resp.startswith("__WA_MODULO_PREVIA__:"),resp)
            dados=json.loads(resp.split(":",1)[1])
            self.assertIn("Total R$",dados["msg"])
            self.assertIn("5 dias",dados["msg"])
            self.assertGreater(dados["g"]["custo_total"],0)
            self.assertEqual(f.count(),0)
            payload=dados["opcoes"]
            self.assertEqual(payload["type"],"button")
            self.assertTrue(a._wa_outbox_autorizado(dict(kind="interactive",payload=json.dumps(payload),
                identity=json.dumps(f.key),origin=TEL,recipient=TEL)))
            antigo=payload["action"]["buttons"][0]["reply"]["id"]
            f.send("prazo 7 dias")
            self.assertIn("expirada",f.send_type(antigo,"interactive"))
            self.assertEqual(f.count(),0)
            resp=w.processar(a,TEL,f.key,("CONTINUAR","text","101","000"))
            dados=json.loads(resp.split(":",1)[1])
            self.assertIn("7 dias",dados["msg"])
            self.assertIn("__WA_ORCAMENTO_CRIADO__",choose(f,"GERAR ORÇAMENTO"))
            self.assertEqual(f.count(),1)

    def test_financeiro_resumo_e_voltar_menu(self):
        with ModFixture() as f:
            f.finance_rows()
            f.send("MENU"); f.send_type("gf-main:2","interactive")
            self.assertEqual(state(f)["passo"],"financeiro")
            self.assertIn("A pagar",choose(f,"resumo"))
            choose(f,"pagar")
            self.assertEqual(state(f)["mod"],"pagar")
            choose(f,"voltar"); self.assertIn("GestFlow • Assistente",choose(f,"sair"))

    def test_lista_identifica_id_e_confirmacao_volta_modulo(self):
        with ModFixture() as f:
            nav_menu(f,"cliente","criar")
            resp=f.send("nome Cliente Fictício; cidade Salvador; email teste@example.invalid")
            sugestao(f,resp)
            resp=choose(f,"CONFIRMAR CADASTRO")
            oid=f.conn.execute("SELECT max(id) FROM clientes WHERE empresa_id=1").fetchone()[0]
            self.assertIn("ID "+str(oid),resp)
            self.assertEqual(state(f)["passo"],"acao")
            resp=choose(f,"visualizar")
            self.assertIn("#"+str(oid),resp)
            resp=choose(f,"id:"+str(oid))
            self.assertIn("teste@example.invalid",resp)
            self.assertIn("Salvador",resp)

    
class RegressaoWhatsAppReal221226(unittest.TestCase):
    def test_produto_preco_com_centavos_sem_rotulo(self):
        with ModFixture() as f:
            f.send("MENU")
            f.send("Criar produto")
            f.send("Produto Fictício")
            f.send("un")
            msg=f.send("12,34")
            self.assertTrue(f.draft()["assinatura"],msg)
            self.assertEqual(f.draft()["d"]["preco_venda"],"12,34")
            self.assertEqual(f.count_table("produtos"),0)
            f.send("CONFIRMAR CADASTRO")
            self.assertEqual(f.count_table("produtos"),1)

    def test_gerador_equipe_sem_duplicar_diaria(self):
        from unittest.mock import patch
        from test_whatsapp_modulos_regression import AuditoriaReal59
        with ModFixture() as f:
            nav(f,"gerador","criar"); choose(f,"cliente:1")
            dados=dict(cliente="CLIENTE ALFA",tipo_servico="Inspeção visual",
                escopo="Inspeção visual de luminária.",prazo="2 dias úteis",validade="10 dias",
                forma_pagamento="PIX",atividades=[dict(nome="Inspeção visual",quantidade=1,
                mao=[dict(funcao="Técnico",pessoas="",tempo=1,unidade="dia",custo_unitario=10)],
                custo=[dict(descricao="Custo diário técnico",valor=10)],material=[],adicional=[])])
            texto="Serviço fictício de inspeção visual de luminária. Sem materiais. Equipe 1 técnico por 1 dia, custo por dia R$ 10,00. Prazo 2 dias úteis, validade 10 dias, pagamento PIX."
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(w.urllib.request,"urlopen",return_value=AuditoriaReal59().mock_ai(dados)):
                resp=f.send(texto)
            d=f.draft()["d"]
            self.assertEqual(d["atividades"][0]["mao"][0]["pessoas"],1,resp)
            self.assertEqual(d["atividades"][0]["custo"],[])
            self.assertNotIn("R$",d["escopo"])
            self.assertNotIn("custo por",d["escopo"].lower())
            self.assertIn("EQUIPE INFORMADA",d["escopo"])
            ctx=w.Contexto(a,f.conn,TEL,f.key)
            w.session.update(ctx.sess)
            self.assertEqual(w.gerador.calcular(ctx,d)[2]["custo_total"],10)
            self.assertEqual(f.count(),0)
            self.assertIn("10",resp)
            resp=f.send("Técnico: 1 pessoa, 1 dia, custo por pessoa R$ 12,00. Exclua os outros custos, não há outros custos.")
            self.assertEqual(f.draft()["d"]["atividades"][0]["mao"][0]["custo_unitario"],12,resp)
            self.assertEqual(f.draft()["d"]["atividades"][0]["custo"],[])
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"]["atividades"][0]["mao"][0]["custo_unitario"],10)
            self.assertEqual(f.count(),0)

    def test_gerador_preserva_custo_independente(self):
        import assistente_gerador as g
        d=dict(atividades=[dict(nome="Teste",mao=[dict(funcao="Técnico",pessoas=1)],
            custo=[dict(descricao="Custo diário técnico",valor=10),dict(descricao="Deslocamento",valor=20)])])
        novo=g.equipe_explicita("Equipe 1 técnico por 1 dia, custo por dia R$ 10,00. Deslocamento R$ 20,00.",d,extracao=True)
        self.assertEqual(len(novo["atividades"][0]["custo"]),2)
        self.assertEqual(len(d["atividades"][0]["custo"]),2)

    def test_pdf_menu_todos_modulos(self):
        for mod in op.MODULOS:
            with self.subTest(mod=mod),ModFixture() as f:
                oid,_=criar(f,mod)
                antes=registro(f,mod,oid)
                nav(f,mod,"visualizar"); choose(f,"id:"+str(oid))
                resp=choose(f,"pdf")
                prefixo="__WA_OS_PDF__:" if mod=="os" else "__WA_ORCAMENTO_CONSULTA_PDF__:" if mod in ("orcamento","gerador") else "__WA_REGISTRO_PDF__:"
                self.assertTrue(resp.startswith(prefixo),resp)
                self.assertEqual(registro(f,mod,oid),antes)

    def test_pdf_cadastro_isolamento_e_envio(self):
        from unittest.mock import patch
        with ModFixture() as f:
            self.assertTrue(f.send("PDF do cliente #1").startswith("__WA_REGISTRO_PDF__"))
            self.assertIn("não localizado",f.send("PDF do cliente #2"))
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="registro_pdf",
                     payload=json.dumps(dict(mod="cliente",id=1)))
            self.assertTrue(a._wa_outbox_autorizado(job))
            self.assertFalse(a._wa_outbox_autorizado(dict(job,payload=json.dumps(dict(mod="cliente",id=2)))))
            self.assertFalse(a._wa_outbox_autorizado(dict(job,recipient="5511888888888")))
            with patch.object(a,"_wa_registro_pdf",return_value=(b"%PDF-1.4 test","cliente.pdf")) as render, patch.object(a,"_upload_pdf_whatsapp",return_value=(True,"ok","MID",{})), patch.object(a,"enviar_payload_whatsapp",return_value=(True,"ok",{})) as enviar:
                self.assertTrue(a._wa_outbox_enviar(job)[0])
                self.assertEqual(render.call_args.args[1]["empresa_id"],1)
                self.assertEqual(enviar.call_args.kwargs["tipo"],"document")
            f.conn.execute("UPDATE empresas SET modulos_ativos=? WHERE id=1",(json.dumps({"assistente_whatsapp":True,"clientes":False}),))
            f.conn.commit()
            self.assertFalse(a._wa_outbox_autorizado(job))


class GeradorComposicaoGuiada(unittest.TestCase):
    def preparar(self,f):
        f.conn.execute("UPDATE funcionarios SET custo_dia='10,25',custo_hora='1,50',custo_mensal='225,50' WHERE empresa_id=1")
        f.conn.execute("INSERT INTO funcionarios(empresa_id,nome,status,cargo,custo_dia,custo_hora,custo_mensal) VALUES(1,'TECNICO BETA','ativo','Eletricista','20,00','3,00','440,00')")
        for eid,nome,status,custo in ((1,"CABO TESTE","ativo","2,50"),(1,"SEM CUSTO","ativo","0"),(1,"INATIVO TESTE","inativo","90"),(2,"MATERIAL PRIVADO","ativo","999")):
            f.conn.execute("INSERT INTO produtos(empresa_id,nome,status,unidade,preco_custo,preco_venda) VALUES(?,?,?,'m',?,'500,00')",(eid,nome,status,custo))
        f.conn.commit()
        nav_menu(f,"gerador","criar")
        choose(f,"cliente:1")
        self.assertEqual(state(f)["passo"],"gerador_inicio")
        f.send("serviço: inspeção; prazo 5 dias; validade 10 dias; pagamento pix; escopo: Inspeção de instalação elétrica")
        f.send("COMPOSIÇÃO")
        choose(f,"atividade")
        choose(f,"incluir")
        f.send("Inspeção elétrica")
        choose(f,"voltar")
        f.send("COMPOSIÇÃO")

    def grupo(self,f,g):
        f.send("COMPOSIÇÃO")
        choose(f,g); choose(f,"at:0")

    def adicionar(self,f,g,nome,quantidade,unidade=None):
        self.grupo(f,g); choose(f,"incluir")
        st=state(f)
        chave=next(x[0] for x in st["opcoes"] if x[1]==nome)
        choose(f,chave); f.send(quantidade)
        if unidade: choose(f,unidade)
        return f.draft()["d"]["atividades"][0][g]

    def calcular(self,f):
        ctx=w.Contexto(a,f.conn,TEL,f.key); w.session.update(ctx.sess)
        return w.gerador.calcular(ctx,ctx.info["d"])

    def test_equipe_catalogo_dois_por_tres_sem_ia(self):
        with ModFixture() as f:
            self.preparar(f)
            itens=self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            self.assertEqual(itens[0]["pessoas"],2)
            self.assertEqual(itens[0]["tempo"],3)
            self.assertEqual(itens[0]["custo_unitario"],10.25)
            self.assertEqual(f.draft()["d"]["atividades"][0]["quantidade"],1)
            self.assertEqual(self.calcular(f)[2]["custo_total"],61.50)
            self.assertEqual(f.count(),0)

    def test_materiais_editar_excluir_e_preservar_cadastros(self):
        with ModFixture() as f:
            self.preparar(f)
            antes=[tuple(x) for x in f.conn.execute("SELECT * FROM produtos ORDER BY id")]
            self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            itens=self.adicionar(f,"material","CABO TESTE","10")
            self.assertEqual(itens[0]["valor_unitario"],2.5)
            self.assertEqual(self.calcular(f)[2]["custo_total"],86.5)
            choose(f,"item:0"); choose(f,"editar"); f.send("12")
            self.assertEqual(self.calcular(f)[2]["custo_total"],91.5)
            choose(f,"item:0"); choose(f,"excluir"); choose(f,"confirmar")
            self.assertEqual(self.calcular(f)[2]["custo_total"],61.5)
            self.assertEqual(antes,[tuple(x) for x in f.conn.execute("SELECT * FROM produtos ORDER BY id")])
            self.assertEqual(f.count(),0)

    def test_catalogo_isolado_duplicado_e_sem_custo(self):
        with ModFixture() as f:
            self.preparar(f)
            self.grupo(f,"material")
            msg=choose(f,"incluir")
            self.assertNotIn("MATERIAL PRIVADO",msg)
            self.assertNotIn("INATIVO TESTE",msg)
            st=state(f); k=next(x[0] for x in st["opcoes"] if x[1]=="SEM CUSTO")
            choose(f,k); msg=f.send("2")
            self.assertIn("sem custo",msg.lower())
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"],[])
            self.adicionar(f,"material","CABO TESTE","2")
            msg=self.adicionar(f,"material","CABO TESTE","3")
            self.assertEqual(len(msg),1)
            self.assertEqual(msg[0]["quantidade"],2)

    def test_custo_semana_mes_hora_do_cadastro(self):
        for unidade,custo in (("semana",51.25),("mes",225.50),("hora",1.50)):
            with self.subTest(unidade=unidade),ModFixture() as f:
                self.preparar(f)
                self.adicionar(f,"mao","TECNICO ALFA","1 1",unidade)
                self.assertEqual(self.calcular(f)[2]["custo_total"],custo)

    def test_menu_expirado_e_permissao_de_catalogo(self):
        with ModFixture() as f:
            self.preparar(f)
            self.grupo(f,"material"); choose(f,"incluir")
            st=state(f); old="gf-op:"+st["nonce"]+":1"
            f.send("COMPOSIÇÃO")
            msg=f.send_type(old,"interactive")
            self.assertIn("expirada",msg.lower())
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"],[])
            self.grupo(f,"material"); choose(f,"incluir")
            st=state(f); old="gf-op:"+st["nonce"]+":1"
            from unittest.mock import patch
            real=w.Contexto.pode
            with patch.object(w.Contexto,"pode",lambda c,m,acao="visualizar": False if m=="produtos" else real(c,m,acao)):
                msg=f.send_type(old,"interactive")
                self.assertIn("indisponível",msg.lower())
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"],[])

    def test_atualizacao_custo_exige_nova_previa_e_cadastro_inativo(self):
        with ModFixture() as f:
            self.preparar(f)
            self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            f.send("COMPOSIÇÃO"); choose(f,"previa")
            self.assertTrue(f.draft()["assinatura"])
            f.conn.execute("UPDATE funcionarios SET custo_dia='20,00' WHERE empresa_id=1 AND nome='TECNICO ALFA'")
            f.conn.commit()
            msg=f.send("GERAR ORÇAMENTO")
            self.assertIn("prévia mudou",msg.lower())
            self.assertEqual(f.count(),0)
            self.assertEqual(self.calcular(f)[2]["custo_total"],120)
            f.conn.execute("UPDATE funcionarios SET status='inativo' WHERE empresa_id=1 AND nome='TECNICO ALFA'")
            f.conn.commit()
            f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.count(),0)
            self.assertFalse(f.draft()["assinatura"])

    def test_atividade_quantidade_edicao_desfazer_e_cancelar(self):
        with ModFixture() as f:
            self.preparar(f)
            self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            self.grupo(f,"atividade")
            choose(f,"qtd"); f.send("2")
            self.assertEqual(self.calcular(f)[2]["custo_total"],123)
            f.send("CONTINUAR"); f.send("VOLTAR")
            self.assertEqual(self.calcular(f)[2]["custo_total"],61.5)
            f.send("COMPOSIÇÃO"); f.send("MENU"); f.send("CONTINUAR")
            self.assertEqual(self.calcular(f)[2]["custo_total"],61.5)
            f.send("CANCELAR")
            self.assertEqual(f.count(),0)
            self.assertFalse(f.draft())

    def test_gerar_uma_vez_depois_previa(self):
        with ModFixture() as f:
            self.preparar(f)
            self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            f.send("COMPOSIÇÃO"); choose(f,"previa")
            self.assertTrue(f.draft()["assinatura"])
            resposta=f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.count(),1,resposta)
            f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.count(),1)

    def test_erro_real_duracao_nao_multiplica_atividade(self):
        from assistente_gerador import equipe_explicita
        texto="Serviço fictício de inspeção visual de luminária. Sem materiais. Equipe 2 técnicos por 3 dias, custo por dia R$ 10,25. Não há outros custos."
        d=dict(atividades=[dict(nome="Inspeção",quantidade=3,mao=[dict(funcao="Técnico",pessoas=2,tempo=3)],custo=[dict(descricao="Diária",valor=30.75)])])
        novo=equipe_explicita(texto,d,extracao=True)
        at=novo["atividades"][0]
        self.assertEqual(at["quantidade"],1)
        self.assertEqual(at["custo"],[])
        self.assertEqual(at["mao"][0]["pessoas"]*at["mao"][0]["tempo"]*at["mao"][0]["custo_unitario"],61.5)

    def test_menu_transportado_autorizado_e_busca_por_cargo(self):
        with ModFixture() as f:
            self.preparar(f)
            payload=w.processar(a,TEL,f.key,("COMPOSIÇÃO","text","100","000"))
            self.assertTrue(payload.startswith(op.PREFIXO),payload)
            p=json.loads(payload[len(op.PREFIXO):])
            self.assertTrue(a._wa_outbox_autorizado(dict(kind="interactive",payload=json.dumps(p),
                 identity=json.dumps(f.key),origin=TEL,recipient=TEL)))
            self.grupo(f,"mao")
            choose(f,"incluir"); choose(f,"buscar")
            msg=f.send("Eletricista")
            self.assertIn("TECNICO ALFA",msg)
            self.assertIn("TECNICO BETA",msg)
            self.assertNotIn("TECNICO PRIVADO",msg)
            antigo=f.draft()
            f.send("Bom dia")
            self.assertEqual(f.draft(),antigo)

    def test_remover_atividade_e_manter_outras(self):
        with ModFixture() as f:
            self.preparar(f)
            self.adicionar(f,"mao","TECNICO ALFA","2 3","dia")
            f.send("COMPOSIÇÃO"); choose(f,"atividade"); choose(f,"incluir")
            f.send("Teste independente")
            choose(f,"voltar")
            choose(f,"at:1"); choose(f,"excluir"); choose(f,"confirmar")
            self.assertEqual(len(f.draft()["d"]["atividades"]),1)
            self.assertEqual(self.calcular(f)[2]["custo_total"],61.5)

    def test_ia_nao_pode_atribuir_id_cadastro(self):
        from unittest.mock import patch
        from test_whatsapp_modulos_regression import AuditoriaReal59
        with ModFixture() as f:
            nav(f,"gerador","criar"); choose(f,"cliente:1")
            d=dict(tipo_servico="Inspeção",cliente="CLIENTE ALFA",escopo="Inspeção visual.",atividades=[
                dict(nome="Inspeção",quantidade=1,mao=[dict(funcao="Técnico",pessoas=1,tempo=1,unidade="dia",custo_unitario=30,cadastro_id=2)],material=[],custo=[],adicional=[])])
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(w.urllib.request,"urlopen",return_value=AuditoriaReal59().mock_ai(d)):
                resp=f.send("Inspeção visual de painel, equipe um técnico por um dia, custo R$ 30.")
            self.assertNotIn("cadastro_id",f.draft()["d"]["atividades"][0]["mao"][0],resp)

class VozOperacional(unittest.TestCase):
    def voz(self,f,frase):
        from unittest.mock import patch
        with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), \
             patch.object(a,"_wa_audio_transcrever",return_value=frase), \
             patch.object(a,"_wa_audio_interpretar",side_effect=AssertionError("interpretação externa")) as extrair, \
             patch.object(a.urllib.request,"urlopen",side_effect=AssertionError("rede")):
            msg=f.send_type("","audio")
            extrair.assert_not_called()
            return msg

    def empresas(self,f):
        for nome in ("APTAR BAHIA","MBRF"):
            f.conn.execute("INSERT INTO clientes(empresa_id,nome,status) VALUES(1,?,'ativo')",(nome,))
            f.conn.execute("INSERT INTO orcamentos(empresa_id,numero,cliente,status,valor_total,data) VALUES(1,?,?,'aberto','10,00','2026-12-22')",("ORC-2026-000"+("1" if nome=="MBRF" else "2"),nome))
        f.conn.commit()

    def test_filtro_voz(self):
        with ModFixture() as f:
            self.empresas(f)
            for nome in ("Apta","Aptar"):
                msg=self.voz(f,"Olá, é... gostaria de ver todos os orçamentos da "+nome+".")
                self.assertIn("APTAR BAHIA",msg)
                self.assertNotIn("MBRF",msg)

    def test_pedido_comercial_apos_lista(self):
        with ModFixture() as f:
            self.empresas(f)
            f.send("Liste todos os orçamentos")
            msg=self.voz(f,"Eu queria criar um orçamento, valor dez mil reais, cliente M B R F, prazo de entrega dez dias, faturado quarenta e cinco dias, validade da proposta dez dias.")
            etapa,d=f.state()
            self.assertEqual(etapa,"escopo",msg)
            self.assertEqual([d[k] for k in ("cliente","valor","prazo","pagamento","validade")],["MBRF","10.000,00","10 dias","faturado 45 dias","10 dias"])

    def test_novo_apos_consulta(self):
        with ModFixture() as f:
            self.empresas(f)
            f.send("Liste todos os orçamentos")
            msg=self.voz(f,"Eu queria fazer um novo orçamento.")
            self.assertEqual(f.state()[0],"cliente",msg)

    def test_lancamento_por_voz(self):
        with ModFixture() as f:
            msg=self.voz(f,"Gostaria de fazer um lançamento de contas a pagar.")
            self.assertEqual(f.draft()["d"]["tipo"],"pagar",msg)
            self.assertEqual(f.count_table("financeiro_titulos"),0)

    def test_spda_no_menu(self):
        with ModFixture() as f:
            self.empresas(f)
            f.send("MENU");f.send("1")
            msg=self.voz(f,"Quero fazer um orçamento pra Apta, serviço de inspeção de SPDA, dez dias de trabalho, tempo de execução no caso, dez dias a validade da proposta, faturado quarenta e cinco dias.")
            etapa,d=f.state()
            self.assertIn("SPDA",str(d),msg)
            self.assertEqual(d["cliente"],"APTAR BAHIA",msg)
            self.assertEqual((d["prazo"],d["validade"],d["pagamento"]),("10 dias","10 dias","faturado 45 dias"))
            self.assertFalse(d.get("valor"))
            self.assertEqual(f.count_table("orcamentos"),2)

    def test_operacoes_faladas(self):
        for mod in op.MODULOS:
            for acao in op.ACOES:
                with self.subTest(mod=mod,acao=acao),ModFixture() as f:
                    f.send("OPERAÇÕES")
                    if mod in op.CADASTROS:
                        choose(f,"cadastros")
                    choose(f,mod)
                    self.voz(f,acao)
                    if acao!="criar":
                        self.assertEqual(state(f)["acao"],acao)
                    else:
                        self.assertTrue(f.draft() or state(f) or f.state()[0])

    def test_bloqueio_exclusao_voz(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","excluir");choose(f,"id:"+str(oid))
            for fala in ("um","Confirmar exclusão","EXCLUIR DEFINITIVAMENTE 1"):
                self.assertIn("texto",self.voz(f,fala))
                self.assertIsNotNone(registro(f,"cliente",oid))

    def test_pdf_e_numeros(self):
        with ModFixture() as f:
            self.empresas(f)
            self.voz(f,"Menu")
            self.assertIn("Visualizar",self.voz(f,"Opção um."))
            self.assertIn("MBRF",self.voz(f,"três"))
            self.assertIn("__WA_ORCAMENTO_CONSULTA_PDF__",self.voz(f,"PDF do orçamento 2."))

    def test_edicao_pendente(self):
        with ModFixture() as f:
            oid,_=criar(f,"cliente")
            nav(f,"cliente","editar");choose(f,"id:"+str(oid))
            self.voz(f,"Cidade")
            self.voz(f,"Camaçari.")
            self.assertIn("texto",self.voz(f,"Confirmar edição"))
            self.assertNotEqual(registro(f,"cliente",oid)["cidade"],"Camaçari")
            choose(f,"confirmar")
            self.assertEqual(registro(f,"cliente",oid)["cidade"],"Camaçari")

    def test_voz_sem_gravacao(self):
        with ModFixture() as f:
            f.start(confirm=True)
            antes=f.count()
            for frase in ("Aprovar rascunho","um","Gerar orçamento","CONFIRMAR"):
                self.voz(f,frase)
                self.assertEqual(f.count(),antes)

    def test_cliente_ambiguo(self):
        with ModFixture() as f:
            self.empresas(f)
            f.conn.execute("INSERT INTO clientes(empresa_id,nome,status) VALUES(1,'APTAR SUL','ativo')")
            f.conn.commit()
            self.voz(f,"Quero criar um orçamento para Aptar.")
            self.assertEqual(f.state()[0],"cliente")
            self.assertFalse(f.state()[1].get("cliente_id"))


class VozSegunda(unittest.TestCase):
    voz=VozOperacional.voz
    empresas=VozOperacional.empresas
    primeiro="Eu queria criar um orçamento, valor dez mil reais, cliente M B R F, prazo de entrega dez dias, faturado quarenta e cinco dias, validade da proposta dez dias."
    segundo="Quero fazer um orçamento pra Apta, serviço de inspeção de SPDA, dez dias de trabalho, tempo de execução no caso, dez dias a validade da proposta, faturado quarenta e cinco dias."
    editar="Eu quero editar a proposta cento e vinte e três. O valor de dez mil, coloque oito mil e trezentos reais."

    def proposta(self,f):
        oid,_=criar(f,"orcamento")
        f.conn.execute("UPDATE orcamentos SET numero='ORC-2026-0123',valor_total='10.000,00' WHERE empresa_id=1 AND id=?",(oid,))
        f.conn.commit()
        return oid

    def test_previa(self):
        with ModFixture() as f:
            oid=self.proposta(f)
            antes=registro(f,"orcamento",oid)
            self.assertIn("10.000,00 → 8.300,00",self.voz(f,self.editar))
            self.voz(f,"Confirmar edição")
            self.assertEqual(antes,registro(f,"orcamento",oid))
            choose(f,"confirmar")
            self.assertEqual(registro(f,"orcamento",oid)["valor_total"],"8.300,00")

    def test_anterior(self):
        with ModFixture() as f:
            oid=self.proposta(f)
            self.assertIn("não confere",self.voz(f,self.editar.replace("dez mil","doze mil")))
            self.assertEqual(registro(f,"orcamento",oid)["valor_total"],"10.000,00")

    def test_ultimo(self):
        with ModFixture() as f:
            self.proposta(f)
            self.assertIn("0123",f.send("Editar proposta"))

    def test_ano(self):
        with ModFixture() as f:
            self.proposta(f)
            f.conn.execute("INSERT INTO orcamentos(empresa_id,numero,cliente,status,valor_total,data) VALUES(1,'ORC-2025-0123','ALFA','aberto','10,00','2025-12-22')")
            f.conn.commit()
            self.assertIn("ambíguo",self.voz(f,self.editar))

    def test_fluxo_real(self):
        with ModFixture() as f:
            self.empresas(f)
            self.voz(f,"Gostaria de ver todos os orçamentos da Apta")
            self.voz(f,self.primeiro)
            self.assertIn("Guardar e abrir",self.voz(f,self.segundo))
            f.send("Continuar")
            self.voz(f,"Serviço de instalação e análise de SPDA, 10 dias de serviço, 10 dias a validade da proposta, 40 dias, 45 dias faturado o pagamento.")
            etapa,d=f.state()
            self.assertEqual(etapa,"escopo_ia")
            self.assertEqual(d["escopo_contexto"],"instalação e análise de SPDA")
            self.assertTrue(d["escopo_gerar"])
            self.assertEqual((d["cliente"],d["valor"],d["prazo"],d["validade"],d["pagamento"]),
                             ("MBRF","10.000,00","10 dias","10 dias","faturado 45 dias"))

    def test_alternar(self):
        with ModFixture() as f:
            self.empresas(f)
            self.voz(f,self.primeiro)
            antes=f.state()
            self.voz(f,"Quero fazer um orçamento pra Apta")
            self.voz(f,"Descartar e abrir")
            self.assertEqual(antes,f.state())
            choose(f,"guardar")
            self.assertEqual(f.state()[1]["cliente"],"APTAR BAHIA")
            f.send("RETOMAR SALVO")
            self.assertEqual(f.state(),antes)
            f.send("RETOMAR SALVO")
            self.assertEqual(f.state()[1]["cliente"],"APTAR BAHIA")

    def test_modulos(self):
        nomes={"os":"ordem de serviço","pagar":"conta a pagar","receber":"conta a receber","gerador":"gerador de orçamentos"}
        for mod in op.MODULOS:
            with self.subTest(mod=mod),ModFixture() as f:
                oid,_=criar(f,mod)
                antes=registro(f,mod,oid)
                alvo=nomes.get(mod,mod)+" ID "+str(oid)
                self.assertIn("__WA_",self.voz(f,"PDF do "+alvo))
                self.assertIn("exclu",self.voz(f,"Excluir "+alvo).lower())
                self.assertEqual(antes,registro(f,mod,oid))

