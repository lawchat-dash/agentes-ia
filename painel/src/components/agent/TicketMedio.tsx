// Ticket médio do produto (pedido do dono, 10/12): o valor médio de honorários de um contrato deste produto. Entra nos
// "Honorários projetados" do Painel inicial (contratos assinados × ticket médio). Salva na hora, separado do "Confirmar e salvar".
import { useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { api, enviar } from "@/api";

const reais = (v: number) => v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const paraNumero = (t: string) => Number(t.replace(/[^\d,]/g, "").replace(",", ".")) || 0;

export function TicketMedio({ idAtivado }: { idAtivado: string }) {
  const [valor, setValor] = useState("");
  const [salvo, setSalvo] = useState<number | null>(null);
  const [salvando, setSalvando] = useState(false);
  useEffect(() => {
    let vivo = true;
    api<{ tickets: Record<string, number> }>("/produtos-ativados/tickets-medios").then((r) => {
      if (!vivo) return;
      const v = Number(r?.tickets?.[idAtivado] ?? 0);
      setSalvo(v);
      setValor(v ? String(Math.round(v)) : "");
    }).catch(() => setSalvo(0));
    return () => { vivo = false; };
  }, [idAtivado]);
  const numero = paraNumero(valor);
  const mudou = salvo != null && numero !== salvo;
  const salvar = async () => {
    setSalvando(true);
    try {
      await enviar(`/produtos-ativados/${idAtivado}/ticket-medio`, { valor: numero }, "PUT");
      setSalvo(numero);
      toast.success(numero ? `Ticket médio salvo: ${reais(numero)}` : "Ticket médio apagado", { id: "ticket-medio" });
    } catch (e) {
      toast.error((e as Error).message || "Não deu para salvar o ticket médio", { id: "ticket-medio" });
    } finally {
      setSalvando(false);
    }
  };
  return (
    <section className="ag-cartao" style={{ marginTop: 16 }}>
      <header className="ag-cab"><div><h3>💰 Ticket médio do produto</h3>
        <p>O valor médio de honorários de um contrato deste produto. Entra nos <b>Honorários projetados</b> do Painel inicial
          (contratos assinados × ticket médio), que só quem gere a conta vê. Salva na hora.</p></div></header>
      <div className="ag-corpo" style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        <label style={{ display: "flex", alignItems: "center", gap: 6, padding: "0 12px", height: 42, borderRadius: 12, border: "1px solid #DDE3E0", background: "#fff", minWidth: 220 }}>
          <span style={{ color: "#667085", fontWeight: 600 }}>R$</span>
          <input inputMode="numeric" value={valor} placeholder="Ex.: 3.500" aria-label="Ticket médio em reais"
            onChange={(e) => setValor(e.target.value.replace(/[^\d.,]/g, ""))} onKeyDown={(e) => { if (e.key === "Enter" && mudou) void salvar(); }}
            style={{ border: 0, outline: "none", fontSize: 16, fontWeight: 600, width: 160, background: "transparent" }} />
        </label>
        <button type="button" className="ag-btn verde peq" disabled={!mudou || salvando} onClick={() => void salvar()}>
          {salvando ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}{salvando ? "Salvando…" : "Salvar ticket"}
        </button>
        {salvo != null && !mudou && salvo > 0 && <span style={{ fontSize: 12.5, color: "#00852A" }}>Salvo: {reais(salvo)} por contrato</span>}
      </div>
    </section>
  );
}

export default TicketMedio;
