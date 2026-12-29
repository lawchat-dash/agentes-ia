import { useCallback, useRef, type ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { ligarArraste } from "@/lib/folha";

/**
 * Folha que sobe de baixo (celular): "Mais", filtros, escolhas. Fecha no X, tocando fora ou arrastando para baixo.
 * `cheia`: ocupa quase a tela toda desde o começo (lista longa); sem isso, a altura é a do conteúdo.
 * Para uma janela com formulário e botões no pé, use o Modal (componentes/ui.tsx): no celular ele já vira folha.
 */
export function Folha({ aberta, aoFechar, titulo, acao, rodape, cheia, classe = "", children }: {
  aberta: boolean; aoFechar: () => void; titulo: string; acao?: ReactNode; rodape?: ReactNode; cheia?: boolean; classe?: string; children: ReactNode;
}) {
  const fechar = useRef(aoFechar);
  fechar.current = aoFechar;
  const caixa = useRef<HTMLDivElement | null>(null);
  const desligar = useRef<(() => void) | null>(null);
  const guardar = useCallback((no: HTMLDivElement | null) => {
    desligar.current?.();
    desligar.current = no ? ligarArraste(no, () => fechar.current()) : null;
    caixa.current = no;
  }, []);
  return (
    <DialogPrimitive.Root open={aberta} onOpenChange={(v) => { if (!v) aoFechar(); }}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="cel-veu" />
        <DialogPrimitive.Content ref={guardar} className={`cel-folha${cheia ? " cheia" : ""}${classe ? ` ${classe}` : ""}`} aria-describedby={undefined}
          onOpenAutoFocus={(e) => { e.preventDefault(); caixa.current?.focus({ preventScroll: true }); }}>
          <div className="cel-folha-cab">
            <DialogPrimitive.Title className="cel-folha-tit">{titulo}</DialogPrimitive.Title>
            {acao}
            <DialogPrimitive.Close className="cel-folha-x" aria-label="Fechar"><X aria-hidden /></DialogPrimitive.Close>
          </div>
          <div className="cel-folha-corpo">{children}</div>
          {rodape && <div className="cel-folha-pe">{rodape}</div>}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
