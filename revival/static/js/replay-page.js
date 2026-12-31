import {createReplayPlayer} from './replay.js'

const root = document.querySelector('#replayRoot')

async function load() {
  const token = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '')
  await fetch('/api/v1/session', {credentials: 'same-origin'})
  const response = await fetch('/api/v1/replays/public/' + encodeURIComponent(token), {credentials: 'same-origin'})
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.error || 'Replay indisponível ou link revogado.')
  const replay = data.replay
  document.title = (replay.word ? 'Replay: ' + replay.word + ' - Re:Art' : 'Replay - Re:Art')
  root.textContent = ''
  createReplayPlayer(root, replay)
}

load().catch(error => {
  root.textContent = ''
  const title = document.createElement('p')
  title.className = 'form-error'
  title.setAttribute('role', 'alert')
  title.textContent = error.message || 'Replay indisponível ou link revogado.'
  const link = document.createElement('p')
  link.innerHTML = '<a href="/">Voltar ao portal</a>'
  root.append(title, link)
})
