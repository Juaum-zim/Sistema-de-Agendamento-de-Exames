/**
 * Exportação do Painel de Gestão em PDF (visão atual, com os filtros aplicados).
 *
 * As bibliotecas são carregadas sob demanda (`import` dinâmico) para que o
 * bundle inicial não pague o preço de quem nunca usa o botão "Gerar PDF".
 *
 * Cuidado com as cores: o Tailwind v4 emite `oklch()` e o html2canvas 1.4 não
 * interpreta esse formato. O contêiner capturado (`#visao-painel`) redefine as
 * variáveis `--color-*` em hex — ver `.pdf-cores` em `index.css` — e este
 * módulo cai para a impressão do navegador se a captura falhar mesmo assim.
 */
import type { jsPDF as TipoJsPDF } from 'jspdf';

export interface OpcoesPdf {
  /** Título impresso no cabeçalho de cada página. */
  titulo: string;
  /** Filtros aplicados, para deixar claro qual recorte foi impresso. */
  subtitulo: string;
  /** Nome do arquivo, sem extensão (ex.: `painel-gestao-2026-12-09`). */
  nomeArquivo: string;
}

const LARGURA_PAGINA = 210;
const ALTURA_PAGINA = 297;
const MARGEM = 8;
const ALTURA_CABECALHO = 20;
const LARGURA_UTIL = LARGURA_PAGINA - MARGEM * 2;
const ALTURA_UTIL = ALTURA_PAGINA - MARGEM * 2 - ALTURA_CABECALHO;

/** Espera fontes, animações dos gráficos e um quadro estável antes de capturar. */
async function esperarRenderizacao(): Promise<void> {
  if (document.fonts?.ready) await document.fonts.ready;
  await new Promise((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve(null)));
  });
  await new Promise((resolve) => setTimeout(resolve, 450));
}

/** Recorta uma faixa horizontal do canvas capturado (uma página do PDF). */
function cortarCanvas(canvas: HTMLCanvasElement, origemY: number, altura: number): string {
  const alturaReal = Math.max(1, Math.min(altura, canvas.height - origemY));
  const fatia = document.createElement('canvas');
  fatia.width = canvas.width;
  fatia.height = alturaReal;
  const contexto = fatia.getContext('2d');
  if (contexto) {
    contexto.fillStyle = '#f4f3ef';
    contexto.fillRect(0, 0, fatia.width, fatia.height);
    contexto.drawImage(canvas, 0, origemY, canvas.width, alturaReal, 0, 0, canvas.width, alturaReal);
  }
  return fatia.toDataURL('image/jpeg', 0.92);
}

function dataHoraAgora(): string {
  return new Intl.DateTimeFormat('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  }).format(new Date());
}

/** Cabeçalho fixo de cada página: título, recorte e data/hora da geração. */
function desenharCabecalho(
  pdf: TipoJsPDF,
  opcoes: OpcoesPdf,
  pagina: number,
  totalPaginas: number,
): void {
  pdf.setTextColor(102, 97, 91);
  pdf.setFont('helvetica', 'bold');
  pdf.setFontSize(13);
  pdf.text(opcoes.titulo, MARGEM, MARGEM + 5);

  pdf.setFont('helvetica', 'normal');
  pdf.setFontSize(9);
  const linhas = (pdf.splitTextToSize(opcoes.subtitulo, LARGURA_UTIL) as string[]).slice(0, 2);
  linhas.forEach((linha, indice) => pdf.text(linha, MARGEM, MARGEM + 10 + indice * 4));

  pdf.setFontSize(8);
  pdf.text(
    `Gerado em ${dataHoraAgora()} — página ${pagina + 1} de ${totalPaginas}`,
    MARGEM,
    MARGEM + ALTURA_CABECALHO - 4,
  );
  pdf.setDrawColor(229, 231, 235);
  pdf.setLineWidth(0.3);
  pdf.line(MARGEM, MARGEM + ALTURA_CABECALHO - 2, LARGURA_PAGINA - MARGEM, MARGEM + ALTURA_CABECALHO - 2);
}

/**
 * Captura `elemento` e grava um PDF A4 paginado.
 * Lança erro quando a captura falha — o chamador decide o plano B.
 */
export async function gerarPdf(elemento: HTMLElement, opcoes: OpcoesPdf): Promise<void> {
  const [{ jsPDF }, html2canvas] = await Promise.all([
    import('jspdf'),
    import('html2canvas'),
  ]);

  await esperarRenderizacao();

  const restaurar = liberarOverflow(elemento);
  try {
    const canvas = await html2canvas.default(elemento, {
      backgroundColor: '#f4f3ef',
      scale: Math.min(2, window.devicePixelRatio || 1.5),
      useCORS: true,
      logging: false,
      ignoreElements: (alvo) => alvo instanceof HTMLElement && alvo.hasAttribute('data-pdf-oculto'),
    });

    const pdf = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
    const alturaImagem = (canvas.height * LARGURA_UTIL) / canvas.width;
    const totalPaginas = Math.max(1, Math.ceil(alturaImagem / ALTURA_UTIL));

    let deslocamento = 0;
    let pagina = 0;
    while (deslocamento < alturaImagem - 0.5) {
      if (pagina > 0) pdf.addPage();
      desenharCabecalho(pdf, opcoes, pagina, totalPaginas);

      const alturaFatia = Math.min(ALTURA_UTIL, alturaImagem - deslocamento);
      const fatorPx = canvas.width / LARGURA_UTIL;
      const fatia = cortarCanvas(canvas, deslocamento * fatorPx, alturaFatia * fatorPx);
      pdf.addImage(fatia, 'JPEG', MARGEM, MARGEM + ALTURA_CABECALHO, LARGURA_UTIL, alturaFatia);

      deslocamento += alturaFatia;
      pagina += 1;
    }

    pdf.save(`${opcoes.nomeArquivo}.pdf`);
  } finally {
    restaurar.forEach((restaurarEstilo) => restaurarEstilo());
  }
}

/** Plano B: abre a impressão do navegador ("Salvar como PDF"). */
export function imprimirVisao(): void {
  window.print();
}

/**
 * Remove, temporariamente, o corte de `overflow` dos ancestrais do elemento.
 * Sem isso o html2canvas só enxergaria a parte do painel visível na rolagem
 * (a coluna de conteúdo usa `overflow-y-auto`). O retorno restaura tudo.
 */
function liberarOverflow(elemento: HTMLElement): Array<() => void> {
  const restauracoes: Array<() => void> = [];
  let alvo: HTMLElement | null = elemento.parentElement;
  while (alvo) {
    const estilo = getComputedStyle(alvo);
    if (estilo.overflowX !== 'visible' || estilo.overflowY !== 'visible') {
      const capturado = alvo;
      restauracoes.push(() => {
        capturado.style.overflow = '';
        capturado.style.overflowX = '';
        capturado.style.overflowY = '';
      });
      alvo.style.overflowX = 'visible';
      alvo.style.overflowY = 'visible';
    }
    alvo = alvo.parentElement;
  }
  return restauracoes;
}
