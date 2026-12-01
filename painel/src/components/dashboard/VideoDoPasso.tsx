import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Maximize2, Play, Settings2, Trash2, Video, X } from "lucide-react";
import { api, enviar } from "@/api";
import "./VideoDoPasso.css";

/** Como o vídeo entra na tela: player embutido (YouTube, Vimeo, Loom, Google Drive), arquivo de vídeo ou só o link. */
type Fonte = { tipo: "iframe"; src: string; capa?: string } | { tipo: "arquivo"; src: string } | { tipo: "link"; src: string };

export function fonteDoVideo(bruto: string): Fonte {
  const url = bruto.trim();
  let u: URL;
  try { u = new URL(url); } catch { return { tipo: "link", src: url }; }
  const host = u.hostname.replace(/^www\.|^m\./, "");
  const partes = u.pathname.split("/").filter(Boolean);
  let yt: string | null = null;
  if (host === "youtu.be") yt = partes[0] ?? null;
  else if (host.endsWith("youtube.com") || host.endsWith("youtube-nocookie.com")) {
    yt = u.searchParams.get("v") ?? (["shorts", "embed", "live"].includes(partes[0]) ? partes[1] ?? null : null);
  }
  if (yt && /^[\w-]{6,}$/.test(yt)) {
    return { tipo: "iframe", src: `https://www.youtube-nocookie.com/embed/${yt}?rel=0&modestbranding=1&autoplay=1`,
             capa: `https://i.ytimg.com/vi/${yt}/hqdefault.jpg` };
  }
  if (host === "vimeo.com" && /^\d+$/.test(partes[0] ?? "")) {
    return { tipo: "iframe", src: `https://player.vimeo.com/video/${partes[0]}?autoplay=1` };
  }
  if (host === "player.vimeo.com") return { tipo: "iframe", src: url };
  if (host.endsWith("loom.com") && (partes[0] === "share" || partes[0] === "embed") && partes[1]) {
    return { tipo: "iframe", src: `https://www.loom.com/embed/${partes[1]}?autoplay=1` };
  }
  if (host === "drive.google.com" && partes[0] === "file" && partes[1] === "d" && partes[2]) {
    return { tipo: "iframe", src: `https://drive.google.com/file/d/${partes[2]}/preview` };
  }
  if (/\.(mp4|webm|mov|m4v)$/i.test(u.pathname)) return { tipo: "arquivo", src: url };
  return { tipo: "link", src: url };
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
type Tocavel = Exclude<Fonte, { tipo: "link" }>;

/** O vídeo tocando (no cartão ou ampliado). `inicio`: segundo em que começa (continua de onde parou ao ampliar). */
function Tocador({ fonte, titulo, inicio = 0, aoTempo }: {
  fonte: Tocavel; titulo: string; inicio?: number; aoTempo?: (s: number) => void;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  if (fonte.tipo === "arquivo") {
    return <video ref={ref} className="pp-video-midia" src={fonte.src} controls autoPlay playsInline controlsList="nodownload"
      onLoadedMetadata={() => { if (ref.current && inicio > 0) ref.current.currentTime = inicio; }}
      onTimeUpdate={() => aoTempo?.(ref.current?.currentTime ?? 0)} />;
  }
  return <iframe className="pp-video-midia" src={fonte.src} title={`Vídeo: ${titulo}`}
    allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen />;
}

/** Vídeo grande, por cima da tela (Esc ou clique fora fecha). */
function Ampliado({ fonte, titulo, inicio, aoFechar }: { fonte: Tocavel; titulo: string; inicio: number; aoFechar: () => void }) {
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); };
    window.addEventListener("keydown", tecla);
    const antes = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", tecla); document.body.style.overflow = antes; };
  }, [aoFechar]);
  return createPortal(
    <div className="pp-video-palco" role="dialog" aria-modal="true" aria-label={`Vídeo: ${titulo}`} onClick={aoFechar}>
      <div className="pp-video-palco-caixa" onClick={(e) => e.stopPropagation()}>
        <div className="pp-video-palco-topo">
          <b>{titulo}</b>
          <button type="button" onClick={aoFechar} aria-label="Fechar o vídeo"><X className="size-5" /></button>
        </div>
        <div className="pp-video-palco-tela"><Tocador fonte={fonte} titulo={titulo} inicio={inicio} /></div>
      </div>
    </div>, document.body);
}

/** Link do vídeo (só equipe LawChat): engrenagem no canto do vídeo, com o campo num balão. */
function MenuEquipe({ codigo, url, aoMudar }: { codigo: string; url: string | null; aoMudar: (url: string | null) => void }) {
  const [aberto, setAberto] = useState(false);
  const [texto, setTexto] = useState(url ?? "");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { setTexto(url ?? ""); setErro(null); setAberto(false); }, [codigo, url]);

  const salvar = async () => {
    setSalvando(true); setErro(null);
    try {
      const r = await enviar<{ url: string }>(`/admin/tutoriais-video/${codigo}`, { url: texto.trim() }, "PUT");
      aoMudar(r.url); setAberto(false);
    } catch (e) { setErro(e instanceof Error ? e.message : "Não deu para salvar o link."); }
    finally { setSalvando(false); }
  };
  const tirar = async () => {
    if (!window.confirm("Tirar o vídeo deste passo para todas as contas?")) return;
    setSalvando(true); setErro(null);
    try { await api(`/admin/tutoriais-video/${codigo}`, { metodo: "DELETE" }); aoMudar(null); setAberto(false); }
    catch (e) { setErro(e instanceof Error ? e.message : "Não deu para tirar o vídeo."); }
    finally { setSalvando(false); }
  };

  return (
    <div className="pp-video-equipe" onClick={(e) => e.stopPropagation()}>
      <button type="button" className="pp-video-icone" onClick={() => setAberto((v) => !v)} aria-expanded={aberto}
        title="Vídeo deste passo (só a equipe LawChat vê)" aria-label="Editar o vídeo deste passo">
        <Settings2 className="size-4" />
      </button>
      {aberto && (
        <form className="pp-video-balao" onSubmit={(e) => { e.preventDefault(); void salvar(); }}>
          <b>Vídeo deste passo</b>
          <small>Só a equipe LawChat vê isto. Vale para todas as contas.</small>
          <input type="url" required autoFocus placeholder="Link do YouTube, Vimeo, Loom, Drive ou .mp4"
            value={texto} onChange={(e) => setTexto(e.target.value)} disabled={salvando} aria-label="Link do vídeo" />
          {erro && <p className="pp-video-erro" role="alert">{erro}</p>}
          <div className="pp-video-balao-botoes">
            {url && <button type="button" className="pp-video-tirar" onClick={tirar} disabled={salvando}><Trash2 className="size-3.5" /> Tirar</button>}
            <span className="flex-1" />
            <button type="button" className="btn" onClick={() => setAberto(false)} disabled={salvando}>Cancelar</button>
            <button type="submit" className="btn pri" disabled={salvando || !texto.trim() || texto.trim() === url}>{salvando ? "Salvando…" : "Salvar"}</button>
          </div>
        </form>
      )}
    </div>
  );
}

/** Vídeo tutorial do passo, ao lado do texto: capa com um quadro do vídeo e a duração, play no cartão e "Ampliar"
 * para ver grande. Sem vídeo, o cliente vê o aviso "em breve". A equipe LawChat troca o link pela engrenagem do canto. */
export function VideoDoPasso({ codigo, titulo, url, lawchat, aoMudar, grande = false }: {
  codigo: string; titulo: string; url: string | null; lawchat: boolean; aoMudar: (url: string | null) => void;
  /** Vídeo em destaque, em cima do passo: play e título maiores. */
  grande?: boolean;
}) {
  const [tocando, setTocando] = useState(false);
  const [ampliado, setAmpliado] = useState(false);
  const [duracao, setDuracao] = useState<number | null>(null);
  const tempo = useRef(0);
  useEffect(() => { setTocando(false); setAmpliado(false); setDuracao(null); tempo.current = 0; }, [codigo, url]);

  const fonte = url ? fonteDoVideo(url) : null;
  const tocavel: Tocavel | null = fonte && fonte.tipo !== "link" ? fonte : null;

  let tela: JSX.Element;
  if (!fonte) {
    tela = (
      <div className="pp-video-vazio">
        <span className="pp-video-play" aria-hidden><Video className="size-6" /></span>
        <b>Vídeo tutorial</b>
        <small>{lawchat ? "Nenhum vídeo neste passo ainda. Use a engrenagem para colar o link." : "O vídeo deste passo chega em breve."}</small>
      </div>
    );
  } else if (!tocavel) {
    tela = (
      <a className="pp-video-vazio" href={fonte.src} target="_blank" rel="noreferrer">
        <span className="pp-video-play" aria-hidden><Play className="size-6" /></span>
        <b>Assistir o vídeo</b>
        <small>Abre em outra aba</small>
      </a>
    );
  } else if (tocando) {
    tela = <Tocador fonte={tocavel} titulo={titulo} aoTempo={(s) => { tempo.current = s; }} />;
  } else {
    tela = (
      <button type="button" className="pp-video-capa" onClick={() => setTocando(true)} aria-label={`Assistir o vídeo: ${titulo}`}>
        {tocavel.tipo === "arquivo"
          ? <video className="pp-video-quadro-capa" src={`${tocavel.src}#t=1.5`} preload="metadata" muted playsInline tabIndex={-1}
              aria-hidden onLoadedMetadata={(e) => setDuracao(e.currentTarget.duration || null)} />
          : tocavel.capa ? <img className="pp-video-quadro-capa" src={tocavel.capa} alt="" aria-hidden /> : null}
        <span className="pp-video-sombra" aria-hidden />
        <span className="pp-video-play grande" aria-hidden><Play className="size-7" fill="currentColor" /></span>
        <span className="pp-video-rodape">
          <span className="pp-video-selo"><Play className="size-3" fill="currentColor" /> Tutorial{duracao ? ` · ${fmt(duracao)}` : ""}</span>
          <span className="pp-video-legenda">{titulo}</span>
        </span>
      </button>
    );
  }

  return (
    <div className={`pp-video${grande ? " grande" : ""}`}>
      <div className={`pp-video-tela${tocando ? " tocando" : ""}`}>
        {tela}
        {tocavel && (
          <button type="button" className="pp-video-icone pp-video-ampliar" onClick={() => { setTocando(false); setAmpliado(true); }}
            title="Ver em tamanho grande" aria-label="Ver o vídeo em tamanho grande">
            <Maximize2 className="size-4" />
          </button>
        )}
        {lawchat && <MenuEquipe codigo={codigo} url={url} aoMudar={aoMudar} />}
      </div>
      {ampliado && tocavel && <Ampliado fonte={tocavel} titulo={titulo} inicio={tempo.current} aoFechar={() => setAmpliado(false)} />}
    </div>
  );
}
