# Arquitetura proposta • monólito local

**Etapa 5.** O contrato efetivamente implementado está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md), incluindo a caixa local, os nomes de eventos, as rotas disponíveis e a paginação por página. O restante deste documento preserva a proposta inicial. Em especial, os recursos sociais adicionais, o cursor opaco e os recibos gerais de idempotência HTTP não foram entregues nesta etapa.

Todas as escolhas são R. A2 cita Ajax e Canvas. O revival preserva Canvas e propõe WebSocket para a sessão de jogo. Nada instalado nesta etapa. **Estado final (Etapa 8):** implementação, decisões operacionais (`REVIVAL_TRUSTED_PROXY`, bloqueio de convidados), limites observados e riscos estão em [STATUS_FINAL.md](STATUS_FINAL.md).

## Componentes

|Escolha|Motivo e fronteira|
|---|---|
|Python 3.12+, aiohttp|Um processo e um laço assíncrono para HTTP, arquivos locais e WebSocket. Sem serviço intermediário|
|sqlite3 da biblioteca padrão, SQLite ≥ 3.37|Tabelas STRICT, transações e WAL em arquivo local. Conferir versão em cada plataforma antes de abrir|
|argon2-cffi|Argon2id para senhas de conta e sala, parâmetros incorporados ao hash, verificação fora do laço|
|Pillow|Decodificar e regravar uploads e gerar miniaturas locais, sem confiar no MIME enviado|
|HTML, CSS e módulos JavaScript nativos|Estrutura sem build, formulários, Fetch, Canvas 2D, Pointer Events e WebSocket nativos|
|unittest e cliente de teste do aiohttp|Testes do domínio e integração sem servidor externo. Verificação adicional em navegadores reais|

```mermaid
flowchart LR
    B[Navegador] -->|HTTP mesma origem| P[Portal e API]
    B <-->|WebSocket| W[Conexões]
    P --> A[Sessões e permissões]
    W --> A
    A --> S[Serviços do portal]
    A --> Q[Fila por sala]
    Q --> E[Motor e relógio]
    E --> W
    E --> D[Persistência]
    S --> D
    D --> DB[(SQLite local)]
```

## Limites dos módulos

- **web** entrega páginas, recursos próprios, navegação e componentes compartilhados. Cliente separa formulários, estado da sala, renderização Canvas e transporte. DOM recebe texto por APIs de texto. Nenhuma palavra secreta em HTML inicial.
- **identidade** controla conta, sessões, visitantes, tokens, autorização e revogação. **portal** trata perfis, amizades, recados, notícias, busca e classificação. **mídia** valida imagens e operações de desenho. **comunidade** controla publicação, casos, decisões e contato.
- **salas** controla reservas, capacidade, estado, bloqueios e configuração. **motor** recebe comandos validados, relógio e sorteio substituíveis em testes. Produz eventos públicos, privados e lote final. **tempo real** valida envelopes e entrega uma projeção por destinatário. Serviços HTTP passam pela mesma fila para ações que alteram partida.
- **dados** é o único acesso ao SQLite. Um escritor em thread dedicada com fila limitada de 256 trabalhos. Até duas threads de leitura, cada uma com conexão própria. Transações curtas sem espera por rede. Hash e mídia em executor limitado a dois trabalhos simultâneos. Só uma instância por arquivo, protegida por trava local do processo.

## Contrato HTTP v1

Páginas em [F01–F16](ESPECIFICACAO.md). Recursos abaixo sob /api/v1. GET consulta, POST cria ou dispara ação, PATCH edita com revisão esperada, DELETE revoga ou retira. Nomes entre chaves são parâmetros. Respostas JSON com dados e próximo cursor opaco, ou erro com código estável, campos e identificador de solicitação. Datas externas UTC ISO 8601. Criação 201, sucesso 200 ou 204, entrada inválida 400, sessão ausente 401, proibição 403, oculto 404, conflito 409, tamanho 413, limite 429 e indisponibilidade 503.

|Grupo|Operações previstas|
|---|---|
|Identidade|GET session inclui CSRF, POST guests, users, sessions, confirmations, confirmations/resend, resets, resets/confirm. DELETE session. PATCH me e POST me/avatar multipart|
|Social|GET users/{nick}, GET/POST friendships, PATCH/DELETE friendships/{id}, GET/POST users/{nick}/notes, DELETE notes/{id}|
|Salas|GET categories, GET/POST rooms, GET/PATCH/DELETE rooms/{id}, POST rooms/{id}/join com senha opcional, POST rooms/{id}/leave e rooms/{id}/kick. Resposta de entrada traz ID de assento e prazo, sem credencial na URL|
|Desenhos|GET/POST drawings, GET/PATCH drawings/{id}, GET media/{id} com autorização, GET/POST posts, GET/DELETE posts/{id}, GET/POST posts/{id}/comments, DELETE comments/{id}|
|Consulta|GET search por tipo e txt, GET ranking por período, tema e métrica, GET games/{id} com resumo do próprio participante. GET news e news/{id}, POST/PATCH/DELETE editorial por M|
|Atendimento|POST cases com tipo e alvo, GET cases e cases/{id} conforme autor ou M, POST cases/{id}/claim e cases/{id}/resolve. POST contact aceita V. Nenhum protocolo público revela e-mail|

Criar sala, publicar, enviar caso e admitir usam chave de idempotência do cliente por principal e operação, 24 h, com impressão do pedido. Mesmo identificador com conteúdo diferente gera conflito. No contato anônimo usar sessão prévia. Repetir recibo de admissão não recria reserva vencida. Cursor usa par ordenação e ID. Ordenação e filtros vêm de listas permitidas.

## WebSocket /ws/v1

Upgrade na mesma origem, cookie e Origin válidos, sem segredo na URL. Primeiro comando em até 5 s é sincronizar com CSRF, sala, assento e última versão conhecida. Revalidar participação e sessão. Cada comando traz versão de protocolo, ID único, tipo, sala, partida e rodada quando aplicáveis, sequência crescente por conexão e dados tipados. Identidade vem da conexão. Mensagens de entrada até 8 KiB, texto JSON, rejeitar binários e tipos desconhecidos.

|Cliente → servidor|Servidor → cliente|
|---|---|
|sincronizar, pronto, sair|snapshotInicio, snapshotParte, snapshotFim, presenca, fase, prazo|
|iniciarTraco, pontos, fimTraco, desfazer, limpar|operacao, quadro, recibo ou erro privado|
|responder, conversar|respostaPrivada, acerto, conversa, placar, revelacao, resultado|
|pedirEstado|estado atualizado, palavraPrivada apenas ao desenhista|

Eventos comuns recebem sequência pública contígua por sala. Recibos e segredos usam sequência privada separada. Snapshot fixa versão de corte. Descartar repetidos, ressincronizar em lacuna. Ping a cada 10 s, declarar queda após 20 s sem pong. Reconectar com espera de 0,5, 1, 2, 4 e depois 5 s até expirar reserva. Fila de saída acima de 1 MiB desconecta apenas consumidor lento. Regras de tempo em [motor](GAME_ENGINE.md).

## Segurança e operação local

- Inicialização futura confere versão, integridade de migrações, chaves estrangeiras e trava. Recupera jogos abertos e serve em 127.0.0.1 porta 8080 por padrão. Configuração local para endereço, porta, origem, caminho do banco, caixa de entrega e limites. Exposição externa exige TLS, WSS, cookies Secure e revisão operacional.
- Sessão opaca aleatória de 32 bytes, persistir somente digest. Cookie HttpOnly, SameSite=Lax, Path=/, Secure sob HTTPS. Renovar identidade e CSRF no login. Expirar após 24 h inativas ou 7 dias absolutos, G após 2 h inativas. Verificar revogação em ações e a cada minuto. Invalidar sockets na saída. CSRF e origem em escritas, inclusive login. Sem CORS aberto.
- Argon2id inicial 64 MiB, 3 iterações, paralelismo 1, salt aleatório por hash e atualização ao autenticar. Token aleatório de 32 bytes, uso único transacional, digest no banco, confirmação 24 h, recuperação 30 min. Entrega local em caixa de arquivos restrita ao operador fora da raiz pública, expurgada após consumo ou expiração. Não simular e-mail enviado. Adaptador SMTP opcional futuro. Primeiro moderador promovido pelo operador local, sem senha predefinida.
- Consultas parametrizadas. CSP somente origem própria, imagens locais e blob de prévia, sem scripts inline, sem frames. Bloquear interpretação de tipo e referências externas. Avatar até 2 MiB e 4 megapixels, recusar imagens corrompidas, remover metadados e reduzir a 256 px. Não aceitar SVG ou caminho do cliente. Demais pedidos até 64 KiB, desenho até 512 KiB. Validar esquema e propriedade em cada operação.
- Limites iniciais por sessão e proteção adicional por IP. 5 falhas de login por conta em 10 min, 30 por IP, 3 pedidos de recuperação por endereço/hora, 5 contatos por IP/hora, 10 tentativas de senha de sala/min, 5 conversas/10 s, 3 palpites/s, 40 mensagens de desenho/s e 10 demais comandos/s. Excesso retorna espera, reincidência encerra conexão. Não registrar segredos, texto de conversa ou e-mail em logs.
- Encerramento ordenado suspende novas entradas, avisa clientes, drena transações e marca partidas abertas interrompidas. Monitorar fila, atraso de relógio, erros de escrita e reconexões. Sob saturação recusar novas admissões antes de comprometer fechamentos. Sem dependência de CDN, serviços de nuvem ou múltiplos nós.
