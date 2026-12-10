<template>
  <section class="rounded-lg bg-white p-5 shadow-paper">
    <header class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 class="text-sm font-semibold text-paper-text">{{ titulo }}</h3>
        <p v-if="subtitulo" class="text-xs text-gray-500">{{ subtitulo }}</p>
      </div>
      <slot name="acao" />
    </header>

    <div class="relative mt-4" :style="{ height: `${altura}px` }">
      <Line v-if="temDados" :data="dados" :options="opcoes" />
      <p v-else class="flex h-full items-center justify-center text-sm text-gray-400">
        Sem dados no período selecionado.
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { ChartOptions } from 'chart.js';
import { Line } from 'vue-chartjs';
import { ANIMACAO, CORES, TOOLTIP } from '../../utils/chart';

export interface SerieGrafico {
  nome: string;
  valores: number[];
  cor?: string;
}

const props = withDefaults(defineProps<{
  titulo: string;
  subtitulo?: string;
  rotulos: string[];
  series: SerieGrafico[];
  altura?: number;
}>(), { subtitulo: '', altura: 220 });

const temDados = computed(() => props.rotulos.length > 0);

const dados = computed(() => ({
  labels: props.rotulos,
  datasets: props.series.map((serie) => {
    const cor = serie.cor ?? CORES.primary;
    return {
      label: serie.nome,
      data: serie.valores,
      borderColor: cor,
      backgroundColor: `${cor}2e`,
      pointBackgroundColor: cor,
      pointBorderColor: cor,
      borderWidth: 2,
      pointRadius: 3,
      tension: 0.3,
      fill: true,
    };
  }),
}));

const opcoes = computed<ChartOptions<'line'>>(() => ({
  responsive: true,
  maintainAspectRatio: false,
  interaction: { mode: 'index', intersect: false },
  plugins: {
    legend: {
      position: 'bottom',
      labels: { usePointStyle: true, boxWidth: 8, color: CORES.texto },
    },
    tooltip: TOOLTIP,
  },
  scales: {
    x: { grid: { color: CORES.grade }, ticks: { color: CORES.texto, maxRotation: 0 } },
    y: { beginAtZero: true, grid: { color: CORES.grade }, ticks: { color: CORES.texto, precision: 0 } },
  },
  animation: ANIMACAO,
}));
</script>
