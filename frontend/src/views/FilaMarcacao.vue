<template>
  <div class="space-y-5">
    <div class="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      <strong>Ambiente de demonstração:</strong> os dados vêm do export AGHUX e incluem
      solicitações simuladas recentes. A referência usada para contar prazos e tempo na fila é
      {{ formatarDataHora(REFERENCIA_EM) }} — não é a data atual do computador.
    </div>

    <Card>
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-xl font-bold text-paper-text">Fila de Marcação</h2>
            <p class="text-sm text-gray-500">
              Ordem automática pelos critérios de priorização vigentes ·
              {{ store.paginacao.total }} solicitação(ões) ·
              {{ formatarDataHora(REFERENCIA_EM) }} como referência
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <span class="rounded-full bg-paper-primary/10 px-3 py-1 text-xs font-semibold text-paper-primary">RN-02: prioridade não editável pelo operador</span>
            <ColumnMenu
              :colunas="TODAS_COLUNAS"
              :model-value="colunasVisiveis"
              @update:model-value="colunasVisiveis = $event"
              @redefinir="restaurarColunas"
            />
          </div>
        </div>
      </template>

      <FilterBar
        v-model:busca="store.filtros.busca"
        v-model:status="store.filtros.status"
        v-model:tipoExame="store.filtros.tipoExame"
        v-model:unidadeSolicitante="store.filtros.unidadeSolicitante"
        v-model:periodo="store.filtros.periodo"
        :tipos-exame="tiposExame"
        :unidades-solicitantes="unidadesSolicitantes"
        @filtrar="store.aoFiltrar"
      />

      <p v-if="store.erro" class="mt-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ store.erro }}</p>

      <div class="mt-5 overflow-x-auto">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-gray-200 text-xs uppercase tracking-wide text-gray-500">
            <tr>
              <th v-if="visivel('selecao') && podeEditar" class="px-3 py-2">
                <input
                  type="checkbox"
                  :checked="selecionadosTodas"
                  @change="alternarSelecaoTodas"
                  class="rounded border-gray-300 text-paper-primary focus:ring-paper-primary"
                />
              </th>
              <th v-if="visivel('ordem')" class="px-3 py-2">#</th>
              <th v-if="visivel('prioridade')" class="px-3 py-2">Prioridade</th>
              <th v-if="visivel('paciente')" class="px-3 py-2">Paciente / Prontuário</th>
              <th v-if="visivel('unidade')" class="px-3 py-2">Unidade solicitante</th>
              <th v-if="visivel('exames')" class="px-3 py-2">Exame(s)</th>
              <th v-if="visivel('status')" class="px-3 py-2">Status</th>
              <th v-if="visivel('tempo')" class="px-3 py-2">Tempo na fila</th>
              <th v-if="visivel('divergencias')" class="px-3 py-2">Divergências</th>
              <th v-if="visivel('acao')" class="px-3 py-2">Ação</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100">
            <tr
              v-for="(solicitacao, indice) in store.solicitacoes"
              :key="solicitacao.id"
              class="cursor-pointer bg-white transition hover:bg-gray-50"
              :class="{ 'bg-gray-50/50': selecionados.has(solicitacao.id) }"
              @click="store.abrir(solicitacao.id)"
            >
              <td v-if="visivel('selecao') && podeEditar" class="px-3 py-3">
                <input
                  type="checkbox"
                  :checked="selecionados.has(solicitacao.id)"
                  @change="alternarSelecao(solicitacao.id)"
                  class="rounded border-gray-300 text-paper-primary focus:ring-paper-primary"
                />
              </td>
              <td v-if="visivel('ordem')" class="px-3 py-3 font-medium text-gray-500">{{ (store.paginacao.pagina - 1) * store.paginacao.porPagina + indice + 1 }}</td>
              <td v-if="visivel('prioridade')" class="px-3 py-3">
                <PriorityBadge :prioridade="solicitacao.prioridade" />
                <span class="ml-2 text-xs text-gray-500">{{ solicitacao.pontuacao }}</span>
              </td>
              <td v-if="visivel('paciente')" class="px-3 py-3">
                <p class="font-medium text-gray-800">{{ solicitacao.pacienteNome }}</p>
                <p class="text-xs text-gray-500">{{ solicitacao.protocolo }} · pront. {{ solicitacao.prontuario }}</p>
              </td>
              <td v-if="visivel('unidade')" class="px-3 py-3">
                <p class="text-gray-700">{{ solicitacao.setorSolicitante }}</p>
                <p class="text-xs text-gray-500">{{ solicitacao.solicitanteNome }}</p>
              </td>
              <td v-if="visivel('exames')" class="px-3 py-3 text-gray-700">
                <p>{{ solicitacao.exame }}</p>
                <p v-if="solicitacao.itensExame.length > 1" class="text-xs text-paper-primary">+ {{ solicitacao.itensExame.length - 1 }} exame(s) na mesma solicitação</p>
              </td>
              <td v-if="visivel('status')" class="px-3 py-3"><StatusBadge :status="solicitacao.status" /></td>
              <td v-if="visivel('tempo')" class="px-3 py-3 text-gray-600">{{ formatarDuracao(horasDesde(solicitacao.recebidaEm)) }}</td>
              <td v-if="visivel('divergencias')" class="px-3 py-3"><DivergenciaBadge :quantidade="solicitacao.divergencias.filter((item) => !item.tratada).length" /></td>
              <td v-if="visivel('acao')" class="px-3 py-3">
                <div class="flex flex-wrap items-center gap-1">
                  <button
                    v-if="solicitacao.status === 'RECEBIDA' && podeEditar"
                    type="button"
                    @click.stop="abrirModalAcao('marcacaoRealizada', solicitacao)"
                    class="text-xs bg-paper-success hover:bg-paper-success-hover text-white px-2 py-1 rounded"
                    title="Marcação realizada"
                  >
                    Marcação realizada
                  </button>
                  <button
                    v-if="solicitacao.status === 'PENDENTE_CORRECAO' && podeEditar"
                    type="button"
                    @click.stop="abrirModalAcao('corrigirValidar', solicitacao)"
                    class="text-xs bg-paper-warning hover:bg-paper-warning-hover text-white px-2 py-1 rounded"
                    title="Corrigir e validar"
                  >
                    Corrigir e validar
                  </button>
                  <button
                    v-if="solicitacao.status === 'AGUARDANDO_CONTATO' && podeEditar"
                    type="button"
                    @click.stop="abrirModalAcao('contatoEfetuado', solicitacao)"
                    class="text-xs bg-indigo-600 hover:bg-indigo-700 text-white px-2 py-1 rounded"
                    title="Contato efetuado"
                  >
                    Contato efetuado
                  </button>
                  <template v-if="solicitacao.status === 'AGUARDANDO_CONFIRMACAO' && podeEditar">
                    <button
                      type="button"
                      @click.stop="abrirModalAcao('aceiteConfirmacao', solicitacao)"
                      class="text-xs bg-emerald-600 hover:bg-emerald-700 text-white px-2 py-1 rounded"
                      title="Aceite"
                    >
                      Aceite
                    </button>
                    <button
                      type="button"
                      @click.stop="abrirModalAcao('recusaConfirmacao', solicitacao)"
                      class="text-xs bg-paper-danger hover:bg-paper-danger-hover text-white px-2 py-1 rounded"
                      title="Recusa"
                    >
                      Recusa
                    </button>
                    <button
                      type="button"
                      @click.stop="abrirModalAcao('semResposta', solicitacao)"
                      class="text-xs bg-paper-secondary hover:bg-paper-secondary-hover text-white px-2 py-1 rounded"
                      title="Sem resposta"
                    >
                      Sem resposta
                    </button>
                  </template>
                  <button
                    v-if="solicitacao.status === 'AGUARDANDO_REAGENDAMENTO' && podeEditar"
                    type="button"
                    @click.stop="abrirModalAcao('reagendado', solicitacao)"
                    class="text-xs bg-paper-warning hover:bg-paper-warning-hover text-white px-2 py-1 rounded"
                    title="Reagendado"
                  >
                    Reagendado
                  </button>
                  <button
                    v-if="solicitacao.status === 'AGENDADA' && podeEditar"
                    type="button"
                    @click.stop="abrirModalAcao('reagendado', solicitacao)"
                    class="text-xs bg-paper-warning hover:bg-paper-warning-hover text-white px-2 py-1 rounded"
                    title="Reagendado"
                  >
                    Reagendado
                  </button>
                  <button
                    v-if="podeEditar && solicitacao.status !== 'CANCELADA'"
                    type="button"
                    @click.stop="abrirModalAcao('cancelarRequisicao', solicitacao)"
                    class="text-xs bg-red-600 hover:bg-red-700 text-white px-2 py-1 rounded"
                    title="Cancelar requisição"
                  >
                    Cancelar
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="store.solicitacoes.length === 0 && !store.carregando">
              <td :colspan="colunasVisiveis.length + (podeEditar && visivel('selecao') ? 1 : 0)" class="px-3 py-8 text-center text-gray-500">Nenhuma solicitação encontrada para os filtros selecionados.</td>
            </tr>
          </tbody>
        </table>
        <LoadingIndicator v-if="store.carregando" />
      </div>

      <nav class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-gray-200 pt-4" aria-label="Paginação da fila">
        <p class="text-sm text-gray-600">
          Página <strong>{{ store.paginacao.pagina }}</strong> de {{ store.paginacao.totalPaginas }}
          · {{ store.paginacao.total }} solicitação(ões)
        </p>
        <div class="flex items-center gap-2">
          <Button variant="secondary" :disabled="store.paginacao.pagina <= 1 || store.carregando" @click="store.irParaPagina(store.paginacao.pagina - 1)">Anterior</Button>
          <span class="px-2 text-sm text-gray-600">20 por página</span>
          <Button variant="secondary" :disabled="store.paginacao.pagina >= store.paginacao.totalPaginas || store.carregando" @click="store.irParaPagina(store.paginacao.pagina + 1)">Próxima</Button>
        </div>
      </nav>
    </Card>

    <SolicitacaoDrawer
      :solicitacao="store.selecionada"
      :pode-editar="podeEditar"
      :erro="store.erro"
      :ocupado="store.carregando"
      @close="store.fechar()"
      @validar="validar"
      @contato="contatar"
    />

    <Modal :show="modalFila !== null" @close="fecharModalAcao">
      <template #header>
        <h2>{{ modalFila?.titulo }}</h2>
      </template>
      <p>{{ modalFila?.mensagem }}</p>
      <div v-if="modalFila && (modalFila.exigirJustificativa || modalFila.exigirDataContato)" class="mt-4">
        <label class="block text-sm font-medium text-gray-700" :for="'campo-acoes-fila'">
          {{ modalFila.exigirDataContato ? 'Data do contato' : 'Justificativa' }}
        </label>
        <input
          id="campo-acoes-fila"
          v-model="respostaModal"
          type="text"
          class="form-control mt-1"
          :placeholder="modalFila.exigirDataContato ? 'Data e hora do contato' : 'Descreva a justificativa'"
          :disabled="enviandoModal"
        />
      </div>
      <template #footer>
        <Button variant="secondary" :disabled="enviandoModal" @click="fecharModalAcao">Voltar</Button>
        <Button variant="primary" :disabled="enviandoModal || !modalValido" @click="confirmarModalAcao">{{ modalFila?.rotuloConfirmar }}</Button>
      </template>
    </Modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useToast } from 'vue-toastification';
import Button from '../components/Button.vue';
import Card from '../components/Card.vue';
import ColumnMenu from '../components/ColumnMenu.vue';
import DivergenciaBadge from '../components/DivergenciaBadge.vue';
import FilterBar from '../components/FilterBar.vue';
import LoadingIndicator from '../components/LoadingIndicator.vue';
import Modal from '../components/Modal.vue';
import PriorityBadge from '../components/PriorityBadge.vue';
import SolicitacaoDrawer from '../components/SolicitacaoDrawer.vue';
import StatusBadge from '../components/StatusBadge.vue';
import { REFERENCIA_EM } from '../config/tempo';
import { listarUnidadesSolicitantes } from '../services/sae';
import { useAuthStore } from '../stores/auth';
import { useSolicitacaoStore } from '../stores/solicitacao';
import type { OpcaoColuna, ResultadoContato, Solicitacao } from '../types/sae';
import { formatarDataHora, formatarDuracao, horasDesde } from '../utils/format';

const TODAS_COLUNAS: OpcaoColuna[] = [
  { chave: 'selecao', rotulo: '' },
  { chave: 'ordem', rotulo: '#' },
  { chave: 'prioridade', rotulo: 'Prioridade' },
  { chave: 'paciente', rotulo: 'Paciente / Prontuário' },
  { chave: 'unidade', rotulo: 'Unidade solicitante' },
  { chave: 'exames', rotulo: 'Exame(s)' },
  { chave: 'status', rotulo: 'Status' },
  { chave: 'tempo', rotulo: 'Tempo na fila' },
  { chave: 'divergencias', rotulo: 'Divergências' },
  { chave: 'acao', rotulo: 'Ação' },
];

const CHAVE_PREFERENCIA = 'sae.fila.colunas';

function colunasPadrao(): string[] {
  return TODAS_COLUNAS
    .map((coluna) => coluna.chave)
    .filter((chave) => chave !== 'divergencias' && chave !== 'acao');
}

function preferenciaInicial(): string[] {
  const padrao = colunasPadrao();
  try {
    const salvo = localStorage.getItem(CHAVE_PREFERENCIA);
    if (!salvo) return padrao;
    const interpretado: unknown = JSON.parse(salvo);
    if (!Array.isArray(interpretado)) return padrao;
    const validas = interpretado.filter((chave): chave is string =>
      typeof chave === 'string' && TODAS_COLUNAS.some((coluna) => coluna.chave === chave));
    return validas.length > 0 ? validas : padrao;
  } catch {
    return padrao;
  }
}

const store = useSolicitacaoStore();
const auth = useAuthStore();
const toast = useToast();
const tiposExame = ['Imagem', 'Laboratório', 'Medicina Nuclear', 'Fonoaudiologia', 'Outro'];
const unidadesSolicitantes = ref<string[]>([]);
const colunasVisiveis = ref<string[]>(preferenciaInicial());

const podeEditar = computed(() => auth.temPerfil('OPERADOR', 'CHEFIA', 'AREA_GESTORA', 'ADMIN_TI'));

// Seleção múltipla para edição em lote
const selecionados = ref<Set<string>>(new Set());
const selecionadosTodas = computed(() =>
  selecionados.value.size > 0 &&
  selecionados.value.size === store.solicitacoes.length,
);

function alternarSelecao(id: string): void {
  if (selecionados.value.has(id)) selecionados.value.delete(id);
  else selecionados.value.add(id);
}

function alternarSelecaoTodas(): void {
  if (selecionadosTodas.value) {
    selecionados.value.clear();
  } else {
    store.solicitacoes.forEach((s) => selecionados.value.add(s.id));
  }
}


watch(colunasVisiveis, (valor) => {
  try {
    localStorage.setItem(CHAVE_PREFERENCIA, JSON.stringify(valor));
  } catch {
    // Preferência não crítica: a tabela continua funcional sem persistência.
  }
});

function visivel(chave: string): boolean {
  return colunasVisiveis.value.includes(chave);
}

function restaurarColunas(): void {
  colunasVisiveis.value = colunasPadrao();
}

onMounted(() => {
  void store.carregar();
  void listarUnidadesSolicitantes()
    .then((unidades) => { unidadesSolicitantes.value = unidades; })
    .catch(() => { unidadesSolicitantes.value = []; });
});

async function validar(justificativa: string): Promise<void> {
  await store.validar(justificativa);
  if (!store.erro) toast.success('Dados validados e assinados eletronicamente.');
}

async function contatar(resultado: ResultadoContato, observacao: string): Promise<void> {
  await store.contatar(resultado, observacao);
  if (!store.erro) toast.info('Contato registrado no histórico.');
}

// ---- Modal de ação da coluna "Ação" (fluxo por status) ----

type AcaoFila =
  | 'marcacaoRealizada'
  | 'corrigirValidar'
  | 'contatoEfetuado'
  | 'aceiteConfirmacao'
  | 'recusaConfirmacao'
  | 'semResposta'
  | 'reagendado'
  | 'cancelarRequisicao';

interface EstadoModalFila {
  tipo: AcaoFila;
  solicitacao: Solicitacao;
  titulo: string;
  mensagem: string;
  exigirJustificativa?: boolean;
  exigirDataContato?: boolean;
  rotuloConfirmar: string;
}

interface ConfigModalFila {
  titulo: string;
  mensagem: string;
  rotuloConfirmar: string;
  exigirJustificativa?: boolean;
  exigirDataContato?: boolean;
}

const CONFIG_MODAL: Record<AcaoFila, ConfigModalFila> = {
  marcacaoRealizada: {
    titulo: 'Confirmar marcação realizada',
    mensagem: 'A marcação realizada registra a tentativa de contato do paciente. O status passa a aguardar confirmação.',
    rotuloConfirmar: 'Confirmar marcação',
  },
  corrigirValidar: {
    titulo: 'Corrigir e validar',
    mensagem: 'A solicitação retornou com divergências de dados. Informe a justificativa da correção.',
    rotuloConfirmar: 'Corrigir e validar',
    exigirJustificativa: true,
  },
  contatoEfetuado: {
    titulo: 'Contato efetuado',
    mensagem: 'Informe quando o contato com o paciente foi realizado.',
    rotuloConfirmar: 'Registrar contato',
    exigirDataContato: true,
  },
  aceiteConfirmacao: {
    titulo: 'Aceite da confirmação',
    mensagem: 'O paciente aceitou a data/hora de marcação; a solicitação é então agendada.',
    rotuloConfirmar: 'Confirmar aceite',
  },
  recusaConfirmacao: {
    titulo: 'Recusa da confirmação',
    mensagem: 'O paciente recusou a data/hora de marcação; a solicitação volta a aguardar reagendamento.',
    rotuloConfirmar: 'Confirmar recusa',
  },
  semResposta: {
    titulo: 'Sem resposta',
    mensagem: 'Nenhum contato foi possível realizar com o paciente.',
    rotuloConfirmar: 'Registrar sem resposta',
  },
  reagendado: {
    titulo: 'Reagendamento',
    mensagem: 'O paciente foi reagendado; o contato com o paciente voltará a ser registrado.',
    rotuloConfirmar: 'Confirmar reagendamento',
  },
  cancelarRequisicao: {
    titulo: 'Cancelar requisição',
    mensagem: 'Cancela a solicitação atual (exceto canceladas) e devolve o fluxo para recebida.',
    rotuloConfirmar: 'Cancelar requisição',
    exigirJustificativa: true,
  },
};

const modalFila = ref<EstadoModalFila | null>(null);
const respostaModal = ref('');
const enviandoModal = ref(false);

const modalValido = computed((): boolean => {
  const modal = modalFila.value;
  if (!modal) return false;
  if (modal.exigirJustificativa || modal.exigirDataContato) {
    return respostaModal.value.trim().length > 0;
  }
  return true;
});

function abrirModalAcao(tipo: AcaoFila, solicitacao: Solicitacao): void {
  const config = CONFIG_MODAL[tipo];
  modalFila.value = {
    tipo,
    solicitacao,
    titulo: config.titulo,
    mensagem: config.mensagem,
    exigirJustificativa: config.exigirJustificativa,
    exigirDataContato: config.exigirDataContato,
    rotuloConfirmar: config.rotuloConfirmar,
  };
  respostaModal.value = '';
}

function fecharModalAcao(): void {
  modalFila.value = null;
  respostaModal.value = '';
}

function descricaoToast(modal: EstadoModalFila): string {
  const protocolo = modal.solicitacao.protocolo;
  switch (modal.tipo) {
    case 'marcacaoRealizada':
      return `Marcação realizada: ${protocolo}`;
    case 'corrigirValidar':
      return `Corrigir e validar: ${protocolo}`;
    case 'contatoEfetuado':
      return `Contato efetuado: ${protocolo}`;
    case 'aceiteConfirmacao':
      return `Aceite registrado: ${protocolo}`;
    case 'recusaConfirmacao':
      return `Recusa registrada: ${protocolo}`;
    case 'semResposta':
      return `Sem resposta: ${protocolo}`;
    case 'reagendado':
      return `Reagendamento confirmado: ${protocolo}`;
    case 'cancelarRequisicao':
      return `Requisição cancelada: ${protocolo}`;
  }
}

function criarAcaoDesfazer(modal: EstadoModalFila): () => Promise<void> {
  switch (modal.tipo) {
    case 'marcacaoRealizada':
      // Reversão direta: cancelar a requisição devolve a solicitação ao fluxo RECEBIDA.
      return async () => {
        await store.cancelarRequisicao('Desfazer marcação realizada');
      };
    default:
      // Demais transições alteram apenas o status: re-sincroniza fila e solicitação.
      return async () => {
        await Promise.all([store.carregar(), store.abrir(modal.solicitacao.id)]);
      };
  }
}

async function confirmarModalAcao(): Promise<void> {
  const modal = modalFila.value;
  if (!modal || enviandoModal.value) return;
  enviandoModal.value = true;
  try {
    switch (modal.tipo) {
      case 'marcacaoRealizada':
        await store.marcacaoRealizada();
        break;
      case 'corrigirValidar':
        await store.corrigirValidar(respostaModal.value.trim());
        break;
      case 'contatoEfetuado':
        await store.contatoEfetuado(respostaModal.value.trim());
        break;
      case 'aceiteConfirmacao':
        await store.aceitarConfirmacao(respostaModal.value.trim() || undefined);
        break;
      case 'recusaConfirmacao':
        await store.recusarConfirmacao(respostaModal.value.trim() || undefined);
        break;
      case 'semResposta':
        await store.semResposta(respostaModal.value.trim() || undefined);
        break;
      case 'reagendado':
        await store.reagendado();
        break;
      case 'cancelarRequisicao':
        await store.cancelarRequisicao(respostaModal.value.trim());
        break;
    }
    if (store.erro) {
      fecharModalAcao();
      toast.error(store.erro);
      return;
    }
    fecharModalAcao();
    mostrarToastComDesfazer(descricaoToast(modal), criarAcaoDesfazer(modal));
  } finally {
    enviandoModal.value = false;
  }
}

// ---- Toast com ação de desfazer (visível por 4 segundos) ----

const TOAST_DESFAZER_TIMEOUT_MS = 4000;

let desfazerTimer: number | null = null;
let acaoDesfazer: (() => Promise<void>) | null = null;
let idToastDesfazer: string | number | null = null;

function mostrarToastComDesfazer(descricao: string, acao: () => Promise<void>): void {
  if (idToastDesfazer !== null) {
    toast.dismiss(idToastDesfazer);
  }
  acaoDesfazer = acao;
  const id = toast(descricao, {
    timeout: TOAST_DESFAZER_TIMEOUT_MS,
    closeOnClick: false,
    pauseOnHover: true,
    onClick: () => {
      desfazerUltimaAcao();
    },
  });
  idToastDesfazer = id;
  if (desfazerTimer) {
    window.clearTimeout(desfazerTimer);
  }
  desfazerTimer = window.setTimeout(() => {
    desfazerTimer = null;
    acaoDesfazer = null;
    idToastDesfazer = null;
    toast.dismiss(id);
  }, TOAST_DESFAZER_TIMEOUT_MS);
}

function desfazerUltimaAcao(): void {
  if (!acaoDesfazer) return;
  const acao = acaoDesfazer;
  acaoDesfazer = null;
  if (desfazerTimer) {
    window.clearTimeout(desfazerTimer);
    desfazerTimer = null;
  }
  void acao();
}
</script>

<style scoped>
.campo-lote {
  width: 100%;
  border-radius: 0.25rem;
  border: 1px solid #d1d5db;
  padding: 0.45rem 0.6rem;
  font-size: 0.875rem;
  background: #fffbf0;
}
.campo-lote:focus {
  outline: none;
  border-color: #f59e0b;
}
</style>
