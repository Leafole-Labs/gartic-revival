import {$,block} from './layout.js'
import {act,api,categoryOptions,date,esc,me,modal,pager,profileLink,submit,values} from './client.js'
import {render} from './paint.js'

function cardContent(item) {
  return `<b>${esc(item.title)}</b><canvas width="170" height="128"></canvas>
    <span>${esc(item.nick)} <span class="likes" aria-label="Curtidas">★ ${item.likes ?? 0}</span></span>`
}

function updateCard(item) {
  for (const button of document.querySelectorAll(`.gallery button[data-post="${item.id}"]`)) {
    const likes = button.querySelector('.likes')
    if (likes) likes.textContent = `★ ${item.likes ?? 0}`
  }
}

async function showArt(item) {
  const own = item.authorId ? me.id === item.authorId : item.nick === me.nick
  const data = await api('drawings/' + item.drawing)
  item.likes = item.likes ?? 0
  item.stars = item.stars ?? item.likes
  item.comments = item.comments ?? 0
  item.liked = !!item.liked
  modal(item.title, `<canvas id="large" width="640" height="480"></canvas>
    <p>${profileLink(item.nick)} • ${date(item.publishedAt)}</p>
    <p class="art-actions">
      <button type="button" id="like" class="${item.liked ? 'gray' : 'orange'}">${item.liked ? 'Remover curtida' : 'Curtir'} ★ <span id="likeCount">${item.likes}</span></button>
      <span id="commentTotal">${item.comments} comentário(s)</span>
    </p>
    <div id="comments">
      <h3>Comentários</h3>
      <div id="commentsList"><p>Carregando comentários...</p></div>
      <div id="commentsMore"></div>
    </div>
    ${me.role ? `<form id="commentForm" class="comment-form">
      <label>Comentário<textarea name="body" required maxlength="500" placeholder="Escreva um comentário (até 500 caracteres)"></textarea></label>
      <button class="orange" type="submit">Comentar</button>
    </form>` : `<p><a href="/cadastro/">Crie uma conta</a> ou faça login para comentar e curtir.</p>`}
    <p>${own ? '<button type="button" id="withdraw">Retirar publicação</button>' : `<button type="button" data-report="post" data-id="${item.id}">Denunciar publicação</button>`}</p>`)
  render($('#large'), data.operations)

  const likeButton = $('#like')
  likeButton.onclick = act(async () => {
    const result = item.liked
      ? await api(`posts/${item.id}/like`, {}, 'DELETE')
      : await api(`posts/${item.id}/like`, {})
    item.liked = result.liked
    item.likes = result.likes
    item.stars = result.stars
    likeButton.className = item.liked ? 'gray' : 'orange'
    likeButton.innerHTML = `${item.liked ? 'Remover curtida' : 'Curtir'} ★ <span id="likeCount">${item.likes}</span>`
    updateCard(item)
  })

  if (own) {
    $('#withdraw').onclick = act(async () => {
      if (confirm('Retirar esta publicação?')) {
        await api('posts/' + item.id, {}, 'DELETE')
        location.reload()
      }
    })
  }

  const list = $('#commentsList')
  const more = $('#commentsMore')
  if (me.role) {
    submit($('#commentForm'), async formValues => {
      const body = (formValues.body || '').trim()
      if (!body) throw new Error('Escreva um comentário.')
      await api(`posts/${item.id}/comments`, {body})
      $('#commentForm').reset()
      item.comments = (item.comments || 0) + 1
      $('#commentTotal').textContent = `${item.comments} comentário(s)`
      await loadComments(1, false)
    })
  }
  list.addEventListener('click', event => {
    const remove = event.target.closest('[data-delete-comment]')
    if (!remove) return
    act(async () => {
      if (!confirm('Excluir este comentário?')) return
      await api('comments/' + remove.dataset.deleteComment, {}, 'DELETE')
      item.comments = Math.max(0, (item.comments || 0) - 1)
      $('#commentTotal').textContent = `${item.comments} comentário(s)`
      await loadComments(1, false)
    })()
  })

  async function loadComments(page = 1, append = false) {
    const data = await api(`posts/${item.id}/comments?page=${page}`)
    if (!append) list.innerHTML = ''
    if (!data.rows.length && !append) {
      list.innerHTML = '<p>Nenhum comentário ainda.</p>'
    } else if (!append) {
      list.innerHTML = ''
    }
    for (const row of data.rows) {
      const div = document.createElement('div')
      div.className = 'comment'
      div.dataset.comment = String(row.id)
      div.innerHTML = `<p><b>${profileLink(row.nick)}</b> <small>${date(row.createdAt)}</small></p>
        <p class="comment-body">${esc(row.body)}</p>
        <p>${row.own || me.role === 'moderator' ? `<button type="button" data-delete-comment="${row.id}">Excluir</button>` : ''}
        ${!row.own ? `<button type="button" data-report="comment" data-id="${row.id}">Denunciar</button>` : ''}</p>`
      list.append(div)
    }
    more.innerHTML = ''
    if (data.hasMore) {
      const button = document.createElement('button')
      button.type = 'button'; button.className = 'gray'; button.textContent = 'Carregar mais comentários'
      button.onclick = act(() => loadComments(page + 1, true))
      more.append(button)
    }
  }
  await loadComments(1, false)
}

async function renderGallery(container, rows, max = 20, emptyMessage = 'Sem desenhos publicados.') {
  container.innerHTML = ''
  if (!rows.length) {
    container.textContent = emptyMessage
    return
  }
  for (const item of rows.slice(0, max)) {
    const button = document.createElement('button')
    button.type = 'button'
    button.dataset.post = String(item.id)
    button.innerHTML = cardContent(item)
    button.onclick = act(() => showArt(item))
    container.append(button)
    try {
      const data = await api('drawings/' + item.drawing)
      render(button.querySelector('canvas'), data.operations)
    } catch (error) {
      if (error.status !== 404) throw error
      button.replaceWith('Publicação retirada')
    }
  }
}

function unavailableNotice(container, message) {
  if (container.querySelector('.load-status')) return
  const notice = document.createElement('p')
  notice.className = 'load-status'
  notice.setAttribute('role', 'status')
  notice.textContent = message
  container.append(notice)
}

export async function gallery(container, filter = {}, max = 20, page = 1) {
  const fallback = container.innerHTML
  container.setAttribute('aria-busy', 'true')
  if (!fallback) container.textContent = 'Carregando desenhos…'
  let data
  try {
    data = await api('posts?' + new URLSearchParams({...filter, page}))
  } catch (error) {
    container.removeAttribute('aria-busy')
    if (fallback) {
      if (!container.innerHTML.trim()) container.innerHTML = fallback
      unavailableNotice(container, 'Não foi possível atualizar os desenhos agora. O conteúdo disponível continua visível.')
    } else {
      container.innerHTML = '<p class="load-status" role="status">Não foi possível carregar os desenhos agora.</p>'
    }
    return false
  }
  container.removeAttribute('aria-busy')
  await renderGallery(container, data.rows, max)
  if (max === 20) pager(container, page, data.hasMore, next => gallery(container, filter, max, next))
  return true
}

export async function highlights(container) {
  const fallback = container.innerHTML
  container.setAttribute('aria-busy', 'true')
  if (!fallback) container.textContent = 'Carregando destaques…'
  let data
  try {
    data = await api('highlights')
  } catch (error) {
    container.removeAttribute('aria-busy')
    if (fallback) {
      if (!container.innerHTML.trim()) container.innerHTML = fallback
      unavailableNotice(container, 'Não foi possível atualizar os destaques agora. O conteúdo disponível continua visível.')
    } else {
      container.innerHTML = '<p class="load-status" role="status">Não foi possível carregar os destaques agora.</p>'
    }
    return false
  }
  container.removeAttribute('aria-busy')
  if (data.criteria) container.dataset.criteria = data.criteria
  await renderGallery(container, data.rows, 6, 'Ainda não há destaques esta semana. Publique um desenho e receba curtidas para participar.')
  return true
}

export async function mine(page = 1) {
  const {rows, hasMore} = await api('drawings?page=' + page)
  const root = $('#mine')
  root.innerHTML = rows.length ? '' : 'Nenhum desenho. <a href="/praticar/">Praticar</a>'
  for (const item of rows) {
    const div = document.createElement('div')
    div.innerHTML = `<p>${date(item.createdAt)} • ${esc(item.title || 'Desenho livre')}</p>
      <canvas width="240" height="180"></canvas>
      ${!item.round ? `<a href="/praticar/?id=${item.id}">Abrir cópia</a>` : ''}
      ${item.post ? 'Publicado' : '<button type="button" class="gray" data-publish>Publicar</button>'}
      <p><button type="button" class="gray" data-export="png">Exportar PNG</button>
      <button type="button" class="gray" data-export="jpeg">Exportar JPEG</button>
      <button type="button" class="gray" data-delete-drawing="${item.id}">Excluir</button></p>`
    root.append(div)
    const operations = (await api('drawings/' + item.id)).operations
    render(div.querySelector('canvas'), operations)
    for (const button of div.querySelectorAll('[data-export]')) {
      button.onclick = () => {
        const jpeg = button.dataset.export === 'jpeg'
        const full = document.createElement('canvas')
        full.width = 640; full.height = 480
        render(full, operations)
        const link = document.createElement('a')
        link.href = full.toDataURL(jpeg ? 'image/jpeg' : 'image/png', jpeg ? 0.92 : undefined)
        link.download = `desenho-${item.id}.${jpeg ? 'jpeg' : 'png'}`
        link.click()
      }
    }
    const publish = div.querySelector('[data-publish]')
    if (publish) publish.onclick = act(async () => {
      const title = item.title || prompt('Título da obra')
      if (!title) return
      await api('posts', {drawing: item.id, title})
      await mine(page)
    })
    const erase = div.querySelector('[data-delete-drawing]')
    if (erase) erase.onclick = act(async () => {
      if (!confirm('Mover este desenho para a lixeira? Se estiver publicado, também será retirado do mural.')) return
      await api('drawings/' + item.id, {}, 'DELETE')
      await mine(rows.length === 1 && page > 1 ? page - 1 : page)
    })
  }
  pager(root, page, hasMore, mine)
}

export async function trashPage(page = 1) {
  const {rows, hasMore} = await api('trash/drawings?page=' + page)
  const root = $('#trash')
  root.innerHTML = rows.length ? '' : 'A lixeira está vazia.'
  for (const item of rows) {
    const div = document.createElement('div')
    div.dataset.trashDrawing = String(item.id)
    const postNote = item.previousPostState === 'visible'
      ? 'Publicação associada: será restaurada no mural.'
      : (item.post ? 'Publicação associada: permanecerá retirada/oculta.' : '')
    div.innerHTML = `<p>Excluído em ${esc(date(item.deletedAt))} • ${esc(item.title || 'Desenho livre')}</p>
      <canvas width="240" height="180"></canvas>
      ${postNote ? `<p><small>${esc(postNote)}</small></p>` : ''}
      <p><button type="button" class="orange" data-restore-drawing="${item.id}">Restaurar</button>
      <button type="button" class="gray" data-purge-drawing="${item.id}">Excluir de vez</button></p>`
    root.append(div)
    try {
      const data = await api('trash/drawings/' + item.id)
      render(div.querySelector('canvas'), data.operations)
    } catch (error) {
      if (error.status !== 404) throw error
      div.remove()
      continue
    }
    const restore = div.querySelector('[data-restore-drawing]')
    restore.onclick = act(async () => {
      await api('trash/drawings/' + item.id + '/restore', {})
      await trashPage(rows.length === 1 && page > 1 ? page - 1 : page)
    })
    const purge = div.querySelector('[data-purge-drawing]')
    purge.onclick = act(async () => {
      if (!confirm('Excluir este desenho definitivamente? Esta ação não pode ser desfeita.')) return
      await api('trash/drawings/' + item.id, {}, 'DELETE')
      await trashPage(rows.length === 1 && page > 1 ? page - 1 : page)
    })
  }
  pager(root, page, hasMore, trashPage)
}

export async function ranking(root, compact = false) {
  const fallback = root.innerHTML
  root.innerHTML = `<div id="last"></div><h3>Ranking</h3>
    <form id="rank"><select name="metric" aria-label="Ordem"><option value="points">Pontos</option><option value="wins">Vitórias</option></select>
    <select name="period" aria-label="Período"><option value="day">Dia</option><option value="week">Semana</option><option value="month">Mês</option><option value="year">Ano</option><option value="all">Geral</option></select>
    <select aria-label="Tema" name="category"><option value="0">Todos os temas</option>${categoryOptions()}</select>
    <input name="q" placeholder="Nick"><button>Filtrar</button></form>
    <div id="rankingRows"><p>Carregando ranking…</p></div>${compact ? '<a href="/rank/dia/">Ver rank completo</a>' : ''}`
  let revision = 0
  async function load(page = 1, initial = false) {
    const requested = ++revision
    let data
    try {
      data = await api('ranking?' + new URLSearchParams({...values($('#rank')), page}))
    } catch (error) {
      if (requested !== revision) return false
      if (initial && fallback) {
        root.innerHTML = fallback
        const notice = document.createElement('p')
        notice.className = 'load-status'
        notice.setAttribute('role', 'status')
        notice.textContent = 'Não foi possível atualizar o ranking agora. O conteúdo disponível continua visível.'
        root.append(notice)
      } else {
        const dest = $('#rankingRows')
        if (dest) dest.innerHTML = '<p class="load-status" role="status">Não foi possível atualizar o ranking agora.</p>'
      }
      return false
    }
    if (requested !== revision) return false
    const {rows, winner, hasMore} = data
    $('#last').innerHTML = winner ? '<h3>Último vencedor</h3>' + profileLink(winner) : ''
    const dest = $('#rankingRows')
    dest.innerHTML = rows.length ? `<ol start="${(page - 1) * 20 + 1}">${rows.slice(0, compact ? 15 : 20).map(r => `<li><span>${r.points} pts • ${r.wins} vit.</span>${profileLink(r.nick)}</li>`).join('')}</ol>` : '<p>Sem resultados neste filtro.</p>'
    if (!compact) pager(dest, page, hasMore, next => load(next))
    return true
  }
  submit($('#rank'), () => load())
  $('#rank').onchange = act(() => load())
  await load(1, true)
}

export async function search(form, page = 1) {
  const q = form.querySelector('input').value.trim()
  if (q.length < 2) throw new Error('Digite ao menos dois caracteres.')
  if (form.elements.type.value === 'art') {
    modal('Desenhos', '<div id="found" class="gallery"></div>')
    return gallery($('#found'), {q})
  }
  const {rows, hasMore} = await api('search?' + new URLSearchParams({q, page}))
  modal('Jogadores', rows.map(r => profileLink(r.nick)).join('<br>') || 'Nenhum resultado')
  pager($('dialog .content'), page, hasMore, next => search(form, next))
}
