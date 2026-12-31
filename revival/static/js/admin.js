import {$} from './layout.js'
import {api,act,date,esc,fail,me,modal,submit} from './client.js'

const actionLabels = {
  setup_admin: 'Configuração inicial', suspend_user: 'Suspensão', reactivate_user: 'Reativação',
  disable_user: 'Desativação', promote_user: 'Promoção a moderador', demote_user: 'Administração removida',
  hide_post: 'Publicação ocultada', restore_post: 'Publicação restaurada',
  remove_comment: 'Comentário removido', restore_comment: 'Comentário restaurado',
  resolve_case: 'Caso resolvido', reject_case: 'Caso rejeitado', view_evidence: 'Acesso à evidência',
  hide: 'Conteúdo ocultado', resolve: 'Caso resolvido', reject: 'Caso rejeitado',
  suspend: 'Suspensão', disable: 'Desativação', addWord: 'Palavra adicionada', disableWord: 'Palavra desativada',
}
const targetLabels = { user: 'Usuário', post: 'Publicação', comment: 'Comentário', case: 'Caso', message: 'Mensagem', room: 'Sala' }

export async function adminPage() {
  const root = $('#admin')
  if (!root) return
  let reportsState = 'open'
  let userQuery = ''
  let auditPage = 1

  root.innerHTML = `<div id="adminOverview">Carregando...</div>
    <h2>Denúncias e moderação</h2>
    <div class="admin-toolbar"><label>Mostrar <select id="adminReportState">
      <option value="open">Abertas</option><option value="closed">Encerradas</option><option value="all">Todas</option>
    </select></label> <button id="adminRefreshReports" class="gray">Atualizar</button></div>
    <div id="adminReports"></div>
    <h2>Usuários</h2>
    <form class="search" id="adminUserSearch"><input type="search" name="q" placeholder="Nick, nome ou e-mail" aria-label="Pesquisar usuários"><button>Pesquisar</button></form>
    <div id="adminUsers"></div>
    <h2>Auditoria administrativa</h2><div id="adminAudit"></div>
    <div id="adminAuditPager" class="topics"></div>`

  function auditTarget(row) {
    if (row.targetNick) return `${esc(row.targetNick)} (#${row.targetId})`
    if (row.targetType === 'user' && row.targetId) return `#${row.targetId}`
    return row.targetId ? `#${row.targetId}` : '—'
  }

  async function loadOverview() {
    const data = await api('admin/overview')
    const stats = [
      ['Total de usuários', data.totalUsers], ['Usuários ativos', data.activeUsers],
      ['Usuários online', data.onlineUsers], ['Salas ativas', data.activeRooms],
      ['Partidas em andamento', data.runningGames], ['Denúncias pendentes', data.pendingReports],
      ['Comentários denunciados pendentes', data.pendingComments],
    ]
    $('#adminOverview').innerHTML = `<div class="admin-stats">${stats.map(([name, value]) =>
      `<div class="admin-stat"><b>${value}</b><span>${name}</span></div>`).join('')}</div>
      <h3>Atividade recente</h3>
      ${data.recentActivity.length ? `<div class="admin-table">${data.recentActivity.map(row => `<div class="admin-row">
        <span>${esc(date(row.createdAt))}</span> <b>${esc(row.adminNick)}</b> — ${esc(actionLabels[row.action] || row.action)}
        <span>${esc(targetLabels[row.targetType] || row.targetType)} ${auditTarget(row)}</span>
        <p>${esc(row.reason)}</p></div>`).join('')}</div>` : '<p>Nenhuma ação administrativa registrada ainda.</p>'}`
  }

  async function loadReports() {
    const {rows} = await api('admin/reports?state=' + reportsState + '&page=1')
    const box = $('#adminReports')
    if (!rows.length) { box.innerHTML = '<p>Nenhum caso neste filtro.</p>'; return }
    box.innerHTML = rows.map(row => {
      const type = row.reportType || row.kind
      const evidence = Number(row.evidenceCount) > 0
      const userTarget = row.targetUser || row.commentAuthor || null
      const actions = []
      if (row.post) {
        actions.push('<button type="button" data-admin-action="hide_post">Ocultar publicação</button>')
        actions.push('<button type="button" data-admin-action="restore_post">Restaurar publicação</button>')
      }
      if (row.comment) {
        actions.push('<button type="button" data-admin-action="remove_comment">Remover comentário</button>')
        actions.push('<button type="button" data-admin-action="restore_comment">Restaurar comentário</button>')
      }
      if (userTarget) actions.push('<button type="button" data-admin-action="suspend_user">Suspender usuário</button>')
      if (userTarget) actions.push('<button type="button" data-admin-action="reactivate_user">Reativar usuário</button>')
      actions.push('<button type="button" class="gray" data-admin-action="resolve">Resolver</button>')
      actions.push('<button type="button" class="gray" data-admin-action="reject">Rejeitar</button>')
      return `<form class="admin-report" data-case="${row.id}" data-user="${userTarget || ''}">
        <h3>#${row.id} — ${esc(type)} — ${esc(row.state)}</h3>
        <p><b>Motivo da denúncia:</b> ${esc(row.body)}</p>
        ${row.postTitle ? `<p><b>Publicação:</b> ${esc(row.postTitle)} (${esc(row.postState || '')}) — autor ${row.postAuthorNick ? `<a href="/perfil/${encodeURIComponent(row.postAuthorNick)}">${esc(row.postAuthorNick)}</a>` : '—'}</p>` : ''}
        ${row.comment ? `<p><b>Comentário:</b> ${esc(row.commentBody || '')} ${row.commentRemovedAt ? '(removido)' : ''} ${row.commentNick ? `— ${esc(row.commentNick)}` : ''}</p>` : ''}
        ${row.comment ? `<p><small>${row.commentAuthor ? `Autor do comentário: ${esc(row.commentNick || '#' + row.commentAuthor)}` : ''}</small></p>` : ''}
        ${row.targetName ? `<p><b>Usuário alvo:</b> <a href="/perfil/${encodeURIComponent(row.targetName)}">${esc(row.targetName)}</a></p>` : ''}
        ${row.evidenceCount ? `<p><button type="button" class="gray" data-evidence="${row.id}">Ver evidência privada (${row.evidenceCount})</button> <small>O acesso será registrado na auditoria.</small></p>` : ''}
        <p><input name="reason" required maxlength="2000" placeholder="Justificativa da ação" aria-label="Justificativa"> <label>Dias (suspensão) <input name="days" type="number" min="1" max="365" value="7"></label></p>
        <div class="admin-actions">${actions.join(' ')}</div>
      </form>`
    }).join('')
  }

  async function loadUsers() {
    const {rows} = await api('admin/users?q=' + encodeURIComponent(userQuery))
    const box = $('#adminUsers')
    if (!rows.length) { box.innerHTML = '<p>Nenhum usuário encontrado.</p>'; return }
    box.innerHTML = rows.map(user => `<div class="admin-user" data-user="${user.id}">
      <p><b>${esc(user.nick)}</b> — ${esc(user.name)} — ${esc(user.email)} — ${esc(user.role)} / ${esc(user.status)}
        ${user.until ? ` (até ${esc(date(user.until))})` : ''} ${user.openCases ? ` — ${user.openCases} caso(s) aberto(s)` : ''}</p>
      <p><input class="admin-reason" maxlength="2000" placeholder="Justificativa" aria-label="Justificativa para ${esc(user.nick)}">
        <label>Dias <input class="admin-days" type="number" min="1" max="365" value="7"></label>
        <button type="button" data-user-action="suspend">Suspender</button>
        <button type="button" data-user-action="reactivate">Reativar</button>
        <button type="button" data-user-action="disable">Desativar</button>
        ${user.role === 'user'
          ? '<button type="button" data-user-action="promote">Tornar moderador</button>'
          : (user.id !== me.id ? '<button type="button" data-user-action="demote">Remover administração</button>' : '')}
        <button type="button" class="gray" data-user-detail="${user.id}">Ver histórico</button></p>
    </div>`).join('')
  }

  async function loadAudit(page = 1) {
    auditPage = page
    const {rows,hasMore} = await api('admin/audit?page=' + page)
    const box = $('#adminAudit')
    box.innerHTML = rows.length ? `<div class="admin-table">${rows.map(row => `<div class="admin-row">
      <span>${esc(date(row.createdAt))}</span> <b>${esc(row.adminNick)}</b> — ${esc(actionLabels[row.action] || row.action)}
      — ${esc(targetLabels[row.targetType] || row.targetType)} ${auditTarget(row)}
      <p>${esc(row.reason)}</p></div>`).join('')}</div>` : '<p>Nenhum registro de auditoria.</p>'
    $('#adminAuditPager').innerHTML = ''
    if (page > 1) {
      const previous = document.createElement('button'); previous.className = 'gray'; previous.textContent = 'Anterior'
      previous.onclick = () => loadAudit(page - 1).catch(fail); $('#adminAuditPager').append(previous)
    }
    if (hasMore) {
      const next = document.createElement('button'); next.className = 'gray'; next.textContent = 'Próxima'
      next.onclick = () => loadAudit(page + 1).catch(fail); $('#adminAuditPager').append(next)
    }
  }

  async function refreshAll() {
    await Promise.all([loadOverview(), loadReports(), loadUsers(), loadAudit(auditPage)])
  }

  async function showUserDetail(id) {
    const data = await api('admin/users/' + id)
    const user = data.user
    modal('Histórico administrativo', `<div class="admin-detail">
      <p><b>${esc(user.nick)}</b> — ${esc(user.name)} — ${esc(user.email)}</p>
      <p>${esc(user.role)} / ${esc(user.status)} — desde ${esc(date(user.createdAt))}${user.until ? ' — até ' + esc(date(user.until)) : ''}</p>
      <h3>Histórico de moderação</h3>
      ${data.history.length ? data.history.map(row => `<p><span>${esc(date(row.createdAt))}</span> — <b>${esc(row.adminNick)}</b> — ${esc(actionLabels[row.action] || row.action)} — ${esc(row.reason)}</p>`).join('') : '<p>Sem histórico.</p>'}
      <h3>Casos relacionados</h3>
      ${data.cases.length ? data.cases.map(row => `<p>#${row.id} — ${esc(row.reportType || row.kind)} — ${esc(row.state)} — ${esc(row.body)}</p>`).join('') : '<p>Nenhum caso.</p>'}
    </div>`)
  }

  submit($('#adminUserSearch'), async values => {
    userQuery = values.q.trim()
    await loadUsers()
  })
  $('#adminReportState').onchange = act(async () => { reportsState = $('#adminReportState').value; await loadReports() })
  $('#adminRefreshReports').onclick = act(async () => { await refreshAll() })

  root.addEventListener('click', event => {
    const button = event.target.closest('button')
    if (!button) return
    if (button.dataset.evidence) {
      const id = Number(button.dataset.evidence)
      act(async () => {
        const data = await api(`admin/reports/${id}/evidence`)
        modal(`Evidência do caso #${id}`, `<div class="admin-evidence">${data.evidence.map(item => `<h3>${esc(item.kind)} #${esc(item.reference)} — ${esc(date(item.createdAt))}</h3><p><b>${esc(item.content.senderNick || item.content.nick || 'Autor')}:</b></p><pre>${esc(item.content.body || JSON.stringify(item.content))}</pre>`).join('')}</div>`)
      })()
      return
    }
    if (button.dataset.userDetail) {
      act(() => showUserDetail(Number(button.dataset.userDetail)))()
      return
    }
    if (button.dataset.adminAction) {
      const form = button.closest('.admin-report')
      const reason = form.querySelector('[name=reason]').value.trim()
      if (!reason) { fail(new Error('Informe uma justificativa.')); return }
      const action = button.dataset.adminAction
      const days = Number(form.querySelector('[name=days]')?.value || 7)
      const caseId = Number(form.dataset.case)
      act(async () => {
        await api(`admin/reports/${caseId}/resolve`, {action, reason, ...(action === 'suspend_user' ? {days} : {})})
        await refreshAll()
      })()
      return
    }
    if (button.dataset.userAction) {
      const box = button.closest('.admin-user')
      const reason = box.querySelector('.admin-reason').value.trim()
      if (!reason) { fail(new Error('Informe uma justificativa.')); return }
      const id = Number(box.dataset.user)
      const days = Number(box.querySelector('.admin-days')?.value || 7)
      const action = button.dataset.userAction
      act(async () => {
        await api(`admin/users/${id}/${action}`, {reason, ...(action === 'suspend' ? {days} : {})})
        await refreshAll()
      })()
    }
  })

  await refreshAll()
}
