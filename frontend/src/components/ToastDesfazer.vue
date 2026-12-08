<template>
  <div class="flex items-center justify-between gap-4">
    <span class="text-sm">{{ descricao }}</span>
    <button
      type="button"
      class="shrink-0 rounded bg-white/25 px-2 py-1 text-xs font-bold uppercase tracking-wide transition hover:bg-white/40"
      @click="emit('desfazer')"
    >
      Desfazer
    </button>
  </div>
</template>

<script setup lang="ts">
defineProps<{ descricao: string }>();

const emit = defineEmits<{ (e: 'desfazer'): void }>();
</script>
