// As partes da revisão de um relatório de atendimento: pontos, quem chamar, o que funcionou, textos e o que conferir. Tudo o
// que muda aqui vira edição (só o que mudou), guardada à parte: gerar o relatório de novo não perde a revisão.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Copy, ExternalLink, MessagesSquare, Plus, Trash2 } from "lucide-react";
import { useAvisar } from "../../componentes/ui";
import type { ConversaAberta } from "./ConversaDoRelatorio";
import { contar, type Edicoes, type Exemplo, type Grupo, type Item, type Lado, type Ponto, type Retorno, type Revisao, type Textos } from "./tipos";

type Secao = "pontos" | "retornos" | "bons";
type Campos = Record<string, unknown>;

/** Tira o que ficou sem mudança: campo indefinido e objeto vazio (lista vazia fica: quer dizer "sem itens"). */
export function enxugar<T>(x: T): T {
  if (Array.isArray(x) || x === null || typeof x !== "object") return x;
  const saida: Campos = {};
  for (const [k, v] of Object.entries(x as Campos)) {
    const limpo = enxugar(v);
    if (limpo === undefined || (limpo && typeof limpo === "object" && !Array.isArray(limpo) && !Object.keys(limpo).length)) continue;
    saida[k] = limpo;
  }
  return saida as T;
}
export function igual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a), kb = Object.keys(b);
  return ka.length === kb.length && ka.every((k) => igual((a as Campos)[k], (b as Campos)[k]));
}

/** O rascunho da revisão. Um campo que volta ao valor salvo deixa de ser mudança. */
export class Rascunho {
  constructor(readonly atual: Edicoes, private salvo: Edicoes, private guardar: (e: Edicoes) => void) {}

  ler<T>(secao: Secao, chave: string, campo: string, valorSalvo: T): T {
    const v = (this.atual[secao]?.[chave] as Campos | undefined)?.[campo];
    return v === undefined ? valorSalvo : (v as T);
  }

  mudar(secao: Secao, itens: { chave: string; campo: string; valor: unknown; valorSalvo: unknown }[]) {
    const mapa: Record<string, Campos> = { ...(this.atual[secao] as Record<string, Campos> | undefined) };
    for (const { chave, campo, valor, valorSalvo } of itens) {
      const antes = (this.salvo[secao]?.[chave] as Campos | undefined)?.[campo];
      mapa[chave] = { ...mapa[chave], [campo]: valor === valorSalvo ? antes : valor };
    }
    this.guardar(enxugar({ ...this.atual, [secao]: mapa }));
  }

  texto<K extends keyof Textos>(k: K, valorSalvo: Textos[K]): Textos[K] {
    const v = this.atual.textos?.[k];
    return v === undefined ? valorSalvo : Array.isArray(v) ? (v as Textos[K]) : ({ ...valorSalvo, ...v } as Textos[K]);
  }

  mudarLista(k: "bons" | "plano_equipe" | "plano_lawchat", itens: Item[], valorSalvo: Item[]) {
    this.guardar(enxugar({ ...this.atual, textos: { ...this.atual.textos, [k]: igual(itens, valorSalvo) ? this.salvo.textos?.[k] : itens } }));
  }

  mudarCapa(k: keyof Textos["resumo"], valor: string, valorSalvo: string) {
    const resumo = { ...this.atual.textos?.resumo, [k]: valor === valorSalvo ? this.salvo.textos?.resumo?.[k] : valor };
    this.guardar(enxugar({ ...this.atual, textos: { ...this.atual.textos, resumo } }));
  }

  mudarGrupo(tipo: string, k: "explica" | "fazer", valor: string, valorSalvo: string) {
    const grupos = this.atual.textos?.grupos, antes = this.salvo.textos?.grupos?.[tipo]?.[k];
    const novo = { ...grupos, [tipo]: { ...grupos?.[tipo], [k]: valor === valorSalvo ? antes : valor } };
    this.guardar(enxugar({ ...this.atual, textos: { ...this.atual.textos, grupos: novo } }));
  }
}

const CRESCE = typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content");

/** Texto que se edita no lugar: parece texto e vira campo ao clicar. */
export function Editavel({ valor, aoMudar, rotulo, max, vazio, classe = "" }: { valor: string; aoMudar: (v: string) => void; rotulo: string; max: number; vazio?: string; classe?: string }) {
  const no = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    if (CRESCE || !no.current) return;
    no.current.style.height = "auto";
    no.current.style.height = `${no.current.scrollHeight + 2}px`;
  }, [valor]);
  return <textarea ref={no} rows={1} className={`rel-editavel ${classe}`} aria-label={rotulo} maxLength={max} value={valor} placeholder={vazio} onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
    onChange={(e) => aoMudar(e.target.value.replace(/\s*\n\s*/g, " "))} />;
}

function Caixa({ marcado, meio, aoMudar, rotulo }: { marcado: boolean; meio?: boolean; aoMudar: (v: boolean) => void; rotulo: string }) {
  return <input type="checkbox" className="rel-caixa" aria-label={rotulo} title={marcado ? "Está no PDF" : "Fora do PDF"} checked={marcado}
    ref={(el) => { if (el) el.indeterminate = Boolean(meio); }} onChange={(e) => aoMudar(e.target.checked)} />;
}

function QuemE({ x, quando, children }: { x: { nome: string; etapa: string }; quando?: string; children?: ReactNode }) {
  return <div className="rel-quem"><b>{x.nome}</b>{x.etapa && <span>{x.etapa}</span>}{quando && <span>{quando}</span>}{children}</div>;
}

type Abrir = (c: ConversaAberta) => void;
const VerConversa = ({ abrir, conversa }: { abrir: Abrir; conversa: ConversaAberta }) => (
  <button type="button" className="btn sm" onClick={() => abrir(conversa)}><MessagesSquare />Ver conversa</button>
);

// ------------------------------------------------------------------ pontos
const DE_ONDE: Record<Ponto["origem"], [string, string]> = {
  medido: ["pelo horário", "Achado pelo horário das mensagens e pelas etapas do sistema."],
  leitura: ["pela leitura", "Achado na leitura da conversa e conferido numa segunda leitura."],
  registrado: ["auditoria", "Erro já confirmado numa auditoria da LawChat."],
};
const POR_VEZ = 6;

function CartaoPonto({ p, titulo, rasc, abrir }: { p: Ponto; titulo: string; rasc: Rascunho; abrir: Abrir }) {
  const incluir = rasc.ler("pontos", p.id, "incluir", p.incluir);
  const texto = (campo: "o_que_houve" | "detalhe" | "o_que_fazer") => (v: string) => rasc.mudar("pontos", [{ chave: p.id, campo, valor: v, valorSalvo: p[campo] ?? "" }]);
  const [de, explica] = DE_ONDE[p.origem];
  const fazer = rasc.ler("pontos", p.id, "o_que_fazer", p.o_que_fazer ?? "");
  return (
    <li className={`rel-ponto${incluir ? "" : " is-fora"}`}>
      <Caixa marcado={incluir} rotulo={`Pôr no PDF o ponto de ${p.nome}`} aoMudar={(v) => rasc.mudar("pontos", [{ chave: p.id, campo: "incluir", valor: v, valorSalvo: p.incluir }])} />
      <div className="rel-ponto-corpo">
        <QuemE x={p} quando={p.quando}>
          {p.peso === "alto" && <span className="rd-pill rel-alto">pesa mais</span>}
          <span className="rel-origem" title={explica}>{de}</span>
          {p.corrigido && <span className="rd-pill ok" title="Este ponto já foi corrigido na IA">já corrigido</span>}
        </QuemE>
        <Editavel valor={rasc.ler("pontos", p.id, "o_que_houve", p.o_que_houve)} aoMudar={texto("o_que_houve")} max={700} rotulo={`O que houve com ${p.nome}`}
          vazio={p.origem === "registrado" ? "Erro registrado sem texto para o cliente. Escreva aqui se quiser pôr no PDF." : "Vazio volta para o texto original"} />
        {p.origem === "medido" && (p.detalhe || rasc.ler("pontos", p.id, "detalhe", "")) && (
          <Editavel classe="is-detalhe" valor={rasc.ler("pontos", p.id, "detalhe", p.detalhe ?? "")} aoMudar={texto("detalhe")} max={700} rotulo={`Detalhe do ponto de ${p.nome}`} vazio="Sem detalhe" />)}
        {(p.o_que_fazer || fazer) && <label className="rel-fazer"><span>O que fazer</span>
          <Editavel valor={fazer} aoMudar={texto("o_que_fazer")} max={300} rotulo={`O que fazer no caso de ${p.nome}`} vazio="Sem sugestão neste caso" /></label>}
      </div>
      <VerConversa abrir={abrir} conversa={{ lead: p.lead, titulo, provas: p.mensagens }} />
    </li>
  );
}

function CartaoGrupo({ g, rasc, abrir }: { g: Grupo; rasc: Rascunho; abrir: Abrir }) {
  const [tudo, setTudo] = useState(false);
  const marcados = g.pontos.filter((p) => rasc.ler("pontos", p.id, "incluir", p.incluir)).length;
  const todos = (v: boolean) => rasc.mudar("pontos", g.pontos.map((p) => ({ chave: p.id, campo: "incluir", valor: v, valorSalvo: p.incluir })));
  const meu = rasc.atual.textos?.grupos?.[g.tipo];
  const visiveis = tudo ? g.pontos : g.pontos.slice(0, POR_VEZ);
  return (
    <section className="rel-grupo">
      <header>
        <Caixa marcado={marcados === g.pontos.length} meio={marcados > 0 && marcados < g.pontos.length} rotulo={`Pôr no PDF todos de: ${g.titulo}`} aoMudar={todos} />
        <div><h3>{g.titulo}</h3>
          <Editavel valor={meu?.explica ?? g.explica} max={500} rotulo={`Explicação de: ${g.titulo}`} vazio="Vazio volta para o texto original" aoMudar={(v) => rasc.mudarGrupo(g.tipo, "explica", v, g.explica)} />
          <label className="rel-fazer"><span>O que fazer</span>
            <Editavel valor={meu?.fazer ?? g.fazer} max={400} rotulo={`O que fazer em: ${g.titulo}`} vazio="Vazio volta para o texto original" aoMudar={(v) => rasc.mudarGrupo(g.tipo, "fazer", v, g.fazer)} /></label></div>
        <span className="rel-conta">{marcados === g.pontos.length ? `${marcados} no PDF` : `${marcados} de ${g.pontos.length} no PDF`}</span>
      </header>
      <ul>{visiveis.map((p) => <CartaoPonto key={p.id} p={p} titulo={g.titulo} rasc={rasc} abrir={abrir} />)}</ul>
      {g.pontos.length > POR_VEZ && <button type="button" className="rel-ver-mais" onClick={() => setTudo(!tudo)}>{tudo ? "Mostrar menos" : `Mostrar os outros ${g.pontos.length - POR_VEZ}`}</button>}
    </section>
  );
}

const SOBRE: Record<Lado, string> = {
  equipe: "Contatos que uma pessoa da equipe podia ter feito.",
  supervisao: "Momentos em que a IA pediu ajuda, ficou desligada ou travou e ninguém entrou.",
  ia: "Estes pontos também vão no PDF do cliente. Se preferir tratar só com a LawChat, tire todos.",
};

export function Pontos({ r, rasc, abrir }: { r: Revisao; rasc: Rascunho; abrir: Abrir }) {
  if (!r.grupos.length) return <p className="rel-vazio">Nenhum ponto de melhoria neste período.</p>;
  return <>{r.lados.map(({ codigo, titulo }) => {
    const grupos = r.grupos.filter((g) => g.lado === codigo), pontos = grupos.flatMap((g) => g.pontos);
    if (!grupos.length) return null;
    const algum = pontos.some((p) => rasc.ler("pontos", p.id, "incluir", p.incluir));
    return (
      <div key={codigo} className={`rel-lado is-${codigo}`}>
        <div className="rel-lado-topo"><div><h2>{titulo}</h2><p>{SOBRE[codigo]}</p></div>
          <button type="button" className="btn sm" onClick={() => rasc.mudar("pontos", pontos.map((p) => ({ chave: p.id, campo: "incluir", valor: !algum, valorSalvo: p.incluir })))}>
            {algum ? "Tirar todos do PDF" : "Pôr todos no PDF"}</button></div>
        {grupos.map((g) => <CartaoGrupo key={g.tipo} g={g} rasc={rasc} abrir={abrir} />)}
      </div>
    );
  })}</>;
}

// ------------------------------------------------------------------ quem chamar de novo
function CartaoRetorno({ x, rasc, abrir }: { x: Retorno; rasc: Rascunho; abrir: Abrir }) {
  const avisar = useAvisar();
  const incluir = rasc.ler("retornos", x.lead, "incluir", x.incluir), mensagem = rasc.ler("retornos", x.lead, "mensagem", x.mensagem);
  const copiar = async () => { try { await navigator.clipboard.writeText(mensagem); avisar("Mensagem copiada."); } catch { avisar("Não deu para copiar.", "bad"); } };
  return (
    <li className={`rel-ponto${incluir ? "" : " is-fora"}`}>
      <Caixa marcado={incluir} rotulo={`Pôr ${x.nome} na lista do PDF`} aoMudar={(v) => rasc.mudar("retornos", [{ chave: x.lead, campo: "incluir", valor: v, valorSalvo: x.incluir }])} />
      <div className="rel-ponto-corpo">
        <QuemE x={x} quando={`última fala do lead: ${x.ultima}`}>{x.prioridade === "alta" && <span className="rd-pill rel-alto">chamar primeiro</span>}</QuemE>
        <Editavel valor={rasc.ler("retornos", x.lead, "motivo", x.motivo)} max={400} rotulo={`Por que chamar ${x.nome}`} vazio="Vazio volta para o texto original"
          aoMudar={(v) => rasc.mudar("retornos", [{ chave: x.lead, campo: "motivo", valor: v, valorSalvo: x.motivo }])} />
        <label className="rel-fazer is-mensagem"><span>Mensagem sugerida</span>
          <Editavel valor={mensagem} max={700} rotulo={`Mensagem para ${x.nome}`} vazio="Vazio volta para o texto original"
            aoMudar={(v) => rasc.mudar("retornos", [{ chave: x.lead, campo: "mensagem", valor: v, valorSalvo: x.mensagem }])} /></label>
      </div>
      <div className="rel-ponto-acoes"><VerConversa abrir={abrir} conversa={{ lead: x.lead, titulo: "Vale chamar de novo", provas: [] }} />
        <button type="button" className="btn sm ghost" onClick={() => void copiar()}><Copy />Copiar mensagem</button></div>
    </li>
  );
}

export function Retornos({ r, rasc, abrir }: { r: Revisao; rasc: Rascunho; abrir: Abrir }) {
  if (!r.retornos.length) return <p className="rel-vazio">Ninguém para chamar de novo neste período.</p>;
  const marcados = r.retornos.filter((x) => rasc.ler("retornos", x.lead, "incluir", x.incluir)).length;
  return (
    <div className="rel-lado">
      <div className="rel-lado-topo"><div><h2>Quem vale chamar de novo</h2>
        <p>{contar(marcados, "lead vai", "leads vão")} no PDF, de {contar(r.retornos.length, "achado", "achados")}. Os primeiros são os que estavam mais perto de fechar.</p></div></div>
      <section className="rel-grupo"><ul>{r.retornos.map((x) => <CartaoRetorno key={x.lead} x={x} rasc={rasc} abrir={abrir} />)}</ul></section>
    </div>
  );
}

// ------------------------------------------------------------------ o que funcionou
export function Exemplos({ r, rasc, abrir }: { r: Revisao; rasc: Rascunho; abrir: Abrir }) {
  const cartao = (b: Exemplo) => {
    const incluir = rasc.ler("bons", b.id, "incluir", b.incluir);
    return (
      <li key={b.id} className={`rel-ponto${incluir ? "" : " is-fora"}`}>
        <Caixa marcado={incluir} rotulo={`Deixar o exemplo de ${b.nome} disponível para o PDF`} aoMudar={(v) => rasc.mudar("bons", [{ chave: b.id, campo: "incluir", valor: v, valorSalvo: b.incluir }])} />
        <div className="rel-ponto-corpo"><QuemE x={b} quando={b.quando}><span className="rd-pill ok">{b.titulo}</span></QuemE>
          <Editavel valor={rasc.ler("bons", b.id, "o_que_houve", b.o_que_houve)} max={700} rotulo={`O bom exemplo de ${b.nome}`} vazio="Vazio volta para o texto original"
            aoMudar={(v) => rasc.mudar("bons", [{ chave: b.id, campo: "o_que_houve", valor: v, valorSalvo: b.o_que_houve }])} /></div>
        <VerConversa abrir={abrir} conversa={{ lead: b.lead, titulo: b.titulo, provas: b.mensagens }} />
      </li>
    );
  };
  return (
    <div className="rel-lado is-bom">
      <div className="rel-lado-topo"><div><h2>O que funcionou</h2><p>Os destaques abrem a parte boa do relatório. Dos exemplos marcados, o PDF mostra os mais claros.</p></div></div>
      <Itens titulo="Destaques" itens={rasc.texto("bons", r.textos.bons)} aoMudar={(v) => rasc.mudarLista("bons", v, r.textos.bons)} />
      {r.exemplos.length > 0 && <section className="rel-grupo"><header className="is-simples"><h3>Bons exemplos nas conversas</h3><span className="rel-conta">{contar(r.exemplos.length, "exemplo", "exemplos")}</span></header>
        <ul>{r.exemplos.map(cartao)}</ul></section>}
    </div>
  );
}

// ------------------------------------------------------------------ textos da capa e do plano
const MAX_ITENS = 4;

function Itens({ titulo, texto, itens, aoMudar }: { titulo: string; texto?: string; itens: Item[]; aoMudar: (v: Item[]) => void }) {
  const mudar = (i: number, campos: Partial<Item>) => aoMudar(itens.map((x, j) => (j === i ? { ...x, ...campos } : x)));
  return (
    <section className="rel-grupo">
      <header className="is-simples"><div><h3>{titulo}</h3>{texto && <p>{texto}</p>}</div>
        {itens.length < MAX_ITENS && <button type="button" className="btn sm" onClick={() => aoMudar([...itens, { titulo: "", texto: "" }])}><Plus />Incluir</button>}</header>
      {!itens.length && <p className="rel-vazio">Nada aqui: esta parte não sai no PDF.</p>}
      <ol className="rel-itens">{itens.map((x, i) => (
        <li key={i}><div><Editavel classe="is-titulo" valor={x.titulo ?? ""} max={120} rotulo={`Título ${i + 1} de ${titulo}`} vazio="Título (sem ele, o item não sai)" aoMudar={(v) => mudar(i, { titulo: v })} />
          <Editavel valor={x.texto ?? ""} max={400} rotulo={`Texto ${i + 1} de ${titulo}`} vazio="Texto" aoMudar={(v) => mudar(i, { texto: v })} /></div>
          <button type="button" className="btn sm ghost" aria-label={`Tirar o item ${i + 1} de ${titulo}`} onClick={() => aoMudar(itens.filter((_, j) => j !== i))}><Trash2 /></button></li>
      ))}</ol>
    </section>
  );
}

const CAPA: [keyof Textos["resumo"], string][] = [["funcionou", "O que funcionou"], ["travou", "O que travou"], ["proximo", "Próximo passo"]];

export function TextosDoRelatorio({ r, rasc }: { r: Revisao; rasc: Rascunho }) {
  const capa = rasc.texto("resumo", r.textos.resumo);
  return (
    <div className="rel-lado">
      <div className="rel-lado-topo"><div><h2>Textos da capa e do plano</h2><p>É o que o cliente lê primeiro. Clique no texto para mudar.</p></div></div>
      <section className="rel-grupo"><header className="is-simples"><h3>Resumo da capa</h3></header>
        <div className="rel-capa">{CAPA.map(([k, nome]) => <label key={k}><span>{nome}</span>
          <Editavel valor={capa[k]} max={300} rotulo={nome} vazio="Vazio volta para o texto original" aoMudar={(v) => rasc.mudarCapa(k, v, r.textos.resumo[k])} /></label>)}</div></section>
      <Itens titulo="Plano da semana para a equipe" itens={rasc.texto("plano_equipe", r.textos.plano_equipe)} aoMudar={(v) => rasc.mudarLista("plano_equipe", v, r.textos.plano_equipe)} />
      <Itens titulo="O que a LawChat vai ajustar na IA" texto="Só escreva o que vamos mesmo fazer: o cliente vai cobrar." itens={rasc.texto("plano_lawchat", r.textos.plano_lawchat)}
        aoMudar={(v) => rasc.mudarLista("plano_lawchat", v, r.textos.plano_lawchat)} />
    </div>
  );
}

// ------------------------------------------------------------------ só para a equipe LawChat
export function Conferir({ r, abrir }: { r: Revisao; abrir: Abrir }) {
  const recusas = [...(r.leitura.recusados ?? []), ...r.textos_recusados];
  return (
    <div className="rel-lado">
      <div className="rel-lado-topo"><div><h2>Para a LawChat conferir</h2><p>Nada desta parte vai no PDF.</p></div></div>
      {r.conferir.length > 0 && <section className="rel-grupo"><header className="is-simples"><div><h3>Parece contrato assinado, e o sistema não contou</h3>
        <p>A conversa indica que o lead já fechou. Se for isso mesmo, marque no Placar e gere o relatório de novo.</p></div></header>
        <ul>{r.conferir.map((x) => <li key={x.lead} className="rel-ponto"><div className="rel-ponto-corpo"><QuemE x={x} /><p>{x.resumo}</p></div>
          <div className="rel-ponto-acoes"><VerConversa abrir={abrir} conversa={{ lead: x.lead, titulo: "Parece contrato assinado", provas: [] }} />
            {x.link && <a className="btn sm ghost" href={x.link} target="_blank" rel="noreferrer"><ExternalLink />Abrir no atendimento</a>}</div></li>)}</ul></section>}
      {r.descartados.length > 0 && <section className="rel-grupo"><header className="is-simples"><div><h3>O horário apontou e a leitura descartou</h3>
        <p>A conversa mostrou que não era falha.</p></div></header>
        <ul>{r.descartados.map((x, i) => <li key={`${x.lead}${i}`} className="rel-ponto"><div className="rel-ponto-corpo"><QuemE x={x} quando={x.titulo} /><p>{x.por_que}</p></div>
          <VerConversa abrir={abrir} conversa={{ lead: x.lead, titulo: x.titulo, provas: [] }} /></li>)}</ul></section>}
      {recusas.length > 0 && <details className="rel-recusas"><summary>{contar(recusas.length, "item da leitura foi recusado", "itens da leitura foram recusados")} pela conferência automática</summary>
        <ul>{recusas.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
      {!r.conferir.length && !r.descartados.length && !recusas.length && <p className="rel-vazio">Nada para conferir.</p>}
    </div>
  );
}
