# Caminho: GESTFLOW/apps/gestflow/wa_outbox.py
# Último recode: 2026-12-19 18:19 (America/Bahia)
# Motivo: fila durável das respostas do assistente, ordem, limite por par e retentativas Meta.
"""Fila SQLite. Nunca repetir operações comerciais; só transportar conteúdo já produzido."""
import json
import logging
import time
from contextlib import closing
from threading import Thread

LOG = logging.getLogger(__name__)
INTERVAL = 7  # Meta: no máximo uma mensagem a cada seis segundos por par.
MAX_ATTEMPTS = 6
MAX_AGE = 23 * 3600  # margem para a janela de atendimento de 24 horas
RETRY = {"131056", "130429", "131057", "131016", "4", "80007", "429"}
TERMINAL = ("sent", "failed", "unknown")


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS wa_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, event TEXT NOT NULL,
        ordinal INTEGER NOT NULL, recipient TEXT NOT NULL, origin TEXT NOT NULL,
        identity TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'queued', created INTEGER NOT NULL,
        due INTEGER NOT NULL, attempted INTEGER NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0, meta_id TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        UNIQUE(phone,event,ordinal))""")
    conn.execute("""CREATE INDEX IF NOT EXISTS wa_outbox_pair
        ON wa_outbox(phone,recipient,id,state)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS wa_outbox_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER NOT NULL,
        attempt INTEGER NOT NULL, ts INTEGER NOT NULL, state TEXT NOT NULL, code TEXT NOT NULL)""")


def enqueue(conn, phone, event, origin, identity, entries, now=None):
    """Entries are (recipient, type, payload). Event is the original inbound wamid."""
    if not phone or not event or not origin or len(identity) != 4:
        raise ValueError("missing outbound identity")
    now = int(time.time() if now is None else now)
    schema(conn)
    for ordinal, (recipient, kind, payload) in enumerate(entries):
        conn.execute("""INSERT OR IGNORE INTO wa_outbox
            (phone,event,ordinal,recipient,origin,identity,kind,payload,created,due)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (phone,event,ordinal,recipient,origin,json.dumps(identity),kind,
             json.dumps(payload,ensure_ascii=False),now,now))


def _record(conn, row, state, now, code="", meta_id=""):
    conn.execute("""INSERT INTO wa_outbox_attempts(job,attempt,ts,state,code)
                    VALUES(?,?,?,?,?)""", (row["id"],row["attempts"],now,state,code))
    if state == "queued":
        due = now + min(900, max(15, 4 ** row["attempts"]))
    else:
        due = now
    conn.execute("""UPDATE wa_outbox SET state=?,due=?,error=?,meta_id=?,
        payload=CASE WHEN ? IN ('sent','failed','unknown') THEN '{}' ELSE payload END
        WHERE id=?""", (state,due,code,meta_id,state,row["id"]))
    LOG.info("WA outbox job=%s attempt=%s state=%s code=%s", row["id"],row["attempts"],state,code or "-")


def _failure(conn, row, now, code):
    retry = code in RETRY and row["attempts"] < MAX_ATTEMPTS and now - row["created"] < MAX_AGE
    _record(conn, row, "queued" if retry else "failed", now, code)


def _recover(conn, phone, now):
    # A lost HTTP response is ambiguous. Do not automatically duplicate a message.
    for row in conn.execute("""SELECT * FROM wa_outbox WHERE phone=? AND state='sending'
                               AND attempted<=?""",(phone,now-180)).fetchall():
        _record(conn,row,"unknown",now,"ambiguous_restart")
    for row in conn.execute("""SELECT * FROM wa_outbox WHERE phone=? AND state='accepted'""",(phone,)).fetchall():
        statuses = conn.execute("""SELECT message_status,error_code FROM whatsapp_webhook_eventos
            WHERE phone_number_id=? AND message_id=? AND event_type='message_status'""",
            (phone,row["meta_id"])).fetchall()
        if any(s[0] in ("sent","delivered","read") for s in statuses):
            _record(conn,row,"sent",now,meta_id=row["meta_id"])
        else:
            failed = next((s for s in statuses if s[0]=="failed"),None)
            if failed:
                _failure(conn,row,now,str(failed[1] or "failed_status"))
            elif row["attempted"] <= now-180:
                _record(conn,row,"unknown",now,"missing_status",row["meta_id"])
    for row in conn.execute("""SELECT * FROM wa_outbox WHERE phone=? AND state='queued'
                               AND created<=?""",(phone,now-MAX_AGE)).fetchall():
        _record(conn,row,"failed",now,"expired")


def step(connect, phone, send, authorized, now=None):
    """Claim before I/O; process one job. Concurrent workers cannot claim the same job."""
    now = int(time.time() if now is None else now)
    with closing(connect()) as conn, conn:
        schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        _recover(conn,phone,now)
        row = conn.execute("""SELECT a.* FROM wa_outbox a
            WHERE a.phone=? AND a.state='queued' AND a.due<=?
            AND NOT EXISTS (SELECT 1 FROM wa_outbox b
                WHERE b.phone=a.phone AND b.recipient=a.recipient AND b.id<a.id
                AND b.state IN ('queued','sending','accepted'))
            AND NOT EXISTS (SELECT 1 FROM wa_outbox b
                WHERE b.phone=a.phone AND b.recipient=a.recipient AND b.attempted>?)
            ORDER BY a.id LIMIT 1""",(phone,now,now-INTERVAL)).fetchone()
        if not row:
            return False
        conn.execute("UPDATE wa_outbox SET state='sending',attempted=?,attempts=attempts+1 WHERE id=?",
                     (now,row["id"]))
        row = conn.execute("SELECT * FROM wa_outbox WHERE id=?",(row["id"],)).fetchone()
    # Revalidate identity (and document authorization) at dispatch, not just enqueue.
    try:
        allowed = authorized(row)
        result = send(row) if allowed else None
    except Exception:
        allowed, result = True, (False, "", {})
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        current=conn.execute("SELECT state FROM wa_outbox WHERE id=?",(row["id"],)).fetchone()
        if not current or current[0] != "sending":
            return True
        if not allowed:
            _record(conn,row,"failed",now,"authorization_changed")
        else:
            ok, _, response = result
            response = response if isinstance(response,dict) else {}
            mid = str(((response.get("messages") or [{}])[0] or {}).get("id") or "")
            err = response.get("error") or {}
            code = str(err.get("code") or response.get("code") or response.get("_http_status") or "") if isinstance(err,dict) else ""
            if ok and mid:
                _record(conn,row,"accepted",now,meta_id=mid)
            elif not ok and code:
                _failure(conn,row,now,code)
            else:
                _record(conn,row,"unknown",now,"ambiguous_response")
    return True


def start(connect, phone, send, authorized):
    def loop():
        while True:
            try:
                step(connect,phone,send,authorized)
            except Exception as exc:
                LOG.error("WA outbox worker: %s",type(exc).__name__)
            time.sleep(1)
    Thread(target=loop,name="gestflow-wa-outbox",daemon=True).start()
