"""
Controller do Painel de Gestão (v0.8.0)
=======================================
Calcula os KPIs da Seção 8 de `docs/especificacao/00-validacao-negocio.md`
a partir das tabelas da fila, reaproveitando `_condicoes_fila` (os mesmos
filtros da fila de marcação) para que painel e fila enxerguem o mesmo recorte.
Apenas leitura: nenhum registro de auditoria é gravado aqui.

Métricas derivadas (não há colunas dedicadas no modelo):
- tempo médio de validação: trilha `VALIDAR_DIVERGENCIAS` em `audit_logs`
  menos `solicitacoes.recebida_em` (não existe coluna `validado_em`);
- tempo até agendamento: `agendamentos.criado_em - solicitacoes.recebida_em`;
- gargalos: idade média (`agora - atualizado_em`) por etapa, entre as
  unidades selecionadas no filtro de unidade (quando aplicado);
- taxa de erro: % de solicitações com divergências ou alertas registrados.

Status e etapa são devolvidos como chaves brutas (`RECEBIDA`, `AGENDADA`, ...);
a tradução para pt-BR acontece no frontend, com `ROTULOS_STATUS`, para que
painel, fila e donut usem sempre os mesmos rótulos.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.agendamento import Agendamento, ContatoPaciente
from ..models.audit_log import AuditLog
from ..models.forms_integration import Alerta, Divergencia, Solicitacao
from .agendamento_controller import _agora, _condicoes_fila

# Status que já saíram do fluxo ativo da fila.
STATUS_FINAIS = {"AGENDADA", "CANCELADA"}
# Ordem de exibição do donut de status (mesma sequência do fluxo operacional).
ORDEM_STATUS = [
    "RECEBIDA",
    "PENDENTE_CORRECAO",
    "AGUARDANDO_CONTATO",
    "AGUARDANDO_CONFIRMACAO",
    "AGUARDANDO_REAGENDAMENTO",
    "AGENDADA",
    "CANCELADA",
]
ORDEM_PRIORIDADE = ["ALTA", "MEDIA", "BAIXA"]
ORDEM_DESFECHOS = ["ACEITE", "RECUSA", "SEM_RESPOSTA"]
MAX_GARGALOS = 5
MAX_UNIDADES = 10


def _aware(valor: Optional[datetime]) -> Optional[datetime]:
    """Normaliza datetime para UTC aware (o SQLite devolve valores naive)."""
    if valor is None:
        return None
    if valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(timezone.utc)


def _horas_entre(inicio: Optional[datetime], fim: Optional[datetime]) -> float:
    """Diferença em horas entre dois instantes, sem valores negativos."""
    if inicio is None or fim is None:
        return 0.0
    delta = (_aware(fim) - _aware(inicio)).total_seconds() / 3600
    return max(0.0, delta)


def _media(valores: List[float], casas: int = 1) -> float:
    """Média arredondada; 0.0 quando não há amostras."""
    if not valores:
        return 0.0
    return round(sum(valores) / len(valores), casas)


def _ordenar(valores: Dict[str, Any], ordem: List[str]) -> List[str]:
    """Ordena as chaves por uma ordem conhecida; demais chaves vão ao final."""
    conhecidas = [chave for chave in ordem if chave in valores]
    extras = sorted(chave for chave in valores if chave not in ordem)
    return conhecidas + extras


def _janela(periodo: Optional[str]) -> Optional[datetime]:
    """Corte inicial da janela de horas (None para "todos")."""
    if not periodo or periodo == "todos":
        return None
    try:
        horas = int(periodo)
    except (TypeError, ValueError):
        return None
    return _agora() - timedelta(hours=horas) if horas > 0 else None


def _lista(valor: Optional[str]) -> List[str]:
    """Divide um filtro separado por vírgulas em valores limpos (vazio = sem filtro).

    O painel aceita múltiplos tipos/unidades ("Imagem,Laboratório"); uma única
    ocorrência funciona igual. Os valores vêm do export AGHUX, que não contém
    vírgulas nos campos de tipo ou setor solicitante.
    """
    if not valor:
        return []
    return [parte.strip() for parte in valor.split(",") if parte.strip()]


async def calcular_indicadores(
    db: AsyncSession,
    *,
    periodo: Optional[str] = None,
    tipo_exame: Optional[str] = None,
    status_filtro: Optional[str] = None,
    unidade_solicitante: Optional[str] = None,
) -> Dict[str, Any]:
    """Calcula todos os KPIs do painel para o recorte informado.

    Os filtros de período/tipo/status/unidade valem para as métricas de
    solicitação; nas métricas de evento (agendamentos e contatos) o período
    é aplicado sobre a data do próprio evento, como manda a especificação
    ("quantidade marcada no período"). Tipo e unidade aceitam múltiplos
    valores separados por vírgula e viram `IN (...)` no recorte — `_condicoes_fila`
    continua intocado para a fila manter o filtro único dela.
    """
    agora = _agora()
    corte = _janela(periodo)
    recorte: List[Any] = []
    tipos = _lista(tipo_exame)
    if tipos:
        recorte.append(Solicitacao.tipo_exame.in_(tipos))
    unidades = _lista(unidade_solicitante)
    if unidades:
        recorte.append(Solicitacao.setor_solicitante.in_(unidades))
    condicoes = [*_condicoes_fila(status_filtro=status_filtro, periodo=periodo), *recorte]
    condicoes_base = [*_condicoes_fila(status_filtro=status_filtro), *recorte]
    condicoes_pendentes = [*condicoes, Solicitacao.status.notin_(list(STATUS_FINAIS))]
    condicoes_erros = [
        *condicoes,
        or_(
            Solicitacao.id.in_(
                select(Divergencia.solicitacao_id).where(Divergencia.deleted_at.is_(None))
            ),
            Solicitacao.id.in_(select(Alerta.solicitacao_id).where(Alerta.deleted_at.is_(None))),
        ),
    ]

    # ---------------------------------------------------------------- KPIs --
    pendentes = int(
        await db.scalar(
            select(func.count()).select_from(Solicitacao).where(*condicoes_pendentes)
        )
        or 0
    )
    total_periodo = int(
        await db.scalar(select(func.count()).select_from(Solicitacao).where(*condicoes)) or 0
    )
    com_erro = int(
        await db.scalar(select(func.count()).select_from(Solicitacao).where(*condicoes_erros))
        or 0
    )
    taxa_erro = round((com_erro / total_periodo) * 100, 1) if total_periodo else 0.0

    # Conversão: quanto do que chegou já saiu da fila com agendamento ativo.
    recebidas_agendadas = int(
        await db.scalar(
            select(func.count())
            .select_from(Solicitacao)
            .where(
                *condicoes,
                Solicitacao.id.in_(
                    select(Agendamento.solicitacao_id).where(
                        Agendamento.deleted_at.is_(None),
                        Agendamento.status.in_(["ATIVO", "CONCLUIDO"]),
                    )
                ),
            )
        )
        or 0
    )
    taxa_conversao = (
        round((recebidas_agendadas / total_periodo) * 100, 1) if total_periodo else 0.0
    )

    # Tempo médio de validação (trilha de auditoria × recebimento).
    linhas_validacao = (
        await db.execute(
            select(
                AuditLog.created_at,
                Solicitacao.recebida_em,
                Solicitacao.setor_solicitante,
            )
            .join(Solicitacao, Solicitacao.id == func.substr(AuditLog.recurso, 13))
            .where(AuditLog.acao == "VALIDAR_DIVERGENCIAS", *condicoes)
        )
    ).all()
    validacoes = [
        (
            _horas_entre(recebida_em, criado_em),
            str(setor_solicitante or "—"),
        )
        for criado_em, recebida_em, setor_solicitante in linhas_validacao
    ]
    tempo_medio_validacao = _media([horas for horas, _ in validacoes])

    # Agendamentos no período (evento) e tempo até a marcação.
    condicoes_agendamento = list(condicoes_base)
    if corte is not None:
        condicoes_agendamento.append(Agendamento.criado_em >= corte)
    linhas_agendamento = (
        await db.execute(
            select(Agendamento.criado_em, Solicitacao.recebida_em)
            .join(Solicitacao, Solicitacao.id == Agendamento.solicitacao_id)
            .where(Agendamento.deleted_at.is_(None), *condicoes_agendamento)
        )
    ).all()
    agendados = len(linhas_agendamento)
    tempo_medio_agendamento = _media(
        [_horas_entre(recebida_em, criado_em) for criado_em, recebida_em in linhas_agendamento]
    )

    # --------------------------------------------------- séries e rankings --
    async def contar_por(coluna: Any, condicoes_filtro: List[Any]) -> Dict[str, int]:
        linhas = await db.execute(
            select(coluna, func.count()).where(*condicoes_filtro).group_by(coluna)
        )
        return {
            str(chave): int(quantidade)
            for chave, quantidade in linhas.all()
            if chave is not None and str(chave).strip()
        }

    por_status = await contar_por(Solicitacao.status, condicoes)
    por_tipo = await contar_por(Solicitacao.tipo_exame, condicoes_pendentes)
    por_prioridade = await contar_por(Solicitacao.prioridade, condicoes_pendentes)

    # Top unidades: pendentes, taxa de erro e tempo médio de validação.
    pendentes_por_unidade = await contar_por(
        Solicitacao.setor_solicitante, condicoes_pendentes
    )
    erros_por_unidade = await contar_por(Solicitacao.setor_solicitante, condicoes_erros)
    validacoes_por_unidade: Dict[str, List[float]] = {}
    for horas, unidade in validacoes:
        validacoes_por_unidade.setdefault(unidade, []).append(horas)
    top_unidades = sorted(
        pendentes_por_unidade, key=lambda chave: (-pendentes_por_unidade[chave], chave)
    )[:MAX_UNIDADES]

    # Gargalos: etapa com a maior idade média entre os pendentes do recorte.
    # As unidades vêm do filtro de múltipla seleção (quando aplicado) e são
    # agregadas aqui — por isso a resposta não tem coluna de unidade.
    linhas_gargalo = (
        await db.execute(
            select(Solicitacao.status, Solicitacao.atualizado_em).where(
                *condicoes_pendentes
            )
        )
    ).all()
    idade_por_etapa: Dict[str, List[float]] = {}
    for status_valor, atualizado_em in linhas_gargalo:
        idade_por_etapa.setdefault(str(status_valor), []).append(
            _horas_entre(atualizado_em, agora)
        )
    gargalos = sorted(
        (
            {
                "etapa": etapa,
                "horas": round(_media(idades, casas=0)),
                "quantidade": len(idades),
            }
            for etapa, idades in idade_por_etapa.items()
        ),
        key=lambda item: (-item["horas"], -item["quantidade"]),
    )[:MAX_GARGALOS]

    # Aging: tempo de espera (desde o recebimento) por faixa de prioridade.
    linhas_aging = (
        await db.execute(
            select(Solicitacao.prioridade, Solicitacao.recebida_em).where(
                *condicoes_pendentes
            )
        )
    ).all()
    espera_por_prioridade: Dict[str, List[float]] = {}
    for prioridade, recebida_em in linhas_aging:
        espera_por_prioridade.setdefault(str(prioridade), []).append(
            _horas_entre(recebida_em, agora)
        )
    aging = [
        {
            "faixa": chave,
            "quantidade": len(esperas),
            "minHoras": round(min(esperas), 1),
            "mediaHoras": _media(esperas),
            "maxHoras": round(max(esperas), 1),
        }
        for chave in _ordenar(espera_por_prioridade, ORDEM_PRIORIDADE)
        for esperas in [espera_por_prioridade[chave]]
    ]

    # Desfechos de contato no período (evento) dentro do recorte escolhido.
    condicoes_contato = list(condicoes_base)
    if corte is not None:
        condicoes_contato.append(ContatoPaciente.realizado_em >= corte)
    linhas_contato = (
        await db.execute(
            select(ContatoPaciente.resultado, func.count())
            .join(Solicitacao, Solicitacao.id == ContatoPaciente.solicitacao_id)
            .where(ContatoPaciente.deleted_at.is_(None), *condicoes_contato)
            .group_by(ContatoPaciente.resultado)
        )
    ).all()
    por_desfecho = {str(chave): int(quantidade) for chave, quantidade in linhas_contato}
    desfechos = [
        {"resultado": chave, "quantidade": por_desfecho[chave]}
        for chave in ORDEM_DESFECHOS
        if chave in por_desfecho
    ]

    # Evolução diária: recebidas × agendadas nas 7 últimas datas com dados.
    recebidas_por_dia = _agrupar_por_dia(
        [
            valor
            for (valor,) in (
                await db.execute(select(Solicitacao.recebida_em).where(*condicoes))
            ).all()
        ]
    )
    agendadas_por_dia = _agrupar_por_dia(
        [criado_em for criado_em, _ in linhas_agendamento]
    )
    dias = sorted(set(recebidas_por_dia) | set(agendadas_por_dia))[-7:]
    rotulos = [f"{dia.day:02d}/{dia.month:02d}" for dia in dias]
    evolucao = [
        {"rotulo": rotulo, "valor": recebidas_por_dia.get(dia, 0)}
        for rotulo, dia in zip(rotulos, dias)
    ]
    evolucao_agendadas = [
        {"rotulo": rotulo, "valor": agendadas_por_dia.get(dia, 0)}
        for rotulo, dia in zip(rotulos, dias)
    ]

    return {
        "pendentes": pendentes,
        "tempoMedioValidacao": tempo_medio_validacao,
        "agendados": agendados,
        "taxaErro": taxa_erro,
        "taxaConversao": taxa_conversao,
        "tempoMedioAgendamento": tempo_medio_agendamento,
        "gargalos": gargalos,
        "porTipo": [
            {"rotulo": chave, "valor": valor}
            for chave, valor in sorted(por_tipo.items(), key=lambda item: (-item[1], item[0]))
        ],
        "porPrioridade": [
            {"rotulo": chave, "valor": por_prioridade[chave]}
            for chave in _ordenar(por_prioridade, ORDEM_PRIORIDADE)
        ],
        "porStatus": [
            {"rotulo": chave, "valor": por_status[chave]}
            for chave in _ordenar(por_status, ORDEM_STATUS)
        ],
        "topUnidades": [
            {
                "unidade": unidade,
                "pendentes": pendentes_por_unidade.get(unidade, 0),
                "taxaErro": round(
                    (erros_por_unidade.get(unidade, 0) / pendentes_por_unidade[unidade]) * 100,
                    1,
                )
                if pendentes_por_unidade.get(unidade)
                else 0.0,
                "tempoMedioValidacao": _media(
                    validacoes_por_unidade.get(unidade, [])
                ),
            }
            for unidade in top_unidades
        ],
        "agingPrioridade": aging,
        "desfechosContato": desfechos,
        "evolucao": evolucao,
        "evolucaoAgendadas": evolucao_agendadas,
    }


def _agrupar_por_dia(valores: List[Optional[datetime]]) -> Dict[Any, int]:
    """Conta quantos eventos caí em cada dia (data civil em UTC)."""
    contagem: Dict[Any, int] = {}
    for valor in valores:
        normalizado = _aware(valor)
        if normalizado is None:
            continue
        dia = normalizado.date()
        contagem[dia] = contagem.get(dia, 0) + 1
    return contagem
