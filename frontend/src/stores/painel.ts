import { defineStore } from 'pinia';
import { ref } from 'vue';
import { listarIndicadores } from '../services/sae';
import type { FiltroPainel, Indicadores } from '../types/sae';

/** Recorte padrão do painel: 7 dias, sem restrição de tipo, status ou unidade. */
function filtrosPadrao(): FiltroPainel {
  return {
    periodo: '168',
    tipoExame: [],
    status: '',
    unidadeSolicitante: [],
  };
}

export const usePainelStore = defineStore('painel', () => {
  const indicadores = ref<Indicadores | null>(null);
  const filtros = ref<FiltroPainel>(filtrosPadrao());
  const carregando = ref(false);
  const erro = ref('');
  /** Instante (ISO) da última carga concluída, exibido no cabeçalho. */
  const atualizadoEm = ref('');

  /**
   * Guarda de concorrência: descarta a resposta de uma requisição que já foi
   * superada por outra mais recente (filtros trocados em sequência rápida).
   */
  let sequencia = 0;

  async function carregar(): Promise<void> {
    const minhaSequencia = ++sequencia;
    carregando.value = true;
    erro.value = '';
    try {
      const dados = await listarIndicadores(filtros.value);
      if (minhaSequencia !== sequencia) return;
      indicadores.value = dados;
      atualizadoEm.value = new Date().toISOString();
    } catch (e) {
      if (minhaSequencia !== sequencia) return;
      erro.value = e instanceof Error ? e.message : 'Não foi possível carregar os indicadores.';
    } finally {
      if (minhaSequencia === sequencia) carregando.value = false;
    }
  }

  /** Recarrega com o recorte já aplicado (chamado pelos selects e chips). */
  function aoFiltrar(): void {
    void carregar();
  }

  /** Volta ao recorte padrão do painel. */
  function limparFiltros(): void {
    filtros.value = filtrosPadrao();
    void carregar();
  }

  /** Drill-down do donut: clicar num status recorta (ou solta) o painel inteiro. */
  function aplicarStatus(status: string): void {
    filtros.value.status = filtros.value.status === status ? '' : status;
    void carregar();
  }

  return {
    indicadores,
    filtros,
    carregando,
    erro,
    atualizadoEm,
    carregar,
    aoFiltrar,
    limparFiltros,
    aplicarStatus,
  };
});
