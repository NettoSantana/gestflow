# Caminho: GESTFLOW/apps/gestflow/test_whatsapp_operacoes.py
# Último recode: 2026-12-22T04:37:48-03:00
# Motivo: provar operações guiadas reais em banco isolado, permissões, expiração e transporte.
import json
import unittest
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

def registro(f,mod,oid):
    tab=op.MODULOS[mod][1]
    row=f.conn.execute(f"SELECT * FROM {tab} WHERE empresa_id=1 AND id=?",(oid,)).fetchone()
    return dict(row) if row else None

def criar(f,mod):
    tab=op.MODULOS[mod][1]
    antes=f.count_table(tab)
    nav(f,mod,"criar")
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

def criar_teste(mod,acao):
    def teste(self):
        with ModFixture() as f:
            oid,cmd=criar(f,mod)
            before=registro(f,mod,oid)
            self.assertIsNotNone(before)
            if acao=="criar":
                f.send(cmd)
                self.assertEqual(registro(f,mod,oid),before)
                return
            nav(f,mod,acao)
            resp=choose(f,"id:"+str(oid))
            if acao=="visualizar":
                self.assertIn("#"+str(oid),resp)
                self.assertNotIn("PRIVADO",resp)
                self.assertEqual(registro(f,mod,oid),before)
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
            else:
                self.assertIn("Confirmar exclusão",resp)
                self.assertEqual(registro(f,mod,oid),before)
                resp=choose(f,"confirmar")
                r=registro(f,mod,oid)
                self.assertTrue(r is None or r["status"] in ("cancelado","excluida"),resp)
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
