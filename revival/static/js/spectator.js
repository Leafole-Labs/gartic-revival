import {$} from './layout.js'
import {api,act,backoffDelay,esc,setConnection,sync} from './client.js'
import {applyStrokeEvent,render} from './paint.js'

const labels = {waiting:'Aguardando jogadores', countdown:'Preparação', drawing:'Desenhando',
  interval:'Intervalo', result:'Resultado', saving:'Gravação pendente'}

export async function spectatorPage() {
  const root = $('#spectator')
  if (!root) return
  const code = decodeURIComponent(location.pathname.split('/')[2] || '')
  root.innerHTML = `<div class="spectator-head">
      <span class="role-badge spectator">Espectador</span>
      <h2 id="spectatorRoom">Sala</h2>
      <span id="spectatorStatus" role="status">Carregando…</span>
    </div>
    <p id="spectatorPhase" class="spectator-phase">Aguardando partida…</p>
    <div class="spectator-actions">
      <button type="button" id="spectatorLeave" class="gray">Sair</button>
      <button type="button" id="joinNext" class="orange" hidden>Entrar na próxima partida</button>
    </div>
    <div class="spectator-layout">
      <div class="spectator-stage"><canvas id="paper" width="640" height="480" aria-label="Desenho da partida"></canvas></div>
      <div class="spectator-side">
        <h3>Jogadores</h3><div id="players"></div>
        <h3>Espectadores</h3><div id="spectators"></div>
      </div>
    </div>`
  const paper = $('#paper')
  let ws = null, stopped = false, attempt = 0, timer = null, ping = null
  let version = null, parts = '', state = {ops: [], redo: []}, roomInfo = null
  let password = undefined, currentState = null, deadline = 0

  function setStatus(text) { const node = $('#spectatorStatus'); if (node) node.textContent = text }
  function renderPhase() {
    const node = $('#spectatorPhase')
    if (!node || !currentState) return
    const event = currentState
    const artist = event.players?.find(player => player.id === event.artist)?.nick
    const bits = [labels[event.phase] || event.phase]
    if (event.theme) bits.push('Tema: ' + event.theme)
    if (artist && event.phase === 'drawing') bits.push('Desenha: ' + artist)
    if (event.word) bits.push('Palavra: ' + event.word)
    if (deadline > performance.now() && ['drawing','interval','result','countdown'].includes(event.phase)) {
      bits.push(Math.ceil((deadline - performance.now()) / 1000) + ' s')
    }
    node.textContent = bits.filter(Boolean).join(' • ')
  }
  function update(event) {
    currentState = event
    deadline = performance.now() + (event.remaining || 0) * 1000
    renderPhase()
    const players = event.players || []
    $('#players').innerHTML = players.length ? players.map(player => `<p class="spectator-player ${player.id === event.artist ? 'artist' : ''}">
      <span class="role-badge player">Jogador</span> <b>${esc(player.nick)}</b> · ${player.score} pts
      ${player.id === event.artist ? '· Desenhista' : ''}${player.guessed ? ' · Acertou' : ''}${!player.online ? ' · (ausente)' : ''}${player.playing ? '' : ' · assistindo'}
    </p>`).join('') : '<p>Sem jogadores.</p>'
    const spectators = event.spectators || []
    $('#spectators').innerHTML = spectators.length ? spectators.map(item =>
      `<p><span class="role-badge spectator">Espectador</span> ${esc(item.nick)}${item.online ? '' : ' (ausente)'}</p>`).join('') : '<p>Nenhum espectador.</p>'
    const join = $('#joinNext')
    join.hidden = !event.finished
    join.disabled = !event.finished
    root.dataset.phase = event.phase
    root.dataset.finished = event.finished ? '1' : '0'
    root.dataset.spectator = '1'
  }
  async function enter(initial = false) {
    try {
      const result = await api(`rooms/${encodeURIComponent(code)}/spectate`, password !== undefined ? {password} : {})
      roomInfo = result
      if (initial) $('#spectatorRoom').textContent = result.room?.name || 'Sala'
    } catch (error) {
      if (initial && error.status === 403 && /senha/i.test(error.message)) {
        const value = prompt('Esta sala é protegida. Informe a senha para assistir:')
        if (value === null) throw new Error('Entrada como espectador cancelada.')
        password = value
        return enter(initial)
      }
      throw error
    }
  }
  async function revalidateAndConnect() {
    if (stopped) return
    try {
      await enter(false)
      connect()
    } catch (error) {
      if ([401, 403, 404, 409].includes(error.status)) {
        stopped = true
        setConnection('spectator', 'offline')
        setStatus(error.message || 'Não foi possível continuar assistindo.')
      } else scheduleReconnect()
    }
  }
  function scheduleReconnect() {
    if (stopped) return
    attempt += 1
    setConnection('spectator', 'reconnecting')
    setStatus('Reconexão automática…')
    clearTimeout(timer)
    timer = setTimeout(revalidateAndConnect, backoffDelay(attempt))
  }
  function connect() {
    if (stopped || (ws && ws.readyState <= 1)) return
    setConnection('spectator', 'connecting')
    setStatus('Conectando como espectador…')
    version = null; parts = ''; state = {ops: [], redo: []}
    ws = new WebSocket(location.origin.replace(/^http/, 'ws') + '/ws/v1')
    ws.onopen = () => ws.send(JSON.stringify(sync(code)))
    ws.onmessage = ({data}) => {
      let event
      try { event = JSON.parse(data) } catch { return }
      if (event.version !== undefined) {
        if (version !== null && event.version !== version + 1) {
          ws.close(4001, 'Ressincronizar')
          return
        }
        version = event.version
      }
      switch (event.type) {
        case 'ready':
          attempt = 0
          setConnection('spectator', 'online')
          setStatus('Assistindo em tempo real')
          break
        case 'snapshot':
          parts = ''; state = {ops: [], redo: []}; render(paper, state.ops); break
        case 'board':
          parts += event.part; break
        case 'state':
          if (parts) {
            try { state = {ops: JSON.parse(parts), redo: []} } catch { state = {ops: [], redo: []} }
            parts = ''
            render(paper, state.ops)
          }
          update(event); break
        case 'chat': case 'answer': case 'hide': break
        case 'error':
          setStatus(event.code); break
        default:
          if (['begin','points','fill','shape','layer','undo','redo','clear','end'].includes(event.type)) {
            applyStrokeEvent(state, event)
            render(paper, state.ops)
          }
      }
    }
    ws.onclose = event => {
      clearInterval(ping)
      ws = null
      if (stopped) return
      setConnection('spectator', 'reconnecting')
      scheduleReconnect()
    }
    ws.onerror = () => { try { ws?.close() } catch {} }
  }
  $('#joinNext').onclick = act(async () => {
    let payload = {}
    if (roomInfo?.protected) {
      const value = password !== undefined ? password : prompt('Senha da sala para entrar como jogador:')
      if (value === null) return
      payload = {password: value}
    }
    try {
      await api(`rooms/${encodeURIComponent(code)}/join`, payload)
      stopped = true
      clearTimeout(timer); clearInterval(ping)
      try { ws?.close() } catch {}
      location.href = '/jogar/' + encodeURIComponent(code)
    } catch (error) {
      setStatus(error.message)
      throw error
    }
  })
  $('#spectatorLeave').onclick = act(async () => {
    stopped = true
    clearTimeout(timer); clearInterval(ping)
    try { ws?.close() } catch {}
    try { await api(`rooms/${encodeURIComponent(code)}/leave`, {}) } catch {}
    location.href = '/'
  })
  try {
    await enter(true)
    connect()
  } catch (error) {
    stopped = true
    setConnection('spectator', 'offline')
    root.innerHTML = `<div class="error-state"><p class="form-error" role="alert">${esc(error.message)}</p>
      <p><a href="/">Voltar ao portal</a></p></div>`
  }
  setInterval(renderPhase, 500)
}
