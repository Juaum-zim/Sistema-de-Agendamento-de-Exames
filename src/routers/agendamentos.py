"""
Routers da Gestão de Agendamentos (v0.7.0)
==========================================
Todos os roteadores declaram JWT no nível do `APIRouter` (default-private) e
reforçam RBAC no backend. O grupo `GLO-SEC-HCPE-SETISD` do usuário mock
`admin/admin` tem acesso equivalente a ADMIN_TI em todas as rotas.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth.auth import auth_handler
from ..controllers import agendamento_controller as controller
from ..dependencies import get_slot_provider
from ..helpers.string_helper import parse_datetime
from ..models.forms_integration import Solicitacao
from ..providers.interfaces.slot_provider_interface import SlotProviderInterface
from ..resources.database import get_app_db_session

# Perfis locais do framework + grupos corporativos mapeados para ADMIN_TI.
GRUPOS_LEITURA = {
    "OPERADOR",
    "CHEFIA",
    "AREA_GESTORA",
    "ADMIN_TI",
    "COORDENACAO",
    "GLO-SEC-HCPE-SETISD",
}
GRUPOS_ESCRITA = {
    "OPERADOR",
    "CHEFIA",
    "AREA_GESTORA",
    "ADMIN_TI",
    "GLO-SEC-HCPE-SETISD",
}


def _grupos(current_user: dict) -> set[str]:
    """Lê perfis/grupos do token, aceitando `groups`, `perfis` e `profiles`."""
    valores = set(current_user.get("groups") or [])
    valores.update(current_user.get("perfis") or [])
    valores.update(current_user.get("profiles") or [])
    return {str(valor) for valor in valores}


async def verificar_leitura(current_user: dict = Depends(auth_handler.decode_token)) -> dict:
    """Permite consultas a operação, chefia, gestão, TI, coordenação e admin."""
    if not (_grupos(current_user) & GRUPOS_LEITURA):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Perfil sem permissão para consultar solicitações.",
        )
    return current_user


async def verificar_escrita(current_user: dict = Depends(auth_handler.decode_token)) -> dict:
    """Permite mutações somente a operação, chefia, gestão, TI e admin."""
    if not (_grupos(current_user) & GRUPOS_ESCRITA):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Perfil sem permissão para alterar solicitações.",
        )
    return current_user


def _ip(request: Request) -> Optional[str]:
    """Obtém o IP de origem para a auditoria."""
    return request.client.host if request.client else None


router = APIRouter(
    prefix="/api/agendamentos",
    tags=["Agendamentos"],
    dependencies=[Depends(auth_handler.decode_token)],
)
solicitacoes_router = APIRouter(
    prefix="/api/solicitacoes",
    tags=["Agendamentos — Solicitações"],
    dependencies=[Depends(auth_handler.decode_token)],
)


class ValidacaoPayload(BaseModel):
    """Justificativas opcionais das divergências tratadas."""

    justificativas: Optional[Dict[str, str]] = None


class ContatoPayload(BaseModel):
    """Registro do retorno do contato com o paciente."""

    canal: str = Field(min_length=1)
    resultado: str = Field(min_length=1)
    observacao: Optional[str] = None
    operador: str = Field(min_length=1)


class AgendarDaFilaPayload(BaseModel):
    """Agendamento a partir da fila de marcação."""

    slotId: str = Field(min_length=1)
    autor: str = Field(min_length=1)


class CancelarDaFilaPayload(BaseModel):
    """Cancelamento a partir da fila de marcação."""

    justificativa: str = Field(min_length=1)
    autor: str = Field(min_length=1)


class ReagendarDaFilaPayload(BaseModel):
    """Reagendamento a partir da fila de marcação."""

    slotId: str = Field(min_length=1)
    justificativa: str = Field(min_length=1)
    autor: str = Field(min_length=1)


@solicitacoes_router.post("/{solicitacao_id}/validacao")
async def validar_solicitacao(
    solicitacao_id: str,
    payload: ValidacaoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Trata divergências e prepara a solicitação para contato (RN-04)."""
    return await controller.validar_divergencias(
        db,
        solicitacao_id=solicitacao_id,
        justificativas=payload.justificativas,
        autor=str(current_user.get("username") or "operador"),
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/contatos", status_code=status.HTTP_201_CREATED)
async def registrar_contato_paciente(
    solicitacao_id: str,
    payload: ContatoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Registra aceite/recusa/sem resposta para evitar contatos duplicados."""
    return await controller.registrar_contato(
        db,
        solicitacao_id=solicitacao_id,
        canal=payload.canal,
        resultado=payload.resultado,
        observacao=payload.observacao,
        operador=payload.operador,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/agendar")
async def agendar_da_fila(
    solicitacao_id: str,
    payload: AgendarDaFilaPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    provider: SlotProviderInterface = Depends(get_slot_provider),
    current_user: dict = Depends(verificar_escrita),
):
    """Efetiva o agendamento a partir da fila (solicitação → AGUARDANDO_CONTATO)."""
    return await controller.agendar_da_fila(
        db,
        provider,
        solicitacao_id=solicitacao_id,
        slot_id=payload.slotId,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/cancelar")
async def cancelar_da_fila(
    solicitacao_id: str,
    payload: CancelarDaFilaPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    provider: SlotProviderInterface = Depends(get_slot_provider),
    current_user: dict = Depends(verificar_escrita),
):
    """Cancela o agendamento e devolve a solicitação para RECEBIDA."""
    return await controller.cancelar_da_fila(
        db,
        provider,
        solicitacao_id=solicitacao_id,
        justificativa=payload.justificativa,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/reagendar")
async def reagendar_da_fila(
    solicitacao_id: str,
    payload: ReagendarDaFilaPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    provider: SlotProviderInterface = Depends(get_slot_provider),
    current_user: dict = Depends(verificar_escrita),
):
    """Reagenda a solicitação mantendo o status AGENDADA."""
    return await controller.reagendar_da_fila(
        db,
        provider,
        solicitacao_id=solicitacao_id,
        slot_id=payload.slotId,
        justificativa=payload.justificativa,
        autor=payload.autor,
        ip=_ip(request),
    )


@router.get("/fila")
async def listar_fila(
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_leitura),
    ip: Optional[str] = None,
):
    """Lista a fila de marcação, aplicando a verificação automática de não confirmação (24h)."""
    await controller.verificar_e_atualizar_nao_confirmados(db, ip)
    solicitacoes = await db.scalars(
        select(Solicitacao).where(
            Solicitacao.deleted_at.is_(None),
        )
        .order_by(Solicitacao.pontuacao.desc(), Solicitacao.recebida_em)
    )
    return [
        {
            "id": s.id,
            "protocolo": s.protocolo,
            "prontuario": s.prontuario,
            "pacienteNome": s.paciente_nome,
            "setorSolicitante": s.setor_solicitante,
            "exame": s.exame,
            "status": s.status,
            "pontuacao": s.pontuacao,
            "prioridade": s.prioridade,
            "recebidaEm": para_iso(s.recebida_em),
        }
        for s in solicitacoes.all()
    ]
