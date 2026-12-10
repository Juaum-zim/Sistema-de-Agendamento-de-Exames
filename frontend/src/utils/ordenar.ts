/** Ordenação de coluna aplicada às tabelas do Painel de Gestão. */
export interface Ordenacao {
  chave: string;
  direcao: 'asc' | 'desc';
}

/**
 * Ordena uma lista de objetos pela coluna indicada, sem alterar o original.
 * Números são comparados numericamente; o restante usa comparação em pt-BR.
 * O genérico aceita `interface` (que não tem assinatura de índice implícita).
 */
export function ordenarPor<T extends object>(
  itens: readonly T[],
  ordem?: Ordenacao | null,
): T[] {
  if (!ordem) return [...itens];
  const fator = ordem.direcao === 'asc' ? 1 : -1;
  const valorDe = (item: T): unknown => (item as unknown as Record<string, unknown>)[ordem.chave];
  return [...itens].sort((esquerda, direita) => {
    const a = valorDe(esquerda);
    const b = valorDe(direita);
    if (typeof a === 'number' && typeof b === 'number') return (a - b) * fator;
    return String(a ?? '').localeCompare(String(b ?? ''), 'pt-BR') * fator;
  });
}

/** Inverte a direção ao clicar na mesma coluna; começa sempre em descendente. */
export function alternarOrdenacao(atual: Ordenacao | null, chave: string): Ordenacao {
  if (!atual || atual.chave !== chave) return { chave, direcao: 'desc' };
  return { chave, direcao: atual.direcao === 'desc' ? 'asc' : 'desc' };
}
