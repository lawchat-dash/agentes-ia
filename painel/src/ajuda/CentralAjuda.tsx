// Central de ajuda pública em /ajuda (e /doc/ajuda): lê as páginas .mdx de ajuda/ (as mesmas do site Mintlify) e a
// navegação de ajuda/docs.json. Sem login. Carregada à parte (não pesa o painel).
import { useEffect, useMemo, useRef, useState } from "react";
import { BrowserRouter, Link, useLocation, useNavigate } from "react-router-dom";
import { ChevronRight, Menu, Search, X } from "lucide-react";
import navegacao from "../../../ajuda/docs.json";
import logo from "../assets/lawchat-escrita.svg";
import { lerFrontmatter, mdxParaHtml, slug, type Pagina } from "./mdx";
import "./ajuda.css";

const BRUTAS = import.meta.glob("../../../ajuda/**/*.mdx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const PAGINAS: Record<string, Pagina> = Object.fromEntries(
  Object.entries(BRUTAS).map(([caminho, bruto]) => [caminho.replace(/^.*\/ajuda\//, "").replace(/\.mdx$/, ""), lerFrontmatter(bruto)]));

type Item = string | { group: string; pages: Item[] };
interface Grupo { group: string; pages: Item[] }
interface Aba { tab: string; groups: Grupo[] }
const ABAS: Aba[] = (navegacao as unknown as { navigation: { tabs: Aba[] } }).navigation.tabs;

function paginasDe(itens: Item[]): string[] {
  return itens.flatMap((i) => (typeof i === "string" ? [i] : paginasDe(i.pages)));
}
const ORDEM: { pagina: string; aba: number }[] = ABAS.flatMap((a, ia) => a.groups.flatMap((g) => paginasDe(g.pages).map((p) => ({ pagina: p, aba: ia }))));

export const baseDaAjuda = () => (window.location.pathname.startsWith("/doc/ajuda") ? "/doc/ajuda" : "/ajuda");

function ItensDoMenu({ itens, base, atual, aoIr }: { itens: Item[]; base: string; atual: string; aoIr: () => void }) {
  return (
    <ul>
      {itens.map((i) => typeof i === "string" ? (
        <li key={i}>
          <Link to={i === "index" ? base : `${base}/${i}`} className={i === atual ? "ativo" : ""} onClick={aoIr}>
            {PAGINAS[i]?.titulo || i}
          </Link>
        </li>
      ) : (
        <li key={i.group} className="aj-sub">
          <span>{i.group}</span>
          <ItensDoMenu itens={i.pages} base={base} atual={atual} aoIr={aoIr} />
        </li>
      ))}
    </ul>
  );
}

function Busca({ base }: { base: string }) {
  const [texto, setTexto] = useState("");
  const [aberta, setAberta] = useState(false);
  const navegar = useNavigate();
  const achados = useMemo(() => {
    const q = slug(texto).replace(/-/g, " ").trim();
    if (q.length < 2) return [];
    const termos = q.split(" ");
    return ORDEM.map(({ pagina }) => {
      const p = PAGINAS[pagina];
      if (!p) return null;
      const t = slug(p.titulo).replace(/-/g, " "), d = slug(p.descricao).replace(/-/g, " "), c = slug(p.corpo).replace(/-/g, " ");
      if (!termos.every((x) => t.includes(x) || d.includes(x) || c.includes(x))) return null;
      const nota = termos.reduce((s, x) => s + (t.includes(x) ? 5 : 0) + (d.includes(x) ? 2 : 0), 0);
      return { pagina, p, nota };
    }).filter(Boolean).sort((a, b) => b!.nota - a!.nota).slice(0, 8) as { pagina: string; p: Pagina }[];
  }, [texto]);
  const ir = (pagina: string) => { setTexto(""); setAberta(false); navegar(pagina === "index" ? base : `${base}/${pagina}`); };
  return (
    <div className="aj-busca">
      <Search size={15} />
      <input value={texto} placeholder="Buscar na central de ajuda…" onChange={(e) => { setTexto(e.target.value); setAberta(true); }}
        onFocus={() => setAberta(true)} onBlur={() => setTimeout(() => setAberta(false), 150)}
        onKeyDown={(e) => { if (e.key === "Enter" && achados[0]) ir(achados[0].pagina); if (e.key === "Escape") setAberta(false); }}
        aria-label="Buscar na central de ajuda" />
      {aberta && texto.length >= 2 && (
        <div className="aj-busca-lista">
          {achados.length === 0 ? <p>Nada encontrado para "{texto}".</p> : achados.map((a) => (
            <button type="button" key={a.pagina} onMouseDown={(e) => e.preventDefault()} onClick={() => ir(a.pagina)}>
              <b>{a.p.titulo}</b><small>{a.p.descricao}</small>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Conteudo() {
  const base = baseDaAjuda();
  const local = useLocation();
  const navegar = useNavigate();
  const pagina = decodeURIComponent(local.pathname.slice(base.length).replace(/^\/+|\/+$/g, "")) || "index";
  const dados = PAGINAS[pagina];
  const posicao = ORDEM.findIndex((o) => o.pagina === pagina);
  const aba = posicao >= 0 ? ORDEM[posicao].aba : 0;
  const [menu, setMenu] = useState(false);
  const corpo = useRef<HTMLDivElement>(null);
  const html = useMemo(() => (dados ? mdxParaHtml(dados.corpo, base) : ""), [dados, base]);
  const [indice, setIndice] = useState<{ id: string; texto: string }[]>([]);

  useEffect(() => {
    document.title = `${dados?.titulo ?? "Página não encontrada"} · Central de ajuda LawChat`;
    const raiz = corpo.current;
    if (!raiz) return;
    // Títulos com âncora e o índice "Nesta página".
    const usados = new Set<string>();
    const lista: { id: string; texto: string }[] = [];
    raiz.querySelectorAll("h2, h3").forEach((h) => {
      let id = slug(h.textContent || "") || "secao";
      while (usados.has(id)) id += "-2";
      usados.add(id);
      h.id = id;
      if (h.tagName === "H2") lista.push({ id, texto: h.textContent || "" });
    });
    setIndice(lista);
    // Abas (<Tabs>): botões no topo, uma aba visível por vez.
    raiz.querySelectorAll<HTMLDivElement>(".aj-abas").forEach((grupo) => {
      if (grupo.dataset.pronto) return;
      grupo.dataset.pronto = "1";
      const abas = Array.from(grupo.children).filter((c) => c.classList.contains("aj-aba")) as HTMLDivElement[];
      const barra = document.createElement("div");
      barra.className = "aj-abas-barra";
      abas.forEach((a, i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = a.dataset.titulo || `Aba ${i + 1}`;
        b.onclick = () => { abas.forEach((x, j) => { x.hidden = j !== i; }); barra.querySelectorAll("button").forEach((y, j) => y.classList.toggle("ativo", j === i)); };
        barra.appendChild(b);
        a.hidden = i !== 0;
      });
      barra.querySelector("button")?.classList.add("ativo");
      grupo.prepend(barra);
    });
    if (local.hash) document.getElementById(decodeURIComponent(local.hash.slice(1)))?.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [html, dados, local.hash]);

  // Links internos do conteúdo navegam sem recarregar.
  const aoClicar = (e: React.MouseEvent) => {
    const a = (e.target as HTMLElement).closest("a");
    const href = a?.getAttribute("href");
    if (!a || !href || a.target === "_blank" || e.ctrlKey || e.metaKey || !href.startsWith(base)) return;
    e.preventDefault();
    navegar(href);
  };

  const anterior = posicao > 0 ? ORDEM[posicao - 1].pagina : null;
  const proxima = posicao >= 0 && posicao < ORDEM.length - 1 ? ORDEM[posicao + 1].pagina : null;
  const hrefDe = (p: string) => (p === "index" ? base : `${base}/${p}`);

  return (
    <div className="aj">
      <header className="aj-topo">
        <div className="aj-topo-linha">
          <button type="button" className="aj-menu-btn" onClick={() => setMenu((v) => !v)} aria-label="Abrir o menu">{menu ? <X size={18} /> : <Menu size={18} />}</button>
          <Link to={base} className="aj-marca"><img src={logo} alt="LawChat" /><span>Central de ajuda</span></Link>
          <Busca base={base} />
          <a className="aj-painel" href="/">Abrir o painel</a>
        </div>
        <nav className="aj-abas-topo">
          {ABAS.map((a, i) => (
            <Link key={a.tab} to={hrefDe(paginasDe(a.groups[0].pages)[0])} className={i === aba ? "ativo" : ""}>{a.tab}</Link>
          ))}
        </nav>
      </header>
      <div className="aj-corpo">
        <aside className={`aj-lateral${menu ? " aberta" : ""}`}>
          {ABAS[aba].groups.map((g) => (
            <div key={g.group} className="aj-grupo">
              <span className="aj-grupo-t">{g.group}</span>
              <ItensDoMenu itens={g.pages} base={base} atual={pagina} aoIr={() => setMenu(false)} />
            </div>
          ))}
        </aside>
        <main className="aj-principal">
          {dados ? (
            <article>
              <div className="aj-trilha">{ABAS[aba].tab}<ChevronRight size={13} />{ABAS[aba].groups.find((g) => paginasDe(g.pages).includes(pagina))?.group}</div>
              <h1>{dados.titulo}</h1>
              {dados.descricao && <p className="aj-descricao">{dados.descricao}</p>}
              <div ref={corpo} className="aj-texto" onClick={aoClicar} dangerouslySetInnerHTML={{ __html: html }} />
              <div className="aj-navega">
                {anterior ? <Link to={hrefDe(anterior)}><small>Anterior</small>{PAGINAS[anterior]?.titulo}</Link> : <span />}
                {proxima ? <Link to={hrefDe(proxima)} className="prox"><small>Próxima</small>{PAGINAS[proxima]?.titulo}</Link> : <span />}
              </div>
            </article>
          ) : (
            <article>
              <h1>Página não encontrada</h1>
              <p className="aj-descricao">Esta página da central de ajuda não existe. <Link to={base}>Voltar ao início</Link>.</p>
            </article>
          )}
        </main>
        {indice.length > 1 && (
          <aside className="aj-indice">
            <span>Nesta página</span>
            {indice.map((i) => <a key={i.id} href={`#${i.id}`} onClick={(e) => { e.preventDefault(); document.getElementById(i.id)?.scrollIntoView({ behavior: "smooth" }); history.replaceState(null, "", `#${i.id}`); }}>{i.texto}</a>)}
          </aside>
        )}
      </div>
    </div>
  );
}

export default function CentralAjuda() {
  return <BrowserRouter><Conteudo /></BrowserRouter>;
}
