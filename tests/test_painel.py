# tests/test_painel.py
"""Testes do Painel de Gestão — GET /api/painel/indicadores (RF014 / CARE-RF014)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.auth.auth import auth_handler
from src.main import app
from src.models.agendamento import AgendaSlot, Agendamento, ContatoPaciente
from src.models.audit_log import AuditLog
from src.models.forms_integration import Divergencia, Solicitacao
from src.resources.database import Base

AGORA = datetime.now(timezone.utc)


@pytest.fixture
def painel_client(tmp_path, monkeypatch):
    """Isola o banco SQLite em tmp_path e semeia os dados do cenário de KPIs."""
    banco = tmp_path / "painel.db"
    monkeypatch.setenv("SQLITE_DSN", f"sqlite+aiosqlite:///{banco}")
    monkeypatch.setenv("APP_DB_URL", f"sqlite+aiosqlite:///{banco}")
    _semear(banco)
    with TestClient(app) as cliente:
        yield cliente


def _semear(caminho):
    """Popula solicitações, agendamento, contato, divergência e trilha de validação."""
    engine = create_engine(f"sqlite:///{caminho}")
    Base.metadata.create_all(engine)
    sessao = sessionmaker(bind=engine)()
    try:
        sessao.add_all(
            [
                # 30 h na fila, aguardando contato — etapa mais antiga.
                Solicitacao(
                    id="sol-1",
                    protocolo="SOL-0001",
                    paciente_nome="Paciente Um",
                    exame="CINTILOGRAFIA DO MIOCARDIO",
                    tipo_exame="Imagem",
                    setor_solicitante="CARDIOLOGIA",
                    status="AGUARDANDO_CONTATO",
                    prioridade="ALTA",
                    pontuacao=90,
                    recebida_em=AGORA - timedelta(hours=30),
                    atualizado_em=AGORA - timedelta(hours=2),
                ),
                # 5 h na fila, recebida — mais recente.
                Solicitacao(
                    id="sol-2",
                    protocolo="SOL-0002",
                    paciente_nome="Paciente Dois",
                    exame="HEMOGRAMA COMPLETO",
                    tipo_exame="Laboratório",
                    setor_solicitante="CARDIOLOGIA",
                    status="RECEBIDA",
                    prioridade="BAIXA",
                    pontuacao=40,
                    recebida_em=AGORA - timedelta(hours=5),
                    atualizado_em=AGORA - timedelta(hours=5),
                ),
                # Agendada (fora dos pendentes) e com agendamento ativo.
                Solicitacao(
                    id="sol-3",
                    protocolo="SOL-0003",
                    paciente_nome="Paciente Três",
                    exame="RESSONÂNCIA MAGNÉTICA",
                    tipo_exame="Imagem",
                    setor_solicitante="NEUROLOGIA",
                    status="AGENDADA",
                    prioridade="MEDIA",
                    pontuacao=60,
                    recebida_em=AGORA - timedelta(hours=50),
                    atualizado_em=AGORA - timedelta(hours=1),
                ),
                # Cancelada (fora dos pendentes).
                Solicitacao(
                    id="sol-4",
                    protocolo="SOL-0004",
                    paciente_nome="Paciente Quatro",
                    exame="RAIO-X DE TÓRAX",
                    tipo_exame="Imagem",
                    setor_solicitante="NEUROLOGIA",
                    status="CANCELADA",
                    prioridade="BAIXA",
                    pontuacao=10,
                    recebida_em=AGORA - timedelta(hours=100),
                    atualizado_em=AGORA - timedelta(hours=90),
                ),
                # Pendente com divergência registrada (conta na taxa de erro).
                Solicitacao(
                    id="sol-5",
                    protocolo="SOL-0005",
                    paciente_nome="Paciente Cinco",
                    exame="Glicemia em jejum",
                    tipo_exame="Laboratório",
                    setor_solicitante="ORTOPEDIA",
                    status="AGUARDANDO_CONFIRMACAO",
                    prioridade="ALTA",
                    pontuacao=80,
                    recebida_em=AGORA - timedelta(hours=10),
                    atualizado_em=AGORA - timedelta(hours=10),
                ),
                AgendaSlot(
                    id="slot-1",
                    unidade="SALA 1",
                    inicio=AGORA + timedelta(days=1),
                    fim=AGORA + timedelta(days=1, hours=1),
                    capacidade=1,
                ),
                Agendamento(
                    id="age-1",
                    solicitacao_id="sol-3",
                    slot_id="slot-1",
                    paciente_chave="pac-3",
                    status="ATIVO",
                    autor="ana.operadora",
                    criado_em=AGORA - timedelta(hours=1),
                ),
                ContatoPaciente(
                    id="con-1",
                    solicitacao_id="sol-3",
                    canal="TELEFONE",
                    resultado="ACEITE",
                    operador="ana.operadora",
                    realizado_em=AGORA - timedelta(hours=3),
                ),
                Divergencia(
                    solicitacao_id="sol-5",
                    campo="cpf",
                    valor_formulario="***",
                    valor_aghux="***",
                    tratada=False,
                    criado_em=AGORA - timedelta(hours=9),
                ),
                AuditLog(
                    usuario="ana.operadora",
                    categoria="NEGOCIO_CLINICO",
                    acao="VALIDAR_DIVERGENCIAS",
                    recurso="solicitacao:sol-1",
                    created_at=AGORA - timedelta(hours=4),
                ),
            ]
        )
        sessao.commit()
    finally:
        sessao.close()
        engine.dispose()


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _token_admin(cliente):
    resposta = cliente.post("/api/login", data={"username": "admin", "password": "admin"})
    assert resposta.status_code == 200
    return resposta.json()["access_token"]


def test_indicadores_calcula_kpis_do_cenario(painel_client):
    """Valida os cinco KPIs da Seção 8 e as métricas complementares."""
    resposta = painel_client.get(
        "/api/painel/indicadores",
        headers=_headers(_token_admin(painel_client)),
        params={"periodo": "todos"},
    )
    assert resposta.status_code == 200
    dados = resposta.json()

    # KPIs da especificação.
    assert dados["pendentes"] == 3  # sol-1, sol-2 e sol-5
    assert dados["agendados"] == 1  # age-1
    assert dados["taxaErro"] == 20.0  # 1 de 5 com divergência
    assert dados["taxaConversao"] == 20.0  # 1 de 5 recebidas com agendamento ativo
    assert dados["tempoMedioValidacao"] == 26.0  # validada 4 h atrás, recebida 30 h
    assert dados["tempoMedioAgendamento"] == 49.0  # agendada 1 h atrás, recebida 50 h

    # Séries e rankings.
    assert dados["porStatus"] == [
        {"rotulo": "RECEBIDA", "valor": 1},
        {"rotulo": "AGUARDANDO_CONTATO", "valor": 1},
        {"rotulo": "AGUARDANDO_CONFIRMACAO", "valor": 1},
        {"rotulo": "AGENDADA", "valor": 1},
        {"rotulo": "CANCELADA", "valor": 1},
    ]
    assert sorted(item["valor"] for item in dados["porTipo"]) == [1, 2]
    assert {item["rotulo"]: item["valor"] for item in dados["porPrioridade"]} == {
        "ALTA": 2,
        "BAIXA": 1,
    }

    # Top unidades: CARDIOLOGIA com 2 pendentes e ORTOPEDIA com 1.
    assert [item["unidade"] for item in dados["topUnidades"]] == [
        "CARDIOLOGIA",
        "ORTOPEDIA",
    ]
    assert dados["topUnidades"][0]["pendentes"] == 2

    # Aging por prioridade (espera desde o recebimento).
    aging = {item["faixa"]: item for item in dados["agingPrioridade"]}
    assert aging["ALTA"]["quantidade"] == 2
    assert aging["ALTA"]["minHoras"] == 10.0
    assert aging["ALTA"]["maxHoras"] == 30.0
    assert aging["BAIXA"]["mediaHoras"] == 5.0

    # Gargalos: a etapa mais antiga primeiro (AGUARDANDO_CONFIRMACAO, 10 h
    # paradas), agregada entre as unidades do recorte — sem coluna de unidade.
    assert dados["gargalos"][0] == {
        "etapa": "AGUARDANDO_CONFIRMACAO",
        "horas": 10,
        "quantidade": 1,
    }

    # Desfechos de contato e evolução diária.
    assert dados["desfechosContato"] == [{"resultado": "ACEITE", "quantidade": 1}]
    assert sum(item["valor"] for item in dados["evolucao"]) == 5
    assert sum(item["valor"] for item in dados["evolucaoAgendadas"]) == 1
    assert len(dados["evolucao"]) == len(dados["evolucaoAgendadas"])


def test_indicadores_respeita_filtros_de_periodo_tipo_e_status(painel_client):
    """Período, tipo de exame e status recortam todos os KPIs."""
    headers = _headers(_token_admin(painel_client))

    recebidas_24h = painel_client.get(
        "/api/painel/indicadores", headers=headers, params={"periodo": "24"}
    ).json()
    assert recebidas_24h["pendentes"] == 2  # sol-2 (5 h) e sol-5 (10 h)
    assert recebidas_24h["taxaErro"] == 50.0  # 1 de 2 com divergência
    assert recebidas_24h["agendados"] == 1  # agendado há 1 h, dentro da janela

    laboratorio = painel_client.get(
        "/api/painel/indicadores", headers=headers, params={"tipoExame": "Laboratório"}
    ).json()
    assert laboratorio["pendentes"] == 2
    assert [item["rotulo"] for item in laboratorio["porTipo"]] == ["Laboratório"]
    assert laboratorio["porStatus"] == [
        {"rotulo": "RECEBIDA", "valor": 1},
        {"rotulo": "AGUARDANDO_CONFIRMACAO", "valor": 1},
    ]

    agendadas = painel_client.get(
        "/api/painel/indicadores", headers=headers, params={"status": "AGENDADA"}
    ).json()
    assert agendadas["pendentes"] == 0
    assert agendadas["agendados"] == 1

    cardiologia = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"unidadeSolicitante": "CARDIOLOGIA"},
    ).json()
    assert cardiologia["pendentes"] == 2
    assert [item["unidade"] for item in cardiologia["topUnidades"]] == ["CARDIOLOGIA"]


def test_indicadores_aceita_filtros_multiplos(painel_client):
    """Tipo e unidade aceitam lista separada por vírgula (múltipla seleção)."""
    headers = _headers(_token_admin(painel_client))

    tipos = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"tipoExame": "Imagem,Laboratório"},
    ).json()
    assert tipos["pendentes"] == 3  # sol-1 (Imagem) + sol-2 e sol-5 (Laboratório)
    assert {item["rotulo"] for item in tipos["porTipo"]} == {"Imagem", "Laboratório"}

    unidades = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"unidadeSolicitante": "CARDIOLOGIA,ORTOPEDIA"},
    ).json()
    assert unidades["pendentes"] == 3  # sol-1 e sol-2 (CARDIOLOGIA) + sol-5 (ORTOPEDIA)
    assert {item["unidade"] for item in unidades["topUnidades"]} == {
        "CARDIOLOGIA",
        "ORTOPEDIA",
    }

    # Espaços em volta da vírgula são ignorados.
    com_espacos = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"tipoExame": " Imagem , Laboratório "},
    ).json()
    assert com_espacos["pendentes"] == 3


def test_gargalos_agregam_por_etapa_nas_unidades_filtradas(painel_client):
    """Sem coluna de unidade: cada etapa agrega as unidades selecionadas no filtro."""
    headers = _headers(_token_admin(painel_client))

    recorte = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"unidadeSolicitante": "CARDIOLOGIA,ORTOPEDIA"},
    ).json()
    assert "unidadeSolicitante" not in recorte["gargalos"][0]
    # ORTOPEDIA (AGUARDANDO_CONFIRMACAO, 10 h) + CARDIOLOGIA (RECEBIDA, 5 h e
    # AGUARDANDO_CONTATO, 2 h), agregadas por etapa e ordenadas pela espera.
    assert [item["etapa"] for item in recorte["gargalos"]] == [
        "AGUARDANDO_CONFIRMACAO",
        "RECEBIDA",
        "AGUARDANDO_CONTATO",
    ]
    assert sum(item["quantidade"] for item in recorte["gargalos"]) == 3

    # NEUROLOGIA só tem solicitações finalizadas: nenhum gargalo pendente.
    neuro = painel_client.get(
        "/api/painel/indicadores",
        headers=headers,
        params={"unidadeSolicitante": "NEUROLOGIA"},
    ).json()
    assert neuro["gargalos"] == []


def test_indicadores_exige_token(painel_client):
    """A rota é default-private: sem JWT a resposta é 401."""
    assert painel_client.get("/api/painel/indicadores").status_code == 401


def test_indicadores_bloqueia_perfil_sem_permissao(painel_client):
    """Grupo fora de CHEFIA/AREA_GESTORA/ADMIN_TI recebe 403."""
    token = auth_handler.create_access_token(
        {"username": "operador", "groups": ["Users"]}
    )
    resposta = painel_client.get(
        "/api/painel/indicadores", headers=_headers(token)
    )
    assert resposta.status_code == 403
    assert "detail" in resposta.json()
