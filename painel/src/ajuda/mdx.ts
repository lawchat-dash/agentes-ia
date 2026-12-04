// Converte as páginas .mdx da pasta ajuda/ (formato Mintlify) em HTML, sem compilar MDX: os componentes do Mintlify
// (Steps, Note, Card...) viram HTML com classes "aj-*", e o resto é markdown comum (markdown-it).
import MarkdownIt from "markdown-it";

export interface Pagina { titulo: string; descricao: string; corpo: string }

export function lerFrontmatter(bruto: string): Pagina {
  const texto = bruto.replace(/\r\n/g, "\n");
  const m = texto.match(/^---\n([\s\S]*?)\n---\n?/);
  const campos: Record<string, string> = {};
  if (m) {
    for (const linha of m[1].split("\n")) {
      const i = linha.indexOf(":");
      if (i > 0) campos[linha.slice(0, i).trim()] = linha.slice(i + 1).trim().replace(/^["']|["']$/g, "");
    }
  }
  return { titulo: campos.title ?? "", descricao: campos.description ?? "", corpo: m ? texto.slice(m[0].length) : texto };
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function atributos(texto: string): Record<string, string> {
  const saida: Record<string, string> = {};
  const re = /([A-Za-z_][\w-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|\{([^}]*)\}))?/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(texto))) saida[m[1]] = m[2] ?? m[3] ?? (m[4] !== undefined ? m[4].replace(/^["']|["']$/g, "") : "true");
  return saida;
}

/** HTML de abertura e fechamento de cada componente do Mintlify. */
function abrir(nome: string, a: Record<string, string>, base: string): string {
  const t = a.title ? esc(a.title) : "";
  switch (nome) {
    case "Note": case "Tip": case "Warning": case "Info": case "Check":
      return `<div class="aj-aviso aj-${nome.toLowerCase()}">`;
    case "Steps": return `<ol class="aj-passos">`;
    case "Step": return `<li class="aj-passo"><div class="aj-passo-t">${t}</div>`;
    case "CardGroup": case "Columns": return `<div class="aj-cartoes" style="--cols:${Number(a.cols) || 2}">`;
    case "Card": {
      const href = a.href ? link(a.href, base) : "";
      return `${href ? `<a class="aj-cartao" href="${esc(href)}">` : `<div class="aj-cartao">`}${t ? `<div class="aj-cartao-t">${t}</div>` : ""}<div class="aj-cartao-c">`;
    }
    case "AccordionGroup": return `<div class="aj-sanfonas">`;
    case "Accordion": return `<details class="aj-sanfona"><summary>${t}</summary><div class="aj-sanfona-c">`;
    case "Tabs": return `<div class="aj-abas">`;
    case "Tab": return `<div class="aj-aba" data-titulo="${t}">`;
    case "CodeGroup": case "RequestExample": case "ResponseExample": return `<div class="aj-codigos">`;
    case "Frame": return `<div class="aj-moldura">`;
    case "Expandable": return `<details class="aj-sanfona aj-expande"><summary>${t || "Ver campos"}</summary><div class="aj-sanfona-c">`;
    case "Update": return `<section class="aj-novidade"><div class="aj-novidade-l">${esc(a.label ?? "")}</div><div class="aj-novidade-c">${a.description ? `<p class="aj-novidade-d">${esc(a.description)}</p>` : ""}`;
    case "ParamField": case "ResponseField": {
      const onde = a.query ? "query" : a.body ? "body" : a.path ? "path" : a.header ? "header" : "";
      const nomeCampo = a.query || a.body || a.path || a.header || a.name || "";
      return `<div class="aj-campo"><div class="aj-campo-t"><code>${esc(nomeCampo)}</code>${a.type ? `<span class="aj-campo-tipo">${esc(a.type)}</span>` : ""}${onde ? `<span class="aj-campo-onde">${onde}</span>` : ""}${a.required === "true" ? `<span class="aj-campo-obrig">obrigatório</span>` : ""}${a.default ? `<span class="aj-campo-onde">padrão: ${esc(a.default)}</span>` : ""}</div><div class="aj-campo-c">`;
    }
    default: return `<div class="aj-${nome.toLowerCase()}">`;
  }
}

function fechar(nome: string, a: Record<string, string>): string {
  switch (nome) {
    case "Steps": return "</ol>";
    case "Step": return "</li>";
    case "Card": return `</div>${a.href ? "</a>" : "</div>"}`;
    case "Accordion": case "Expandable": return "</div></details>";
    case "Update": return "</div></section>";
    case "ParamField": case "ResponseField": return "</div></div>";
    default: return "</div>";
  }
}

/** Link interno do Mintlify ("/agentes/instrucoes") → dentro da central ("/ajuda/agentes/instrucoes"). */
export function link(href: string, base: string): string {
  if (!href.startsWith("/") || href.startsWith("//")) return href;
  return href === "/" ? base : base + href;
}

const TAG = /^<(\/?)([A-Z][A-Za-z]*)((?:\s[^>]*?)?)(\/?)>$/;

/** Corpo MDX → HTML. */
export function mdxParaHtml(corpo: string, base: string): string {
  let texto = corpo.replace(/\{\/\*[\s\S]*?\*\/\}/g, "");
  // Componente numa linha só (<Check>texto</Check>) vira três linhas; tag de abertura em várias linhas vira uma.
  const linhas: string[] = [];
  const brutas = texto.split("\n");
  for (let i = 0; i < brutas.length; i++) {
    let l = brutas[i];
    const recuo = l.match(/^\s*/)![0];
    if (/^\s*<[A-Z]/.test(l) && !/>\s*$/.test(l) && !/<\/[A-Z]/.test(l)) {
      while (i + 1 < brutas.length && !/>\s*$/.test(l)) l += " " + brutas[++i].trim();
    }
    const umaLinha = l.trim().match(/^(<([A-Z][A-Za-z]*)(?:\s[^>]*)?>)(.+)(<\/\2>)$/);
    if (umaLinha) { linhas.push(recuo + umaLinha[1], recuo + "  " + umaLinha[3], recuo + umaLinha[4]); continue; }
    linhas.push(l);
  }
  // Em blocos: tag (vira HTML) ou trecho de markdown (sai do recuo do componente).
  const saida: string[] = [];
  const pilha: { nome: string; a: Record<string, string> }[] = [];
  let trecho: string[] = [];
  let naCerca = false;
  const despejar = () => {
    const cheias = trecho.filter((x) => x.trim());
    const menor = cheias.length ? Math.min(...cheias.map((x) => x.match(/^ */)![0].length)) : 0;
    saida.push("", ...trecho.map((x) => x.slice(Math.min(menor, x.match(/^ */)![0].length))), "");
    trecho = [];
  };
  for (const l of linhas) {
    if (/^\s*(```|~~~)/.test(l)) naCerca = !naCerca;
    const m = !naCerca ? l.trim().match(TAG) : null;
    if (!m) { trecho.push(l); continue; }
    despejar();
    const [, barra, nome, resto, auto] = m;
    if (barra) {
      const topo = pilha.pop();
      saida.push(fechar(nome, topo?.a ?? {}));
    } else {
      const a = atributos(resto);
      if (nome === "Icon" || nome === "br") continue;
      saida.push(abrir(nome, a, base));
      if (auto) saida.push(fechar(nome, a)); else pilha.push({ nome, a });
    }
  }
  despejar();
  texto = saida.join("\n").replace(/\n{3,}/g, "\n\n");
  return md(base).render(texto);
}

const cacheMd = new Map<string, MarkdownIt>();
function md(base: string): MarkdownIt {
  let m = cacheMd.get(base);
  if (m) return m;
  m = new MarkdownIt({ html: true, linkify: true, typographer: false });
  const padrao = m.renderer.rules.link_open ?? ((t, i, o, _e, s) => s.renderToken(t, i, o));
  m.renderer.rules.link_open = (tokens, idx, opts, env, self) => {
    const href = tokens[idx].attrGet("href");
    if (href) tokens[idx].attrSet("href", link(href, base));
    if (href && /^https?:/.test(href)) { tokens[idx].attrSet("target", "_blank"); tokens[idx].attrSet("rel", "noreferrer"); }
    return padrao(tokens, idx, opts, env, self);
  };
  const tabela = m.renderer.rules.table_open ?? ((t, i, o, _e, s) => s.renderToken(t, i, o));
  m.renderer.rules.table_open = (tokens, idx, opts, env, self) => `<div class="aj-tabela">${tabela(tokens, idx, opts, env, self)}`;
  m.renderer.rules.table_close = () => "</table></div>";
  cacheMd.set(base, m);
  return m;
}

export const slug = (s: string) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
  .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
