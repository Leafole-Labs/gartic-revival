# Etapa 6 • integração

> **Atualização 0.8.0:** o ciclo 0.8 preservou a integração monolítica descrita neste documento e acrescentou editor 2.0 (camadas/formas/paleta), replays estruturados e compartilhamento, modo espectador isolado no servidor, conquistas e temporadas persistentes, reconexão automática com backoff/jitter, cache estático com ETag/fingerprint e backup/restauração administrativa com `canRestore`. Rotas, regras e limites estão em [FUNCIONALIDADES.md](FUNCIONALIDADES.md) (Contrato 0.8) e o relatório completo em [RELATORIO_0_8.md](RELATORIO_0_8.md).
>
> **Atualização 0.8.1:** o ciclo 0.8.1 preservou os fluxos existentes e ampliou o painel administrativo com `CONTEÚDO DENUNCIADO` separado da justificativa, evidências imutáveis capturadas na transação da denúncia para DM/comentário/publicação/mensagem de sala/usuário/sala, estados `Disponível/Editado/Excluído/Indisponível`, contexto limitado de conversa (2 anteriores/2 posteriores), análise/contexto auditados e migração `007.sql` (schema 7). Detalhes em [FUNCIONALIDADES.md](FUNCIONALIDADES.md) (Contrato 0.8.1) e [RELATORIO_0_8_1.md](RELATORIO_0_8_1.md).

## 1. Diagnóstico inicial

A revisão abrangeu as especificações, o contrato efetivamente entregue na etapa 5, os módulos Python, as páginas e os testes existentes. As regras de jogo e decisões de operação continuam classificadas como R.

|Caminho|Dependência observada|Risco ou lacuna inicial|
|---|---|---|
|Conta|client → session, me → auth, accounts → principals, users, user_sessions|O estado do menu era carregado uma vez. A revogação em outra aba mantinha conteúdo e comandos antigos. O erro de um modal substituía o formulário inteiro.|
|Sala|lobby → rooms → room_members → Match.players|O vínculo com o identificador da conta permitia que outra sessão da mesma conta assumisse o assento. Em caso de saída, a reserva podia permanecer até expirar. A interface não oferecia um caminho claro para voltar à sala após navegar.|
|Partida|game, paint → websocket → engine → game_rounds, guesses, drawings, scores|Uma sala sem jogadores não recebe ticks, podendo ficar presa no resultado final. O navegador não reagia a lacunas de versão e deixava controles ativos ao cair. Os eventos e campos exigem validação consistente, inclusive durante reconexão.|
|Comunidade|identity, gallery → community → consultas de resultados, posts e cases|A interface usava 20 resultados como sinal de próxima página, a moderação não percorria a fila inteira e a página de perfil não oferecia contexto suficiente sobre partidas privadas do próprio participante.|
|Operação|Settings → SQLite, backup, caixa de entrega, logs|A caixa dependia do diretório corrente. O ambiente herdado podia direcionar testes à caixa de entrega normal. Faltava uma referência operacional Linux.|
|Recuperação|database._open → reconciliação de rodadas e assentos|O banco registra resultados confirmados. O protocolo não registra todos os traços nem o relógio monotônico do turno aberto. Retomar esse turno após perda do processo implicaria reconstruir fatos ausentes.|

A decisão inicial foi conservar o monólito, as tabelas existentes e a regra de ranking. Salas criadas devem constar do histórico, mas somente salas padrão elegíveis geram pontos globais. O plano de verificação usa clientes HTTP e WebSocket independentes, Chrome, encerramento abrupto de um processo filho e restauração para outro arquivo. Todos os dados de teste ficam em diretórios temporários.

## 2. Problemas encontrados e correções realizadas

|Área|Problema encontrado|Correção e verificação|
|---|---|---|
|Conta e sessão|Estado de login envelhecido em abas; revogação externa não refletia na interface; formulários em modal perdiam o conteúdo ao falhar|`client.js` confere `/me` ao voltar à aba e periodicamente para contas, sincroniza abas com `BroadcastChannel` e recarrega em 401; `submit` mantém o formulário e mostra erro inline em diálogo. Verificado em `test_account`, `test_duplicates_throttle_and_token_expiry` e no teste de navegador (logout em outra aba).|
|Conta e sessão|Outra sessão da mesma conta podia assumir o assento já ocupado; logout/revogação não liberava a cadeira|`Player.session_key` guarda o digest da sessão; `Match.admitted` exige a mesma sessão; `Services.disconnect` remove apenas o assento da sessão encerrada, sem tocar em partidas com gravação pendente. Verificado em `test_private_room_belongs_to_admitted_session`, `test_logout_disconnects` e no teste de navegador.|
|Conta e sessão|Usuário desativado, senha redefinida ou trocada mantinha sockets e comandos antigos|Revogação de sessões em transação, fechamento dos sockets e nova verificação no monitor WebSocket a cada 10 s. `PATCH /me` revoga sessões ao trocar senha. Verificado em `test_account`, `test_mural` e no roteiro de recuperação do navegador.|
|Salas|Reserva inicial podia ficar presa se o jogador não conectasse; saída durante estados diferentes não era tratada de forma uniforme|Reserva de 10 s verificada pelo tick; timeout de 30 s após queda; saída/kick/logout removem o jogador sob trava da partida e atualizam `room_members`. Verificado em `test_guest_timeout_and_spectator` e `test_scenario_c`.|
|Salas|Edição de sala podia deixar uma partida antiga em memória; configurações precisavam chegar ao motor|Edição exige sala vazia, ocorre sob a mesma trava de admissão e descarta o `Match` anterior; o `Match` usa o snapshot da sala (`themes`, `difficulty`, `toolkit`, `target`, `drawSec`, `intervalSec`, `capacity`, `visibility`). Verificado em `test_rooms` e no roteiro de navegador (sala básica, meta 50, 5 segundos de intervalo).|
|Salas|Sala privada aparecia na listagem de terceiros ou expunha hash; terceiro conseguia entrar sem senha|Listagem filtra privadas por dono/moderação; hash nunca sai da consulta; entrada valida senha Argon2id e capacidade sob transação; bloqueio de kick por 10 min. Verificado em `test_rooms`, `test_private_room_belongs_to_admitted_session` e `test_scenario_c`.|
|Salas|Último jogador a sair podia deixar partida aberta ou sala presa em resultado|`Match.remove` aborta partida com menos de dois jogadores ativos, cancela rodada aberta, limpa quadro/chat e volta a `waiting`; sala vazia pode ser reutilizada. Verificado em `test_scenario_c` e no inspetor de estado após queda.|
|Partida/WebSocket|Cliente não reagia a lacuna de versão; após queda mantinha controles ativos|`game.js` descarta e fecha a conexão em lacuna (`4001`), limpa estado enquanto desconectado, reconecta com espera progressiva e recebe snapshot completo do servidor ao reatar. Verificado no teste de navegador (recarga do adivinhador com pixels preservados) e em `test_multiplayer`.|
|Partida/WebSocket|Eventos fora do papel, campos extras, coordenadas inválidas, placar manipulado e comandos repetidos|Validação estrita de campos por tipo de comando, sequência crescente, cache de recibos por conexão, limites de taxa, coordenadas 0–639/0–479, cores 0–19, larguras permitidas e limites de 500 traços/20 mil pontos/512 KiB. Verificado em `test_multiplayer` e `test_scenario_e`.|
|Partida/WebSocket|Falha de gravação no fechamento do turno podia perder resultado ou revelar segredo durante pausa|Transação única grava respostas, créditos e desenho; em erro operacional o lote fica em `pending` e a sala vai a `saving` sem revelar a palavra, com nova tentativa a cada 5 s; sair/editar/arquivar ficam bloqueados enquanto há pendência. Verificado em `test_multiplayer` com falha simulada.|
|Partida/WebSocket|`sync` sem o campo `csrf` provocava exceção não tratada no handshake|`websocket.py` passou a usar `hello.get("csrf")`; o handshake sem CSRF fecha com `1008`. Verificado em `test_scenario_e`.|
|Partida/WebSocket|Vitória podia recair sobre jogador ativo com zero acertos quando os acertos eram só de quem abandonou|`Match.best` considera apenas jogadores ativos e exige ao menos um acerto ativo. Verificado pela suíte de partida.|
|Comunidade|Paginação usava heurística de 20 linhas; moderação não percorria a fila inteira; perfil público não distinguia privadas do próprio histórico|Todas as listas consultam 21 linhas e derivam `hasMore`/`page`; moderação ganhou paginação; perfil próprio vê histórico completo e o de terceiro só mostra partidas públicas; ranking tem pager e filtro coerente. Verificado em `test_pagination_boundary`, `test_restart_real_portal_and_moderator`, `test_scenario_b` e no navegador.|
|Comunidade|Denúncia de usuário inexistente podia ser aceita até a restrição de chave estrangeira|`POST /cases` valida que `targetUser` existe e está ativo (404 quando não); mantém validação de vínculo para mensagem, post e sala privada. Verificado em `test_scenario_b` e `test_scenario_e`.|
|Comunidade|“Último vencedor” do ranking ignorava período e tema selecionados|A consulta passou a aplicar `endedAt` do período e `rankedCategory` do tema, mantendo a coerência com a tabela. Verificado em `test_scenario_a` e na suíte.|
|Operação|Caixa local dependia do diretório corrente; testes podiam escrever na caixa normal; mensagens de CLI eram tracebacks|Caminho da caixa passou a ser derivado da raiz do projeto/configuração; `REVIVAL_MAILBOX` e `REVIVAL_DB` de teste sempre apontam para temporários; CLI imprime erro claro para configuração, backup e restauração; `copy_verified` remove destino parcial em falha. `.env.example` e README documentam Linux, permissões, logs e proxy. Verificado por execução de backup/restauração e por configuração inválida.|
|Visual/validação|Script `navegador.py` lia o diálogo antes de o Info Sala assíncrono abrir|Validação passou a aguardar o diálogo e o texto esperado; sem alteração de layout ou identidade visual. 30 combinações de largura e rota aprovadas.|

## 3. Fluxos completos verificados

|Fluxo|Percussão verificada|Evidência|
|---|---|---|
|Conta|Cadastro → caixa local → confirmação (e repetição recusada) → login (maiúsculas/minúsculas) → perfil → edição de nome/avatar → logout → nova sessão anônima; recuperação de senha, expiração, revogação, páginas protegidas e persistência|`test_account`, `test_duplicates_throttle_and_token_expiry`, `test_mural`, `test_restart_real_portal_and_moderator`, `test_recovery`; navegador: cadastro, confirmação, perfil, avatar, recuperação, abas sincronizadas.|
|Salas|Listagem real → filtro por nome/tema → Info Sala → criação → edição → link → senha errada/correta → entrada → ocupação → saída → sala vazia reutilizada → arquivamento|`test_rooms`, `test_private_room_belongs_to_admitted_session`, `test_scenario_a`, `test_scenario_c`; navegador: criação/edição de sala, filtros, senha e Info Sala.|
|Multiplayer|Dois clientes independentes → espera → preparação → contagem → desenhista → traço sincronizado → chat → palpite → pontuação → intervalo → troca de desenhista → rodadas → resultado → espera; espectador, reconexão, queda, timeout, kick e fim de partida|`test_guest_timeout_and_spectator`, `test_multiplayer`, `test_scenario_a`, `test_scenario_c`, `test_scenario_e`, `test_recovery`; navegador: dois perfis, pixels do Canvas antes/depois de recarregar, chat, pontos, 5 turnos reais.|
|Comunidade|Perfil próprio/público → avatar → desenho livre → publicação → busca por nick e por título sem acento → mural livre/jogo → denúncia → moderação (ocultar/resolver) → retirada e republicação → contato anônimo|`test_mural`, `test_withdraw_and_pagination`, `test_pagination_boundary`, `test_public_read_and_write_permissions`, `test_scenario_b`; navegador: busca, denúncia, fila de moderação, contato e mural.|
|Persistência|Processo filho conclui partida classificada → ranking/histórico/post/moderador permanecem após nova inicialização → partida em andamento vira `interrupted` → backup restaurado em arquivo novo mantém totais|`test_recovery`, `test_restart_real_portal_and_moderator`, `test_schema_and_restart`, `test_backup_restore`; banco principal do projeto não foi tocado.|
|Visual|Home, Sobre, Contato, Destaques e Cadastro em 360, 768, 800, 1024, 1066 e 1366 px; navegação, menus, modais, validação local, Info Sala, diagnóstico WebSocket; fluxo funcional completo em Chrome|`validacao/funcional.py` (todas as etapas OK), `validacao/navegador.py` (30 layouts OK e diagnóstico OK); capturas em `validacao/capturas` e `data/visual/integracao` (desenho, resposta e resultado).|

## 4. Alterações arquiteturais e no banco

- Monólito e divisão por módulos de `revival/` preservados. Nenhum serviço externo obrigatório foi introduzido; Pillow, Argon2id, aiohttp, SQLite e JavaScript nativo continuam as únicas dependências.
- WebSocket continua como transporte de projeções; o motor e o SQLite continuam sendo a autoridade do estado. O cliente reaplica operações autorizadas no Canvas e recebe snapshot completo em reconexão.
- Nenhuma migração ou alteração de schema foi criada. O banco permanece no schema 2 com 26 tabelas, 780 termos e as mesmas restrições; `Web archive` não foi modificado.
- A versão do aplicativo passou a `0.6.0`. Foram acrescentados `tests/test_integration.py`, o relatório de integração e ajustes de documentação operacional. `validacao/navegador.py` apenas ganhou espera explícita pelo diálogo assíncrono.
- O banco principal `data/revival.sqlite3` manteve tamanho, data de modificação e integridade; não recebeu usuários, partidas ou dados fictícios. Todos os testes usam bancos, caixas e portas temporárias.

## 5. Testes de integração

Comando executado com `-W error`:

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -v
```

Resultado: **36 testes aprovados** (8 de banco, 11 de funcionalidades, 4 de integração, 1 de recuperação de processo e 12 de servidor). Os testes novos em `tests/test_integration.py` atravessam vários módulos com clientes HTTP e WebSocket independentes e relógio do motor controlado:

|Cenário|Teste|O que atravessa e verifica|
|---|---|---|
|A — Novo jogador|`test_scenario_a_new_player_room_match_and_history`|Cadastro, confirmação pela caixa local, tentativa de login pendente, login, criação de sala, partida com dois clientes, resultados e histórico em sala criada sem créditos globais; depois sala padrão elegível, ranking, perfil e logout.|
|B — Comunidade|`test_scenario_b_community_profile_post_search_report_moderation`|Login, edição de perfil (nome privado), avatar, desenho livre, publicação, busca sem acento, permissão de terceiro, denúncia, moderação com ocultação, contato, retirada e republicação, ações persistidas e integridade referencial.|
|C — Multiplayer/salas|`test_scenario_c_private_room_settings_kick_and_empty_room`|Sala privada, senha, capacidade, configuração de ferramentas básicas, WebSocket, erro de ferramenta não permitida, traço compartilhado, palpite, pontuação, kick com bloqueio, expiração do bloqueio, aborto por saída, sala vazia reutilizada e ausência de ranking em sala criada.|
|D — Persistência|`test_recovery.Recovery.test_completed_then_crash_and_restore`|Processo filho real: cadastro, confirmação, partida classificada até o resultado, ranking e histórico, publicação, backup, queda abrupta durante novo turno, reinicialização, sala liberada, estado `interrupted`, integridade de FKs e restauração de backup em arquivo novo.|
|E — Segurança|`test_scenario_e_security_invalid_commands_and_access`|Handshake WebSocket sem CSRF, cargo anônimo negado, campos extras e placar manipulado, comando de desenhista por adivinhador, cor fora da faixa, rodada errada, vínculo de denúncia, permissões de kick/saída/moderação e revogação de sessão durante partida com fechamento do socket e liberação do assento.|

Além disso, `tests/test_features.py` cobre reconexão, espectador, timeout, falha de gravação com pausa `saving`, duplicidade, limites de taxa, última vaga concorrente, paginação, promoção local de moderador e reinício em porta real; `tests/test_server.py` cobre handshake, heartbeat, quadros inválidos, limites, desligamento e cookies `Secure`; `tests/test_database.py` cobre schema, migração, checksum, rollback, trava, escritor serial, sessões, backup e restauração.

## 6. Testes realizados no navegador

- Ambiente: Windows, Python 3.12.10 (aplicação em `.venv`), SQLite 3.49.1, Google Chrome 159.0.8154.113, Playwright fornecido pelo Python de validação da máquina. Nenhum dado de teste foi gravado no banco principal.
- `validacao/funcional.py` abriu servidor temporário e dois contextos independentes do Chrome. Saídas observadas: **Cadastro, login, desenho livre e publicação OK**; **Dois navegadores, quadro, reconexão, chat e pontos OK**; **Perfil, avatar, criação, edição, filtros e senha de sala OK**; **Busca, denúncia, permissão, contato e moderação OK**; **Sala privada, turnos, resultado, histórico privado e exclusão do ranking OK (5 turnos)**; **Recuperação, login, logout e sincronização entre abas OK**. O único `HTTP 403` registrado foi o da senha errada proposital na sala privada. Pixels do Canvas foram conferidos antes e depois da recarga; a palavra não apareceu no palpite do adivinhador; a sessão revogada fechou a outra aba.
- `validacao/navegador.py` foi executado contra servidor temporário e confirmou **30 layouts OK** (5 rotas × 6 larguras), sem rolagem horizontal, e **Portal e diagnóstico OK**. As medidas de grade continuam as da Etapa 4 (home 666×172 em x=175, internas 257×340 em x=926, coluna lateral 306 px).
- A identidade visual histórica foi preservada: nenhum CSS de layout foi modernizado nesta etapa; apenas foram ajustados estados funcionais já existentes em `blocks.css` no escopo da integração.

## 7. Limitações restantes e comportamento após queda

- **Não há retomada de turno após perda completa do processo.** O protocolo não persiste cada traço nem o relógio monotônico do turno aberto; reconstruir esse estado a partir do banco poderia atribuir pontos ou palavras divergentes. Na inicialização seguinte o servidor marca partidas `running` como `interrupted`, cancela rodadas `open` com motivo `abort`, encerra assentos com motivo `restart` e devolve convidados a anônimos. Resultados já confirmados, créditos, desenhos de rodadas encerradas, ranking, murais, casos e contas são preservados. Um backup restaurado contém o mesmo compromisso transacional.
- Uma sala em `saving` com disco indisponível por tempo prolongado permanece pausada e repete a gravação a cada 5 s; sair, editar e arquivar ficam bloqueados até a gravação concluir, por integridade dos resultados.
- O limite de taxa por IP usa o endereço TCP da conexão. Atrás de proxy reverso local sem configuração de IP confiável, todos os clientes compartilham o IP do proxy; revisar limites/proxy antes de exposição pública.
- Não foram executados nesta etapa: matriz completa P01–P14, ensaio de carga P14 (10 salas × 8 participantes por 15 min), ensaios de disco físico, TLS real com proxy, Firefox/Safari/Edge e dispositivo físico. Não há SMTP externo, retenção global configurável, idempotência HTTP geral, comentários, amizades, recados ou editoria ampliada; permanecem como escopo futuro documentado em [FUNCIONALIDADES.md](FUNCIONALIDADES.md) e [ROADMAP.md](ROADMAP.md).
- As Etapas 7 e 8 foram concluídas posteriormente, com ajustes autorizados de cadastro sem confirmação de e-mail, remoção de propagandas externas, aviso legal no rodapé, `.env` automático e recuperação por SMTP opcional (`GARTIC_EMAIL=YES`); consulte [TESTES_COMPLETOS.md](validacao/TESTES_COMPLETOS.md) e [STATUS_FINAL.md](STATUS_FINAL.md).

## 8. Execução e operação atualizadas

- **Windows (PowerShell), na raiz:** `.\.venv\Scripts\python -m pip install -r requirements.txt` (se necessário) e `.\.venv\Scripts\python -m revival`; abrir `http://127.0.0.1:8080/`. Diagnóstico em `/diagnostico/`. Testes com `.\.venv\Scripts\python -W error -m unittest discover -s tests -v`.
- **Linux:** criar `.venv` com `python3.12 -m venv .venv`, instalar `requirements.txt` e executar `.venv/bin/python -m revival` como usuário dedicado. Em produção definir `REVIVAL_ENV=production`, `REVIVAL_ORIGIN=https://...` (sem barra final, com `Host`/`Origin` preservados pelo proxy e WebSocket encaminhado), `REVIVAL_DB` e `REVIVAL_MAILBOX` em diretório privado. O processo aplica `umask 077`; banco, backups e caixa ficam com permissões restritas. O `.env` na raiz do projeto é lido automaticamente quando existe (variáveis de ambiente têm prioridade); em produção pode-se usar `.env` restrito ou `EnvironmentFile` do systemd. Veja `.env.example` (`GARTIC_EMAIL=YES` habilita SMTP opcional).
- **Links de conta:** ler o arquivo mais recente em `data/mailbox` (ou `REVIVAL_MAILBOX`); a primeira linha é o destinatário e a segunda o link. A caixa não é servida pelo portal.
- **Moderador local:** parar o servidor, executar `.\.venv\Scripts\python -m revival moderator Nick` (ou `.venv/bin/python`), reiniciar e entrar na conta. Não há senha administrativa padrão.
- **Backup e restauração:** `.\.venv\Scripts\python -m revival backup` grava em `backups/` ao lado do banco; `.\.venv\Scripts\python -m revival restore <backup> <novo-arquivo>`, depois iniciar com `REVIVAL_DB` apontando para o arquivo novo. Mensagens de erro de configuração/backup/restauração são apresentadas sem traceback.
- **Limpeza e manutenção:** tokens expirados/consumidos, sessões vencidas/revogadas, recibos, sessões anônimas sem vínculo, mensagens antigas sem denúncia e palpites errados antigos são limpos na inicialização e diariamente; arquivos correspondentes da caixa são removidos.

## 9. Integração 0.7 — recursos sociais, privacidade e administração

A integração 0.7 foi feita sem novo processo ou serviço: o mesmo monólito aiohttp atende HTTP, WebSocket e SQLite. Foram conectados os seguintes fluxos ponta a ponta:

1. **Setup → portal/admin:** `routes.home_page` decide pela existência de moderador; `api.endpoint` bloqueia APIs antes do setup (exceto setup/sessão/disponibilidade/saúde/diagnóstico). O setup usa o mesmo Argon2id, sessão e cookies do login; a sessão administrativa criada acessa `/admin/` e as APIs `admin/*` com `role='moderator'` verificado no servidor. O middleware de erros foi corrigido para preservar `HTTPFound` (sem isso o redirecionamento para `/` era transformado em JSON 302 inválido).
2. **Contas → social:** cadastro cria linha padrão em `user_privacy`; login/perfil/`/me` consultam privacidade; contas legadas recebem backfill pela migração. Usuários suspensos/desativados não autenticam; suspensão revoga sessões/tokens e derruba sockets via `Services.revoke_connections`.
3. **WebSocket → presença/DMs:** o handshake aceita `sync` sem `room`; essas conexões entram em `Services.social_clients` e recebem apenas eventos `social`, enquanto sockets de partida continuam isolados. `online_users()` cruza sockets com sessões válidas. `notify_presence()` avisa amigos aceitos em conexão/desconexão de sockets e em `rooms.join`/`Match.remove`; `notify_social()` entrega DMs/amigos/comentários às sessões da conta. O frontend mantém a conexão social e atualiza amigos/badges/conversas sem recarregar.
4. **Comunidade/privacidade:** `GET /users`, `/posts`, `/drawings`, curtidas, comentários, destaques, perfil e follow aplicam privacidade/bloqueio no servidor; não apenas na interface. Likes usam PK única e transação no escritor; comentários validam tamanho/frequência e o frontend escapa HTML (CSP sem inline). Destaques consultam curtidas reais e excluem curtidas próprias/repetidas do score.
5. **DMs/reportes/admin:** DMs são persistidas em tabela própria; abrir conversa marca leitura; `POST /messages/{uid}` valida bloqueio/privacidade/destinatário e notifica só o destinatário. Denúncia de DM/comentário cria `cases` + snapshot `report_evidence` na mesma transação; a fila de casos não inclui o corpo da DM. Apenas `/admin/reports/{id}/evidence` devolve a evidência e registra `view_evidence` em `admin_audit`. A moderação pode ocultar/restaurar post, remover/restaurar comentário, suspender/reativar usuário, promover outra conta ativa a moderador/remover a administração de outro moderador (sem autodemissão) e encerrar caso com justificativa; tudo registra auditoria.
6. **Legal/interface:** `/termos/` e `/privacidade/` são HTML real servido por `routes`, com CSS compartilhado e links no rodapé; modal de privacidade continua disponível como resumo dinâmico. A interface mantém a identidade visual existente, adiciona apenas componentes internos (amigos, mensagens, privacidade, admin) e não cria dependências novas.
7. **Migração/persistência:** `004.sql` e `005.sql` foram validadas em banco temporário vindo da versão 3 com amizade/desenho/publicação/comentário; dados preservados, privacidade preenchida, conta `SISTEMA` criada com privacidade restritiva, FKs íntegras. Reinícios com o mesmo SQLite confirmaram persistência de DMs (inclusive mensagens do SISTEMA), amizades, sanções e auditoria.
8. **Mensagens do SISTEMA:** resoluções/rejeições/outras ações de casos `report` (nas rotas admin e legado) inserem DM do `SISTEMA` ao autor da denúncia na mesma transação e notificam via WebSocket social; não há envio para contato/sugestão/disputa nem resposta à conta reservada.

### Verificações 0.7

- `tests/test_social_stage9.py` (6 testes), `tests/test_admin_stage9.py` (6 testes) e `tests/test_system_messages.py` (2 testes) somados à suíte anterior: 81 testes aprovados com `-W error`.
- `validacao/social_0_7.py` com Playwright em Chrome e Edge: setup pela UI, admin, amigos/presença em tempo real, DMs, curtidas/comentários XSS, destaques, denúncia/moderação, sanção/reativação, promoção/remoção de moderador, mensagem automática do SISTEMA após a decisão da denúncia, privacidade e legal.
- `validacao/funcional.py` (Chrome) e `validacao/compatibilidade.py` (Chrome/Edge e modo e-mail) reaprovados após adapter os scripts para criar o administrador inicial no banco temporário.
- Nenhum arquivo de `Web archive` foi alterado; banco principal não recebeu dados de teste.

### Problemas encontrados durante a integração 0.7

- Redirecionamentos `HTTPFound` convertidos incorretamente pelo middleware de erros: corrigido.
- `users.createdAt` inexistente em consultas administrativas (a coluna é em `principals`): corrigido.
- Tela de conversa vazia não mostrava o formulário de mensagem por retorno antecipado de renderização: corrigido.
- `run(...)()` indevido no handler de ações de amigos no frontend: corrigido.
- Destaques sem contagem de comentários para o modal: acrescentado.
- Limites de frequência ajustados para permitir paginação legítima de 20+ itens sem remover proteção contra abuso.
- Testes/scripts legados adaptados ao setup obrigatório sem enfraquecer autenticação/autorização.
