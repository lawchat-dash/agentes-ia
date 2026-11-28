import type { CSSProperties } from "react";
import { emojiDoProduto, getCategoryIcon, resolveGradient } from "@/data/categories";

/** Logo e cor do produto ativado no agente (vem do servidor como `produto_visual`). */
export interface ProdutoVisual { icone: string | null; gradiente: string | null; categoria: string | null; nome?: string | null }

/** Quadrado com o emoji do produto (ou o ícone da categoria) sobre o gradiente do produto, como na Biblioteca.
 * `apagado`: agente desligado (fica em cinza). */
export function IconeProduto({ visual, tamanho = 40, apagado = false }: { visual?: ProdutoVisual | null; tamanho?: number; apagado?: boolean }) {
  const [c1, c2] = resolveGradient(visual?.gradiente, visual?.categoria);
  const emoji = emojiDoProduto(visual?.icone);
  const Icone = getCategoryIcon(visual?.categoria);
  const estilo: CSSProperties = {
    width: tamanho, height: tamanho, flex: "none", borderRadius: Math.round(tamanho * 0.3), display: "grid", placeItems: "center",
    background: `linear-gradient(150deg, ${c1}, ${c2})`, color: "#fff", fontSize: Math.round(tamanho * 0.5), lineHeight: 1,
    boxShadow: `0 6px 14px ${c2}33, inset 0 1px 0 rgba(255,255,255,.35)`, filter: apagado ? "grayscale(1) opacity(.7)" : undefined,
  };
  return (
    <span style={estilo} aria-hidden title={visual?.nome ?? undefined}>
      {emoji ?? <Icone size={Math.round(tamanho * 0.5)} strokeWidth={2} />}
    </span>
  );
}
