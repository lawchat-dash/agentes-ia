// Painel inicial (pedido do dono, 10/12): "Conquistas" (a placa de mérito do nível atual e quanto falta para a próxima)
// e "Honorários projetados" (contratos assinados × ticket médio de cada produto; só quem gere a conta vê).
import { useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { CircleHelp, Pencil, Trophy } from "lucide-react";
import { Modal, useAcao } from "@/componentes/ui";
import { enviar } from "@/api";
import { NIVEIS_PLACA, PlacaMerito, nivelDaConta } from "./PlacaMerito";
import { VitrinePlaca } from "./VitrinePlaca";
import "./placaMerito.css";

const fmt = (n: number) => n.toLocaleString("pt-BR");

export function CartaoConquistas({ total }: { total: number }) {
  const [galeria, setGaleria] = useState(false);
  const [vitrine, setVitrine] = useState<string | null>(null);   // 11/12: placa grande em 3D
  const { atual, proximo } = nivelDaConta(total);
  const nivel = atual ?? NIVEIS_PLACA[0];
  const base = atual?.marca ?? 0;
  const pct = proximo ? Math.max(3, Math.min(100, ((total - base) / Math.max(1, proximo.marca - base)) * 100)) : 100;
  const faltam = proximo ? proximo.marca - total : 0;
  return (
    <section className="lc-ini-cartao lc-conq" aria-label="Conquistas">
      <header className="lc-ini-cartao__cab">
        <h3><Trophy aria-hidden /> Conquistas</h3>
        <button type="button" className="lc-ini-link" onClick={() => setGaleria(true)}>Ver todas</button>
      </header>
      <div className="lc-conq-linha">
        <button type="button" onClick={() => setVitrine(nivel.chave)} aria-label="Ver a placa em 3D" style={{ padding: 0, background: "none", border: 0, cursor: "zoom-in" }}>
          <PlacaMerito nivel={nivel} tamanho={210} bloqueada={!atual} />
        </button>
        <div className="lc-conq-txt">
          <span className="lc-conq-olho">{atual ? `Nível ${atual.nome}` : "Primeira placa"}</span>
          <b>{atual ? `${fmt(total)} ${total === 1 ? "contrato assinado" : "contratos assinados"}` : "Ainda sem contrato assinado"}</b>
          <small>{atual ? "Cada contrato da sua equipe com a IA conta para a próxima placa." : "A primeira placa chega no 1º contrato assinado."}</small>
          {proximo ? <>
            <div className="lc-conq-barra" role="progressbar" aria-valuemin={base} aria-valuemax={proximo.marca} aria-valuenow={total}
              aria-label={`Progresso até a placa ${proximo.nome}`}><span style={{ width: `${pct}%` }} /></div>
            <span className="lc-conq-faltam">Faltam <b>{fmt(faltam)}</b> para a placa <b>{proximo.nome}</b> ({fmt(proximo.marca)})</span>
          </> : <span className="lc-conq-faltam">Você chegou ao nível máximo. Lenda! 🏆</span>}
        </div>
      </div>
      <div className="lc-conq-trilha" aria-label="Todas as placas">
        {/* 11/12 (dono): só as conquistadas e a próxima; as outras ficam escondidas, como na galeria */}
        {NIVEIS_PLACA.filter((n) => total >= n.marca || proximo?.chave === n.chave).map((n) => (
          <button key={n.chave} type="button" className={total >= n.marca ? "" : "off"}
            onClick={() => (total >= n.marca || proximo?.chave === n.chave ? setVitrine(n.chave) : setGaleria(true))}
            title={`${n.nome}: ${n.marca === 2000 ? "+2.000" : fmt(n.marca)} ${n.marca === 1 ? "contrato" : "contratos"}${total >= n.marca ? " · conquistada" : ""}`}
            style={{ "--c1": n.cor[0], "--c2": n.cor[1], "--c3": n.cor[2] } as CSSProperties}>
            {n.marca >= 1000 ? `${n.marca / 1000}k` : n.marca === 1 ? "1º" : n.marca}
          </button>
        ))}
      </div>
      {vitrine && <VitrinePlaca total={total} inicial={vitrine} aoFechar={() => setVitrine(null)} />}
      {galeria && (
        <Modal titulo="Placas de mérito" aoFechar={() => setGaleria(false)} largura={980}
          rodape={<><span className="sp" /><button type="button" className="btn pri" onClick={() => setGaleria(false)}>Fechar</button></>}>
          <p className="sec" style={{ marginTop: 0 }}>Uma placa a cada marca de contratos assinados. {proximo ? <>Faltam <b>{fmt(faltam)}</b> para a placa {proximo.nome}.</> : "Todas conquistadas!"}</p>
          <div className="lc-conq-galeria">
            {NIVEIS_PLACA.map((n) => {
              const tem = total >= n.marca;
              const ehProxima = !tem && proximo?.chave === n.chave;
              // Só as conquistadas e a próxima à mostra; as outras ficam atrás do vidro até chegar a vez (dono, 11/12).
              return (
                <div key={n.chave} className="lc-conq-item">
                  {tem || ehProxima ? (
                    <button type="button" onClick={() => { setGaleria(false); setVitrine(n.chave); }} aria-label={`Ver a placa ${n.nome} em 3D`}
                      style={{ padding: 0, background: "none", border: 0, cursor: "zoom-in" }}><PlacaMerito nivel={n} tamanho={200} bloqueada={!tem} /></button>
                  ) : (
                    <div className="lc-conq-oculta" style={{ width: 200, height: 200 }}>
                      <PlacaMerito nivel={n} tamanho={200} bloqueada animada={false} />
                      <div className="lc-conq-vidro"><span>?</span><b>Placa surpresa</b></div>
                    </div>
                  )}
                  <small>{tem ? <b>Conquistada</b> : ehProxima ? <>Próxima: faltam <b>{fmt(n.marca - total)}</b></> : "Ainda escondida"}</small>
                </div>
              );
            })}
          </div>
        </Modal>
      )}
    </section>
  );
}

/** "R$ 120 mil", "R$ 1,2 mi", "R$ 950". */
export function reaisCurto(v: number): string {
  if (v >= 1_000_000) return `R$ ${(v / 1_000_000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mi`;
  if (v >= 1_000) return `R$ ${(v / 1_000).toLocaleString("pt-BR", { maximumFractionDigits: v >= 100_000 ? 0 : 1 })} mil`;
  return v.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
}

export interface ProdutoTicket { id_produto: string; nome: string; ticket_padrao: number | null; ticket_escritorio: number | null; contratos: number; contratos_periodo: number }
export interface Honorarios { periodo: number; total: number; produtos_com_ticket: number; contratos_sem_ticket: number; produtos?: ProdutoTicket[]; em_jogo?: number; leads_em_jogo?: number; funil?: Funil }
export interface Funil { ativo: boolean; protocolo: number; procedencia: number }
const FUNIL_PADRAO: Funil = { ativo: false, protocolo: 70, procedencia: 50 };

/** 11/12 (dono): lápis no cartão — o escritório ajusta o ticket médio de cada produto; vazio volta ao valor da LawChat. */
function EditarTicket({ produtos, funil: funilInicial, aoSalvar, aoFechar }: { produtos: ProdutoTicket[]; funil: Funil; aoSalvar: (p: ProdutoTicket[], f: Funil) => void; aoFechar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [funil, setFunil] = useState<Funil>(funilInicial);
  const contratos = produtos.reduce((s, p) => s + p.contratos, 0);
  const protocolados = Math.round(contratos * funil.protocolo / 100);
  const ganhas = Math.round(contratos * funil.protocolo / 100 * funil.procedencia / 100);
  const [valores, setValores] = useState<Record<string, string>>(
    Object.fromEntries(produtos.map((p) => [p.id_produto, String(Math.round(p.ticket_escritorio ?? p.ticket_padrao ?? 0) || "")])));
  const salvar = () => executar(async () => {
    const novos: ProdutoTicket[] = [];
    for (const p of produtos) {
      const v = Number(valores[p.id_produto] || 0);
      const escritorio = v > 0 && v !== Math.round(p.ticket_padrao ?? -1) ? v : null;
      if (escritorio !== (p.ticket_escritorio ?? null)) await enviar("/inicio/ticket-medio", { id_produto: p.id_produto, valor_brl: escritorio }, "PUT");
      novos.push({ ...p, ticket_escritorio: escritorio });
    }
    if (funil.ativo !== funilInicial.ativo || funil.protocolo !== funilInicial.protocolo || funil.procedencia !== funilInicial.procedencia)
      await enviar("/inicio/funil-honorarios", funil, "PUT");
    aoSalvar(novos, funil); aoFechar();
  }, "Ticket médio atualizado.");
  return (
    <Modal titulo="Ticket médio de honorários" aoFechar={aoFechar} largura={560}
      texto="Quanto o escritório costuma receber de honorários por contrato de cada produto. Já vem com o valor médio da LawChat; ajuste para a realidade do seu escritório."
      rodape={<><span className="sp" /><button type="button" className="btn" onClick={aoFechar}>Cancelar</button>
        <button type="button" className="btn pri" disabled={ocupado} onClick={() => void salvar()}>Salvar</button></>}>
      <div className="lc-tk-lista">
        {produtos.map((p) => {
          const v = valores[p.id_produto] ?? "";
          return (
            <div key={p.id_produto} className="lc-tk-item">
              <div className="lc-tk-nome"><b>{p.nome.replace(/\s*·\s*v\d.*$/i, "").replace(/\s*\(novo\)\s*$/i, "")}</b>
                <small>{p.ticket_padrao ? `Média LawChat: R$ ${fmt(Math.round(p.ticket_padrao))}` : "Sem valor da LawChat ainda"} · {fmt(p.contratos)} {p.contratos === 1 ? "contrato" : "contratos"}</small></div>
              <label className="lc-tk-campo"><span>R$</span>
                <input inputMode="numeric" value={v ? Number(v).toLocaleString("pt-BR") : ""} placeholder={p.ticket_padrao ? fmt(Math.round(p.ticket_padrao)) : "0"}
                  onChange={(e) => setValores({ ...valores, [p.id_produto]: e.target.value.replace(/\D/g, "").slice(0, 9) })} aria-label={`Ticket médio de ${p.nome}`} /></label>
              {p.ticket_padrao && Number(v) !== Math.round(p.ticket_padrao) && (
                <button type="button" className="lc-tk-voltar" onClick={() => setValores({ ...valores, [p.id_produto]: String(Math.round(p.ticket_padrao!)) })}>usar o da LawChat</button>
              )}
            </div>
          );
        })}
      </div>
      <div className={`lc-funil${funil.ativo ? " ligado" : ""}`}>
        <div className="lc-funil-cab">
          <div><b>Funil completo</b><small>Considera o protocolo e a procedência das causas para um valor ainda mais fiel</small></div>
          <button type="button" role="switch" aria-checked={funil.ativo} aria-label="Funil completo" className="lc-funil-chave"
            onClick={() => setFunil({ ...funil, ativo: !funil.ativo })}><span /></button>
        </div>
        {funil.ativo && <>
          <div className="lc-funil-taxas">
            {([["protocolo", "Taxa de protocolo"], ["procedencia", "Procedência"]] as const).map(([k, rotulo]) => (
              <label key={k}>
                <span>{rotulo}<em>{funil[k]}%</em></span>
                <input type="range" min={1} max={100} value={funil[k]} style={{ ["--p" as string]: `${funil[k]}%` }}
                  onChange={(e) => setFunil({ ...funil, [k]: Number(e.target.value) })} aria-label={rotulo} />
              </label>
            ))}
          </div>
          <div className="lc-funil-cadeia">
            <div><b>{fmt(contratos)}</b><small>contratos</small></div><i>→</i>
            <div className="amar"><b>{fmt(protocolados)}</b><small>protocolados</small></div><i>→</i>
            <div className="verde"><b>{fmt(ganhas)}</b><small>causas ganhas</small></div>
          </div>
        </>}
      </div>
    </Modal>
  );
}

export function CartaoHonorarios({ h: inicial, dias }: { h: Honorarios; dias: number }) {
  const [ajuda, setAjuda] = useState(false);
  const [editar, setEditar] = useState(false);
  const [produtos, setProdutos] = useState<ProdutoTicket[] | null>(null);
  const [funil, setFunil] = useState<Funil>(inicial.funil ?? FUNIL_PADRAO);
  const fator = funil.ativo ? (funil.protocolo / 100) * (funil.procedencia / 100) : 1;
  // depois de editar, recalcula aqui mesmo (contratos de cada produto × ticket do escritório ou da LawChat)
  const base: Honorarios = produtos ? {
    ...inicial, produtos,
    periodo: produtos.reduce((s, p) => s + p.contratos_periodo * (p.ticket_escritorio ?? p.ticket_padrao ?? 0), 0),
    total: produtos.reduce((s, p) => s + p.contratos * (p.ticket_escritorio ?? p.ticket_padrao ?? 0), 0),
    produtos_com_ticket: produtos.filter((p) => (p.ticket_escritorio ?? p.ticket_padrao ?? 0) > 0).length,
  } : inicial;
  // Funil completo ligado: contratos × protocolo × procedência × ticket (o que de fato vira honorário).
  const h: Honorarios = { ...base, periodo: base.periodo * fator, total: base.total * fator, em_jogo: (base.em_jogo ?? 0) * fator };
  const semTicket = h.produtos_com_ticket === 0;
  return (
    <section className="lc-ini-cartao lc-hon" aria-label="Honorários projetados">
      <div className="lc-hon-brilho" aria-hidden />
      <header className="lc-ini-cartao__cab">
        <h3><span className="lc-hon-ico" aria-hidden>💰</span> Honorários projetados</h3>
        <span className="lc-hon-botoes">
          {(h.produtos?.length ?? 0) > 0 && <button type="button" className="lc-hon-ajuda" aria-label="Ajustar o ticket médio" title="Ajustar o ticket médio do seu escritório" onClick={() => setEditar(true)}><Pencil size={15} /></button>}
          <button type="button" className="lc-hon-ajuda" aria-label="Como é calculado" aria-expanded={ajuda} onClick={() => setAjuda((v) => !v)}><CircleHelp size={16} /></button>
        </span>
      </header>
      {ajuda && (
        <p className="lc-hon-balao">Seguindo os processos operacionais certinho (atender, conferir o caso e protocolar), os contratos que a sua equipe fechou com a IA
          projetam este valor de honorários: <b>contratos assinados × ticket médio</b> de cada produto. O ticket médio é configurado em
          <b> definido pela equipe LawChat</b> para cada produto, e você pode ajustar no lápis para a realidade do seu escritório.</p>
      )}
      {semTicket ? (
        <div className="lc-hon-vazio">
          <b>Em breve, os seus honorários projetados</b>
          <span>A equipe LawChat define o valor médio de honorários de cada produto. Assim que estiver definido, este cartão mostra quanto os contratos da sua equipe com a IA projetam.</span>
        </div>
      ) : <>
        <b className="lc-hon-valor">{reaisCurto(h.periodo)}</b>
        <span className="lc-hon-sub">projetados nos últimos {dias} dias{funil.ativo ? ` · funil completo (${funil.protocolo}% protocolo, ${funil.procedencia}% procedência)` : ""}</span>
        <div className="lc-hon-total"><span>Desde o início</span><b>{reaisCurto(h.total)}</b></div>
        {(h.leads_em_jogo ?? 0) > 0 && (h.em_jogo ?? 0) > 0 && (
          <div className="lc-hon-jogo" title="Leads já qualificados, com o card em Contrato em elaboração ou Aguardando assinatura">
            <div><span>🎯 Em jogo</span><b>{reaisCurto(h.em_jogo ?? 0)}</b></div>
            <small>{fmt(h.leads_em_jogo ?? 0)} {h.leads_em_jogo === 1 ? "lead qualificado" : "leads qualificados"} em contrato e assinatura, com movimento nos últimos 90 dias. Uma ação da equipe agora faz toda a diferença para virar contrato.</small>
          </div>
        )}
        {h.contratos_sem_ticket > 0 && <span className="lc-hon-nota">{fmt(h.contratos_sem_ticket)} {h.contratos_sem_ticket === 1 ? "contrato" : "contratos"} de produto sem ticket médio não {h.contratos_sem_ticket === 1 ? "entra" : "entram"} na conta.</span>}
      </>}
      {editar && h.produtos && <EditarTicket produtos={h.produtos} funil={funil} aoSalvar={(p, f) => { setProdutos(p); setFunil(f); }} aoFechar={() => setEditar(false)} />}
    </section>
  );
}
