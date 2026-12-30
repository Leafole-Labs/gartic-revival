# Portal de desenho e adivinhação • especificação funcional v1

Etapa 2, proposta para revisão. [Auditoria](AUDITORIA.md) e pastas [1] a [5] são a base documental. Convenção válida nos seis documentos. **Documento histórico:** o contrato efetivamente implementado está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md) e o estado final/testado em [STATUS_FINAL.md](STATUS_FINAL.md); itens não implementados estão listados ali e não devem ser anunciados como disponíveis. Ajuste posterior autorizado: o cadastro atual fica ativo imediatamente, sem confirmação de e-mail, e o rodapé exibe o aviso legal de projeto independente sem vínculo com o Gartic da onrizon.

- **A** significa evidência direta. O número indica a pasta. Um link comprova o destino anunciado, sem comprovar o funcionamento.
- **I** significa interpretação plausível do fluxo.
- **R** significa decisão independente do revival. Toda regra, rota nova, permissão, limite, arquitetura e critério sem marca histórica é R. A partida é um projeto original baseado nas mecânicas de desenho e adivinhação. A composição do portal usa as referências fornecidas.

## Escopo e atores

V é visitante, G é convidado com sessão e nick, U é usuário confirmado, M é moderador com conta confirmada. Todos podem consultar conteúdo público. Dono significa o U que criou a sala ou o conteúdo. Participante significa G ou U com assento válido. Uma conta pendente pode apenas confirmar, reenviar confirmação ou sair. Suspensão revoga sessões e acesso autenticado. M não ganha acesso automático a partidas privadas ou segredos.

Em todas as consultas prever carregamento, sucesso, vazio, falha e nova tentativa. Formulários preservam campos não sensíveis em erros, destacam o primeiro erro, bloqueiam duplo envio e só confirmam após gravação. Resultados paginados em 20 itens com desempate por ID. Resposta indistinguível para recurso privado inacessível e inexistente. Aplicam-se as regras de [arquitetura](ARQUITETURA.md).

## Matriz de requisitos

|ID e base|Página e interação|Permissão, estados e aceite|Dependências|
|---|---|---|---|
|F01 A1|/ reúne Jogar, murais, conta, último vencedor, classificação e notícias|Todos. Alternar conta sem perder a seleção de sala. Falha do ranking preserva Jogar. Mostrar até 9 livres, 12 do jogo e 15 posições reais|F02, F05, F09–11, F16|
|F02 A1,5|/cadastro/ recebe nome, e-mail repetido, nick, senha repetida, avatar opcional e aceite. Login no portal, saída e confirmação em /confirmar/|V cadastra, confirma e entra. Nick único imutável de 3–18 letras ASCII, dígitos ou _. Nome 1–40, e-mail até 50. Recusar divergência, conflito e imagem inválida. Sessão mostra nick, pontos, vitórias e Perfil. Sair invalida cookie e socket|Contas, mídia, entrega local, sessões|
|F03 A1 link|/recuperar-senha/ solicita e-mail, /redefinir/ recebe token e nova senha repetida|V recebe mensagem genérica mesmo sem conta. Token vencido ou usado exige novo pedido. Sucesso revoga todas as sessões e tokens de recuperação|F02, entrega|
|F04 A1,5 perfil e murais, I abas sociais pelo CSS|/perfil/{nick} mostra avatar, totais e murais. /conta/ altera nome, foto e senha. Amigos e recados no perfil|Todos leem parte pública. Dono edita com senha atual. U solicita amizade, destinatário aceita ou recusa, qualquer lado desfaz. Somente amigos atuais leem, escrevem e respondem recados. Autor ou titular remove. Impedir autoamizade e duplicatas|Contas, relações, F09–11, F13|
|F05 A1–5|Abas Padrão e Criadas, busca por nome na home, seleção, Info Sala, link e Jogar. /sala/{id} abre entrada direta|V vê públicas, informa nick e recebe sessão G ao entrar. U usa nick da conta. Exibir lotação atualizada, cheia, protegida, encerrada e senha incorreta. Confirmar vaga atomicamente. Lista vazia permite trocar aba|Salas, presença, F02, F06|
|F06 A1 link /criar-sala/ e A1–5 campos de Info, I edição|Criar, revisar, copiar link, atualizar e encerrar em /criar-sala/ e /sala/{id}/editar/|U cria. Dono edita apenas sem partida e sem outros ocupantes. Privada exige link e senha, ausente de buscas. Pública pode ter senha. Mostrar apenas indicador de proteção. Dono pode remover participante com registro de motivo. M arquiva sala denunciada. Salas padrão públicas geridas por M|Temas, palavras, autenticação, F07|
|F07 A2 multiplayer e Canvas, I turnos pelos tempos, R regras|/jogar/{id} recebe participantes admitidos. Desenhar, conversar, responder, ver placar, reconectar e sair|Somente participante. Espera, desenho, intervalo, resultado e interrupção conforme [motor](GAME_ENGINE.md). Dois navegadores devem ver o mesmo resultado após recarga|F05–06, WebSocket, histórico|
|F08 A1 /praticar/ e Criar Novo|Tela livre com paleta, espessura, lápis, borracha, desfazer, limpar com confirmação e exportar PNG|Todos praticam localmente. U salva rascunho privado, reabre e publica com título. Avisar antes de perder edições. Conflito de revisão preserva cópia local|Canvas, desenhos, F10|
|F09 A1|/rank/dia/ e seletor de período, tema e pontos ou vitórias. Abrir perfil por linha|Todos. Geral acumulado ou dia, semana, mês, ano correntes em UTC, semana inicia segunda. Ordenar métrica desc., depois nick asc. Último vencedor pelo fim da última partida elegível e ID. Sem resultados, mostrar vazio|F07, razão de pontos, categorias|
|F10 A1,4|/destaques/ e /{nick}/desenho-livre/{id}. Cartão abre obra, autor, foto ampliada e comentários|Todos veem publicados. U publica obra própria e comenta. Autor retira publicação ou comentário próprio. M oculta com motivo. Destaques do dia em UTC, mais recentes primeiro, com acesso a anteriores. Sem miniatura, manter título e autor|F08, mídia, F13|
|F11 A1|/mural-jogo/ e /{nick}/desenho-jogo/{id}. Oferecer publicação no resultado e no histórico do desenhista|U publica somente obra própria de rodada válida em sala pública após fim da partida. Palavra como título. G e salas privadas ficam fora. Mesmas ações sociais de F10|F07, F10|
|F12 A1–5|/search.php recebe txt e tipo 1 nick ou 3 desenho. Sugestões de nick, Enter abre resultados|Todos. Buscar trecho normalizado de 2–60 caracteres. Até 5 sugestões após 250 ms. Ignorar respostas antigas. Excluir rascunhos, ocultos e contas não ativas|Perfis, publicações|
|F13 A1 links e A5 punições|/denunciar/ por alvo e motivo, /moderacao/ para fila, evidência, decisão e histórico|U denuncia usuário, sala, desenho, comentário, recado acessível ou mensagem presenciada. M assume, rejeita ou resolve com justificativa. Ocultar, suspender com prazo, desativar conta ou anular resultado fraudulento inteiro. Autor vê protocolo e situação, sem dados internos|F04, F07, F09, F10, casos|
|F14 A1|/sugerir-palavras/ e /reclamar-palavras/ recebem tema, palavra e motivo|U envia e acompanha. M aprova ou rejeita. Aprovação inclui palavra única normalizada ou inativa existente para próximos sorteios. Manter histórico|Categorias, casos, motor|
|F15 A3|/contato/ com FAQ, perfil administrativo, nome, e-mail e mensagem|Todos enviam. Exibir protocolo após persistir. M lê e responde na fila. Resposta local via entrega protegida. Indicar falha de entrega separadamente|Casos, entrega, antispam|
|F16 A1–5|/sobre/ com equipe, ex-integrantes, história e tecnologia. /aprenda/, /regras/, /faq/, /privacidade/, /noticias/ e detalhes, menu e rodapé|Todos consultam. M publica e retira notícias. Conteúdo editorial local distingue história e regras atuais. Links de ajuda devem abrir a seção correta. Nenhuma afiliação presumida|Conteúdo local, [interface](UI_SPEC.md)|

## Decisões transversais

O cadastro A5 oferece GIF, JPG ou PNG e menciona envio da senha. R aceita esses formatos para avatar, converte quadro inicial em PNG e usa redefinição por token. O limite HTML de senha 20 diverge do JavaScript 3–18. R adota 12–128 caracteres sem truncar. A3,5 mostram reCAPTCHA. R usa controles locais de abuso. A conta local não reutiliza credenciais do site histórico.

A1 lista 26 filtros, não 26 salas comprovadamente ativas. O catálogo inicial proposto preserva Adjetivos, Alimentos, Animais, Avançado, Bandeiras, Caricaturas, Desenho Animado, Espanhol, Filmes, Game of Thrones, Games, Geral, Harry Potter, Inglês, Italiano, LoL, Marvel e DC, Minecraft, Músicas, Naruto, Novelas, Objetos, Pokémons, Profissões, Times de Futebol e Verbos. O conteúdo das listas de palavras será independente. Filtro geral agregado e tema Geral têm identificadores diferentes.

Publicidade, widgets sociais, apps, canal e promoções de outros jogos aparecem no acervo. São referências editoriais externas opcionais, sem reprodução de serviços, rastreadores ou links vazios. O fluxo de frases e álbuns do anúncio não integra F07. Nenhum conteúdo de usuários históricos será importado como atividade real.

[Modelo de dados](DATABASE.md) • [Critérios de entrega](ROADMAP.md)
