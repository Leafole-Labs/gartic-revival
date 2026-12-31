import {date, esc} from './client.js'
import {applyStrokeEvent, render} from './paint.js'

const CHECKPOINT_EVERY = 20

function cloneState(state) {
  return {ops: JSON.parse(JSON.stringify(state.ops)), redo: JSON.parse(JSON.stringify(state.redo))}
}

export function createReplayPlayer(container, replay) {
  const events = (replay.events || []).map((event, index) => ({
    seq: event.seq ?? index + 1, atMs: Math.max(0, Number(event.atMs) || 0),
    kind: event.kind, payload: event.payload || {}
  })).sort((a, b) => a.seq - b.seq)
  const lastAt = events.reduce((max, event) => Math.max(max, event.atMs), 0)
  const duration = Math.max(1, Number(replay.durationMs) || 0, lastAt)
  const checkpoints = []
  const builder = {ops: [], redo: []}
  checkpoints.push({index: 0, state: cloneState(builder)})
  for (let i = 0; i < events.length; i++) {
    applyStrokeEvent(builder, {type: events[i].kind, ...events[i].payload})
    if ((i + 1) % CHECKPOINT_EVERY === 0) checkpoints.push({index: i + 1, state: cloneState(builder)})
  }
  container.innerHTML = `<div class="replay-player">
    <div class="replay-meta">
      <h2>${esc(replay.word ? 'Rodada: ' + replay.word : 'Replay da rodada')}</h2>
      <p>${replay.artistNick ? `Artista: <b>${esc(replay.artistNick)}</b> · ` : ''}${replay.ordinal ? `Rodada ${esc(replay.ordinal)}` : ''}
        ${replay.roomName ? ' · ' + esc(replay.roomName) : ''}</p>
      <p><small>${replay.createdAt ? esc(date(replay.createdAt)) + ' · ' : ''}${events.length} evento(s) · ${(duration / 1000).toFixed(1)} s</small></p>
    </div>
    ${replay.state === 'interrupted' ? '<p class="replay-incomplete">Rodada interrompida: este replay pode estar incompleto.</p>' : ''}
    <div class="replay-stage"><canvas id="replayCanvas" width="640" height="480" aria-label="Replay do desenho"></canvas></div>
    <div class="replay-controls">
      <button type="button" id="replayPlay" class="orange">Pausar</button>
      <button type="button" id="replayRestart" class="gray">Reiniciar</button>
      <label>Velocidade <select id="replaySpeed">
        <option value="0.5">0,5x</option><option value="1" selected>1x</option>
        <option value="2">2x</option><option value="4">4x</option>
      </select></label>
      <span id="replayProgressText">0%</span>
    </div>
    <input id="replayTimeline" type="range" min="0" max="${duration}" step="1" value="0" aria-label="Linha do tempo do replay">
    <p id="replayStatus" role="status"></p>
  </div>`
  const player = container.querySelector('.replay-player')
  const canvas = container.querySelector('#replayCanvas')
  const playButton = container.querySelector('#replayPlay')
  const restartButton = container.querySelector('#replayRestart')
  const speedSelect = container.querySelector('#replaySpeed')
  const timeline = container.querySelector('#replayTimeline')
  const progress = container.querySelector('#replayProgressText')
  const status = container.querySelector('#replayStatus')
  const state = {ops: [], redo: []}
  let currentTime = 0, playing = true, lastFrame = 0, frame = 0, applied = 0, destroyed = false
  player.dataset.replayReady = '1'
  player.dataset.playerState = 'playing'

  function appliedCountAt(time) {
    let low = 0, high = events.length
    while (low < high) {
      const mid = (low + high) >> 1
      if (events[mid].atMs <= time) low = mid + 1
      else high = mid
    }
    return low
  }
  function restore(target) {
    target = Math.max(0, Math.min(events.length, target))
    let checkpoint = checkpoints[0]
    for (const item of checkpoints) {
      if (item.index <= target) checkpoint = item
      else break
    }
    const restored = cloneState(checkpoint.state)
    state.ops = restored.ops
    state.redo = restored.redo
    for (let i = checkpoint.index; i < target; i++) {
      const event = events[i]
      applyStrokeEvent(state, {type: event.kind, ...event.payload})
    }
    applied = target
    render(canvas, state.ops)
  }
  function paintControls() {
    timeline.value = String(Math.round(Math.min(duration, currentTime)))
    const percent = Math.min(100, Math.round(currentTime / duration * 100))
    progress.textContent = percent + '%'
    playButton.textContent = playing ? 'Pausar' : 'Continuar'
    player.dataset.playerState = playing ? 'playing' : 'paused'
    player.dataset.position = String(Math.round(currentTime))
    player.dataset.eventsApplied = String(applied)
    if (status) {
      if (!events.length) status.textContent = 'Nenhum evento registrado neste replay.'
      else if (currentTime >= duration) status.textContent = `Fim do replay — ${applied} de ${events.length} eventos.`
      else status.textContent = `${applied} de ${events.length} eventos · ${(currentTime / 1000).toFixed(1)} s / ${(duration / 1000).toFixed(1)} s`
    }
  }
  function updateFrame(force = false) {
    const target = appliedCountAt(Math.min(duration, currentTime))
    if (force || target !== applied) restore(target)
    paintControls()
  }
  function tick(timestamp) {
    if (destroyed || !container.isConnected) return
    if (playing) {
      const delta = lastFrame ? timestamp - lastFrame : 0
      lastFrame = timestamp
      const speed = Number(speedSelect.value) || 1
      currentTime = Math.min(duration, currentTime + delta * speed)
      if (currentTime >= duration) {
        playing = false
        updateFrame(true)
      } else updateFrame()
    } else {
      lastFrame = timestamp
    }
    frame = requestAnimationFrame(tick)
  }
  playButton.onclick = () => {
    if (currentTime >= duration) currentTime = 0
    playing = !playing
    lastFrame = 0
    updateFrame(true)
  }
  restartButton.onclick = () => {
    currentTime = 0; playing = true; lastFrame = 0
    updateFrame(true)
  }
  speedSelect.onchange = () => { lastFrame = 0 }
  timeline.oninput = () => {
    currentTime = Math.min(duration, Math.max(0, Number(timeline.value) || 0))
    lastFrame = 0
    updateFrame(true)
  }
  restore(0)
  paintControls()
  if (playing) frame = requestAnimationFrame(tick)
  return {
    destroy() { destroyed = true; cancelAnimationFrame(frame) },
    get state() { return {time: currentTime, applied, playing, duration} },
    seek(time) { currentTime = Math.min(duration, Math.max(0, time)); updateFrame(true) },
    setPlaying(value) { playing = !!value; lastFrame = 0; paintControls() }
  }
}
