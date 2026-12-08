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
        :resumo="store.resumo"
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
                <AcoesFila :solicitacao="solicitacao" :pode-editar="podeEditar" />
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
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import AcoesFila from '../components/AcoesFila.vue';
import Button from '../components/Button.vue';
import Card from '../components/Card.vue';
import ColumnMenu from '../components/ColumnMenu.vue';
import DivergenciaBadge from '../components/DivergenciaBadge.vue';
import FilterBar from '../components/FilterBar.vue';
import LoadingIndicator from '../components/LoadingIndicator.vue';
import PriorityBadge from '../components/PriorityBadge.vue';
import SolicitacaoDrawer from '../components/SolicitacaoDrawer.vue';
import StatusBadge from '../components/StatusBadge.vue';
import { REFERENCIA_EM } from '../config/tempo';
import { listarUnidadesSolicitantes } from '../services/sae';
import { useAuthStore } from '../stores/auth';
import { useSolicitacaoStore } from '../stores/solicitacao';
import type { OpcaoColuna } from '../types/sae';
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
