"""
Controller de Gestão de Agendamentos (v0.7.0)
============================================
Centraliza as regras de negócio: pré-condições (RN-04/RN-07), conflito de
paciente (RN-05), capacidade local, cancelamento/remarcação com justificativa,
busca segura de pacientes, sugestão automática de vagas, simulação de propostas
pendentes de confirmação, movimento de propostas por arrastar e soltar e
administração de vagas (inclusive remoção e cópia semanal) com auditoria
`CONFIGURACAO`.

A pontuação da sugestão é 0..100 com pesos configuráveis. A distância é apenas
desempate (10 pontos no máximo) e nunca supera a prioridade clínica (35 pontos).
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..helpers.audit_helper import registrar_auditoria
from ..helpers.crypto_helper import to_dict_seguro
from ..helpers.string_helper import parse_datetime
from ..models.agendamento import AgendaSlot, Agendamento, ContatoPaciente, PacienteEndereco
from ..models.audit_log import AuditLog
from ..models.forms_integration import (
    Alerta,
    Divergencia,
    Solicitacao,
    SolicitacaoItemExame,
)
from ..providers.interfaces.distance_provider_interface import DistanceProviderInterface
from ..providers.interfaces.slot_provider_interface import SlotProviderInterface
from ..providers.implementations.slot_provider import (
    para_iso,
    para_utc_aware,
    para_utc_naive,
)

STATUS_SLOT = {"DISPONIVEL", "LOTADO", "ENCERRADO"}
RESULTADOS_CONTATO = {"ACEITE", "RECUSA", "SEM_RESPOSTA"}
RESULTADO_MENSAGEM_ENVIADA = "MENSAGEM_ENVIADA"
STATUS_RECEBIDA = "RECEBIDA"
STATUS_PENDENTE_CORRECAO = "PENDENTE_CORRECAO"
STATUS_AGUARDANDO_CONTATO = "AGUARDANDO_CONTATO"
STATUS_AGUARDANDO_CONFIRMACAO = "AGUARDANDO_CONFIRMACAO"
STATUS_AGUARDANDO_REAGENDAMENTO = "AGUARDANDO_REAGENDAMENTO"
STATUS_AGENDADA = "AGENDADA"
STATUS_CANCELADA = "CANCELADA"
# Estados já corrigidos e validados que permitem envio de mensagem via WhatsApp.
STATUS_PERMITIDOS_WHATSAPP = {
    STATUS_AGUARDANDO_CONTATO,
    STATUS_AGUARDANDO_CONFIRMACAO,
    STATUS_AGUARDANDO_REAGENDAMENTO,
}
# Estados que permitem criar ou remarcar uma proposta/agendamento.
STATUS_AGENDAVEIS = {
    STATUS_AGUARDANDO_CONTATO,
    STATUS_AGUARDANDO_CONFIRMACAO,
    STATUS_AGUARDANDO_REAGENDAMENTO,
}
# Propostas e agendamentos ativos ocupam vaga e bloqueiam choque de paciente.
STATUS_OCUPANTES = {"ATIVO", "PROPOSTO"}
# Status que permitem cancelamento da fila de marcação.
STATUS_CANCELÁVEIS = {
    STATUS_AGUARDANDO_CONFIRMACAO,
    STATUS_AGUARDANDO_REAGENDAMENTO,
    STATUS_AGENDADA,
}


def _agora() -> datetime:
    """Retorna datetime UTC atual."""
    return datetime.now(timezone.utc)


def _erro(codigo: int, mensagem: str) -> HTTPException:
    """Padroniza erros no formato `{"detail": "..."}` do framework."""
    return HTTPException(status_code=codigo, detail=mensagem)


def _json_itens(valor: Optional[str]) -> List[Dict[str, Any]]:
    """Desserializa `itens_exame` sem falhar com dados legados."""
    if not valor:
        return []
    try:
        itens = json.loads(valor)
    except (TypeError, ValueError):
        return []
    return [item for item in itens if isinstance(item, dict)] if isinstance(itens, list) else []


async def _buscar_solicitacao(db: AsyncSession, solicitacao_id: str) -> Solicitacao:
    """Localiza uma solicitação ativa ou responde 404."""
    solicitacao = await db.scalar(
        select(Solicitacao).where(
            Solicitacao.id == solicitacao_id, Solicitacao.deleted_at.is_(None)
        )
    )
    if not solicitacao:
        raise _erro(status.HTTP_404_NOT_FOUND, "Solicitação não encontrada.")
    return solicitacao


async def _buscar_agendamento(db: AsyncSession, agendamento_id: str) -> Agendamento:
    """Localiza um agendamento ativo ou responde 404."""
    agendamento = await db.scalar(
        select(Agendamento).where(
            Agendamento.id == agendamento_id, Agendamento.deleted_at.is_(None)
        )
    )
    if not agendamento:
        raise _erro(status.HTTP_404_NOT_FOUND, "Agendamento não encontrado.")
    return agendamento


async def _divergencias_ativas(db: AsyncSession, solicitacao_id: str) -> List[Divergencia]:
    """Lista divergências ainda não tratadas (RN-04)."""
    return list(
        (
            await db.scalars(
                select(Divergencia).where(
                    Divergencia.solicitacao_id == solicitacao_id,
                    Divergencia.deleted_at.is_(None),
                    or_(Divergencia.tratada.is_(False), Divergencia.tratada.is_(None)),
                )
            )
        ).all()
    )


async def _tem_aceite(db: AsyncSession, solicitacao_id: str) -> bool:
    """Verifica se existe pelo menos um contato com resultado ACEITE (RN-07)."""
    contato = await db.scalar(
        select(ContatoPaciente.id).where(
            ContatoPaciente.solicitacao_id == solicitacao_id,
            ContatoPaciente.resultado == "ACEITE",
            ContatoPaciente.deleted_at.is_(None),
        )
    )
    return contato is not None


async def _verificar_precondicoes(
    db: AsyncSession, solicitacao: Solicitacao, *, permitir_agendada: bool = False
) -> None:
    """Aplica RN-04/RN-07 antes de criar ou remarcar um agendamento."""
    permitidos = set(STATUS_AGENDAVEIS)
    if permitir_agendada:
        permitidos.add(STATUS_AGENDADA)
    if solicitacao.status not in permitidos:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A solicitação precisa estar aguardando contato, confirmação ou "
            "reagendamento para ser agendada.",
        )
    if await _divergencias_ativas(db, solicitacao.id):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Existem divergências não tratadas; valide a solicitação antes de agendar.",
        )
    if not await _tem_aceite(db, solicitacao.id):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "É necessário registrar um contato com ACEITE do paciente antes de agendar.",
        )


async def _slot_disponivel(
    provider: SlotProviderInterface, slot_id: str
) -> Dict[str, Any]:
    """Obtém a vaga e bloqueia vagas encerradas, esgotadas ou no passado."""
    slot = await provider.obter(slot_id)
    if not slot:
        raise _erro(status.HTTP_404_NOT_FOUND, "Vaga não encontrada.")
    if slot["status"] == "ENCERRADO":
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "A vaga está encerrada.")
    if para_utc_aware(parse_datetime(slot["inicio"])) < _agora():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Não é possível agendar em uma vaga passada.",
        )
    if slot["livres"] <= 0:
        raise _erro(status.HTTP_409_CONFLICT, "Vaga esgotada para este horário.")
    return slot


async def _conflito_paciente(
    db: AsyncSession,
    paciente_chave: str,
    inicio: datetime,
    fim: datetime,
    *,
    ignorar_agendamento_id: Optional[str] = None,
) -> bool:
    """Bloqueia agendamentos ATIVOS/PROPOSTOS sobrepostos do mesmo paciente (RN-05)."""
    if not paciente_chave:
        return False
    linhas = (
        await db.execute(
            select(Agendamento.id, AgendaSlot.inicio, AgendaSlot.fim)
            .join(AgendaSlot, Agendamento.slot_id == AgendaSlot.id)
            .where(
                Agendamento.paciente_chave == paciente_chave,
                Agendamento.status.in_(STATUS_OCUPANTES),
                Agendamento.deleted_at.is_(None),
            )
        )
    ).all()
    inicio_alvo = para_utc_aware(inicio)
    fim_alvo = para_utc_aware(fim)
    for ag_id, slot_inicio, slot_fim in linhas:
        if ignorar_agendamento_id and ag_id == ignorar_agendamento_id:
            continue
        if inicio_alvo < para_utc_aware(slot_fim) and para_utc_aware(slot_inicio) < fim_alvo:
            return True
    return False


async def _agendamento_para_dict(
    db: AsyncSession,
    agendamento: Agendamento,
    provider: SlotProviderInterface,
) -> Dict[str, Any]:
    """Converte um agendamento para o DTO `Agendamento` do contrato HTTP."""
    solicitacao = await db.scalar(
        select(Solicitacao).where(Solicitacao.id == agendamento.solicitacao_id)
    )
    slot = await provider.obter(agendamento.slot_id)
    return {
        "id": agendamento.id,
        "solicitacaoId": agendamento.solicitacao_id,
        "protocolo": solicitacao.protocolo if solicitacao else "",
        "pacienteChave": agendamento.paciente_chave or (solicitacao.paciente_chave if solicitacao else ""),
        "pacienteNome": solicitacao.paciente_nome if solicitacao else "",
        "prontuario": solicitacao.prontuario if solicitacao else "",
        "unidade": slot["unidade"] if slot else (solicitacao.setor_solicitante if solicitacao else ""),
        "exame": slot["nomeExame"] if slot else (solicitacao.exame if solicitacao else ""),
        "slotId": agendamento.slot_id,
        "dataHora": slot["inicio"] if slot else para_iso(agendamento.criado_em),
        "status": agendamento.status,
        "confirmadoPor": agendamento.autor,
        "criadoEm": para_iso(agendamento.criado_em),
        "justificativa": agendamento.justificativa,
    }


def _proposta_para_fila(
    solicitacao: Solicitacao, agendamento: Dict[str, Any]
) -> Dict[str, Any]:
    """Converte uma proposta em linha da fila, sem PHI nem endereço.

    Os campos de prioridade e tempo na fila são os mesmos usados por `/fila`,
    para que a simulação seja apresentada no formato da fila de marcação.
    """
    nomes = [
        str(item.get("nomeExame") or item.get("nome_exame") or "").strip()
        for item in _json_itens(solicitacao.itens_exame)
    ]
    exames = ", ".join(nome for nome in nomes if nome) or solicitacao.exame or ""
    horas_na_fila = 0
    if solicitacao.recebida_em:
        horas_na_fila = max(
            0, int((_agora() - para_utc_aware(solicitacao.recebida_em)).total_seconds() // 3600)
        )
    return {
        "agendamentoId": agendamento["id"],
        "solicitacaoId": solicitacao.id,
        "protocolo": agendamento.get("protocolo") or solicitacao.protocolo,
        "pacienteNome": agendamento.get("pacienteNome") or solicitacao.paciente_nome,
        "prontuario": agendamento.get("prontuario") or solicitacao.prontuario,
        "prioridade": solicitacao.prioridade or "BAIXA",
        "pontuacao": int(solicitacao.pontuacao or 0),
        "unidadeSolicitante": solicitacao.setor_solicitante or "",
        "exames": exames,
        "status": agendamento.get("status") or "PROPOSTO",
        "statusSolicitacao": solicitacao.status,
        "dataHora": agendamento.get("dataHora") or "",
        "unidade": agendamento.get("unidade") or "",
        "nomeExame": agendamento.get("exame") or "",
        "recebidaEm": para_iso(solicitacao.recebida_em),
        "tempoNaFilaHoras": horas_na_fila,
    }


def _ordenar_fila_propostas(propostas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ordena propostas por prioridade, espera e protocolo."""
    return sorted(
        propostas,
        key=lambda item: (
            -int(item["pontuacao"]), item["recebidaEm"] or "", item["protocolo"] or ""
        ),
    )


async def _auditar(
    db: AsyncSession,
    *,
    usuario: str,
    categoria: str,
    acao: str,
    recurso: str,
    anteriores: Optional[Dict[str, Any]],
    novos: Optional[Dict[str, Any]],
    ip: Optional[str],
) -> None:
    """Registra auditoria com estado anterior/posterior, IP e categoria.

    `registrar_auditoria()` confirma a transação: as mutações da vaga e do
    agendamento são gravadas no mesmo commit do log de auditoria.
    """
    await registrar_auditoria(
        db=db,
        usuario=usuario or "sistema",
        categoria=categoria,
        acao=acao,
        recurso=recurso,
        dados_anteriores=to_dict_seguro(anteriores) if anteriores else None,
        dados_novos=to_dict_seguro(novos) if novos else None,
        ip_origem=ip,
    )


# ---------------------------------------------------------------------------
# Administração de vagas locais
# ---------------------------------------------------------------------------

def _validar_dados_slot(dados: Dict[str, Any], *, parcial: bool = False) -> None:
    """Valida os campos obrigatórios/coerentes de uma vaga."""
    if not parcial:
        for campo in ("unidade", "inicio", "fim", "capacidade"):
            valor = dados.get(campo)
            if valor is None or (isinstance(valor, str) and not valor.strip()):
                raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Campo '{campo}' é obrigatório.")
    if not dados:
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "Informe ao menos um campo para atualizar.")
    if "capacidade" in dados and dados["capacidade"] is not None:
        try:
            if int(dados["capacidade"]) < 1:
                raise ValueError
        except (TypeError, ValueError):
            raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "Capacidade deve ser um inteiro positivo.")
    if "situacao" in dados and dados["situacao"] is not None:
        if str(dados["situacao"]).upper() not in STATUS_SLOT:
            raise _erro(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Situação deve ser DISPONIVEL, LOTADO ou ENCERRADO.",
            )
    inicio = dados.get("inicio")
    fim = dados.get("fim")
    if inicio is not None and fim is not None and para_utc_aware(
        parse_datetime(fim)
    ) <= para_utc_aware(parse_datetime(inicio)):
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "O fim da vaga deve ser posterior ao início.")


async def criar_slot(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    dados: Dict[str, Any],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Cria uma vaga local e registra auditoria CONFIGURACAO."""
    _validar_dados_slot(dados)
    slot = await provider.criar(dados)
    await _auditar(
        db,
        usuario=autor,
        categoria="CONFIGURACAO",
        acao="CRIAR_SLOT_AGENDA",
        recurso=f"agenda-slot:{slot['id']}",
        anteriores=None,
        novos=slot,
        ip=ip,
    )
    return slot


async def atualizar_slot(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    slot_id: str,
    dados: Dict[str, Any],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Atualiza uma vaga local e registra auditoria CONFIGURACAO."""
    _validar_dados_slot(dados, parcial=True)
    anterior = await provider.obter(slot_id)
    if not anterior:
        raise _erro(status.HTTP_404_NOT_FOUND, "Vaga não encontrada.")
    if dados.get("capacidade") is not None and int(dados["capacidade"]) < int(
        anterior.get("ocupadas") or 0
    ):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A capacidade não pode ficar abaixo das vagas já ocupadas.",
        )
    atualizado = await provider.atualizar(slot_id, dados)
    if not atualizado:
        raise _erro(status.HTTP_404_NOT_FOUND, "Vaga não encontrada.")
    await _auditar(
        db,
        usuario=autor,
        categoria="CONFIGURACAO",
        acao="ATUALIZAR_SLOT_AGENDA",
        recurso=f"agenda-slot:{slot_id}",
        anteriores=anterior,
        novos=atualizado,
        ip=ip,
    )
    return atualizado


async def remover_slot(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    slot_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Remove uma vaga vazia por soft delete e registra auditoria CONFIGURACAO."""
    anterior = await provider.obter(slot_id)
    if not anterior:
        raise _erro(status.HTTP_404_NOT_FOUND, "Vaga não encontrada.")
    if int(anterior.get("ocupadas") or 0) > 0:
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Não é possível remover uma vaga com agendamentos ativos ou propostas.",
        )
    removido = await provider.remover(slot_id)
    if not removido:
        raise _erro(status.HTTP_404_NOT_FOUND, "Vaga não encontrada.")
    await _auditar(
        db,
        usuario=autor,
        categoria="CONFIGURACAO",
        acao="REMOVER_SLOT_AGENDA",
        recurso=f"agenda-slot:{slot_id}",
        anteriores=anterior,
        novos=None,
        ip=ip,
    )
    return removido


def _inicio_semana(valor: Any, campo: str) -> datetime:
    """Interpreta uma data/ISO e devolve a segunda-feira da semana em UTC."""
    try:
        data = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Campo '{campo}' deve ser uma data ISO.")
    if data.tzinfo is None:
        data = data.replace(tzinfo=timezone.utc)
    inicio = data - timedelta(days=data.weekday())
    return inicio.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def _chave_vaga(slot: Dict[str, Any]) -> tuple[str, str, datetime]:
    """Chave de identificação de uma vaga para evitar duplicatas na cópia."""
    return (
        str(slot.get("unidade") or ""),
        str(slot.get("codigoExame") or ""),
        para_utc_aware(parse_datetime(slot.get("inicio"))),
    )


async def copiar_semana(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    origem: str,
    destino: str,
    codigo_exame: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Copia vagas de uma semana para outra preservando dia, horário e capacidade.

    A operação é idempotente: vagas já existentes na semana de destino (mesma
    unidade, exame e horário) são ignoradas. Toda a operação é auditada como
    `CONFIGURACAO` em um único registro, com as vagas criadas no estado novo.
    """
    inicio = _inicio_semana(origem, "origem")
    alvo = _inicio_semana(destino, "destino")
    if inicio == alvo:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A semana de destino deve ser diferente da semana de origem.",
        )

    deslocamento = alvo - inicio
    fim_consulta = max(inicio, alvo) + timedelta(days=7)
    existentes = await provider.listar(de=inicio, ate=fim_consulta)
    filtro_exame = str(codigo_exame or "").strip()
    candidatas = [
        slot for slot in existentes
        if _inicio_semana(slot.get("inicio"), "inicio") == inicio
        and (not filtro_exame or str(slot.get("codigoExame") or "") == filtro_exame)
    ]
    if not candidatas:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Não há vagas para copiar na semana de origem.",
        )

    chaves = {_chave_vaga(slot) for slot in existentes}
    criadas: List[Dict[str, Any]] = []
    ignoradas: List[Dict[str, str]] = []
    for slot in candidatas:
        novo_inicio = para_iso(parse_datetime(slot["inicio"]) + deslocamento)
        novo_fim = para_iso(parse_datetime(slot["fim"]) + deslocamento)
        copia = {
            "unidade": slot["unidade"],
            "codigoExame": slot.get("codigoExame") or "",
            "nomeExame": slot.get("nomeExame") or "",
            "inicio": novo_inicio,
            "fim": novo_fim,
            "capacidade": slot["capacidade"],
            "situacao": slot.get("status") or "DISPONIVEL",
        }
        chave = _chave_vaga(copia)
        if chave in chaves:
            ignoradas.append({"id": str(slot["id"]), "inicio": novo_inicio or ""})
            continue
        criada = await provider.criar(copia)
        chaves.add(chave)
        criadas.append(criada)

    await _auditar(
        db,
        usuario=autor,
        categoria="CONFIGURACAO",
        acao="COPIAR_SEMANA_SLOT_AGENDA",
        recurso=f"agenda-slot-semana:{alvo.date().isoformat()}",
        anteriores={
            "origem": inicio.date().isoformat(),
            "destino": alvo.date().isoformat(),
            "codigoExame": filtro_exame,
            "candidatas": len(candidatas),
        },
        novos={
            "origem": inicio.date().isoformat(),
            "destino": alvo.date().isoformat(),
            "criadas": [str(slot["id"]) for slot in criadas],
            "ignoradas": ignoradas,
        },
        ip=ip,
    )
    return {
        "origem": inicio.date().isoformat(),
        "destino": alvo.date().isoformat(),
        "codigoExame": filtro_exame,
        "criadas": criadas,
        "ignoradas": len(ignoradas),
        "total": len(candidatas),
    }


# ---------------------------------------------------------------------------
# Solicitações: validação e contato do paciente
# ---------------------------------------------------------------------------

async def validar_divergencias(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    justificativas: Optional[Dict[str, str]],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Trata divergências ativas e movesolicitação para AGUARDANDO_CONTATO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    divergencias = await _divergencias_ativas(db, solicitacao_id)
    mapa = justificativas or {}
    antes = {
        "status": solicitacao.status,
        "divergenciasAtivas": len(divergencias),
    }
    for divergencia in divergencias:
        divergencia.tratada = True
        divergencia.justificativa = str(
            mapa.get(str(divergencia.id))
            or mapa.get(divergencia.campo)
            or "Divergência validada pelo operador"
        )
    solicitacao.status = STATUS_AGUARDANDO_CONTATO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="VALIDAR_DIVERGENCIAS",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores=antes,
        novos={
            "status": solicitacao.status,
            "divergenciasTratadas": len(divergencias),
            "justificativasInformadas": sorted(str(chave) for chave in mapa),
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
        "divergenciasTratadas": len(divergencias),
    }


async def registrar_envio_whatsapp(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    operador: str,
    observacao: Optional[str],
    ip: Optional[str],
) -> Dict[str, Any]:
    """Registra o envio de mensagem via WhatsApp (wa.me) após validação da solicitação.

    Só é permitido quando não há divergências pendentes (RN-04) e a solicitação já foi
    corrigida e validada. Reaproveita o status AGUARDANDO_CONFIRMACAO até o retorno
    do paciente e registra auditoria NEGOCIO_CLINICO sem expor telefone ou texto livre.
    """
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if await _divergencias_ativas(db, solicitacao.id):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Existem divergências pendentes; corrija e valide a solicitação antes de enviar a mensagem no WhatsApp.",
        )
    if solicitacao.status not in STATUS_PERMITIDOS_WHATSAPP:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A solicitação precisa estar corrigida e validada antes de enviar a mensagem no WhatsApp.",
        )

    status_anterior = solicitacao.status
    contato = ContatoPaciente(
        id=str(uuid.uuid4()),
        solicitacao_id=solicitacao_id,
        canal="WHATSAPP",
        resultado=RESULTADO_MENSAGEM_ENVIADA,
        observacao=observacao or "Mensagem montada aberta no WhatsApp (wa.me).",
        operador=operador,
        realizado_em=_agora(),
    )
    solicitacao.status = STATUS_AGUARDANDO_CONFIRMACAO
    solicitacao.atualizado_em = _agora()
    db.add(contato)
    await db.flush()

    resposta = {
        "id": contato.id,
        "solicitacaoId": solicitacao_id,
        "canal": contato.canal,
        "resultado": contato.resultado,
        "observacao": contato.observacao,
        "operador": contato.operador,
        "realizadoEm": para_iso(contato.realizado_em),
        "status": solicitacao.status,
    }
    # Telefone e texto livre não entram na auditoria (LGPD).
    await _auditar(
        db,
        usuario=operador,
        categoria="NEGOCIO_CLINICO",
        acao="ENVIAR_MENSAGEM_WHATSAPP",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"status": status_anterior},
        novos={
            "status": solicitacao.status,
            "contatoId": contato.id,
            "canal": contato.canal,
            "resultado": contato.resultado,
            "operador": contato.operador,
        },
        ip=ip,
    )
    return resposta


async def registrar_contato(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    canal: str,
    resultado: str,
    observacao: Optional[str],
    operador: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Registra aceite/recusa/sem resposta e atualiza o estado da solicitação."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status not in {
        STATUS_AGUARDANDO_CONTATO,
        STATUS_AGUARDANDO_CONFIRMACAO,
        STATUS_AGUARDANDO_REAGENDAMENTO,
    }:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Contatos só podem ser registrados enquanto a solicitação aguarda "
            "contato, confirmação ou reagendamento.",
        )
    if resultado not in RESULTADOS_CONTATO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Resultado deve ser ACEITE, RECUSA ou SEM_RESPOSTA.",
        )
    status_anterior = solicitacao.status
    contato = ContatoPaciente(
        id=str(uuid.uuid4()),
        solicitacao_id=solicitacao_id,
        canal=canal,
        resultado=resultado,
        observacao=observacao,
        operador=operador,
        realizado_em=_agora(),
    )
    solicitacao.status = (
        STATUS_AGUARDANDO_CONFIRMACAO
        if resultado == "ACEITE"
        else STATUS_AGUARDANDO_REAGENDAMENTO
    )
    solicitacao.atualizado_em = _agora()
    db.add(contato)
    await db.flush()
    resposta = {
        "id": contato.id,
        "solicitacaoId": solicitacao_id,
        "canal": contato.canal,
        "resultado": contato.resultado,
        "observacao": contato.observacao,
        "operador": contato.operador,
        "realizadoEm": para_iso(contato.realizado_em),
    }
    # A observação pode conter dados informados pelo paciente: não entra na auditoria.
    await _auditar(
        db,
        usuario=operador,
        categoria="NEGOCIO_CLINICO",
        acao="REGISTRAR_CONTATO_PACIENTE",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"status": status_anterior},
        novos={
            "status": solicitacao.status,
            "contatoId": contato.id,
            "canal": contato.canal,
            "resultado": contato.resultado,
            "operador": contato.operador,
        },
        ip=ip,
    )
    return resposta


# Operações da fila de marcação
# ---------------------------------------------------------------------------

async def agendar_da_fila(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    solicitacao_id: str,
    slot_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Efetiva o agendamento a partir da fila.

    A solicitação deve estar em RECEBIDA. Cria um agendamento ATIVO no slot
    informado e move a solicitação para AGUARDANDO_CONTATO.

    A vaga é marcada antes do contato com o paciente (RN-07), por isso este
    fluxo não exige aceite prévio; o contato e a confirmação vêm depois. As
    divergências pendentes continuam bloqueando o agendamento (RN-04).
    """
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_RECEBIDA:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações recebidas podem ser agendadas da fila.",
        )
    if await _divergencias_ativas(db, solicitacao.id):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Existem divergências não tratadas; valide a solicitação antes de agendar.",
        )
    slot = await _slot_disponivel(provider, slot_id)

    chave = solicitacao.paciente_chave or ""
    if await _conflito_paciente(
        db, chave, parse_datetime(slot["inicio"]), parse_datetime(slot["fim"])
    ):
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Já existe agendamento ativo para este paciente neste intervalo.",
        )

    agendamento = Agendamento(
        id=str(uuid.uuid4()),
        solicitacao_id=solicitacao_id,
        slot_id=slot_id,
        paciente_chave=chave,
        status="ATIVO",
        autor=autor,
        criado_em=_agora(),
    )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_CONTATO
    solicitacao.atualizado_em = _agora()
    db.add(agendamento)
    await db.flush()
    dto = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="AGENDAR_DA_FILA",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={**dto, "statusSolicitacao": solicitacao.status},
        ip=ip,
    )
    return dto


async def cancelar_da_fila(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    solicitacao_id: str,
    justificativa: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Cancela o agendamento e devolve a solicitação para RECEBIDA."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para cancelar.",
        )
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status not in STATUS_CANCELÁVEIS:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações em confirmação, não confirmadas, aguardando "
            "reagendamento ou agendadas podem ser canceladas.",
        )

    status_anterior = solicitacao.status
    solicitacao.status = STATUS_RECEBIDA
    solicitacao.atualizado_em = _agora()

    # Cancela o agendamento associado (libera a vaga).
    agendamento = await db.execute(
        select(Agendamento).where(
            Agendamento.solicitacao_id == solicitacao_id,
            Agendamento.status.in_(STATUS_OCUPANTES),
            Agendamento.deleted_at.is_(None),
        )
    )
    ag = agendamento.scalars().first()
    ag_dto = None
    if ag:
        ag_anterior = ag.status
        ag.status = "CANCELADO"
        ag.justificativa = justificativa.strip()
        ag.cancelado_em = _agora()
        ag.autor = autor
        await db.flush()
        ag_dto = await _agendamento_para_dict(db, ag, provider)

    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CANCELAR_DA_FILA",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": solicitacao.status,
            "motivo": justificativa.strip(),
            "agendamentoCancelado": ag_dto is not None,
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
        "agendamentoCancelado": ag_dto is not None,
    }


async def reagendar_da_fila(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    solicitacao_id: str,
    slot_id: str,
    justificativa: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Reagenda a solicitação mantendo o status AGENDADA."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para reagendar.",
        )
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_AGENDADA:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações agendadas podem ser reagendadas.",
        )
    slot = await _slot_disponivel(provider, slot_id)

    chave = solicitacao.paciente_chave or ""
    if await _conflito_paciente(
        db, chave, parse_datetime(slot["inicio"]), parse_datetime(slot["fim"])
    ):
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Já existe agendamento ativo para este paciente neste intervalo.",
        )

    # Busca o agendamento atual para auditoria.
    agendamento_atual = await db.execute(
        select(Agendamento).where(
            Agendamento.solicitacao_id == solicitacao_id,
            Agendamento.status == "ATIVO",
            Agendamento.deleted_at.is_(None),
        )
    )
    ag_atual = agendamento_atual.scalars().first()
    if not ag_atual:
        raise _erro(
            status.HTTP_404_NOT_FOUND,
            "Nenhum agendamento ativo encontrado para esta solicitação.",
        )

    slot_anterior_id = ag_atual.slot_id
    ag_atual.slot_id = slot_id
    ag_atual.justificativa = justificativa.strip()
    ag_atual.autor = autor
    await db.flush()
    dto = await _agendamento_para_dict(db, ag_atual, provider)

    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="REAGENDAR_DA_FILA",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={
            "statusSolicitacao": solicitacao.status,
            "slotAnterior": slot_anterior_id,
        },
        novos={
            "statusSolicitacao": solicitacao.status,
            "slotNovo": slot_id,
            "motivo": justificativa.strip(),
        },
        ip=ip,
    )
    return dto


# ---------------------------------------------------------------------------
# Novas ações da fila de marcação (por status)
# ---------------------------------------------------------------------------

STATUS_PARA_MARCACAO_REALIZADA = {"RECEBIDA"}
STATUS_PARA_CORRIGIR_VALIDAR = {"PENDENTE_CORRECAO"}
STATUS_PARA_CONTATO_EFETUADO = {"AGUARDANDO_CONTATO"}
STATUS_PARA_CONFIRMACAO_RESPOSTA = {"AGUARDANDO_CONFIRMACAO"}
STATUS_PARA_REAGENDADO = {"AGUARDANDO_REAGENDAMENTO", "AGENDADA"}
STATUS_PARA_CANCELAR_REQUISICAO = {
    STATUS_RECEBIDA,
    STATUS_PENDENTE_CORRECAO,
    STATUS_AGUARDANDO_CONTATO,
    STATUS_AGUARDANDO_CONFIRMACAO,
    STATUS_AGUARDANDO_REAGENDAMENTO,
    STATUS_AGENDADA,
}


async def marcacao_realizada(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Marcação realizada: RECEBIDA → AGUARDANDO_CONTATO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_RECEBIDA:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações recebidas podem ter marcação realizada.",
        )
    if await _divergencias_ativas(db, solicitacao.id):
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Existem divergências não tratadas; valide a solicitação antes de marcar.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_CONTATO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="MARCACAO_REALIZADA",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={"statusSolicitacao": STATUS_AGUARDANDO_CONTATO},
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def corrigir_validar(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    justificativa: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Corrigir e Validar: PENDENTE_CORRECAO → AGUARDANDO_CONTATO."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para corrigir e validar.",
        )
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_PENDENTE_CORRECAO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações pendentes de correção podem ser corrigidas e validadas.",
        )
    status_anterior = solicitacao.status
    divergencias = await _divergencias_ativas(db, solicitacao.id)
    for divergencia in divergencias:
        divergencia.tratada = True
        divergencia.justificativa = justificativa.strip()
    solicitacao.status = STATUS_AGUARDANDO_CONTATO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CORRIGIR_VALIDAR",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": STATUS_AGUARDANDO_CONTATO,
            "justificativa": justificativa.strip(),
            "divergenciasTratadas": len(divergencias),
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def contato_efetuado(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    data_contato: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Contato efetuado: AGUARDANDO_CONTATO → AGUARDANDO_CONFIRMACAO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_AGUARDANDO_CONTATO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações aguardando contato podem ter contato efetuado.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_CONFIRMACAO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CONTATO_EFETUADO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": STATUS_AGUARDANDO_CONFIRMACAO,
            "dataContato": data_contato,
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def aceitar_confirmacao(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    observacao: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Aceite: AGUARDANDO_CONFIRMACAO → AGENDADA."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_AGUARDANDO_CONFIRMACAO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações aguardando confirmação podem ser aceitas.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGENDADA
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="ACEITAR_CONFIRMACAO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": STATUS_AGENDADA,
            "observacao": observacao or "",
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def recusar_confirmacao(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    observacao: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Recusa: AGUARDANDO_CONFIRMACAO → AGUARDANDO_REAGENDAMENTO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_AGUARDANDO_CONFIRMACAO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações aguardando confirmação podem ser recusadas.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_REAGENDAMENTO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="RECUSAR_CONFIRMACAO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": STATUS_AGUARDANDO_REAGENDAMENTO,
            "observacao": observacao or "",
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def sem_resposta(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    observacao: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Sem resposta: AGUARDANDO_CONFIRMACAO → AGUARDANDO_REAGENDAMENTO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status != STATUS_AGUARDANDO_CONFIRMACAO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações aguardando confirmação podem ter sem resposta.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_REAGENDAMENTO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="SEM_RESPOSTA",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={
            "statusSolicitacao": STATUS_AGUARDANDO_REAGENDAMENTO,
            "observacao": observacao or "",
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def reagendado_da_fila(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Reagendado: AGUARDANDO_REAGENDAMENTO ou AGENDADA → AGUARDANDO_CONTATO."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status not in STATUS_PARA_REAGENDADO:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente solicitações aguardando reagendamento ou agendadas podem ser reagendadas.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGUARDANDO_CONTATO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="REAGENDADO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={"statusSolicitacao": STATUS_AGUARDANDO_CONTATO},
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


async def cancelar_requisicao(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    motivo: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Cancelar requisição: qualquer status exceto CANCELADA → RECEBIDA."""
    if not motivo or not motivo.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Motivo é obrigatório para cancelar a requisição.",
        )
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    if solicitacao.status == STATUS_CANCELADA:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Solicitações canceladas não podem ser canceladas novamente.",
        )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_RECEBIDA
    solicitacao.atualizado_em = _agora()

    # Cancela o agendamento associado (libera a vaga), preservando o estado
    # anterior na auditoria para permitir o desfazer.
    agendamento = (
        await db.scalars(
            select(Agendamento).where(
                Agendamento.solicitacao_id == solicitacao_id,
                Agendamento.status.in_(STATUS_OCUPANTES),
                Agendamento.deleted_at.is_(None),
            )
        )
    ).first()
    agendamento_anterior = None
    if agendamento:
        agendamento_anterior = {"id": agendamento.id, "status": agendamento.status}
        agendamento.status = "CANCELADO"
        agendamento.justificativa = motivo.strip()
        agendamento.cancelado_em = _agora()
        agendamento.autor = autor
        await db.flush()

    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CANCELAR_REQUISICAO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={
            "statusSolicitacao": status_anterior,
            "agendamento": agendamento_anterior,
        },
        novos={
            "statusSolicitacao": STATUS_RECEBIDA,
            "motivo": motivo.strip(),
            "agendamentoCancelado": agendamento_anterior is not None,
        },
        ip=ip,
    )
    return {
        "solicitacaoId": solicitacao_id,
        "status": solicitacao.status,
    }


# ---------------------------------------------------------------------------
# Consulta da fila
# ---------------------------------------------------------------------------

def _normalizar_itens_exame(solicitacao: Solicitacao, itens: List[Any]) -> List[Dict[str, str]]:
    """Normaliza os exames da solicitação no contrato `{codigoExame, nomeExame}`."""
    if itens:
        return [
            {"codigoExame": item.codigo_exame, "nomeExame": item.nome_exame}
            for item in itens
        ]
    return [
        {
            "codigoExame": str(item.get("codigoExame") or item.get("codigo_exame") or ""),
            "nomeExame": str(item.get("nomeExame") or item.get("nome_exame") or ""),
        }
        for item in _json_itens(solicitacao.itens_exame)
    ]


async def _solicitacao_para_dict(db: AsyncSession, solicitacao: Solicitacao) -> Dict[str, Any]:
    """Serializa a solicitação no contrato usado pela fila e pelo painel lateral."""
    itens = (
        await db.scalars(
            select(SolicitacaoItemExame).where(
                SolicitacaoItemExame.solicitacao_id == solicitacao.id,
                SolicitacaoItemExame.deleted_at.is_(None),
            )
        )
    ).all()
    divergencias = (
        await db.scalars(
            select(Divergencia).where(
                Divergencia.solicitacao_id == solicitacao.id,
                Divergencia.deleted_at.is_(None),
            )
        )
    ).all()
    alertas = (
        await db.scalars(
            select(Alerta).where(
                Alerta.solicitacao_id == solicitacao.id,
                Alerta.deleted_at.is_(None),
            )
        )
    ).all()
    contatos = (
        await db.scalars(
            select(ContatoPaciente)
            .where(
                ContatoPaciente.solicitacao_id == solicitacao.id,
                ContatoPaciente.deleted_at.is_(None),
            )
            .order_by(ContatoPaciente.realizado_em)
        )
    ).all()
    logs = (
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.recurso == f"solicitacao:{solicitacao.id}")
            .order_by(AuditLog.created_at.desc())
            .limit(100)
        )
    ).all()

    return {
        "id": solicitacao.id,
        "protocolo": solicitacao.protocolo,
        "codigoSolicitacaoAghux": solicitacao.codigo_solicitacao_aghux or "",
        "prontuario": solicitacao.prontuario or "",
        "pacienteNome": solicitacao.paciente_nome,
        "telefone": solicitacao.telefone or "",
        "cidade": solicitacao.cidade or "",
        "estado": solicitacao.estado or "",
        "exame": solicitacao.exame,
        "itensExame": _normalizar_itens_exame(solicitacao, itens),
        "tipoExame": solicitacao.tipo_exame or "",
        "setorSolicitante": solicitacao.setor_solicitante or "",
        "solicitanteCodigo": solicitacao.solicitante_codigo or "",
        "solicitanteNome": solicitacao.solicitante_nome or "",
        "status": solicitacao.status,
        "pontuacao": int(solicitacao.pontuacao or 0),
        "prioridade": solicitacao.prioridade or "BAIXA",
        "recebidaEm": para_iso(solicitacao.recebida_em),
        "prazoValidacaoEm": "",
        "atributos": {},
        "atributosSimulados": [],
        "comparacoes": [],
        "alertas": [
            {
                "id": str(alerta.id),
                "campo": alerta.campo,
                "mensagem": alerta.mensagem,
                "severidade": alerta.severidade,
            }
            for alerta in alertas
        ],
        "divergencias": [
            {
                "id": str(divergencia.id),
                "campo": divergencia.campo,
                "valorFormulario": divergencia.valor_formulario or "",
                "valorAghux": divergencia.valor_aghux or "",
                "tratada": bool(divergencia.tratada),
                "justificativa": divergencia.justificativa or "",
            }
            for divergencia in divergencias
        ],
        "contatos": [
            {
                "id": contato.id,
                "realizadoEm": para_iso(contato.realizado_em),
                "canal": contato.canal,
                "resultado": contato.resultado,
                "operador": contato.operador,
                "observacao": contato.observacao or "",
            }
            for contato in contatos
        ],
        "historico": [
            {
                "id": str(log.id),
                "em": para_iso(log.created_at),
                "acao": log.acao,
                "autor": log.usuario,
                "categoria": log.categoria,
                "detalhes": log.dados_novos or "",
            }
            for log in logs
        ],
        "agendamento": None,
    }


def _condicoes_fila(
    *,
    busca: Optional[str] = None,
    status_filtro: Optional[str] = None,
    tipo_exame: Optional[str] = None,
    unidade_solicitante: Optional[str] = None,
    periodo: Optional[str] = None,
) -> List[Any]:
    """Monta as condições de filtro compartilhadas pela fila e pelo seu resumo."""
    condicoes: List[Any] = [Solicitacao.deleted_at.is_(None)]
    if busca and busca.strip():
        termo = f"%{busca.strip().lower()}%"
        condicoes.append(
            or_(
                func.lower(Solicitacao.paciente_nome).like(termo),
                func.lower(Solicitacao.protocolo).like(termo),
                func.lower(Solicitacao.prontuario).like(termo),
                func.lower(Solicitacao.exame).like(termo),
                func.lower(Solicitacao.setor_solicitante).like(termo),
            )
        )
    if status_filtro:
        condicoes.append(Solicitacao.status == status_filtro)
    if tipo_exame:
        condicoes.append(Solicitacao.tipo_exame == tipo_exame)
    if unidade_solicitante:
        condicoes.append(Solicitacao.setor_solicitante == unidade_solicitante)
    if periodo and periodo != "todos":
        try:
            horas = int(periodo)
        except (TypeError, ValueError):
            horas = None
        if horas:
            condicoes.append(Solicitacao.recebida_em >= _agora() - timedelta(hours=horas))
    return condicoes


async def listar_fila(
    db: AsyncSession,
    *,
    busca: Optional[str] = None,
    status_filtro: Optional[str] = None,
    tipo_exame: Optional[str] = None,
    unidade_solicitante: Optional[str] = None,
    periodo: Optional[str] = None,
    pagina: int = 1,
    por_pagina: int = 20,
) -> Dict[str, Any]:
    """Lista a fila paginada, ordenada por pontuação e data de recebimento."""
    condicoes = _condicoes_fila(
        busca=busca,
        status_filtro=status_filtro,
        tipo_exame=tipo_exame,
        unidade_solicitante=unidade_solicitante,
        periodo=periodo,
    )

    total = int(
        await db.scalar(select(func.count()).select_from(Solicitacao).where(*condicoes)) or 0
    )
    por_pagina = max(1, min(por_pagina, 500))
    total_paginas = max(1, -(-total // por_pagina))
    pagina = max(1, min(pagina, total_paginas))
    solicitacoes = (
        await db.scalars(
            select(Solicitacao)
            .where(*condicoes)
            .order_by(Solicitacao.pontuacao.desc(), Solicitacao.recebida_em)
            .offset((pagina - 1) * por_pagina)
            .limit(por_pagina)
        )
    ).all()
    return {
        "itens": [await _solicitacao_para_dict(db, solicitacao) for solicitacao in solicitacoes],
        "total": total,
        "pagina": pagina,
        "porPagina": por_pagina,
        "totalPaginas": total_paginas,
    }


async def resumo_fila(
    db: AsyncSession,
    *,
    busca: Optional[str] = None,
    status_filtro: Optional[str] = None,
    tipo_exame: Optional[str] = None,
    unidade_solicitante: Optional[str] = None,
    periodo: Optional[str] = None,
) -> Dict[str, Any]:
    """Conta os itens da fila por valor de cada filtro (faceta).

    Cada faceta é calculada **sem** aplicar o próprio filtro: assim a seleção
    atual não zera as demais opções e o operador enxerga, por exemplo,
    "Solicitação recebida (30)" considerando os demais filtros ativos.
    """

    async def contar_por(coluna: Any, condicoes: List[Any]) -> Dict[str, int]:
        linhas = await db.execute(
            select(coluna, func.count()).where(*condicoes).group_by(coluna)
        )
        return {
            str(chave): int(quantidade)
            for chave, quantidade in linhas.all()
            if chave is not None
        }

    condicoes_status = _condicoes_fila(
        busca=busca,
        tipo_exame=tipo_exame,
        unidade_solicitante=unidade_solicitante,
        periodo=periodo,
    )
    condicoes_tipo = _condicoes_fila(
        busca=busca,
        status_filtro=status_filtro,
        unidade_solicitante=unidade_solicitante,
        periodo=periodo,
    )
    condicoes_unidade = _condicoes_fila(
        busca=busca,
        status_filtro=status_filtro,
        tipo_exame=tipo_exame,
        periodo=periodo,
    )
    condicoes_periodo = _condicoes_fila(
        busca=busca,
        status_filtro=status_filtro,
        tipo_exame=tipo_exame,
        unidade_solicitante=unidade_solicitante,
    )

    status_contagem = await contar_por(Solicitacao.status, condicoes_status)
    tipo_contagem = await contar_por(Solicitacao.tipo_exame, condicoes_tipo)
    unidade_contagem = await contar_por(Solicitacao.setor_solicitante, condicoes_unidade)

    # Períodos são faixas acumuladas (24 h ⊂ 72 h ⊂ 7 dias ⊂ 30 dias), então
    # cada uma vira uma contagem própria com o recorte de tempo correspondente.
    periodo_contagem: Dict[str, int] = {
        "todos": int(
            await db.scalar(
                select(func.count()).select_from(Solicitacao).where(*condicoes_periodo)
            )
            or 0
        )
    }
    for horas in (24, 72, 168, 720):
        periodo_contagem[str(horas)] = int(
            await db.scalar(
                select(func.count())
                .select_from(Solicitacao)
                .where(
                    *condicoes_periodo,
                    Solicitacao.recebida_em >= _agora() - timedelta(hours=horas),
                )
            )
            or 0
        )

    return {
        "status": status_contagem,
        "tipoExame": tipo_contagem,
        "unidadeSolicitante": unidade_contagem,
        "periodo": periodo_contagem,
    }


async def obter_solicitacao(db: AsyncSession, *, solicitacao_id: str) -> Dict[str, Any]:
    """Retorna o detalhe completo de uma solicitação ativa."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    return await _solicitacao_para_dict(db, solicitacao)


async def desfazer_ultima_acao(
    db: AsyncSession,
    *,
    solicitacao_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Restaura o status anterior à última ação registrada na auditoria."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    entrada = (
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.recurso == f"solicitacao:{solicitacao_id}")
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(1)
        )
    ).first()
    if not entrada:
        raise _erro(status.HTTP_404_NOT_FOUND, "Nenhuma ação registrada para desfazer.")
    anteriores: Dict[str, Any] = {}
    if entrada.dados_anteriores:
        try:
            carregado = json.loads(entrada.dados_anteriores)
        except (TypeError, ValueError):
            carregado = {}
        if isinstance(carregado, dict):
            anteriores = carregado
    status_anterior = anteriores.get("statusSolicitacao") or anteriores.get("status")
    if not status_anterior:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A última ação não possui estado anterior para restaurar.",
        )
    status_atual = solicitacao.status
    solicitacao.status = str(status_anterior)
    solicitacao.atualizado_em = _agora()

    # Reativa o agendamento cancelado pela ação desfeita, quando houver.
    agendamento_anterior = anteriores.get("agendamento")
    agendamento_reativado = None
    if isinstance(agendamento_anterior, dict) and agendamento_anterior.get("id"):
        agendamento = await db.get(Agendamento, str(agendamento_anterior["id"]))
        if agendamento and agendamento.status == "CANCELADO":
            agendamento.status = str(agendamento_anterior.get("status") or "ATIVO")
            agendamento.cancelado_em = None
            agendamento.justificativa = None
            agendamento_reativado = agendamento.id
    await db.flush()
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="DESFAZER_ACAO",
        recurso=f"solicitacao:{solicitacao_id}",
        anteriores={"statusSolicitacao": status_atual},
        novos={
            "statusSolicitacao": solicitacao.status,
            "acaoDesfeita": entrada.acao,
            "auditLogId": entrada.id,
            "agendamentoReativado": agendamento_reativado,
        },
        ip=ip,
    )
    return {"solicitacaoId": solicitacao_id, "status": solicitacao.status}


# ---------------------------------------------------------------------------
# Agendamentos
# ---------------------------------------------------------------------------

async def criar_agendamento(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    solicitacao_id: str,
    slot_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Efetiva um agendamento após validações RN-04/RN-05/RN-07."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    await _verificar_precondicoes(db, solicitacao)
    slot = await _slot_disponivel(provider, slot_id)

    ja_agendada = await db.scalar(
        select(Agendamento.id).where(
            Agendamento.solicitacao_id == solicitacao_id,
            Agendamento.status.in_(STATUS_OCUPANTES),
            Agendamento.deleted_at.is_(None),
        )
    )
    if ja_agendada:
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Esta solicitação já possui agendamento ativo ou proposta pendente.",
        )

    chave = solicitacao.paciente_chave or ""
    if await _conflito_paciente(
        db, chave, parse_datetime(slot["inicio"]), parse_datetime(slot["fim"])
    ):
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Já existe agendamento ativo para este paciente neste intervalo.",
        )

    agendamento = Agendamento(
        id=str(uuid.uuid4()),
        solicitacao_id=solicitacao_id,
        slot_id=slot_id,
        paciente_chave=chave,
        status="ATIVO",
        autor=autor,
        criado_em=_agora(),
    )
    status_anterior = solicitacao.status
    solicitacao.status = STATUS_AGENDADA
    solicitacao.atualizado_em = _agora()
    db.add(agendamento)
    await db.flush()
    dto = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CRIAR_AGENDAMENTO",
        recurso=f"agendamento:{agendamento.id}",
        anteriores={"statusSolicitacao": status_anterior},
        novos={**dto, "statusSolicitacao": solicitacao.status},
        ip=ip,
    )
    return dto


async def remarcar_agendamento(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_id: str,
    slot_id: str,
    justificativa: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Troca a vaga, devolvendo a antiga na mesma transação do log."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para remarcar um agendamento.",
        )
    agendamento = await _buscar_agendamento(db, agendamento_id)
    if agendamento.status not in STATUS_OCUPANTES:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente agendamentos ativos ou propostos podem ser remarcados.",
        )
    if slot_id == agendamento.slot_id:
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "A vaga informada já é a atual.")
    solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
    await _verificar_precondicoes(db, solicitacao, permitir_agendada=True)
    slot = await _slot_disponivel(provider, slot_id)
    if await _conflito_paciente(
        db,
        agendamento.paciente_chave,
        parse_datetime(slot["inicio"]),
        parse_datetime(slot["fim"]),
        ignorar_agendamento_id=agendamento_id,
    ):
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Já existe agendamento ativo para este paciente neste intervalo.",
        )

    anterior = await _agendamento_para_dict(db, agendamento, provider)
    agendamento.slot_id = slot_id
    agendamento.justificativa = justificativa.strip()
    await db.flush()
    atualizado = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="REMARCAR_AGENDAMENTO",
        recurso=f"agendamento:{agendamento_id}",
        anteriores=anterior,
        novos={**atualizado, "motivo": justificativa.strip()},
        ip=ip,
    )
    return atualizado


async def cancelar_agendamento(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_id: str,
    justificativa: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Cancela o agendamento e devolve a vaga na mesma transação do log."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para cancelar um agendamento.",
        )
    agendamento = await _buscar_agendamento(db, agendamento_id)
    if agendamento.status not in STATUS_OCUPANTES:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente agendamentos ativos ou propostos podem ser cancelados.",
        )
    anterior = await _agendamento_para_dict(db, agendamento, provider)
    era_proposta = agendamento.status == "PROPOSTO"
    agendamento.status = "CANCELADO"
    agendamento.justificativa = justificativa.strip()
    agendamento.cancelado_em = _agora()
    solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
    status_anterior_solicitacao = solicitacao.status
    solicitacao.status = (
        STATUS_AGUARDANDO_REAGENDAMENTO if era_proposta else STATUS_CANCELADA
    )
    solicitacao.atualizado_em = _agora()
    await db.flush()
    atualizado = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CANCELAR_AGENDAMENTO",
        recurso=f"agendamento:{agendamento_id}",
        anteriores=anterior,
        novos={
            **atualizado,
            "motivo": justificativa.strip(),
            "statusSolicitacao": solicitacao.status,
            "statusSolicitacaoAnterior": status_anterior_solicitacao,
        },
        ip=ip,
    )
    return atualizado


# ---------------------------------------------------------------------------
# Simulação da agenda: propostas pendentes de confirmação
# ---------------------------------------------------------------------------

async def gerar_propostas(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    dias: int,
    autor: str,
    unidade: Optional[str] = None,
    codigo_exame: Optional[str] = None,
    paciente_chave: Optional[str] = None,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Pré-aloca solicitações elegíveis em vagas dos próximos `dias` dias.

    A proposta reserva vaga (status PROPOSTO), mas só se torna agendamento
    ATIVO após confirmação explícita do operador. Nenhuma confirmação de
    paciente é presumida além do ACEITE já registrado no contato.
    Uma solicitação com múltiplos exames pode gerar uma proposta por exame,
    cada qual em vaga e dia distintos conforme disponibilidade. Solicitações
    ou exames que não encontram vaga são contabilizados em `deFora`.
    A resposta também contabiliza os motivos de exclusão (`semAceite`,
    `comDivergencia`, `jaReservadas`) para que a simulação seja auditável:
    `geradas + deFora + semAceite + comDivergencia + jaReservadas` fecha com
    `solicitacoes` quando cada solicitação tem um único exame.
    A simulação respeita os filtros ativos (unidade, código de exame e
    paciente/prontuário); nunca simula todas as solicitações de uma vez.
    """
    horizonte_dias = max(1, min(int(dias), 90))
    agora = _agora()
    limite = agora + timedelta(days=horizonte_dias)
    # Os filtros também valem para as vagas: antes só as solicitações eram
    # filtradas e a simulação podia alocar em qualquer unidade/exame do período.
    slots = await provider.listar(
        de=agora,
        ate=limite,
        unidade=(unidade or "").strip(),
        codigo_exame=(codigo_exame or "").strip().upper(),
    )
    elegiveis = (
        await db.scalars(
            select(Solicitacao)
            .where(
                Solicitacao.deleted_at.is_(None),
                Solicitacao.status.in_(STATUS_AGENDAVEIS),
            )
            .order_by(Solicitacao.pontuacao.desc(), Solicitacao.recebida_em)
        )
    ).all()

    # Aplica os filtros ativos sobre as solicitações elegíveis.
    unidade_filtro = (unidade or "").strip().lower()
    codigo_exame_filtro = (codigo_exame or "").strip().upper()
    paciente_chave_filtro = (paciente_chave or "").strip()

    elegiveis_filtradas = []
    for solicitacao in elegiveis:
        if unidade_filtro and (solicitacao.setor_solicitante or "").strip().lower() != unidade_filtro:
            continue
        if paciente_chave_filtro and (solicitacao.paciente_chave or "") != paciente_chave_filtro:
            continue
        if codigo_exame_filtro:
            codigos = {
                str(item.get("codigoExame") or "").strip().upper()
                for item in _json_itens(solicitacao.itens_exame)
                if item.get("codigoExame")
            }
            if codigo_exame_filtro not in codigos:
                continue
        elegiveis_filtradas.append(solicitacao)

    ja_reservadas = (
        await db.scalars(
            select(Agendamento.solicitacao_id).where(
                Agendamento.status.in_(STATUS_OCUPANTES),
                Agendamento.deleted_at.is_(None),
            )
        )
    ).all()
    reservadas = set(ja_reservadas)

    geradas: List[Dict[str, Any]] = []
    linhas_fila: List[Dict[str, Any]] = []
    usadas_por_dia: dict[str, set[str]] = {}
    alocadas_por_slot: dict[str, int] = {}
    de_fora = 0
    sem_aceite = 0
    com_divergencia = 0
    ja_reservadas = 0
    for solicitacao in elegiveis_filtradas:
        if solicitacao.id in reservadas:
            ja_reservadas += 1
            continue
        if not await _tem_aceite(db, solicitacao.id):
            sem_aceite += 1
            continue
        if await _divergencias_ativas(db, solicitacao.id):
            com_divergencia += 1
            continue
        codigos = {
            str(item.get("codigoExame") or "").strip().upper()
            for item in _json_itens(solicitacao.itens_exame)
            if item.get("codigoExame")
        }
        chave = solicitacao.paciente_chave or ""
        exames_para_tentar = list(codigos) if codigos else [None]
        # Com filtro de exame ativo, só o exame filtrado é tentado: os demais
        # códigos da mesma solicitação não são contabilizados como "sem vaga".
        if codigo_exame_filtro:
            exames_para_tentar = [codigo_exame_filtro]
        for codigo in exames_para_tentar:
            elegiveis_slots = [
                slot for slot in slots
                if slot["status"] == "DISPONIVEL"
                and slot["livres"] - alocadas_por_slot.get(slot["id"], 0) > 0
                and para_utc_aware(parse_datetime(slot["inicio"])) >= agora
                and para_utc_aware(parse_datetime(slot["inicio"])) <= limite
                and (codigo is None
                     or str(slot["codigoExame"] or "").strip().upper() == codigo)
                and chave not in usadas_por_dia.get(slot["inicio"][:10], set())
            ]
            elegiveis_slots.sort(
                key=lambda item: (
                    para_utc_aware(parse_datetime(item["inicio"])),
                    -((item["livres"] - alocadas_por_slot.get(item["id"], 0))
                      / max(1, item["capacidade"])),
                )
            )
            if not elegiveis_slots:
                de_fora += 1
                continue
            slot = elegiveis_slots[0]
            if await _conflito_paciente(
                db, chave, parse_datetime(slot["inicio"]), parse_datetime(slot["fim"])
            ):
                de_fora += 1
                continue
            proposta = Agendamento(
                id=str(uuid.uuid4()),
                solicitacao_id=solicitacao.id,
                slot_id=slot["id"],
                paciente_chave=chave,
                status="PROPOSTO",
                autor=autor,
                criado_em=_agora(),
            )
            status_anterior = solicitacao.status
            solicitacao.status = STATUS_AGUARDANDO_CONFIRMACAO
            solicitacao.atualizado_em = _agora()
            db.add(proposta)
            await db.flush()
            usadas_por_dia.setdefault(slot["inicio"][:10], set()).add(chave)
            alocadas_por_slot[slot["id"]] = alocadas_por_slot.get(slot["id"], 0) + 1
            reservadas.add(solicitacao.id)
            dto = await _agendamento_para_dict(db, proposta, provider)
            geradas.append({**dto, "statusSolicitacaoAnterior": status_anterior})
            linhas_fila.append(_proposta_para_fila(solicitacao, dto))
            await _auditar(
                db,
                usuario=autor,
                categoria="NEGOCIO_CLINICO",
                acao="GERAR_PROPOSTA_AGENDA",
                recurso=f"agendamento:{proposta.id}",
                anteriores={"statusSolicitacao": status_anterior},
                novos={**dto, "statusSolicitacao": STATUS_AGUARDANDO_CONFIRMACAO},
                ip=ip,
            )
    return {
        "geradas": len(geradas),
        "solicitacoes": len(elegiveis_filtradas),
        "dias": horizonte_dias,
        "deFora": de_fora,
        "semAceite": sem_aceite,
        "comDivergencia": com_divergencia,
        "jaReservadas": ja_reservadas,
        "propostas": _ordenar_fila_propostas(linhas_fila),
    }


async def listar_propostas(
    db: AsyncSession, provider: SlotProviderInterface
) -> List[Dict[str, Any]]:
    """Lista as propostas pendentes no formato da fila, por prioridade."""
    linhas = (
        await db.execute(
            select(Agendamento, Solicitacao)
            .join(Solicitacao, Agendamento.solicitacao_id == Solicitacao.id)
            .where(
                Agendamento.status == "PROPOSTO",
                Agendamento.deleted_at.is_(None),
                Solicitacao.deleted_at.is_(None),
            )
        )
    ).all()
    propostas = [
        _proposta_para_fila(solicitacao, await _agendamento_para_dict(db, agendamento, provider))
        for agendamento, solicitacao in linhas
    ]
    return _ordenar_fila_propostas(propostas)


async def confirmar_proposta(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Confirma a proposta em um clique, sem nova confirmação do paciente."""
    agendamento = await _buscar_agendamento(db, agendamento_id)
    if agendamento.status != "PROPOSTO":
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente propostas pendentes podem ser confirmadas.",
        )
    anterior = await _agendamento_para_dict(db, agendamento, provider)
    solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
    status_anterior = solicitacao.status
    agendamento.status = "ATIVO"
    agendamento.autor = autor
    solicitacao.status = STATUS_AGENDADA
    solicitacao.atualizado_em = _agora()
    await db.flush()
    atualizado = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="CONFIRMAR_PROPOSTA_AGENDA",
        recurso=f"agendamento:{agendamento_id}",
        anteriores={**anterior, "statusSolicitacao": status_anterior},
        novos={**atualizado, "statusSolicitacao": STATUS_AGENDADA},
        ip=ip,
    )
    return atualizado


async def mover_proposta(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_id: str,
    slot_id: str,
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Move uma proposta para outra vaga sem confirmá-la (arrastar e soltar).

    Somente propostas `PROPOSTO` podem ser movidas. A vaga de destino precisa
    existir, estar disponível e ser compatível com o exame solicitado; além
    disso, não pode sobrepor outro agendamento/proposta do mesmo paciente.
    O status da solicitação permanece aguardando confirmação e o movimento é
    auditado como `NEGOCIO_CLINICO`.
    """
    agendamento = await _buscar_agendamento(db, agendamento_id)
    if agendamento.status != "PROPOSTO":
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente propostas pendentes podem ser movidas.",
        )
    if slot_id == agendamento.slot_id:
        raise _erro(status.HTTP_422_UNPROCESSABLE_ENTITY, "A vaga informada já é a atual.")

    solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
    await _verificar_precondicoes(db, solicitacao)
    slot = await _slot_disponivel(provider, slot_id)

    codigos = {
        str(item.get("codigoExame") or "").strip().upper()
        for item in _json_itens(solicitacao.itens_exame)
        if item.get("codigoExame")
    }
    codigo_slot = str(slot.get("codigoExame") or "").strip().upper()
    if codigos and codigo_slot not in codigos:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A vaga de destino não corresponde ao exame solicitado.",
        )

    if await _conflito_paciente(
        db,
        agendamento.paciente_chave or solicitacao.paciente_chave or "",
        parse_datetime(slot["inicio"]),
        parse_datetime(slot["fim"]),
        ignorar_agendamento_id=agendamento_id,
    ):
        raise _erro(
            status.HTTP_409_CONFLICT,
            "Já existe agendamento ativo para este paciente neste intervalo.",
        )

    anterior = await _agendamento_para_dict(db, agendamento, provider)
    agendamento.slot_id = slot_id
    agendamento.autor = autor
    await db.flush()
    atualizado = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="MOVER_PROPOSTA_AGENDA",
        recurso=f"agendamento:{agendamento_id}",
        anteriores=anterior,
        novos=atualizado,
        ip=ip,
    )
    return atualizado


async def registrar_nao_confirmacao(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_id: str,
    justificativa: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Registra que o paciente não confirmou e encaminha para reagendamento."""
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para registrar a não confirmação.",
        )
    agendamento = await _buscar_agendamento(db, agendamento_id)
    if agendamento.status not in STATUS_OCUPANTES:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Somente propostas ou agendamentos ativos podem ser marcados como não confirmados.",
        )
    solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
    status_anterior = solicitacao.status
    anterior = await _agendamento_para_dict(db, agendamento, provider)
    agendamento.status = "CANCELADO"
    agendamento.justificativa = justificativa.strip()
    agendamento.cancelado_em = _agora()
    agendamento.autor = autor
    solicitacao.status = STATUS_AGUARDANDO_REAGENDAMENTO
    solicitacao.atualizado_em = _agora()
    await db.flush()
    atualizado = await _agendamento_para_dict(db, agendamento, provider)
    await _auditar(
        db,
        usuario=autor,
        categoria="NEGOCIO_CLINICO",
        acao="REGISTRAR_NAO_CONFIRMACAO",
        recurso=f"agendamento:{agendamento_id}",
        anteriores={**anterior, "statusSolicitacao": status_anterior},
        novos={
            **atualizado,
            "statusSolicitacao": STATUS_AGUARDANDO_REAGENDAMENTO,
            "motivo": justificativa.strip(),
        },
        ip=ip,
    )
    return atualizado


# ---------------------------------------------------------------------------
# Edição em lote da fila de marcação
# ---------------------------------------------------------------------------

_STATUS_PARA_SOLICITACAO = {
    "ATIVO": STATUS_AGENDADA,
}


async def alterar_status_lote(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    agendamento_ids: List[str],
    novo_status: str,
    justificativa: Optional[str],
    autor: str,
    ip: Optional[str],
) -> Dict[str, Any]:
    """Altera o status de vários agendamentos de uma só vez (edição em lote).

    Todos os status são elegíveis. A justificativa é única para todo o lote.
    Cada alteração é auditada individualmente como `NEGOCIO_CLINICO`.
    Retorna a lista de itens processados com status anterior e novo.
    """
    if not agendamento_ids:
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Informe ao menos um agendamento para edição em lote.",
        )
    if not justificativa or not justificativa.strip():
        raise _erro(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Justificativa é obrigatória para edição em lote.",
        )

    processados: List[Dict[str, Any]] = []
    erros: List[Dict[str, str]] = []

    for agendamento_id in agendamento_ids:
        agendamento = await _buscar_agendamento(db, agendamento_id)
        status_anterior = agendamento.status

        anterior = await _agendamento_para_dict(db, agendamento, provider)
        agendamento.status = novo_status
        agendamento.justificativa = justificativa.strip()
        agendamento.autor = autor

        solicitacao = await _buscar_solicitacao(db, agendamento.solicitacao_id)
        status_solicitacao_anterior = solicitacao.status
        novo_status_solicitacao = _STATUS_PARA_SOLICITACAO.get(novo_status)
        if novo_status_solicitacao:
            solicitacao.status = novo_status_solicitacao
        solicitacao.atualizado_em = _agora()

        await db.flush()
        atualizado = await _agendamento_para_dict(db, agendamento, provider)

        await _auditar(
            db,
            usuario=autor,
            categoria="NEGOCIO_CLINICO",
            acao="ALTERAR_STATUS_LOTE",
            recurso=f"agendamento:{agendamento_id}",
            anteriores={
                **anterior,
                "statusSolicitacao": status_solicitacao_anterior,
            },
            novos={
                **atualizado,
                "statusSolicitacao": solicitacao.status,
                "motivo": justificativa.strip(),
            },
            ip=ip,
        )

        processados.append({
            "agendamentoId": agendamento_id,
            "statusAnterior": status_anterior,
            "statusNovo": novo_status,
            "protocolo": atualizado.get("protocolo", ""),
            "pacienteNome": atualizado.get("pacienteNome", ""),
        })

    if erros:
        raise _erro(
            status.HTTP_409_CONFLICT,
            f"{len(erros)} agendamento(ns) não pôde(m) ser alterado(s).",
        )

    return {
        "processados": len(processados),
        "novoStatus": novo_status,
        "itens": processados,
    }


# ---------------------------------------------------------------------------
# Consultas e sugestões
# ---------------------------------------------------------------------------

async def listar_calendario(
    db: AsyncSession,
    provider: SlotProviderInterface,
    *,
    de: Optional[str],
    ate: Optional[str],
    unidade: str,
    codigo_exame: str,
    paciente_chave: Optional[str],
) -> Dict[str, Any]:
    """Monta o contrato do calendário; ocupadas ignora o filtro de paciente."""
    inicio_padrao = _agora() - timedelta(days=1)
    fim_padrao = inicio_padrao + timedelta(days=settings.AGENDA_SUGGESTION_HORIZON_DAYS)
    de_dt = parse_datetime(de, inicio_padrao) if de else inicio_padrao
    ate_dt = parse_datetime(ate, fim_padrao) if ate else fim_padrao

    slots = await provider.listar(
        de=de_dt, ate=ate_dt, unidade=unidade, codigo_exame=codigo_exame
    )

    stmt = (
        select(Agendamento)
        .join(AgendaSlot, Agendamento.slot_id == AgendaSlot.id)
        .where(
            Agendamento.status.in_(STATUS_OCUPANTES),
            Agendamento.deleted_at.is_(None),
            AgendaSlot.fim >= para_utc_naive(de_dt),
            AgendaSlot.inicio <= para_utc_naive(ate_dt),
        )
    )
    # Os mesmos filtros aplicados às vagas valem para as marcações: sem isso,
    # selecionar uma unidade/exame continuaria exibindo agendamentos de outros.
    if unidade.strip():
        stmt = stmt.where(AgendaSlot.unidade.ilike(f"%{unidade.strip()}%"))
    if codigo_exame.strip():
        stmt = stmt.where(AgendaSlot.codigo_exame == codigo_exame.strip())
    if paciente_chave:
        stmt = stmt.where(Agendamento.paciente_chave == paciente_chave)
    agendamentos = (await db.scalars(stmt.order_by(AgendaSlot.inicio))).all()
    return {
        "de": para_iso(de_dt),
        "ate": para_iso(ate_dt),
        "slots": slots,
        "agendamentos": [
            await _agendamento_para_dict(db, agendamento, provider)
            for agendamento in agendamentos
        ],
    }


async def listar_por_paciente(
    db: AsyncSession, provider: SlotProviderInterface, paciente_chave: str
) -> List[Dict[str, Any]]:
    """Lista todos os status de um paciente, ordenados por dataHora desc."""
    agendamentos = (
        await db.scalars(
            select(Agendamento).where(
                Agendamento.paciente_chave == paciente_chave,
                Agendamento.deleted_at.is_(None),
            )
        )
    ).all()
    resultado = [
        await _agendamento_para_dict(db, agendamento, provider)
        for agendamento in agendamentos
    ]
    return sorted(
        resultado,
        key=lambda item: parse_datetime(item["dataHora"], datetime.min.replace(tzinfo=timezone.utc)),
        reverse=True,
    )


async def buscar_pacientes(db: AsyncSession, termo: str) -> List[Dict[str, Any]]:
    """Busca por prontuário/nome/protocolo, sem CPF/CNS nem endereço."""
    busca = f"%{termo.strip()}%"
    solicitacoes = (
        await db.scalars(
            select(Solicitacao)
            .where(
                Solicitacao.deleted_at.is_(None),
                or_(
                    Solicitacao.prontuario.ilike(busca),
                    Solicitacao.paciente_nome.ilike(busca),
                    Solicitacao.protocolo.ilike(busca),
                ),
            )
            .order_by(Solicitacao.paciente_nome)
            .limit(50)
        )
    ).all()
    contagens = dict(
        (
            await db.execute(
                select(Agendamento.paciente_chave, func.count(Agendamento.id))
                .where(
                    Agendamento.status == "ATIVO",
                    Agendamento.deleted_at.is_(None),
                )
                .group_by(Agendamento.paciente_chave)
            )
        ).all()
    )
    vistos: set[str] = set()
    resultado: List[Dict[str, Any]] = []
    for solicitacao in solicitacoes:
        chave = solicitacao.paciente_chave or ""
        if chave in vistos:
            continue
        vistos.add(chave)
        resultado.append(
            {
                "pacienteChave": chave,
                "pacienteNome": solicitacao.paciente_nome,
                "prontuario": solicitacao.prontuario,
                "agendamentosAtivos": int(contagens.get(chave, 0)),
            }
        )
    return resultado


async def _distancia_do_paciente(
    db: AsyncSession, paciente_chave: str
) -> tuple[Optional[float], str]:
    """Lê a última distância calculada; sem registro não inventa coordenadas."""
    endereco = await db.scalar(
        select(PacienteEndereco)
        .where(
            PacienteEndereco.paciente_chave == paciente_chave,
            PacienteEndereco.deleted_at.is_(None),
        )
        .order_by(PacienteEndereco.calculado_em.desc())
    )
    if not endereco or endereco.distancia_km is None:
        return None, "INDISPONIVEL"
    fonte = (endereco.distancia_fonte or "").upper()
    if fonte not in {"OSM", "MOCK"}:
        fonte = "INDISPONIVEL"
    return float(endereco.distancia_km), fonte


def _pesos() -> Dict[str, float]:
    """Pesos configuráveis normalizados para soma 100."""
    pesos = {
        "prioridade": max(0.0, float(settings.AGENDA_WEIGHT_PRIORIDADE)),
        "vagas": max(0.0, float(settings.AGENDA_WEIGHT_VAGAS)),
        "compatibilidade": max(0.0, float(settings.AGENDA_WEIGHT_COMPATIBILIDADE)),
        "espera": max(0.0, float(settings.AGENDA_WEIGHT_ESPERA)),
        "distancia": max(0.0, float(settings.AGENDA_WEIGHT_DISTANCIA)),
    }
    total = sum(pesos.values())
    if total <= 0:
        return {chave: valor / 5 for chave, valor in pesos.items()}
    return {chave: valor * 100 / total for chave, valor in pesos.items()}


async def listar_sugestoes(
    db: AsyncSession,
    provider: SlotProviderInterface,
    solicitacao_id: str,
    *,
    limite: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Sugere vagas por prioridade, vagas, compatibilidade, espera e distância."""
    solicitacao = await _buscar_solicitacao(db, solicitacao_id)
    ja_agendada = await db.scalar(
        select(Agendamento.id).where(
            Agendamento.solicitacao_id == solicitacao_id,
            Agendamento.status.in_(STATUS_OCUPANTES),
            Agendamento.deleted_at.is_(None),
        )
    )
    if ja_agendada:
        return []

    agora = _agora()
    horizonte = agora + timedelta(days=max(1, int(settings.AGENDA_SUGGESTION_HORIZON_DAYS)))
    slots = await provider.listar(de=agora, ate=horizonte)
    codigos = {
        str(item.get("codigoExame") or "").strip().upper()
        for item in _json_itens(solicitacao.itens_exame)
        if item.get("codigoExame")
    }

    distancia_km, distancia_fonte = await _distancia_do_paciente(
        db, solicitacao.paciente_chave or ""
    )
    pesos = _pesos()
    pontuacao_clinica = min(100.0, max(0.0, float(solicitacao.pontuacao or 0)))
    candidatos: List[Dict[str, Any]] = []

    for slot in slots:
        if slot["status"] != "DISPONIVEL" or slot["livres"] <= 0:
            continue
        inicio = para_utc_aware(parse_datetime(slot["inicio"]))
        fim = para_utc_aware(parse_datetime(slot["fim"]))
        if inicio < agora or inicio > horizonte:
            continue
        codigo_slot = str(slot["codigoExame"] or "").strip().upper()
        if codigo_slot and codigo_slot not in codigos:
            continue
        generico = not codigo_slot
        if await _conflito_paciente(
            db, solicitacao.paciente_chave or "", inicio, fim
        ):
            continue

        dias_espera = min(1.0, max(0.0, (inicio - agora).total_seconds() / 86400))
        razao_vagas = min(1.0, slot["livres"] / max(1, slot["capacidade"]))
        fator_distancia = (
            0.5
            if distancia_km is None
            else 1.0 - min(distancia_km, 50.0) / 50.0
        )
        compatibilidade = 0.5 if generico else 1.0
        nota = (
            pesos["prioridade"] * (pontuacao_clinica / 100)
            + pesos["vagas"] * razao_vagas
            + pesos["compatibilidade"] * compatibilidade
            + pesos["espera"] * (1.0 - dias_espera)
            + pesos["distancia"] * fator_distancia
        )
        motivos = [
            f"Prioridade clínica (pontuação {int(pontuacao_clinica)})",
            f"Vaga com {slot['livres']} livre(s) de {slot['capacidade']}",
            "Slot genérico compatível" if generico else f"Exame compatível ({codigo_slot})",
            f"Disponível em {dias_espera:.1f} dia(s)",
            (
                f"Distância de {distancia_km:.1f} km (fonte {distancia_fonte})"
                if distancia_km is not None and distancia_fonte != "INDISPONIVEL"
                else "Distância indisponível (peso neutro)"
            ),
        ]
        candidatos.append(
            {
                "slot": slot,
                "pontuacao": round(min(100.0, max(0.0, nota)), 1),
                "motivos": motivos,
                "distanciaKm": distancia_km,
                "distanciaOrigem": distancia_fonte,
            }
        )

    candidatos.sort(
        key=lambda item: (
            -item["pontuacao"],
            item["distanciaKm"] if item["distanciaKm"] is not None else float("inf"),
            item["slot"]["inicio"],
        )
    )
    total = int(limite) if limite is not None else int(settings.AGENDA_SUGGESTION_LIMIT)
    return candidatos[: max(1, total)]
