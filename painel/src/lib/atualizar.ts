/*
 * Atualizar a tela sem recarregar a página: quem busca dados (useCarregar e as buscas do React Query) se inscreve aqui, e
 * o gesto de puxar para baixo do celular chama todos de uma vez. No aplicativo da tela inicial não existe o botão de
 * recarregar do navegador.
 */
type Busca = () => Promise<unknown>;
const buscas = new Set<Busca>();

export function aoAtualizar(busca: Busca): () => void {
  buscas.add(busca);
  return () => { buscas.delete(busca); };
}

/** Termina quando todas as buscas da tela responderam (com ou sem erro). */
export const atualizarTela = () => Promise.allSettled([...buscas].map((busca) => busca()));
