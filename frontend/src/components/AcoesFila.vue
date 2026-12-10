<template>
  <div class="flex flex-wrap items-center gap-2" @click.stop>
    <Button
      v-if="status === 'RECEBIDA' && podeEditar"
      variant="success"
      :size="tamanho"
      title="Marcação realizada"
      @click="abrir('marcacaoRealizada')"
    >
      Marcação realizada
    </Button>
    <Button
      v-if="status === 'PENDENTE_CORRECAO' && podeEditar"
      variant="warning"
      :size="tamanho"
      title="Corrigir e validar"
      @click="abrir('corrigirValidar')"
    >
      Corrigir e validar
    </Button>
    <Button
      v-if="status === 'AGUARDANDO_CONTATO' && podeEditar"
      variant="info"
      :size="tamanho"
      title="Contato efetuado"
      @click="abrir('contatoEfetuado')"
    >
      Contato efetuado
    </Button>
    <template v-if="status === 'AGUARDANDO_CONFIRMACAO' && podeEditar">
      <Button variant="success" :size="tamanho" title="Aceite" @click="abrir('aceiteConfirmacao')">
        Aceite
      </Button>
      <Button variant="danger" :size="tamanho" title="Recusa" @click="abrir('recusaConfirmacao')">
        Recusa
      </Button>
      <Button variant="secondary" :size="tamanho" title="Sem resposta" @click="abrir('semResposta')">
        Sem resposta
      </Button>
    </template>
    <Button
      v-if="(status === 'AGUARDANDO_REAGENDAMENTO' || status === 'AGENDADA') && podeEditar"
      variant="warning"
      :size="tamanho"
      title="Reagendado"
      @click="abrir('reagendado')"
    >
      Reagendado
    </Button>
    <Button
      v-if="podeEnviarWhatsApp"
      variant="info"
      :size="tamanho"
      title="Enviar mensagem no WhatsApp (click-to-chat)"
      @click="abrir('enviarWhatsApp')"
    >
      WhatsApp
    </Button>
    <Button
      v-if="status !== 'CANCELADA' && podeEditar"
      variant="danger"
      :size="tamanho"
      title="Cancelar requisição"
      @click="abrir('cancelarRequisicao')"
    >
      Cancelar
    </Button>
    <span v-if="podeEditar && !temAcoes" class="text-xs text-gray-500">Nenhuma ação disponível.</span>

    <Modal :show="acao !== null" @close="fechar">
      <template #header>
        <h2>{{ config.titulo }}</h2>
      </template>

      <p>{{ config.mensagem }}</p>

      <div v-if="acao === 'enviarWhatsApp'" class="mt-4 space-y-3">
        <div class="rounded border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
          <p>
            Destinatário: <strong>{{ destinatarioWhatsApp }}</strong>
          </p>
          <p class="mt-1">
            O WhatsApp será aberto com a mensagem abaixo; o envio fica registrado na
            solicitação e o status passa para "Aguardando confirmação".
          </p>
        </div>
        <div
          v-if="divergenciasPendentes > 0"
          class="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          Corrija e valide as divergências pendentes antes de enviar a mensagem.
        </div>
        <div
          v-else-if="!telefoneWhatsApp"
          class="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"
        >
          Telefone não identificado — o WhatsApp abrirá sem número para escolha manual do contato.
        </div>
        <div>
          <label class="form-label" :for="`${uid}-mensagem`">Mensagem para o paciente</label>
          <textarea
            :id="`${uid}-mensagem`"
            v-model="mensagemPaciente"
            class="form-control"
            rows="4"
            :disabled="processando"
          ></textarea>
          <p class="mt-1 text-xs text-gray-500">Sem CPF, CNS ou prontuário na mensagem (LGPD).</p>
        </div>
      </div>

      <div v-if="acao === 'corrigirValidar'" class="mt-4">
        <label class="form-label" :for="`${uid}-descricao`">Descrição da correção</label>
        <textarea
          :id="`${uid}-descricao`"
          v-model="descricao"
          class="form-control"
          rows="3"
          placeholder="Descreva a correção realizada (obrigatório)"
          :disabled="processando"
        ></textarea>
      </div>

      <div v-else-if="acao === 'contatoEfetuado'" class="mt-4">
        <label class="form-label" :for="`${uid}-data-contato`">Data do contato</label>
        <input
          :id="`${uid}-data-contato`"
          v-model="dataContato"
          type="datetime-local"
          class="form-control"
          :disabled="processando"
        />
        <p class="mt-1 text-xs text-gray-500">Preenchida com a data atual; usada apenas para registro e logs.</p>
      </div>

      <div
        v-else-if="acao === 'aceiteConfirmacao' || acao === 'recusaConfirmacao' || acao === 'semResposta'"
        class="mt-4"
      >
        <label class="form-label" :for="`${uid}-observacao`">Observação (opcional)</label>
        <textarea
          :id="`${uid}-observacao`"
          v-model="observacao"
          class="form-control"
          rows="2"
          placeholder="Observação do contato com o paciente"
          :disabled="processando"
        ></textarea>
      </div>

      <div v-else-if="acao === 'cancelarRequisicao'" class="mt-4 space-y-3">
        <template v-if="etapaCancelamento === 1">
          <label class="form-label" :for="`${uid}-motivo`">Motivo do cancelamento</label>
          <textarea
            :id="`${uid}-motivo`"
            v-model="descricao"
            class="form-control"
            rows="3"
            placeholder="Informe o motivo (obrigatório)"
            :disabled="processando"
          ></textarea>
        </template>
        <div
          v-else
          class="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          <p class="font-semibold">Confirmar o cancelamento da requisição {{ solicitacao.protocolo }}?</p>
          <p class="mt-1">Motivo informado: {{ descricao.trim() }}</p>
          <p class="mt-1">O agendamento associado, se existir, também será cancelado.</p>
        </div>
      </div>

      <template #footer>
        <Button variant="secondary" :disabled="processando" @click="voltarOuFechar">
          Voltar
        </Button>
        <Button
          :variant="acao === 'cancelarRequisicao' ? 'danger' : 'primary'"
          :disabled="processando || !podeConfirmar"
          :loading="processando"
          @click="confirmar"
        >
          {{ rotuloConfirmar }}
        </Button>
      </template>
    </Modal>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useToast } from 'vue-toastification';
import { useSolicitacaoStore } from '../stores/solicitacao';
import type { Solicitacao } from '../types/sae';
import { gerarLinkWhatsApp, montarMensagemWhatsApp, normalizarTelefoneWhatsApp } from '../utils/whatsapp';
import Button from './Button.vue';
import Modal from './Modal.vue';
import ToastDesfazer from './ToastDesfazer.vue';

const props = withDefaults(
  defineProps<{
    solicitacao: Solicitacao;
    podeEditar: boolean;
    /** Tamanho dos botões: compacto na tabela, normal no painel lateral. */
    tamanho?: 'sm' | 'md';
  }>(),
  { tamanho: 'sm' },
);

const store = useSolicitacaoStore();
const toast = useToast();

type AcaoFila =
  | 'marcacaoRealizada'
  | 'corrigirValidar'
  | 'contatoEfetuado'
  | 'enviarWhatsApp'
  | 'aceiteConfirmacao'
  | 'recusaConfirmacao'
  | 'semResposta'
  | 'reagendado'
  | 'cancelarRequisicao';

interface ConfiguracaoAcao {
  titulo: string;
  mensagem: string;
  rotuloConfirmar: string;
  descricaoToast: string;
}

const CONFIGURACOES: Record<AcaoFila, ConfiguracaoAcao> = {
  marcacaoRealizada: {
    titulo: 'Marcação realizada',
    mensagem: 'Confirma que a marcação foi realizada. A solicitação passará para "Aguardando contato".',
    rotuloConfirmar: 'Confirmar marcação',
    descricaoToast: 'Marcação realizada',
  },
  corrigirValidar: {
    titulo: 'Corrigir e validar',
    mensagem: 'A solicitação está pendente de correção. Descreva a correção para validá-la.',
    rotuloConfirmar: 'Corrigir e validar',
    descricaoToast: 'Correção validada',
  },
  contatoEfetuado: {
    titulo: 'Contato efetuado',
    mensagem: 'Registra o contato realizado com o paciente. O status passa a "Aguardando confirmação".',
    rotuloConfirmar: 'Registrar contato',
    descricaoToast: 'Contato efetuado',
  },
  enviarWhatsApp: {
    titulo: 'Enviar mensagem no WhatsApp',
    mensagem:
      'O click-to-chat abre o WhatsApp com a mensagem pronta para o paciente. '
      + 'O envio fica registrado e a solicitação passa para "Aguardando confirmação".',
    rotuloConfirmar: 'Abrir WhatsApp',
    descricaoToast: 'WhatsApp aberto e envio registrado',
  },
  aceiteConfirmacao: {
    titulo: 'Aceite da confirmação',
    mensagem: 'O paciente aceitou a marcação. A solicitação será marcada como agendada.',
    rotuloConfirmar: 'Confirmar aceite',
    descricaoToast: 'Aceite registrado',
  },
  recusaConfirmacao: {
    titulo: 'Recusa da confirmação',
    mensagem: 'O paciente recusou a marcação. A solicitação passará para "Aguardando reagendamento".',
    rotuloConfirmar: 'Confirmar recusa',
    descricaoToast: 'Recusa registrada',
  },
  semResposta: {
    titulo: 'Sem resposta do paciente',
    mensagem: 'O paciente não respondeu ao contato. A solicitação passará para "Aguardando reagendamento".',
    rotuloConfirmar: 'Registrar sem resposta',
    descricaoToast: 'Sem resposta registrada',
  },
  reagendado: {
    titulo: 'Reagendado',
    mensagem: 'Confirma que o paciente foi reagendado. A solicitação volta para "Aguardando contato".',
    rotuloConfirmar: 'Confirmar reagendamento',
    descricaoToast: 'Reagendamento confirmado',
  },
  cancelarRequisicao: {
    titulo: 'Cancelar requisição',
    mensagem: 'Cancela a requisição e devolve a solicitação para o início do fluxo.',
    rotuloConfirmar: 'Continuar',
    descricaoToast: 'Requisição cancelada',
  },
};

const uid = `acoes-fila-${crypto.randomUUID()}`;
const acao = ref<AcaoFila | null>(null);
const descricao = ref('');
const dataContato = ref('');
const observacao = ref('');
const mensagemPaciente = ref('');
const etapaCancelamento = ref<1 | 2>(1);
const processando = ref(false);

const status = computed(() => props.solicitacao.status);

const temAcoes = computed(() => status.value !== 'CANCELADA');

/** Estados que permitem o envio de mensagem via WhatsApp (espelha o backend). */
const STATUS_WHATSAPP = new Set<string>([
  'AGUARDANDO_CONTATO',
  'AGUARDANDO_CONFIRMACAO',
  'AGUARDANDO_REAGENDAMENTO',
]);

const podeEnviarWhatsApp = computed(() => props.podeEditar && STATUS_WHATSAPP.has(status.value));

const divergenciasPendentes = computed(
  () => props.solicitacao.divergencias.filter((divergencia) => !divergencia.tratada).length,
);

const telefoneWhatsApp = computed(() => normalizarTelefoneWhatsApp(props.solicitacao.telefone));

const destinatarioWhatsApp = computed(() => props.solicitacao.telefone || 'Não informado');

const config = computed<ConfiguracaoAcao>(() =>
  acao.value ? CONFIGURACOES[acao.value] : CONFIGURACOES.marcacaoRealizada);

const rotuloConfirmar = computed(() => {
  if (acao.value === 'cancelarRequisicao' && etapaCancelamento.value === 2) {
    return 'Confirmar cancelamento';
  }
  return config.value.rotuloConfirmar;
});

const podeConfirmar = computed(() => {
  switch (acao.value) {
    case 'corrigirValidar':
      return descricao.value.trim().length > 0;
    case 'contatoEfetuado':
      return dataContato.value.length > 0;
    case 'enviarWhatsApp':
      return divergenciasPendentes.value === 0 && mensagemPaciente.value.trim().length > 0;
    case 'cancelarRequisicao':
      return etapaCancelamento.value === 2 || descricao.value.trim().length > 0;
    default:
      return true;
  }
});

function agoraLocal(): string {
  const agora = new Date();
  const deslocamento = agora.getTimezoneOffset() * 60_000;
  return new Date(agora.getTime() - deslocamento).toISOString().slice(0, 16);
}

function abrir(tipo: AcaoFila): void {
  acao.value = tipo;
  descricao.value = '';
  observacao.value = '';
  mensagemPaciente.value = tipo === 'enviarWhatsApp'
    ? montarMensagemWhatsApp(props.solicitacao)
    : '';
  dataContato.value = tipo === 'contatoEfetuado' ? agoraLocal() : '';
  etapaCancelamento.value = 1;
}

function fechar(): void {
  if (processando.value) return;
  acao.value = null;
}

function voltarOuFechar(): void {
  if (acao.value === 'cancelarRequisicao' && etapaCancelamento.value === 2) {
    etapaCancelamento.value = 1;
    return;
  }
  fechar();
}

let idToastAtual: ReturnType<typeof toast> | null = null;

function exibirToastDesfazer(mensagem: string, aoDesfazer: () => void): void {
  idToastAtual = toast(
    {
      component: ToastDesfazer,
      props: { descricao: `${mensagem}: ${props.solicitacao.protocolo}` },
      listeners: {
        desfazer: () => {
          if (idToastAtual !== null) {
            toast.dismiss(idToastAtual);
            idToastAtual = null;
          }
          aoDesfazer();
        },
      },
    },
    { timeout: 4000, closeOnClick: false, pauseOnHover: true },
  );
}

async function desfazer(id: string): Promise<void> {
  const ok = await store.desfazerAcao(id);
  if (ok) toast.info('Ação desfeita.');
  else toast.error(store.erro || 'Não foi possível desfazer a ação.');
}

async function confirmar(): Promise<void> {
  if (!acao.value || !podeConfirmar.value || processando.value) return;
  if (acao.value === 'cancelarRequisicao' && etapaCancelamento.value === 1) {
    etapaCancelamento.value = 2;
    return;
  }

  const id = props.solicitacao.id;
  const tipo = acao.value;
  processando.value = true;
  let ok = false;
  switch (tipo) {
    case 'marcacaoRealizada':
      ok = await store.marcacaoRealizada(id);
      break;
    case 'corrigirValidar':
      ok = await store.corrigirValidar(id, descricao.value.trim());
      break;
    case 'contatoEfetuado':
      ok = await store.contatoEfetuado(id, dataContato.value);
      break;
    case 'enviarWhatsApp': {
      // Abre o click-to-chat ainda no gesto do clique (evita bloqueio de
      // popup) e registra o envio; sem telefone válido, wa.me sem número.
      const link = gerarLinkWhatsApp(props.solicitacao.telefone, mensagemPaciente.value.trim())
        ?? 'https://wa.me/';
      window.open(link, '_blank', 'noopener,noreferrer');
      ok = await store.enviarWhatsApp(id);
      break;
    }
    case 'aceiteConfirmacao':
      ok = await store.aceitarConfirmacao(id, observacao.value.trim() || undefined);
      break;
    case 'recusaConfirmacao':
      ok = await store.recusarConfirmacao(id, observacao.value.trim() || undefined);
      break;
    case 'semResposta':
      ok = await store.semResposta(id, observacao.value.trim() || undefined);
      break;
    case 'reagendado':
      ok = await store.reagendado(id);
      break;
    case 'cancelarRequisicao':
      ok = await store.cancelarRequisicao(id, descricao.value.trim());
      break;
  }
  processando.value = false;

  if (!ok) {
    toast.error(store.erro || 'Não foi possível concluir a ação.');
    return;
  }

  const mensagem = CONFIGURACOES[tipo].descricaoToast;
  acao.value = null;
  if (tipo === 'enviarWhatsApp') {
    // Sem toast de desfazer: o backend grava auditoria do envio e não expõe
    // reversão para esta ação.
    toast.success(`${mensagem}. Solicitação em Aguardando confirmação.`);
    return;
  }
  exibirToastDesfazer(mensagem, () => {
    void desfazer(id);
  });
}
</script>
