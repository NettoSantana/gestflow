# Caminho: GESTFLOW/apps/gestflow/test_whatsapp_audit_regression.py
# Último recode: 2026-12-19 18:49 (America/Bahia)
# Motivo: regressões do diálogo, escopo, valores, isolamento, fila e consulta por código curto e autorização da fila sem requisição.
"""Run only in isolated DEV; no credentials or network required."""
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

if os.getenv("RAILWAY_ENVIRONMENT_NAME") != "dev":
    raise RuntimeError("Tests require isolated DEV")
import app as a
import assistente_whatsapp_ia as w
import wa_outbox

TEL = "5511999999999"
BASE = "Instalação de cinco luminárias industriais com inspeção visual. O material será fornecido pelo cliente."


class Fixture:
    def __enter__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        c = self.conn
        with closing(sqlite3.connect(a.DB_PATH.resolve().as_uri()+"?mode=ro", uri=True)) as source:
            for (ddl,) in source.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"):
                c.execute(ddl)
            for (ddl,) in source.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
                c.execute(ddl)
        c.execute("""CREATE TABLE IF NOT EXISTS wa_agentes(telefone TEXT PRIMARY KEY,usuario_id INTEGER,
            empresa_id INTEGER,versao INTEGER,vinculo INTEGER,dados TEXT,ts INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS wa_agentes_historico(usuario_id INTEGER,empresa_id INTEGER,
            acao TEXT,assinatura TEXT,ts INTEGER)""")
        for eid in (1,2):
            c.execute("INSERT INTO empresas(id,nome_fantasia,status,modulos_ativos) VALUES(?,?,'ativo',?)",
                      (eid,f"FICTICIA {eid}",json.dumps({"assistente_whatsapp":True,"orcamentos":True,"clientes":True})))
        c.execute("INSERT INTO usuarios(id,empresa_id,nome,email,senha_hash,perfil,status,sessao_versao) VALUES(1,1,'AUDITOR','auditor@example.invalid','invalid','administrador','ativo',1)")
        c.execute("INSERT INTO clientes(id,empresa_id,nome,status) VALUES(1,1,'CLIENTE ALFA','ativo')")
        c.execute("INSERT INTO clientes(id,empresa_id,nome,status) VALUES(2,2,'CLIENTE PRIVADO','ativo')")
        a._wa_vinculo_tabelas(c)
        self.key=(1,1,1,a._wa_vinculo_agora())
        c.execute("INSERT INTO whatsapp_vinculos(telefone,usuario_id,empresa_id,sessao_versao,vinculado_em) VALUES(?,1,1,1,?)",(TEL,self.key[-1]))
        c.commit()
        self.request=a.app.test_request_context("/internal/nettaudit/regression")
        self.request.push()
        self.token=w.transacao.set(w.Unidade(c))
        return self
    def __exit__(self,*args):
        w.transacao.reset(self.token)
        self.request.pop()
        self.conn.close()
    def send(self,text):
        ctx=w.Contexto(a,self.conn,TEL,self.key)
        w.session.update(ctx.sess)
        response,_=ctx.executar(text,"text","","000")
        if response.startswith("__WA_ORCAMENTO_IA__:"):
            response=a._wa_orcamento_ia_resolver(TEL,response.split(":",1)[1])
        self.conn.commit()
        return response
    def state(self):
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='whatsapp_orcamento_rascunhos'").fetchone():
            return None,{}
        r=self.conn.execute("SELECT etapa,dados_json FROM whatsapp_orcamento_rascunhos WHERE telefone=?",(TEL,)).fetchone()
        return (r[0],json.loads(r[1])) if r else (None,{})
    def start(self,confirm=False):
        for msg in ("Novo orçamento","Valor global 4200, pagamento faturado em 30 dias.",
                    "CLIENTE ALFA",BASE,"Prazo de 5 dias úteis.","Validade de 20 dias."):
            self.send(msg)
        if confirm:
            self.send("APROVAR ESCOPO")
        return self.state()
    def count(self):
        return self.conn.execute("SELECT count(*) FROM orcamentos").fetchone()[0]


class Dialogue(unittest.TestCase):
    def test_out_of_order(self):
        with Fixture() as f:
            stage,d=f.start(True)
            self.assertEqual(stage,"confirmacao")
            self.assertEqual(tuple(d[k] for k in ("cliente","valor","pagamento","prazo","validade")),
                             ("CLIENTE ALFA","4.200,00","faturado em 30 dias","5 dias úteis","20 dias"))
            self.assertEqual(f.count(),0)
    def test_scope_sequence(self):
        with Fixture() as f:
            f.start()
            f.send("Substitua a inspeção visual pelo teste de funcionamento.")
            scope=w.norm(f.state()[1]["escopo"])
            self.assertIn("teste de funcionamento",scope)
            self.assertNotIn("inspecao visual",scope)
            self.assertIn("cinco luminarias industriais",scope)
            self.assertIn("material sera fornecido pelo cliente",scope)
            f.send("Inclua como exclusão comercial que a pintura não está inclusa.")
            f.send("Inclua a entrega de relatório técnico.")
            f.send("Inclua a entrega de relatório técnico.")
            self.assertEqual(w.norm(f.state()[1]["escopo"]).count("entrega de relatorio tecnico"),1)
            f.send("Remova somente a entrega do relatório.")
            self.assertNotIn("entrega de relatorio",w.norm(f.state()[1]["escopo"]))
            f.send("Desfaça a última alteração do escopo.")
            self.assertIn("entrega de relatorio tecnico",w.norm(f.state()[1]["escopo"]))
            f.send("Reorganize o escopo.")
            scope=w.norm(f.state()[1]["escopo"])
            self.assertIn("responsabilidades",scope)
            self.assertIn("exclusoes",scope)
            self.assertNotIn("atividades previstas - escopo de servico",scope)
    def test_ambiguous_recovery(self):
        with Fixture() as f:
            f.start()
            before=f.state()[1]["escopo"]
            f.send("Substitua a limpeza pelo teste funcional.")
            self.assertEqual(f.state()[1]["escopo"],before)
            f.send("Retire apenas a inspeção visual.")
            self.assertNotIn("inspecao visual",w.norm(f.state()[1]["escopo"]))
            self.assertNotIn("_revisao_pendente",f.state()[1])
            f.send("MANTER ESCOPO")
            self.assertNotIn("manter escopo",w.norm(f.state()[1]["escopo"]))
    def test_literal_title(self):
        with Fixture() as f:
            f.send("Novo orçamento");f.send("CLIENTE ALFA")
            f.send("TESTE HOMOLOGACAO GESTFLOW. Preciso elaborar um laudo de SPDA.")
            scope=w.norm(f.state()[1]["escopo"])
            self.assertTrue(scope.startswith("teste homologacao gestflow"))
            self.assertEqual(scope.count("teste homologacao gestflow"),1)
            self.assertNotIn("preciso elaborar",scope)
    def test_resume(self):
        with Fixture() as f:
            f.start(True)
            before=f.state()
            f.send("MENU");f.send("Bom dia!")
            f.send("CONTINUAR")
            self.assertEqual(f.state(),before)
            f.send("Cancelar")
            self.assertEqual(f.state()[0],None)
    def test_isolation(self):
        with Fixture() as f:
            f.send("Novo orçamento")
            response=f.send("CLIENTE PRIVADO")
            self.assertNotIn("cliente_id",f.state()[1])
            self.assertIn("não encontrado",response)
            with self.assertRaises(PermissionError):
                w.Contexto(a,f.conn,TEL,(1,2,1,f.key[-1]))
    def test_official_once(self):
        with Fixture() as f:
            f.start(True)
            result=f.send("APROVAR RASCUNHO")
            self.assertTrue(result.startswith("__WA_ORCAMENTO_CRIADO__:"),result)
            self.assertEqual(f.count(),1)
            f.send("APROVAR RASCUNHO")
            self.assertEqual(f.count(),1)
            # Caso 94: consulta somente do orçamento referido, sem lista paginada.
            f.conn.execute("UPDATE orcamentos SET numero='ORC-2026-0087'")
            f.conn.commit()
            answer=f.send("qual foi o valor do orc 87?")
            self.assertIn("ORC-2026-0087",answer)
            self.assertIn("R$ 4.200,00",answer)
            self.assertNotIn("registro(s)",answer)
            self.assertEqual(f.count(),1)


# Each variation is a separate independent regression with assertion on persisted state.
GREETINGS = ["Bom dia!","Boa tarde.","Boa noite!","Oi","Olá!","Opa","E aí?","Oi, bom dia","Olá, boa tarde","Boa noite, tudo bem"]
HYPOTHETICAL = ["Se eu mudar o valor, o prazo muda também?","E se alterar o pagamento, muda a validade?",
    "Caso eu troque o prazo, altera o preço?","Quando eu ajustar o valor, muda a validade?",
    "Ao alterar a validade, muda o pagamento?","Se mudar o preço, altera o pagamento?",
    "Se eu trocar a validade, muda o prazo?","E se mudar o valor, altera o pagamento?",
    "Caso ajuste o prazo, altera o valor?","Se eu alterar o pagamento, muda o prazo?"]
NEGATIONS = ["Não mude o valor.","Não altere o prazo.","Não troque a validade.","Não ajuste o pagamento.",
    "Não substitua a inspeção visual.","Não remova a inspeção visual.","Não retire a inspeção visual.",
    "Não inclua pintura.","Não adicione relatório.","Não quero alterar o valor."]
CONFIRMATIONS = ["Sim.","Confirmado.","Confirmada!","Confirmo.","Isso mesmo.","Está correto.",
    "Correto.","Pode continuar.","Pode aprovar o escopo.","Sim, confirmados."]
COMMERCIAL = [("Valor global de 5100.","valor","5.100,00"),("Valor: 2345,67","valor","2.345,67"),
    ("Prazo de 6 dias úteis.","prazo","6 dias úteis"),("Validade de 21 dias.","validade","21 dias"),
    ("Pagamento: faturado 45 dias.","pagamento","faturado 45 dias"),("Altere o valor para dois mil reais.","valor","2.000,00"),
    ("Mude o prazo para 8 dias úteis.","prazo","8 dias úteis"),("Troque a validade para 30 dias.","validade","30 dias"),
    ("Valor global 1750","valor","1.750,00"),("Corrigindo o valor para 3200.","valor","3.200,00")]


def make_case(group, message, field=None, expected=None):
    def test(self):
        with Fixture() as f:
            if group=="greeting":
                f.send("Liste os orçamentos do CLIENTE ALFA")
                self.assertTrue(w.norm(f.send(message)).startswith(("bom dia","boa tarde","boa noite","ola")))
                self.assertEqual(f.state()[0],None)
                f.start()
            else:
                f.start(group!="confirm")
            before=f.state()
            answer=f.send(message)
            after=f.state()
            if group=="confirm":
                self.assertEqual(after[0],"confirmacao",answer)
                self.assertEqual(f.count(),0)
            elif group=="commercial":
                self.assertEqual(after[1].get(field),expected,answer)
                for key in ("cliente","escopo","valor","pagamento","prazo","validade"):
                    if key!=field:self.assertEqual(before[1].get(key),after[1].get(key))
            else:
                self.assertEqual(before,after,answer)
                if group=="hypothetical":
                    self.assertIn("independentes",answer)
    return test


for group, messages in (("greeting",GREETINGS),("hypothetical",HYPOTHETICAL),("negation",NEGATIONS),("confirm",CONFIRMATIONS)):
    for i,message in enumerate(messages,1):
        setattr(Dialogue,f"test_nl_{group}_{i:02}",make_case(group,message))
for i,(message,field,expected) in enumerate(COMMERCIAL,1):
    setattr(Dialogue,f"test_nl_commercial_{i:02}",make_case("commercial",message,field,expected))


QUERIES = ["Qts orçamntos tenho?", "Qtos orcs fiz?", "Qtd de orçamentos cadastrados",
           "Qte de orcametos", "Qual o total dos orçamnetos?", "Quanto somam os orzamentos?",
           "Liste os orcamntos.", "Qual o total dos orcs?", "Liste os orcametos.",
           "Mostre os orçamnetos do CLIENTE ALFA."]


def make_query(message):
    def test(self):
        with Fixture() as f:
            f.start(True)
            self.assertTrue(f.send("APROVAR RASCUNHO").startswith("__WA_ORCAMENTO_CRIADO__:"))
            answer=f.send(message)
            self.assertTrue("1 orçamento(s)" in answer or "1 registro(s)" in answer,answer)
            self.assertEqual(f.count(),1)
    return test


for i,message in enumerate(QUERIES,1):
    setattr(Dialogue,f"test_nl_query_{i:02}",make_query(message))


class Outbox(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"queue.db"
        self.calls=[]
        with closing(self.connect()) as c,c:
            c.execute("CREATE TABLE whatsapp_webhook_eventos(phone_number_id,message_id,event_type,message_status,error_code)")
            wa_outbox.enqueue(c,"p","in","r",(1,1,1,1),[("r","text",{"body":"a"}),("r","text",{"body":"b"})],1000)
    def connect(self):
        c=sqlite3.connect(self.db);c.row_factory=sqlite3.Row;return c
    def status(self,mid,state,code=""):
        with closing(self.connect()) as c,c:
            c.execute("INSERT INTO whatsapp_webhook_eventos VALUES(?,?,'message_status',?,?)",("p",mid,state,code))
    def step(self,now,result,allow=True):
        def send(row):
            self.calls.append(row["id"])
            return result
        return wa_outbox.step(self.connect,"p",send,lambda row:allow,now)
    def states(self):
        with closing(self.connect()) as c:
            return [(r[0],r[1]) for r in c.execute("SELECT state,attempts FROM wa_outbox ORDER BY id")]
    def test_worker_authorization_without_request(self):
        from unittest.mock import patch
        db=Path(self.tmp.name)/"identity.db"
        with Fixture() as f, closing(sqlite3.connect(db)) as dest:
            f.conn.backup(dest)
            row={"identity":json.dumps(f.key),"origin":TEL,"recipient":TEL,"kind":"text"}
        def connect_identity():
            conn=sqlite3.connect(db)
            conn.row_factory=sqlite3.Row
            return conn
        with patch.object(a,"conectar_db",connect_identity), patch.object(a,"_wa_vinculo_habilitado",return_value=True):
            self.assertTrue(a._wa_outbox_autorizado(row))
            self.assertFalse(a._wa_outbox_autorizado(dict(row,recipient="5511888888888")))
            with closing(connect_identity()) as c,c:
                c.execute("UPDATE whatsapp_vinculos SET revogado_em=1")
            self.assertFalse(a._wa_outbox_autorizado(row))
    def test_pair_rate_fifo_restart(self):
        self.assertTrue(self.step(1000,(False,"",{"error":{"code":131056}})))
        self.assertFalse(self.step(1007,(True,"",{"messages":[{"id":"m1"}]})))
        self.assertTrue(self.step(1015,(True,"",{"messages":[{"id":"m1"}]})))
        self.status("m1","sent")
        self.assertFalse(self.step(1016,(True,"",{"messages":[{"id":"m2"}]})))
        self.assertTrue(self.step(1022,(True,"",{"messages":[{"id":"m2"}]})))
        self.assertEqual(self.calls,[1,1,2])
    def test_failed_status_retry(self):
        self.step(1000,(True,"",{"messages":[{"id":"m1"}]}))
        self.status("m1","failed","131056")
        self.assertFalse(self.step(1001,(False,"",{})))
        self.assertTrue(self.step(1016,(True,"",{"messages":[{"id":"retry"}]})))
        self.assertEqual(self.calls,[1,1])
    def test_permanent_billing(self):
        self.step(1000,(False,"",{"error":{"code":131042}}))
        self.assertEqual(self.states()[0],("failed",1))
        self.step(1007,(True,"",{"messages":[{"id":"m2"}]}))
        self.assertEqual(self.calls,[1,2])
    def test_unknown_never_duplicate(self):
        self.step(1000,(False,"",{}))
        self.assertEqual(self.states()[0],("unknown",1))
        self.step(1007,(True,"",{"messages":[{"id":"m2"}]}))
        self.assertEqual(self.calls,[1,2])
    def test_dedup(self):
        with closing(self.connect()) as c,c:
            wa_outbox.enqueue(c,"p","in","r",(1,1,1,1),[("r","text",{"body":"a"}),("r","text",{"body":"b"})],1010)
        self.assertEqual(len(self.states()),2)
    def test_revoked(self):
        self.step(1000,(True,"",{}),False)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.states()[0],("failed",1))
    def test_recover_crash(self):
        with closing(self.connect()) as c,c:
            c.execute("UPDATE wa_outbox SET state='sending',attempted=1000,attempts=1 WHERE id=1")
        self.assertFalse(self.step(1100,(True,"",{})))
        self.assertTrue(self.step(1180,(True,"",{"messages":[{"id":"m2"}]})))
        self.assertEqual(self.states()[0],("unknown",1))
        self.assertEqual(self.calls,[2])


if __name__=="__main__":
    unittest.main(verbosity=2)
