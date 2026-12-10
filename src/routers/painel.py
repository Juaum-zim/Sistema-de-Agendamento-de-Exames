"""
Router do Painel de Gestão (v0.8.0)
===================================
Roteador default-private (JWT no nível do `APIRouter`) com RBAC próprio no
endpoint: indicadores gerenciais ficam restritos à chefia, à área gestora e
à TI, conforme `meta.roles` da rota `/painel` no frontend. Apenas leitura.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth.auth import auth_handler
from ..controllers import painel_controller as controller
from ..resources.database import get_app_db_session

# Perfis que podem consultar o painel (mesmo recorte de `meta.roles` do /painel).
GRUPOS_PAINEL = {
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


async def verificar_painel(current_user: dict = Depends(auth_handler.decode_token)) -> dict:
    """Permite consultas de indicadores somente a chefia, gestão e TI."""
    if not (_grupos(current_user) & GRUPOS_PAINEL):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Perfil sem permissão para consultar o painel de gestão.",
        )
    return current_user


painel_router = APIRouter(
    prefix="/api",
    tags=["Painel de Gestão"],
    dependencies=[Depends(auth_handler.decode_token)],
)


@painel_router.get("/painel/indicadores")
async def indicadores(
    db: AsyncSession = Depends(get_app_db_session),
    current_user: dict = Depends(verificar_painel),
    periodo: Optional[str] = Query(None, description="Janela em horas ou 'todos'"),
    tipoExame: Optional[str] = Query(
        None, description="Tipos de exame separados por vírgula (ex.: Imagem,Laboratório)"
    ),
    status_filtro: Optional[str] = Query(None, alias="status"),
    unidadeSolicitante: Optional[str] = Query(
        None, description="Unidades solicitantes separadas por vírgula"
    ),
):
    """Calcula os KPIs do painel para o recorte informado (Seção 8 da spec).

    `tipoExame` e `unidadeSolicitante` aceitam múltiplos valores separados por
    vírgula; vazio (ou ausente) significa sem restrição.
    """
    return await controller.calcular_indicadores(
        db,
        periodo=periodo,
        tipo_exame=tipoExame,
        status_filtro=status_filtro,
        unidade_solicitante=unidadeSolicitante,
    )
