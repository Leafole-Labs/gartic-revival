import {$} from './layout.js'
import {api,act,date,esc,fail,me,modal,profileLink,submit} from './client.js'
import {createReplayPlayer} from './replay.js'

const METRIC_LABELS = {
  games_finished:'Partidas concluídas', drawings_created:'Desenhos realizados',
  correct_guesses:'Acertos em partidas', published_drawings:'Desenhos publicados no mural',
  comments_created:'Comentários publicados', friends_accepted:'Amizades aceitas',
}

export async function achievementsPage() {
  const root = $('#achievements')
  if (!root) return
  const fallback = root.innerHTML
  let data
  try {
    data = await api('achievements')
  } catch (error) {
    if (!fallback.trim()) root.innerHTML = '<p class="load-status" role="status">Não foi possível carregar as conquistas agora.</p>'
    if (!root.querySelector('.load-status')) {
      const notice = document.createElement('p')
      notice.className = 'load-status'
      notice.setAttribute('role', 'status')
      notice.textContent = 'Não foi possível atualizar as conquistas agora. O conteúdo disponível continua visível.'
      root.prepend(notice)
    }
    return false
  }
  const groups = new Map()
  for (const row of data.rows) {
    if (!groups.has(row.category)) groups.set(row.category, [])
    groups.get(row.category).push(row)
  }
  root.innerHTML = `<p class="achievement-summary">${data.unlockedCount} de ${data.total} conquistas desbloqueadas.
    ${me.role ? 'Elas são concedidas automaticamente pelas ações reais no portal e nas partidas.' : 'Entre em uma conta para desbloquear e acompanhar suas conquistas.'}</p>
    ${[...groups.entries()].map(([category, rows]) => `<h3>${esc(category)}</h3>
      <div class="achievement-grid">${rows.map(row => `<article class="achievement ${row.unlocked ? 'unlocked' : 'locked'}" data-achievement="${esc(row.code)}">
        <h4>${esc(row.title)}</h4>
        <p>${esc(row.description)}</p>
        <small>${row.unlocked ? `Desbloqueada em ${esc(date(row.unlockedAt))}` : `Meta: ${esc(METRIC_LABELS[row.metric] || row.metric)} — ${row.threshold}`}</small>
      </article>`).join('')}</div>`).join('')}`
  return true
}

function seasonLabel(season) {
  const start = new Date(season.startsAt).toLocaleDateString('pt-BR')
  const end = new Date(season.endsAt).toLocaleDateString('pt-BR')
  const kind = season.kind === 'weekly' ? 'Semanal' : 'Mensal'
  return `${kind} ${start} a ${end}${season.current ? ' (atual)' : ''}`
}

export async function seasonsPage() {
  const root = $('#seasonsPage')
  if (!root) return
  const fallback = root.innerHTML
  let kind = 'weekly', seasonId = null, page = 1, query = ''
  root.innerHTML = `<div class="season-toolbar">
      <label>Período <select id="seasonKind"><option value="weekly">Semanal</option><option value="monthly">Mensal</option></select></label>
      <label>Temporada <select id="seasonChoice"><option value="">Carregando…</option></select></label>
    </div>
    <div id="seasonInfo"></div>
    <form id="seasonSearch" class="search"><input type="search" name="q" placeholder="Buscar nick" aria-label="Buscar no ranking sazonal" maxlength="60"><button>Buscar</button></form>
    <div id="seasonRanking"><p>Carregando classificação…</p></div>`
  async function loadSeasons(preferred = null) {
    const data = await api('seasons?kind=' + kind + '&page=1')
    const rows = data.rows
    const active = rows.find(row => row.current) || rows[0]
    seasonId = preferred && rows.some(row => row.id === preferred) ? preferred : (active ? active.id : null)
    const select = $('#seasonChoice')
    select.innerHTML = rows.map(row => `<option value="${row.id}" ${row.id === seasonId ? 'selected' : ''}>${esc(seasonLabel(row))}</option>`).join('') ||
      '<option value="">Sem temporadas</option>'
    await loadRanking(1)
  }
  async function loadRanking(targetPage = 1) {
    page = targetPage
    const box = $('#seasonRanking')
    if (!seasonId) {
      $('#seasonInfo').textContent = ''
      box.innerHTML = '<p>Sem temporadas disponíveis.</p>'
      return
    }
    const data = await api(`seasons/${seasonId}/ranking?page=${page}&q=${encodeURIComponent(query)}`)
    const season = data.season
    $('#seasonInfo').innerHTML = `<p><b>${esc(seasonLabel(season))}</b> · ${esc(new Date(season.startsAt).toLocaleString('pt-BR'))} até ${esc(new Date(season.endsAt).toLocaleString('pt-BR'))}</p>
      <p><small>Pontuação: créditos legítimos de partidas finalizadas e classificadas dentro do período. Empates de pontos compartilham a mesma posição; vitórias, partidas e nick organizam a exibição. Contas suspensas/desativadas e partidas interrompidas não pontuam.</small></p>
      ${data.me ? `<p class="season-me"><b>Sua posição:</b> ${data.me.position ? '#' + data.me.position : 'sem partidas'} · ${data.me.points} pts · ${data.me.wins} vitória(s) · ${data.me.games} partida(s)</p>` : ''}`
    box.innerHTML = data.rows.length ? `<div class="season-table"><div class="season-row head"><span>Posição</span><span>Jogador</span><span>Pontos</span><span>Vitórias</span><span>Partidas</span></div>
      ${data.rows.map(row => `<div class="season-row" data-position="${row.position}"><span>#${row.position}</span><span>${profileLink(row.nick)}</span><span>${row.points}</span><span>${row.wins}</span><span>${row.games}</span></div>`).join('')}</div>` : '<p>Nenhuma partida pontuou nesta temporada ainda.</p>'
    const nav = document.createElement('div')
    nav.className = 'topics'
    if (page > 1) {
      const previous = document.createElement('button'); previous.className = 'gray'; previous.textContent = 'Anterior'
      previous.onclick = act(() => loadRanking(page - 1)); nav.append(previous)
    }
    if (data.hasMore) {
      const next = document.createElement('button'); next.className = 'gray'; next.textContent = 'Próxima'
      next.onclick = act(() => loadRanking(page + 1)); nav.append(next)
    }
    box.append(nav)
  }
  $('#seasonKind').onchange = act(() => { kind = $('#seasonKind').value; return loadSeasons() })
  $('#seasonChoice').onchange = act(() => { seasonId = Number($('#seasonChoice').value); return loadRanking(1) })
  submit($('#seasonSearch'), async values => { query = (values.q || '').trim(); await loadRanking(1) })
  try {
    await loadSeasons()
  } catch (error) {
    if (fallback.trim()) root.innerHTML = fallback
    else root.innerHTML = '<p class="load-status" role="status">Não foi possível carregar as temporadas agora.</p>'
    if (!root.querySelector('.load-status')) {
      const notice = document.createElement('p')
      notice.className = 'load-status'
      notice.setAttribute('role', 'status')
      notice.textContent = 'Não foi possível atualizar as temporadas agora. O conteúdo disponível continua visível.'
      root.prepend(notice)
    }
    return false
  }
  return true
}

export async function replaysPage() {
  const root = $('#replays')
  if (!root || !me.role) return
  let page = 1
  let player = null
  root.innerHTML = '<div id="replayList">Carregando…</div>'
  function sizeText(bytes) { return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MiB' : Math.ceil(bytes / 1024) + ' KiB' }
  function rowHtml(item) {
    const share = item.shareUrl ? `<p><label>Link compartilhado <input readonly value="${esc(location.origin + item.shareUrl)}" aria-label="Link do replay"></label>
      <a href="${esc(item.shareUrl)}" target="_blank" rel="noopener">Abrir página pública</a></p>` : ''
    return `<div class="replay-row" data-replay="${item.id}">
      <h3>Rodada ${esc(item.ordinal)} — ${esc(item.word || 'sem palavra')}</h3>
      <p>${esc(item.roomName || 'Sala')} · ${esc(date(item.createdAt))} · ${(item.durationMs / 1000).toFixed(1)} s · ${item.eventCount} evento(s)
        · ${item.state === 'complete' ? 'Completo' : 'Interrompido'} · ${item.shared ? 'Compartilhado' : 'Privado'}</p>
      <p><button type="button" data-replay-watch="${item.id}">Assistir</button>
        ${item.state !== 'complete' ? '<span class="replay-private-note">Rodada interrompida: não pode ser compartilhada.</span>'
          : item.shared ? `<button type="button" data-replay-share="${item.id}" data-shared="1">Revogar link</button>`
          : `<button type="button" data-replay-share="${item.id}" data-shared="0">Compartilhar</button>`}</p>
      ${share}
    </div>`
  }
  async function load(targetPage = page) {
    page = targetPage
    const data = await api('replays?page=' + page)
    const list = $('#replayList')
    list.innerHTML = data.rows.length ? data.rows.map(rowHtml).join('') : '<p>Nenhum replay ainda. Jogue uma partida como desenhista para gerar seu primeiro replay.</p>'
    const nav = document.createElement('div')
    nav.className = 'topics'
    if (page > 1) {
      const previous = document.createElement('button'); previous.className = 'gray'; previous.textContent = 'Anterior'
      previous.onclick = act(() => load(page - 1)); nav.append(previous)
    }
    if (data.hasMore) {
      const next = document.createElement('button'); next.className = 'gray'; next.textContent = 'Próxima'
      next.onclick = act(() => load(page + 1)); nav.append(next)
    }
    list.append(nav)
  }
  root.addEventListener('click', event => {
    const watch = event.target.closest('[data-replay-watch]')
    if (watch) {
      act(async () => {
        const data = await api('replays/' + watch.dataset.replayWatch)
        modal('Replay da rodada', '<div id="replayModal"></div>')
        player?.destroy()
        player = createReplayPlayer($('#replayModal'), data.replay)
        const dialog = $('dialog')
        dialog.addEventListener('close', () => { player?.destroy(); player = null }, {once: true})
      })()
      return
    }
    const share = event.target.closest('[data-replay-share]')
    if (share) {
      act(async () => {
        const id = share.dataset.replayShare
        if (share.dataset.shared === '1') {
          if (!confirm('Revogar o link compartilhado? Ele deixará de funcionar imediatamente.')) return
          await api('replays/' + id + '/share', {}, 'DELETE')
        } else {
          await api('replays/' + id + '/share', {})
        }
        await load(page)
      })()
    }
  })
  await load(1)
}
