/**
 * Registro do Chart.js e paleta do Painel de Gestão.
 *
 * Importar este módulo registra os elementos usados nos gráficos do painel
 * (uma única vez) e fixa a fonte Nunito e a cor de texto do design system.
 * As cores são hex de propósito: o Tailwind v4 gera `oklch()` e o html2canvas
 * (usado na exportação em PDF) não interpreta esse formato.
 */
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip,
} from 'chart.js';

ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  BarElement,
  ArcElement,
  Filler,
  Tooltip,
  Legend,
);

ChartJS.defaults.font.family = "'Nunito', sans-serif";
ChartJS.defaults.font.size = 11;

/** Tokens `paper-*` do design system, em hex. */
export const CORES = {
  primary: '#7a9e9f',
  info: '#68b3c8',
  success: '#7ac29a',
  warning: '#f3bb45',
  danger: '#eb5e28',
  texto: '#66615b',
  grade: '#e5e7eb',
  superficie: '#ffffff',
} as const;

ChartJS.defaults.color = CORES.texto;

/** Cores dos status, coerentes com as classes do `StatusBadge`. */
export const CORES_STATUS: Record<string, string> = {
  RECEBIDA: '#64748b',
  PENDENTE_CORRECAO: '#b45309',
  AGUARDANDO_CONTATO: '#4338ca',
  AGUARDANDO_CONFIRMACAO: '#0369a1',
  AGUARDANDO_REAGENDAMENTO: '#c2410c',
  AGENDADA: '#047857',
  CANCELADA: '#4b5563',
};

/** Cores das faixas de prioridade, coerentes com o `PriorityBadge`. */
export const CORES_PRIORIDADE: Record<string, string> = {
  ALTA: '#eb5e28',
  MEDIA: '#f3bb45',
  BAIXA: '#7ac29a',
};

/** Cores dos desfechos de contato. */
export const CORES_DESFECHO: Record<string, string> = {
  ACEITE: '#7ac29a',
  RECUSA: '#eb5e28',
  SEM_RESPOSTA: '#94a3b8',
};

/** Cor de um status desconhecido cai no cinza neutro. */
export function corStatus(status: string): string {
  return CORES_STATUS[status] ?? '#94a3b8';
}

/** Tooltip escuro compartilhado pelos gráficos do painel. */
export const TOOLTIP = {
  backgroundColor: '#1f2937',
  padding: 8,
  cornerRadius: 4,
  titleColor: '#ffffff',
  bodyColor: '#e5e7eb',
} as const;

/** Animação curta: rápida o bastante para não atrasar a exportação em PDF. */
export const ANIMACAO = { duration: 400, easing: 'easeOutQuart' as const };
