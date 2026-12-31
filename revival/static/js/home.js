import {block, login, home, search} from './layout.js'

export const play = block(home ? 'Jogue agora' : 'Jogar', `
  <form id="play">
    <div class="tabs">
      <input id="nick" placeholder="Nick" aria-label="Nick" required maxlength="18" pattern="[a-zA-Z0-9_]{3,18}" title="Use 3 a 18 letras, números ou sublinhados">
      ${home ? '<input id="filter" placeholder="Buscar Sala..." aria-label="Buscar Sala">' : ''}
      <button type="button" aria-pressed="true" data-tab="0">${home ? 'Salas ' : ''}Padrão</button>
      <button type="button" aria-pressed="false" data-tab="1">${home ? 'Salas ' : ''}Criadas</button>
    </div>
    <div class="room-window"><div id="rooms" aria-label="Salas">Carregando...</div></div>
    <div class="actions">
      <button type="button" class="gray" id="info"><i>i</i> Info Sala</button>
      ${home ? '<button type="button" class="gray" data-later="Praticar"><i>✎</i> Praticar</button>' : ''}
      <button type="button" class="gray" data-later="Criar Sala"><i>+</i> Criar Sala</button>
      <button class="orange">Jogar</button>
    </div>

  </form>`, home ? '<span class="counter"><b>0</b><b>0</b><b>0</b><b>0</b><b>0</b> Jogando agora</span>' : '')

export const highlightsBlock = block('Destaques da Semana',
  '<div id="highlights" class="gallery highlights" aria-live="polite"></div>',
  '<a href="/destaques/">Ver mais</a>')

export const sidebar = block('Login', login) +
  block('Amigos', '<div id="friendsSummary"><p>Entre para ver seus amigos.</p></div><a href="/amigos/">Abrir área de amigos</a>') +
  block('Ranking', '<div class="ranking"></div>')

export function mural(game = false, full = false) {
  return block(game ? 'Mural do Jogo' : 'Mural Livre',
    `<div class="gallery ${game ? 'game' : ''}" data-kind="${game ? 'game' : 'free'}"></div>`,
    full ? '' : `<a href="/${game ? 'mural-jogo' : 'destaques'}/">+ Ver mais</a>`)
}
export const front = play + search(true) + highlightsBlock + mural() + mural(true)
