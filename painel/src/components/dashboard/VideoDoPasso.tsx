import { useEffect, useState } from "react";
import { Link2, Play, Trash2, Video } from "lucide-react";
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

/** Vídeo tutorial do passo, ao lado do texto. Sem vídeo, o cliente vê o aviso "em breve"; a equipe LawChat
 * (super admin) cola, troca ou tira o link ali mesmo, e o vídeo passa a aparecer para todas as contas. */
export function VideoDoPasso({ codigo, titulo, url, lawchat, aoMudar }: {
  codigo: string; titulo: string; url: string | null; lawchat: boolean; aoMudar: (url: string | null) => void;
}) {
  const [tocando, setTocando] = useState(false);
  const [editando, setEditando] = useState(false);
  const [texto, setTexto] = useState(url ?? "");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  useEffect(() => { setTocando(false); setEditando(false); setTexto(url ?? ""); setErro(null); }, [codigo, url]);

  const salvar = async () => {
    setSalvando(true); setErro(null);
    try {
      const r = await enviar<{ url: string }>(`/admin/tutoriais-video/${codigo}`, { url: texto.trim() }, "PUT");
      aoMudar(r.url); setEditando(false);
    } catch (e) { setErro(e instanceof Error ? e.message : "Não deu para salvar o link."); }
    finally { setSalvando(false); }
  };
  const tirar = async () => {
    if (!window.confirm("Tirar o vídeo deste passo para todas as contas?")) return;
    setSalvando(true); setErro(null);
    try { await api(`/admin/tutoriais-video/${codigo}`, { metodo: "DELETE" }); aoMudar(null); }
    catch (e) { setErro(e instanceof Error ? e.message : "Não deu para tirar o vídeo."); }
    finally { setSalvando(false); }
  };

  const fonte = url ? fonteDoVideo(url) : null;

  let tela: JSX.Element;
  if (!fonte) {
    tela = (
      <div className="pp-video-tela pp-video-vazio">
        <span className="pp-video-play" aria-hidden><Video className="size-6" /></span>
        <b>Vídeo tutorial</b>
        <small>{lawchat ? "Nenhum vídeo neste passo ainda. Cole o link abaixo." : "O vídeo deste passo chega em breve."}</small>
      </div>
    );
  } else if (fonte.tipo === "link") {
    tela = (
      <a className="pp-video-tela pp-video-vazio" href={fonte.src} target="_blank" rel="noreferrer">
        <span className="pp-video-play" aria-hidden><Play className="size-6" /></span>
        <b>Assistir o vídeo</b>
        <small>Abre em outra aba</small>
      </a>
    );
  } else if (!tocando) {
    tela = (
      <button type="button" className="pp-video-tela pp-video-capa" onClick={() => setTocando(true)}
        aria-label={`Assistir o vídeo: ${titulo}`}
        style={fonte.tipo === "iframe" && fonte.capa ? { backgroundImage: `url(${fonte.capa})` } : undefined}>
        <span className="pp-video-play grande" aria-hidden><Play className="size-7" /></span>
        <span className="pp-video-legenda">Assistir: {titulo}</span>
      </button>
    );
  } else if (fonte.tipo === "arquivo") {
    tela = <video className="pp-video-tela" src={fonte.src} controls autoPlay playsInline />;
  } else {
    tela = (
      <iframe className="pp-video-tela" src={fonte.src} title={`Vídeo: ${titulo}`} loading="lazy"
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen />
    );
  }

  return (
    <div className="pp-video">
      {tela}
      {lawchat && (editando || !url ? (
        <form className="pp-video-admin" onSubmit={(e) => { e.preventDefault(); void salvar(); }}>
          <label className="sr-only" htmlFor={`pp-video-${codigo}`}>Link do vídeo</label>
          <input id={`pp-video-${codigo}`} type="url" required placeholder="Link do YouTube, Vimeo, Loom, Drive ou .mp4"
            value={texto} onChange={(e) => setTexto(e.target.value)} disabled={salvando} />
          <button type="submit" className="btn pri" disabled={salvando || !texto.trim()}>{salvando ? "Salvando…" : "Salvar"}</button>
          {url && <button type="button" className="btn" onClick={() => { setEditando(false); setTexto(url); }}>Cancelar</button>}
        </form>
      ) : (
        <div className="pp-video-admin">
          <span className="pp-video-so-equipe">Só a equipe LawChat vê isto · vale para todas as contas</span>
          <button type="button" className="pp-link" onClick={() => setEditando(true)} disabled={salvando}><Link2 className="size-3.5" /> Trocar vídeo</button>
          <button type="button" className="pp-link" onClick={tirar} disabled={salvando}><Trash2 className="size-3.5" /> Tirar</button>
        </div>
      ))}
      {erro && <p className="pp-video-erro" role="alert">{erro}</p>}
    </div>
  );
}
