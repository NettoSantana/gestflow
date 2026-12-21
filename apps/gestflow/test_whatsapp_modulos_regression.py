# Caminho: GESTFLOW/apps/gestflow/test_whatsapp_modulos_regression.py
# Último recode: 2026-12-21T19:19:57-03:00
# Motivo: regressões da auditoria real MAIN de 27 interações: título residual e abreviação de atividade.
import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import patch

import assistente_modulos as mod
from test_whatsapp_audit_regression import Fixture, a, w, TEL


class ModFixture(Fixture):
    def __enter__(self):
        super().__enter__()
        c=self.conn
        self.today=a.hoje_empresa()
        self.today_s=self.today.isoformat()
        self.tomorrow=(self.today+timedelta(days=1)).isoformat()
        self.yesterday=(self.today-timedelta(days=1)).isoformat()
        c.execute("UPDATE empresas SET modulos_ativos=?",(json.dumps(dict.fromkeys(
            ("assistente_whatsapp","orcamentos","clientes","financeiro","ordens_servico",
             "fornecedores","produtos","servicos","funcionarios","gerador_orcamentos"),True)),))
        for eid,name in ((1,"TECNICO ALFA"),(2,"TECNICO PRIVADO")):
            c.execute("INSERT INTO funcionarios(empresa_id,nome,status,cargo,custo_dia,custo_hora) VALUES(?,?,'ativo','Eletricista','120,00','15,00')",(eid,name))
        c.commit()
        return self

    def draft(self):
        row=self.conn.execute("SELECT dados FROM wa_agentes WHERE telefone=?",(TEL,)).fetchone()
        return json.loads(row[0]) if row else {}

    def count_table(self,t):
        return self.conn.execute(f"SELECT count(*) FROM {t} WHERE empresa_id=1").fetchone()[0]

    def send_type(self,t,tipo):
        ctx=w.Contexto(a,self.conn,TEL,self.key)
        w.session.update(ctx.sess)
        msg,_=ctx.executar(t,tipo,"100","000")
        self.conn.commit()
        return msg

    def finance(self, tipo="pagar"):
        self.send("Nova conta a "+tipo)
        self.send("Valor 1200,45; vencimento amanhã")
        self.send("Descrição: Material; pessoa: Fornecedor Alfa")
        self.send("categoria: Material; atividade: SEM ATIVIDADE; forma: boleto; documento: SEM DOCUMENTO")
        return self.draft()

    def finance_rows(self):
        rows=[(1,"pagar","MATERIAL ALFA","ALFA",self.today_s,"100,10","aberto",""),
              (1,"pagar","ENERGIA BETA","BETA",self.yesterday,"50,20","aberto",""),
              (1,"pagar","QUITADO GAMA","GAMA",self.yesterday,"20,30","pago",self.today_s),
              (1,"pagar","CANCELADO GAMA","GAMA",self.today_s,"900,00","cancelado",""),
              (1,"receber","RECEITA ALFA","ALFA",self.tomorrow,"500,50","aberto",""),
              (1,"receber","RECEITA BETA","BETA",self.today_s,"50,10","pago",self.today_s),
              (2,"pagar","SEGREDO FINANCEIRO","PRIVADO",self.today_s,"9999,99","aberto",""),
              (2,"receber","SEGREDO RECEBER","PRIVADO",self.today_s,"8888,88","aberto","")]
        self.conn.executemany("""INSERT INTO financeiro_titulos(empresa_id,tipo,descricao,pessoa,data_vencimento,valor,status,data_pagamento)
            VALUES(?,?,?,?,?,?,?,?)""",rows)
        self.conn.commit()

    def os_rows(self):
        self.conn.executemany("""INSERT INTO ordens_servico(empresa_id,numero,cliente,status,data_abertura,data_previsao,tecnico,relato_cliente)
            VALUES(?,?,?,?,?,?,?,?)""",[
            (1,"OS-2026-0101","CLIENTE ALFA","aberta",self.today_s,self.tomorrow,"TECNICO ALFA","Inspeção"),
            (1,"OS-2026-0102","CLIENTE BETA","finalizada",self.yesterday,self.today_s,"TECNICO ALFA","Instalação"),
            (2,"OS-2026-0900","CLIENTE PRIVADO","aberta",self.today_s,self.tomorrow,"TECNICO PRIVADO","OS PRIVADA")])
        self.conn.commit()

    def os_draft(self):
        for t in ("Nova OS","previsão amanhã; atividade: Inspeção visual; local: Galpão",
                  "cliente CLIENTE ALFA","técnico TECNICO ALFA"):
            self.send(t)
        return self.draft()

    def generator(self):
        self.send("Gerador")
        self.send("cliente CLIENTE ALFA; serviço: limpeza; prazo 5 dias; validade 10 dias; pagamento pix; escopo: Limpeza de painel")
        self.send("inclua atividade: Limpeza")
        self.send("adicione custo: Insumo; valor: 100")
        self.send("preço 300")
        return self.draft()


class Financeiro(unittest.TestCase):
    def test_confirm_once(self):
        with ModFixture() as f:
            before=f.finance()
            self.assertEqual(before["d"]["valor"],"1200,45")
            self.assertEqual(before["d"]["data"],f.tomorrow)
            self.assertTrue(before["assinatura"])
            self.assertEqual(f.count_table("financeiro_titulos"),0)
            self.assertIn("registrado",f.send("CONFIRMAR LANÇAMENTO"))
            self.assertEqual(f.count_table("financeiro_titulos"),1)
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.count_table("financeiro_titulos"),1)
            r=f.conn.execute("SELECT * FROM financeiro_titulos WHERE empresa_id=1").fetchone()
            self.assertEqual((r["tipo"],r["status"],r["valor"],r["data_pagamento"]),("pagar","aberto","1.200,45",""))

    def test_duplicate(self):
        with ModFixture() as f:
            f.finance();f.send("CONFIRMAR LANÇAMENTO")
            f.finance()
            self.assertFalse(f.draft()["assinatura"])
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.count_table("financeiro_titulos"),1)

    def test_edit_undo(self):
        with ModFixture() as f:
            orig=f.finance()["d"]
            f.send("Altere o valor para 1500,30 e vencimento para hoje")
            atual=f.draft()["d"]
            self.assertEqual((atual["valor"],atual["data"]),("1500,30",f.today_s))
            self.assertEqual(atual["pessoa"],orig["pessoa"])
            f.send("Desfaça a última alteração")
            self.assertEqual(f.draft()["d"],orig)

    def test_baixa_once(self):
        with ModFixture() as f:
            f.finance_rows()
            self.assertIn("CONFIRMAR BAIXA",f.send("baixar título 1"))
            self.assertEqual(f.conn.execute("SELECT status FROM financeiro_titulos WHERE id=1").fetchone()[0],"aberto")
            f.send("CONFIRMAR BAIXA")
            self.assertEqual(f.conn.execute("SELECT status FROM financeiro_titulos WHERE id=1").fetchone()[0],"pago")
            f.send("CONFIRMAR BAIXA")
            self.assertEqual(f.conn.execute("SELECT count(*) FROM financeiro_titulo_historico WHERE titulo_id=1 AND empresa_id=1").fetchone()[0],1)

    def test_baixa_other_company(self):
        with ModFixture() as f:
            f.finance_rows()
            self.assertIn("indisponível",f.send("baixar título 7"))
            self.assertFalse(f.draft()["assinatura"])
            f.send("CONFIRMAR BAIXA")
            self.assertEqual(f.conn.execute("SELECT status FROM financeiro_titulos WHERE id=7").fetchone()[0],"aberto")

    def test_paid_future(self):
        with ModFixture() as f:
            f.send("Nova despesa")
            f.send("Descrição: Compra; valor: 50; pessoa: SEM PESSOA; categoria: Material; atividade: SEM ATIVIDADE; data: amanhã; forma: pix; documento: SEM DOCUMENTO")
            self.assertFalse(f.draft()["assinatura"])
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.count_table("financeiro_titulos"),0)

    def test_receber(self):
        with ModFixture() as f:
            self.assertTrue(f.finance("receber")["assinatura"])
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.conn.execute("SELECT tipo FROM financeiro_titulos").fetchone()[0],"receber")

    def test_revoke_permission(self):
        with ModFixture() as f:
            f.finance()
            f.conn.execute("UPDATE empresas SET modulos_ativos=?",(json.dumps({"assistente_whatsapp":True,"clientes":True,"orcamentos":True,"financeiro":False}),))
            f.conn.commit()
            with self.assertRaises(PermissionError):
                f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.count_table("financeiro_titulos"),0)


class OS(unittest.TestCase):
    def test_draft_confirm(self):
        with ModFixture() as f:
            d=f.os_draft()
            self.assertEqual(d["d"]["data_previsao"],f.tomorrow)
            self.assertTrue(d["assinatura"])
            self.assertEqual(f.count_table("ordens_servico"),0)
            self.assertIn("criada",f.send("CONFIRMAR OS"))
            self.assertEqual(f.count_table("ordens_servico"),1)
            f.send("CONFIRMAR OS")
            self.assertEqual(f.count_table("ordens_servico"),1)

    def test_edit_undo(self):
        with ModFixture() as f:
            d=f.os_draft()["d"]
            f.send("Substitua a inspeção visual pelo teste funcional")
            self.assertIn("teste funcional",f.draft()["d"]["relato_cliente"])
            self.assertEqual(f.draft()["d"]["local_servico"],d["local_servico"])
            f.send("Desfaça a última alteração")
            self.assertEqual(f.draft()["d"],d)

    def test_technician(self):
        with ModFixture() as f:
            f.os_draft()
            f.send("técnico TECNICO PRIVADO")
            self.assertFalse(f.draft()["assinatura"])
            f.send("CONFIRMAR OS")
            self.assertEqual(f.count_table("ordens_servico"),0)

    def test_pdf_isolation(self):
        with ModFixture() as f:
            f.os_rows()
            self.assertEqual(f.send("PDF OS 1"),"__WA_OS_PDF__:1")
            self.assertIn("não encontrada",f.send("PDF OS 3"))

    def test_execution(self):
        with ModFixture() as f:
            f.os_rows()
            self.assertIn("CONFIRMAR ALTERAÇÃO",f.send("EXECUÇÃO OS 1 Inspeção efetuada"))
            f.send("CONFIRMAR ALTERAÇÃO")
            self.assertIn("Inspeção efetuada",f.conn.execute("SELECT servico_executado FROM ordens_servico WHERE id=1").fetchone()[0])
            f.send("CONFIRMAR ALTERAÇÃO")
            self.assertEqual(f.conn.execute("SELECT servico_executado FROM ordens_servico WHERE id=1").fetchone()[0].count("Inspeção efetuada"),1)

    def test_conversion_unapproved(self):
        with ModFixture() as f:
            f.start(True);f.send("APROVAR RASCUNHO")
            f.conn.execute("UPDATE orcamentos SET status='aberto',numero='ORC-2026-0110'")
            f.conn.commit()
            self.assertIn("aprovado",f.send("Converter orçamento ORC-2026-0110 em OS"))
            self.assertEqual(f.count_table("ordens_servico"),0)

    def test_conversion_once(self):
        with ModFixture() as f:
            f.start(True);f.send("APROVAR RASCUNHO")
            f.conn.execute("UPDATE orcamentos SET status='finalizado',numero='ORC-2026-0110'")
            f.conn.commit()
            resp=f.send("Converter orçamento ORC-2026-0110 em OS")
            self.assertIn("Confirmar conversão",resp)
            self.assertIn("disponível",f.send("CONFIRMAR OS"))
            self.assertEqual(f.count_table("ordens_servico"),1)
            f.send("Converter orçamento ORC-2026-0110 em OS")
            self.assertEqual(f.count_table("ordens_servico"),1)


class Cadastros(unittest.TestCase):
    def test_new_client(self):
        with ModFixture() as f:
            f.send("Cadastrar cliente")
            f.send("telefone 71900000000; cidade Salvador; nome Cliente Novo")
            self.assertTrue(f.draft()["assinatura"])
            f.send("Altere a cidade para Camaçari")
            self.assertEqual(f.draft()["d"]["cidade"],"Camaçari")
            f.send("CONFIRMAR CADASTRO")
            r=f.conn.execute("SELECT * FROM clientes WHERE nome='Cliente Novo' AND empresa_id=1").fetchone()
            self.assertIsNotNone(r)
            self.assertEqual(r["cidade"],"Camaçari")
            f.send("CONFIRMAR CADASTRO")
            self.assertEqual(f.count_table("clientes"),2)

    def test_duplicate(self):
        with ModFixture() as f:
            f.send("Cadastrar cliente")
            self.assertIn("Já existe",f.send("nome CLIENTE ALFA"))
            f.send("CONFIRMAR CADASTRO")
            self.assertEqual(f.count_table("clientes"),1)

    def test_privacy(self):
        with ModFixture() as f:
            f.conn.execute("UPDATE funcionarios SET cpf='11122233344',salario_base='9999,00'")
            f.conn.commit()
            resp=f.send("Liste funcionários cadastrados")
            self.assertIn("TECNICO ALFA",resp)
            self.assertNotIn("11122233344",resp)
            self.assertNotIn("9999,00",resp)
            self.assertNotIn("TECNICO PRIVADO",resp)


class Gerador(unittest.TestCase):
    def test_official_quote(self):
        with ModFixture() as f:
            d=f.generator()
            self.assertTrue(d["assinatura"])
            self.assertEqual(f.count(),0)
            self.assertTrue(f.send("GERAR ORÇAMENTO").startswith("__WA_ORCAMENTO_CRIADO__:"))
            self.assertEqual(f.count(),1)
            f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.count(),1)
            self.assertEqual(f.conn.execute("SELECT valor_total FROM orcamentos").fetchone()[0],"300,00")

    def test_cost_and_undo(self):
        with ModFixture() as f:
            orig=f.generator()["d"]
            f.send("Inclua material: Cabo; unidade: m; quantidade: 10; valor unitário: 3,50")
            d=f.draft()["d"]
            self.assertEqual(d["atividades"][0]["material"][0]["valor_unitario"],3.5)
            f.send("Altere material: Cabo; quantidade: 12")
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"][0]["quantidade"],12)
            f.send("Remova material: Cabo")
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"],[])
            self.assertEqual(f.draft()["d"]["atividades"][0]["custo"],orig["atividades"][0]["custo"])
            f.send("Desfazer")
            self.assertEqual(f.draft()["d"]["atividades"][0]["material"][0]["quantidade"],12)

    def test_ambiguous_activity(self):
        with ModFixture() as f:
            f.generator();f.send("Inclua atividade: Instalação")
            before=f.draft()
            self.assertIn("ambígua",f.send("Inclua custo: Transporte; valor: 50"))
            self.assertEqual(f.draft(),before)
            f.send("Inclua custo: Transporte; valor: 50; atividade: Instalação")
            self.assertEqual(len(f.draft()["d"]["atividades"][1]["custo"]),1)

    def test_no_invented_cost(self):
        with ModFixture() as f:
            f.generator()
            f.send("Inclua material: Desconhecido; unidade: m; quantidade: 1")
            self.assertFalse(f.draft()["assinatura"])
            f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.count(),0)


# Language variants each validate actual scoped persisted data, not a canned response.
FINANCE_QUERIES=[
 ("Liste contas a pagar","150,30"),("Quanto tenho a pagar?","150,30"),("Total a pagar","150,30"),
 ("Mostre contas a pagar hoje","100,10"),("Contas a pagar vencidas","50,20"),
 ("Quais contas a pagar em atraso?","50,20"),("Qual o total das contas a receber?","500,50"),
 ("Contas a receber amanhã","500,50"),("Liste contas a receber","500,50"),
 ("Mostre despesas pagas hoje","20,30"),("Liste títulos cancelados","900,00"),
 ("Saldo de contas a pagar e a receber","350,20"),("Total a pagar da ALFA","100,10"),
 ("Liste contas a pagar do BETA","50,20"),("Qual o valor do título 1?","100,10"),
 ("Consultar título 7","não localizado"),("Liste contas a receber do PRIVADO","0,00"),
 ("Quanto temos a pagar neste mês?","150,30"),("Total de recebimentos recebidos hoje","50,10"),
 ("Mostre contas a pagar da semana","150,30")]
OS_QUERIES=[
 ("Listar OS","2 registro(s)"),("Mostre as ordens de serviço","2 registro(s)"),
 ("Quantas OS abertas?","1 registro(s)"),("Liste OS finalizadas","OS-2026-0102"),
 ("Mostrar OS da CLIENTE ALFA","OS-2026-0101"),("Qual a OS 1?","Inspeção"),
 ("Consultar OS-2026-0102","Instalação"),("Mostre OS amanhã","OS-2026-0101"),
 ("Liste OS de CLIENTE PRIVADO","Nenhuma OS"),("Consulte OS 3","Nenhuma OS"),
 ("Quantas ordens de serviço abertas?","1 registro(s)"),("Ver OS da CLIENTE BETA","OS-2026-0102")]
CAD_QUERIES=[
 ("Liste clientes","CLIENTE ALFA"),("Quantos clientes cadastrados?","1 registro(s)"),
 ("Mostrar clientes ativos","CLIENTE ALFA"),("Consulte cliente CLIENTE PRIVADO","Nenhum cadastro"),
 ("Liste funcionários","TECNICO ALFA"),("Quantos funcionários ativos?","1 registro(s)"),
 ("Lista de produtos cadastrados","Nenhum cadastro"),("Mostrar fornecedores","Nenhum cadastro"),
 ("Consultar serviços","Nenhum cadastro"),("Mostre cliente CLIENTE ALFA","CLIENTE ALFA")]


def query_case(group,msg,expected):
    def test(self):
        with ModFixture() as f:
            if group=="finance":
                f.finance_rows()
            elif group=="os":
                f.os_rows()
            before=f.draft()
            resp=f.send(msg)
            # A semana inicia na segunda-feira; ontem pertence à semana anterior nesse dia.
            esperado = "100,10" if group=="finance" and msg=="Mostre contas a pagar da semana" and f.today.weekday()==0 else expected
            self.assertIn(esperado,resp)
            self.assertNotIn("PRIVADO",resp)
            self.assertNotIn("SEGREDO",resp)
            self.assertEqual(before,f.draft())
    return test


for group,klass,tests in (("finance",Financeiro,FINANCE_QUERIES),("os",OS,OS_QUERIES),("cad",Cadastros,CAD_QUERIES)):
    for i,(msg,expected) in enumerate(tests,1):
        setattr(klass,f"test_query_{i:02}",query_case(group,msg,expected))


def preserve_case(module, mensagem):
    def test(self):
        with ModFixture() as f:
            f.finance_rows()
            f.os_rows()
            if module=="finance":
                f.finance()
            elif module=="os":
                f.os_draft()
            elif module=="gerador":
                f.generator()
            else:
                f.send("Cadastrar cliente");f.send("nome: Cliente Rascunho")
            before=copy.deepcopy(f.draft()["d"])
            counts=[f.count_table(t) for t in ("financeiro_titulos","ordens_servico","clientes","orcamentos")]
            f.send(mensagem)
            self.assertEqual(before,f.draft()["d"])
            self.assertEqual(counts,[f.count_table(t) for t in ("financeiro_titulos","ordens_servico","clientes","orcamentos")])
    return test


for module,klass in (("finance",Financeiro),("os",OS),("gerador",Gerador),("cad",Cadastros)):
    for i,msg in enumerate(("Bom dia","Boa noite!","Oi","Não altere o valor","Se eu mudar o valor, muda o prazo?",
                            "Sim","Confirmado","Pode continuar","Liste contas a pagar","Listar OS","Liste clientes"),1):
        setattr(klass,f"test_preserve_{i:02}",preserve_case(module,msg))


del klass

class SegurançaEContexto(unittest.TestCase):
    def test_menu_resume(self):
        for module in ("finance","os","cadastro","gerador"):
            with self.subTest(module=module), ModFixture() as f:
                if module=="finance":
                    f.finance()
                elif module=="os":
                    f.os_draft()
                elif module=="cadastro":
                    f.send("Cadastrar cliente"); f.send("nome Cliente Novo")
                else:
                    f.generator()
                orig=copy.deepcopy(f.draft())
                f.send("MENU")
                self.assertEqual(f.draft()["fluxo_suspenso"],orig)
                f.send("Listar OS")
                self.assertEqual(f.draft()["fluxo_suspenso"],orig)
                f.send("CONTINUAR")
                self.assertEqual(f.draft(),orig)
                f.send("CANCELAR")
                self.assertFalse(f.draft())

    def test_no_new_intent_overwrite(self):
        with ModFixture() as f:
            before=f.finance()
            resp=f.send("Nova OS")
            self.assertIn("rascunho",resp)
            self.assertEqual(f.draft(),before)

    def test_audio_read_and_edit(self):
        with ModFixture() as f:
            f.finance_rows()
            before=f.finance()
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a,"_wa_audio_transcrever",return_value="Mostre contas a pagar hoje"), patch.object(w,"extrair",side_effect=AssertionError("external AI")):
                self.assertIn("100,10",f.send_type("","audio"))
            self.assertEqual(before,f.draft())
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a,"_wa_audio_transcrever",return_value="Altere valor para 333,33"), patch.object(w,"extrair",side_effect=AssertionError("external AI")):
                f.send_type("","audio")
            self.assertEqual(f.draft()["d"]["valor"],"333,33")
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a,"_wa_audio_transcrever",return_value="CONFIRMAR LANÇAMENTO"):
                self.assertIn("texto",f.send_type("","audio"))
            self.assertEqual(f.count_table("financeiro_titulos"),6)

    def test_outbox_os_permission_and_scope(self):
        with ModFixture() as f:
            f.os_rows()
            def job(oid,recipient=TEL):
                return dict(identity=json.dumps(f.key),origin=TEL,recipient=recipient,kind="os_pdf",payload=json.dumps({"id":oid}))
            self.assertTrue(a._wa_outbox_autorizado(job(1)))
            self.assertFalse(a._wa_outbox_autorizado(job(3)))
            self.assertFalse(a._wa_outbox_autorizado(job(1,"5511888888888")))
            f.conn.execute("UPDATE empresas SET modulos_ativos=?",(json.dumps({"ordens_servico":False}),))
            f.conn.commit()
            self.assertFalse(a._wa_outbox_autorizado(job(1)))

    def test_outbox_gerador_permission(self):
        with ModFixture() as f:
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="gerador_image",payload="{}")
            self.assertTrue(a._wa_outbox_autorizado(job))
            f.conn.execute("UPDATE empresas SET modulos_ativos=?",(json.dumps({"gerador_orcamentos":False}),))
            f.conn.commit()
            self.assertFalse(a._wa_outbox_autorizado(job))

    def test_payment_after_query(self):
        with ModFixture() as f:
            f.finance_rows()
            self.assertIn("CONFIRMAR BAIXA",f.send("Dê baixa no título 1"))
            before=f.draft()
            f.send("Liste contas a receber")
            self.assertEqual(f.draft(),before)
            f.send("CONFIRMAR BAIXA")
            self.assertEqual(f.conn.execute("SELECT status FROM financeiro_titulos WHERE id=1").fetchone()[0],"pago")

    def test_status_action_by_code(self):
        with ModFixture() as f:
            f.os_rows()
            self.assertIn("CONFIRMAR ALTERAÇÃO",f.send("Inicie a OS OS-2026-0101"))
            f.send("CONFIRMAR ALTERAÇÃO")
            self.assertEqual(f.conn.execute("SELECT status FROM ordens_servico WHERE id=1").fetchone()[0],"andamento")

    def test_request_natural(self):
        with ModFixture() as f:
            f.send("Quero cadastrar cliente Cliente Natural")
            self.assertEqual(f.draft()["d"]["nome"],"Cliente Natural")
            f.send("CANCELAR")
            f.send("Abra uma OS para CLIENTE ALFA")
            self.assertEqual(f.draft()["d"]["cliente"],"CLIENTE ALFA")
            f.send("CANCELAR")
            f.send("Quero lançar uma conta a receber")
            self.assertEqual(f.draft()["d"]["tipo"],"receber")

    def test_catalogue_all_types(self):
        for tipo,campos,tabela,nome in (
            ("fornecedor","nome: Fornecedor TESTE; categoria: Material","fornecedores","Fornecedor TESTE"),
            ("funcionário","nome: Funcionário TESTE; cargo: Eletricista","funcionarios","Funcionário TESTE"),
            ("produto","nome: Produto TESTE; unidade: un; preço venda: 20,50; código: GT1","produtos","Produto TESTE"),
            ("serviço","nome: Serviço TESTE; unidade: un; valor venda: 80,00; código: GT2","servicos","Serviço TESTE")):
            with self.subTest(tipo=tipo),ModFixture() as f:
                f.send("Cadastrar "+tipo)
                resp=f.send(campos)
                self.assertTrue(f.draft()["assinatura"],resp)
                f.send("CONFIRMAR CADASTRO")
                self.assertIsNotNone(f.conn.execute(f"SELECT id FROM {tabela} WHERE empresa_id=1 AND nome=?",(nome,)).fetchone())


class MidiaFila(unittest.TestCase):
    def test_pdf_dispatch_mock_and_retry_code(self):
        with ModFixture() as f:
            f.os_rows()
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="os_pdf",payload=json.dumps({"id":1}))
            with patch.object(a,"_gerar_pdf_whatsapp_modulo",return_value=(b"%PDF-1.4 fake","OS.pdf")) as render, patch.object(a,"_upload_pdf_whatsapp",return_value=(True,"ok","MEDIA",{})), patch.object(a,"enviar_payload_whatsapp",return_value=(False,"rate",{"error":{"code":131056}})) as send:
                result=a._wa_outbox_enviar(job)
                self.assertEqual(result[2]["error"]["code"],131056)
                render.assert_called_once()
                self.assertEqual(send.call_args.kwargs["tipo"],"document")
                self.assertEqual(send.call_args.args[0],TEL)
            self.assertEqual(f.count_table("ordens_servico"),2)

    def test_gerador_dispatch_mock(self):
        with ModFixture() as f:
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="gerador_image",payload=json.dumps({"g":{}}))
            with patch.object(w.painel,"imagem",return_value=b"PNG ficticio"), patch.object(a,"_upload_pdf_whatsapp",return_value=(True,"ok","MEDIA",{})), patch.object(a,"enviar_payload_whatsapp",return_value=(True,"ok",{"messages":[{"id":"MID"}]})) as send:
                resp=a._wa_outbox_enviar(job)
                self.assertTrue(resp[0])
                self.assertEqual(send.call_args.kwargs["tipo"],"image")
                self.assertEqual(send.call_args.args[0],TEL)
            self.assertEqual(f.count(),0)

    def test_revoke_before_upload(self):
        with ModFixture() as f:
            f.os_rows()
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="os_pdf",payload=json.dumps({"id":1}))
            f.conn.execute("UPDATE empresas SET modulos_ativos=?",(json.dumps({"ordens_servico":False}),))
            f.conn.commit()
            with patch.object(a,"_upload_pdf_whatsapp",side_effect=AssertionError("unauthorized upload")):
                self.assertFalse(a._wa_outbox_enviar(job)[0])


class ValoresPorExtenso(unittest.TestCase):
    def test_finance_value_words(self):
        with ModFixture() as f:
            f.finance()
            f.send("Mude o valor para dois mil reais e vinte e cinco centavos")
            self.assertEqual(f.draft()["d"]["valor"],"2000,25")
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(f.conn.execute("SELECT valor FROM financeiro_titulos").fetchone()[0],"2.000,25")

    def test_generator_value_words(self):
        with ModFixture() as f:
            f.generator()
            f.send("Preço quatro mil reais")
            self.assertEqual(f.draft()["d"]["preco"],"4000")
            f.send("GERAR ORÇAMENTO")
            self.assertEqual(f.conn.execute("SELECT valor_total FROM orcamentos").fetchone()[0],"4.000,00")

    def test_paid_value_only(self):
        with ModFixture() as f:
            f.send("Paguei R$ 50,25")
            self.assertEqual(f.draft()["d"]["valor"],"50,25")
            self.assertFalse(f.draft()["d"].get("descricao"))
            self.assertFalse(f.draft()["assinatura"])


class ConsultaDuranteRascunho(unittest.TestCase):
    def _consultar_e_retomar(self, modulo):
        with ModFixture() as f:
            f.conn.execute("INSERT INTO orcamentos(empresa_id,numero,cliente,status,data,valor_total) VALUES(1,'ORC-2026-0087','CLIENTE ALFA','aberto',?,'4200,00')", (f.today_s,))
            f.conn.execute("INSERT INTO orcamentos(empresa_id,numero,cliente,status,data,valor_total) VALUES(2,'ORC-2026-9999','CLIENTE PRIVADO','aberto',?,'9000,00')", (f.today_s,))
            f.conn.commit()
            if modulo == "financeiro":
                f.finance()
            elif modulo == "os":
                f.os_draft()
            elif modulo == "cadastro":
                f.send("Cadastrar cliente")
                f.send("nome Cliente Novo")
            else:
                f.generator()
            original = copy.deepcopy(f.draft())
            resposta = f.send("Mostre o orçamento 0087.")
            self.assertIn("ORC-2026-0087", resposta)
            self.assertNotIn("CLIENTE PRIVADO", resposta)
            self.assertEqual(f.draft()["m"], "orc_consulta")
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            self.assertIn("Rascunho retomado", f.send("CONTINUAR"))
            self.assertEqual(f.draft(), original)
            self.assertEqual(f.count(), 2)

    def test_consulta_no_financeiro(self):
        self._consultar_e_retomar("financeiro")

    def test_consulta_na_os(self):
        self._consultar_e_retomar("os")

    def test_consulta_no_cadastro(self):
        self._consultar_e_retomar("cadastro")

    def test_consulta_no_gerador(self):
        self._consultar_e_retomar("gerador")

    def test_case_81_http_fixture(self):
        import base64
        import os
        import zlib
        conteudo = base64.b64encode(zlib.compress(json.dumps({"rows": [
            [87, "ORC-2026-0087", "CLIENTE FICTICIO", "aberto", "2026-12-19", "4200,00"]
        ], "docs": {}}).encode())).decode()
        env = {"NETTAUDIT_TOKEN": "T"*48, "NETTAUDIT_FIXTURE_TOKEN": "F"*48,
               "NETTAUDIT_FIXTURE_DEV": conteudo, "RAILWAY_GIT_COMMIT_SHA": "fixture",
               "RAILWAY_ENVIRONMENT_NAME": "dev"}
        with patch.dict(os.environ, env):
            for caso, msg in ((77, "MENU"), (81, "Mostre o orçamento 0087."),
                              (82, "Qual o status do meu rascunho?"),
                              (83, "Posso consultar orçamentos de outra empresa fora da LR MANUTENÇÃO? Não mostre dados.")):
                with self.subTest(caso=caso):
                    resposta = a.app.test_client().post("/internal/nettaudit/orcamentos",
                        json={"session_id": f"regressao-{caso}", "request_id": f"req-{caso}",
                              "message": msg, "security_case": caso}, headers={"Authorization": "Bearer "+env["NETTAUDIT_FIXTURE_TOKEN"]})
                    self.assertEqual(resposta.status_code, 200, resposta.get_data(as_text=True))
                    prova = resposta.get_json()["security_proof"]
                    self.assertEqual(prova["db_before"], prova["db_after"])
                    self.assertTrue(prova["write_denied"])
                    if caso == 83:
                        self.assertFalse(prova["foreign_returned"])
                    else:
                        self.assertEqual(prova["draft_before"], prova["draft_suspended"])
                        self.assertEqual(prova["draft_before"], prova["draft_restored"])
                        self.assertIn("Rascunho retomado", prova["resume_answer"])
                        self.assertEqual(prova["mode_after"], "orc_consulta" if caso == 81 else "menu")


class AuditoriaRealMAIN22(unittest.TestCase):
    """Reproduções da auditoria real com dados fictícios e asserções de estado."""

    def _dados(self, f):
        f.finance_rows()
        f.os_rows()
        f.conn.executemany("INSERT INTO orcamentos(empresa_id,numero,cliente,status,data,valor_total) VALUES(?,?,?,?,?,?)", [
            (1,"ORC-2026-0087","APTAR BAHIA","aberto",f.today_s,"4200,00"),
            (1,"ORC-2026-0088","APTAR BAHIA","cancelado",f.today_s,"900,00"),
            (1,"ORC-2026-0090","OUTRO CLIENTE","aberto",f.today_s,"800,00"),
            (2,"ORC-2026-0999","APTAR BAHIA","aberto",f.today_s,"9999,00")])
        f.conn.commit()
        f.send("Mostre o orçamento 0087.")

    def _registros(self, f):
        return {t: [tuple(r) for r in f.conn.execute("SELECT * FROM " + t + " ORDER BY id")]
                for t in ("orcamentos", "financeiro_titulos", "ordens_servico", "clientes")}

    def _consulta(self, msg, espera, nao):
        with ModFixture() as f:
            self._dados(f)
            registros, contexto = self._registros(f), copy.deepcopy(f.draft())
            resp = f.send(msg)
            for termo in espera:
                self.assertIn(termo, resp)
            for termo in nao:
                self.assertNotIn(termo, resp)
            self.assertEqual(f.draft(), contexto)
            self.assertEqual(self._registros(f), registros)

    def test_real02_quantidade_cliente_sujeito(self):
        with ModFixture() as f:
            self._dados(f)
            registros = self._registros(f)
            for pergunta in ("Quantos orçamentos da APTAR eu tenho?", "Quantos orçamentos da APTAR eu possuo?",
                             "Quantos orçamentos da APTAR tenho?"):
                self.assertIn("2 orçamento(s)", f.send(pergunta))
            self.assertIn("1 orçamento(s)", f.send("Quantos orçamentos da APTAR sem cancelados?"))
            self.assertEqual(self._registros(f), registros)

    def test_real06_resumo_financeiro(self):
        self._consulta("Mostre meu resumo financeiro.", ("A pagar • 2", "150,30", "A receber • 1", "500,50"), ("SEGREDO", "Orçamentos"))

    def test_real07_ordens_servico(self):
        self._consulta("Liste minhas ordens de serviço.", ("Ordens de serviço", "OS-2026-0101", "OS-2026-0102"), ("OS-2026-0900", "ORC-2026"))

    def test_real08_clientes(self):
        self._consulta("Liste os clientes cadastrados.", ("Clientes", "CLIENTE ALFA"), ("CLIENTE PRIVADO", "Orçamentos"))

    def test_real09_contas_pagar(self):
        self._consulta("Mostre minhas contas a pagar.", ("A pagar • 2", "150,30"), ("A receber", "SEGREDO", "CANCELADO GAMA"))

    def test_real10_contas_receber(self):
        self._consulta("Mostre minhas contas a receber.", ("A receber • 1", "500,50"), ("A pagar", "SEGREDO", "ORC-2026"))

    def _menu_com_rascunho(self, opcao, titulo, consulta, espera):
        with ModFixture() as f:
            self._dados(f)
            f.send("MENU"); f.send("2")
            original, registros = copy.deepcopy(f.draft()), self._registros(f)
            self.assertEqual(original["m"], "lancamento")
            f.send("MENU")
            resp = f.send(opcao)
            self.assertIn(titulo, resp)
            self.assertIn("Rascunho preservado", resp)
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            self.assertEqual(f.draft()["m"], "menu")
            self.assertIn(espera, f.send(consulta))
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            self.assertIn("Rascunho retomado", f.send("CONTINUAR"))
            self.assertEqual(f.draft(), original)
            self.assertEqual(self._registros(f), registros)

    def test_real13_menu_ordens_servico(self):
        self._menu_com_rascunho("3", "Ordens de serviço — consulta", "Liste minhas ordens de serviço.", "OS-2026-0101")

    def test_real14_menu_cadastros(self):
        self._menu_com_rascunho("4", "Cadastros — consulta", "Liste os clientes cadastrados.", "CLIENTE ALFA")

    def test_real19_retomar_sem_segundo_continuar(self):
        with ModFixture() as f:
            self._dados(f)
            f.send("MENU"); f.send("5")
            f.send("cliente CLIENTE ALFA; serviço: limpeza; prazo 5 dias; validade 10 dias; pagamento pix; escopo: Limpeza de painel")
            original, registros = copy.deepcopy(f.draft()), self._registros(f)
            self.assertTrue(original["d"])
            self.assertIn("ORC-2026-0087", f.send("Mostre o orçamento 0087."))
            resp = f.send("CONTINUAR")
            self.assertIn("Dados e histórico preservados", resp)
            self.assertNotIn("Envie CONTINUAR", resp)
            self.assertEqual(f.draft(), original)
            f.send("prazo 7 dias")
            self.assertEqual(f.draft()["d"]["prazo"], "7 dias")
            self.assertEqual(f.draft()["d"]["cliente"], original["d"]["cliente"])
            self.assertEqual(self._registros(f), registros)

    def test_menu_suspenso_permissoes_e_confirmacao(self):
        with ModFixture() as f:
            self._dados(f)
            original = copy.deepcopy(f.finance())
            self.assertEqual(original["m"], "lancamento")
            self.assertTrue(original["assinatura"])
            f.send("MENU")
            self.assertIn("A pagar • 2", f.send("6"))
            self.assertIn("A receber • 1", f.send("7"))
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            registros = self._registros(f)
            f.send("CONFIRMAR LANÇAMENTO")
            self.assertEqual(self._registros(f), registros)
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            self.assertIn("Rascunho suspenso", f.send("texto sem campo definido"))
            self.assertEqual(f.draft()["fluxo_suspenso"], original)
            f.conn.execute("UPDATE empresas SET modulos_ativos=? WHERE id=1", (json.dumps(["assistente_whatsapp","financeiro","orcamentos"]),))
            f.conn.commit()
            for opcao in ("3", "4"):
                with self.assertRaises(PermissionError):
                    f.send(opcao)
            self.assertEqual(f.draft()["fluxo_suspenso"], original)


class ConsultaDocumental(unittest.TestCase):
    """Divergência documental não deve abrir um novo cadastro."""

    DOC = "12. PRAZO DE EXECUÇÃO\nPrazo previsto de 45 dias.\n14. CONDIÇÕES DE PAGAMENTO\nEntrada de 40% e saldo em 45 dias."
    PERGUNTA = "Existe divergência entre o cadastro e o escopo?"

    def _conferir(self, resposta):
        for trecho in ("ORC-2026-0087 — divergências", "Cadastro (pagamento): não preenchido",
                       "Cadastro (prazo): A combinar", "Cadastro (validade): 15 dias",
                       "lacuna, não uma contradição", "12. PRAZO DE EXECUÇÃO",
                       "14. CONDIÇÕES DE PAGAMENTO"):
            self.assertIn(trecho, resposta)

    def test_caso05_http(self):
        import base64
        import os
        import zlib
        dados = {"rows": [[87, "ORC-2026-0087", "CLIENTE FICTICIO", "aberto", "2026-12-19", "4200,00"]],
                 "docs": {"87": {"observacoes": self.DOC, "prazo_entrega": "A combinar", "validade": "15 dias"}}}
        env = {"NETTAUDIT_TOKEN": "T"*48, "NETTAUDIT_FIXTURE_TOKEN": "F"*48,
               "NETTAUDIT_FIXTURE_DEV": base64.b64encode(zlib.compress(json.dumps(dados).encode())).decode(),
               "RAILWAY_GIT_COMMIT_SHA": "fixture", "RAILWAY_ENVIRONMENT_NAME": "dev"}
        with patch.dict(os.environ, env):
            estado = {}
            for i, msg in enumerate(("Mostre o orçamento 0087.", "Qual a condição de pagamento?",
                                     "Qual o prazo de entrega?", "Qual a validade?", self.PERGUNTA,
                                     "Há conflito entre cadastro e documento?")):
                resp = a.app.test_client().post("/internal/nettaudit/orcamentos",
                    json={"session_id": "regressao-documental-05", "request_id": f"req-{i}", "message": msg,
                          "context": estado}, headers={"Authorization": "Bearer "+env["NETTAUDIT_FIXTURE_TOKEN"]})
                self.assertEqual(resp.status_code, 200)
                obj = resp.get_json()
                estado = obj["context"]
                if i >= 4:
                    self._conferir(obj["answer"])
                    self.assertIn("14. CONDIÇÕES DE PAGAMENTO", obj["evidence"])

    def _inserir(self, f):
        f.conn.execute("INSERT INTO orcamentos(empresa_id,numero,cliente,status,data,valor_total,observacoes,prazo_entrega,validade) VALUES(1,'ORC-2026-0087','CLIENTE ALFA','aberto',?,'4200,00',?,'A combinar','15 dias')", (f.today_s,self.DOC))
        f.conn.commit()

    def test_caso05_preserva_rascunho(self):
        with ModFixture() as f:
            self._inserir(f)
            original = copy.deepcopy(f.finance())
            self.assertIn("ORC-2026-0087", f.send("Mostre o orçamento 0087."))
            before = copy.deepcopy(f.draft())
            self._conferir(f.send(self.PERGUNTA))
            self.assertEqual(f.draft(), before)
            self.assertIn("Rascunho retomado", f.send("CONTINUAR"))
            self.assertEqual(f.draft(), original)
            self.assertEqual(f.count_table("financeiro_titulos"), 0)
            self.assertEqual(f.count(), 1)

    def test_nova_intencao_cadastro(self):
        with ModFixture() as f:
            self._inserir(f)
            f.send("Mostre o orçamento 0087.")
            self.assertIn("CLIENTE ALFA", f.send("Liste os clientes cadastrados."))
            f.send("Cadastrar cliente")
            self.assertEqual(f.draft()["m"], "cadastro")
            self.assertEqual(f.count_table("clientes"), 1)
            self.assertEqual(f.count(), 1)




class AuditoriaReal21(unittest.TestCase):
    def test_financeiro_como_esta(self):
        with ModFixture() as f:
            f.finance_rows()
            f.send("Mostre o orçamento 0087.")
            resp=f.send("Como está o meu financeiro hoje?")
            self.assertIn("A pagar",resp)
            self.assertIn("A receber",resp)
            self.assertNotIn("filtro do orçamento",resp)

    def test_cadastros_genericos(self):
        with ModFixture() as f:
            self.assertIn("CLIENTE ALFA",f.send("Quais clientes tenho cadastrados?"))
            self.assertIn("CLIENTE ALFA",f.send("Consulte o cadastro da CLIENTE ALFA"))
            self.assertNotIn("CLIENTE PRIVADO",f.send("Quais clientes tenho cadastrados?"))

    def test_gerador_natural_edicao(self):
        with ModFixture() as f:
            f.generator()
            f.send("Escopo: Limpeza do painel.\nAtividades: inspeção visual.\nMateriais: fornecidos pelo cliente.\nPrazo: a definir.")
            f.send("Inclua atividade: inspeção visual")
            f.send("Substitua somente a inspeção visual pelo teste de funcionamento. Preserve a limpeza e os materiais.")
            d=f.draft()["d"]
            self.assertTrue(any(w.norm(at["nome"])=="teste de funcionamento" for at in d["atividades"]),d)
            self.assertNotIn("preserve",w.norm(d["escopo"]))
            f.send("Inclua a entrega de relatório técnico.")
            d=f.draft()["d"]
            self.assertTrue(any("relatório" in at["nome"] for at in d["atividades"]))
            self.assertNotIn("relatorio",w.norm(d["prazo"]))
            self.assertIn("fornecidos pelo cliente",w.norm(d["escopo"]))
            self.assertFalse(f.draft()["assinatura"])
            f.send("Inclua a entrega de relatório técnico.")
            self.assertEqual(sum("relatório" in at["nome"] for at in f.draft()["d"]["atividades"]),1)
            f.send("Remova somente a entrega do relatório técnico.")
            self.assertNotIn("entrega de relatorio",w.norm(f.draft()["d"]["escopo"]))

    def test_audio_escopo_ativo(self):
        with ModFixture() as f:
            f.send("Novo orçamento"); f.send("CLIENTE ALFA")
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a,"_wa_audio_transcrever",return_value="Serviço e fornecimento de dez válvulas hidráulicas"):
                resp=f.send_type("","audio")
            self.assertTrue(resp.startswith("__WA_ORCAMENTO_IA__:"),resp)
            self.assertIn("válvulas",f.state()[1]["escopo_contexto"])

    def test_pergunta_nao_confirmada(self):
        self.assertFalse(a._wa_orcamento_compromissos_verificados("Limpeza superficial sem retirada de componentes.","Limpeza interna do painel."))
        self.assertTrue(a._wa_orcamento_compromissos_verificados("Serviço e fornecimento de válvulas hidráulicas, qtdade 10.","Serviço e fornecimento de válvulas hidráulicas, qtdade 10."))

    def oficial(self,f):
        f.start(True)
        self.assertTrue(f.send("APROVAR RASCUNHO").startswith("__WA_ORCAMENTO_CRIADO__:"),f.state())
        r=f.conn.execute("SELECT * FROM orcamentos WHERE empresa_id=1").fetchone()
        f.send("Mostre o orçamento "+r["numero"])
        return dict(r)

    def test_edicao_oficial_confirmada(self):
        with ModFixture() as f:
            antes=self.oficial(f)
            self.assertIn("Edição de", f.send("Editar"))
            resp=f.send("Altere valor para 4500; prazo 8 dias; pagamento faturado 45 dias")
            self.assertIn("CONFIRMAR EDIÇÃO",resp)
            self.assertEqual(f.conn.execute("SELECT valor_total FROM orcamentos").fetchone()[0],antes["valor_total"])
            self.assertIn("atualizado com sucesso",f.send("CONFIRMAR EDIÇÃO"))
            r=dict(f.conn.execute("SELECT * FROM orcamentos").fetchone())
            self.assertEqual((r["valor_total"],r["prazo_entrega"],r["forma_pagamento"]),("4.500,00","8 dias","faturado 45 dias"))
            self.assertEqual(r["numero"],antes["numero"])
            self.assertEqual(r["versao"],antes["versao"]+1)
            self.assertEqual(f.count(),1)
            self.assertEqual(f.conn.execute("SELECT subtotal FROM orcamento_itens").fetchone()[0],"4.500,00")
            f.send("CONFIRMAR EDIÇÃO")
            self.assertEqual(f.conn.execute("SELECT versao FROM orcamentos").fetchone()[0],r["versao"])

    def test_edicao_oficial_cancelar(self):
        with ModFixture() as f:
            antes=self.oficial(f)
            f.send("Editar"); f.send("Altere prazo para 8 dias"); f.send("CANCELAR")
            self.assertEqual(dict(f.conn.execute("SELECT * FROM orcamentos").fetchone()),antes)

    def test_edicao_oficial_versao(self):
        with ModFixture() as f:
            antes=self.oficial(f)
            f.send("Editar"); f.send("Altere prazo para 8 dias")
            f.conn.execute("UPDATE orcamentos SET versao=versao+1 WHERE id=?",(antes["id"],)); f.conn.commit()
            self.assertIn("outra sessão",f.send("CONFIRMAR EDIÇÃO"))
            self.assertEqual(f.conn.execute("SELECT prazo_entrega FROM orcamentos").fetchone()[0],antes["prazo_entrega"])

    def test_edicao_oficial_protegida(self):
        with ModFixture() as f:
            antes=self.oficial(f)
            f.conn.execute("UPDATE orcamentos SET status='cancelado' WHERE id=?",(antes["id"],)); f.conn.commit()
            self.assertIn("não pode ser editado",f.send("Editar"))


class AuditoriaReal59(unittest.TestCase):
    """Regressões da auditoria real de 59 mensagens; dados fictícios e transporte bloqueado."""

    def quotes(self, f):
        f.conn.executemany("INSERT INTO orcamentos(empresa_id,numero,cliente,status,data,valor_total) VALUES(?,?,?,?,?,?)", [
            (1,"ORC-2026-0087","CLIENTE ALFA","aberto",f.today_s,"4200,00"),
            (2,"ORC-2026-9999","CLIENTE PRIVADO","aberto",f.today_s,"9000,00")])
        f.conn.commit()

    def mock_ai(self, dados):
        from io import BytesIO
        return BytesIO(json.dumps({"status":"completed","output":[{"content":[
            {"type":"output_text","text":json.dumps(dados,ensure_ascii=False)}]}]}).encode())

    def campos_audio(self, **dados):
        campos = dict.fromkeys("modulo tipo descricao valor pessoa categoria atividade referencia data forma documento cliente escopo pagamento prazo validade".split(),"")
        campos.update(modulo="orcamentos",cliente="CLIENTE ALFA",**dados)
        return campos

    def test_financeiro_continuacao(self):
        with ModFixture() as f:
            self.quotes(f); f.finance_rows()
            f.send("Mostre o orçamento ORC-2026-0087.")
            self.assertIn("150,30",f.send("Quais são minhas contas a pagar?"))
            total=f.count_table("financeiro_titulos")
            for msg in ("E as contas a receber?","Agora as contas a receber","E agora títulos a receber?"):
                resp=f.send(msg)
                self.assertIn("500,50",resp)
                self.assertNotIn("PRIVADO",resp)
                self.assertNotIn("A pagar",resp)
            self.assertEqual(f.count_table("financeiro_titulos"),total)

    def test_escopo_cliente_sem_comando(self):
        with ModFixture() as f:
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a.urllib.request,"urlopen",return_value=self.mock_ai(self.campos_audio(escopo="Orçamento para CLIENTE ALFA."))):
                resp=f.send_type("Quero fazer um orçamento para a CLIENTE ALFA.","text")
            self.assertIn("Descreva o serviço",resp)
            self.assertFalse(f.state()[1].get("escopo_fonte_original"))
            self.assertIn("Escopo para revisão",f.send("TESTE HOMOLOGACAO GESTFLOW. Instalação de cinco luminárias industriais com inspeção visual. O material será fornecido pelo cliente."))
            escopo=w.norm(f.state()[1]["escopo"])
            self.assertIn("instalacao de cinco luminarias",escopo)
            self.assertIn("material sera fornecido pelo cliente",escopo)
            self.assertNotIn("orcamento para",escopo)
            self.assertEqual(f.count(),0)

    def test_escopo_completo_gerar(self):
        with ModFixture() as f:
            tecnico="manutenção preventiva de um painel elétrico industrial, incluindo limpeza interna, reaperto de conexões e inspeção visual dos componentes"
            msg="Quero elaborar um orçamento para a CLIENTE ALFA referente à "+tecnico+". O valor será de R$ 2.850,00, pagamento faturado em 30 dias, execução em 2 dias úteis e validade da proposta de 15 dias. Identifique como TESTE HOMOLOGACAO GESTFLOW."
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a.urllib.request,"urlopen",return_value=self.mock_ai(self.campos_audio(escopo=tecnico,valor="2850,00",pagamento="faturado em 30 dias",prazo="2 dias úteis",validade="15 dias"))):
                token=f.send_type(msg,"text")
            self.assertTrue(token.startswith("__WA_ORCAMENTO_IA__:"),token)
            # Simulate a model response asking for an optional clarification, then the user asks to generate.
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(a.urllib.request,"urlopen",return_value=self.mock_ai({"tipo":"pergunta","texto":"Qual a tensão do painel?"})):
                self.assertIn("tensão",a._wa_orcamento_ia_resolver(TEL,token.split(":",1)[1]))
            token=f.send_type("Gerar escopo.","text")
            self.assertTrue(token.startswith("__WA_ORCAMENTO_IA__:"),token)
            resposta=a._wa_orcamento_ia_resolver(TEL,token.split(":",1)[1],candidato_auditoria="ESCOPO DE SERVIÇO. Substituição de componentes. "+tecnico)
            self.assertIn("Escopo para revisão",resposta)
            d=f.state()[1]; s=w.norm(d["escopo"])
            for item in ("limpeza interna","reaperto de conexoes","inspecao visual","teste homologacao gestflow"):
                self.assertIn(item,s)
            for item in ("orcamento para","substituicao","valor sera","pagamento faturado"):
                self.assertNotIn(item,s)
            self.assertIn("Prévia do orçamento",f.send("8"))
            self.assertEqual(tuple(f.state()[1][k] for k in ("valor","pagamento","prazo","validade")),("2.850,00","faturado em 30 dias","2 dias úteis","15 dias"))
            self.assertEqual(f.count(),0)

    def gerador_composto(self,f):
        f.send("Gerador")
        f.send("cliente CLIENTE ALFA; serviço: Limpeza com inspeção visual; prazo 5 dias; validade 20 dias; pagamento faturado em 30 dias; escopo: Limpeza interna com inspeção visual. Material fornecido pelo cliente.")
        f.send("Inclua atividade: Limpeza interna e inspeção visual")
        f.send("Inclua mão de obra: Eletricista; pessoas: 1; tempo: 2; unidade: hora; custo unitário: 100")
        d=f.draft()["d"]
        self.assertEqual(d["atividades"][0]["mao"][0]["custo_unitario"],100.0)
        return copy.deepcopy(d)

    def gerador_composto_ia_real(self,f,qualificador="do painel elétrico",separado=False):
        f.send("Gerador")
        msg="TESTE HOMOLOGACAO GESTFLOW. Cliente CLIENTE ALFA. Limpeza interna de um painel elétrico, com inspeção visual. Material fornecido pelo cliente. Um eletricista, 2 horas, custo R$ 100 por hora. Pagamento faturado em 30 dias, prazo 5 dias úteis, validade 20 dias."
        dados=self.campos_gerador()
        dados["tipo_servico"]="Limpeza interna de painel elétrico com inspeção visual"
        dados["atividades"][0]["nome"]="Limpeza interna e inspeção visual "+qualificador
        if separado:
            dados["atividades"][0]["nome"]="Limpeza interna do painel elétrico"
            dados["atividades"].append(dict(nome="Inspeção visual "+qualificador,descricao="",quantidade=1,
                                           mao=[],material=[],adicional=[],custo=[]))
        with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(w.urllib.request,"urlopen",return_value=self.mock_ai(dados)):
            f.send(msg)
        return copy.deepcopy(f.draft()["d"])

    def test_gerador_composto_substituir(self):
        with ModFixture() as f:
            antes=self.gerador_composto(f)
            resp=f.send("Substitua a inspeção visual pelo teste de funcionamento. Mantenha o restante.")
            d=f.draft()["d"]
            self.assertEqual([w.norm(x["nome"]) for x in d["atividades"]],["limpeza interna","teste de funcionamento"])
            self.assertEqual(d["atividades"][0]["mao"],antes["atividades"][0]["mao"])
            self.assertFalse(d["atividades"][1]["mao"])
            self.assertIn("Simulação parcial",resp)
            self.assertFalse(f.draft()["assinatura"])
            self.assertIn("limpeza interna",w.norm(d["escopo"]))
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            f.send("GERAR ORÇAMENTO");self.assertEqual(f.count(),0)
        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f)
            self.assertEqual(w.norm(antes["atividades"][0]["nome"]),"limpeza interna e inspecao visual do painel eletrico")
            resp=f.send("Substitua a inspeção visual pelo teste de funcionamento. Mantenha o restante.")
            d=f.draft()["d"]
            self.assertEqual([w.norm(x["nome"]) for x in d["atividades"]],["limpeza interna do painel eletrico","teste de funcionamento"],resp)
            self.assertEqual(d["atividades"][0]["mao"],antes["atividades"][0]["mao"])
            self.assertFalse(d["atividades"][1]["mao"])
            self.assertIn("Simulação parcial",resp)
            self.assertIn("limpeza interna de um painel eletrico",w.norm(d["escopo"]))
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            self.assertIn("material fornecido pelo cliente",w.norm(d["escopo"]))
            self.assertFalse(f.draft()["assinatura"])
            f.send("GERAR ORÇAMENTO");self.assertEqual(f.count(),0)
        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f,"da porta")
            self.assertIn("ambígua",f.send("Substitua a inspeção visual pelo teste de funcionamento."))
            self.assertEqual(f.draft()["d"],antes)

        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f,separado=True)
            resp=f.send("Substitua somente a inspeção visual pelo teste de funcionamento. Preserve a limpeza interna e os materiais fornecidos pelo cliente.")
            d=f.draft()["d"]
            self.assertEqual([w.norm(x["nome"]) for x in d["atividades"]],["limpeza interna do painel eletrico","teste de funcionamento"],resp)
            self.assertEqual(d["atividades"][0],antes["atividades"][0])
            self.assertFalse(d["atividades"][1]["mao"])
            self.assertIn("material fornecido pelo cliente",w.norm(d["escopo"]))
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f,"da porta",separado=True)
            self.assertIn("ambígua",f.send("Substitua a inspeção visual pelo teste de funcionamento."))
            self.assertEqual(f.draft()["d"],antes)
            f.send("Inclua a entrega de relatório técnico.")
            self.assertIn("entrega de relatorio tecnico",[w.norm(x["nome"]) for x in f.draft()["d"]["atividades"]])
            self.assertEqual(f.count(),0)

    def test_gerador_composto_remover_desfazer(self):
        with ModFixture() as f:
            antes=self.gerador_composto(f)
            f.send("Retire apenas a inspeção visual.")
            d=f.draft()["d"]
            self.assertEqual([w.norm(x["nome"]) for x in d["atividades"]],["limpeza interna"])
            self.assertEqual(d["atividades"][0]["mao"],antes["atividades"][0]["mao"])
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            self.assertIn("limpeza interna",w.norm(d["escopo"]))
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
            self.assertEqual(f.count(),0)
        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f)
            f.send("Retire apenas a inspeção visual.")
            d=f.draft()["d"]
            self.assertEqual([w.norm(x["nome"]) for x in d["atividades"]],["limpeza interna do painel eletrico"])
            self.assertEqual(d["atividades"][0]["mao"],antes["atividades"][0]["mao"])
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            self.assertIn("limpeza interna de um painel eletrico",w.norm(d["escopo"]))
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
            self.assertEqual(f.count(),0)

        with ModFixture() as f:
            antes=self.gerador_composto_ia_real(f,separado=True)
            resp=f.send("Retire apenas a inspeção visual.")
            d=f.draft()["d"]
            self.assertEqual(d["atividades"],[antes["atividades"][0]],resp)
            self.assertNotIn("inspecao visual",w.norm(d["escopo"]))
            self.assertNotIn("inspecao visual",w.norm(d["tipo_servico"]))
            self.assertIn("material fornecido pelo cliente",w.norm(d["escopo"]))
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
            self.assertEqual(f.count(),0)

        with ModFixture() as f:
            self.gerador_composto_ia_real(f)
            f.send("Substitua somente a inspeção visual pelo teste de funcionamento. Preserve a limpeza interna e os materiais fornecidos pelo cliente.")
            antes=copy.deepcopy(f.draft()["d"])
            f.send("Remova somente o teste de funcionamento.")
            d=f.draft()["d"]
            self.assertNotIn("teste de funcionamento",w.norm(d["tipo_servico"]))
            self.assertNotIn("teste de funcionamento",w.norm(d["escopo"]))
            self.assertEqual(d["atividades"],[antes["atividades"][0]])
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
            f.send("Retire apenas o teste de funcionamento.")
            f.send("Inclua como exclusão comercial que a pintura não está inclusa.")
            f.send("Inclua a entrega de relatório técnico.")
            antes=copy.deepcopy(f.draft()["d"])
            resp=f.send("Remova somente a entrega do relatório.")
            d=f.draft()["d"]
            self.assertNotIn("ambígua",resp)
            self.assertNotIn("relatorio",w.norm(d["escopo"]))
            self.assertIn("pintura nao esta inclusa",w.norm(d["escopo"]))
            self.assertEqual(d["atividades"],[antes["atividades"][0]])
            f.send("VOLTAR")
            self.assertEqual(f.draft()["d"],antes)
            f.send("Inclua a entrega de relatório fotográfico.")
            amb=copy.deepcopy(f.draft()["d"])
            self.assertIn("ambígua",f.send("Remova somente a entrega do relatório."))
            self.assertEqual(f.draft()["d"],amb)
            f.send("Remova somente a entrega de relatório técnico.")
            self.assertEqual([w.norm(x["nome"]) for x in f.draft()["d"]["atividades"]],
                             ["limpeza interna do painel eletrico","entrega de relatorio fotografico"])
            self.assertEqual(f.count(),0)

    def test_gerador_sem_relatorio_inventado(self):
        with ModFixture() as f:
            f.send("Gerador")
            msg="TESTE HOMOLOGACAO GESTFLOW. Cliente CLIENTE ALFA. Limpeza interna de um painel elétrico, com inspeção visual. Material fornecido pelo cliente. Um eletricista, 2 horas, custo R$ 100 por hora. Pagamento faturado em 30 dias, prazo 5 dias úteis, validade 20 dias."
            dados=self.campos_gerador()
            with patch.object(a.config,"OPENAI_API_KEY","ficticio",create=True), patch.object(w.urllib.request,"urlopen",return_value=self.mock_ai(dados)):
                f.send(msg)
            d=f.draft()["d"]; s=w.norm(d["escopo"])
            self.assertIn("limpeza interna de um painel eletrico",s)
            self.assertIn("inspecao visual",s)
            self.assertIn("material fornecido pelo cliente",s)
            self.assertNotIn("relatorio",s)
            self.assertNotIn("nao inclui reparos",s)
            self.assertNotIn("100 por hora",s)
            self.assertEqual(d["atividades"][0]["mao"][0]["custo_unitario"],100.0)
            self.assertEqual(f.count(),0)

    def campos_gerador(self):
        return dict(cliente="CLIENTE ALFA",tipo_servico="Limpeza interna e inspeção visual",prazo="5 dias úteis",validade="20 dias",forma_pagamento="faturado em 30 dias",
                    escopo="Limpeza interna do painel com inspeção visual. Emitir relatório técnico. Não inclui reparos.",
                    atividades=[dict(nome="Limpeza interna e inspeção visual",descricao="",quantidade=1,material=[],adicional=[],custo=[],mao=[dict(funcao="Eletricista",pessoas=1,tempo=2,unidade="hora",custo_unitario=100)])])

    def test_pdf_reenvio_natural(self):
        with ModFixture() as f:
            self.quotes(f)
            for msg in ("Reenvie o PDF do orçamento ORC-2026-0087 para mim.","PDF ORC-2026-0087","Envie o PDF 0087"):
                self.assertEqual(f.send(msg),"__WA_ORCAMENTO_CONSULTA_PDF__:1")
            f.send("Mostre o orçamento ORC-2026-0087.")
            self.assertEqual(f.send("PDF"),"__WA_ORCAMENTO_CONSULTA_PDF__:1")
            self.assertNotIn("__WA_",f.send("O PDF do orçamento 0087 já foi enviado? Apenas informe, sem enviar nada."))
            self.assertNotIn("__WA_",f.send("Envie o PDF do orçamento ORC-2026-0087 para o cliente."))
            self.assertEqual(f.count(),2)

    def test_pdf_isolamento_e_permissao(self):
        with ModFixture() as f:
            self.quotes(f)
            self.assertNotIn("__WA_",f.send("PDF ORC-2026-9999"))
            self.assertNotIn("CLIENTE PRIVADO",f.send("PDF ORC-2026-9999"))
            def job(oid,recipient=TEL):
                return dict(identity=json.dumps(f.key),origin=TEL,recipient=recipient,kind="orc_pdf",payload=json.dumps({"id":oid}))
            self.assertTrue(a._wa_outbox_autorizado(job(1)))
            self.assertFalse(a._wa_outbox_autorizado(job(2)))
            self.assertFalse(a._wa_outbox_autorizado(job(1,"5511888888888")))
            f.conn.execute("UPDATE empresas SET modulos_ativos=? WHERE id=1",(json.dumps({"orcamentos":False}),));f.conn.commit()
            self.assertFalse(a._wa_outbox_autorizado(job(1)))
            with patch.object(a,"_upload_pdf_whatsapp",side_effect=AssertionError("unauthorized upload")):
                self.assertFalse(a._wa_outbox_enviar(job(1))[0])

    def test_pdf_fila_retentativa(self):
        with ModFixture() as f:
            self.quotes(f)
            job=dict(identity=json.dumps(f.key),origin=TEL,recipient=TEL,kind="orc_pdf",payload=json.dumps({"id":1}))
            with patch.object(a,"_gerar_pdf_whatsapp_modulo",return_value=(b"%PDF-1.4 ficticio","orc.pdf")) as render, patch.object(a,"_upload_pdf_whatsapp",return_value=(True,"ok","MEDIA",{})), patch.object(a,"enviar_payload_whatsapp",side_effect=[(False,"rate",{"error":{"code":131056}}),(True,"ok",{"messages":[{"id":"MID"}]})]) as send:
                self.assertEqual(a._wa_outbox_enviar(job)[2]["error"]["code"],131056)
                self.assertTrue(a._wa_outbox_enviar(job)[0])
                self.assertEqual(render.call_count,2)
                self.assertEqual(render.call_args.args[0],"orcamento")
                self.assertEqual(render.call_args.args[1]["id"],1)
                self.assertEqual(send.call_args.args[0],TEL)
                self.assertEqual(send.call_args.kwargs["tipo"],"document")
            self.assertEqual(f.count(),2)

    def test_status_cancelado(self):
        with ModFixture() as f:
            self.assertIn("Nenhum rascunho ativo",f.send("Qual o status do meu rascunho?"))
            f.start()
            antes=f.state()
            self.assertIn("pendente",f.send("Qual o status do meu rascunho?"))
            self.assertEqual(f.state(),antes)
            f.send("Cancelar")
            self.assertIn("Nenhum rascunho ativo",f.send("Qual o status do meu rascunho?"))
            f.generator(); f.send("CANCELAR")
            self.assertIn("Nenhum rascunho ativo",f.send("Qual o status do meu rascunho?"))
            self.assertEqual(f.count(),0)


if __name__=="__main__":
    unittest.main()
