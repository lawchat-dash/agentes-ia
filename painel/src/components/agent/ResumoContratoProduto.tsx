// Resumo do contrato dentro do produto (pedido do dono, 11/12): vem ligado e automático em todo agente, como o follow-up.
// Quando o contrato é assinado, a IA escreve o resumo do caso na nota do atendimento e no card do CRM (e, se marcado,
// no aviso de contrato assinado). Só do plano Ouro para cima: abaixo, o cartão aparece como indisponível no plano.
// Salva na hora (PUT /agentes/{id}/contrato/resumo), separado do "Confirmar e salvar".
import { useEffect, useState } from "react";
import { FileText, Lock, PencilLine } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { RichPromptEditor } from "@/components/agent/RichPromptEditor";

interface Visao {
  config: { ligado: boolean; prompt: string; modelo: string; no_aviso: boolean; id_equipe_assinado: string | null };
  prompt_padrao: string;
  liberado_no_plano?: boolean;
}

function Chave({ ligado, aoMudar, desligado, rotulo }: { ligado: boolean; aoMudar: (v: boolean) => void; desligado?: boolean; rotulo: string }) {
  return (
    <button type="button" role="switch" aria-checked={ligado} aria-label={rotulo} disabled={desligado} onClick={() => aoMudar(!ligado)}
      style={{ width: 42, height: 24, borderRadius: 99, flex: "none", position: "relative", border: 0, cursor: desligado ? "not-allowed" : "pointer",
        background: ligado ? "#00A32C" : "#D0D5DD", opacity: desligado ? .5 : 1, transition: "background .2s" }}>
      <span style={{ position: "absolute", top: 3, left: ligado ? 21 : 3, width: 18, height: 18, borderRadius: "50%", background: "#fff",
        boxShadow: "0 1px 3px rgb(0 0 0 / .25)", transition: "left .2s" }} />
    </button>
  );
}

export function ResumoContratoProduto({ idAgente }: { idAgente: string }) {
  const [v, setV] = useState<Visao | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [editar, setEditar] = useState(false);
  const [texto, setTexto] = useState("");

  useEffect(() => {
    let vivo = true;
    api<Visao>(`/agentes/${idAgente}/contrato/resumo`).then((r) => { if (vivo) setV(r); })
      .catch((e) => { if (vivo) setErro((e as Error).message || "Não deu para abrir o resumo do contrato."); });
    return () => { vivo = false; };
  }, [idAgente]);

  const salvar = async (mudanca: Partial<Visao["config"]>, aviso?: string) => {
    if (!v) return false;
    const novo = { ...v.config, ...mudanca };
    setSalvando(true);
    try {
      const r = await enviar<Visao>(`/agentes/${idAgente}/contrato/resumo`, {
        ligado: novo.ligado, no_aviso: novo.no_aviso, prompt: novo.prompt || null, modelo: novo.modelo, id_equipe_assinado: novo.id_equipe_assinado,
      }, "PUT");
      setV((antes) => ({ ...(antes as Visao), ...r, liberado_no_plano: antes?.liberado_no_plano }));
      if (aviso) toast.success(aviso, { id: "resumo-contrato" });
      return true;
    } catch (e) {
      toast.error((e as Error).message || "Não deu para salvar o resumo do contrato", { id: "resumo-contrato" });
      return false;
    } finally {
      setSalvando(false);
    }
  };

  const liberado = v?.liberado_no_plano !== false;
  return (
    <section className="ag-cartao" style={{ marginTop: 16, position: "relative" }}>
      <header className="ag-cab" style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" }}>
        <div><h3 style={{ display: "flex", alignItems: "center", gap: 6 }}><FileText size={16} /> Resumo do contrato</h3>
          <p>Automático: quando o contrato é assinado, a IA lê a conversa e escreve o resumo do caso para a equipe.</p></div>
        {liberado && v && (
          <button type="button" className="ag-btn borda peq" onClick={() => { setTexto(v.config.prompt || v.prompt_padrao); setEditar(true); }}>
            <PencilLine size={13} />Editar prompt
          </button>
        )}
      </header>
      <div className="ag-corpo" style={{ display: "grid", gap: 10 }}>
        {erro ? <p style={{ fontSize: 13, color: "#B42318" }}>{erro}</p> : !v ? <p style={{ fontSize: 13, color: "#667085" }}>Carregando…</p> : <>
          {([
            ["ligado", "Fazer o resumo do caso", "Quando o contrato for assinado, a IA escreve o resumo e coloca na nota do atendimento e no card do CRM."],
            ["no_aviso", "Levar no aviso de contrato assinado", "O aviso para a equipe espera o resumo ficar pronto e vai junto com ele."],
          ] as const).map(([chave, titulo, texto]) => (
            <div key={chave} style={{ display: "flex", gap: 12, alignItems: "flex-start", padding: "12px 14px", borderRadius: 12, background: "#F8FAF9",
              border: "1px solid #E6ECE8", opacity: !liberado || (chave === "no_aviso" && !v.config.ligado) ? .6 : 1 }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <b style={{ display: "block", fontSize: 14, color: "#101828" }}>{titulo}</b>
                <span style={{ fontSize: 12.5, color: "#667085", lineHeight: 1.45 }}>{texto}</span>
              </div>
              <Chave rotulo={titulo} ligado={liberado && Boolean(v.config[chave])} desligado={!liberado || salvando || (chave === "no_aviso" && !v.config.ligado)}
                aoMudar={(x) => void salvar({ [chave]: x } as Partial<Visao["config"]>, x ? `${titulo}: ligado` : `${titulo}: desligado`)} />
            </div>
          ))}
        </>}
      </div>
      {!liberado && (
        <div style={{ position: "absolute", inset: 0, borderRadius: "inherit", display: "grid", placeItems: "center",
          background: "rgb(255 255 255 / .55)", backdropFilter: "blur(1.5px)" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "10px 14px", borderRadius: 12, background: "#101828", color: "#fff", fontSize: 13 }}>
            <Lock size={14} /> Indisponível no seu plano. O resumo do contrato é do plano <b>Ouro</b> para cima.
          </div>
        </div>
      )}

      <Dialog open={editar} onOpenChange={(a) => { if (!a) setEditar(false); }}>
        <DialogContent className="max-w-4xl w-[calc(100vw-24px)] max-h-[90vh] flex flex-col gap-3">
          <DialogHeader><DialogTitle>Prompt do resumo do contrato</DialogTitle></DialogHeader>
          <p style={{ fontSize: 12.5, color: "#667085", margin: 0 }}>O roteiro que a IA segue para escrever o resumo deste agente. O que mudar vale só para ele.</p>
          <div style={{ overflowY: "auto", minHeight: 0 }}>
            <RichPromptEditor value={texto} onChange={setTexto} semMidia compact minHeight="min-h-[360px]" />
          </div>
          <div style={{ display: "flex", gap: 8, justifyContent: "space-between", alignItems: "center" }}>
            <button type="button" className="ag-btn borda peq" onClick={() => setTexto(v?.prompt_padrao ?? "")}>Voltar ao padrão do produto</button>
            <span style={{ flex: 1 }} />
            <button type="button" className="ag-btn borda peq" onClick={() => setEditar(false)}>Cancelar</button>
            <button type="button" className="ag-btn verde peq" disabled={salvando}
              onClick={async () => { if (await salvar({ prompt: texto.trim() === (v?.prompt_padrao ?? "").trim() ? "" : texto }, "Prompt do resumo salvo")) setEditar(false); }}>
              {salvando ? "Salvando…" : "Salvar prompt"}
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}

export default ResumoContratoProduto;
