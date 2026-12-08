<template>
  <div class="grid grid-cols-1 gap-3 md:grid-cols-3 xl:grid-cols-5">
    <input
      :value="busca"
      class="form-control"
      placeholder="Buscar por paciente, prontuário, protocolo ou exame"
      aria-label="Buscar solicitações"
      @input="aoBusca"
    />
    <select :value="status" class="form-control" aria-label="Filtrar por status" @change="aoStatus">
      <option value="">{{ comContagem('Todos os status', total(resumo?.status)) }}</option>
      <option v-for="(rotulo, chave) in ROTULOS_STATUS" :key="chave" :value="chave">
        {{ comContagem(rotulo, contagem(resumo?.status, chave)) }}
      </option>
    </select>
    <select :value="tipoExame" class="form-control" aria-label="Filtrar por tipo de exame" @change="aoTipo">
      <option value="">{{ comContagem('Todos os tipos', total(resumo?.tipoExame)) }}</option>
      <option v-for="tipo in tiposExame" :key="tipo" :value="tipo">
        {{ comContagem(tipo, contagem(resumo?.tipoExame, tipo)) }}
      </option>
    </select>
    <select :value="unidadeSolicitante" class="form-control" aria-label="Filtrar por unidade solicitante" @change="aoUnidade">
      <option value="">{{ comContagem('Todas as unidades solicitantes', total(resumo?.unidadeSolicitante)) }}</option>
      <option v-for="unidade in unidadesSolicitantes" :key="unidade" :value="unidade">
        {{ comContagem(unidade, contagem(resumo?.unidadeSolicitante, unidade)) }}
      </option>
    </select>
    <div class="flex gap-2">
      <select :value="periodo" class="form-control" aria-label="Filtrar por período" @change="aoPeriodo">
        <option value="24">{{ comContagem('Últimas 24 h', contagem(resumo?.periodo, '24')) }}</option>
        <option value="72">{{ comContagem('Últimas 72 h', contagem(resumo?.periodo, '72')) }}</option>
        <option value="168">{{ comContagem('Últimos 7 dias', contagem(resumo?.periodo, '168')) }}</option>
        <option value="720">{{ comContagem('Últimos 30 dias', contagem(resumo?.periodo, '720')) }}</option>
        <option value="todos">{{ comContagem('Todo o período', contagem(resumo?.periodo, 'todos')) }}</option>
      </select>
      <Button variant="primary" @click="emit('filtrar')">Filtrar</Button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ROTULOS_STATUS, type ResumoFila } from '../types/sae';
import Button from './Button.vue';

defineProps<{
  busca: string;
  status: string;
  tipoExame: string;
  unidadeSolicitante: string;
  periodo: string;
  tiposExame: string[];
  unidadesSolicitantes: string[];
  /** Contagens por valor de cada filtro; `null` enquanto não carregadas. */
  resumo?: ResumoFila | null;
}>();

const emit = defineEmits<{
  (e: 'update:busca', valor: string): void;
  (e: 'update:status', valor: string): void;
  (e: 'update:tipoExame', valor: string): void;
  (e: 'update:unidadeSolicitante', valor: string): void;
  (e: 'update:periodo', valor: string): void;
  (e: 'filtrar'): void;
}>();

/** Soma das contagens de uma faceta (opção "Todos"). */
function total(mapa?: Record<string, number> | null): number | undefined {
  if (!mapa) return undefined;
  return Object.values(mapa).reduce((soma, quantidade) => soma + quantidade, 0);
}

/** Contagem de um valor específico; `0` quando a faceta já está carregada. */
function contagem(mapa: Record<string, number> | null | undefined, chave: string): number | undefined {
  if (!mapa) return undefined;
  return mapa[chave] ?? 0;
}

/** Monta "Rótulo (30)", exibindo apenas o rótulo enquanto não há contagem. */
function comContagem(rotulo: string, quantidade: number | undefined): string {
  return quantidade === undefined ? rotulo : `${rotulo} (${quantidade})`;
}

function aoBusca(evento: Event): void {
  emit('update:busca', (evento.target as HTMLInputElement).value);
}

function aoStatus(evento: Event): void {
  emit('update:status', (evento.target as HTMLSelectElement).value);
}

function aoTipo(evento: Event): void {
  emit('update:tipoExame', (evento.target as HTMLSelectElement).value);
}

function aoUnidade(evento: Event): void {
  emit('update:unidadeSolicitante', (evento.target as HTMLSelectElement).value);
}

function aoPeriodo(evento: Event): void {
  emit('update:periodo', (evento.target as HTMLSelectElement).value);
}
</script>
