"""Resumo de conversas: a equipe pede pelo botão do CRM da Helena o resumo de um lead da IA, e ele entra como nota no
atendimento.

Substitui o app "resumo-conversa" (Vite + Supabase + webhook n8n "historicomensagemlawchat"). Aqui a conversa já está
no banco (a mesma leitura do analista), o custo sai do saldo do escritório (papel 'resumo_atendimento', "Resumo de
conversas" no consumo) e o recurso é nativo do plano Ouro em diante: sem chave OpenAI do cliente, sem teste, sem
créditos diários e sem painel de administração.

Roda como app próprio no Easypanel (app/entrada_resumo.py, Dockerfile.resumo): se cair, o atendimento não cai.
"""
