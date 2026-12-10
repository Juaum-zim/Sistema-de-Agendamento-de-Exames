# tests/test_mensagem_whatsapp.py
"""Testes do envio de mensagem via WhatsApp (click-to-chat / wa.me).

Cobre o registro `POST /api/solicitacoes/{id}/whatsapp-envio`: pré-condições
(RN-04), transição para AGUARDANDO_CONFIRMACAO com contato MENSAGEM_ENVIADA,
auditoria sem telefone (LGPD) e RBAC do endpoint.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.auth.auth import auth_handler
from src.helpers.paciente_helper import paciente_chave
from src.main import app

OPERADOR = ["OPERADOR"]
CONSULTA = ["CONSULTA"]


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Isola o SQLite do teste em tmp_path (SQLITE_DSN tem precedência)."""
    caminho = tmp_path / "app.db"
    monkeypatch.setenv("SQLITE_DSN", f"sqlite+aiosqlite:///{caminho}")
    monkeypatch.setenv("APP_DB_URL", f"sqlite+aiosqlite:///{caminho}")
    with TestClient(app) as test_client:
        yield test_client, caminho


def _headers(grupos):
    token = auth_handler.create_access_token(
        {"username": "usuario-teste", "groups": grupos}
    )
    return {"Authorization": f"Bearer {token}"}


def _agora():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _conexao(caminho):
    conn = sqlite3.connect(caminho)
    conn.row_factory = sqlite3.Row
    return conn


def _inserir_solicitacao(
    caminho,
    *,
    prontuario,
    status="AGUARDANDO_CONTATO",
    divergencia=False,
    telefone="81988888888",
):
    """Insere uma solicitação diretamente no SQLite isolado do teste."""
    sid = str(uuid.uuid4())
    agora = _agora().replace(tzinfo=None).isoformat()
    chave = paciente_chave(prontuario=prontuario)
    itens = json.dumps([{"codigoExame": "CMDIP", "nomeExame": "CINTILOGRAFIA DO MIOCARDIO"}])
    with _conexao(caminho) as conn:
        conn.execute(
            """INSERT INTO solicitacoes
               (id, protocolo, prontuario, paciente_chave, paciente_nome, telefone,
                cidade, estado, exame, itens_exame, tipo_exame,
                setor_solicitante, status, pontuacao, prioridade,
                recebida_em, criado_em, atualizado_em)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                sid,
                f"PROTO-{sid[:8]}",
                prontuario,
                chave,
                "PACIENTE TESTE WHATSAPP",
                telefone,
                "Recife",
                "Pernambuco",
                "CINTILOGRAFIA DO MIOCARDIO",
                itens,
                "Imagem",
                "CARDIOLOGIA",
                status,
                80,
                "ALTA",
                agora,
                agora,
                agora,
            ),
        )
        if divergencia:
            conn.execute(
                """INSERT INTO divergencias
                   (solicitacao_id, campo, valor_formulario, valor_aghux, tratada, criado_em)
                   VALUES (?,?,?,?,0,?)""",
                (sid, "Telefone", telefone, "81977777777", agora),
            )
    return sid


def _status_solicitacao(caminho, sid):
    with _conexao(caminho) as conn:
        linha = conn.execute(
            "SELECT status FROM solicitacoes WHERE id=?", (sid,)
        ).fetchone()
    return linha["status"] if linha else None


def _enviar_whatsapp(cliente, sid, grupos=OPERADOR, **corpo):
    return cliente.post(
        f"/api/solicitacoes/{sid}/whatsapp-envio",
        json={"operador": "operador", **corpo},
        headers=_headers(grupos),
    )


def test_whatsapp_envio_bloqueia_solicitacao_nao_validada_ou_com_divergencia(cliente):
    """Sem validação (status indevido) ou com divergência pendente: 422 (RN-04)."""
    cliente, caminho = cliente

    sid_recebida = _inserir_solicitacao(
        caminho, prontuario="90000301", status="RECEBIDA"
    )
    resposta_recebida = _enviar_whatsapp(cliente, sid_recebida)
    assert resposta_recebida.status_code == 422

    sid_div = _inserir_solicitacao(
        caminho, prontuario="90000302", status="AGUARDANDO_CONTATO", divergencia=True
    )
    resposta_div = _enviar_whatsapp(cliente, sid_div)
    assert resposta_div.status_code == 422
    # A tentativa não altera o status nem registra contato.
    assert _status_solicitacao(caminho, sid_div) == "AGUARDANDO_CONTATO"
    with _conexao(caminho) as conn:
        contatos = conn.execute(
            "SELECT COUNT(*) AS total FROM contatos_paciente WHERE solicitacao_id=?",
            (sid_div,),
        ).fetchone()["total"]
    assert contatos == 0


def test_whatsapp_envio_move_para_aguardando_confirmacao_e_libera_resposta(cliente):
    """Envio validado: contato WHATSAPP registrado, status muda e auditoria é LGPD."""
    cliente, caminho = cliente
    sid = _inserir_solicitacao(
        caminho, prontuario="90000303", status="RECEBIDA", divergencia=True
    )

    # Corrige as divergências antes do envio (pré-condição da RN-04).
    with _conexao(caminho) as conn:
        divergencia_id = conn.execute(
            "SELECT id FROM divergencias WHERE solicitacao_id=?", (sid,)
        ).fetchone()["id"]
    validacao = cliente.post(
        f"/api/solicitacoes/{sid}/validacao",
        json={"justificativas": {str(divergencia_id): "Cadastro conferido"}},
        headers=_headers(OPERADOR),
    )
    assert validacao.status_code == 200
    assert validacao.json()["status"] == "AGUARDANDO_CONTATO"

    envio = _enviar_whatsapp(
        cliente,
        sid,
        observacao="Mensagem enviada para 81999990000",
    )
    assert envio.status_code == 201, envio.text
    dados = envio.json()
    assert dados["canal"] == "WHATSAPP"
    assert dados["resultado"] == "MENSAGEM_ENVIADA"
    assert dados["status"] == "AGUARDANDO_CONFIRMACAO"
    assert _status_solicitacao(caminho, sid) == "AGUARDANDO_CONFIRMACAO"

    # O envio não confirma por si só: segue aguardando o retorno do paciente.
    assert _status_solicitacao(caminho, sid) != "AGENDADA"

    # Auditoria registra o envio sem expor telefone ou texto livre (LGPD).
    with _conexao(caminho) as conn:
        linha = conn.execute(
            """SELECT dados_anteriores, dados_novos FROM audit_logs
               WHERE acao='ENVIAR_MENSAGEM_WHATSAPP' AND recurso=?""",
            (f"solicitacao:{sid}",),
        ).fetchone()
    assert linha is not None
    assert "81999990000" not in linha["dados_novos"]
    assert "81988888888" not in linha["dados_novos"]

    # Retorno positivo do paciente: aceite move para AGENDADA (RN-07).
    aceite = cliente.post(
        f"/api/solicitacoes/{sid}/aceite",
        json={"observacao": "Paciente confirmou via WhatsApp", "autor": "operador"},
        headers=_headers(OPERADOR),
    )
    assert aceite.status_code == 200, aceite.text
    assert aceite.json()["status"] == "AGENDADA"
    assert _status_solicitacao(caminho, sid) == "AGENDADA"

    # O aceite também é auditado sem a observação com dados do paciente.
    with _conexao(caminho) as conn:
        auditoria_aceite = conn.execute(
            """SELECT dados_novos FROM audit_logs
               WHERE acao='ACEITAR_CONFIRMACAO' AND recurso=?""",
            (f"solicitacao:{sid}",),
        ).fetchone()
    assert auditoria_aceite is not None
    assert "81999990000" not in auditoria_aceite["dados_novos"]


def test_whatsapp_envio_bloqueia_perfil_sem_escrita(cliente):
    """Perfil somente-leitura (CONSULTA) recebe 403 no envio."""
    cliente, caminho = cliente
    sid = _inserir_solicitacao(caminho, prontuario="90000304")
    resposta = _enviar_whatsapp(cliente, sid, grupos=CONSULTA, operador="consulta")
    assert resposta.status_code == 403
    assert _status_solicitacao(caminho, sid) == "AGUARDANDO_CONTATO"
