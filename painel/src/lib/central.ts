/** 15/12 (Renata): a plataforma recusa o login integrado em contas de cliente (EXTERNAL_LOGIN_SETUP). Em vez de deixar a
 *  pessoa travada, abre a tela de login da Central de Atendimento para ela entrar com o próprio usuário. */
export const URL_CENTRAL = "https://advmidia.wts.chat";
export const semLoginIntegrado = (erro?: string | null) => !!erro && /login integrado/i.test(erro);
export const entrarNaCentral = () => { window.open(URL_CENTRAL, "_blank", "noopener"); };
