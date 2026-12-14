"""Analista da conversa: a equipe pergunta sobre um lead e uma IA responde só com o que está guardado no LawChat.

Substitui o fluxo "sqlchatmemorianovo" do n8n (40 nós: GET na Helena página por página, transcrição na hora, Redis).
Aqui tudo já está no banco: mensagens com áudio transcrito e imagem lida (agentesia_mensagens), a ficha do começo da
conversa (agentesia_lead_resumo), os fatos que o motor tirou (agentesia_lead_fatos) e a etapa do lead.

Roda como app próprio no Easypanel (app/entrada_analista.py, Dockerfile.analista): se cair, o atendimento não cai.
Cada pergunta é cobrada do saldo do escritório com o papel 'analista_conversa' ("Analista da conversa" no consumo).
"""
