import {$} from './layout.js'
import {api,act,date,esc,fail,followFriend,me,message,param,profileLink,refreshCounts,submit} from './client.js'

const run = fn => act(fn)()

function presenceText(friend) {
  if (!friend.online) return 'Offline'
  if (!friend.room) return 'Online'
  if (friend.room.private) return 'Em uma sala privada'
  return `Em uma sala: ${esc(friend.room.name)} (${friend.room.occupied}/${friend.room.capacity})`
}

function bindSocialRefresh(fn, debounce = 120) {
  let timer
  const listener = event => {
    const kind = event.detail?.kind
    if (!['presence', 'friends'].includes(kind)) return
    clearTimeout(timer)
    timer = setTimeout(() => { fn().catch(error => console.debug(error)) }, debounce)
  }
  window.addEventListener('social', listener)
}

export async function friendsPage() {
  const root = $('#friends')
  if (!root || !me.role) return
  let friends = {friends: [], incoming: [], outgoing: [], blocked: []}
  const rooms = new Map()
  let searchRows = []
  let lastQuery = ''
  root.innerHTML = `
    <form class="search" id="friendSearch" role="search">
      <input type="search" name="q" placeholder="Pesquisar por nick..." aria-label="Pesquisar usuários" minlength="2" maxlength="30" required>
      <button>Pesquisar</button>
    </form>
    <p id="friendStatus" role="status"></p>
    <div id="friendResults"></div>
    <h3>Meus amigos <span id="friendCount"></span></h3>
    <div id="friendList"></div>
    <h3>Solicitações recebidas</h3><div id="incomingList"></div>
    <h3>Solicitações enviadas</h3><div id="outgoingList"></div>
    <h3>Bloqueados</h3><div id="blockedList"></div>`

  function person(id, nick) {
    return `<a href="/perfil/${encodeURIComponent(nick)}">${esc(nick)}</a>`
  }

  function renderSearch() {
    const box = $('#friendResults')
    if (!lastQuery) { box.innerHTML = ''; return }
    if (!searchRows.length) { box.innerHTML = '<p>Nenhum usuário encontrado.</p>'; return }
    box.innerHTML = `<h3>Resultados para “${esc(lastQuery)}”</h3>` + searchRows.map(row => {
      const relation = row.relation
      let controls = `<button data-friend-action="block" data-id="${row.id}">Bloquear</button>`
      if (relation === 'none') controls = `<button class="gray" data-friend-action="add" data-id="${row.id}">Adicionar amigo</button>` + controls
      else if (relation === 'friend') controls = '<span>Amigos</span> ' + controls
      else if (relation === 'incoming') controls = `<button class="gray" data-friend-action="accept" data-id="${row.id}">Aceitar</button><button data-friend-action="decline" data-id="${row.id}">Recusar</button>` + controls
      else if (relation === 'outgoing') controls = `<span>Solicitação enviada</span> <button data-friend-action="cancel" data-id="${row.id}">Cancelar</button>` + controls
      return `<div class="friend-row"><b>${person(row.id, row.nick)}</b> ${controls}</div>`
    }).join('')
  }

  function render() {
    const list = $('#friendList')
    rooms.clear()
    for (const friend of friends.friends) if (friend.room) rooms.set(friend.id, friend.room)
    $('#friendCount').textContent = `(${friends.friends.length})`
    list.innerHTML = friends.friends.length ? friends.friends.map(friend => `<div class="friend-row">
      <b>${person(friend.id, friend.nick)}</b>
      <span class="presence ${friend.online ? 'online' : 'offline'}">${presenceText(friend)}</span>
      <div class="friend-actions">
        <button data-friend-action="message" data-id="${friend.id}">Mensagem</button>
        ${friend.room ? `<button class="gray" data-friend-action="follow" data-id="${friend.id}">Seguir / Entrar na sala</button>` : ''}
        <button data-friend-action="remove" data-id="${friend.id}">Remover amigo</button>
        <button data-friend-action="block" data-id="${friend.id}">Bloquear</button>
      </div></div>`).join('') : '<p>Você ainda não tem amigos. Pesquise um nick e envie uma solicitação.</p>'
    $('#incomingList').innerHTML = friends.incoming.length ? friends.incoming.map(user => `<div class="friend-row">
      <b>${person(user.id, user.nick)}</b>
      <button class="gray" data-friend-action="accept" data-id="${user.id}">Aceitar</button>
      <button data-friend-action="decline" data-id="${user.id}">Recusar</button></div>`).join('') : '<p>Nenhuma solicitação recebida.</p>'
    $('#outgoingList').innerHTML = friends.outgoing.length ? friends.outgoing.map(user => `<div class="friend-row">
      <b>${person(user.id, user.nick)}</b>
      <button data-friend-action="cancel" data-id="${user.id}">Cancelar solicitação</button></div>`).join('') : '<p>Nenhuma solicitação enviada.</p>'
    $('#blockedList').innerHTML = friends.blocked.length ? friends.blocked.map(user => `<div class="friend-row">
      <b>${person(user.id, user.nick)}</b>
      <button data-friend-action="unblock" data-id="${user.id}">Desbloquear</button></div>`).join('') : '<p>Nenhum usuário bloqueado.</p>'
  }

  async function load() {
    friends = await api('friends')
    render()
  }

  async function runSearch() {
    const q = $('#friendSearch [name=q]').value.trim()
    if (q.length < 2) throw new Error('Digite ao menos dois caracteres.')
    lastQuery = q
    searchRows = (await api('friends/search?q=' + encodeURIComponent(q))).rows
    renderSearch()
  }

  submit($('#friendSearch'), runSearch)
  root.addEventListener('click', event => {
    const button = event.target.closest('button[data-friend-action]')
    if (!button) return
    const id = Number(button.dataset.id)
    const action = button.dataset.friendAction
    run(async () => {
      if (action === 'add') await api('friends/requests', {id})
      else if (action === 'accept') await api(`friends/requests/${id}/accept`, {})
      else if (action === 'decline') await api(`friends/requests/${id}/decline`, {})
      else if (action === 'cancel') await api(`friends/requests/${id}`, {}, 'DELETE')
      else if (action === 'remove') {
        if (!confirm('Remover esta amizade?')) return
        await api(`friends/${id}`, {}, 'DELETE')
      } else if (action === 'block') {
        if (!confirm('Bloquear este usuário? Amizade, mensagens e interações entre vocês serão impedidas.')) return
        await api('blocks', {id})
      } else if (action === 'unblock') await api(`blocks/${id}`, {}, 'DELETE')
      else if (action === 'message') { location.href = '/mensagens/?u=' + id; return }
      else if (action === 'follow') { await followFriend(id, rooms.get(id)); return }
      else return
      makeStatus(action === 'add' ? 'Solicitação enviada.' : 'Atualizado.')
      await load()
      if (lastQuery) await runSearch()
      await refreshCounts()
    })
  })
  function makeStatus(text) { $('#friendStatus').textContent = text }
  await load()
  bindSocialRefresh(load)
}

export async function friendsSummary() {
  const root = $('#friendsSummary')
  if (!root || !me.role) return
  async function load() {
    const data = await api('friends')
    const online = data.friends.filter(f => f.online)
    root.innerHTML = `<p>${data.friends.length} amigo(s) — ${online.length} online</p>` +
      (online.slice(0, 5).map(f => `<p><span class="presence online"></span>${profileLink(f.nick)} ${f.room ? (f.room.private ? '— em sala privada' : '— ' + esc(f.room.name)) : ''}</p>`).join('')) +
      (data.incoming.length ? `<p><b>${data.incoming.length} solicitação(ões) recebida(s)</b></p>` : '')
  }
  await load()
  bindSocialRefresh(load)
}

let exportPollTimer = null

function clearExportPolling() {
  if (exportPollTimer) {
    clearInterval(exportPollTimer)
    exportPollTimer = null
  }
}

export async function privacyPage() {
  const root = $('#privacySettings')
  if (!root || !me.role) return
  clearExportPolling()
  const [privacy, info, exports] = await Promise.all([api('privacy'), api('privacy/options'), api('exports')])
  const exportLabels = {
    queued: 'Na fila',
    processing: 'Em processamento',
    ready: 'Disponível para download',
    failed: 'Falhou',
    expired: 'Expirada',
  }
  const labels = {
    friendRequests: {everyone: 'Todos', friendsOfFriends: 'Amigos em comum', nobody: 'Ninguém'},
    directMessages: {everyone: 'Todos', friends: 'Somente amigos', nobody: 'Ninguém'},
  }
  root.innerHTML = `<form class="fields" id="privacyForm">
    ${['showOnline', 'showRoom', 'showActivity', 'showPosts'].map(key => `<label>
      <span>${key === 'showOnline' ? 'Mostrar meu status online' : key === 'showRoom' ? 'Mostrar a sala em que estou' : key === 'showActivity' ? 'Mostrar meu histórico de partidas' : 'Mostrar minhas publicações'}</span>
      <span><input type="checkbox" name="${key}" ${privacy[key] ? 'checked' : ''}> <small class="privacy-help">${esc(info.descriptions[key])}</small></span></label>`).join('')}
    <label><span>Quem pode enviar solicitações de amizade</span>
      <select name="friendRequests">${info.options.friendRequests.map(value => `<option value="${value}" ${privacy.friendRequests === value ? 'selected' : ''}>${labels.friendRequests[value]}</option>`).join('')}</select></label>
    <p class="privacy-help">${esc(info.descriptions.friendRequests)}</p>
    <label><span>Quem pode enviar mensagens privadas</span>
      <select name="directMessages">${info.options.directMessages.map(value => `<option value="${value}" ${privacy.directMessages === value ? 'selected' : ''}>${labels.directMessages[value]}</option>`).join('')}</select></label>
    <p class="privacy-help">${esc(info.descriptions.directMessages)}</p>
    <button class="orange">Salvar preferências</button>
  </form>
  <p><small>Privacidade e bloqueio são mecanismos independentes: as opções acima controlam o que outras pessoas podem ver ou iniciar; bloquear alguém é feito na página <a href="/amigos/">Amigos</a> ou no perfil.</small></p>
  <section class="export-panel" id="dataExport" aria-labelledby="exportTitle">
    <h3 id="exportTitle">Exportar meus dados</h3>
    <p>Baixe uma cópia dos seus dados pessoais e conteúdos no Re:Art. O arquivo inclui informações da sua conta, perfil, desenhos e outros conteúdos disponíveis para exportação.</p>
    <div id="exportStatus" class="export-status" role="status" aria-live="polite"></div>
    <div id="exportActions" class="export-actions"></div>
    <div class="export-note"><b>O arquivo inclui</b>
      Informações da conta, perfil e configurações de privacidade; preferências e paleta; desenhos em PNG e os dados originais das operações; galeria offline; publicações e comentários próprios; mensagens privadas e de sala da própria conta; amizades, conquistas, temporadas e replays autorais; versão HTML do perfil para abrir sem internet; manifesto e checksums SHA-256.
    </div>
    <p><small>Aviso: o arquivo pode conter informações pessoais e deve ser armazenado com cuidado. A exportação é privada, fica disponível por 24 horas e depois é removida automaticamente.</small></p>
  </section>`
  function formatSize(bytes) {
    if (!bytes) return '0 B'
    if (bytes >= 1048576) return `${(bytes / 1048576).toFixed(1)} MiB`
    if (bytes >= 1024) return `${Math.ceil(bytes / 1024)} KiB`
    return `${bytes} B`
  }
  function bindExportRequest() {
    const button = $('#requestExport')
    if (!button) return
    button.onclick = act(async () => {
      button.disabled = true
      try {
        const result = await api('exports', {})
        renderExport(result.export)
        if (['queued', 'processing'].includes(result.export.status)) startExportPolling(result.export.id)
      } catch (error) {
        button.disabled = false
        const status = $('#exportStatus')
        if (status) status.innerHTML = `<p class="export-error">${esc(error.message || 'Não foi possível solicitar a exportação.')}</p>`
      }
    })
  }
  function startExportPolling(exportId) {
    clearExportPolling()
    exportPollTimer = setInterval(async () => {
      if (!document.body.contains($('#dataExport'))) { clearExportPolling(); return }
      try {
        const data = await api('exports/' + exportId)
        if (!document.body.contains($('#dataExport'))) { clearExportPolling(); return }
        renderExport(data.export)
        if (!['queued', 'processing'].includes(data.export.status)) clearExportPolling()
      } catch (error) {
        clearExportPolling()
      }
    }, 2000)
  }
  function renderExport(latest) {
    const statusBox = $('#exportStatus')
    const actions = $('#exportActions')
    if (!statusBox || !actions) return
    if (!latest) {
      statusBox.className = 'export-status state-none'
      statusBox.innerHTML = `<p class="export-state"><b>Status:</b> Não solicitada</p>
        <p class="privacy-help">Nenhuma exportação foi solicitada ainda.</p>`
      actions.innerHTML = '<button type="button" class="orange" id="requestExport">Solicitar exportação</button>'
      bindExportRequest()
      return
    }
    const status = latest.status
    statusBox.className = 'export-status state-' + status
    const lines = [`<p class="export-state"><b>Status:</b> ${esc(exportLabels[status] || status)}`
      + (status === 'processing' ? ` <span class="export-progress">${esc(latest.progress)}% — ${esc(latest.stageLabel || '')}</span>` : '') + '</p>']
    if (latest.finishedAt) lines.push(`<p class="privacy-help">Última exportação: ${esc(date(latest.finishedAt))}</p>`)
    else lines.push(`<p class="privacy-help">Solicitada em: ${esc(date(latest.requestedAt))}</p>`)
    if (status === 'queued') lines.push('<p class="privacy-help">Sua solicitação está aguardando a vez de ser processada.</p>')
    if (status === 'processing') lines.push('<p class="privacy-help">O arquivo está sendo montado em segundo plano. Esta página atualiza o estado automaticamente.</p>')
    if (status === 'ready') {
      lines.push(`<p class="privacy-help">Arquivo pronto (${esc(formatSize(latest.sizeBytes))})${latest.expiresAt ? ` · disponível até ${esc(date(latest.expiresAt))}` : ''}.</p>`)
    }
    if (status === 'failed') lines.push(`<p class="export-error">${esc(latest.error || 'Não foi possível gerar a exportação.')}</p>`)
    if (status === 'expired') lines.push('<p class="privacy-help">O arquivo expirou e foi removido por segurança. Solicite uma nova exportação para gerar outro.</p>')
    statusBox.innerHTML = lines.join('')
    if (status === 'ready' && latest.downloadUrl) {
      actions.innerHTML = `<a class="orange export-download" href="${esc(latest.downloadUrl)}" download="${esc(latest.downloadName || 'reart-export.zip')}">Baixar exportação</a>
        <button type="button" class="gray" id="requestExport">Solicitar nova exportação</button>`
      bindExportRequest()
    } else if (status === 'queued' || status === 'processing') {
      actions.innerHTML = '<button type="button" class="orange" disabled>Exportação em andamento</button>'
    } else {
      actions.innerHTML = `<button type="button" class="orange" id="requestExport">${status === 'failed' ? 'Tentar novamente' : 'Solicitar exportação'}</button>`
      bindExportRequest()
    }
  }
  renderExport(exports.latest)
  if (exports.latest && ['queued', 'processing'].includes(exports.latest.status)) startExportPolling(exports.latest.id)
  submit($('#privacyForm'), async () => {
    const form = $('#privacyForm')
    const data = {}
    for (const key of ['showOnline', 'showRoom', 'showActivity', 'showPosts']) data[key] = form.elements[key].checked
    data.friendRequests = form.elements.friendRequests.value
    data.directMessages = form.elements.directMessages.value
    const result = await api('privacy', data, 'PATCH')
    updatePrivacyChecks(result)
    message('Preferências salvas', 'Suas configurações de privacidade foram atualizadas.')
  })
  function updatePrivacyChecks(result) {
    const form = $('#privacyForm')
    for (const key of ['showOnline', 'showRoom', 'showActivity', 'showPosts']) form.elements[key].checked = !!result[key]
    form.elements.friendRequests.value = result.friendRequests
    form.elements.directMessages.value = result.directMessages
  }
}

export async function messagesPage() {
  const root = $('#messages')
  if (!root || !me.role) return
  let selected = Number(param.get('u')) || null
  let selectedUser = null
  let loaded = []
  let currentPage = 1
  let hasMore = false
  let canSend = false
  let reasonText = ''
  let loading = false

  root.innerHTML = `<div class="messages-layout">
    <div class="conversation-panel"><h3>Conversas</h3><div id="conversationList" class="conversation-list">Carregando...</div></div>
    <div class="chat-panel">
      <div id="chatHeader" class="chat-header"></div>
      <div id="chatNotice" class="chat-notice" role="status"></div>
      <button id="loadOlder" class="gray" type="button" hidden>Carregar mensagens mais antigas</button>
      <div id="chatMessages" class="chat-messages"></div>
      <form id="chatForm" class="chat-form" hidden>
        <textarea name="body" maxlength="1000" required placeholder="Escreva uma mensagem..." aria-label="Mensagem"></textarea>
        <button class="orange">Enviar</button>
      </form>
    </div></div>`

  function renderMessages() {
    const box = $('#chatMessages')
    $('#loadOlder').hidden = !hasMore
    $('#chatHeader').innerHTML = selected && selectedUser ? `${profileLink(selectedUser.nick)}` : ''
    $('#chatForm').hidden = !(selected && canSend)
    $('#chatNotice').textContent = selected && canSend === false ? (reasonText || 'Não é possível enviar mensagens para este usuário no momento.') : ''
    if (!selected) { box.innerHTML = '<p>Selecione uma conversa.</p>'; return }
    if (!loaded.length) { box.innerHTML = '<p class="empty">Nenhuma mensagem nesta conversa. Envie a primeira.</p>'; return }
    box.innerHTML = loaded.map(item => `<div class="dm ${item.fromMe ? 'mine' : 'theirs'}" data-id="${item.id}">
      <div class="bubble">${esc(item.body)}</div>
      <small>${date(item.createdAt)} ${!item.fromMe ? `<button type="button" data-report="directMessage" data-id="${item.id}">Denunciar</button>` : ''}</small>
    </div>`).join('')
    box.scrollTop = box.scrollHeight
  }
  function appendUnique(messages) {
    const known = new Set(loaded.map(item => item.id))
    for (const message of messages) if (!known.has(message.id)) { loaded.push(message); known.add(message.id) }
    loaded.sort((a, b) => a.createdAt - b.createdAt || a.id - b.id)
  }

  async function loadConversations() {
    const {rows} = await api('messages')
    const box = $('#conversationList')
    if (!rows.length) {
      box.innerHTML = '<p class="empty">Nenhuma conversa ainda. Abra um perfil ou a área de amigos e use Mensagem.</p>'
      if (!selected) { $('#chatHeader').innerHTML = ''; renderMessages() }
      return
    }
    box.innerHTML = rows.map(row => `<button type="button" class="conversation ${selected === row.user_id ? 'selected' : ''}" data-conversation="${row.user_id}">
      <b>${esc(row.nick)}</b> ${row.unread ? `<span class="unread">${row.unread}</span>` : ''}
      <small>${esc(row.lastSent ? 'Você: ' : '')}${esc(row.lastBody).slice(0, 60)} · ${date(row.lastAt)}</small></button>`).join('')
    if (!selected) selectUser(rows[0].user_id)
  }

  async function loadConversation(uid, page = 1, preserve = false) {
    if (!uid) return
    if (loading) return
    loading = true
    try {
      const data = await api(`messages/${uid}?page=${page}`)
      selected = uid
      selectedUser = data.user
      canSend = data.canSend
      reasonText = data.reason || ''
      if (page === 1) loaded = []
      currentPage = page
      hasMore = data.hasMore
      const incoming = data.messages.map(row => ({
        id: row.id, body: row.body, createdAt: row.createdAt, fromMe: row.fromMe,
        sender: row.sender, recipient: row.recipient,
      }))
      if (page === 1) loaded = incoming
      else appendUnique(incoming)
      if (page > 1) loaded.sort((a, b) => a.createdAt - b.createdAt || a.id - b.id)
      renderMessages()
      refreshCounts()
      document.querySelectorAll('.conversation').forEach(button => button.classList.toggle('selected', Number(button.dataset.conversation) === uid))
      history.replaceState(null, '', '/mensagens/?u=' + uid)
    } finally { loading = false }
  }

  function selectUser(uid) {
    loadConversation(uid, 1).catch(fail)
  }

  $('#conversationList').addEventListener('click', event => {
    const button = event.target.closest('[data-conversation]')
    if (button) selectUser(Number(button.dataset.conversation))
  })
  $('#loadOlder').onclick = () => { loadConversation(selected, currentPage + 1).catch(fail) }
  submit($('#chatForm'), async values => {
    if (!selected) throw new Error('Selecione uma conversa.')
    const body = values.body.trim()
    if (!body) throw new Error('Escreva uma mensagem.')
    await api(`messages/${selected}`, {body})
    await loadConversation(selected, 1)
    await loadConversations()
  })

  let refreshTimer
  window.addEventListener('social', event => {
    if (event.detail?.kind !== 'message') return
    clearTimeout(refreshTimer)
    refreshTimer = setTimeout(async () => {
      try {
        const incoming = event.detail.message
        if (incoming && Number(incoming.sender) === Number(selected)) {
          await loadConversation(selected, 1)
        } else {
          await loadConversations()
        }
      } catch (error) { console.debug(error) }
    }, 80)
  })
  await loadConversations()
  if (selected) await loadConversation(selected, 1)
  else if (!$('#chatMessages').children.length) { selectedUser = null; canSend = false; renderMessages() }
}
