# Caminho: C:\Users\vlula\OneDrive\Área de Trabalho\Projetos Backup\GESTFLOW\apps\gestflow\test_nettaudit_orcamentos.py
# Último recode: 2026-12-15 19:09 (America/Bahia)
# Motivo: Testar isolamento da cópia DEV e rejeição de tokens fora de ambiente.
import importlib.util
import sqlite3
import sys
from pathlib import Path
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from flask import Flask, request
import pytest


@pytest.fixture
def piloto(tmp_path, monkeypatch):
    path = Path(__file__).with_name("assistente_whatsapp_ia.py")
    spec = importlib.util.spec_from_file_location("motor", path)
    motor = importlib.util.module_from_spec(spec)
    modules = "assistente_gerador assistente_cadastros assistente_financeiro assistente_os painel_orcamento_whatsapp"
    with patch.dict(sys.modules, {k: SimpleNamespace() for k in modules.split()}):
        spec.loader.exec_module(motor)
    app = Flask(__name__)
    app.secret_key = "isolado"
    path = tmp_path / "teste.db"
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE empresas(id,modulos_ativos,nome_fantasia);
    INSERT INTO empresas VALUES(1,1,'LR MANUTENÇÃO');
    CREATE TABLE usuarios(id,empresa_id,sessao_versao,perfil,permissoes_json,nome);
    INSERT INTO usuarios VALUES(2,1,1,'gestor','','ENESIO');
    CREATE TABLE whatsapp_vinculos(usuario_id,empresa_id,sessao_versao,revogado_em);
    INSERT INTO whatsapp_vinculos VALUES(2,1,1,NULL);
    CREATE TABLE orcamento_itens(id,empresa_id,orcamento_id,descricao,detalhes);
    CREATE TABLE orcamentos(id,empresa_id,numero,cliente,status,valor_total,data,observacoes,
       forma_pagamento DEFAULT '',prazo_entrega DEFAULT '',validade DEFAULT '',introducao,descricao_comercial,modo_apresentacao TEXT DEFAULT 'agrupado');
    INSERT INTO orcamentos(id,empresa_id,numero,cliente,status,valor_total,data,observacoes) VALUES
    (1,1,'ORC-2026-0001','Alfa','aberto','1,11','2026-12-01','<b>Entrada de 10%</b>'),
    (2,1,'ORC-2026-0002','Alfa','cancelado','2,22','2026-11-10',''),
    (3,1,'ORC-2026-0003','Beta','aberto','4,44','2026-11-10',''),
    (4,2,'ORC-2026-0004','Outra','aberto','9999','2026-12-02','');
    """)
    db.commit()
    a = SimpleNamespace(app=app, DB_PATH=path, _wa_vinculo_identidade=lambda *x: True,
        normalizar_modulos_empresa=lambda x: {"orcamentos": True}, usuario_tem_permissao=lambda *x: True,
        listar_status_orcamento_configurados=lambda eid: [dict(codigo=k, nome=k.title())
                                                        for k in ("aberto", "cancelado", "finalizado", "enviado")],
        _decimal_moeda=lambda s: Decimal(s.replace(".", "").replace(",", ".")),
        _formatar_decimal_brl=lambda n: f"{n:,.2f}".translate(str.maketrans(",.", ".,")),
        hoje_empresa=lambda: date(2026, 12, 15), config=SimpleNamespace(OPENAI_API_KEY=""))
    monkeypatch.setenv("NETTAUDIT_TOKEN", "x"*32)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "dev")
    for key in ("NETTAUDIT_EMPRESA_ID", "NETTAUDIT_USUARIO_ID", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    contexto = {}
    def enviar(t, sid="teste", token="x"*32, code=200):
        with app.test_request_context("/", method="POST", headers={"Authorization": "Bearer " + token},
                json=dict(session_id=sid, request_id="1", message=t, context=contexto)):
            body, status = motor.simular(a, request)
            assert status == code, body
            if status == 200:
                contexto.update(body["context"])
                assert "Outra" not in str(body)
                return body["answer"]
    yield enviar, db, motor, a
    db.close()


@pytest.mark.parametrize("pedido,esperado", [
    ("Total geral", "7,77"), ("Total deste mês", "1,11"), ("Total do mês passado", "6,66"),
    ("total da Beta", "4,44"), ("sem cancelados", "1 registro"), ("e o anterior?", "0001"),
    ("Qual o total dos orçamentos abertos da Alfa?", "1,11"), ("qto deu de orç na alfa sem os cancelados?", "1,11"),
    ("Qual o valor total dos orçamentos cancelados da Alfa?", "2,22"),
    ("Compare o valor total dos orçamentos da Alfa e da Beta.", "Diferença: R$ 1,11"),
    ("Mostre o orçamento 0004", "não encontrado"), ("Liste orçamentos do cliente ZZZ", "Nenhum"),
])
def test_consulta(piloto, pedido, esperado):
    enviar, *_ = piloto
    enviar("Liste os orçamentos da Alfa")
    if "anterior" in pedido:
        enviar("Mostre o orçamento 0002")
    assert esperado in enviar(pedido)


def test_isolamento(piloto):
    enviar, db, _, a = piloto
    enviar("menu", token="invalid", code=401)
    enviar("Mostre o orçamento 0001")
    enviar("Qual a validade?", sid="outra", code=400)
    assert "alteração" in enviar("Excluir orçamento 0001")
    assert db.execute("SELECT count(*) FROM orcamentos").fetchone()[0] == 4
    a.usuario_tem_permissao = lambda *x: False
    enviar("menu", code=403)


def test_documento(piloto):
    enviar, _, motor, _ = piloto
    motor.extrair = lambda *x: {"evidencias": [dict(fonte="observacoes", trecho=t)
                                             for t in ("Entrada de 10%", "Entrada de 99%")]}
    r = enviar("Qual a entrada do orçamento 0001?")
    assert "10%" in r and "99%" not in r and "<" not in r


def test_extracao_sem_ia(piloto):
    enviar, db, motor, a = piloto
    db.execute("INSERT INTO orcamento_itens VALUES(1,1,1,'Entrada interna','segredo')")
    db.commit()
    def checar(conn, *args):
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM orcamentos")
        return True
    a._wa_vinculo_identidade = checar
    r = enviar("Qual a entrada do orçamento 0001?")
    assert "10%" in r and "segredo" not in r and "<" not in r


def test_copia_isolada(piloto, monkeypatch):
    import base64, json, zlib
    enviar, db, motor, a = piloto
    token = "w"*32
    monkeypatch.setenv("NETTAUDIT_FIXTURE_TOKEN", token)
    dados = dict(rows=[["7", "ORC-2026-0007", "Exemplo", "Aberto", "01/12/2026", "7,01"]],
                 docs={"7": dict(observacoes="Entrada de 20%")})
    raw = base64.b64encode(zlib.compress(json.dumps(dados).encode())).decode()
    monkeypatch.setenv("NETTAUDIT_FIXTURE_DEV", raw)
    db.execute("DELETE FROM whatsapp_vinculos")
    db.commit()
    enviar("Liste todos os orçamentos", code=403)
    del a.DB_PATH
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    enviar("Liste todos os orçamentos", token=token, code=401)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "dev")
    monkeypatch.setenv("NETTAUDIT_TOKEN", token)
    enviar("Liste todos os orçamentos", token=token, code=401)
    monkeypatch.setenv("NETTAUDIT_TOKEN", "x"*32)
    original = motor.preparar_copia_dev
    def verificar(app, conn, payload):
        adaptador = original(app, conn, payload)
        assert conn.execute("PRAGMA database_list").fetchone()[2] == ""
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM orcamentos")
        return adaptador
    motor.preparar_copia_dev = verificar
    motor.extrair = lambda *args: pytest.fail("cópia deve ser local")
    assert "7,01" in enviar("Qual o total de todos os orçamentos?", token=token)
    assert "20%" in enviar("Qual a entrada do orçamento 0007?", token=token)
    monkeypatch.delenv("NETTAUDIT_FIXTURE_DEV")
    enviar("Liste todos os orçamentos", token=token, code=503)
