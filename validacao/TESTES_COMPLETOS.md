# Etapa 7 • testes completos

**Data da campanha:** 30/12/2026
**Escopo:** sistema integrado da Etapa 6, sem implementação de funcionalidades novas.
**Ambiente:** Windows, Python 3.12.10, SQLite 3.49.1, aiohttp 3.14.5, argon2-cffi 25.1.0, Pillow 13.0.0, Google Chrome 159.0.8154.113, Microsoft Edge 159.0.4402.78, Playwright no Python de validação da máquina. Firefox não instalado; Safari indisponível. Todos os ensaios usaram bancos, caixas, diretórios e portas temporários.

## 1. Método e comandos executados

|Comando|Finalidade|Resultado|
|---|---|---|
|`.\.venv\Scripts\python -W error -m unittest discover -s tests -v`|Regressão + 24 testes novos de segurança, concorrência, motor, ranking, resiliência e entradas inválidas|**60 testes aprovados, 0 falhas, 0 erros**, 148,640 s|
|`python validacao/funcional.py` com `REVIVAL_BROWSER=chrome` e `msedge`|Fluxo funcional completo em dois contextos independentes|Aprovado nos dois navegadores|
|`python validacao/navegador.py` com `REVIVAL_BROWSER=chrome` e `msedge`|Layout responsivo em 5 rotas × 6 larguras e diagnóstico|**30 layouts OK** e diagnóstico OK nos dois navegadores|
|`python validacao/compatibilidade.py`|Teclado, menu, modal, validação local, XSS armazenado/refletido e falha do ranking em Chrome e Edge|Aprovado nos dois navegadores|
|`.\.venv\Scripts\python.exe validacao/carga.py`|Ensaio progressivo de 4, 32 e 80 WebSockets com desenho, chat, palpites, leituras HTTP, backup/WAL e ressincronização|3 estágios aprovados; dados em `validacao/resultados_carga.json`|
|Script de integridade em Python/SQLite somente leitura|Banco principal e acervo histórico|Sem alteração; integridade e FKs conferidas|

Os testes de navegador usam Playwright externo opcional; o aplicativo continua sem dependências de navegador, de SMTP ou de serviços externos. `validacao/funcional.py` e `validacao/navegador.py` aceitam `REVIVAL_BROWSER` para selecionar o canal Chromium instalado.

### Contagem da suíte automatizada

|Arquivo|Testes|Cobertura principal|
|---|---:|---|
|`tests/test_database.py`|8|Schema, migração/checksum, rollback, trava, escritor serial, sessões, backup/restauração|
|`tests/test_server.py`|12|Rotas, erros HTTP, cookies Secure, WebSocket, frames inválidos, limites, heartbeat, desligamento|
|`tests/test_features.py`|11|Conta, mural, duplicidade/limites, espectador/timeout, salas, privadas, permissões, paginação, partida|
|`tests/test_integration.py`|4|Cenários A, B, C e E de integração|
|`tests/test_recovery.py`|1|Cenário D com processo filho real, queda abrupta e restauração|
|`tests/test_security_stage7.py`|9|CSRF/Origin, injeção, markup armazenado, avatar, autorização, sessões, segredo, logs, moderação e limites|
|`tests/test_concurrency_stage7.py`|5|Última vaga, múltiplas partidas, leitura/escrita/backup, revogação durante entrada, reconexão, falha de gravação|
|`tests/test_engine_rules_stage7.py`|3|Curva de pontos, prazo exato, cinco ciclos sem acerto, todos acertam, abandono de desenhista|
|`tests/test_ranking_stage7.py`|1|Fronteiras UTC dia/semana/mês/ano, tema vs. agregado, métricas, anulação `void`|
|`tests/test_fuzz_stage7.py`|1|Campos malformados, tipos errados, JSON inválido, consultas e parâmetros hostis|
|`tests/test_resilience_stage7.py`|5|Configuração/CLI, banco corrompido, backup inválido/interrompido, caixa indisponível, desligamento normal, limpeza|
|**Total**|**60**||

## 2. Matriz de testes

Legenda: **A** aprovado com evidência de execução; **P** aprovado parcialmente; **N** não executado; **F** falhou.

### 2.1 Funcional e contrato

|ID|Objetivo e procedimento|Resultado esperado|Resultado e evidência|
|---|---|---|---|
|T7-F01|Cadastro, confirmação pela caixa local, login, logout e sessão anônima; tentativa de login pendente|Pendente não entra; confirmação única; logout invalida cookie/socket|**A** `test_account`, `test_scenario_a`, `funcional.py` Chrome/Edge|
|T7-F02|Recuperação de senha, reenvio, token usado/expirado, senha antiga|Mensagem genérica; token único; sessões revogadas|**A** `test_account`, `test_duplicates_throttle_and_token_expiry`, `funcional.py`|
|T7-F03|Expiração de sessão anônima (2 h), de conta (24 h), revogação por senha e limpeza periódica|Sessão inválida; recursos limpos|**A** `test_session_inactivity_expiry`, `test_access_control_sessions_and_moderation`, `test_cleanup_expired_sessions_tokens_and_mailbox`|
|T7-F04|Perfil público/privado, nome privado, avatar, edição com senha atual|Dados privados não aparecem para terceiros; próprio usuário edita|**A** `test_mural`, `test_scenario_b`, `test_access_control...`, `funcional.py`|
|T7-F05|Listagem de salas, busca, filtros de tema, Info Sala, criação, edição, encerramento|Lista real; privadas ocultas; link e senha; edição só vazia|**A** `test_rooms`, `test_scenario_a/c`, `funcional.py`, `navegador.py`|
|T7-F06|Entrada/saída, capacidade, senha errada/correta, bloqueio por kick, sala vazia reutilizada|Capacidade atômica; bloqueio temporário; sala reaproveitada|**A** `test_last_seat...`, `test_scenario_c`, `test_private_room...`|
|T7-F07|Partida: contagem, sorteio, rodadas, troca de desenhista, desenho, chat, palpite, placar|Estado autoritativo; palavra só ao desenhista; pontos corretos|**A** `test_engine_rules_stage7`, `test_multiplayer`, `test_scenario_a/c`, `funcional.py`|
|T7-F08|Curva de pontos 16/5 no exemplo de 30 s (12 s decorridos), prazo exato, acerto de todos, abandono do artista|16+5; prazo fechado por tempo; término por todos; `departure`|**A** `test_score_curve_and_exact_deadline`, `test_all_guess_and_artist_abandonment`|
|T7-F09|Cinco ciclos sem acertos, 10 rodadas, sem repetição de palavra, vencedor nulo|Partida encerrada sem crédito/vitória|**A** `test_five_cycles_without_hits_ends_without_winner`|
|T7-F10|Ranking UTC (dia/semana/mês/ano/geral), tema vs. agregado, pontos vs. vitórias, último vencedor, anulação|Inclusão/exclusão nas fronteiras exatas; sem duplicar vitória|**A** `test_ranking_stage7`, `test_multiplayer`, `funcional.py` privacidade de sala criada|
|T7-F11|Murais livre/jogo, publicação, busca sem acento, retirada, republicação, moderação|Conteúdo aparece e some conforme estado; autoria respeitada|**A** `test_mural`, `test_withdraw_and_pagination`, `test_scenario_b`, `funcional.py`|
|T7-F12|Denúncias de post/mensagem/usuário/sala, sugestão, disputa, contato, fila e decisões|Protocolo; fila só moderador; ações persistidas; vínculo validado|**A** `test_moderation_actions_suggest_and_dispute`, `test_moderation_disable_account_and_hide_message`, `test_scenario_b/e`|
|T7-F13|Expulsão, bloqueio, desconexão, timeout, reconexão, substituição de conexão, quadro após recarga|Assento preservado 30 s; conexão antiga encerrada; pixels/palavras corretos|**A** `test_guest_timeout...`, `test_revocation_during_join_and_reconnect_race`, `funcional.py` (pixels)|
|T7-F14|Estados vazios, erros, carregamento, modais, menus, navegação e validação local|Mensagens claras; formulários preservados; sem erros de página|**A** `navegador.py`, `compatibilidade.py`, `funcional.py`|
|T7-F15|Astronomia de entrada inválida em API (payloads, tipos, JSON, query, campos extras)|Nenhum 500; rejeição 4xx|**A** `test_fuzz_stage7.test_malformed_json_fields_and_queries_are_rejected`|

### 2.2 Segurança

|ID|Objetivo e procedimento|Resultado esperado|Resultado e evidência|
|---|---|---|---|
|T7-S01|CSRF ausente/inválido, Origin ausente/estranho, Sec-Fetch-Site cruzado, host inválido|401/403 sem efeito|**A** `test_csrf_origin_and_session_rotation`, `test_host_and_development_config`|
|T7-S02|Rotação de sessão/CSRF no login; cookie antigo recusado em HTTP e socket|Sessão antiga revogada|**A** `test_csrf_origin_and_session_rotation`, `test_logout_disconnects`, `test_private_room...`|
|T7-S03|SQL injection em busca, ranking, mural, perfil, disponibilidade e ids|Parâmetros tratados como dados; esquema intacto|**A** `test_sql_injection_and_stored_markup_are_data`, `test_fuzz_stage7`|
|T7-S04|XSS armazenado em nome de perfil/título e refletido em busca; respostas JSON e DOM|Sem execução de script; texto literal escapado|**A** `compatibilidade.py` Chrome/Edge (`window.__xss` nulo, nenhum `img[src=x]`), `test_sql_injection...`|
|T7-S05|Avatar: SVG/HTML/corrompido/excessivo, imagem grande, metadados, GIF, avatar de conta pendente|PNG limpo ≤256 px; rejeição/404; sem metadados|**A** `test_avatar_upload_hardening`, `test_public_read_and_write_permissions`|
|T7-S06|Acesso cruzado entre contas, edição alheia, sala privada, kick, moderação, moderador contra moderador|403/404; nenhum dado privado exposto|**A** `test_access_control_sessions_and_moderation`, `test_scenario_c/e`|
|T7-S07|Vazamento de palavra secreta, hash de senha, token, sid, e-mail em eventos e logs|Segredo só antes da revelação; logs sem segredos|**A** `test_secret_word_tokens_and_logs_not_leaked`, `test_private_room...`|
|T7-S08|WebSocket: sync sem CSRF, cookie/Origin inválidos, binário, texto inválido, quadro >8 KiB, limites, sequência, campos extras, placar manipulado|1008/1009/erro; estado inalterado|**A** `test_ws_denied`, `test_invalid_frames`, `test_binary_and_rate_limit`, `test_scenario_e`|
|T7-S09|Limites de taxa: senha de sala, contato, login, avatar, chat/palpite/desenho (ações)|429 após limite; sem bloqueio indevido de outro principal|**A** `test_rate_limits_password_and_contact`, `test_duplicates_throttle_and_token_expiry`, `test_avatar_upload_hardening` (limite observado)|
|T7-S10|WebSocket durante revogação de sessão e durante desligamento|Fecha 1008/1001 e libera assento na revogação|**A** `test_revocation_during_join_and_reconnect_race`, `test_graceful_shutdown_during_match_reconciles`|

### 2.3 Concorrência

|ID|Objetivo e procedimento|Resultado esperado|Resultado e evidência|
|---|---|---|---|
|T7-C01|10 clientes disputam 2 vagas simultaneamente; depois saídas simultâneas com nova tentativa|Exatamente 2 admissões; ocupação ≤ capacidade; DB/aplicação coerentes|**A** `test_last_seat_concurrent_joins_and_leave_invariants`|
|T7-C02|Cinco partidas simultâneas (2 padrão + 3 criadas), com relógios controlados e palpites concorrentes|Todas encerram; 40 créditos somando 500 pontos; 2 vitórias classificadas|**A** `test_multiple_matches_parallel`|
|T7-C03|Gravações, leituras e backups concorrentes no mesmo banco|Sem erro/rollback indevido; backups íntegros; revisões corretas|**A** `test_concurrent_writes_reads_and_backups`|
|T7-C04|Logout concorrente com entrada na sala (8 repetições) e reconexões rápida/tardia|Nunca sobra assento ativo; conexão antiga fecha; estado/quadro preservados|**A** `test_revocation_during_join_and_reconnect_race`, `test_private_room...`|
|T7-C05|Falha de `commit` em uma sala durante palpites concorrentes em duas salas|Só a sala afetada pausa em `saving`; a outra conclui; retry grava uma única vez|**A** `test_write_failure_isolated_and_retry`, `test_multiplayer`|

### 2.4 Falhas e recuperação

|ID|Objetivo e procedimento|Resultado esperado|Resultado e evidência|
|---|---|---|---|
|T7-R01|Reinício normal durante partida; reconciliação na abertura seguinte|Partida `interrupted`, rodada `cancelled/abort`, assentos `restart`, convidados anonimizados|**A** `test_graceful_shutdown_during_match_reconciles`|
|T7-R02|Queda abrupta de processo durante partida, reinicialização e consulta; restauração de backup em arquivo novo|Resultados confirmados preservados; turno aberto cancelado; ranking/histórico iguais após restauração|**A** `test_recovery.test_completed_then_crash_and_restore`|
|T7-R03|Banco corrompido, backup de origem corrompida, fonte sem schema, destino existente, falha simulada no backup|Recusa íntegra; nenhum destino parcial; banco original intacto|**A** `test_corrupted_database_and_invalid_backups`, `test_database`|
|T7-R04|Caixa de e-mail indisponível no cadastro (arquivo no lugar do diretório)|Resposta de erro sem gravar usuário/principal/token parciais|**A** `test_mailbox_failure_rolls_back_registration`|
|T7-R05|Configuração inválida, origem/porta, caminhos protegidos, CLI de backup/restauração|Mensagens claras sem traceback; nenhum arquivo criado|**A** `test_configuration_validation_and_cli_errors`|
|T7-R06|Manutenção: sessões/tokens vencidos, caixa e principal anônimo sem vínculo|Expurgo idempotente e remoção dos arquivos correspondentes|**A** `test_cleanup_expired_sessions_tokens_and_mailbox`|
|T7-R07|Queda abrupta com disco físico/energia ou arquivo WAL corrompido durante transação real|—|**N** não executado; falhas foram simuladas em processo/SQLite |

### 2.5 Carga e desempenho

Ver seção 4 para a tabela completa e `validacao/resultados_carga.json` para os dados brutos por sala.

|ID|Objetivo|Resultado esperado|Resultado|
|---|---|---|---|
|T7-L01|4 WebSockets em 1 sala, 8 s de desenho/chat/palpite|Sem erros/divergência|**A** 200 lotes; eco p95 1,74 ms; fase p95 62,76 ms|
|T7-L02|32 WebSockets em 4 salas, 12 s|Sem erros/divergência|**A** 1.204 lotes; eco p95 3,53 ms; fase p95 191,5 ms|
|T7-L03|80 WebSockets em 10 salas (8 por sala), 20 s|Sem erros/divergência; quadro igual após ressincronização|**A** 5.006 lotes; eco p95 7,44 ms; fase p95 241,24 ms; 10/10 salas `board_ok` e `state_ok`|
|T7-L04|P14 completo: 10 salas × 8 por 15 min contínuos|Metas P14 (eco p95 <250 ms, fase p95 <500 ms)|**N** executado apenas ensaio progressivo reduzido; sem conclusão sobre vazamento de memória/FD em 15 min|
|T7-L05|Múltiplas operações simultâneas no SQLite sob carga (leituras HTTP + chat/palpite/escritas WAL)|Respostas 200 e banco íntegro|**A** 50 consultas HTTP no estágio 3 (p95 54,73 ms, p99 383,43 ms), WAL ~4,1 MiB, sem erro de protocolo/sala|

### 2.6 Compatibilidade e interface

|ID|Objetivo e procedimento|Resultado esperado|Resultado e evidência|
|---|---|---|---|
|T7-I01|Fluxo funcional completo em Chrome e Edge, dois contextos independentes|Cadastro→partida→comunidade→moderação→recuperação→logout|**A** `funcional.py` OK em Chrome 159 e Edge 159|
|T7-I02|5 rotas × 6 larguras (360, 768, 800, 1024, 1066, 1366) em Chrome e Edge|Sem rolagem horizontal; imagens carregadas; medidas preservadas|**A** `navegador.py`: 30 layouts OK em cada navegador; home 666×172 em x=175 e internas 257×340 em x=926|
|T7-I03|Teclado (menus Enter/Escape), foco/escape em modal, validação local, XSS e falha do ranking|Navegável; sem script; Jogar permanece utilizável|**A** `compatibilidade.py` em Chrome e Edge|
|T7-I04|Firefox, Safari, dispositivo físico, toque real, zoom 200%, TLS/proxy real|—|**N** sem Firefox/Safari/dispositivo/TLS neste ambiente; Edge e Chrome usam o mesmo motor Chromium|
|T7-I05|Regressão visual/pontos de borda não previstos na Etapa 4|—|**P** medições e capturas principais conferidas; sem auditoria pixel a pixel nova|

### 2.7 Regressão, preservação e integridade

|ID|Verificação|Resultado|
|---|---|---|
|T7-G01|Suíte completa existente + novos testes|**A** 60/60 aprovados com `-W error`|
|T7-G02|Banco principal `data/revival.sqlite3`|**A** tamanho 569.344 bytes, `mtime_ns` 1798654152204355100 inalterado desde a Etapa 6; `integrity_check=ok`; `foreign_key_check=[]`; schema 2; 26 tabelas; 780 termos|
|T7-G03|`Web archive`|**A** 148 arquivos, 26.215.634 bytes; hash agregado SHA-256 `da06b12179b6b21718c35c0164f37b78b4afc3b015e9dee7044f6b3cc9124c04`; nenhum arquivo novo ou removido; não modificado|
|T7-G04|Processos temporários deixados pela campanha|**A** nenhum processo Python órfão após os ensaios|
|T7-G05|Dependências|**A** nenhuma dependência adicionada ao projeto; scripts de navegador usam Playwright externo já disponível na máquina|

## 3. Matriz P01–P14 da Etapa 7

|Caso|Status|Evidência / lacuna|
|---|---|---|
|P01 Navegação e resiliência da home|**A**|`navegador.py`, `compatibilidade.py`: destinos, teclado, menus, modal, falha simulada de `/ranking` com Jogar ainda funcional; sem links vazios introduzidos|
|P02 Conta e confirmação|**A**|`test_account`, `test_duplicates_throttle_and_token_expiry`, `test_csrf_origin_and_session_rotation`, `test_session_inactivity_expiry`, `funcional.py`; caixa não é servida pelo portal|
|P03 Perfil e relações|**P**|Perfil, avatar, privacidade e autorização aprovados; amizades e recados não foram implementados no contrato atual (Etapa 5/6) e não foram testados|
|P04 Salas|**A**|`test_rooms`, `test_private_room...`, `test_scenario_c`, `test_last_seat...`, `funcional.py`, `navegador.py`; filtros, privadas, senha, capacidade, edição vazia, bloqueio e encerramento|
|P05 Motor|**A**|`test_engine_rules_stage7`, `test_multiplayer`, `test_guest_timeout...`, `test_scenario_a`, `test_recovery`; contagem, sorteio sem repetição em 10 rodadas, papéis, prazo exato, abandono, todos acertam, 5 ciclos, meta e ausência de acertos; empate de pontuação registrado em cenário A com vencedor definido por ordem inicial|
|P06 Desenho e sincronização|**A**|`test_secret_word...`, `test_scenario_e`, `test_multiplayer`, `test_revocation_during...`, `carga.py` (ressincronização de quadro idêntica em 10/10 salas), `funcional.py` (pixels no Chrome/Edge)|
|P07 Quórum e reconexão|**A**|`test_guest_timeout...`, `test_revocation_during...`, `test_multiplayer`, `test_recovery`, `carga.py`; timeout de 30 s com relógio controlado e substituição de conexão|
|P08 Prática e publicação|**P**|Salvar, publicar, retirar, republicar, busca e moderação aprovados; exportação PNG, reabertura de cópia e conflito de revisão de desenho livre não foram exercitados em navegador nesta campanha|
|P09 Ranking|**A**|`test_ranking_stage7` (fronteiras UTC, tema/agregado, métricas, `void`), `test_multiplayer`, `test_scenario_a`, `funcional.py` (sala criada fora do ranking)|
|P10 Denúncia e moderação|**A**|`test_mural`, `test_scenario_b`, `test_moderation_actions_suggest_and_dispute`, `test_moderation_disable_account_and_hide_message`, `test_scenario_e`; fila, evidência, hide, disable, addWord, disableWord, reject/resolve e histórico; sem endpoint de `claim`/atribuição concorrente|
|P11 Dados e recuperação|**A/P**|`test_database`, `test_recovery`, `test_resilience_stage7`, `test_concurrency_stage7`; falhas simuladas, corrupção, backup/restauração e reinício; falha física real de disco não executada|
|P12 Qualidade e segurança|**A**|`test_security_stage7` (9), `test_fuzz_stage7`, `test_server`, `test_integration` E, `compatibilidade.py`; sem divergência crítica confirmada|
|P13 Compatibilidade|**P**|Chrome 159 e Edge 159 (desktop), 6 larguras, teclado, modais e XSS; Firefox, Safari, toque físico e zoom 200% não executados|
|P14 Carga e concorrência|**P**|Ensaio progressivo até 80 WebSockets/10 salas por 20 s com p95 de eco 7,44 ms e fase 241,24 ms; ensaio contínuo de 15 min não executado; concorrência coberta por 5 testes automatizados|

## 4. Resultados de carga e desempenho

Ensaio em servidor temporário (`validacao/carga.py`), sem tocar o banco principal. Cada cliente virtual usou endereço loopback próprio (`127.0.0.2`–`127.0.0.81`; controle `127.0.0.250`) para representar IPs independentes diante dos limites por IP; os limites por IP foram exercitados separadamente nos testes de segurança. O processo do servidor atrás do launcher do venv foi medido em árvore (CPU em segundos de um núcleo; RSS em bytes; pico amostrado a cada ~1,5 s).

|Estágio|Salas × clientes|Atividade|Lotes de desenho|Mensagens WS|Eco p95 / p99 / máx (ms)|Fase p95 / máx (ms)|HTTP p95 / p99 (ms)|CPU (% 1 núcleo)|RSS pico|WAL|Resultado|
|---|---|---:|---:|---:|---|---|---|---:|---:|---:|---|
|1|1 × 4|8 s|200|1.105|1,74 / 2,31 / 8,17|62,76 / 62,76|28,19 / 56,35|1,09%|56,1 MiB|2,97 MB|OK, 0 divergências|
|2|4 × 32|12 s|1.204|11.832|3,53 / 5,49 / 11,61|191,50 / 191,53|43,60 / 179,28|5,94%|56,1 MiB|4,14 MB|OK, 0 divergências|
|3|10 × 80|20 s|5.006|47.964|7,44 / 13,49 / 30,44|241,24 / 241,98|54,73 / 383,43|11,52%|60,8 MiB|4,14 MB|OK, 10/10 quadros e estados íntegros|

- O estágio 3 teve 80 WebSockets ativos, 80 mensagens de chat, 140 palpites errados e 5.006 lotes de desenho (25 lotes/s por sala) sem erros de protocolo, sem salas divergentes e com o quadro ressincronizado idêntico ao enviado em todas as 10 salas.
- **Referência P14:** 10 salas × 8 participantes por 15 min, eco p95 <250 ms e fase p95 <500 ms. O ensaio cumpriu os limites de latência por 20 s no maior estágio, mas **não executou os 15 min contínuos** nem monitoramento prolongado de memória/descritores; P14 permanece **parcial**.
- Observação operacional: a primeira tentativa de carga com todos os clientes em `127.0.0.1` recebeu `429` no limite de 30 entradas por minuto por IP (e o limite de 60 novas sessões/min por IP). Isso é coerente com a proteção antiabuso por IP, mas significa que, atrás de proxy reverso sem IP encaminhado confiável, todos os usuários compartilham esses limites. Não foi alterado nesta etapa por exigir decisão operacional/arquitetural.

## 5. Problemas encontrados e correções

### Aplicação (`revival/`)

Nenhum defeito funcional, de segurança, de concorrência ou de persistência da aplicação foi confirmado nesta campanha. Nenhuma alteração foi feita em `revival/`, no schema, nas migrações ou nas dependências.

### Instrumentação de validação

|Problema encontrado|Causa|Correção|Regressão/verificação|
|---|---|---|---|
|Era possível rodar o roteiro de navegador apenas em Chrome|Canal fixo `"chrome"` nos scripts|`REVIVAL_BROWSER` configurável em `validacao/funcional.py` e `validacao/navegador.py`|Execução completa em Chrome e Edge|
|Medição de CPU/memória da carga zerada ou só do launcher|`python.exe` do venv no Windows cria processo filho; saída decimal do PowerShell em locale com vírgula|`validacao/carga.py` passou a somar a árvore de processos via CIM e normalizar decimal; encerramento em árvore|Estágios 1–3 com CPU/RSS coerentes (1,09%–11,52%; 56–61 MiB)|
|Roteiro de compatibilidade lia perfil antes do carregamento assíncrono|Espera pelo `h1` genérico do bloco "Carregando perfil…"|Espera pelo botão `#edit` do perfil carregado|`compatibilidade.py` aprovado em Chrome e Edge|
|Carga inicial compartilhava um único IP e recebia 429 em massa|Limites de admissão/sessão por IP são por conexão TCP|Ensaio redesenhado com IPs loopback distintos por cliente virtual; limites por IP mantidos e testados à parte|3 estágios aprovados; achado operacional registrado sem mascarar o limite|
|Testes novos de segurança/concorrência/motor precisaram ajustar premissas de relógio e ordem de eventos|Sincronização de mensagens WS assíncronas|Asserções ajustadas para observar estados/eventos reais; nenhum teste antigo foi flexibilizado|Todos os 60 testes aprovados com `-W error`|

### Achados que não exigiram correção

- `join` limitado a 30/min por IP e sessões novas a 60/min por IP: comportamento de proteção; risco em proxy reverso documentado na seção 7.
- `saving` prolongado com disco indisponível mantém a sala pausada por integridade; já documentado na Etapa 6.
- Sem retomada de turno após queda completa do processo; decisão preservada e confirmada por teste.

## 6. Limitações do ambiente e riscos remanescentes

1. **P14 não completo:** ensaio contínuo de 15 min e monitoramento prolongado de memória/descritores não executados; apenas 20 s no pior estágio.
2. **Compatibilidade limitada:** Firefox não instalado, Safari indisponível; Chrome e Edge são ambos Chromium. Não houve dispositivo físico, toque real, zoom 200% ou leitor de tela.
3. **Rede/produção:** sem proxy TLS real, cookie Secure validado só por cabeçalho; limite por IP atrás de proxy compartilhado é o principal risco operacional de implantação.
4. **Falhas físicas:** corrupção, falha de gravação e caixa indisponível foram simuladas; queda de energia/erro físico de disco/WAL corrompido em produção não foram reproduzidos.
5. **Escopo funcional anterior:** amizades, recados, comentários, notificações/claim de casos, suspensão temporária, anulação via moderação, páginas editoriais dedicadas, sugestões em tempo real e SMTP externo permanecem fora do contrato implementado; não foram tratados como regressão desta etapa.
6. **Bloqueio de convidado:** o bloqueio por expulsão é vinculado ao principal da sessão; um convidado que descarte o cookie e crie nova sessão obtém novo principal. Para contas confirmadas o bloqueio é efetivo. Risco residual de abuso anônimo, sem correção nesta etapa para não alterar o modelo de dados/arquitetura.
7. **Cobertura P08:** exportação PNG e reabertura de cópia no editor não foram exercitadas em navegador automatizado nesta campanha.

## 7. Avaliação final

- **Testes automatizados:** 60 executados, 60 aprovados, 0 falhas, 0 erros, 148,640 s.
- **Navegador:** fluxo funcional completo aprovado em Chrome e Edge; 30 layouts aprovados nos dois; compatibilidade de teclado/modais/XSS/falha de ranking aprovada nos dois.
- **Carga:** 3 estágios progressivos aprovados até 80 WebSockets/10 salas por 20 s; latências muito abaixo das referências P14 nesse recorte.
- **Preservação:** banco principal intacto (`mtime_ns` e integridade), `Web archive` intacto (148 arquivos, 26.215.634 bytes), sem dados de teste no banco principal.
- **Estabilidade:** não há defeito bloqueante conhecido no escopo implementado. O sistema está **pronto para avaliação e para a Etapa 8 — Finalização**, condicionada à aceitação deste relatório e à autorização explícita; os riscos da seção 6 devem constar do guia final e, se desejado, o ensaio P14 contínuo e testes em Firefox/Safari podem ser agendados antes da publicação.

## 8. Adendo da Etapa 8 — Finalização

**P14 contínuo concluído** em 30/12/2026 (`validacao/p14.py`, dados em [resultados_p14.json](resultados_p14.json)): 900,02 s, 10 salas × 8 participantes (80 WebSockets), 585 rodadas, 70 partidas concluídas, 4.060 palpites corretos, 8.120 créditos sem duplicidade/erro, eco p95 **8,54 ms** (112.199 amostras), fase p95 **245,63 ms** (640 amostras), 120/120 quadros e 120/120 estados idênticos após ressincronização, 0 erros/desconexões inesperadas, CPU média 3,82% (pico 8,86% de um núcleo), RSS 57,87→62,80 MiB (pico 63,36; +1,88 MiB entre terços), handles 378→364, SQLite íntegro. P14 deixa de ser parcial.

**Demais pendências da Etapa 8:**

- **P03:** perfil/avatar/privacidade permanecem aprovados; amizades e recados continuam fora do contrato implementado (não são regressão).
- **P08:** exportação PNG (`desenho.png`) e reabertura da cópia salva com verificação de pixels foram acrescentadas ao roteiro de prática e aprovadas em Chrome e Edge; conflito de revisão de desenho livre continua inexistente no contrato (salvamento sempre cria nova versão).
- **P11:** falhas físicas de disco/energia seguem não reproduzidas; falhas simuladas, corrupção, backup/restauração e reinício permanecem aprovados.
- **Proxy reverso:** adicionado `REVIVAL_TRUSTED_PROXY` opcional (IP do proxy validado); somente conexão TCP vinda exatamente desse IP usa o último `X-Forwarded-For` válido. Sem configuração, cabeçalhos encaminhados continuam ignorados. Teste dedicado aprovado. Decisão e risco documentados em [STATUS_FINAL.md](../STATUS_FINAL.md).
- **Ajuste visual solicitado:** faixa/popup superior que abria `gartic.io` e link `Gartic.io` do rodapé removidos, com CSS correspondente. `navegador.py` confirmou 30 layouts em Chrome 159 e Edge 159 (home y=297, internas y=182; larguras preservadas); `compatibilidade.py` confirmou ausência de link `gartic.io`. Capturas antigas de `validacao/capturas/` permanecem históricas.
- **Suíte final:** após os ajustes posteriores, **67 testes aprovados** com `-W error` em 121,588 s (60 da Etapa 7 + proxy confiável + cadastro ativo sem confirmação de e-mail + 5 testes de `.env`/SMTP; `test_server` verifica ausência de propagandas/`gartic.io`/`Gartic.com.br` e presença do aviso legal no layout). A suíte também validou que contas legadas `pending` são ativadas no primeiro login.
- **Ajustes posteriores autorizados:** cadastro ativo sem confirmação de e-mail; remoção das propagandas externas (banner StopotS, imagem Gartic Phone, blocos “Notícias do acervo” e “Jogue também”, popup/`gartic.io`) e do copyright `Gartic.com.br`; aviso legal “Esse é um projeto independente e não tem ligação com o Gartic da onrizon.” no rodapé; `.env` na raiz lido automaticamente (UTF-8 com BOM suportado, ambiente com prioridade); `GARTIC_EMAIL=YES` com SMTP (`GARTIC_EMAIL_SMTP_SERVER/PORT/LOGIN/PASSWORD`), envio do link de recuperação por SMTP, privacidade/recuperação informando caixa de entrada (ou spam) do e-mail cadastrado, falha SMTP retornando 503 sem token ativo, modo local padrão. `funcional.py`, `navegador.py` (30 layouts) e `compatibilidade.py` (incluindo texto de privacidade e botão de recuperação no modo e-mail) foram reexecutados e aprovados em Chrome 159 e Edge 159.
- **Instalação limpa:** diretório temporário com `.venv` novo, instalação somente de `requirements.txt`, `pip check` limpo, teste real de `.env` (inclusive BOM) com servidor 0.6.0 e `/api/v1/session` retornando `"email": true`, páginas/API 200, cadastro/login imediato, aviso legal no layout, backup/restauração íntegros e **67 testes aprovados** em 147,688 s; diretório temporário removido.
- **Banco principal e `Web archive`:** o `Web archive` permaneceu intacto (148 arquivos, 26.215.634 bytes); o banco principal permanece íntegro (schema 2, 26 tabelas, 780 termos, `integrity_check=ok`, FKs 0) e não recebeu dados das campanhas de teste; atividade normal de servidor local em execução pelo operador pode gerar WAL sem alterar o schema. Nenhum processo dos ensaios ficou órfão.

Estado consolidado, decisões operacionais, riscos e parecer final em [STATUS_FINAL.md](../STATUS_FINAL.md).

## 9. Adendo 0.7 — recursos sociais, privacidade e administração

**Data:** 31/12/2026. **Escopo:** validação incremental da versão 0.7.0, somente com bancos/caixas/portas temporários; nenhum dado no banco principal e nenhum arquivo de `Web archive` alterado.

### 9.1 Suíte automatizada

Comando executado na raiz:

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -p "test_*.py"
```

Resultado: **81 testes aprovados, 0 falhas, 0 erros**.

| Arquivo | Testes | Novidades / cobertura |
|---|---:|---|
| `tests/test_social_stage9.py` | 6 | Ciclo de amizade, recusa/cancelamento, solicitações concorrentes, presença WebSocket/desconexão em tempo real, privacidade/follow em sala pública/privada/cheia/oculta, bloqueios simétricos sem vazamento, curtidas duplicadas/concorrentes, comentários XSS/paginação/limites, destaques 7 dias e anti-manipulação, DMs tempo real/isolamento/privacidade/paginação/persistência após reinício, privacidade de perfil/atividades/publicações |
| `tests/test_system_messages.py` | 2 | Conta reservada SISTEMA (seed, hash inutilizável, privacidade restritiva, bloqueio de cadastro/login/reset/convite/bloqueio/amizade/promoção/sanção, ocultação em buscas/estatísticas) e mensagens automáticas reais em tempo real/persistidas para decisões de denúncia (rejeitada, aceita/resolvida, publicação ocultada/restaurada, comentário removido/restaurado, suspensão/reativação, fluxo legado; sem mensagem para sugestões) |
| `tests/test_admin_stage9.py` | 6 | Gate de setup, páginas legais, validação/CSRF, setup concorrente (1×200, 4×409), não reabertura, proteção de `/admin/` e APIs, sanções/reativação/histórico/auditoria/persistência, moderação de posts/comentários, evidência de DM somente por caso + auditoria de acesso, ausência de listagem administrativa de DMs, promoção/remoção de moderador com permissão/CSRF/auditoria, upgrade 003→004 com dados preservados e backfill de privacidade |
| Arquivos anteriores | 67 | Regressão completa adaptada ao setup obrigatório (o primeiro administrador é criado via API de setup em cada banco temporário; nenhuma autorização de produção foi relaxada); expectativas de schema atualizadas para 4/32 tabelas e contagem de usuários ajustada para excluir a conta administrativa de teste quando aplicável |

### 9.2 Navegadores reais

- `validacao/social_0_7.py` — **Chrome: aprovado; Edge: aprovado**. Contextos de navegador independentes com sessões reais; cobre setup inicial pela interface, acesso/negativa ao painel, cadastro/login de duas contas, amigos/busca/solicitação/aceite, presença online/offline sem recarregar, DMs em tempo real, curtidas/comentários com payload XSS (sem execução), Destaques da Semana na home, denúncia de comentário, painel administrativo (remover comentário, auditoria, suspender/reativar usuário, promover/remover moderador), mensagem automática do SISTEMA visível na conversa, privacidade refletindo em outro navegador e páginas `/termos/` e `/privacidade/`.
- `validacao/funcional.py` — **Chrome: aprovado** (fluxo completo anterior + setup administrativo no servidor temporário): cadastro/login, Canvas/balde/desfazer/refazer, PNG/JPEG, dois navegadores, partida, reconexão, chat, pontos, perfil, salas, denúncia, moderação, revisão de desenhos, recuperação oculta sem e-mail, logout e sincronização entre abas.
- `validacao/compatibilidade.py` — **Chrome e Edge: aprovado**, incluindo teclado, modais, validação, XSS, falha do ranking, aviso legal, ausência de propagandas/links antigos e modo `GARTIC_EMAIL=YES`.
- Todos os scripts de navegador usam servidor/banco/caixa/porta temporários e criam o primeiro administrador via API/HTTP de setup.

### 9.3 Persistência, integridade e preservação

- Upgrade de banco v3 com dados legados (amizade aceita, desenho, publicação, comentário) para v4 preservou as linhas, preencheu `user_privacy`, criou as novas tabelas e passou em `PRAGMA foreign_key_check`/`integrity_check`.
- Reinício com o mesmo arquivo SQLite preservou DMs, amizades, sanções, auditoria e dados de partida/ranking.
- Testes concorrentes confirmaram uma única conta administrativa no setup e uma única solicitação pendente em pedidos simultâneos; curtidas concorrentes não inflaram contagem.
- `Web archive`: 148 arquivos, 26.215.634 bytes, hash agregado SHA-256 `da06b12179b6b21718c35c0164f37b78b4afc3b015e9dee7044f6b3cc9124c04`, inalterado.
- Banco principal não contaminado; a migração 005 (conta reservada SISTEMA) será aplicada com backup automático no próximo reinício do servidor local (o banco estava em schema 4).

### 9.4 Problemas encontrados/corrigidos e limites

- Corrigidos: redirecionamento `HTTPFound` no middleware de erros; `users.createdAt` nas consultas administrativas (usar `principals.createdAt`); formulário de DM em conversa vazia; handler `run(...)()` em amigos; contagem de comentários nos Destaques; ajuste de limites de comentários/DM/curtidas para compatibilidade com paginação legítima; expectativas de schema/contagens adaptadas à conta reservada SISTEMA.
- Limitações registradas no relatório 0.7: DMs sem E2E, presença dependente de WebSocket ativo, sem exclusão automática de conta/DMs, limites locais ao processo, sem Web Push, multiple-instance não suportado, Firefox/Safari não testados, produção atrás de proxy TLS não validada nesta etapa.

## 10. Ciclo 0.8.0 — editor 2.0, replays, espectador e gamificação

Comando executado na raiz:

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -p "test_*.py"
```

Resultado: **93 testes aprovados, 0 falhas, 0 erros**, com `-W error`. Todos usam bancos temporários; o banco principal e `Web archive/` não foram tocados.

| Arquivo | Testes | Novidades / cobertura |
|---|---:|---|
| `tests/test_stage08_editor_replay.py` | 4 | Paleta persistente/validação/isolamento; operações mistas de camada/forma/cor hex; replay determinístico comparado ao quadro salvo; autor/privacidade; compartilhamento/revogação/troca de token/persistência após reinício; replay interrompido parcial e bloqueio de compartilhamento |
| `tests/test_stage08_spectator.py` | 2 | Sala pública cheia sem ocupar vaga, privada/ausente recusada, bloqueios, limite de 20, isolamento da palavra secreta, recusa de comandos no servidor, reconexão direta bloqueada, pós-partida com sala cheia/vaga e sem promoção no meio da rodada, conquistas disparadas no fechamento real |
| `tests/test_stage08_gamification.py` | 2 | Desbloqueio por eventos reais, notificação social, perfil/catálogo, idempotência/concorrência, thresholds, temporadas semanais/mensais, empates, filtro, exclusões, fechamento/histórico, concorrência e persistência após reinício, ausência de rota de escrita |
| `tests/test_stage08_admin_cache.py` | 4 | Cache ETag/Last-Modified/304/fingerprint/MIME/`no-store`; backups CRUD/download/auditoria; permissão `canRestore` com concessão/revogação; validação/traversal/corrupção/schema; restauração com segurança e auditoria; rollback após falha simulada; backup concorrente; upgrade v5→v6 com dados preservados |
| Arquivos anteriores | 81 | Regressão completa 0.6/0.7 adaptada ao schema 6 e às contagens excluindo `SISTEMA` |

Navegadores: `validacao/versao_0_8.py` aprovado em Chrome e Edge; `validacao/funcional.py` aprovado em Chrome; `validacao/compatibilidade.py` aprovado em Chrome e Edge; `validacao/social_0_7.py` aprovado em Chrome. Limitações e detalhes completos em [RELATORIO_0_8.md](../RELATORIO_0_8.md).

## 11. Ciclo 0.8.1 — contexto completo das denúncias

Resultado: **97 testes aprovados, 0 falhas, 0 erros**, com `-W error`, em **280,519 s**. Novo `tests/test_stage08_1_report_context.py` (4 testes) cobre evidências imutáveis e contexto limitado de DM, comentário, publicação, mensagem de sala, usuário e sala; edição/exclusão/restauração sem alterar a cópia; separação da justificativa; estados `Disponível/Editado/Excluído/Indisponível`; denúncias legadas v1 e antigas sem evidência; permissões; auditoria; triggers de imutabilidade; e upgrade v6→v7. Os 93 testes anteriores foram adaptados ao schema 7. Navegadores: `validacao/denuncias_0_8_1.py` em Chrome e Edge; `social_0_7.py` e `versao_0_8.py` em Chrome e Edge; `funcional.py` em Chrome; `compatibilidade.py` em Chrome e Edge. Detalhes/limitações em [RELATORIO_0_8_1.md](../RELATORIO_0_8_1.md).
