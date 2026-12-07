# Plano: gravar o roteiro pelo celular (link seguro, sem login)

Pedido do dono (07/12). Hoje o gravador do painel (`painel/src/components/roteiro/GravadorParte.tsx`) já grava áudio e vídeo pelo navegador, mostra o nível do microfone ao vivo e confere a qualidade (curta, baixa, silenciosa, boa). Ele manda para `POST /roteiro-gravacao/partes/{id_parte}` (`app/gestao/rotas_roteiro_gravacao.py`), que converte o arquivo, guarda na Biblioteca e liga a gravação ao escritório. A ideia é deixar a pessoa fazer isso no celular, que grava melhor, sem precisar entrar no painel pelo celular.

Nada disto está implementado. O desenho está no guia: Passo 2, Áudios, "Gravar com a voz da equipe", botão **Gravar pelo celular**.

## Como funciona para o cliente

1. No computador, clica em **Gravar pelo celular**. Abre uma janela com um QR code, o link curto, e os botões "Copiar" e "Mandar no meu WhatsApp".
2. Aponta a câmera do celular e o link abre direto no roteiro daquele produto, já na conta do escritório. Não pede login nem senha.
3. Grava as partes no celular (mesmo gravador do painel, em tela de celular).
4. No computador, a janela mostra "Celular conectado" e cada parte gravada aparece sozinha na lista.

## Segurança do link

- **Token aleatório de 32 bytes** (`secrets.token_urlsafe`). No banco fica só o **hash** (sha256), nunca o token. O link é `painel.lawchat.com.br/g/{token}`.
- Tabela nova `agentesia_links_gravacao`: `id`, `id_escritorio`, `id_produto_biblioteca`, `hash_token`, `criado_por`, `criado_em`, `expira_em` (24 h), `revogado_em`, `ultimo_uso_em`, `usos`.
- O link **só serve para gravar aquele roteiro**: listar as partes e enviar gravação. Não abre nada mais da conta (leads, CRM, configurações).
- Vence em 24 h. A pessoa pode **cancelar** na janela. Gerar outro link cancela o anterior do mesmo produto.
- Limites: tamanho do arquivo igual ao do painel (vídeo até 3 min/16 MB), e um limite de envios por minuto no link.
- O plano do escritório continua valendo (`_exigir_liberado`): se o plano não grava roteiro, o link não abre.

## Rotas novas

- `POST /roteiro-gravacao/{id_produto}/link-celular` (logado): cria o link e devolve a URL. Cancela o anterior.
- `DELETE /roteiro-gravacao/{id_produto}/link-celular` (logado): cancela.
- `GET /publico/gravar/{token}` (sem login): devolve o escritório (nome), o produto e as partes do roteiro com o que já foi gravado.
- `POST /publico/gravar/{token}/partes/{id_parte}` (sem login): recebe a gravação. Por dentro chama **a mesma lógica** de `gravar_parte`, com um contexto montado a partir do token (escritório, e `criado_por` como usuário).
- O computador descobre o que chegou consultando `GET /roteiro-gravacao/{id_produto}` a cada poucos segundos enquanto a janela está aberta. Não precisa de websocket.

## Tela do celular

Rota pública no painel (`/g/:token`), sem o menu do painel. Mostra o nome do escritório e do produto, quantas partes faltam, a lista e o gravador (o mesmo `GravadorParte`, adaptado à tela pequena: botão grande, texto para ler logo abaixo, câmera frontal para vídeo).

## Melhorias no gravador (vale para o painel e o celular)

- Contagem 3, 2, 1 antes de começar a gravar.
- Texto para ler acompanhando a gravação, no vídeo como "teleprompter" em cima da câmera.
- Cortar o silêncio do começo e do fim antes de salvar.
- Depois de salvar, já abrir a próxima parte que falta.

## Ordem sugerida

1. Tabela e rotas do link, com testes (token, vencimento, cancelamento, escopo só do roteiro).
2. Tela pública do celular reaproveitando o `GravadorParte`.
3. Janela com QR no painel e a lista que atualiza sozinha.
4. As melhorias do gravador.
