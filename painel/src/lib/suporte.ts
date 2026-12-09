// WhatsApp do suporte da LawChat (pedido do dono, 09/12): (31) 4003-5627. Um lugar só para trocar o número.
export const WHATSAPP_SUPORTE = "553140035627";
export const WHATSAPP_SUPORTE_BONITO = "(31) 4003-5627";

/** Link do WhatsApp do suporte com a mensagem já escrita. */
export function linkSuporte(texto = "Olá! Preciso de ajuda com a ativação do meu agente na LawChat."): string {
  return `https://wa.me/${WHATSAPP_SUPORTE}?text=${encodeURIComponent(texto)}`;
}
