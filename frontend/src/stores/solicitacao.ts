import { defineStore } from 'pinia';
import { ref } from 'vue';
import * as sae from '../services/sae';
import type { FiltroFila, ResumoFila, ResultadoContato, ResultadoFila, Solicitacao } from '../types/sae';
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
  /** Contagem de itens por valor de cada filtro, exibida nas opções dos selects. */
  const resumo = ref<ResumoFila | null>(null);

  /**
   * Número da consulta em andamento. Como os filtros agora são aplicados ao
   * serem selecionados, várias buscas podem ser disparadas em sequência: só a
   * mais recente pode gravar resultado, erro ou estado de carregamento.
   */
  let sequencia = 0;

  async function carregar(): Promise<void> {
    const consulta = ++sequencia;
    carregando.value = true;
    erro.value = '';
    try {
      const [resultado] = await Promise.all([
        sae.listarFila(filtros.value),
        sae.resumirFila(filtros.value)
          .then((resumoFila) => {
            if (consulta === sequencia) resumo.value = resumoFila;
          })
          .catch(() => undefined),
      ]);
      if (consulta !== sequencia) return;
      solicitacoes.value = resultado.itens;
      paginacao.value = {
        total: resultado.total,
        pagina: resultado.pagina,
        porPagina: resultado.porPagina,
        totalPaginas: resultado.totalPaginas,
      };
    } catch (e) {
      if (consulta === sequencia) {
        erro.value = e instanceof Error ? e.message : 'Não foi possível carregar a fila.';
      }
    } finally {
      if (consulta === sequencia) carregando.value = false;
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

  async function contatar(
    resultado: ResultadoContato,
    observacao: string,
    canal = 'WHATSAPP',
  ): Promise<void> {
    if (!selecionada.value) return;
    const autor = useAuthStore().user?.displayName?.[0] ?? 'Operador';
    erro.value = '';
    try {
      await sae.registrarContato(selecionada.value.id, resultado, autor, observacao, canal);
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

  /**
   * Executa uma ação da fila para a solicitação informada e recarrega a lista
   * (e o painel lateral, se estiver aberto). Retorna `true` em caso de sucesso.
   */
  async function executarAcaoFila(id: string, acao: () => Promise<unknown>): Promise<boolean> {
    erro.value = '';
    try {
      await acao();
      await carregar();
      if (selecionada.value?.id === id) {
        await abrir(id);
      }
      return true;
    } catch (e) {
      erro.value = e instanceof Error ? e.message : 'Não foi possível concluir a ação.';
      return false;
    }
  }

  function autorAtual(): string {
    return useAuthStore().user?.displayName?.[0] ?? 'Operador';
  }

  function marcacaoRealizada(id: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.marcacaoRealizada(id, autorAtual()));
  }

  function corrigirValidar(id: string, justificativa: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.corrigirValidar(id, justificativa, autorAtual()));
  }

  function contatoEfetuado(id: string, dataContato: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.contatoEfetuado(id, dataContato, autorAtual()));
  }

  function enviarWhatsApp(id: string, observacao = ''): Promise<boolean> {
    return executarAcaoFila(id, () => sae.registrarEnvioWhatsApp(id, autorAtual(), observacao));
  }

  function aceitarConfirmacao(id: string, observacao?: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.aceitarConfirmacao(id, observacao, autorAtual()));
  }

  function recusarConfirmacao(id: string, observacao?: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.recusarConfirmacao(id, observacao, autorAtual()));
  }

  function semResposta(id: string, observacao?: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.semResposta(id, observacao, autorAtual()));
  }

  function reagendado(id: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.reagendadoDaFila(id, autorAtual()));
  }

  function cancelarRequisicao(id: string, motivo: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.cancelarRequisicao(id, motivo, autorAtual()));
  }

  function desfazerAcao(id: string): Promise<boolean> {
    return executarAcaoFila(id, () => sae.desfazerAcaoFila(id, autorAtual()));
  }

  return {
    solicitacoes,
    selecionada,
    filtros,
    paginacao,
    resumo,
    carregando,
    erro,
    carregar,
    irParaPagina,
    aoFiltrar,
    abrir,
    fechar,
    validar,
    enviarWhatsApp,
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
    desfazerAcao,
  };
});
