# TramitaSign: o segundo assinador de contratos (22/12/2026)

O escritório usa a ZapSign **ou** o TramitaSign (Tramitação Inteligente), nunca os dois. Vale para todos os agentes e produtos.

**O que o escritório faz:** prepara os modelos no TramitaSign, cria a chave e cola na tela (passo 4 da ativação ou Integrações).
Plano Essencial ou acima. Permissões da chave: Clientes, Documentos e modelos, Assinaturas e Webhooks (leitura e edição); Usuários e permissões (leitura).

**O que o motor faz por API:** acha ou cria o cliente e atualiza o cadastro, gera um documento por modelo, monta o envelope, envia,
espera o link (fila, 10 s entre tentativas), manda ao lead, recebe a assinatura pelo webhook, confere no TramitaSign e baixa o PDF.
O webhook é cadastrado sozinho ao salvar o contrato: `POST /webhook/tramitasign/{escritorio}?segredo=`. Se ele falhar, a conferência periódica cobre.

**Onde fica:** `app/canal/tramitasign.py` (API), `app/contrato/assinador.py` (qual está em uso), `app/gestao/rotas_tramitasign.py` (tela),
`painel/src/components/agent/TramitaSign.tsx` (passo a passo). Lembretes e mensagens do contrato continuam na linha `zapsign` e valem para os dois.

**Publicar:** aplicar `db/migracoes/036_agentesia_tramitasign.sql` antes do código. Para desfazer: `desfazer_036.sql`.

**Testar sem a API real:** `python db/testes/tramitasign_falso.py 8099` e `AGENTESIA_TRAMITASIGN_URL_TESTE=http://127.0.0.1:8099` (a chave começa com `chave-`).
Animações do passo a passo: `design-novo/jornada/gifs/etapa-08-0-*` e `etapa-08-7-*`.
