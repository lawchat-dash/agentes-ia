// Resumo do contrato dentro do produto (pedido do dono, 11/12): vem ligado e automático em todo agente, como o follow-up.
// No passo Integrações aparece como integração à parte, logo abaixo da ZapSign (Ativar / Configurar).
// Quando o contrato é assinado, a IA escreve o resumo do caso na nota do atendimento e no card do CRM (e, se marcado,
// no aviso de contrato assinado). Só do plano Ouro para cima: abaixo, o cartão aparece como indisponível no plano.
// Salva na hora (PUT /agentes/{id}/contrato/resumo), separado do "Confirmar e salvar".
import { useEffect, useState } from "react";
import { Check, FileText, Lock, PencilLine, Plus, Settings2, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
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

/** idAgente null: agente ainda não criado (ativação guiada antes de passar do Contrato). O cartão aparece no mesmo lugar,
 *  abaixo da ZapSign, como "Já vem ligado" (12/12, dono: o resumo mudava de lugar entre a ativação e a edição). */
export function ResumoContratoProduto({ idAgente }: { idAgente: string | null }) {
  const [v, setV] = useState<Visao | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [editar, setEditar] = useState(false);
  const [config, setConfig] = useState(false);
  const [texto, setTexto] = useState("");

  useEffect(() => {
    if (!idAgente) return;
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
  const ativo = liberado && !!v?.config.ligado;
  // 11/12 (dono): no passo Integrações, o resumo aparece como uma integração à parte, logo abaixo da ZapSign:
  // linha igual à da ZapSign com o selo da situação e "Ativar" / "Configurar"; os ajustes abrem num popup.
  return (
    <>
      <Card className="p-4 lc-card" style={{ position: "relative" }}>
        <div className="flex items-center gap-4">
          <div className="size-11 rounded-xl grid place-items-center text-white shrink-0"
            style={{ backgroundImage: "linear-gradient(135deg, #14C949, #00852A)", boxShadow: "0 4px 12px rgb(0 133 42 / .25)" }}>
            <FileText className="size-5" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-bold text-[#101828]">Resumo do contrato</span>
              <span className="text-[9px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-[#E6F5EB] text-[#00852A] inline-flex items-center gap-1"><Sparkles className="size-2.5" />IA</span>
              {erro ? <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#FEF3F2] text-[#B42318]">Não carregou</span>
                : !idAgente ? <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-success/15 text-success border border-success/30 inline-flex items-center gap-1"><Check className="size-2.5" strokeWidth={3} />Já vem ligado</span>
                : !v ? null
                : !liberado ? <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#f1f5f9] text-[#64748b] inline-flex items-center gap-1"><Lock className="size-2.5" />Plano Ouro ou acima</span>
                : ativo ? <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-success/15 text-success border border-success/30 inline-flex items-center gap-1"><Check className="size-2.5" strokeWidth={3} />Ativo{v.config.no_aviso ? " · vai no aviso" : ""}</span>
                : <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#f1f5f9] text-[#64748b]">Desligado</span>}
            </div>
            <p className="text-xs text-muted-foreground mt-0.5 line-clamp-2">Quando o contrato é assinado, a IA lê a conversa e escreve o resumo do caso na nota do atendimento e no card do CRM. Funciona com a ZapSign e com o TramitaSign.</p>
          </div>
          {v && liberado && (ativo ? (
            <Button variant="outline" className="shrink-0" onClick={() => setConfig(true)}><Settings2 className="size-4 mr-1.5" />Configurar</Button>
          ) : (
            <Button className="shrink-0 bg-gradient-primary text-white shadow-glow" disabled={salvando}
              onClick={() => void salvar({ ligado: true }, "Resumo do contrato ativado")}><Plus className="size-4 mr-1.5" />{salvando ? "Ativando…" : "Ativar"}</Button>
          ))}
        </div>
      </Card>

      <Dialog open={config} onOpenChange={setConfig}>
        <DialogContent className="max-w-lg">
          <DialogHeader><DialogTitle className="flex items-center gap-2"><FileText className="size-4" /> Resumo do contrato</DialogTitle></DialogHeader>
          <p style={{ fontSize: 12.5, color: "#667085", margin: 0 }}>Quando o contrato for assinado, a IA lê a conversa e escreve o resumo do caso para a equipe.</p>
          {v && <div style={{ display: "grid", gap: 10 }}>
            {([
              ["ligado", "Fazer o resumo do caso", "Coloca o resumo na nota do atendimento e no card do CRM."],
              ["no_aviso", "Levar no aviso de contrato assinado", "O aviso para a equipe espera o resumo ficar pronto e vai junto com ele."],
            ] as const).map(([chave, titulo, texto]) => (
              <div key={chave} style={{ display: "flex", gap: 12, alignItems: "flex-start", padding: "12px 14px", borderRadius: 12, background: "#F8FAF9",
                border: "1px solid #E6ECE8", opacity: chave === "no_aviso" && !v.config.ligado ? .6 : 1 }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <b style={{ display: "block", fontSize: 14, color: "#101828" }}>{titulo}</b>
                  <span style={{ fontSize: 12.5, color: "#667085", lineHeight: 1.45 }}>{texto}</span>
                </div>
                <Chave rotulo={titulo} ligado={Boolean(v.config[chave])} desligado={salvando || (chave === "no_aviso" && !v.config.ligado)}
                  aoMudar={(x) => void salvar({ [chave]: x } as Partial<Visao["config"]>, x ? `${titulo}: ligado` : `${titulo}: desligado`)} />
              </div>
            ))}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginTop: 4 }}>
              <button type="button" className="ag-btn borda peq" onClick={() => { setTexto(v.config.prompt || v.prompt_padrao); setEditar(true); }}>
                <PencilLine size={13} />Editar prompt
              </button>
              <button type="button" className="ag-btn verde peq" onClick={() => setConfig(false)}>Pronto</button>
            </div>
          </div>}
        </DialogContent>
      </Dialog>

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
    </>
  );
}

export default ResumoContratoProduto;
