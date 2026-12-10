<template>
  <section class="rounded-lg bg-white p-5 shadow-paper">
    <header class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 class="text-sm font-semibold text-paper-text">{{ titulo }}</h3>
        <p v-if="subtitulo" class="text-xs text-gray-500">{{ subtitulo }}</p>
      </div>
      <slot name="acao" />
    </header>

    <div v-if="temDados" class="mt-4 grid grid-cols-1 items-center gap-4 sm:grid-cols-2">
      <div class="relative h-48">
        <Doughnut :data="dados" :options="opcoes" />
      </div>
      <ul class="space-y-1">
        <li v-for="fatia in fatias" :key="fatia.rotulo">
          <button
            type="button"
            class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs transition hover:bg-gray-50"
            :class="{ 'bg-gray-100 font-semibold': selecionado === fatia.rotulo }"
            :aria-pressed="selecionado === fatia.rotulo"
            @click="emit('selecionar', fatia.rotulo)"
          >
            <span
              class="h-2.5 w-2.5 shrink-0 rounded-full"
              :style="{ backgroundColor: corStatus(fatia.rotulo) }"
              aria-hidden="true"
            />
            <span class="truncate text-gray-600">{{ rotuloStatus(fatia.rotulo) }}</span>
            <span class="ml-auto shrink-0 font-semibold text-paper-text">
              {{ fatia.valor }}
              <span class="font-normal text-gray-400">({{ percentual(fatia.valor) }}%)</span>
            </span>
          </button>
        </li>
      </ul>
    </div>
    <p v-else class="mt-4 flex h-48 items-center justify-center text-sm text-gray-400">
      Sem dados no período selecionado.
    </p>

    <p class="mt-3 text-xs text-gray-400">
      Clique em um status (ou em um pedaço do gráfico) para recortar o painel inteiro.
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { ChartOptions } from 'chart.js';
import { Doughnut } from 'vue-chartjs';
import { ROTULOS_STATUS } from '../../types/sae';
import { ANIMACAO, CORES, TOOLTIP, corStatus } from '../../utils/chart';

const props = withDefaults(defineProps<{
  titulo: string;
  subtitulo?: string;
  fatias: { rotulo: string; valor: number }[];
  /** Status atualmente aplicado como filtro do painel. */
  selecionado?: string;
}>(), { subtitulo: '', selecionado: '' });

const emit = defineEmits<{ (e: 'selecionar', rotulo: string): void }>();

const rotulos = ROTULOS_STATUS as unknown as Record<string, string>;

/** Chave de status → rótulo em pt-BR; valores desconhecidos passam adiante. */
function rotuloStatus(chave: string): string {
  return rotulos[chave] ?? chave;
}

const total = computed(() => props.fatias.reduce((soma, fatia) => soma + fatia.valor, 0));
const temDados = computed(() => total.value > 0);

function percentual(valor: number): number {
  if (!total.value) return 0;
  return Math.round((valor / total.value) * 100);
}

const dados = computed(() => ({
  labels: props.fatias.map((fatia) => rotuloStatus(fatia.rotulo)),
  datasets: [{
    data: props.fatias.map((fatia) => fatia.valor),
    backgroundColor: props.fatias.map((fatia) => corStatus(fatia.rotulo)),
    borderColor: CORES.superficie,
    borderWidth: 2,
    hoverOffset: 6,
  }],
}));

const opcoes = computed<ChartOptions<'doughnut'>>(() => ({
  responsive: true,
  maintainAspectRatio: false,
  cutout: '62%',
  plugins: {
    legend: { display: false },
    tooltip: {
      ...TOOLTIP,
      callbacks: {
        label: (contexto) => ` ${rotuloStatus(String(contexto.label))}: ${contexto.parsed}`,
      },
    },
  },
  animation: ANIMACAO,
  onClick: (_evento, elementos) => {
    const indice = elementos[0]?.index;
    const fatia = indice === undefined ? undefined : props.fatias[indice];
    if (fatia) emit('selecionar', fatia.rotulo);
  },
}));
</script>
