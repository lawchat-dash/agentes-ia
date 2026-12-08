// Passo "Áudios do agente" do Início: abre o mesmo popup dos áudios do benefício da ativação (AudiosDoBeneficio):
// ouvir os áudios prontos e escolher a voz, ou gravar com a sua voz. Um benefício com áudio: o popup dele direto. Vários:
// o atalho "Roteiros de gravação", que lista os benefícios e abre o mesmo popup.
import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useCarregar } from "@/componentes/ui";
import { AudiosDoBeneficio } from "@/components/roteiro/AudiosDoBeneficio";
import type { ProdutoComRoteiro } from "@/components/roteiro/tipos";

export function ModalEscolhaAudios({ aoFechar }: { aoFechar: () => void }) {
  const navegar = useNavigate();
  const { dados, erro } = useCarregar<{ produtos: ProdutoComRoteiro[] }>("/roteiro-gravacao", [], { guardar: false });
  const produtos = dados?.produtos ?? [];
  const unico = produtos.length === 1 ? produtos[0] : null;
  useEffect(() => {
    if (erro || (dados && !unico)) { aoFechar(); navegar("/meus-produtos"); }   // o roteiro fica dentro de cada produto
  }, [dados, erro, unico, aoFechar, navegar]);
  if (!unico) return null;
  return <AudiosDoBeneficio idProduto={unico.id} nome={unico.nome} aberto aoFechar={aoFechar} />;
}
