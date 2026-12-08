import { defineStore } from 'pinia';
import { ref } from 'vue';
import * as sae from '../services/sae';
import type { FiltroFila, ResultadoContato, ResultadoFila, Solicitacao } from '../types/sae';
import { useAuthStore } from './auth';

export const useSolicitacaoStore = defineStore('solicitacao', () => {
  const solicitacoes = ref<Solicitacao[]>([]);
  const selecionada = ref<Solicitacao | null>(null);
  const filtros = ref<FiltroFila>({
    busca: '', status: '', tipoExame: '', unidadeSolicitante: '',
    periodo: 'todos', pagina: 1, porPagina: 20,
  });
  const paginacao = ref<Omit<ResultadoFila, 'itens'>>({
    total: 0, pagina: 1, porPagina: 20, totalPaginas: 1,
  });
  const carregando = ref(false);
  const erro = ref('');

  async function carregar(): Promise<void> {
    carregando.value = true;
    erro.value = '';
    try {
      const resultado = await sae.listarFila(filtros.value);
      solicitacoes.value = resultado.itens;
      paginacao.value = {
        total: resultado.total,
        pagina: resultado.pagina,
        porPagina: resultado.porPagina,
        totalPaginas: resultado.totalPaginas,
      };
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível carregar a fila.';
    } finally {
      carregando.value = false;
    }
  }

  function irParaPagina(pagina: number): void {
    filtros.value.pagina = Math.max(1, pagina);
    void carregar();
  }

  function aoFiltrar(): void {
    filtros.value.pagina = 1;
    void carregar();
  }

  async function abrir(id: string): Promise<void> {
    erro.value = '';
    try {
      selecionada.value = await sae.obterSolicitacao(id);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível abrir a solicitação.';
    }
  }

  function fechar(): void {
    selecionada.value = null;
  }

  async function validar(justificativa: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.validarSolicitacao(selecionada.value.id, justificativa, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível validar a solicitação.';
    }
  }

  async function contatar(resultado: ResultadoContato, observacao: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.registrarContato(selecionada.value.id, resultado, autor, observacao);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível registrar o contato.';
    }
  }

  async function agendarDaFila(slotId: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.agendarDaFila(selecionada.value.id, slotId, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível agendar da fila.';
    }
  }

  async function cancelarDaFila(justificativa: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.cancelarDaFila(selecionada.value.id, justificativa, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível cancelar.';
    }
  }

  async function reagendarDaFila(slotId: string, justificativa: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.reagendarDaFila(selecionada.value.id, slotId, justificativa, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível reagendar.';
    }
  }

  async function marcacaoRealizada(): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.marcacaoRealizada(selecionada.value.id, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível realizar a marcação.';
    }
  }

  async function corrigirValidar(justificativa: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.corrigirValidar(selecionada.value.id, justificativa, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível corrigir e validar.';
    }
  }

  async function contatoEfetuado(dataContato: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.contatoEfetuado(selecionada.value.id, dataContato, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível registrar o contato.';
    }
  }

  async function aceitarConfirmacao(observacao?: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.aceitarConfirmacao(selecionada.value.id, observacao, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível aceitar a confirmação.';
    }
  }

  async function recusarConfirmacao(observacao?: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.recusarConfirmacao(selecionada.value.id, observacao, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível registrar a recusa.';
    }
  }

  async function semResposta(observacao?: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.semResposta(selecionada.value.id, observacao, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível registrar sem resposta.';
    }
  }

  async function reagendado(): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.reagendadoDaFila(selecionada.value.id, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível reagendar.';
    }
  }

  async function cancelarRequisicao(motivo: string): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    try {
      await sae.cancelarRequisicao(selecionada.value.id, motivo, autor);
      await Promise.all([carregar(), abrir(selecionada.value.id)]);
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível cancelar a requisição.';
    }
  }

  return {
    solicitacoes,
    selecionada,
    filtros,
    paginacao,
    carregando,
    erro,
    carregar,
    irParaPagina,
    aoFiltrar,
    abrir,
    fechar,
    validar,
    contatar,
    agendarDaFila,
    cancelarDaFila,
    reagendarDaFila,
    marcacaoRealizada,
    corrigirValidar,
    contatoEfetuado,
    aceitarConfirmacao,
    recusarConfirmacao,
    semResposta,
    reagendado,
    cancelarRequisicao,
  };
});
