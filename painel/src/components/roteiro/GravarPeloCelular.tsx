// "Gravar pelo celular": gera o link seguro do roteiro deste produto (vale 24 h, só grava este roteiro, sem login), mostra
// o QR code e acompanha as gravações que chegam. O QR é gerado aqui mesmo (o link não passa por site de fora).
import { useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import { Check, Copy, Smartphone, X } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import "./gravarPeloCelular.css";

export function BotaoGravarPeloCelular({ idProduto, aoChegar }: {
  idProduto: string;
  /** Chegou gravação nova pelo celular (ou a janela fechou): quem usa recarrega a lista. */
  aoChegar: () => void;
}) {
  const [aberto, setAberto] = useState(false);
  return (
    <>
      <button type="button" className="gpc-botao" onClick={() => setAberto(true)}>
        <Smartphone size={16} /><span><b>Gravar pelo celular</b><small>O celular grava melhor: aponte a câmera para o QR code</small></span>
      </button>
      {aberto && <JanelaCelular idProduto={idProduto} aoFechar={() => { setAberto(false); aoChegar(); }} aoChegar={aoChegar} />}
    </>
  );
}

function JanelaCelular({ idProduto, aoFechar, aoChegar }: { idProduto: string; aoFechar: () => void; aoChegar: () => void }) {
  const [link, setLink] = useState<{ url: string; expira_em: string } | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [novas, setNovas] = useState(0);
  const vistas = useRef<Set<string> | null>(null);       // gravações já conhecidas (regravar cria outra, com id novo)

  useEffect(() => {
    let vivo = true;
    enviar<{ url: string; expira_em: string }>(`/roteiro-gravacao/${idProduto}/link-celular`, {})
      .then(async (l) => {
        if (!vivo) return;
        setLink(l);
        setQr(await QRCode.toDataURL(l.url, { margin: 1, width: 440, color: { dark: "#0C1811", light: "#FFFFFF" } }));
      })
      .catch((e) => vivo && setErro((e as Error).message));
    return () => { vivo = false; };
  }, [idProduto]);

  // Acompanha o que chega: a cada 5 s, as gravações que ainda não tinha visto (regravar também conta). Chegou: avisa para a lista atualizar.
  useEffect(() => {
    if (!link) return;
    let vivo = true;
    const olhar = () => api<{ partes: { gravacao: { id_midia: string } | null }[] }>(`/roteiro-gravacao/${idProduto}`)
      .then((r) => {
        if (!vivo) return;
        // Por gravação, não por parte: a parte geral repetida no mesmo produto divide a mesma gravação.
        const ids = new Set(r.partes.flatMap((p) => (p.gravacao ? [p.gravacao.id_midia] : [])));
        const antes = vistas.current;
        vistas.current = new Set([...(antes ?? []), ...ids]);
        const chegaram = antes ? [...ids].filter((id) => !antes.has(id)).length : 0;
        if (chegaram) { setNovas((n) => n + chegaram); aoChegar(); }
      }).catch(() => {});
    olhar();
    // Aba escondida: não consulta; ao voltar, olha na hora.
    const seVisivel = () => { if (!document.hidden) void olhar(); };
    const t = window.setInterval(seVisivel, 5000);
    document.addEventListener("visibilitychange", seVisivel);
    return () => { vivo = false; window.clearInterval(t); document.removeEventListener("visibilitychange", seVisivel); };
  }, [link, idProduto]); // eslint-disable-line react-hooks/exhaustive-deps

  const copiar = () => {
    if (!link) return;
    void navigator.clipboard?.writeText(link.url).then(() => toast.success("Link copiado"), () => toast.error("Não deu para copiar"));
  };
  const cancelar = async () => {
    try { await api(`/roteiro-gravacao/${idProduto}/link-celular`, { metodo: "DELETE" }); toast.success("Link cancelado"); } catch { /* segue */ }
    aoFechar();
  };
  const vence = link ? new Date(link.expira_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";

  return (
    <Dialog open onOpenChange={(a) => { if (!a) aoFechar(); }}>
      <DialogContent className="gpc max-w-md w-[calc(100vw-2rem)] p-0 gap-0 overflow-hidden rounded-2xl">
        <div className="gpc-topo">
          <span className="gpc-ic"><Smartphone size={20} /></span>
          <div><DialogTitle className="gpc-tit">Gravar pelo celular</DialogTitle>
            <DialogDescription className="gpc-sub">Aponte a câmera do celular para o código. Abre direto no roteiro deste produto, sem senha.</DialogDescription></div>
        </div>
        <div className="gpc-corpo">
          {erro ? <p className="gpc-erro">{erro}</p> : !qr ? <div className="gpc-qr gpc-qr--vazio"><span className="gpc-giro" /></div>
            : <img className="gpc-qr" src={qr} alt="QR code do link para gravar pelo celular" />}
          {link && <>
            <div className="gpc-link"><code title={link.url}>{link.url}</code>
              <button type="button" onClick={copiar}><Copy size={14} />Copiar</button></div>
            <div className={`gpc-status ${novas > 0 ? "ok" : ""}`}>
              {novas > 0 ? <><Check size={15} strokeWidth={3} />{novas === 1 ? "1 gravação nova chegou do celular" : `${novas} gravações novas chegaram do celular`}</>
                : <><span className="gpc-ponto" />Esperando as gravações do celular…</>}
            </div>
            <ul className="gpc-seg">
              <li>O link só grava este roteiro: não abre mais nada da conta.</li>
              <li>Vale até {vence}. Gerar outro cancela este.</li>
            </ul>
          </>}
        </div>
        <div className="gpc-rodape">
          {link && <button type="button" className="gpc-cancelar" onClick={() => void cancelar()}><X size={14} />Cancelar o link</button>}
          <span style={{ flex: 1 }} />
          <button type="button" className="gpc-pronto" onClick={aoFechar}>Pronto</button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
