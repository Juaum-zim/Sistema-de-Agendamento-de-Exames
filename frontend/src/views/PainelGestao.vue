<template>
  <div id="visao-painel" class="pdf-cores space-y-5">
    <div class="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      Indicadores calculados sobre o export AGHUX com referência em
      {{ formatarDataHora(REFERENCIA_EM) }}; não representam a produção atual do hospital.
    </div>

    <Card>
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 class="text-xl font-bold text-paper-text">Painel de Gestão</h2>
            <p class="text-sm text-gray-500">
              Indicadores operacionais da Central de Marcação de Exames
              <span v-if="horaAtualizacao"> · atualizado às {{ horaAtualizacao }}</span>
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2" data-pdf-oculto>
            <Button
              variant="secondary"
              :disabled="store.carregando"
              @click="store.aoFiltrar()"
            >
              Atualizar
            </Button>
            <Button
              variant="primary"
              :loading="gerandoPdf"
              :disabled="store.carregando || !store.indicadores"
              @click="exportarPdf"
            >
              Gerar PDF
            </Button>
          </div>
        </div>

        <div class="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3" data-pdf-oculto>
          <select
            v-model="store.filtros.periodo"
            class="form-control"
            aria-label="Período dos indicadores"
            @change="store.aoFiltrar()"
          >
            <option value="24">Últimas 24 h</option>
            <option value="72">Últimas 72 h</option>
            <option value="168">Últimos 7 dias</option>
            <option value="720">Últimos 30 dias</option>
            <option value="todos">Todo o período</option>
          </select>
          <FiltroMultiSelect
            v-model="store.filtros.tipoExame"
            :opcoes="tiposExame"
            rotulo="Tipo de exame"
            placeholder="Todos os tipos"
            @selecionar="store.aoFiltrar()"
          />
          <FiltroMultiSelect
            v-model="store.filtros.unidadeSolicitante"
            :opcoes="unidadesSolicitantes"
            rotulo="Unidade solicitante"
            placeholder="Todas as unidades"
            @selecionar="store.aoFiltrar()"
          />
        </div>

        <div v-if="filtrosAtivos.length" class="mt-3 flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold uppercase tracking-wide text-gray-500">Recorte:</span>
          <button
            v-for="chip in filtrosAtivos"
            :key="chip.chave"
            type="button"
            class="inline-flex items-center gap-1.5 rounded-full bg-paper-primary/10 px-3 py-1 text-xs font-semibold text-paper-primary transition hover:bg-paper-primary/20"
            :title="`Remover filtro ${chip.rotulo}`"
            @click="chip.limpar()"
          >
            {{ chip.rotulo }}
            <span aria-hidden="true">×</span>
          </button>
          <button
            type="button"
            class="text-xs font-semibold text-gray-500 underline transition hover:text-paper-text"
            @click="store.limparFiltros()"
          >
            Limpar tudo
          </button>
        </div>
      </template>

      <p v-if="store.erro" class="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">
        {{ store.erro }}
      </p>

      <p v-if="erroPdf" class="mt-3 flex flex-wrap items-center gap-3 rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        {{ erroPdf }}
        <Button variant="secondary" size="sm" @click="imprimirVisao">Imprimir visão</Button>
      </p>

      <div
        v-if="store.indicadores"
        class="mt-5 space-y-5 transition-opacity"
        :class="{ 'opacity-60': store.carregando }"
      >
        <!-- KPIs da Seção 8 da especificação + taxa de conversão -->
        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <KpiCard
            titulo="Solicitações pendentes"
            :valor="indicadores.pendentes"
            detalhe="Aguardando validação, contato ou agendamento"
            cor="primary"
          />
          <KpiCard
            titulo="Tempo médio de validação"
            :valor="`${indicadores.tempoMedioValidacao} h`"
            detalhe="Do recebimento até a validação do operador"
            cor="info"
          />
          <KpiCard
            titulo="Exames agendados"
            :valor="indicadores.agendados"
            :detalhe="`Média de ${indicadores.tempoMedioAgendamento} h até a marcação`"
            cor="success"
          />
          <KpiCard
            titulo="Taxa de conversão"
            :valor="`${indicadores.taxaConversao}%`"
            detalhe="Recebidas no período que já saíram agendadas"
            cor="primary"
          />
          <KpiCard
            titulo="Taxa de erro pós-envio"
            :valor="`${indicadores.taxaErro}%`"
            detalhe="Formulários com inconsistências ou divergências"
            cor="warning"
          />
          <KpiCard
            titulo="Gargalos da fila"
            :valor="totalEmGargalo"
            :detalhe="detalheGargalo"
            cor="danger"
          />
        </div>

        <!-- Evolução diária e donut de status (drill-down) -->
        <div class="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <GraficoLinha
            class="xl:col-span-2"
            titulo="Evolução diária"
            subtitulo="Solicitações recebidas × exames agendados nas 7 últimas datas com dados"
            :rotulos="rotulosEvolucao"
            :series="seriesEvolucao"
          />
          <GraficoDonut
            titulo="Distribuição por status"
            subtitulo="Clique para recortar o painel"
            :fatias="indicadores.porStatus"
            :selecionado="store.filtros.status"
            @selecionar="store.aplicarStatus"
          />
        </div>

        <!-- Volume por tipo e ranking de unidades -->
        <div class="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <GraficoBarras
            titulo="Volume por tipo de exame"
            subtitulo="Solicitações pendentes"
            horizontal
            :rotulos="rotulosTipo"
            :valores="valoresTipo"
            :altura="260"
          />
          <Card class="xl:col-span-2">
            <template #header>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 class="font-semibold text-paper-text">Top unidades solicitantes</h3>
                  <p class="text-xs text-gray-500">Onde se concentram as pendências do recorte</p>
                </div>
              </div>
            </template>
            <DataTable
              :headers="COLUNAS_UNIDADES"
              :items="linhasUnidades"
              ordenavel
              :sort-key="ordenacoes.unidades?.chave ?? ''"
              :sort-dir="ordenacoes.unidades?.direcao ?? 'desc'"
              @sort="aoOrdenar('unidades', $event)"
            >
              <template #celula="{ header, item }">
                <span v-if="header.value === 'unidade'" class="font-medium text-gray-800">{{ item.unidade }}</span>
                <span v-else-if="header.value === 'pendentes'" class="font-semibold text-paper-text">{{ item.pendentes }}</span>
                <span v-else-if="header.value === 'taxaErro'">{{ item.taxaErro }}%</span>
                <span v-else>{{ item.tempoMedioValidacao }} h</span>
              </template>
            </DataTable>
          </Card>
        </div>

        <!-- Aging, gargalos e desfechos -->
        <div class="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <Card>
            <template #header>
              <h3 class="font-semibold text-paper-text">Aging por prioridade</h3>
              <p class="text-xs text-gray-500">Espera desde o recebimento, em horas</p>
            </template>
            <DataTable
              :headers="COLUNAS_AGING"
              :items="linhasAging"
              ordenavel
              :sort-key="ordenacoes.aging?.chave ?? ''"
              :sort-dir="ordenacoes.aging?.direcao ?? 'desc'"
              @sort="aoOrdenar('aging', $event)"
            >
              <template #celula="{ header, item }">
                <PriorityBadge v-if="header.value === 'faixa'" :prioridade="item.faixa" />
                <span v-else-if="header.value === 'quantidade'" class="font-semibold text-paper-text">{{ item.quantidade }}</span>
                <span v-else>{{ item[header.value] }} h</span>
              </template>
            </DataTable>
          </Card>

          <Card>
            <template #header>
              <h3 class="font-semibold text-paper-text">Gargalos da fila</h3>
              <p class="text-xs text-gray-500">Etapa × unidade com maior idade média</p>
            </template>
            <DataTable
              :headers="COLUNAS_GARGALOS"
              :items="linhasGargalos"
              ordenavel
              :sort-key="ordenacoes.gargalos?.chave ?? ''"
              :sort-dir="ordenacoes.gargalos?.direcao ?? 'desc'"
              @sort="aoOrdenar('gargalos', $event)"
            >
              <template #celula="{ header, item }">
                <span v-if="header.value === 'etapa'" class="font-medium text-gray-800">{{ rotuloStatus(item.etapa) }}</span>
                <span v-else-if="header.value === 'quantidade'">{{ item.quantidade }} solic.</span>
                <span v-else-if="header.value === 'horas'" class="font-semibold text-paper-text">{{ item.horas }} h</span>
                <span v-else class="text-gray-600">{{ item.unidadeSolicitante }}</span>
              </template>
            </DataTable>
          </Card>

          <Card>
            <template #header>
              <h3 class="font-semibold text-paper-text">Desfechos de contato</h3>
              <p class="text-xs text-gray-500">Contatos realizados no período</p>
            </template>
            <DataTable :headers="COLUNAS_DESFECHOS" :items="linhasDesfechos">
              <template #celula="{ header, item }">
                <span
                  v-if="header.value === 'resultado'"
                  class="inline-flex items-center gap-2"
                >
                  <span
                    class="h-2.5 w-2.5 shrink-0 rounded-full"
                    :style="{ backgroundColor: corDesfecho(item.resultado) }"
                    aria-hidden="true"
                  />
                  {{ rotuloDesfecho(item.resultado) }}
                </span>
                <span v-else class="flex items-center gap-2">
                  <span class="h-2 w-20 overflow-hidden rounded-full bg-gray-100">
                    <span
                      class="block h-2 rounded-full"
                      :style="{
                        width: `${percentualDesfecho(item.quantidade)}%`,
                        backgroundColor: corDesfecho(item.resultado),
                      }"
                    />
                  </span>
                  <span class="font-semibold text-paper-text">{{ item.quantidade }}</span>
                  <span class="text-xs text-gray-400">{{ percentualDesfecho(item.quantidade) }}%</span>
                </span>
              </template>
            </DataTable>
          </Card>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-white p-5 shadow-paper">
          <div>
            <h3 class="font-semibold text-paper-text">Próxima ação</h3>
            <p class="mt-1 text-sm text-gray-600">
              Abra a fila para tratar as solicitações mais prioritárias primeiro.
            </p>
          </div>
          <router-link to="/fila">
            <Button variant="primary">Abrir fila de marcação</Button>
          </router-link>
        </div>
      </div>

      <LoadingIndicator v-else-if="store.carregando" />
      <p v-else class="text-sm text-gray-500">Nenhum indicador carregado.</p>
    </Card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import Button from '../components/Button.vue';
import Card from '../components/Card.vue';
import DataTable from '../components/DataTable.vue';
import FiltroMultiSelect from '../components/FiltroMultiSelect.vue';
import GraficoBarras from '../components/graficos/GraficoBarras.vue';
import GraficoDonut from '../components/graficos/GraficoDonut.vue';
import GraficoLinha from '../components/graficos/GraficoLinha.vue';
import KpiCard from '../components/KpiCard.vue';
import LoadingIndicator from '../components/LoadingIndicator.vue';
import PriorityBadge from '../components/PriorityBadge.vue';
import { REFERENCIA_EM } from '../config/tempo';
import { tiposExameDisponiveis } from '../mocks/fixtures';
import { listarUnidadesSolicitantes } from '../services/sae';
import { usePainelStore } from '../stores/painel';
import { ROTULOS_STATUS, type Indicadores } from '../types/sae';
import { CORES, CORES_DESFECHO } from '../utils/chart';
import { formatarDataHora } from '../utils/format';
import { alternarOrdenacao, ordenarPor, type Ordenacao } from '../utils/ordenar';
import { gerarPdf, imprimirVisao } from '../utils/pdf';

const store = usePainelStore();
const tiposExame = tiposExameDisponiveis;
const unidadesSolicitantes = ref<string[]>([]);

const COLUNAS_UNIDADES = [
  { text: 'Unidade solicitante', value: 'unidade' },
  { text: 'Pendentes', value: 'pendentes' },
  { text: 'Tempo médio de validação', value: 'tempoMedioValidacao' },
  { text: 'Taxa de erro', value: 'taxaErro' },
];
const COLUNAS_AGING = [
  { text: 'Prioridade', value: 'faixa' },
  { text: 'Solicitações', value: 'quantidade' },
  { text: 'Mín.', value: 'minHoras' },
  { text: 'Médio', value: 'mediaHoras' },
  { text: 'Máx.', value: 'maxHoras' },
];
const COLUNAS_GARGALOS = [
  { text: 'Etapa', value: 'etapa' },
  { text: 'Unidade', value: 'unidadeSolicitante' },
  { text: 'Solicitações', value: 'quantidade' },
  { text: 'Espera média', value: 'horas' },
];
const COLUNAS_DESFECHOS = [
  { text: 'Desfecho', value: 'resultado' },
  { text: 'Quantidade', value: 'quantidade' },
];

/** Ordenação independente de cada tabela (null = ordem devolvida pela API). */
interface OrdenacoesTabelas {
  unidades: Ordenacao | null;
  aging: Ordenacao | null;
  gargalos: Ordenacao | null;
}

const ordenacoes = ref<OrdenacoesTabelas>({
  unidades: { chave: 'pendentes', direcao: 'desc' },
  aging: null,
  gargalos: { chave: 'horas', direcao: 'desc' },
});

/** Valores neutros enquanto a primeira carga não termina (evita checagem no template). */
const INDICADORES_VAZIOS: Indicadores = {
  pendentes: 0,
  tempoMedioValidacao: 0,
  agendados: 0,
  taxaErro: 0,
  taxaConversao: 0,
  tempoMedioAgendamento: 0,
  gargalos: [],
  porTipo: [],
  porPrioridade: [],
  porStatus: [],
  evolucao: [],
  evolucaoAgendadas: [],
  topUnidades: [],
  agingPrioridade: [],
  desfechosContato: [],
};

const indicadores = computed(() => store.indicadores ?? INDICADORES_VAZIOS);
const rotulosStatus = ROTULOS_STATUS as unknown as Record<string, string>;

function rotuloStatus(chave: string): string {
  return rotulosStatus[chave] ?? chave;
}

function rotuloDesfecho(chave: string): string {
  return {
    ACEITE: 'Aceite',
    RECUSA: 'Recusa',
    SEM_RESPOSTA: 'Sem resposta',
  }[chave] ?? chave;
}

function corDesfecho(chave: string): string {
  return CORES_DESFECHO[chave] ?? '#94a3b8';
}

const horaAtualizacao = computed(() => (store.atualizadoEm
  ? new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' })
    .format(new Date(store.atualizadoEm))
  : ''));

const rotulosEvolucao = computed(() => indicadores.value.evolucao.map((ponto) => ponto.rotulo));
const seriesEvolucao = computed(() => [
  {
    nome: 'Recebidas',
    valores: indicadores.value.evolucao.map((ponto) => ponto.valor),
    cor: CORES.info,
  },
  {
    nome: 'Agendadas',
    valores: indicadores.value.evolucaoAgendadas.map((ponto) => ponto.valor),
    cor: CORES.success,
  },
]);

const rotulosTipo = computed(() => indicadores.value.porTipo.map((ponto) => ponto.rotulo));
const valoresTipo = computed(() => indicadores.value.porTipo.map((ponto) => ponto.valor));

const totalEmGargalo = computed(() => indicadores.value.gargalos
  .reduce((soma, gargalo) => soma + gargalo.quantidade, 0));

const detalheGargalo = computed(() => {
  const maior = indicadores.value.gargalos[0];
  return maior
    ? `Maior: ${rotuloStatus(maior.etapa)} · ${maior.horas} h paradas`
    : 'Nenhuma etapa parada no período';
});

/** Linhas das tabelas: `id` é exigido pelo `DataTable` para a chave do `v-for`. */
const linhasUnidades = computed(() => ordenarPor(
  indicadores.value.topUnidades.map((item) => ({ ...item, id: item.unidade })),
  ordenacoes.value.unidades,
));
const linhasAging = computed(() => ordenarPor(
  indicadores.value.agingPrioridade.map((item) => ({ ...item, id: item.faixa })),
  ordenacoes.value.aging,
));
const linhasGargalos = computed(() => ordenarPor(
  indicadores.value.gargalos.map((item, indice) => ({
    ...item,
    id: `${item.etapa}-${item.unidadeSolicitante}-${indice}`,
  })),
  ordenacoes.value.gargalos,
));
const linhasDesfechos = computed(() => indicadores.value.desfechosContato
  .map((item) => ({ ...item, id: item.resultado })));

const totalDesfechos = computed(() => linhasDesfechos.value
  .reduce((soma, item) => soma + item.quantidade, 0));

function percentualDesfecho(quantidade: number): number {
  if (!totalDesfechos.value) return 0;
  return Math.round((quantidade / totalDesfechos.value) * 100);
}

function aoOrdenar(tabela: keyof OrdenacoesTabelas, chave: string): void {
  ordenacoes.value[tabela] = alternarOrdenacao(ordenacoes.value[tabela], chave);
}

const ROTULOS_PERIODO: Record<string, string> = {
  '24': 'Últimas 24 h',
  '72': 'Últimas 72 h',
  '168': 'Últimos 7 dias',
  '720': 'Últimos 30 dias',
  todos: 'Todo o período',
};

interface ChipFiltro {
  chave: string;
  rotulo: string;
  limpar: () => void;
}

/** "Tipo: Imagem" com um valor; "Tipo: Imagem +2" quando há vários marcados. */
function rotuloSelecao(prefixo: string, valores: string[]): string {
  const excedente = valores.length - 1;
  return excedente > 0
    ? `${prefixo}: ${valores[0]} +${excedente}`
    : `${prefixo}: ${valores[0]}`;
}

/** Filtros aplicados, exibidos como chips removíveis no cabeçalho. */
const filtrosAtivos = computed<ChipFiltro[]>(() => {
  const chips: ChipFiltro[] = [];
  const { periodo, tipoExame, unidadeSolicitante, status } = store.filtros;

  if (periodo !== '168') {
    chips.push({
      chave: 'periodo',
      rotulo: ROTULOS_PERIODO[periodo] ?? periodo,
      limpar: () => { store.filtros.periodo = '168'; store.aoFiltrar(); },
    });
  }
  if (tipoExame.length) {
    chips.push({
      chave: 'tipoExame',
      rotulo: rotuloSelecao('Tipo', tipoExame),
      limpar: () => { store.filtros.tipoExame = []; store.aoFiltrar(); },
    });
  }
  if (unidadeSolicitante.length) {
    chips.push({
      chave: 'unidadeSolicitante',
      rotulo: rotuloSelecao('Unidade', unidadeSolicitante),
      limpar: () => { store.filtros.unidadeSolicitante = []; store.aoFiltrar(); },
    });
  }
  if (status) {
    chips.push({
      chave: 'status',
      rotulo: `Status: ${rotuloStatus(status)}`,
      limpar: () => store.aplicarStatus(status),
    });
  }
  return chips;
});

/** Descrição textual do recorte, impressa no cabeçalho do PDF. */
function descricaoRecorte(): string {
  const partes = [ROTULOS_PERIODO[store.filtros.periodo] ?? store.filtros.periodo];
  if (store.filtros.tipoExame.length) {
    partes.push(`tipo ${store.filtros.tipoExame.join(', ')}`);
  }
  if (store.filtros.unidadeSolicitante.length) {
    partes.push(`unidade ${store.filtros.unidadeSolicitante.join(', ')}`);
  }
  if (store.filtros.status) partes.push(`status ${rotuloStatus(store.filtros.status)}`);
  return partes.join(' · ');
}

const gerandoPdf = ref(false);
const erroPdf = ref('');

async function exportarPdf(): Promise<void> {
  const alvo = document.getElementById('visao-painel');
  if (!alvo) return;
  gerandoPdf.value = true;
  erroPdf.value = '';
  try {
    await gerarPdf(alvo, {
      titulo: 'Painel de Gestão — SAE-HC',
      subtitulo: `Recorte: ${descricaoRecorte()} · referência AGHUX ${formatarDataHora(REFERENCIA_EM)}`,
      nomeArquivo: `painel-gestao-${new Date().toISOString().slice(0, 10)}`,
    });
  } catch (e) {
    console.error('Falha ao gerar o PDF do painel:', e);
    erroPdf.value = 'Não foi possível capturar a visão para o PDF. Use a impressão do navegador.';
  } finally {
    gerandoPdf.value = false;
  }
}

onMounted(() => {
  void store.carregar();
  void listarUnidadesSolicitantes()
    .then((unidades) => { unidadesSolicitantes.value = unidades; })
    .catch(() => { unidadesSolicitantes.value = []; });
});
</script>
