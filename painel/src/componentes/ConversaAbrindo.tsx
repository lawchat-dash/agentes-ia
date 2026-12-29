// Carregamento pequeno enquanto a conversa abre na tela da plataforma. Já foi uma cópia das últimas mensagens (28/12), mas
// parecia o chat de verdade travado: o dono trocou por este em 29/12. `soChat`: a lista de conversas continua à vista.
import "../telas/supervisao.css";

export function ConversaAbrindo({ nome, soChat = false }: { nome: string; soChat?: boolean }) {
  return (
    <div className={`sup-abrindo${soChat ? " so-chat" : ""}`} role="status">
      <div>
        <span className="sup-abrindo-letra" aria-hidden>{nome.trim().charAt(0).toUpperCase()}<i /></span>
        <b>{nome}</b>
        <small>Acessando o chat…</small>
      </div>
    </div>
  );
}
