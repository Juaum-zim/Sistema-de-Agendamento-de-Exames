"""
Routers da Gestão de Agendamentos (v0.7.0)
==========================================
Todos os roteadores declaram JWT no nível do `APIRouter` (default-private) e
reforçam RBAC no backend. O grupo `GLO-SEC-HCPE-SETISD` do usuário mock
`admin/admin` tem acesso equivalente a ADMIN_TI em todas as rotas.
"""

from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth.auth import auth_handler
from ..controllers import agendamento_controller as controller
from ..dependencies import get_slot_provider
from ..providers.interfaces.slot_provider_interface import SlotProviderInterface
from ..resources.database import get_app_db_session

# Perfis locais do framework + grupos corporativos mapeados para ADMIN_TI.
GRUPOS_LEITURA = {
    "OPERADOR",
    "CHEFIA",
    "AREA_GESTORA",
    "ADMIN_TI",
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
    """Permite consultas a operação, chefia, gestão, TI e admin."""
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
fila_router = APIRouter(
    prefix="/api",
    tags=["Fila de Marcação"],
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


class ContatoEfetuadoPayload(BaseModel):
    """Contato efetuado: aguardando contato → aguardando confirmação."""

    dataContato: str = Field(min_length=1)
    autor: str = Field(min_length=1)


class AceitarConfirmacaoPayload(BaseModel):
    """Aceite: aguardando confirmação → agendado."""

    observacao: Optional[str] = None
    autor: str = Field(min_length=1)


class RecusarConfirmacaoPayload(BaseModel):
    """Recusa: aguardando confirmação → aguardando reagendamento."""

    observacao: Optional[str] = None
    autor: str = Field(min_length=1)


class WhatsAppEnvioPayload(BaseModel):
    """Registro do envio de mensagem montada no WhatsApp (wa.me)."""

    operador: str = Field(min_length=1)
    observacao: Optional[str] = None


class SemRespostaPayload(BaseModel):
    """Sem resposta: aguardando confirmação → aguardando reagendamento."""

    observacao: Optional[str] = None
    autor: str = Field(min_length=1)


class ReagendadoPayload(BaseModel):
    """Reagendado: aguardando reagendamento ou agendado → aguardando contato."""

    autor: str = Field(min_length=1)


class CancelarRequisicaoPayload(BaseModel):
    """Cancelar requisição: qualquer status exceto cancelado → recebida."""

    motivo: str = Field(min_length=1)
    autor: str = Field(min_length=1)


class MarcacaoRealizadaPayload(BaseModel):
    """Marcação realizada: recebida → aguardando contato."""

    autor: str = Field(min_length=1)


class CorrigirValidarPayload(BaseModel):
    """Corrigir e validar: pendente de correção → aguardando contato."""

    justificativa: str = Field(min_length=1)
    autor: str = Field(min_length=1)


class DesfazerAcaoPayload(BaseModel):
    """Desfazer a última ação da fila."""

    autor: str = Field(min_length=1)


@solicitacoes_router.get("/{solicitacao_id}")
async def obter_solicitacao(
    solicitacao_id: str,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_leitura),
):
    """Retorna o detalhe completo de uma solicitação."""
    return await controller.obter_solicitacao(db, solicitacao_id=solicitacao_id)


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


@solicitacoes_router.post(
    "/{solicitacao_id}/whatsapp-envio", status_code=status.HTTP_201_CREATED
)
async def registrar_envio_whatsapp(
    solicitacao_id: str,
    payload: WhatsAppEnvioPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Registra envio de mensagem via WhatsApp após validação e move para AGUARDANDO_CONFIRMACAO."""
    return await controller.registrar_envio_whatsapp(
        db,
        solicitacao_id=solicitacao_id,
        operador=payload.operador,
        observacao=payload.observacao,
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


@solicitacoes_router.post("/{solicitacao_id}/marcacao-realizada")
async def marcacao_realizada(
    solicitacao_id: str,
    payload: MarcacaoRealizadaPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Marcação realizada: RECEBIDA → AGUARDANDO_CONTATO."""
    return await controller.marcacao_realizada(
        db,
        solicitacao_id=solicitacao_id,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/corrigir-validar")
async def corrigir_validar(
    solicitacao_id: str,
    payload: CorrigirValidarPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Corrigir e Validar: PENDENTE_CORRECAO → AGUARDANDO_CONTATO."""
    return await controller.corrigir_validar(
        db,
        solicitacao_id=solicitacao_id,
        justificativa=payload.justificativa,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/contato-efetuado")
async def contato_efetuado(
    solicitacao_id: str,
    payload: ContatoEfetuadoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Contato efetuado: AGUARDANDO_CONTATO → AGUARDANDO_CONFIRMACAO."""
    return await controller.contato_efetuado(
        db,
        solicitacao_id=solicitacao_id,
        data_contato=payload.dataContato,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/aceite")
async def aceitar_confirmacao(
    solicitacao_id: str,
    payload: AceitarConfirmacaoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Aceite: AGUARDANDO_CONFIRMACAO → AGENDADA."""
    return await controller.aceitar_confirmacao(
        db,
        solicitacao_id=solicitacao_id,
        observacao=payload.observacao,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/recusa")
async def recusar_confirmacao(
    solicitacao_id: str,
    payload: RecusarConfirmacaoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Recusa: AGUARDANDO_CONFIRMACAO → AGUARDANDO_REAGENDAMENTO."""
    return await controller.recusar_confirmacao(
        db,
        solicitacao_id=solicitacao_id,
        observacao=payload.observacao,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/sem-resposta")
async def sem_resposta(
    solicitacao_id: str,
    payload: SemRespostaPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Sem resposta: AGUARDANDO_CONFIRMACAO → AGUARDANDO_REAGENDAMENTO."""
    return await controller.sem_resposta(
        db,
        solicitacao_id=solicitacao_id,
        observacao=payload.observacao,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/reagendado")
async def reagendado_da_fila(
    solicitacao_id: str,
    payload: ReagendadoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Reagendado: AGUARDANDO_REAGENDAMENTO/AGENDADA → AGUARDANDO_CONTATO."""
    return await controller.reagendado_da_fila(
        db,
        solicitacao_id=solicitacao_id,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/cancelar-requisicao")
async def cancelar_requisicao(
    solicitacao_id: str,
    payload: CancelarRequisicaoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Cancelar requisição: qualquer status exceto CANCELADA → RECEBIDA."""
    return await controller.cancelar_requisicao(
        db,
        solicitacao_id=solicitacao_id,
        motivo=payload.motivo,
        autor=payload.autor,
        ip=_ip(request),
    )


@solicitacoes_router.post("/{solicitacao_id}/desfazer")
async def desfazer_acao(
    solicitacao_id: str,
    payload: DesfazerAcaoPayload,
    request: Request,
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_escrita),
):
    """Desfaz a última ação registrada para a solicitação."""
    return await controller.desfazer_ultima_acao(
        db,
        solicitacao_id=solicitacao_id,
        autor=payload.autor,
        ip=_ip(request),
    )


@fila_router.get("/fila")
async def listar_fila(
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_leitura),
    busca: Optional[str] = Query(None),
    status_filtro: Optional[str] = Query(None, alias="status"),
    tipoExame: Optional[str] = Query(None),
    unidadeSolicitante: Optional[str] = Query(None),
    periodo: Optional[str] = Query(None),
    pagina: int = Query(1, ge=1),
    porPagina: int = Query(20, ge=1, le=500),
):
    """Lista a fila de marcação de forma paginada."""
    return await controller.listar_fila(
        db,
        busca=busca,
        status_filtro=status_filtro,
        tipo_exame=tipoExame,
        unidade_solicitante=unidadeSolicitante,
        periodo=periodo,
        pagina=pagina,
        por_pagina=porPagina,
    )


@fila_router.get("/fila/resumo")
async def resumo_fila(
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_leitura),
    busca: Optional[str] = Query(None),
    status_filtro: Optional[str] = Query(None, alias="status"),
    tipoExame: Optional[str] = Query(None),
    unidadeSolicitante: Optional[str] = Query(None),
    periodo: Optional[str] = Query(None),
):
    """Conta os itens da fila por valor de cada filtro, para exibir nos selects."""
    return await controller.resumo_fila(
        db,
        busca=busca,
        status_filtro=status_filtro,
        tipo_exame=tipoExame,
        unidade_solicitante=unidadeSolicitante,
        periodo=periodo,
    )
