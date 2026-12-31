export const home = location.pathname === '/'
export const $ = selector => document.querySelector(selector)
export const block = (name, body, extra = '') => `
  <section><div class="bar"><h1>${name}</h1>${extra}</div>
  <div class="content">${body}</div></section>`

export const later = text => `<button type="button" data-later="${text}">${text}</button>`

function menu(name, items) {
  return `<details><summary>${name}</summary><div class="popup">${items}</div></details>`
}

export const login = `
  <form class="login" data-feature="Login" autocomplete="off">
    <input aria-label="Login" placeholder="Login" required pattern="[A-Za-z0-9_]{3,18}" title="Use 3 a 18 letras, números ou sublinhados">
    <input aria-label="Senha" type="password" autocomplete="current-password" placeholder="Senha" required maxlength="128">
    ${later('Esqueci minha senha')}
    <div><button class="orange">Login</button><a class="gray" href="/cadastro/">Cadastrar</a></div>
  </form>`

export const search = (art = false) => `
  <form class="search">
    <input type="search" placeholder="Buscar${art ? ' no Re:Art' : ''}..." aria-label="Buscar no portal" maxlength="60" required>
    <button>OK</button>
    <label><input type="radio" name="type" value="nick" ${art ? '' : 'checked'}> Nick</label>
    <label><input type="radio" name="type" value="art" ${art ? 'checked' : ''}> Desenho</label>
  </form>`

export function shell() {
  document.body.className = home ? 'home' : 'internal'
  const logo = `<a class="logo" href="/"><img src="/static/img/${home ? 'logoHome2x' : 'logoGtc10'}.png" width="${home ? 228 : 151}" height="${home ? 82 : 58}" alt="Re:Art"></a>`
  $('header').innerHTML = `
    ${home ? `<div class="mast"><div class="wrap">${logo}</div></div>` : ''}
    <div class="blue"><div class="wrap">
      ${home ? '' : logo}
      <nav aria-label="Principal">
        ${home ? '<a href="/">Home</a>' : ''}
        <a href="/cadastro/">Cadastro</a>
        ${menu('Jogo', ['Aprenda','Regras','Criar Sala','Rank do Dia (Pontos)'].map(later).join('') + '<a href="/temporadas/">Temporadas</a>')}
        ${menu('Desenhos', later('Criar Novo') + '<a href="/meus-desenhos/">Meus desenhos</a><a href="/lixeira/">Lixeira</a><a href="/replays/">Meus replays</a><a href="/mural-jogo/">Mural do Jogo</a><a href="/destaques/">Destaques do Dia</a>')}
        <a href="/amigos/">Amigos <span id="friendBadge" class="nav-badge" hidden></span></a>
        <a href="/mensagens/">Mensagens <span id="msgBadge" class="nav-badge" hidden></span></a>
        <a href="/contato/">Contato</a>
        ${menu('Ajude', ['Sugerir Palavras','Reclamar Palavras','Denunciar'].map(later).join(''))}
        <a href="/sobre/">Sobre</a>
      </nav>
      <div class="tools">
        ${menu('<span aria-label="Busca" role="img">⚲</span>', search())}
        ${home ? '' : menu('Login', login)}
        <a href="https://github.com/Leafole-Labs/gartic-revival" target="_blank" rel="noopener">GitHub do Projeto</a>
      </div>
    </div></div>`
  $('footer').innerHTML = `
    <div class="wrap bottom"><span>Esse é um projeto independente e não tem ligação com o Gartic da onrizon.</span>
      <a href="/contato/">Contato</a>${later('Regras')}<button data-privacy>Privacidade</button>
      <a href="/privacidade/">Política de Privacidade</a><a href="/termos/">Termos de Serviço</a>
      <a href="/diagnostico/">Diagnóstico</a>
      <div id="connectionStatus" class="conn-status" role="status" aria-live="polite" hidden></div>
    </div>`
}

export function updateBadges(counts = {}) {
  for (const [id, value] of [['friendBadge', counts.incomingRequests], ['msgBadge', counts.unreadMessages]]) {
    const node = document.getElementById(id)
    if (!node) continue
    const number = Number(value) || 0
    node.hidden = number <= 0
    node.textContent = number > 99 ? '99+' : String(number)
  }
}
