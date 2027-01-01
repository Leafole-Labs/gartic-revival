import {createReplayPlayer} from './replay.js'

const root = document.querySelector('#replayRoot')

async function fetchWithTimeout(path, timeout = 8000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    return await fetch(path, {credentials: 'same-origin', signal: controller.signal})
  } finally {
    clearTimeout(timer)
  }
}

async function load() {
  const token = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '')
  try {
    await fetchWithTimeout('/api/v1/session')
    const response = await fetchWithTimeout('/api/v1/replays/public/' + encodeURIComponent(token))
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data.error || 'Replay indisponível ou link revogado.')
    const replay = data.replay
    document.title = (replay.word ? 'Replay: ' + replay.word + ' - Re:Art' : 'Replay - Re:Art')
    root.textContent = ''
    createReplayPlayer(root, replay)
  } catch (error) {
    const message = error?.name === 'AbortError'
      ? 'Tempo esgotado ao carregar o replay interativo. O conteúdo estático continua disponível.'
      : (error.message || 'Replay indisponível ou link revogado.')
    if (root.children.length || root.textContent.trim()) {
      const notice = document.createElement('p')
      notice.className = 'load-status'
      notice.setAttribute('role', 'status')
      notice.textContent = message
      root.prepend(notice)
      return
    }
    const title = document.createElement('p')
    title.className = 'form-error'
    title.setAttribute('role', 'alert')
    title.textContent = message
    const link = document.createElement('p')
    link.innerHTML = '<a href="/">Voltar ao portal</a>'
    root.append(title, link)
  }
}

load()
