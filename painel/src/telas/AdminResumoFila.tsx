// Superadmin > Configurações > Resumo da fila (dono, 28/12 e 02/01): todo dia, na hora escolhida, o grupo de alerta da
// conta recebe os leads em que ninguém da equipe entrou em ação, com motivo e link. Desligado em todas as contas até ligar uma a uma.
// Backend: app/gestao/resumo_da_fila.py.
import { useEffect, useState } from "react";
import { api, enviar } from "../api";
import { Alerta, Interruptor, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import { Balao, Bloco } from "./AdminConfiguracoes";

interface Conta { id: string; nome: string; grupo: string | null; ligado: boolean; hora: number; ultimo: { situacao: string; criado_em: string } | null }
const HORAS = [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18];
const hh = (h: number) => `${String(h).padStart(2, "0")}h`;
const SITUACAO: Record<string, string> = { feita: "enviado", pendente: "na fila de envio", executando: "enviando", falhou: "não saiu", cancelada: "ninguém esperava, não mandou" };
const quando = (iso: string) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

export function ResumoDaFila({ titulo }: { titulo: string }) {
  const { dados, erro, recarregar } = useCarregar<Conta[]>("/admin/resumo-fila", []);
  const { ocupado, executar } = useAcao();
  const [confirmar, janela] = useConfirmar();
  const [sel, setSel] = useState<string | null>(null);
  const [previa, setPrevia] = useState<{ texto: string | null } | "erro" | null>(null);
  const atual = (dados ?? []).find((c) => c.id === (sel ?? dados?.[0]?.id));
  useEffect(() => {
    if (!atual?.id) return;
    let vivo = true;
    setPrevia(null);
    api<{ texto: string | null }>(`/admin/resumo-fila/${atual.id}/previa`)
      .then((p) => { if (vivo) setPrevia(p); }).catch(() => { if (vivo) setPrevia("erro"); });
    return () => { vivo = false; };
  }, [atual?.id]);

  const salvar = async (c: Conta, campos: Partial<Conta>) => {
    const x = { ...c, ...campos };
    if (campos.ligado) {
      const ok = await confirmar({
        titulo: `Ligar o resumo da fila de ${c.nome}?`, confirmar: "Ligar",
        texto: <>Todo dia às <b>{hh(x.hora)}</b>, o grupo <b>{c.grupo}</b> recebe os leads em que ninguém da equipe entrou em ação. O cliente vê essa mensagem. Dia sem ninguém esperando não manda nada.</>,
      });
      if (!ok) return;
    }
    const r = await executar(() => enviar(`/admin/resumo-fila/${c.id}`, { ligado: x.ligado, hora: x.hora }, "PUT"),
      campos.ligado === undefined ? "Hora salva." : x.ligado ? "Resumo da fila ligado." : "Resumo da fila desligado.");
    if (r !== undefined) recarregar();
  };

  const ligadas = (dados ?? []).filter((c) => c.ligado).length;
  return (
    <>
      {janela}
      <div className="cfg-cabeca"><h1 className="cfg-tit">{titulo}</h1></div>
      {erro && <Alerta tipo="bad">Não deu para carregar as contas: {erro}</Alerta>}
      {dados && (
        <Bloco titulo="Contas" texto={<><b>{ligadas} de {dados.length}</b> ligadas. A mensagem sai no grupo de alerta da conta, todo dia. Clique numa conta para ver o texto que sairia agora.</>}>
          <div className="cfg-dupla">
            <div className="cfg-lista">
              {dados.map((c) => (
                <div key={c.id} className={`cfg-cliente ${c.id === atual?.id ? "on" : ""}`} onClick={() => setSel(c.id)}>
                  <div className="cfg-cliente-topo">
                    <div className="min-w-0"><b>{c.nome}</b>
                      <span className="cfg-cliente-sub">{!c.grupo ? "Sem grupo de alerta" : c.ligado ? `Todo dia às ${hh(c.hora)}` : "Desligado"}</span></div>
                    <div onClick={(ev) => ev.stopPropagation()}>
                      <Interruptor ligado={c.ligado} rotulo={`Resumo da fila de ${c.nome}`} desligado={ocupado || (!c.ligado && !c.grupo)}
                        aoMudar={(v) => void salvar(c, { ligado: v })} />
                    </div>
                  </div>
                  {c.grupo && (
                    <div className="cfg-cliente-campos" onClick={(ev) => ev.stopPropagation()}>
                      <label className="cfg-campo cfg-hora"><span>Hora do envio</span>
                        <select className="inp" value={c.hora} disabled={ocupado} onChange={(ev) => void salvar(c, { hora: Number(ev.target.value) })}>
                          {[...new Set([...HORAS, c.hora])].sort((a, b) => a - b).map((h) => <option key={h} value={h}>{hh(h)}</option>)}
                        </select></label>
                    </div>
                  )}
                  {c.ultimo && <div className="cfg-cliente-pe">Último: {SITUACAO[c.ultimo.situacao] ?? c.ultimo.situacao}, {quando(c.ultimo.criado_em)}</div>}
                </div>
              ))}
            </div>
            <div className="cfg-previa">
              <div className="cfg-previa-topo"><b>Mensagem de agora</b></div>
              {atual && (
                <div className="rd-celular">
                  <div className="rd-celular-topo"><span className="rd-av">{(atual.grupo ?? atual.nome)[0]?.toUpperCase()}</span>
                    <div><b>{atual.grupo ?? "Sem grupo de alerta"}</b><small>{atual.nome}</small></div></div>
                  <div className="rd-celular-chat">
                    {previa === null ? <div className="rd-carregando">Montando a mensagem…</div>
                      : previa === "erro" ? <div className="rd-carregando">Não deu para montar a mensagem.</div>
                        : previa.texto ? <Balao texto={previa.texto} /> : <div className="rd-carregando">Ninguém esperando agora: não mandaria nada.</div>}
                  </div>
                </div>
              )}
            </div>
          </div>
        </Bloco>
      )}
    </>
  );
}
