# Re:Art • portal local 0.8.1

Etapas 6, 7, 8 e os ciclos 0.7, 0.8 e 0.8.1 concluídos. Contas, salas, partidas, perfis, desenhos, ranking, murais, denúncias com contexto/evidências, moderação, contato e exportação de dados pessoais integrados em um único monólito local com SQLite. Consulte o [contrato funcional](FUNCIONALIDADES.md), a [arquitetura](ARQUITETURA.md), o [modelo de dados](DATABASE.md), o [motor do jogo](GAME_ENGINE.md) e a [especificação de interface](UI_SPEC.md).

Para jogar agora, escolha a mesma sala em uma janela normal e outra anônima, use dois nicks diferentes, clique em Jogar e marque Pronto nas duas. O cadastro fica ativo imediatamente, sem confirmação por e-mail. Com `GARTIC_EMAIL=YES` no `.env`, a opção **Esqueci minha senha** aparece no login e o link é enviado por SMTP para o e-mail cadastrado na conta; com o e-mail desligado (padrão), essa opção e qualquer menção a links de recuperação ficam ocultas da interface (a caixa local `data/mailbox` permanece apenas como compatibilidade de API). Se estiver vindo de uma instalação anterior, atualize as dependências. O portal é um projeto independente e não tem ligação com o Gartic da onrizon; propagandas externas foram removidas da interface e o cabeçalho aponta para o GitHub do Projeto em `https://github.com/Leafole-Labs/gartic-revival`.

## Contexto completo de denúncias e evidências imutáveis (0.8.1)

A versão 0.8.1 faz o painel `/admin/` apresentar o conteúdo que realmente originou cada denúncia, em uma seção destacada **CONTEÚDO DENUNCIADO** separada da justificativa escrita pelo denunciante. No momento da denúncia, mensagens privadas, comentários, publicações, mensagens de sala, usuários e salas têm uma cópia imutável registrada em `report_evidence` na mesma transação do caso, com autor/ID, data/hora original, tipo/objeto, data de captura e contexto limitado para conversas (até 2 mensagens anteriores e 2 posteriores em DM/sala). Edições, exclusões, ocultações, retiradas, restaurações e arquivamentos posteriores não alteram nem apagam a evidência; o painel identifica **Disponível**, **Editado**, **Excluído** ou **Indisponível**, mostrando a evidência preservada e o conteúdo atual em blocos visualmente distintos. Denúncias antigas sem snapshot permanecem acessíveis como **Indisponível**, sem evidência fictícia. O acesso à análise/evidência/contexto exige moderador autenticado, ocorre por ID do caso (sem rota genérica de DMs) e é auditado em `admin_audit`. A migração `007.sql` adiciona `author`, `originalCreatedAt` e `context` a `report_evidence`, amplia o tipo `room` e cria triggers de imutabilidade; a `008.sql` trouxe a lixeira de desenhos e a `009.sql` a exportação de dados pessoais (schema **9**, 39 tabelas).

## Lixeira de desenhos

Excluir um desenho em **Meus Desenhos** não apaga o conteúdo imediatamente: ele vai para a **Lixeira** em `/lixeira/` (link também no menu Desenhos). Na lixeira, o autor vê a pré-visualização e pode **Restaurar** o desenho ou **Excluir de vez**. Restaurar devolve o desenho para Meus Desenhos e, se a publicação estava visível quando o desenho foi excluído, recoloca a publicação no mural; publicações que já estavam retiradas ou ocultas permanecem nesse estado. A exclusão definitiva remove o desenho físico quando não há publicação associada ou, quando existe publicação/histórico, apaga as operações do desenho e o marca como excluído definitivamente, mantendo a integridade referencial e as evidências de denúncias. A migração `008.sql` adiciona `purgedAt`, `trashPostState` e índice da lixeira em `drawings`.

## Exportação de dados pessoais

Em `/configuracoes/`, na seção **Privacidade**, qualquer usuário autenticado pode usar **Exportar meus dados** para solicitar um ZIP privado com sua conta, perfil estático offline, configurações, preferências disponíveis, desenhos em PNG e operações originais, galeria offline, publicações, comentários próprios, mensagens privadas/de sala da própria conta, amizades, conquistas, temporadas e replays autorais. O pacote inclui `README.html`, `README.txt`, `manifest.json`, `metadata/export-info.json` e `metadata/checksums.json` com SHA-256 dos arquivos.

A geração roda em segundo plano, fora do event loop, em um worker dedicado com leitura em snapshot consistente do SQLite. A interface mostra os estados Não solicitada, Na fila, Em processamento, Disponível para download, Falhou e Expirada, sem criar solicitações concorrentes para a mesma conta. O download exige sessão e propriedade; os arquivos ficam em `data/exports/` (privado, fora dos estáticos), expiram em 24 horas e são removidos automaticamente, preservando apenas metadados mínimos da solicitação. Não são exportados senhas, hashes, tokens, cookies, sessões, segredos, auditoria administrativa ou dados de terceiros além do mínimo de relações e mensagens da conta. Limitações e categorias ausentes (seguidores/seguindo persistentes, biografia e preferências de notificação) são informadas no próprio pacote e em [FUNCIONALIDADES.md](FUNCIONALIDADES.md). A migração `009.sql` cria `data_exports` (schema **9**, 39 tabelas).

## Compatibilidade com arquivadores e Wayback Machine

As páginas públicas (`/`, `/sobre/`, `/perfil/{nick}`, `/mural/{id}`, `/destaques/`, `/mural-jogo/`, `/rank/dia/`, `/temporadas/`, `/conquistas/`, `/replay/{token}`, termos e privacidade) recebem HTML inicial renderizado no servidor, com conteúdo real, navegação, descrição, `canonical`, Open Graph e `robots` coerentes. O HTML continua útil sem JavaScript, sem API e sem WebSocket; o JavaScript apenas hidrata a experiência interativa e, se uma API falhar ou exceder o tempo limite de 8 s, preserva o conteúdo estático e mostra um aviso discreto em vez de “Carregando…” infinito.

Imagens públicas têm URLs HTTP estáveis: `/desenho/{drawing}.png` (PNG renderizado no servidor a partir das operações, somente para publicações visíveis e contas que permitem publicações), `/avatar/{nick}.png` (avatar de conta ativa) e `/replay/{token}/imagem.png` (quadro final de replay compartilhado). A página individual `/mural/{id}` expõe a publicação pública e seus comentários públicos; `/replay/{token}` mostra metadados e quadro final mesmo sem JS. `/robots.txt` e `/sitemap.xml` orientam indexadores/arquivadores; páginas privadas continuam com autenticação, controles de privacidade e `noindex`, e não há botão nem integração nativa com o Wayback Machine.

## Editor 2.0, replays, espectador e gamificação (0.8)

A versão 0.8 amplia o editor de desenho com **camadas** (criar, selecionar, renomear, ocultar, bloquear, reordenar e excluir), **formas geométricas** (linha, retângulo, retângulo preenchido, círculo, círculo preenchido e elipse) com pré-visualização local e **paleta personalizada** persistente por conta (seletor de cor, favoritas, remoção e reordenação). O formato legado de traços continua válido e as operações novas usam objetos estruturados no mesmo JSON de operações. Em **Meus Desenhos**, cada desenho pode ser excluído individualmente com confirmação; ele vai para a **Lixeira**, onde pode ser restaurado ou excluído definitivamente. A exclusão retira o desenho da lista e, se ele estiver publicado, retira também a publicação do mural preservando o histórico interno; a restauração recoloca a publicação quando ela estava visível antes da exclusão.

Cada rodada de partida registra **eventos estruturados de replay** (traços, formas, camadas, cores, espessura, undo/redo) associados à rodada/partida e persistidos atomicamente no fechamento. O player em `/replays/` e a página pública `/replay/{token}` oferecem reprodução automática, pausa, reinício, velocidade, timeline navegável, progresso e checkpoints internos. O autor pode compartilhar replays concluídos e revogar o link; replays privados não são acessíveis a terceiros e replays interrompidos não podem ser compartilhados.

O **modo espectador** em `/assistir/{code}` permite assistir partidas públicas em andamento sem ocupar vaga de jogador, sem receber a palavra secreta antes da revelação e sem permissão de desenhar, palpitar ou enviar comandos; há limite de 20 espectadores por sala, bloqueios/privacidade são respeitados e a entrada na próxima partida usa a validação normal de capacidade/estado. **Conquistas** persistentes (14 iniciais, com notificação em tempo real, perfil e página `/conquistas/`) e **rankings sazonais** semanais/mensais em `/temporadas/` completam a gamificação. O cliente ganhou reconexão automática com backoff/jitter e indicador de problemas no rodapé; os estáticos passaram a usar ETag/Last-Modified/304/fingerprint; e o painel `/admin/` ganhou backup manual, listagem com integridade, download autorizado, remoção e restauração com confirmação `RESTAURAR`, backup de segurança, rollback e permissão específica `canRestore`. Detalhes e rotas em [FUNCIONALIDADES.md](FUNCIONALIDADES.md) e [DATABASE.md](DATABASE.md).

## Recursos sociais, privacidade e administração (0.7)

A versão 0.7 adiciona amigos com solicitações/aceite/recusa/cancelamento/remoção, presença online em tempo real por WebSocket e ação **Seguir / Entrar na sala** (respeitando privacidade, bloqueio, senha, capacidade e banimento). A galeria ganhou curtidas/estrelas sem duplicidade, comentários com autoria/data/paginação/moderação/denúncia e a seção **Destaques da Semana** na home. Há mensagens privadas persistentes com lista de conversas, não lidas, histórico paginado e atualização em tempo real, além de bloqueios e configurações independentes de privacidade em `/configuracoes/`.

**Configuração inicial obrigatória:** em uma instalação sem administrador, `/` mostra a tela de configuração inicial e as demais páginas/APIs do portal ficam bloqueadas. A tela cria somente a primeira conta administrativa (Argon2id, sem senha padrão, transação atômica contra concorrência); depois o portal normal volta a abrir em `/`. O setup não reabre por parâmetros/requisições. A promoção local via `python -m revival moderator Nick` continua disponível para o operador. O painel `/admin/` (só `role='moderator'` ativo) tem visão geral, busca/sanções/histórico de usuários, fila de denúncias com ocultar/restaurar publicações e remover/restaurar comentários, análise do conteúdo denunciado com evidências imutáveis e contexto limitado somente por caso autorizado com registro de auditoria, e consulta à auditoria administrativa. Todas as rotas administrativas verificam sessão, papel, CSRF e Origin no servidor.

As páginas `/termos/` e `/privacidade/` são reais, responsivas e ligadas pelo rodapé; descrevem o funcionamento efetivo do Re:Art, inclusive SQLite, cookies, DMs sem criptografia de ponta a ponta, backups e limitações de exclusão. O schema atual é 9 (39 tabelas); as migrações `004.sql` (social/privacidade/administração), `005.sql` (conta reservada SISTEMA), `006.sql` (paleta, replays, conquistas, temporadas e `canRestore`), `007.sql` (metadados/contexto de evidências e imutabilidade), `008.sql` (lixeira de desenhos) e `009.sql` (exportação de dados pessoais) preservam dados existentes e geram backup automático ao reiniciar uma instalação anterior. A presença online é calculada pelas conexões WebSocket reais ligadas a sessões válidas: o portal mantém uma conexão social para contas autenticadas; clientes de API sem WebSocket aparecem offline.

## Atalhos de execução

- **Windows:** dê duplo clique ou execute `run.bat`.
- **Linux/macOS:** execute `./run.sh` (ou `sh run.sh`).
- **macOS:** dê duplo clique em `run.command` (se necessário, `chmod +x run.command run.sh`).

Os três atalhos entram na pasta do projeto, criam `.venv` se ainda não existir, instalam `requirements.txt` somente quando as dependências não estiverem presentes e iniciam o servidor com `python -m revival`, repassando argumentos extras.

## Instalar e iniciar no Windows (PowerShell)

Usar Python 3.12+ com SQLite 3.37+ e funções JSON disponíveis. Na raiz do projeto, em instalação nova:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pip check
.\.venv\Scripts\python -m revival
```

Em atualização, repetir apenas a instalação de `requirements.txt` e iniciar. Abrir o [portal](http://127.0.0.1:8080/) ou o [diagnóstico](http://127.0.0.1:8080/diagnostico/). Por padrão o servidor aceita conexões em todas as interfaces IPv4 (`REVIVAL_HOST=0.0.0.0`): funciona por `127.0.0.1`, `localhost`, `0.0.0.0` (quando suportado pelo cliente) ou pelo IP da máquina na rede local, desde que a origem da requisição seja a mesma do `Host`/`REVIVAL_ORIGIN`. Para restringir ao próprio computador, defina `REVIVAL_HOST=127.0.0.1`. O diagnóstico mostra versão, HTTP, WAL, schema 9 e WebSocket conectado após ping e pong. Ctrl+C encerra conexões e o banco.

[.env.example](.env.example) lista as variáveis de ambiente. O aplicativo lê automaticamente um arquivo `.env` na raiz do projeto, se existir; variáveis já definidas no ambiente do processo têm prioridade sobre o arquivo. Use `.env.example` como modelo e não versione o `.env` (ele está no `.gitignore`). Com `REVIVAL_ORIGIN` ausente, a origem padrão é `http://127.0.0.1:<porta>` (ou `http://<host>:<porta>` para host explícito diferente de `0.0.0.0`); para links de recuperação acessíveis por outro dispositivo, defina `REVIVAL_ORIGIN` com o endereço real (ex.: `http://192.168.1.10:8080`). Exemplo em outra porta e banco temporário:

```powershell
$env:REVIVAL_PORT = '8090'
$env:REVIVAL_DB = 'data/teste.sqlite3'
.\.venv\Scripts\python -m revival
```

Caminhos relativos do banco partem da raiz do projeto. Padrão `data/revival.sqlite3`. A caixa de links fica ao lado do banco em `mailbox/` ou em `REVIVAL_MAILBOX`; os backups ficam em `backups/` ao lado do banco. Manter banco, caixa e backups em pasta privada do operador. No modo padrão (`GARTIC_EMAIL=NO`), a recuperação de senha gera arquivos locais nessa caixa e o operador deve entregar o link somente ao titular. Com `GARTIC_EMAIL=YES`, ler as variáveis `GARTIC_EMAIL_SMTP_SERVER`, `GARTIC_EMAIL_SMTP_PORT`, `GARTIC_EMAIL_SMTP_LOGIN` e `GARTIC_EMAIL_SMTP_PASSWORD` (obrigatórias): o link é enviado por SMTP ao e-mail cadastrado e o texto de Privacidade informa que ele chega à caixa de entrada ou spam. O modo de e-mail não é obrigatório; o padrão continua local.

## Linux e produção

O código é o mesmo no Linux e no Windows. Em POSIX, o processo aplica `umask 077` e cria banco, caixa, backups e arquivos com permissões restritas. Não há dependência obrigatória de serviço externo, CDN ou banco remoto; SMTP é opcional (`GARTIC_EMAIL=YES`) e, sem ele, a recuperação de senha continua pela caixa local.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

Desenvolvimento aceita `127.0.0.1`, `localhost` ou `0.0.0.0` como `REVIVAL_HOST`; com `0.0.0.0` aceita requisições same-origin por qualquer Host/IP local ou nome da máquina, mantendo CSRF/Origin estritos (o Origin precisa ser igual a `REVIVAL_ORIGIN` ou exatamente `http://<Host da requisição>`). Produção (`REVIVAL_ENV=production`) exige `REVIVAL_ORIGIN` com `https`, nome de host ou IPv4, sem barra final, e mantém a checagem estrita de `Host`/`Origin`. O servidor fala HTTP localmente e deve ficar atrás de proxy reverso confiável com TLS, preservando `Host` e `Origin` e encaminhando WebSocket. Não expor a porta do aplicativo diretamente à internet. Exemplo de ambiente em `/etc/revival.env`:

```ini
REVIVAL_ENV=production
REVIVAL_HOST=127.0.0.1
REVIVAL_PORT=8080
REVIVAL_ORIGIN=https://jogo.example.org
REVIVAL_DB=/var/lib/revival/portal.sqlite3
REVIVAL_MAILBOX=/var/lib/revival/mailbox
```

Executar com usuário dedicado, por exemplo `revival`, tendo `/var/lib/revival` como diretório privado. Unidade systemd mínima:

```ini
[Service]
User=revival
WorkingDirectory=/opt/gartic-revival
EnvironmentFile=/etc/revival.env
ExecStart=/opt/gartic-revival/.venv/bin/python -m revival
Restart=on-failure
```

Logs são linhas JSON em `stderr` (coletadas pelo journald); não incluem senhas, tokens, palavras secretas nem texto de conversa. Cookies `Secure` são emitidos em produção.

**Cloudflare/produção.** Atrás de proxy TLS (Nginx, Caddy ou Cloudflare Tunnel), use `REVIVAL_ENV=production` e `REVIVAL_ORIGIN=https://seu-dominio` sem barra final; o proxy deve preservar `Host` e `Origin` e encaminhar WebSocket. Com `REVIVAL_HOST=0.0.0.0` em desenvolvimento, requisições same-origin são aceitas por `http://` ou `https://` enquanto o host/porta forem os mesmos da requisição, e o CSP libera `ws://` e `wss://` para esse host; o modo estrito de produção continua comparando exatamente `REVIVAL_ORIGIN`. O CSP permite somente scripts próprios e o beacon do Cloudflare Insights (`static.cloudflareinsights.com` / `cloudflareinsights.com`), que o proxy pode injetar; outros scripts externos continuam bloqueados. Extensões do navegador (ex.: carteiras cripto) geram mensagens próprias no console (`contentscript.js`), sem relação com o portal.

**Proxy reverso e limites por IP.** Por padrão o limite por IP usa o endereço TCP da conexão; cabeçalhos `X-Forwarded-For` e `Forwarded` são ignorados. Atrás de proxy reverso local sem configuração adicional, todos os clientes compartilham o IP do proxy e, portanto, os limites agregados (por exemplo: 600 requisições/min, 60 novas sessões/min e 30 entradas em sala/min). Se o proxy estiver em um IP conhecido e sob seu controle, definir `REVIVAL_TRUSTED_PROXY=<ip>` (por exemplo `127.0.0.1`). Somente quando a conexão TCP vier exatamente desse IP o **último** valor de `X-Forwarded-For` será validado como IP e usado nos limites; entradas anteriores, inválidas ou de conexões diretas são ignoradas. O cabeçalho padronizado `Forwarded` não é lido. Configure o proxy para sobrescrever ou acrescentar o IP do cliente ao `X-Forwarded-For` e nunca exponha a porta do aplicativo diretamente à internet. O `.env.example` traz um modelo comentado.

**Bloqueio de convidados.** A expulsão de uma sala grava bloqueio de 10 minutos para o principal/sessão daquele navegador. Para contas confirmadas o bloqueio é efetivo mesmo em novo login, pois o principal é a conta. Para convidados, descartar o cookie e criar nova sessão anônima gera outro principal e contorna o bloqueio; isso é uma limitação conhecida do modelo anônimo atual. Não há bloqueio por IP de convidados.

## Backup e recuperação

```powershell
$backup = .\.venv\Scripts\python -m revival backup
.\.venv\Scripts\python -m revival restore $backup data/recuperado.sqlite3
```

No Linux, usar `.venv/bin/python`. O backup também está disponível no painel `/admin/` para administradores com `canRestore`, com validação de integridade, backup de segurança e rollback.

Backup lê um banco existente, inclusive com servidor ligado, usando a API SQLite. O caminho impresso fica em `backups/` ao lado do banco. Restauração exige destino novo, verifica integridade física e referências e não sobrescreve o arquivo atual. Falhas removem o destino parcial. Parar a instância anterior, definir `REVIVAL_DB` para o novo arquivo e reiniciar para validar o histórico de migrações. Não copiar manualmente um banco com WAL ativo. Cópias podem conter sessões e informações privadas; restaurar um estado anterior pode recuperar sessões então válidas.

## Arquivos

|Caminho|Responsabilidade|
|---|---|
|`revival/__init__.py`, `__main__.py`|Versão, execução, backup, restauração e promoção local de moderador|
|`revival/config.py`, `util.py`|Configuração, relógio, limites e eventos JSON sem segredos|
|`revival/app.py`, `services.py`, `routes.py`, `api.py`|Ciclo de vida, cabeçalhos, erros/redirecionamentos, sessões, páginas (setup, admin, legais), presença e limites|
|`revival/database.py`, `migrate.py`, `migrations/`|WAL, escritor único, leituras, migração, recuperação, backup e catálogo|
|`revival/auth.py`, `accounts.py`, `mailer.py`|Argon2id, tokens, caixa local, envio SMTP opcional, sessões, perfil e avatar|
|`revival/rooms.py`, `engine.py`, `websocket.py`, `drawing.py`|Salas, admissão, motor de partidas, WebSocket e desenho|
|`revival/community.py`|Ranking, perfis, murais com curtidas/comentários, destaques, busca, denúncias com evidência, contato e moderação|
|`revival/social.py`|Amizades, presença, bloqueios, privacidade, configurações e mensagens privadas|
|`revival/exports.py`, `export_render.py`|Exportação privada de dados pessoais em ZIP, fila em segundo plano, páginas HTML offline, renderização PNG dos desenhos e verificação de integridade|
|`revival/pages.py`|Renderização inicial no servidor das páginas públicas, metadados/Open Graph, imagens públicas de desenhos/avatares/replays, robots.txt e sitemap.xml para arquivamento e indexação|
|`revival/system.py`|Conta reservada SISTEMA e formatação/envio de DMs automáticas de decisões de denúncias|
|`revival/admin.py`|Setup do primeiro administrador, dashboard, usuários, sanções, moderação de casos, evidência auditada e auditoria|
|`revival/static/`|Portal em `index.html` com `css/`, `js/` e `img/`; setup em `setup.html`; legais em `terms.html` e `privacy.html`; diagnóstico em `diagnostic.html`, `status.css` e `status.js`|
|`README.md`, `FUNCIONALIDADES.md`, `ARQUITETURA.md`, `DATABASE.md`, `GAME_ENGINE.md`, `UI_SPEC.md`, `llms.txt`|Instalação, operação, contrato funcional, arquitetura, banco, regras do jogo e interface|

## Contratos preservados

- `GET /health` verifica a tabela de migrações. `GET /api/v1/diagnostics` retorna schema, journal e foreignKeys. Logs HTTP incluem identificador de requisição, método e status.
- `GET /api/v1/session` gera ou reutiliza sessão anônima. `sid` é HttpOnly, `csrf` é legível pelo cliente. Ambos usam SameSite=Lax e Secure em produção. O banco guarda somente digests SHA-256. `DELETE /api/v1/session` exige Origin e `X-CSRF`, revoga a sessão e fecha seus sockets. Expiração absoluta de sete dias e por inatividade de duas horas para anônimos e convidados, 24 h para contas. Manutenção na inicialização e diária.
- `/ws/v1` requer Origin e cookie. Em até 5 s enviar `{"v":1,"type":"sync","csrf":"valor recebido"}`. Sem `room`, o modo diagnóstico oferece ping/pong. Para a partida, incluir `room` na sincronização e seguir o [contrato de jogo](FUNCIONALIDADES.md). Limite de 8192 bytes, até dez mensagens por segundo no diagnóstico e 55 no jogo, encerramento após três erros de formato. Ping de transporte após 10 s, espera de até 20 s pelo pong. Heartbeat não renova a sessão.
- Banco com WAL, `synchronous FULL`, `foreign_keys` e timeout de 3000 ms. Um escritor serial e até duas leituras paralelas. Trava local liberada ao fechar o processo; `.lock` pode permanecer vazio. Cada migração SQL é confiável, sequencial, sem controle de transação dentro do arquivo. O schema atual é 9 (39 tabelas, 809 termos, 808 ativos; a 003 ajustou o tema Minecraft, a 004 trouxe recursos sociais/privacidade/administração, a 005 criou a conta reservada SISTEMA, a 006 adicionou paleta/replays/conquistas/temporadas, a 007 ampliou as evidências imutáveis de denúncias, a 008 adicionou a lixeira de desenhos e a 009 a exportação de dados pessoais). Não alterar versões já aplicadas. A próxima migração, se necessária, será `010.sql`. Antes de atualizar versão existente, criar backup. Falha reverte a versão em curso e impede inicialização.
- Reinício após queda ou parada: partidas abertas são marcadas como interrompidas, rodadas abertas canceladas, assentos liberados e convidados anonimizados; resultados confirmados, créditos, histórico, murais e casos permanecem. Não há retomada de turno após queda completa do processo.

- **Setup e administração (0.7):** sem `role='moderator'`, `GET /` entrega `setup.html`, demais páginas redirecionam para `/`, e as APIs do portal respondem 503, exceto sessão, setup, disponibilidade, saúde e diagnóstico. `POST /api/v1/setup` é atômico, valida cadastro/senha com Argon2id e só cria a primeira administração; depois devolve 409. `/admin/` valida sessão/papel no servidor e `/api/v1/admin/*` usa `access="mod"`, CSRF, Origin, limites e auditoria. Evidências de denúncias ficam em `report_evidence` e só são lidas por rotas administrativas autorizadas (`/api/v1/admin/reports/{id}`, `/evidence` e `/context`), com registro `view_evidence`.
- **Banco 0.7 a 0.8.1:** schema 9 com 39 tabelas; `004.sql` cria `blocks`, `post_likes`, `direct_messages`, `user_privacy`, `admin_audit` e `report_evidence`, além de reconstruir `friendships` admitindo `declined` e preencher privacidade dos usuários existentes; `005.sql` insere a conta reservada `SISTEMA`; `006.sql` adiciona paleta, replays, conquistas, temporadas e `canRestore`; `007.sql` amplia `report_evidence` com autor/data original/contexto, tipo `room` e triggers de imutabilidade; `008.sql` adiciona a lixeira de desenhos (`purgedAt`, `trashPostState` e índice); `009.sql` cria `data_exports` para a exportação de dados pessoais. Backup automático ocorre antes das migrações.
- **Sociedade e privacidade:** amigos, presença por WebSocket, `Seguir / Entrar na sala`, curtidas/comentários/destaques, DMs persistentes, bloqueios simétricos e seis preferências de privacidade independentes. A conta reservada `SISTEMA` envia DM automática (e em tempo real) ao autor da denúncia quando o caso é recusado, aceito/resolvido ou recebe outra decisão, com protocolo e justificativa. Mensagens privadas não têm criptografia de ponta a ponta. Páginas `/termos/` e `/privacidade/` são servidas como HTML real e ligadas pelo rodapé.
- **WebSocket sem sala:** além do ping/pong diagnóstico, conexões sem `room` de contas autenticadas recebem eventos `social` (presença, mensagens, amigos, comentários) e contam para presença online enquanto a sessão estiver ativa; conexões de partida não recebem eventos sociais e o protocolo de jogo permanece inalterado.
