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
      <Bar v-if="temDados" :data="dados" :options="opcoes" />
      <p v-else class="flex h-full items-center justify-center text-sm text-gray-400">
        Sem dados no período selecionado.
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { ChartOptions } from 'chart.js';
import { Bar } from 'vue-chartjs';
import { ANIMACAO, CORES, TOOLTIP } from '../../utils/chart';

const props = withDefaults(defineProps<{
  titulo: string;
  subtitulo?: string;
  rotulos: string[];
  valores: number[];
  cor?: string;
  /** Barras horizontais quando os rótulos são longos (tipos de exame, etapas). */
  horizontal?: boolean;
  altura?: number;
}>(), { subtitulo: '', cor: CORES.primary, horizontal: false, altura: 220 });

const temDados = computed(() => props.rotulos.length > 0);

const dados = computed(() => ({
  labels: props.rotulos,
  datasets: [{
    label: props.titulo,
    data: props.valores,
    backgroundColor: props.cor,
    hoverBackgroundColor: props.cor,
    borderRadius: 4,
    maxBarThickness: 28,
  }],
}));

/**
 * No eixo horizontal os papéis das escalas se invertem: a escala numérica vira
 * `x` (sempre com `beginAtZero`) e a de categorias vira `y`.
 */
const opcoes = computed<ChartOptions<'bar'>>(() => ({
  responsive: true,
  maintainAspectRatio: false,
  indexAxis: props.horizontal ? 'y' : 'x',
  plugins: {
    legend: { display: false },
    tooltip: TOOLTIP,
  },
  scales: props.horizontal
    ? {
        x: { beginAtZero: true, grid: { color: CORES.grade }, ticks: { color: CORES.texto, precision: 0 } },
        y: { grid: { color: CORES.grade }, ticks: { color: CORES.texto, autoSkip: false, maxRotation: 0 } },
      }
    : {
        x: { grid: { color: CORES.grade }, ticks: { color: CORES.texto, autoSkip: false, maxRotation: 0 } },
        y: { beginAtZero: true, grid: { color: CORES.grade }, ticks: { color: CORES.texto, precision: 0 } },
      },
  animation: ANIMACAO,
}));
</script>
