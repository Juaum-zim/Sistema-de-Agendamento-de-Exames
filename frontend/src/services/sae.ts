/**
 * Camada de serviços do SAE-HC.
 * As views consomem somente esta camada, que usa mocks ou a API real conforme
 * VITE_USE_MOCKS. Os contratos HTTP estão em docs/especificacao/05-interfaces.md.
 */
import api from './api';
import { USAR_MOCKS } from '../config/mocks';
import { agoraIso, horasDesdeReferencia, somarHoras } from '../config/tempo';
import { calcularPontuacao, clonar, consultarAdMock, mockDb } from '../mocks/fixtures';
import { classificarPrioridade } from '../utils/format';
import type {
  AdUser,
  CriterioPriorizacao,
  EventoHistorico,
  FiltroFila,
  FiltroIndicadores,
  FiltroPainel,
  FormsEvento,
  Indicadores,
  Relatorio,
  ResultadoContato,
  ResultadoFila,
  ResultadoRelatorio,
  ResumoFila,
  Solicitacao,
  UsuarioEquipe,
  VersaoCriterios,
} from '../types/sae';

const pausa = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 120));

const FILTROS_TODOS: FiltroFila = {
  busca: '', status: '', tipoExame: '', unidadeSolicitante: '',
  periodo: 'todos', pagina: 1, porPagina: 20,
};

function registrar(acao: string, autor: string, categoria: EventoHistorico['categoria'], detalhes: string): void {
  mockDb.auditoria.unshift({
    id: `aud-${crypto.randomUUID()}-${Math.random().toString(36).slice(2, 7)}`,
    em: agoraIso(),
    acao,
    autor,
    categoria,
    detalhes,
  });
}

/**
 * Instantâneo da última ação da fila, usado pelo botão "Desfazer" do toast.
 * Restaurar o instantâneo devolve o status, o histórico, os contatos, o
 * agendamento e também remove o registro de auditoria criado pela ação.
 */
interface SnapshotAcaoFila {
  solicitacaoId: string;
  status: Solicitacao['status'];
  historico: Solicitacao['historico'];
  contatos: Solicitacao['contatos'];
  divergencias: Solicitacao['divergencias'];
  agendamento: Solicitacao['agendamento'];
  auditoriaLength: number;
}

/** Instantâneos por solicitação, consumidos pelo botão "Desfazer" do toast. */
const snapshotsAcoesFila = new Map<string, SnapshotAcaoFila>();
function registrarSnapshot(solicitacao: Solicitacao): void {
  snapshotsAcoesFila.set(solicitacao.id, {
    solicitacaoId: solicitacao.id,
    status: solicitacao.status,
    historico: clonar(solicitacao.historico),
    contatos: clonar(solicitacao.contatos),
    divergencias: clonar(solicitacao.divergencias),
    agendamento: solicitacao.agendamento ? clonar(solicitacao.agendamento) : null,
    auditoriaLength: mockDb.auditoria.length,
  });
}

function filtrarPorPeriodo(solicitacao: Solicitacao, periodo: string): boolean {
  if (periodo === 'todos' || !periodo) return true;
  const horas = Number(periodo);
  return Number.isFinite(horas) && horasDesdeReferencia(solicitacao.recebidaEm) <= horas;
}

/** Normaliza filtro único (string) ou múltiplo (array) em lista; vazio = sem restrição. */
function paraLista(valor: string | string[]): string[] {
  return Array.isArray(valor) ? valor : valor ? [valor] : [];
}

/**
 * Fila completa, ordenada da solicitação mais prioritária para a menos prioritária.
 * `tipoExame` e `unidadeSolicitante` aceitam string única (fila) ou array
 * (Painel de Gestão com seleção múltipla).
 */
function filaCompleta(
  filtros: Omit<FiltroFila, 'tipoExame' | 'unidadeSolicitante'> & {
    tipoExame: string | string[];
    unidadeSolicitante: string | string[];
  },
): Solicitacao[] {
  const termo = filtros.busca.trim().toLowerCase();
  const tipos = paraLista(filtros.tipoExame);
  const unidades = paraLista(filtros.unidadeSolicitante);
  return mockDb.solicitacoes
    .map((item) => {
      const pontuacao = calcularPontuacao(item.atributos, mockDb.criterios);
      return { ...clonar(item), pontuacao, prioridade: classificarPrioridade(pontuacao) };
    })
    .filter((item) => {
      const alvo = [
        item.pacienteNome,
        item.protocolo,
        item.prontuario,
        item.exame,
        item.setorSolicitante,
        ...item.itensExame.map((exame) => exame.nomeExame),
      ].join(' ').toLowerCase();
      const buscaOk = !termo || alvo.includes(termo);
      const statusOk = !filtros.status || item.status === filtros.status;
      const tipoOk = !tipos.length || tipos.includes(item.tipoExame);
      const unidadeOk = !unidades.length || unidades.includes(item.setorSolicitante);
      return buscaOk && statusOk && tipoOk && unidadeOk && filtrarPorPeriodo(item, filtros.periodo);
    })
    .sort((a, b) => b.pontuacao - a.pontuacao
      || new Date(a.recebidaEm).getTime() - new Date(b.recebidaEm).getTime()
      || a.codigoSolicitacaoAghux.localeCompare(b.codigoSolicitacaoAghux));
}

export async function listarFila(filtros: FiltroFila): Promise<ResultadoFila> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<ResultadoFila>('/api/fila', { params: filtros });
    return data;
  }
  await pausa();
  const itens = filaCompleta(filtros);
  const porPagina = Math.max(1, filtros.porPagina || 20);
  const totalPaginas = Math.max(1, Math.ceil(itens.length / porPagina));
  const pagina = Math.min(Math.max(1, filtros.pagina || 1), totalPaginas);
  return {
    itens: itens.slice((pagina - 1) * porPagina, pagina * porPagina),
    total: itens.length,
    pagina,
    porPagina,
    totalPaginas,
  };
}

/**
 * Contagem de itens por valor de cada filtro da fila.
 * Cada faceta é calculada sem aplicar o próprio filtro, para que a seleção
 * atual não zere as demais opções dos selects (ex.: "Solicitação recebida (30)").
 */
export async function resumirFila(filtros: FiltroFila): Promise<ResumoFila> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<ResumoFila>('/api/fila/resumo', { params: filtros });
    return data;
  }
  await pausa();
  const contar = (itens: Solicitacao[], chave: (item: Solicitacao) => string): Record<string, number> =>
    itens.reduce<Record<string, number>>((acervo, item) => {
      const grupo = chave(item);
      acervo[grupo] = (acervo[grupo] ?? 0) + 1;
      return acervo;
    }, {});

  const porStatus = filaCompleta({ ...filtros, status: '' });
  const porTipo = filaCompleta({ ...filtros, tipoExame: '' });
  const porUnidade = filaCompleta({ ...filtros, unidadeSolicitante: '' });
  const porPeriodo = filaCompleta({ ...filtros, periodo: 'todos' });

  const periodo: Record<string, number> = { todos: porPeriodo.length };
  for (const horas of ['24', '72', '168', '720']) {
    periodo[horas] = porPeriodo.filter((item) => filtrarPorPeriodo(item, horas)).length;
  }

  return {
    status: contar(porStatus, (item) => item.status),
    tipoExame: contar(porTipo, (item) => item.tipoExame),
    unidadeSolicitante: contar(porUnidade, (item) => item.setorSolicitante),
    periodo,
  };
}

/** Unidades solicitantes disponíveis para o filtro da fila. */
export async function listarUnidadesSolicitantes(): Promise<string[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<ResultadoFila>('/api/fila', {
      params: { ...FILTROS_TODOS, porPagina: 500 },
    });
    return Array.from(new Set(data.itens.map((item) => item.setorSolicitante))).sort();
  }
  return Array.from(
    new Set(mockDb.solicitacoes.map((item) => item.setorSolicitante)),
  ).sort();
}

export async function obterSolicitacao(id: string): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<Solicitacao>(`/api/solicitacoes/${id}`);
    return data;
  }
  await pausa();
  const encontrada = filaCompleta(FILTROS_TODOS).find((item) => item.id === id);
  if (!encontrada) throw new Error('Solicitação não encontrada.');
  return encontrada;
}

export async function validarSolicitacao(id: string, justificativa: string, autor: string): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/validacao`, { justificativa, autor });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  const pendentes = solicitacao.divergencias.filter((divergencia) => !divergencia.tratada);
  if (pendentes.length > 0 && !justificativa.trim()) {
    throw new Error('Trate as divergências ou informe uma justificativa antes de validar.');
  }
  pendentes.forEach((divergencia) => {
    divergencia.tratada = true;
    divergencia.justificativa = justificativa.trim();
  });
  solicitacao.status = 'AGUARDANDO_CONTATO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Dados validados com assinatura eletrônica',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: justificativa.trim() ? `Justificativa: ${justificativa.trim()}` : 'Validação concluída sem divergências pendentes.',
  });
  registrar('Validação de solicitação', autor, 'NEGOCIO_CLINICO', `${solicitacao.protocolo} validado.`);
  return clonar(solicitacao);
}

const STATUS_PERMITIDOS_WHATSAPP = new Set([
  'AGUARDANDO_CONTATO',
  'AGUARDANDO_CONFIRMACAO',
  'AGUARDANDO_REAGENDAMENTO',
]);

/**
 * Registra o envio da mensagem montada no WhatsApp (wa.me) após validação.
 * Move a solicitação para AGUARDANDO_CONFIRMACAO até o retorno do paciente.
 */
export async function registrarEnvioWhatsApp(
  id: string,
  operador: string,
  observacao = '',
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    await api.post(`/api/solicitacoes/${id}/whatsapp-envio`, {
      operador,
      observacao: observacao || undefined,
    });
    return obterSolicitacao(id);
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  const pendentes = solicitacao.divergencias.filter((divergencia) => !divergencia.tratada);
  if (pendentes.length > 0) {
    throw new Error('Corrija e valide as divergências pendentes antes de enviar a mensagem no WhatsApp.');
  }
  if (!STATUS_PERMITIDOS_WHATSAPP.has(solicitacao.status)) {
    throw new Error('A solicitação precisa estar corrigida e validada antes de enviar a mensagem no WhatsApp.');
  }
  solicitacao.contatos.push({
    id: `con-${crypto.randomUUID()}`,
    realizadoEm: agoraIso(),
    canal: 'WHATSAPP',
    resultado: 'MENSAGEM_ENVIADA',
    operador,
    observacao: observacao.trim() || 'Mensagem montada aberta no WhatsApp (wa.me).',
  });
  solicitacao.status = 'AGUARDANDO_CONFIRMACAO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Mensagem enviada via WhatsApp',
    autor: operador,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: 'Solicitação encaminhada para Aguardando confirmação (aguardando resposta do paciente).',
  });
  registrar(
    'Envio de mensagem WhatsApp',
    operador,
    'NEGOCIO_CLINICO',
    `${solicitacao.protocolo} → AGUARDANDO_CONFIRMACAO.`,
  );
  return clonar(solicitacao);
}

export async function registrarContato(
  id: string,
  resultado: ResultadoContato,
  operador: string,
  observacao: string,
  canal = 'WHATSAPP',
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    await api.post(`/api/solicitacoes/${id}/contatos`, {
      canal,
      resultado,
      operador,
      observacao,
    });
    return obterSolicitacao(id);
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  solicitacao.contatos.push({
    id: `con-${crypto.randomUUID()}`,
    realizadoEm: agoraIso(),
    canal,
    resultado,
    operador,
    observacao,
  });
  solicitacao.status = resultado === 'ACEITE'
    ? 'AGUARDANDO_CONFIRMACAO'
    : 'AGUARDANDO_REAGENDAMENTO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: `Contato registrado (${canal}): ${resultado.toLowerCase().replace('_', ' ')}`,
    autor: operador,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: observacao || 'Registro de retorno do contato com o paciente.',
  });
  return clonar(solicitacao);
}

export async function agendarDaFila(
  id: string,
  slotId: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/agendar`, {
      slotId, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'RECEBIDA') {
    throw new Error('Somente solicitações recebidas podem ser agendadas da fila.');
  }
  solicitacao.status = 'AGUARDANDO_CONTATO';
  solicitacao.agendamento = {
    dataHora: slotId,
    unidade: solicitacao.setorSolicitante,
    confirmadoPor: autor,
    criadoEm: agoraIso(),
  };
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Agendamento registrado na agenda local (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Vaga selecionada: ${slotId}.`,
  });
  registrar('Agendamento da fila', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo} → ${slotId}.`);
  return clonar(solicitacao);
}

export async function cancelarDaFila(
  id: string,
  justificativa: string,
  autor: string,
): Promise<{ solicitacaoId: string; status: string; agendamentoCancelado: boolean }> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<{ solicitacaoId: string; status: string; agendamentoCancelado: boolean }>(
      `/api/solicitacoes/${id}/cancelar`, { justificativa, autor },
    );
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (![
    'AGUARDANDO_CONFIRMACAO', 'AGUARDANDO_REAGENDAMENTO', 'AGENDADA',
  ].includes(solicitacao.status)) {
    throw new Error('Esta solicitação não pode ser cancelada.');
  }
  solicitacao.status = 'RECEBIDA';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Cancelamento da fila de marcação',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Motivo: ${justificativa.trim()}.`,
  });
  registrar('Cancelamento da fila', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: ${justificativa.trim()}.`);
  return { solicitacaoId: id, status: solicitacao.status, agendamentoCancelado: true };
}

export async function reagendarDaFila(
  id: string,
  slotId: string,
  justificativa: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/reagendar`, {
      slotId, justificativa, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGENDADA') {
    throw new Error('Somente solicitações agendadas podem ser reagendadas.');
  }
  if (solicitacao.agendamento) {
    solicitacao.agendamento.dataHora = slotId;
    solicitacao.agendamento.unidade = solicitacao.setorSolicitante;
    solicitacao.agendamento.confirmadoPor = autor;
  }
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Reagendamento da fila de marcação',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Nova vaga: ${slotId}. Motivo: ${justificativa.trim()}.`,
  });
  registrar('Reagendamento da fila', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: reagendado para ${slotId}.`);
  return clonar(solicitacao);
}

export async function marcacaoRealizada(
  id: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/marcacao-realizada`, {
      autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'RECEBIDA') {
    throw new Error('Somente solicitações recebidas podem ter marcação realizada.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGUARDANDO_CONTATO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Marcação realizada (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: 'Solicitação marcada para contato com o paciente.',
  });
  registrar('Marcação realizada', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: marcação realizada.`);
  return clonar(solicitacao);
}

export async function corrigirValidar(
  id: string,
  justificativa: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/corrigir-validar`, {
      justificativa, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'PENDENTE_CORRECAO') {
    throw new Error('Somente solicitações pendentes de correção podem ser corrigidas.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.divergencias.forEach((divergencia) => {
    if (!divergencia.tratada) {
      divergencia.tratada = true;
      divergencia.justificativa = justificativa.trim();
    }
  });
  solicitacao.status = 'AGUARDANDO_CONTATO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Corrigir e validar (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Justificativa: ${justificativa.trim()}.`,
  });
  registrar('Corrigir e validar', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: corrigido e validado.`);
  return clonar(solicitacao);
}

export async function contatoEfetuado(
  id: string,
  dataContato: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/contato-efetuado`, {
      dataContato, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGUARDANDO_CONTATO') {
    throw new Error('Somente solicitações aguardando contato podem ter contato efetuado.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGUARDANDO_CONFIRMACAO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Contato efetuado com o paciente (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Contato efetuado em ${dataContato}.`,
  });
  registrar('Contato efetuado', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: contato efetuado em ${dataContato}.`);
  return clonar(solicitacao);
}

export async function aceitarConfirmacao(
  id: string,
  observacao: string | undefined,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/aceite`, {
      observacao, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGUARDANDO_CONFIRMACAO') {
    throw new Error('Somente solicitações aguardando confirmação podem ser aceitas.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGENDADA';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Confirmação aceita pelo paciente (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: observacao ? `Observação: ${observacao}.` : 'Paciente aceitou a confirmação.',
  });
  registrar('Aceite da confirmação', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: confirmação aceita.`);
  return clonar(solicitacao);
}

export async function recusarConfirmacao(
  id: string,
  observacao: string | undefined,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/recusa`, {
      observacao, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGUARDANDO_CONFIRMACAO') {
    throw new Error('Somente solicitações aguardando confirmação podem ser recusadas.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGUARDANDO_REAGENDAMENTO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Confirmação recusada pelo paciente (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: observacao ? `Observação: ${observacao}.` : 'Paciente recusou a confirmação.',
  });
  registrar('Recusa da confirmação', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: confirmação recusada.`);
  return clonar(solicitacao);
}

export async function semResposta(
  id: string,
  observacao: string | undefined,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/sem-resposta`, {
      observacao, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGUARDANDO_CONFIRMACAO') {
    throw new Error('Somente solicitações aguardando confirmação podem ter sem resposta.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGUARDANDO_REAGENDAMENTO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Sem resposta do paciente (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: observacao ? `Observação: ${observacao}.` : 'Sem resposta do paciente.',
  });
  registrar('Sem resposta do paciente', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: sem resposta.`);
  return clonar(solicitacao);
}

export async function reagendadoDaFila(
  id: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/reagendado`, {
      autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status !== 'AGUARDANDO_REAGENDAMENTO'
    && solicitacao.status !== 'AGENDADA') {
    throw new Error('Somente solicitações aguardando reagendamento ou agendadas podem ser reagendadas.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'AGUARDANDO_CONTATO';
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Reagendado (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: 'Solicitação reagendada para novo contato.',
  });
  registrar('Reagendado', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: reagendado para novo contato.`);
  return clonar(solicitacao);
}

export async function cancelarRequisicao(
  id: string,
  motivo: string,
  autor: string,
): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/cancelar-requisicao`, {
      motivo, autor,
    });
    return data;
  }
  await pausa();
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  if (solicitacao.status === 'CANCELADA') {
    throw new Error('Solicitações canceladas não podem ser canceladas novamente.');
  }
  registrarSnapshot(solicitacao);
  solicitacao.status = 'RECEBIDA';
  solicitacao.agendamento = null;
  solicitacao.historico.push({
    id: `hist-${crypto.randomUUID()}`,
    em: agoraIso(),
    acao: 'Requisição cancelada (da fila)',
    autor,
    categoria: 'NEGOCIO_CLINICO',
    detalhes: `Motivo: ${motivo.trim()}.`,
  });
  registrar('Cancelar requisição', autor, 'NEGOCIO_CLINICO',
    `${solicitacao.protocolo}: requisição cancelada.`);
  return clonar(solicitacao);
}

/**
 * Desfaz a última ação da fila (botão "Desfazer" do toast).
 * No modo demonstração restaura o instantâneo salvo antes da ação, incluindo
 * a remoção do registro de auditoria criado por ela.
 */
export async function desfazerAcaoFila(id: string, autor: string): Promise<Solicitacao> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<Solicitacao>(`/api/solicitacoes/${id}/desfazer`, { autor });
    return data;
  }
  await pausa();
  const snapshot = snapshotsAcoesFila.get(id);
  if (!snapshot) {
    throw new Error('Nenhuma ação recente para desfazer.');
  }
  const solicitacao = mockDb.solicitacoes.find((item) => item.id === id);
  if (!solicitacao) throw new Error('Solicitação não encontrada.');
  solicitacao.status = snapshot.status;
  solicitacao.historico = snapshot.historico;
  solicitacao.contatos = snapshot.contatos;
  solicitacao.divergencias = snapshot.divergencias;
  solicitacao.agendamento = snapshot.agendamento;
  mockDb.auditoria.length = snapshot.auditoriaLength;
  snapshotsAcoesFila.delete(id);
  return clonar(solicitacao);
}

/** Horas entre dois instantes ISO, sem valores negativos e com uma casa decimal. */
function horasEntre(inicio: string, fim: string): number {
  const delta = (new Date(fim).getTime() - new Date(inicio).getTime()) / 3_600_000;
  return Math.max(0, Math.round(delta * 10) / 10);
}

/**
 * Instante em que a solicitação foi validada.
 * O mock não tem coluna dedicada: usa o evento de validação do histórico e,
 * na ausência dele, a entrada na fila priorizada (mesma derivação do backend,
 * que consulta a trilha de auditoria).
 */
function instanteValidacao(item: Solicitacao): string {
  const validacao = item.historico.find((evento) => /valida/i.test(evento.acao));
  if (validacao) return validacao.em;
  const priorizacao = item.historico.find((evento) => evento.acao.includes('inserida na fila'));
  return priorizacao?.em ?? item.recebidaEm;
}

/** Média arredondada; `0` quando não há amostras. */
function mediaHoras(valores: number[]): number {
  if (!valores.length) return 0;
  return Math.round((valores.reduce((soma, valor) => soma + valor, 0) / valores.length) * 10) / 10;
}

/** Conta ocorrências por chave, preservando a ordem de inserção. */
function contarPor<T>(itens: T[], chave: (item: T) => string): Map<string, number> {
  const mapa = new Map<string, number>();
  itens.forEach((item) => {
    const valor = chave(item);
    mapa.set(valor, (mapa.get(valor) ?? 0) + 1);
  });
  return mapa;
}

const ORDEM_STATUS_MOCK = [
  'RECEBIDA',
  'PENDENTE_CORRECAO',
  'AGUARDANDO_CONTATO',
  'AGUARDANDO_CONFIRMACAO',
  'AGUARDANDO_REAGENDAMENTO',
  'AGENDADA',
  'CANCELADA',
];
const ORDEM_PRIORIDADE_MOCK = ['ALTA', 'MEDIA', 'BAIXA'];
const ORDEM_DESFECHOS_MOCK = ['ACEITE', 'RECUSA', 'SEM_RESPOSTA'];
const MAX_GARGALOS_MOCK = 5;
const MAX_UNIDADES_MOCK = 10;

export async function listarIndicadores(filtros: FiltroPainel): Promise<Indicadores> {
  if (!USAR_MOCKS) {
    // Múltipla seleção via vírgula (?tipoExame=Imagem,Laboratório); sem
    // seleção o parâmetro sai da query para valer "sem restrição".
    const { tipoExame, unidadeSolicitante, ...demais } = filtros;
    const params: Record<string, unknown> = { ...demais };
    if (tipoExame.length) params.tipoExame = tipoExame.join(',');
    if (unidadeSolicitante.length) params.unidadeSolicitante = unidadeSolicitante.join(',');
    const { data } = await api.get<Indicadores>('/api/painel/indicadores', { params });
    return data;
  }
  await pausa();
  const base = filaCompleta({ ...FILTROS_TODOS, ...filtros });
  const pendentesItens = base.filter((item) => !['AGENDADA', 'CANCELADA'].includes(item.status));
  const agendamentos = base.filter((item) => item.agendamento !== null);
  const comErro = (item: Solicitacao) => item.alertas.length > 0 || item.divergencias.length > 0;
  const corteContato = !filtros.periodo || filtros.periodo === 'todos'
    ? null
    : Number(filtros.periodo);

  const validacoes = pendentesItens.map((item) => horasEntre(item.recebidaEm, instanteValidacao(item)));
  const temposAteAgendamento = agendamentos.map((item) =>
    horasEntre(item.recebidaEm, item.agendamento?.criadoEm ?? item.recebidaEm));

  const porStatus = contarPor(base, (item) => item.status);
  const porTipo = contarPor(pendentesItens, (item) => item.tipoExame);
  const porPrioridade = contarPor(pendentesItens, (item) => item.prioridade);

  // Top unidades: onde se concentram as pendências e os erros.
  const pendentesPorUnidade = contarPor(pendentesItens, (item) => item.setorSolicitante);
  const errosPorUnidade = contarPor(pendentesItens.filter(comErro), (item) => item.setorSolicitante);
  const validacoesPorUnidade = new Map<string, number[]>();
  pendentesItens.forEach((item) => {
    const lista = validacoesPorUnidade.get(item.setorSolicitante) ?? [];
    lista.push(horasEntre(item.recebidaEm, instanteValidacao(item)));
    validacoesPorUnidade.set(item.setorSolicitante, lista);
  });
  const topUnidades = Array.from(pendentesPorUnidade)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'pt-BR'))
    .slice(0, MAX_UNIDADES_MOCK)
    .map(([unidade, pendentes]) => ({
      unidade,
      pendentes,
      taxaErro: pendentes
        ? Math.round(((errosPorUnidade.get(unidade) ?? 0) / pendentes) * 1000) / 10
        : 0,
      tempoMedioValidacao: mediaHoras(validacoesPorUnidade.get(unidade) ?? []),
    }));

  // Aging: horas de espera desde o recebimento, por faixa de prioridade.
  const esperasPorPrioridade = new Map<string, number[]>();
  pendentesItens.forEach((item) => {
    const lista = esperasPorPrioridade.get(item.prioridade) ?? [];
    lista.push(horasDesdeReferencia(item.recebidaEm));
    esperasPorPrioridade.set(item.prioridade, lista);
  });
  const agingPrioridade = ORDEM_PRIORIDADE_MOCK
    .filter((faixa) => esperasPorPrioridade.has(faixa))
    .map((faixa) => {
      const esperas = esperasPorPrioridade.get(faixa) ?? [];
      return {
        faixa,
        quantidade: esperas.length,
        minHoras: Math.min(...esperas),
        mediaHoras: mediaHoras(esperas),
        maxHoras: Math.max(...esperas),
      };
    });

  // Desfechos dos contatos realizados dentro do recorte de período.
  const contatos = base
    .flatMap((item) => item.contatos)
    .filter((contato) => corteContato === null || !Number.isFinite(corteContato)
      || horasDesdeReferencia(contato.realizadoEm) <= corteContato);
  const desfechosContato = ORDEM_DESFECHOS_MOCK
    .map((resultado) => ({
      resultado: resultado as ResultadoContato,
      quantidade: contatos.filter((contato) => contato.resultado === resultado).length,
    }))
    .filter((desfecho) => desfecho.quantidade > 0);

  // Gargalos: etapa com a maior idade média entre os pendentes do recorte
  // (as unidades já vêm filtradas em pendentesItens, quando selecionadas).
  const idadesPorEtapa = new Map<string, number[]>();
  pendentesItens.forEach((item) => {
    const lista = idadesPorEtapa.get(item.status) ?? [];
    lista.push(horasDesdeReferencia(item.recebidaEm));
    idadesPorEtapa.set(item.status, lista);
  });
  const gargalos = Array.from(idadesPorEtapa, ([etapa, idades]) => ({
    etapa,
    horas: Math.round(mediaHoras(idades)),
    quantidade: idades.length,
  }))
    .sort((a, b) => b.horas - a.horas || b.quantidade - a.quantidade)
    .slice(0, MAX_GARGALOS_MOCK);

  // Evolução diária: recebidas × agendadas nas 7 últimas datas com dados.
  const recebidasPorDia = contarPor(base, (item) => item.recebidaEm.slice(0, 10));
  const agendadasPorDia = contarPor(
    agendamentos,
    (item) => (item.agendamento?.criadoEm ?? '').slice(0, 10),
  );
  const dias = Array.from(new Set([...recebidasPorDia.keys(), ...agendadasPorDia.keys()]))
    .filter(Boolean)
    .sort()
    .slice(-7);
  const rotulo = (dia: string): string => `${dia.slice(8, 10)}/${dia.slice(5, 7)}`;

  return {
    pendentes: pendentesItens.length,
    tempoMedioValidacao: mediaHoras(validacoes),
    agendados: base.filter((item) => item.status === 'AGENDADA').length,
    taxaErro: base.length ? Math.round((base.filter(comErro).length / base.length) * 1000) / 10 : 0,
    taxaConversao: base.length ? Math.round((agendamentos.length / base.length) * 1000) / 10 : 0,
    tempoMedioAgendamento: mediaHoras(temposAteAgendamento),
    gargalos,
    porTipo: Array.from(porTipo, ([rotuloChave, valor]) => ({ rotulo: rotuloChave, valor }))
      .sort((a, b) => b.valor - a.valor || a.rotulo.localeCompare(b.rotulo, 'pt-BR')),
    porPrioridade: ORDEM_PRIORIDADE_MOCK
      .filter((chave) => porPrioridade.has(chave))
      .map((chave) => ({ rotulo: chave, valor: porPrioridade.get(chave) ?? 0 })),
    porStatus: ORDEM_STATUS_MOCK
      .filter((chave) => porStatus.has(chave))
      .map((chave) => ({ rotulo: chave, valor: porStatus.get(chave) ?? 0 })),
    evolucao: dias.map((dia) => ({ rotulo: rotulo(dia), valor: recebidasPorDia.get(dia) ?? 0 })),
    evolucaoAgendadas: dias.map((dia) => ({ rotulo: rotulo(dia), valor: agendadasPorDia.get(dia) ?? 0 })),
    topUnidades,
    agingPrioridade,
    desfechosContato,
  };
}

export async function listarRelatorios(): Promise<Relatorio[]> {
  return [
    { id: 'volume-por-exame', nome: 'Volume por exame (AGHUX)', descricao: 'Quantidade de solicitações por código e nome do exame no período.' },
    { id: 'tempo-espera', nome: 'Tempo de espera por prioridade', descricao: 'Horas decorridas desde a solicitação no AGHUX, agrupadas por prioridade.' },
    { id: 'divergencias', nome: 'Divergências com AGHUX', descricao: 'Campos divergentes por solicitação e situação de tratamento.' },
    { id: 'produtividade', nome: 'Produtividade da equipe', descricao: 'Validações e agendamentos por operador.' },
  ];
}

export async function obterRelatorio(id: string, filtros: FiltroIndicadores): Promise<ResultadoRelatorio> {
  const base = filaCompleta({ ...FILTROS_TODOS, tipoExame: filtros.tipoExame, periodo: filtros.periodo });
  if (id === 'volume-por-exame') {
    const mapa = new Map<string, { quantidade: number; nome: string }>();
    base.forEach((item) => {
      item.itensExame.forEach((exame) => {
        const atual = mapa.get(exame.codigoExame) ?? { quantidade: 0, nome: exame.nomeExame };
        atual.quantidade += 1;
        mapa.set(exame.codigoExame, atual);
      });
    });
    return {
      colunas: ['Código', 'Exame', 'Itens solicitados'],
      linhas: Array.from(mapa, ([codigo, valor], indice) => ({
        id: indice + 1,
        Código: codigo,
        Exame: valor.nome,
        'Itens solicitados': valor.quantidade,
      })).sort((a, b) => Number(b['Itens solicitados']) - Number(a['Itens solicitados'])),
    };
  }
  if (id === 'tempo-espera') {
    return {
      colunas: ['Solicitação', 'Prontuário', 'Prioridade', 'Horas na fila'],
      linhas: base.map((item, indice) => ({
        id: indice + 1,
        Solicitação: item.protocolo,
        Prontuário: item.prontuario,
        Prioridade: item.prioridade,
        'Horas na fila': horasDesdeReferencia(item.recebidaEm),
      })),
    };
  }
  if (id === 'divergencias') {
    return {
      colunas: ['Solicitação', 'Campo', 'Valor formulário', 'Valor AGHUX', 'Tratada'],
      linhas: base.flatMap((item, indice) =>
        item.divergencias.map((divergencia, offset) => ({
          id: indice * 10 + offset + 1,
          Solicitação: item.protocolo,
          Campo: divergencia.campo,
          'Valor formulário': divergencia.valorFormulario,
          'Valor AGHUX': divergencia.valorAghux,
          Tratada: divergencia.tratada ? 'Sim' : 'Não',
        })),
      ),
    };
  }
  if (id === 'produtividade') {
    const mapa = new Map<string, { validacoes: number; agendamentos: number }>();
    base.forEach((item) => {
      const autor = item.historico.find((evento) => evento.acao.includes('validados'))?.autor ?? 'Não atribuído';
      const atual = mapa.get(autor) ?? { validacoes: 0, agendamentos: 0 };
      atual.validacoes += item.historico.filter((evento) => evento.acao.includes('validados')).length;
      atual.agendamentos += item.status === 'AGENDADA' ? 1 : 0;
      mapa.set(autor, atual);
    });
    return {
      colunas: ['Operador', 'Validações', 'Agendamentos'],
      linhas: Array.from(mapa, ([operador, valores], indice) => ({
        id: indice + 1,
        Operador: operador,
        Validações: valores.validacoes,
        Agendamentos: valores.agendamentos,
      })),
    };
  }
  throw new Error('Relatório não encontrado.');
}

export interface ResultadoCriterios {
  criterios: CriterioPriorizacao[];
  versoes: VersaoCriterios[];
}

export async function listarCriterios(): Promise<ResultadoCriterios> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<ResultadoCriterios>('/api/criterios-priorizacao');
    return data;
  }
  await pausa();
  return { criterios: clonar(mockDb.criterios), versoes: clonar(mockDb.versoes) };
}

export async function salvarVersaoCriterios(
  criterios: CriterioPriorizacao[],
  justificativa: string,
  autor: string,
): Promise<ResultadoCriterios> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<ResultadoCriterios>('/api/criterios-priorizacao/versoes', {
      criterios,
      justificativa,
      autor,
    });
    return data;
  }
  await pausa();
  if (!justificativa.trim()) throw new Error('A justificativa é obrigatória para salvar uma nova versão.');
  if (!criterios.some((criterio) => criterio.ativo)) throw new Error('Ao menos um critério precisa estar ativo.');
  const novaVersao: VersaoCriterios = {
    numero: mockDb.versoes.length + 1,
    criadoEm: agoraIso(),
    autor,
    justificativa: justificativa.trim(),
    criterios: clonar(criterios),
  };
  mockDb.versoes.unshift(novaVersao);
  mockDb.criterios = clonar(criterios);
  registrar('Nova versão dos critérios de priorização', autor, 'CONFIGURACAO', `Versão ${novaVersao.numero}: ${justificativa.trim()}`);
  return { criterios: clonar(mockDb.criterios), versoes: clonar(mockDb.versoes) };
}

export async function listarEquipe(): Promise<UsuarioEquipe[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<UsuarioEquipe[]>('/api/admin/equipe');
    return data;
  }
  await pausa();
  return clonar(mockDb.equipe);
}

export async function consultarAd(username: string): Promise<AdUser> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<AdUser>(`/api/admin/ad-user-search/${encodeURIComponent(username)}`);
    return data;
  }
  await pausa();
  return consultarAdMock(username);
}

export type DadosUsuario = Pick<UsuarioEquipe, 'login' | 'nome' | 'email' | 'lotacao' | 'perfil'>;

export async function salvarUsuarioEquipe(dados: DadosUsuario, autor: string): Promise<UsuarioEquipe[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<UsuarioEquipe[]>('/api/admin/equipe', dados);
    return data;
  }
  await pausa();
  if (!dados.login.trim() || !dados.nome.trim()) throw new Error('Informe o login e o nome do usuário.');
  if (mockDb.equipe.some((usuario) => usuario.login.toLowerCase() === dados.login.toLowerCase())) {
    throw new Error('Este login já está cadastrado na equipe.');
  }
  mockDb.equipe.unshift({
    ...dados,
    id: `usr-${crypto.randomUUID()}`,
    ativo: true,
    criadoEm: agoraIso(),
  });
  registrar('Usuário cadastrado na equipe', autor, 'SEGURANCA', `${dados.login} com perfil ${dados.perfil}.`);
  return clonar(mockDb.equipe);
}

export async function alternarSituacaoEquipe(id: string, autor: string): Promise<UsuarioEquipe[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.patch<UsuarioEquipe[]>(`/api/admin/equipe/${id}`, {});
    return data;
  }
  await pausa();
  const usuario = mockDb.equipe.find((item) => item.id === id);
  if (!usuario) throw new Error('Usuário não encontrado.');
  usuario.ativo = !usuario.ativo;
  registrar(usuario.ativo ? 'Usuário ativado' : 'Usuário inativado', autor, 'SEGURANCA', `Login ${usuario.login}.`);
  return clonar(mockDb.equipe);
}

export async function listarAuditoria(): Promise<EventoHistorico[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<EventoHistorico[]>('/api/auditoria');
    return data;
  }
  await pausa();
  return clonar(mockDb.auditoria);
}

/** Eventos determinísticos do adaptador mock da integração Forms → AGHUX. */
const eventosFormsMock: FormsEvento[] = [
  {
    responseId: 'resp-forms-1001',
    formId: 'form-solicitacao-exames',
    status: 'PROCESSADA',
    tentativas: 1,
    ultimoErro: null,
    recebidoEm: '2026-11-25T14:05:34.227',
    processadoEm: '2026-11-25T14:06:12.227',
    solicitacaoId: 'SOL-2026-000123',
    divergencias: 1,
    alertas: 0,
  },
  {
    responseId: 'resp-forms-1002',
    formId: 'form-solicitacao-exames',
    status: 'ERRO',
    tentativas: 2,
    ultimoErro: 'AGHUX indisponível no cruzamento do prontuário.',
    recebidoEm: '2026-11-25T14:12:08.227',
    processadoEm: null,
    solicitacaoId: null,
    divergencias: 0,
    alertas: 1,
  },
  {
    responseId: 'resp-forms-1003',
    formId: 'form-solicitacao-exames',
    status: 'DUPLICADA',
    tentativas: 1,
    ultimoErro: null,
    recebidoEm: '2026-11-25T14:18:41.227',
    processadoEm: '2026-11-25T14:18:55.227',
    solicitacaoId: 'SOL-2026-000123',
    divergencias: 0,
    alertas: 1,
  },
];

/** Lista os eventos recentes recebidos do Microsoft Forms (GET /api/integracoes/forms/eventos). */
export async function listarEventosIntegracao(limit = 50): Promise<FormsEvento[]> {
  if (!USAR_MOCKS) {
    const { data } = await api.get<FormsEvento[]>('/api/integracoes/forms/eventos', { params: { limit } });
    return data;
  }
  await pausa();
  return clonar(eventosFormsMock.slice(0, Math.max(0, limit)));
}

/** Reprocessa um evento Forms e devolve o registro atualizado (POST .../reprocessar). */
export async function reprocessarEventoIntegracao(responseId: string): Promise<FormsEvento> {
  if (!USAR_MOCKS) {
    const { data } = await api.post<FormsEvento>(
      `/api/integracoes/forms/eventos/${encodeURIComponent(responseId)}/reprocessar`,
    );
    return data;
  }
  await pausa();
  const evento = eventosFormsMock.find((item) => item.responseId === responseId);
  if (!evento) throw new Error('Evento de integração não encontrado.');
  evento.tentativas += 1;
  evento.ultimoErro = null;
  if (evento.status === 'ERRO' && evento.tentativas === 3) {
    evento.status = 'PENDENTE';
    evento.processadoEm = null;
  } else {
    evento.status = 'PROCESSADA';
    evento.processadoEm = somarHoras(evento.recebidoEm, 1);
    evento.solicitacaoId = evento.solicitacaoId ?? `SOL-2026-${String(124 + evento.tentativas).padStart(6, '0')}`;
  }
  registrar('Reprocessamento de evento Forms', 'Área Gestora', 'NEGOCIO_CLINICO', `${responseId} reprocessado: ${evento.status}.`);
  return clonar(evento);
}
