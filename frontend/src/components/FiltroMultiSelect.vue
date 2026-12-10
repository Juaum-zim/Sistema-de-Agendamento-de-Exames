<template>
  <div class="relative w-full">
    <!-- Gatilho: visual idêntico aos selects do sistema (form-control). -->
    <button
      type="button"
      class="form-control flex items-center justify-between gap-2 text-left"
      :aria-label="rotulo"
      :aria-expanded="aberto"
      aria-haspopup="listbox"
      @click="aberto = !aberto"
    >
      <span
        class="min-w-0 flex-1 truncate"
        :class="modelValue.length ? 'text-paper-text' : 'text-gray-400'"
      >
        {{ rotuloValor }}
      </span>
      <ChevronDownIcon class="h-4 w-4 shrink-0 text-gray-400" aria-hidden="true" />
    </button>

    <template v-if="aberto">
      <!-- Camada que fecha o dropdown ao clicar fora (mesmo padrão do ColumnMenu). -->
      <div class="fixed inset-0 z-20" @click="aberto = false"></div>
      <div
        class="absolute left-0 right-0 top-full z-30 mt-1 max-h-64 overflow-y-auto rounded-lg border border-gray-200 bg-white p-2 shadow-lg"
        role="listbox"
        :aria-label="rotulo"
      >
        <div class="mb-1 flex items-center justify-between border-b border-gray-100 pb-1.5">
          <p class="text-xs font-semibold uppercase tracking-wide text-gray-500">{{ rotulo }}</p>
          <button
            v-if="modelValue.length"
            type="button"
            class="text-xs font-semibold text-paper-primary hover:underline"
            @click="limpar"
          >
            Limpar
          </button>
        </div>
        <label
          v-for="opcao in opcoes"
          :key="opcao"
          class="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
        >
          <input
            type="checkbox"
            class="h-4 w-4 rounded border-gray-300 text-paper-primary"
            :checked="modelValue.includes(opcao)"
            @change="alternar(opcao)"
          />
          <span class="min-w-0 flex-1 truncate" :title="opcao">{{ opcao }}</span>
        </label>
        <p v-if="!opcoes.length" class="px-2 py-1.5 text-sm text-gray-400">
          Nenhuma opção disponível.
        </p>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { ChevronDownIcon } from '@heroicons/vue/24/outline';

const props = defineProps<{
  /** Valores marcados (v-model); vazio = sem restrição (todos). */
  modelValue: string[];
  /** Opções disponíveis para marcação. */
  opcoes: string[];
  /** Rótulo acessível e título interno do painel. */
  rotulo: string;
  /** Texto do gatilho quando nada está marcado. */
  placeholder: string;
}>();

const emit = defineEmits<{
  'update:modelValue': [valor: string[]];
  /** Emitido após cada alteração, para o chamador recarregar os indicadores. */
  selecionar: [];
}>();

const aberto = ref(false);

/** Placeholder → valor único → primeiro valor + quantos outros. */
const rotuloValor = computed(() => {
  if (!props.modelValue.length) return props.placeholder;
  if (props.modelValue.length === 1) return props.modelValue[0];
  return `${props.modelValue[0]} +${props.modelValue.length - 1}`;
});

function alternar(opcao: string): void {
  const novo = props.modelValue.includes(opcao)
    ? props.modelValue.filter((valor) => valor !== opcao)
    : [...props.modelValue, opcao];
  emit('update:modelValue', novo);
  emit('selecionar');
}

function limpar(): void {
  emit('update:modelValue', []);
  emit('selecionar');
}
</script>
