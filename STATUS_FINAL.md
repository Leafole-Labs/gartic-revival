# Estado final do projeto — Re:Art 0.8.1

**Data:** 31/12/2026
**Situação:** Etapas 1 a 8, ciclo 0.7 (social/privacidade/legal/administração), ciclo 0.8 (editor 2.0, replays, espectador, gamificação, reconexão, cache e backup/restauração) e ciclo 0.8.1 (contexto completo e evidências imutáveis de denúncias) concluídos e validados localmente. Sem deploy, publicação ou divulgação pública; banco principal não foi alterado por este ciclo.

Este documento é a referência consolidada do estado entregue. Os registros históricos de cada etapa permanecem em [AUDITORIA.md](AUDITORIA.md), [ESPECIFICACAO.md](ESPECIFICACAO.md), [ARQUITETURA.md](ARQUITETURA.md), [DATABASE.md](DATABASE.md), [GAME_ENGINE.md](GAME_ENGINE.md), [UI_SPEC.md](UI_SPEC.md), [INTEGRACAO.md](INTEGRACAO.md) e [validacao/TESTES_COMPLETOS.md](validacao/TESTES_COMPLETOS.md). O contrato operacional vigente está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md).

## 1. O que está implementado

Monólito Python 3.12+ com aiohttp, SQLite obrigatório (WAL, `synchronous FULL`, chaves estrangeiras, escritor serial), Argon2id e Pillow. Sem serviço externo obrigatório, CDN, rastreador ou banco remoto; SMTP é opcional para recuperação de senha.

|Área|Implementado|
|---|---|
|Conta e sessão|Cadastro com ativação imediata (sem verificação de e-mail), recuperação de senha por link na caixa local ou por SMTP quando `GARTIC_EMAIL=YES`, login, logout, perfil editável, avatar PNG até 256 px, sessões com digest, expiração absoluta/inatividade, revogação, CSRF/Origin e cookies `Secure` em produção; contas legadas `pending` são ativadas automaticamente no primeiro login|
|Salas|26 salas padrão com catálogo de 26 temas/809 termos (808 ativos; Minecraft ajustado pela migração 003), salas criadas, públicas/privadas com senha Argon2id, lotação atômica 2–12, edição de sala vazia, arquivamento, link, bloqueio de kick por 10 min, reserva de 10 s e tolerância de queda de 30 s|
|Partida|Motor autoritativo no servidor: espera, contagem, desenho, intervalo, resultado e gravação pendente; sorteio sem repetição, 5 ciclos ou meta, pontuação 10–20/5, chat e palpites normalizados, ferramentas básicas/completas, resposta privada, segredo só ao desenhista/revelação, reconexão com snapshot, até 12 participantes, espectadores|
|Desenho|Canvas 640×480 com Pointer Events, 20 cores, 5 espessuras, lápis, borracha, **balde de tinta (flood fill)**, desfazer/refazer/limpar quando completo, prática livre sem conta, exportação PNG na prática, exportação **PNG/JPEG** em Meus Desenhos, salvamento privado, reabertura de cópia, publicação e, ao final da partida, **Revisar Desenhos** (somente os desenhos do próprio jogador) com **Salvar em Meus Desenhos** apenas para conta autenticada (convidado só revisa)|
|Comunidade|Perfis públicos/privados, ranking por pontos/vitórias em UTC (dia/semana/mês/ano/geral), tema vs. agregado, murais Livre e do Jogo, busca de nicks e desenhos, retirada/republicação, denúncias de usuário/mensagem/post/sala, sugestão/disputa de palavras, contato anônimo e fila de moderação com hide, disable, addWord, disableWord, reject e resolve|
|Operação|Configuração por ambiente ou arquivo `.env` opcional na raiz (ambiente tem prioridade), escuta padrão em `0.0.0.0` (aceita `127.0.0.1`/`localhost`/IP local/`0.0.0.0` com validação same-origin; `REVIVAL_HOST=127.0.0.1` restringe ao PC), diretórios privados (`umask 077` no POSIX), backup consistente com WAL, restauração para arquivo novo, manutenção de expirados, logs JSON sem segredos, `REVIVAL_TRUSTED_PROXY` opcional para proxy reverso conhecido, `GARTIC_EMAIL=YES` com SMTP opcional (`GARTIC_EMAIL_SMTP_*`)|
|Interface|Identidade visual histórica reconstruída, responsiva de 360 a 1366 px, navegação por teclado, modais nativos com Escape/foco, validação local, estados de carregamento/vazio/erro e Escape em menus|

**Ajustes posteriores autorizados:** foram removidas as propagandas externas (faixa/popup `gartic.io`, banner StopotS, imagem Gartic Phone, blocos “Notícias do acervo” e “Jogue também”), o link `Gartic.io`, o menu “Nossos Apps” e o link “Nosso Canal” (YouTube); o cabeçalho agora traz o link **“GitHub do Projeto”** para `https://github.com/Leafole-Labs/gartic-revival`; o copyright `Gartic.com.br` foi retirado do rodapé e substituído pelo aviso legal **“Esse é um projeto independente e não tem ligação com o Gartic da onrizon.”**. O cadastro não exige confirmação de e-mail (conta criada ativa; contas pendentes antigas ativadas no primeiro login). Com `GARTIC_EMAIL=YES` no `.env`, o servidor lê `GARTIC_EMAIL_SMTP_SERVER`, `GARTIC_EMAIL_SMTP_PORT`, `GARTIC_EMAIL_SMTP_LOGIN` e `GARTIC_EMAIL_SMTP_PASSWORD`, exibe **Esqueci minha senha**, envia o link por SMTP ao e-mail cadastrado e o texto de Privacidade informa que ele chega à caixa de entrada (ou spam). Com o e-mail desligado (padrão/NO), a opção **Esqueci minha senha** e qualquer menção a links/caixa local são omitidas da interface; a caixa local permanece somente como compatibilidade de API. O `.env` na raiz é lido automaticamente quando existe (sem sobrescrever variáveis já definidas no ambiente). Por padrão o servidor escuta em `REVIVAL_HOST=0.0.0.0` e aceita requisições same-origin por `127.0.0.1`, `localhost`, `0.0.0.0` ou IP local; `REVIVAL_HOST=127.0.0.1` restringe ao próprio PC. O restante do layout e a identidade visual foram preservados; as capturas antigas de `validacao/capturas/` continuam como referência histórica da Etapa 4.

## 1.1 Ciclo 0.8.0 — entregas e validação

- **Editor 2.0:** camadas (criar/selecionar/renomear/ocultar/bloquear/reordenar/excluir), formas geométricas com pré-visualização local, isolamento por camada, undo/redo e paleta personalizada persistente por conta. O formato legado de traços foi preservado; operações novas usam objetos estruturados no mesmo JSON.
- **Replays:** eventos estruturados por rodada (traços, formas, camadas, cores, espessura, undo/redo), persistência atômica com o fechamento da rodada, player com checkpoints/reprodução/pausa/reinício/velocidade/timeline/progresso, página pública `/replay/{token}`, compartilhamento/revogação e bloqueio de compartilhamento de replays interrompidos. Replays privados só são acessíveis ao autor.
- **Espectador:** `/assistir/{code}` para salas públicas em andamento, estado/permissões próprios no servidor, sem palavra secreta antes da revelação, sem comandos de jogo, limite de 20 por sala, respeito a bloqueios/senha/privacidade e entrada na próxima partida pela API normal de admissão.
- **Gamificação:** 14 conquistas persistentes extensíveis por métrica/limiar, notificações em tempo real, perfil e `/conquistas/`; temporadas semanais/mensais em UTC, histórico, ranking derivado de partidas finalizadas classificadas, empates compartilhando posição, exclusão de suspensos/inelegíveis e `/temporadas/`.
- **Infraestrutura:** reconexão automática com backoff exponencial/jitter e indicador visual (social, partida e espectador); cache estático com ETag/Last-Modified/304/fingerprint e `no-store` em APIs; backup/restauração no `/admin/` com permissão `canRestore`, validação de integridade/migrações, segurança prévia, confirmação `RESTAURAR`, rollback e auditoria.
- **Banco:** migração `006.sql` — schema **6**, **38 tabelas**, 14 conquistas seed, `users.canRestore`, tabelas de paleta/replays/eventos/conquistas/temporadas; backup automático e teste de upgrade v5→v6 preservando dados. Banco principal permanece intacto até reinício autorizado.
- **Validação 0.8:** **93 testes `unittest` aprovados com `-W error`** (novos `test_stage08_editor_replay.py`, `test_stage08_spectator.py`, `test_stage08_gamification.py`, `test_stage08_admin_cache.py`); `validacao/versao_0_8.py` aprovado em Chrome e Edge; regressão `funcional.py` aprovada em Chrome; `compatibilidade.py` aprovada em Chrome e Edge; `social_0_7.py` aprovada em Chrome. Todos os testes usaram bancos/caixas/portas temporários; `Web archive/` e banco principal não foram modificados.

Relatório completo: [RELATORIO_0_8.md](RELATORIO_0_8.md).

## 1.2 Ciclo 0.8.1 — contexto completo das denúncias

- **Evidência imutável:** toda nova denúncia de mensagem privada, comentário, publicação, mensagem de sala, usuário ou sala grava em `report_evidence`, na mesma transação do caso, uma cópia do conteúdo no instante da denúncia, autor/ID, data/hora original, tipo/objeto, data de captura e, quando aplicável, contexto limitado (até 2 mensagens anteriores e 2 posteriores em DM/sala). Editar, excluir, ocultar, retirar, restaurar ou arquivar o conteúdo depois não altera nem apaga a cópia; nova denúncia cria nova evidência própria. Triggers SQLite bloqueiam UPDATE/DELETE em `report_evidence`.
- **Painel `/admin/`:** cada denúncia é organizada em `CONTEÚDO DENUNCIADO` → `Informações da denúncia` (incluindo a justificativa separada do conteúdo) → `Informações do denunciante` → `Contexto adicional` → `Ações administrativas`. Exibe tipo, autor/ID, data original, destinatário/conversa/publicação/sala, estado atual, link contextual apropriado, evidência preservada e conteúdo atual em blocos distintos; todo texto é escapado e renderizado como texto (proteção XSS).
- **Estados:** `Disponível`, `Editado`, `Excluído` e `Indisponível`. Denúncias antigas sem evidência histórica aparecem como `Indisponível`, preservando justificativa/metadados e, quando recuperável, exibindo o conteúdo atual apenas como referência separada; nenhuma evidência retroativa é fabricada.
- **Permissões/auditoria:** somente moderador autenticado acessa `/admin/reports/{id}`, `/admin/reports/{id}/evidence` e `/admin/reports/{id}/context`; acessos registram `view_evidence` em `admin_audit`; `/evidence` continua sem mensagens vizinhas e não há rota genérica de listagem/consulta de DMs. Contexto adicional é limitado por caso, sem paginação ou navegação arbitrária.
- **Migração 007:** schema **7**, **38 tabelas**; amplia `report_evidence.kind` para `room`, adiciona `author`, `originalCreatedAt` e `context`, preserva linhas antigas com os novos campos `NULL` e cria triggers de imutabilidade. Upgrade v6→v7 validado com backup automático.
- **Validação 0.8.1:** **97 testes `unittest` aprovados com `-W error` em 280,519 s** (novo `tests/test_stage08_1_report_context.py` com 4 testes); `validacao/denuncias_0_8_1.py` aprovado em Chrome e Edge; `social_0_7.py` em Chrome e Edge; `versao_0_8.py` em Chrome e Edge; `funcional.py` em Chrome; `compatibilidade.py` em Chrome e Edge. Todos os testes usaram banco/caixa/porta temporários; banco principal e `Web archive/` intactos.

Relatório completo: [RELATORIO_0_8_1.md](RELATORIO_0_8_1.md).

## 2. O que foi efetivamente testado

### 2.1 Suíte automatizada final

**Hist?rico 0.6.0: 67 testes executados, 67 aprovados, 0 falhas, 0 erros**, com `-W error`, em 121,588 s no projeto principal e 147,688 s na instalação limpa temporária.

|Arquivo|Testes|Escopo|
|---|---:|---|
|`tests/test_database.py`|8|Schema, migração/checksum, rollback, trava, escritor serial, sessões, backup/restauração|
|`tests/test_server.py`|12|Rotas, erros HTTP, cookies `Secure`, WebSocket, frames inválidos, heartbeat, limites, desligamento, ausência de propagandas/`gartic.io`/`Gartic.com.br` e presença do aviso legal no layout|
|`tests/test_features.py`|12|Conta (incluindo cadastro ativo sem confirmação e ativação de conta legada pendente), mural, duplicidade/limites, espectador/timeout, salas, privadas, permissões, paginação, partida|
|`tests/test_integration.py`|4|Cenários A, B, C e E de integração|
|`tests/test_recovery.py`|1|Cenário D com processo filho real, queda abrupta e restauração|
|`tests/test_security_stage7.py`|9|CSRF/Origin, SQL injection, markup armazenado, avatar, autorização, segredo, logs, moderação e limites|
|`tests/test_concurrency_stage7.py`|5|Última vaga, múltiplas partidas, leitura/escrita/backup, revogação durante entrada/reconexão, falha de gravação|
|`tests/test_engine_rules_stage7.py`|3|Curva de pontos, prazo exato, cinco ciclos sem acerto, todos acertam, abandono de desenhista|
|`tests/test_ranking_stage7.py`|1|Fronteiras UTC, tema/agregado, métricas e `void`|
|`tests/test_fuzz_stage7.py`|1|Payloads/tipos/JSON/consultas inválidas sem erro interno|
|`tests/test_resilience_stage7.py`|6|Configuração/CLI, corrupção, backup interrompido, caixa indisponível, desligamento normal, limpeza e `REVIVAL_TRUSTED_PROXY` opt-in|
|`tests/test_email_stage8.py`|5|Leitura de `.env` com prioridade do ambiente, validação SMTP, recuperação por SMTP (STARTTLS/SSL), falha SMTP sem token ativo e modo local padrão|
|**Total**|**67**||

### 2.2 Ensaio P14 contínuo de 15 minutos (concluído)

Executado com `validacao/p14.py`, servidor temporário, 10 salas criadas com 8 participantes cada (80 WebSockets simultâneos), um artista por sala a 25 lotes/s, palpites corretos escalonados, intervalos e reinício de partidas. Cada cliente virtual usou IP loopback próprio para representar conexões independentes. Dados brutos em [validacao/resultados_p14.json](validacao/resultados_p14.json).

|Métrica|Resultado|Referência P14|
|---|---|---|
|Duração real|**900,02 s (15 min)**|15 min|
|Salas / participantes|10 / 80|10 / 8 por sala|
|Rodadas conduzidas|585 (580 fechadas `all`; 6 abertas no encerramento)|—|
|Partidas concluídas|70 (10 em andamento no corte)|—|
|Palpites / acertos / créditos|4.060 / 4.060 / 8.120 linhas de pontos|—|
|Créditos duplicados / errados|**0 / 0**|0|
|Acertos sem exatamente 2 créditos|**0**|0|
|Latência de eco (25 lotes/s)|112.199 amostras: média 4,21 ms, p50 3,81 ms, **p95 8,54 ms**, p99 12,87 ms, máx 32,15 ms|p95 < 250 ms|
|Atraso de fase (contagem→desenho)|640 amostras: média 160,36 ms, p50 176,48 ms, **p95 245,63 ms**, p99 265,87 ms, máx 265,89 ms|p95 < 500 ms|
|Ressincronizações de quadro|120/120 idênticas (0 falhas)|0 divergências|
|Verificações de estado entre 8 clientes|120/120 coerentes (0 falhas)|0 divergências|
|Erros de protocolo / versão / sala|0 / 0 / 0|0|
|Desconexões inesperadas|0|0|
|Integridade SQLite / FKs|`ok` / 0|íntegro|
|CPU (um núcleo)|média 3,82%, p95 7,43%, máx 8,86%|—|
|Memória RSS|início 57,87 MiB, pico 63,36 MiB, fim 62,80 MiB; 1ª terça 61,07 vs última terça 62,95 MiB (+1,88 MiB)|sem crescimento contínuo|
|Handles (descritores)|início 378, mín 364, máx 378, fim 364 (-14)|sem vazamento|
|Amostras periódicas|165 coletas a cada ~5 s|—|

**Conclusão P14:** aprovado no ensaio contínuo de 15 minutos; os limites de latência, consistência, créditos e estabilidade de memória/handles foram atendidos. A memória estabilizou após a inicialização (fim abaixo do pico) e os handles não cresceram. O ensaio usa 80 clientes na mesma máquina do servidor; não substitui teste de rede real entre máquinas nem carga com múltiplos processos de cliente.

### 2.3 Navegadores e interface

- `validacao/funcional.py` aprovado em **Chrome 159.0.8154.113** e **Microsoft Edge 159.0.4402.78**, incluindo agora exportação PNG (`desenho.png`) e reabertura da cópia salva com verificação de pixels.
- `validacao/navegador.py`: **30 layouts OK** e diagnóstico OK nos dois navegadores. Com a remoção da faixa superior, a home passou de y=349 para y=297 e as internas de y=234 para y=182; larguras e colunas permaneceram (666×172 e 257×340, lateral 306 px).
- `validacao/compatibilidade.py`: teclado, menu, modal, foco, validação local, XSS armazenado/refletido, falha simulada do ranking e ausência de link para `gartic.io` aprovados em Chrome e Edge.
- Firefox não estava instalado; Safari não estava disponível. Toque físico, zoom 200% e leitor de tela não foram testados.

### 2.4 Carga progressiva da Etapa 7

Resultados preservados em [validacao/resultados_carga.json](validacao/resultados_carga.json): estágios de 4, 32 e 80 WebSockets aprovados; no maior estágio, eco p95 7,44 ms, fase p95 241,24 ms, 10/10 salas coerentes, CPU 11,52% de um núcleo e RSS pico 60,8 MiB.

### 2.5 Instalação limpa (reprodutibilidade)

Verificada em diretório temporário isolado, sem copiar `.venv`, `data` nem `Web archive`:

1. Cópia do projeto e criação de `.venv` novo com Python 3.12.
2. `pip install -r requirements.txt` usando somente o arquivo de requisitos; `pip check` sem dependências quebradas.
3. Inicialização do servidor e banco temporário: `/health` retornou `{"status":"ok","version":"0.6.0"}`; `/`, `/diagnostico/`, `/api/v1/diagnostics`, `/api/v1/session`, `/api/v1/rooms`, `/api/v1/categories`, `/api/v1/posts`, `/api/v1/ranking`, `/static/js/portal.js` e `/static/js/layout.js` responderam 200 (layout sem `gartic.io`).
4. Banco novo inicializado com schema 3, 26 tabelas e 809 termos (808 ativos); `python -m revival backup` gerou backup e `python -m revival restore <backup> data/restored.sqlite3` criou arquivo novo íntegro com as mesmas 26 tabelas e termos.
5. Arquivo `.env` real criado no diretório limpo para verificar leitura automática (inclusive UTF-8 com BOM): servidor iniciou na porta/origem do arquivo e `/api/v1/session` retornou `"email": true` no modo `GARTIC_EMAIL=YES`; `.env` foi removido antes dos testes.
6. Suíte completa executada no diretório limpo: **67 testes aprovados** em 147,688 s.
7. Diretório temporário removido ao final; nenhum processo temporário dos ensaios permaneceu.

## 3. Decisões operacionais

### 3.1 Proxy reverso e limites por IP

- **Padrão seguro:** o IP usado nos limites é o endereço TCP da conexão (`request.remote`). Cabeçalhos `X-Forwarded-For` e `Forwarded` são ignorados; um cliente não pode forjar o próprio IP em conexão direta.
- **Comportamento atrás de proxy sem configuração:** todos os clientes chegam com o IP do proxy e compartilham os limites agregados (por exemplo: 600 requisições/min, 60 novas sessões/min e 30 entradas em sala/min). Isso evita abuso, mas pode bloquear usuários legítimos em horário de pico.
- **Solução segura implementada:** variável opcional `REVIVAL_TRUSTED_PROXY=<ip>` (validada como IPv4/IPv6 na inicialização; valor inválido impede iniciar). Somente quando o par TCP vem **exatamente** desse IP, o aplicativo lê o **último** valor de `X-Forwarded-For`, valida como endereço IP e o usa nos limites. Entradas anteriores, inválidas ou de conexões diretas são ignoradas; o cabeçalho `Forwarded` não é lido. O proxy deve sobrescrever ou acrescentar o IP do cliente ao `X-Forwarded-For`. A porta do aplicativo não deve ser exposta diretamente à internet.
- **Evidência:** teste automatizado `test_trusted_proxy_forwarded_for_is_opt_in` cobre padrão ignorando XFF, aceitação por IP confiável, último valor da lista e fallback para o peer em valor inválido.

### 3.2 Bloqueio de convidados vs. contas

- Expulsão grava `room_blocks` por 10 minutos para o **principal** (identidade persistida da sessão).
- **Conta confirmada:** o principal é a conta; novo login mantém o bloqueio até expirar.
- **Convidado:** o principal é a sessão anônima do navegador. Limpar cookies e abrir nova sessão anônima gera outro principal e permite nova entrada; não há bloqueio por IP para convidados. Isso é uma limitação conhecida do modelo anônimo; bloquear por IP exigiria decisão de privacidade/arquitetura fora do escopo desta finalização.

### 3.3 Produção e segurança operacional

- `REVIVAL_ENV=production` exige `REVIVAL_ORIGIN=https://...` sem barra final e emite cookies `Secure`, `HttpOnly` para `sid` e `SameSite=Lax`; `Origin` e `Host` são conferidos; WebSocket exige mesma origem, cookie, CSRF e limite de quadros.
- O `.env` na raiz do projeto é lido automaticamente quando existe (suporta UTF-8 com BOM, comentários e aspas simples/duplas); variáveis já definidas no ambiente têm prioridade. Em produção pode-se usar `.env` com permissão restrita (contém a senha SMTP quando habilitado) ou `EnvironmentFile` do systemd. `.env.example` é o modelo; `.env` e `data/` estão no `.gitignore`. Com `GARTIC_EMAIL=YES`, as quatro variáveis `GARTIC_EMAIL_SMTP_*` são obrigatórias (porta 465 usa SSL; outras portas usam STARTTLS quando anunciado) e falha de envio retorna 503 sem deixar token ativo.
- O diagnóstico (`/diagnostico/`, `/health`, `/api/v1/diagnostics`) expõe somente versão, schema, journal e estado de FK; não expõe usuários, sessões, tokens ou configuração. `/health` e `/diagnostico/` são úteis para operação; se o proxy for público, podem ser restringidos no proxy sem afetar o jogo.
- Logs JSON em `stderr` não registram senhas, tokens, palavras secretas nem texto de conversa; usar journald/logrotate.
- Uploads limitados a avatar (GIF/JPEG/PNG até 2 MiB e 4 megapixels, regravado em PNG sem metadados, máximo 256 px). Não há diretório público de uploads.
- Backup/restauração: backup lê o banco em uso via API SQLite, grava em `backups/` ao lado do banco com permissão restrita e verifica integridade/FKs; restauração exige destino novo, não sobrescreve o atual e remove destino parcial em falha. Recomenda-se agendar backup periódico pelo operador (systemd timer/cron) e guardar cópias fora do servidor.
- Execução recomendada como usuário dedicado; no POSIX o processo aplica `umask 077` e cria banco/caixa/backups com permissões restritas (`0700`/`0600`).

## 4. O que continua limitado ou fora de escopo

**Limitações conhecidas:**
- Sem retomada de turno após queda completa do processo: partidas abertas viram `interrupted`, rodadas abertas são canceladas e assentos liberados; resultados confirmados permanecem.
- Sala em gravação `saving` com disco indisponível por tempo prolongado permanece pausada e tenta novamente a cada 5 s, bloqueando saída/edição/arquivamento por integridade.
- Bloqueio de convidado contornável por nova sessão anônima (ver 3.2).
- Compatibilidade verificada somente em Chrome e Edge (mesmo motor Chromium); Firefox/Safari, toque físico, zoom 200% e leitor de tela não testados.
- P14 executado com 80 clientes na mesma máquina em rede loopback; não houve ensaio entre máquinas distintas, proxy TLS real ou falha física de disco/energia.
- Sem SMTP (padrão): o cadastro não exige confirmação de e-mail e apenas o link de recuperação de senha fica na caixa local do operador. SMTP é opcional via `GARTIC_EMAIL=YES`; a entrega real depende do provedor configurado e foi validada com servidor SMTP simulado nos testes automatizados.
- O limite de sessões/tentativas é local ao processo; não há múltiplas instâncias.

**Fora do escopo atual (não implementado):**
- Amizades, recados e comentários.
- Claim/atribuição de casos entre moderadores, suspensão temporária com prazo e anulação de partida por interface de moderação (`void` existe apenas no modelo de dados/ranking).
- Sugestões de busca em tempo real, notificações, páginas editoriais dedicadas (`/aprenda/`, `/regras/`, `/faq/`, `/privacidade/`, `/noticias/`), notícias administráveis e respostas de contato por e-mail.
- Idempotência HTTP geral e retenção global configurável.

## 5. Como executar localmente (Windows/PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pip check
.\.venv\Scripts\python -m revival
```

Abrir `http://127.0.0.1:8080/` e `http://127.0.0.1:8080/diagnostico/` (o servidor escuta em `0.0.0.0` por padrão e também aceita o IP da máquina/`0.0.0.0` same-origin; use `REVIVAL_HOST=127.0.0.1` para restringir ao PC). Para jogar sem conta, usar duas sessões independentes (normal e anônima), escolher a mesma sala, dois nicks e marcar Pronto. O cadastro fica ativo imediatamente e pode entrar com login/senha; por padrão o link de recuperação fica em `data/mailbox` (ou `REVIVAL_MAILBOX`). Copie `.env.example` para `.env` se quiser configurar porta, banco, proxy ou `GARTIC_EMAIL=YES` com SMTP; o `.env` da raiz é lido automaticamente. Em sistemas POSIX, usar `.venv/bin/python`.

## 6. Como configurar uma instalação Linux

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

Criar `/etc/revival.env` (permissão restrita) com:

```ini
REVIVAL_ENV=production
REVIVAL_HOST=127.0.0.1
REVIVAL_PORT=8080
REVIVAL_ORIGIN=https://jogo.example.org
REVIVAL_DB=/var/lib/revival/portal.sqlite3
REVIVAL_MAILBOX=/var/lib/revival/mailbox
# Opcional: somente se o proxy reverso estiver neste IP e sob seu controle
# REVIVAL_TRUSTED_PROXY=127.0.0.1
```

Executar como usuário dedicado (`revival`), por exemplo via systemd com `WorkingDirectory=/opt/gartic-revival`, `EnvironmentFile=/etc/revival.env`, `ExecStart=/opt/gartic-revival/.venv/bin/python -m revival`, `Restart=on-failure`. Colocar atrás de proxy reverso TLS que preserve `Host`/`Origin` e encaminhe WebSocket; se configurar `REVIVAL_TRUSTED_PROXY`, o proxy deve enviar `X-Forwarded-For` com o IP do cliente e nunca expor a porta 8080 diretamente. Não há dependência de serviço pago.

## 7. Backup, restauração e operação

```powershell
$backup = .\.venv\Scripts\python -m revival backup
.\.venv\Scripts\python -m revival restore $backup data\recuperado.sqlite3
# definir REVIVAL_DB para o arquivo restaurado e iniciar
```

Backup e restauração podem usar banco parado ou em uso (API SQLite com WAL); a restauração exige destino novo e verifica integridade/fKs. Não copiar manualmente banco com WAL ativo. Para promover moderador local: parar o servidor e executar `python -m revival moderator Nick`; não há senha administrativa padrão. Manutenção de sessões/tokens expirados e caixa ocorre na inicialização e diariamente.

## 8. Como executar os testes

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -v
python validacao/funcional.py      # Chrome por padrão; REVIVAL_BROWSER=msedge
python validacao/navegador.py      # requer servidor em REVIVAL_ORIGIN (padrão 127.0.0.1:8080)
python validacao/compatibilidade.py
.\.venv\Scripts\python validacao\carga.py
.\.venv\Scripts\python validacao\p14.py
```

`funcional.py`, `compatibilidade.py`, `carga.py` e `p14.py` usam servidor/banco/caixa/porta temporários e Playwright apenas quando aplicável; nenhum usa o banco principal. O P14 padrão dura 15 minutos e grava `validacao/resultados_p14.json`.

## 9. Riscos remanescentes

1. Implantação pública exige proxy TLS real, configuração correta de `Host`/`Origin`/WebSocket, `REVIVAL_TRUSTED_PROXY` coerente e teste de rede externo; isso não foi validado em servidor público.
2. Compatibilidade não verificada em Firefox/Safari nem em dispositivos físicos/touch/zoom 200%.
3. Bloqueio de convidados é contornável por nova sessão anônima; não há mitigação por IP.
4. Limites por IP são locais ao processo; atrás de proxy mal configurado todos compartilham o mesmo IP. Múltiplas instâncias não são suportadas.
5. Falhas físicas de disco/energia e corrupção de WAL em produção não foram reproduzidas; há tratamento transacional, retry em `saving`, reconciliação de reinício e backup/restauração testados.
6. Sem retomada de turno após queda completa; comportamento documentado e testado.
7. Recursos fora do escopo listados na seção 4 não existem; não devem ser anunciados como disponíveis.
8. A execução P14 foi feita em loopback na mesma máquina; latências de rede real e proxies adicionam atraso não medido aqui.

## 10. Estado de prontidão

- **Banco principal:** `data/revival.sqlite3` íntegro (`integrity_check=ok`, sem violação de FK); na base nova/atualizada o schema é 3, com 26 tabelas e 809 termos (808 ativos), incluindo o ajuste do tema Minecraft da migração 003. Durante as campanhas de teste o banco principal não recebeu dados de teste; o uso normal do servidor local pelo operador pode gerar WAL/novos dados e a migração 003 é aplicada automaticamente com backup ao reiniciar uma instalação anterior.
- **`Web archive`:** 148 arquivos, 26.215.634 bytes, hash agregado SHA-256 `da06b12179b6b21718c35c0164f37b78b4afc3b015e9dee7044f6b3cc9124c04`; não modificado.
- **Processos temporários:** nenhum processo Python órfão ao final.
- **Versão:** `0.6.0` no código, README, diagnóstico e relatórios; sem migração nova.
- **Documentação:** consistente com o contrato implementado; documentos históricos preservados com notas de vigência.

**Parecer:** o projeto está **pronto como versão local estável 0.6.0 para avaliação e uso controlado**, com os riscos e limites acima registrados. Não há defeito bloqueante conhecido no escopo implementado. Deploy público, publicação ou divulgação exigem autorização explícita e validação adicional de rede/TLS/proxy no ambiente de destino.

## 11. Adendo 0.7 — recursos sociais, privacidade e administração

**Versão 0.7.0 concluída e validada localmente.** Este adendo prevalece sobre as seções históricas acima quando citarem recursos ainda fora de escopo na 0.6.0.

| Área | Entrega 0.7 |
|---|---|
| Setup inicial | Sem administrador, `/` mostra configuração inicial; páginas normais redirecionam e APIs ficam bloqueadas (exceto sessão/setup/disponibilidade/saúde/diagnóstico/legais). Criação atômica da primeira conta `moderator` com Argon2id e validação, sem senha padrão; concorrência gera um único vencedor; depois retorna 409 e não reabre |
| Amigos/presença | Solicitações, aceite/recusa persistida, cancelamento, remoção, busca, bloqueios; presença online por WebSocket real, sala pública/privada sem vazamento de dados privados, `Seguir / Entrar na sala` com validação de senha/capacidade/bloqueio/banimento/sala anterior; eventos em tempo real |
| Galeria | Curtidas/estrelas únicas e idempotentes; comentários com autoria/data/limite/paginação/exclusão/denúncia/moderação e proteção XSS; Destaques da Semana com dados reais, janela de 7 dias, fórmula transparente e resistência a curtidas repetidas/próprias |
| DMs | Conversas individuais persistentes em SQLite, tempo real, histórico paginado, não lidas, lista de conversas, privacidade/bloqueios, limites, isolamento entre usuários e ausência de listagem administrativa indiscriminada |
| Privacidade/bloqueios | `showOnline`, `showRoom`, `friendRequests`, `directMessages`, `showActivity`, `showPosts`; bloqueio simétrico e independente; perfil/mural/histórico respeitam controles; alvo do bloqueio não recebe indicação explícita |
| Legal | Páginas reais `/termos/` e `/privacidade/` integradas ao rodapé e à identidade visual, descrevendo SQLite, cookies, DMs sem E2E, backups, retenção e limitações |
| Administração | `/admin/` com verificação no servidor; dashboard; busca/detalhe/histórico de usuários; suspensão temporária/desativação/reativação com justificativa; **promoção de outro usuário ativo a moderador e remoção de administração** (auditadas, sem autodemissão); moderação de denúncias com ocultar/restaurar publicação e remover/restaurar comentário; evidência de DM só por caso denunciado com auditoria de acesso; trilha `admin_audit` |
| Banco | Schema 5, 32 tabelas; migração `004.sql` aditiva + reconstrução preservada de `friendships`; backfill de privacidade; `005.sql` cria a conta reservada `SISTEMA`; upgrade 003→004→005 testado |
| SISTEMA | Conta reservada inutilizável para login/cadastro/convite/sanções; envia DM automática em tempo real ao autor da denúncia em toda decisão (recusada, aceita/resolvida ou outra), com protocolo e justificativa; excluída de buscas/estatísticas/lista de usuários comuns |

### Testes e validação 0.7

- Suíte `unittest` completa com `-W error`: **81 testes aprovados** (67 anteriores adaptados + 6 sociais + 6 administrativos/migração + 2 de SISTEMA/mensagens), apenas em bancos/caixas/portas temporários.
- `validacao/social_0_7.py` aprovado em **Chrome** e **Edge**: setup pela interface, duas contas em contextos independentes, amigos/presença sem recarregar, DMs em tempo real, curtidas/comentários XSS, Destaques, denúncia, painel admin (moderação, sanção/reativação, auditoria), privacidade refletida em outro navegador e páginas legais.
- `validacao/funcional.py` (Chrome) e `validacao/compatibilidade.py` (Chrome/Edge, inclusive `GARTIC_EMAIL=YES`) reexecutados e aprovados após o bootstrap administrativo temporário dos scripts.
- Persistência/integridade: reinício com o mesmo SQLite preservou DMs, amizades, sanções, auditoria e dados de partida; upgrade 003→004 preservou amizade/desenho/publicação/comentário; `PRAGMA foreign_key_check` vazio e `integrity_check=ok` nos bancos de teste. `Web archive` intacto (148 arquivos, 26.215.634 bytes, SHA-256 agregado `da06b12179b6b21718c35c0164f37b78b4afc3b015e9dee7044f6b3cc9124c04`).
- O banco principal permaneceu sem dados de teste; na última verificação estava em schema 4 (duas contas moderadoras), sem a conta SISTEMA. Ao reiniciar o servidor, a migração 005 será aplicada com backup automático e criará a conta reservada `SISTEMA` sem alterar usuários/dados existentes.

### Limitações e riscos 0.7

- DMs não usam criptografia de ponta a ponta; o operador com acesso físico ao SQLite/backups pode ler dados. A restrição administrativa por caso/auditoria cobre apenas as rotas do portal.
- Presença online depende de WebSocket ativo; clientes sem conexão social aparecem offline. Não há Web Push nem serviço externo de notificações; múltiplas abas recebem eventos e deduplicam por id.
- Não há exclusão automática de conta/DMs pela interface; pedidos dependem do operador via Contato/SQLite/backups.
- Limites de frequência, presença e notificações são locais ao processo; múltiplas instâncias não são suportadas.
- Relatório consolidado com auditoria inicial, rotas, problemas corrigidos e evidências: [RELATORIO_0_7.md](RELATORIO_0_7.md).
