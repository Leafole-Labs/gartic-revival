# Etapa 4 • verificação da interface

As imagens de referência mostram o que o Chrome conseguiu renderizar localmente com o corpo de saved_resource e o estilo_home ou estilo_internas de cada pasta. Scripts e quadros foram excluídos, imagens disponíveis foram incorporadas e a rede externa foi bloqueada. São renderizações incompletas do acervo, não fotografias do portal em produção. Todas as imagens mostram a primeira tela, com 940 px de altura.

|Página|Referência local|Portal em 1366 px|Portal em 360 px|
|---|---|---|---|
|Home|[Pasta 1](capturas/archive0.png)|[Desktop](capturas/1366-0.png)|[Celular](capturas/360-0.png)|
|Sobre|[Pasta 2](capturas/archive1.png)|[Desktop](capturas/1366-1.png)|[Celular](capturas/360-1.png)|
|Contato|[Pasta 3](capturas/archive2.png)|[Desktop](capturas/1366-2.png)|[Celular](capturas/360-2.png)|
|Mural Livre|[Pasta 4](capturas/archive3.png)|[Desktop](capturas/1366-3.png)|[Celular](capturas/360-3.png)|
|Cadastro|[Pasta 5](capturas/archive4.png)|[Desktop](capturas/1366-4.png)|[Celular](capturas/360-4.png)|

[Info Sala](capturas/info.png) • [Home em 800 px](capturas/tablet.png)

## Comparação

- Em 1366 px, a grade inicia em x=150. São 1066 px, com colunas de 734 e 306 px. A lista da home tem 666 × 172 px, começa em (175,349) contra (176,349) no acervo. A lista interna tem 257 × 340 px dentro de uma janela rolável de 215 px, como indicam os seletores distintos do CSS. Começa em (926,234) contra (928,234) nas internas sem anúncio. O espaço publicitário de 90 px do Cadastro foi omitido.
- A home mantém a faixa amarela externa, topo azul alto, menu, busca, login, murais, divulgação e ranking de demonstração. As internas usam menu condensado, login suspenso e painel lateral de jogo. Reutilizados logoHome2x.png, logoGtc10.png e icon_foto_fechar.png. A janela usa o botão maior para fechamento.
- Fundos, barras, botões e ícones ausentes receberam substitutos em CSS e caracteres. PF DIN não foi localizada. A fonte usa alternativas condensadas do sistema e Arial. As 18 ilustrações SVG locais substituem miniaturas ausentes. Sobre e avisos do cadastro foram resumidos. Rodapé reduzido, sem incorporações de terceiros. Não foram reproduzidos anúncios, rastreamento nem reCAPTCHA.
- Os controles não integrados informam a indisponibilidade ou estão desativados. Busca e ocupação usam somente exemplos. Login, cadastro e contato não enviam dados. A política de senha no cadastro segue a decisão do revival. A faixa Gartic.io e as promoções identificadas levam a sites externos. Não foram testados os serviços de terceiros.

## Reprodução

Com o servidor rodando, executar da raiz **python validacao/navegador.py** em ambiente com Playwright para Python e Google Chrome instalados. São ferramentas externas de validação já disponíveis na máquina. O aplicativo não depende delas. Para outra porta, definir REVIVAL_ORIGIN no ambiente do teste. O script grava novas capturas em data/visual.

O teste abriu as cinco rotas em 360, 768, 800, 1024, 1066 e 1366 px. Verificou largura do documento, imagens, seleção e pesquisa de salas, Info Sala, Escape, Jogar, busca de desenho, menu, ampliação, e-mails divergentes, validação local dos formulários, âncora da história, retorno pelo logo e diagnóstico WebSocket. Foram conferidas visualmente capturas de desktop e de celular. Não houve teste em dispositivo físico, Safari ou Firefox. As referências não permitem afirmar fidelidade pixel a pixel.

Arquivos de interface em revival/static com index.html, diagnostic.html, css/portal.css, css/blocks.css, js/layout.js, js/home.js, js/internal.js, js/portal.js e img/. Backend ajustado em revival/app.py e revival/routes.py. Teste adicional em tests/test_server.py. Documentação em README.md e ROADMAP.md. Nenhuma alteração no schema.

## Revalidação das Etapas 6 e 7

Em 30/12/2026, com o portal integrado, `validacao/navegador.py` confirmou novamente os 30 layouts (5 rotas × 6 larguras) e o diagnóstico, sem alteração das medidas ou da identidade visual. O script passou a aguardar explicitamente o diálogo Info Sala, que agora busca o registro real antes de abrir. `validacao/funcional.py` percorreu o fluxo completo em dois contextos Chrome (conta, prática, publicação, partida privada, moderação, recuperação e sessão entre abas) com dados temporários; o relatório consolidado está em [INTEGRACAO.md](../INTEGRACAO.md).

Na Etapa 7, os dois scripts foram repetidos em **Chrome 159** e **Microsoft Edge 159**, com os mesmos 30 layouts e fluxo funcional aprovados. `validacao/compatibilidade.py` verificou ainda teclado (menus e modal), validação local, XSS armazenado/refletido e falha simulada do ranking nos dois navegadores. Firefox não estava instalado e Safari não estava disponível; toque físico e zoom 200% não foram testados. Ver [TESTES_COMPLETOS.md](TESTES_COMPLETOS.md).

## Ajuste visual da Etapa 8

A pedido do responsável, foram removidas as propagandas externas da interface: a faixa superior (promoção Gartic.io com botão JOGAR que abria `gartic.io` em nova aba), o banner StopotS, a imagem Gartic Phone da lateral, os blocos “Notícias do acervo” e “Jogue também” do rodapé, o link `Gartic.io`, o menu “Nossos Apps”, o link “Nosso Canal” (YouTube) e o CSS correspondente. No lugar, o cabeçalho exibe o link “GitHub do Projeto” para `https://github.com/Leafole-Labs/gartic-revival`. O copyright `Gartic.com.br` foi retirado do rodapé e substituído pelo aviso legal “Esse é um projeto independente e não tem ligação com o Gartic da onrizon.”. A identidade visual, a grade de 1066 px e as colunas foram preservadas; a remoção da faixa deslocou o conteúdo verticalmente em 52 px: home em y=297 e internas em y=182 (antes 349 e 234), mantendo 666×172 e 257×340 e lateral de 306 px. `validacao/navegador.py` confirmou 30 layouts OK em Chrome e Edge; `validacao/compatibilidade.py` confirmou ausência de propagandas/`gartic.io`/`Gartic.com.br`, presença do aviso legal, texto padrão de Privacidade (“caixa do operador local”) e, no modo `GARTIC_EMAIL=YES`, Privacidade informando caixa de entrada (ou spam) do e-mail cadastrado e botão de recuperação “Enviar link por e-mail”. As capturas em `validacao/capturas/` permanecem como referência histórica anterior às remoções. Ver [STATUS_FINAL.md](../STATUS_FINAL.md).

## Adendo 0.7 ? novas p?ginas e componentes

A vers?o 0.7 preservou a grade e a identidade visual existentes e acrescentou: tela de configura??o inicial em `/` (`setup.html`/`setup.js`), painel administrativo em `/admin/` (`admin.js`), ?rea de amigos em `/amigos/`, mensagens privadas em `/mensagens/`, privacidade em `/configuracoes/`, p?ginas legais reais em `/termos/` e `/privacidade/` (`terms.html`, `privacy.html`, `legal.css`), indicadores/badges no cabe?alho, Destaques da Semana na home, a??es de curtir/comentar no modal da galeria e ?rea de amigos no perfil. A valida??o em contextos independentes de Chrome e Edge est? em `validacao/social_0_7.py`; a compatibilidade/regress?o anterior continua em `funcional.py` e `compatibilidade.py`, agora com cria??o do administrador inicial no banco tempor?rio.

A revisão pós-0.7 também adiciona ao painel os botões **Tornar moderador / Remover administração** e a conversa com a conta reservada **SISTEMA**, que envia a mensagem de decisão da denúncia em `/mensagens/`. O perfil de SISTEMA não mostra ações sociais nem publicações; `social_0_7.py` verifica o fluxo em Chrome e Edge.

## Adendo 0.8.0 — editor 2.0, replays, espectador e gamificação

A versão 0.8 preservou a grade, a paleta histórica de 20 cores e a identidade visual, acrescentando de forma responsiva: ferramentas geométricas e de camadas no editor (painel compacto abaixo do canvas para não reduzir a área de desenho), paleta personalizada com seletor de cor e favoritas, player de replay com controles nativos e timeline, página pública `/replay/{token}`, página `/assistir/{code}` com papéis visuais “Jogador”/“Espectador”, páginas `/conquistas/`, `/temporadas/` e `/replays/`, indicador de conexão no cabeçalho, notificação toast de conquistas e seção de backup/restauração no `/admin/` (visível apenas com `canRestore`, com formulários, integridade, download e confirmação `RESTAURAR`). A validação de navegador 0.8 está em `validacao/versao_0_8.py` (Chrome e Edge) e a regressão 0.7 em `funcional.py` (Chrome), `social_0_7.py` (Chrome) e `compatibilidade.py` (Chrome e Edge). O layout continua sem propagandas externas e com o aviso legal independente no rodapé.

## Adendo 0.8.1 — seção CONTEÚDO DENUNCIADO no painel administrativo

O painel `/admin/` manteve a paleta azul/branca, bordas, gradientes, tipografia e componentes existentes. Cada denúncia apresenta, na ordem: seção azul destacada **CONTEÚDO DENUNCIADO** (tipo, estado, autor/ID, data original, destinatário/conversa/publicação/sala, estado atual, captura da evidência, link contextual, bloco azul de evidência preservada e bloco âmbar de conteúdo atual), **Informações da denúncia** com a justificativa em bloco próprio e aviso de que não é o conteúdo original, **Informações do denunciante**, **Contexto adicional** com lista limitada de mensagens vizinhas (denunciada destacada) e **Ações administrativas**. Textos longos usam `pre-wrap`/quebra de palavra; todo conteúdo é renderizado como texto escapado (sem HTML executável). A validação em Chrome e Edge está em `validacao/denuncias_0_8_1.py`; a regressão social/admin foi revalidada em `social_0_7.py` (Chrome).
