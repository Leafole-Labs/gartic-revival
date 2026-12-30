# Etapa 1 — Auditoria do acervo Gartic.com.br

O acervo documenta bem o portal público e a preparação para jogar. Termina antes da entrada em uma sala. É possível medir a grade e identificar controles, mas não verificar a aparência de uma partida, a regra de pontos ou o comportamento do servidor.

## Acervo e método

Leitura estática recursiva, incluindo arquivos ocultos, sem executar scripts, enviar formulários ou consultar o site atual. Conferência de metadados de captura, conteúdo HTML, links, formulários, eventos, estilos, recursos binários e hashes. Os números entre colchetes indicam a subpasta de Web archive. Datas UTC extraídas do comentário saved from url dos HTML principais.

|Pasta|Data e hora UTC|Página e caminho|Arquivos|
|---|---|---|---:|
|[1]|17/07/2021 21:17:00|Gartic - O portal de desenhos online, /|26|
|[2]|02/10/2025 15:54:16|Sobre, /sobre/|29|
|[3]|30/10/2025 00:37:38|Contato, /contato/|31|
|[4]|03/10/2025 16:22:58|Mural Livre, /destaques/|29|
|[5]|30/10/2025 00:37:46|Cadastro, /cadastro/|33|

148 arquivos, 26.215.634 bytes, 75 conteúdos distintos por SHA-256. [Inventário individual](inventario.csv) com caminho relativo ao acervo, tamanho, dimensões quando aplicáveis e hash. [Dependências dos estilos do portal](recursos-css.csv) com cada URL distinta por pasta. MesmoNomeLocal compara o nome final sem consulta ou fragmento com todo o acervo. Não testa equivalência visual nem disponibilidade online.

Não há duas capturas da mesma rota em anos diferentes. Diferenças podem decorrer tanto da página quanto da época. Os recursos também têm datas próprias. Por exemplo, o CSS da home aponta para imagens de 04/09/2021. A seção História de [2] relata lançamento em 07/03/2008, entrada inicial por nick e sala e expansão em agosto de 2008 para cadastro, perfis, rankings e murais. Não há uma interface de 2008 preservada aqui.

## O que há nos arquivos

- **18 HTML** correspondem a cinco páginas principais, oito quadros about:blank com referência a Ruffle, quatro páginas de incorporação do YouTube (yal_TrmYw0I) e uma página de erro do Chrome (TfS_CWVfFrU). Não há vídeo local reproduzível identificado.
- **10 sem extensão** incluem cinco saved_resource com o HTML correspondente de cada página, úteis para ler caminhos e eventos sem a barra do arquivo, e cinco scripts AGSK… de ContributorServingLoaderClientJs. Os HTML do portal declaram ISO-8859-1. A leitura direta como UTF-8 corrompe acentos.
- **23 CSS** incluem estilo_home.css, quatro estilo_internas.css, cinco pares banner-styles/iconochive do arquivo e quatro pares video-js/www-player. Os últimos grupos não definem a interface do jogo.
- **75 .download** incluem ajax_site.js nas internas (fila de XMLHttpRequest), validacao.js em [3,5], jQuery 1.12.3 em [2–5], mousewheel em [2,5] e jScrollPane em [5]. Há ainda scripts de reprodução do arquivo, Ruffle, JW Player, Video.js, YouTube, redes sociais, publicidade e reCAPTCHA. Os cinco gpt.js estão vazios. Os dois all de [1] são do Facebook. A presença de Ruffle não comprova uso de Flash.
- **21 PNG e um GIF**, com dez conteúdos distintos. [1] guarda logoHome2x.png 458×164, bannerStopotS.png 728×90 e garticphone_new.gif 306×200. [2–5] guardam logoGtc10.png 302×116. Em todas as pastas há imagem.png 253×253, icon_foto_fechar.png 30×30 e room_info_close.png 11×11. Cada um destes três tem bytes diferentes entre a home e as internas. Dimensões nativas não determinam o tamanho exibido.
- **Lacunas**. Nenhuma das 46 URLs distintas do CSS da home ou das 39 de cada CSS interno tem arquivo homônimo local. Faltam fundos, divisórias, guia de rolagem, room_info_window, sprite_home, sprite_internas, spriteRodape, spritePerfil, spriteMuralUser e fontes PF DIN Text Cond Pro Bold, IcoMoon e Nunito. Miniaturas dos murais referenciadas em imgs/mural não vieram com as páginas. Não há fonte local em WOFF, WOFF2, TTF, EOT ou SVG.
- **Lógica ausente**. Os saved_resource apontam para javascript/min/site_new.js?v=29 na home e internas.js?v=17 nas demais. Nenhum foi salvo. As chamadas de eventos indicam intenções, não os resultados. Também não há backend PHP, banco, respostas de salas, cliente de partida ou dicionário.

## Leitura visual comparada

Medidas declaradas nos estilos, sem validação por captura renderizada. A barra Wayback e os quadros de erro pertencem ao processo de arquivamento.

|Elemento|Home [1]|Internas [2–5]|
|---|---|---|
|Topo|#topoIndex, mínimo 1066 px, Home explícita, menu de apps 140×44|#topoInternas, degradê #007CCE a #005D9B, estado body.flutuar fixo, menu de apps 114×58|
|Corpo|#conteudo centralizado, 1066 px, 10 px acima, colunas flutuantes 734 e 306 px|Mesmas medidas, conteúdo da página à esquerda e jogo compacto à direita|
|Jogar|#listaSalas 666×172, busca textual, botão de 255 px|Lista 257×340, filtros ocultos, botão de 257 px|
|Conta|Blocos de login e de usuário conectado na lateral|#balaoLogin no topo|
|Divulgação|Gartic Phone, StopotS, notícia e rodapé 2008–2021|Gartic.io, notícia sobre Funocracy e rodapé 2008–2025|

A base usa Arial 13 px, margem zero, fundo #E8E8E8 com textura referenciada e rodapé #006BB2. Os menus usam também pfdin em maiúsculas. A classe .botaoLaranja define altura de 43 px, raio de 3 px, borda de 1 px #E28208 e gradiente #FFBB0F a #FF9009. Ao passar o mouse clareia para #FFCE25. Pressionado, ganha sombra interna e borda #8B4D06. A aba selecionada muda o recorte do sprite e usa texto #333 com sombra branca. A sala selecionada usa gradiente #D9F0FA a #C0D5DE.

Em [1], os cartões livres têm largura 189 px e imagem 170×140. Os do jogo têm largura 146 px e imagem 130×90. Em [4], .desenho usa 189 px e margens de 10 px na vertical e 21 px na horizontal. A estrutura comporta três por linha. Há janelas de foto, mensagem e informações com fundo sobreposto, fechamento e estados de carregamento. A existência de classes como ocultarMobile não permite estabelecer a aparência em celular.

## Navegação e interações recuperadas

**Entrada no portal.** O destaque JOGAR de Gartic.io promove outro produto. O jogo do portal possui formulário próprio. O menu oferece Cadastro, Jogo (Aprenda, Regras, Criar Sala, Rank do Dia por pontos), Desenhos (Criar Novo, Destaques do Dia), Contato, Ajude (Sugerir Palavras, Reclamar Palavras, Denunciar) e Sobre. Há acessos para apps, canal, notícias, redes e privacidade. A busca GET em /search.php envia txt e tipo, 1 para nick e 3 para desenho. A segunda busca da home começa em desenho. Há chamada filtroNick e área de resultados, sem resposta salva.

**Jogar.** Em [1], a aba padrão aparece selecionada. O visitante pode alternar para criadas (trocaAba), buscar sala, informar nick, consultar Info Sala ou usar Praticar e Criar Sala. As internas mantêm as abas Padrão e Criadas e o acesso à criação. A lista só apresenta “Carregando...”. Não há nomes de salas carregadas, ocupação observada ou exemplo de erro de entrada.

A janela #janelaInfo prevê nome, criador, temas, dificuldade, meta de pontos, segundos de desenho e de intervalo, ferramentas, disponibilidade, senha, jogadores e link. Há controles de fechar e jogar (salaInfoJogar). O formulário #formJogar chama validarEntrada e envia POST para /autenticar.php com login, sala, senha e idioma 1. A senha aqui pertence à sala. A sequência selecionar → consultar → entrar é inferida dos controles. Não se conhecem o diálogo de senha, exigências de conta, limites ou valores padrão. A exibição de uma propriedade não prova que o criador possa editá-la.

**Conta.** O login envia userLogin e senhaLogin para /log.php, com efetuarLogin na home. Há recuperação em /recuperar-senha/, cadastro, estado conectado com nick, pontos, vitórias e perfil, além de saída em /deslog.php nas internas. Nenhuma sessão autenticada foi observada.

**Cadastro [5].** POST multipart na própria página. Nome até 40 caracteres, e-mail e confirmação até 50, nick até 18, senha e confirmação até 20 no HTML, imagem opcional GIF/JPG/PNG, aceite e reCAPTCHA. Há validação ao sair do campo e ao enviar. Em validacao.js, casos 6 e 7, o nick admite letras ASCII, números e sublinhado de 3 a 18 caracteres e a senha aceita de 3 a 18, divergindo dos 20 do HTML. O texto declara login único e imutável, confirmação por e-mail, perfil, murais e possíveis penalidades. A menção a enviar a senha por e-mail não demonstra como era armazenada e não deve ser reproduzida no revival.

**Murais.** [1] contém nove links de desenho livre e doze de desenho do jogo. “Ver mais” leva aos destaques. [4] contém 18 links de desenho livre, com título, autor e referência de imagem. O caminho segue /autor/desenho-livre/identificador ou /autor/desenho-jogo/identificador. Há identificadores textuais e numéricos com sublinhado. A página individual não foi salva. “Criar Novo” aponta para /praticar/. A captura não mostra como publicar.

**Classificação [1].** Último vencedor, 15 posições com pontos e acesso ao ranking completo. Há filtros por pontos ou vitórias, geral, dia, semana, mês, ano e 26 opções de sala. São Adjetivos, Alimentos, Animais, Avançado, Bandeiras, Caricaturas, Desenho Animado, Espanhol, Filmes, Game of Thrones, Games, Geral, Harry Potter, Inglês, Italiano, LoL, Marvel e DC, Minecraft, Músicas, Naruto, Novelas, Objetos, Pokémons, Profissões, Times de Futebol e Verbos. Essas opções não comprovam salas ativas nem fornecem palavras, regras de empate ou cálculo de pontos.

**Sobre [2] e Contato [3].** Sobre reúne equipe, ex-integrantes, história e tecnologia, com link para a Onrizon. Descreve multiplayer, chamadas Ajax e desenho em Canvas HTML5 sem plugins. Contato indica FAQ e perfil administrativo, traz nome, e-mail, mensagem de 300×150 px, reCAPTCHA e POST na própria página. Não há confirmação de entrega.

## Fronteira da reconstrução independente

|Evidência|O que permanece em aberto|
|---|---|
|HTML, CSS, logos, textos, cartões e estados|Recomposição dos recursos ausentes e conferência visual em navegador|
|Formulários e validações locais|Sessões, persistência SQLite, recuperação segura, uploads, moderação e envio de contato|
|Links /aprenda/, /regras/, /criar-sala/, /rank/dia/, /praticar/, /sugerir-palavras/, /reclamar-palavras/, /denunciar/, /faq/ e /privacidade/|Conteúdo e fluxos dessas páginas, perfis, resultados e detalhes de desenhos|
|Seletores de amigos, comentários e recados no CSS interno|Indícios de interface, sem fluxo operacional demonstrado|
|Multiplayer e Canvas descritos em [2], tempos e meta na janela de sala|Tela de jogo, ferramentas específicas, chat, palpites, dicas, turnos, pontuação, vitória, gestão de participantes, reconexão e sincronização|

O texto sobre alternar frases e desenhos e exibir álbuns em [1] descreve Gartic Phone. Não serve como regra do jogo principal. WebSocket seria uma escolha futura, sem evidência de uso nas capturas. Para reduzir a incerteza histórica, as referências de maior valor seriam uma partida em curso, a página Aprenda, a criação de sala e uma lista já carregada.

A auditoria termina aqui. Nenhum fluxo foi testado contra um servidor. Não foram iniciados especificação técnica, implementação ou testes do revival.
