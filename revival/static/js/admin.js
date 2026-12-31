import {$} from './layout.js'
import {api,act,date,esc,fail,me,modal,message,submit} from './client.js'
import {render} from './paint.js'

const actionLabels = {
  setup_admin: 'Configuração inicial', suspend_user: 'Suspensão', reactivate_user: 'Reativação',
  disable_user: 'Desativação', promote_user: 'Promoção a moderador', demote_user: 'Administração removida',
  grant_restore: 'Permissão de restauração concedida', revoke_restore: 'Permissão de restauração revogada',
  hide_post: 'Publicação ocultada', restore_post: 'Publicação restaurada',
  remove_comment: 'Comentário removido', restore_comment: 'Comentário restaurado',
  resolve_case: 'Caso resolvido', reject_case: 'Caso rejeitado', view_evidence: 'Acesso à evidência',
  hide: 'Conteúdo ocultado', resolve: 'Caso resolvido', reject: 'Caso rejeitado',
  suspend: 'Suspensão', disable: 'Desativação', addWord: 'Palavra adicionada', disableWord: 'Palavra desativada',
  backup_create: 'Backup criado', backup_download: 'Backup baixado', backup_delete: 'Backup removido',
  restore_backup: 'Backup restaurado',
}
const targetLabels = { user: 'Usuário', post: 'Publicação', comment: 'Comentário', case: 'Caso',
  message: 'Mensagem', room: 'Sala', backup: 'Backup' }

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
    <h2>Backups e restauração</h2><div id="adminBackups">Carregando...</div>
    <h2>Auditoria administrativa</h2><div id="adminAudit"></div>
    <div id="adminAuditPager" class="topics"></div>`

  function auditTarget(row) {
    if (row.targetNick) return `${esc(row.targetNick)} (#${row.targetId})`
    if (row.targetType === 'user' && row.targetId) return `#${row.targetId}`
    return row.targetId ? `#${row.targetId}` : '—'
  }
  function sizeText(bytes) {
    if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + ' MiB'
    return Math.max(1, Math.ceil(bytes / 1024)) + ' KiB'
  }
  const contentTypeLabels = {
    directMessage: 'Mensagem privada', comment: 'Comentário', post: 'Publicação',
    roomMessage: 'Mensagem de sala', user: 'Usuário', room: 'Sala', unknown: 'Conteúdo desconhecido',
  }
  const statusLabels = {
    available: 'Disponível', edited: 'Editado', deleted: 'Excluído', unavailable: 'Indisponível',
  }
  function authorHtml(author) {
    if (!author || (!author.id && !author.nick)) return '—'
    const nick = author.nick
      ? `<a href="/perfil/${encodeURIComponent(author.nick)}">${esc(author.nick)}</a>`
      : '—'
    return `${nick}${author.id !== null && author.id !== undefined ? ` <small>(ID ${esc(author.id)})</small>` : ''}`
  }
  function blockTextHtml(block, kind, canvasKey) {
    if (!block || typeof block !== 'object') return '<p class="content-empty">Conteúdo não disponível.</p>'
    if (kind === 'directMessage' || kind === 'comment' || kind === 'roomMessage') {
      return `<pre class="reported-text">${esc(block.body ?? '—')}</pre>`
    }
    if (kind === 'post') {
      const canvas = Array.isArray(block.operations) && block.operations.length
        ? `<canvas class="reported-canvas" width="320" height="240" data-canvas="${canvasKey}"></canvas>`
        : ''
      return `<p><b>Título:</b> ${esc(block.title ?? '—')}</p>${canvas}`
    }
    if (kind === 'user') {
      return `<p><b>Perfil:</b> ${authorHtml({id: block.id ?? block.authorId, nick: block.nick})}</p>
        <p><small>Conta criada em ${esc(block.createdAt ? date(block.createdAt) : '—')} • estado ${esc(block.status ?? '—')} • papel ${esc(block.role ?? '—')}</small></p>`
    }
    if (kind === 'room') {
      return `<p><b>Sala:</b> ${esc(block.name ?? '—')} <small>(ID ${esc(block.id ?? '—')})</small></p>
        <p><small>${esc(block.visibility === 'private' ? 'Privada' : 'Pública')} • lotação ${esc(block.capacity ?? '—')} • criada em ${esc(block.createdAt ? date(block.createdAt) : '—')}</small></p>`
    }
    return `<pre class="reported-text">${esc(JSON.stringify(block))}</pre>`
  }
  function renderBlockCanvases(section, content) {
    for (const [key, block] of [['evidence', content.original], ['current', content.current]]) {
      if (!block || !Array.isArray(block.operations)) continue
      const canvas = section.querySelector(`[data-canvas="${key}"]`)
      if (!canvas) continue
      try { render(canvas, block.operations) } catch (error) { canvas.replaceWith(Object.assign(document.createElement('p'), {textContent: 'Não foi possível renderizar o desenho preservado.'})) }
    }
  }
  function reportedSectionHtml(data) {
    const content = data.reportedContent
    if (!content) return '<h4>CONTEÚDO DENUNCIADO</h4><p class="content-empty">Conteúdo indisponível.</p>'
    const kind = content.contentType || 'unknown'
    const label = content.contentTypeLabel || contentTypeLabels[kind] || kind
    const status = content.status in statusLabels ? content.status : 'unavailable'
    const meta = []
    meta.push(`<span class="content-status status-${esc(status)}">${esc(statusLabels[status])}</span>`)
    meta.push(`<b>Tipo:</b> ${esc(label)}`)
    meta.push(`<b>Caso:</b> #${esc(data.id)}`)
    if (content.author) meta.push(`<b>Autor original:</b> ${authorHtml(content.author)}`)
    if (content.publishedAt) meta.push(`<b>Publicado em:</b> ${esc(date(content.publishedAt))}`)
    if (content.recipient) meta.push(`<b>Destinatário:</b> ${authorHtml(content.recipient)}`)
    if (content.conversation?.participants?.length) {
      meta.push(`<b>Conversa:</b> ${content.conversation.participants.map(item => authorHtml(item)).join(' ↔ ')}`)
    }
    if (content.source?.postTitle) meta.push(`<b>Publicação de origem:</b> ${esc(content.source.postTitle)}`)
    if (content.source?.roomName) meta.push(`<b>Sala de origem:</b> ${esc(content.source.roomName)}`)
    if (content.currentState) meta.push(`<b>Estado atual:</b> ${esc(content.currentState)}`)
    if (content.capturedAt) meta.push(`<b>Evidência capturada em:</b> ${esc(date(content.capturedAt))}${content.evidenceId ? ` · registro #${esc(content.evidenceId)}` : ''}`)
    const link = content.link ? `<p><a href="${esc(content.link.url)}">${esc(content.link.label || 'Abrir contexto original')}</a></p>` : ''
    const note = content.note ? `<p class="content-note">${esc(content.note)}</p>` : ''
    let original
    if (content.original) {
      original = `<div class="evidence-block"><h5>Evidência preservada <small>(conteúdo no instante da denúncia)</small></h5>${blockTextHtml(content.original, kind, 'evidence')}</div>`
    } else if (content.evidencePreserved) {
      original = '<div class="evidence-block"><h5>Evidência preservada</h5><p class="content-empty">A evidência existe, mas não pôde ser interpretada.</p></div>'
    } else {
      original = '<div class="evidence-block unavailable"><h5>Evidência preservada</h5><p class="content-empty">Não existe evidência histórica preservada para esta denúncia.</p></div>'
    }
    let current = ''
    if (content.current) {
      if (content.current.available) {
        current = `<div class="current-block"><h5>Conteúdo atual <small>(${esc(content.current.stateLabel || 'disponível')})</small></h5>${blockTextHtml(content.current, kind, 'current')}</div>`
      } else {
        current = `<div class="current-block unavailable"><h5>Conteúdo atual</h5><p>${esc(content.current.stateLabel || 'Conteúdo atual indisponível')}</p></div>`
      }
    } else if (content.evidencePreserved) {
      current = '<div class="current-block unavailable"><h5>Conteúdo atual</h5><p>Conteúdo atual não encontrado.</p></div>'
    }
    const evidenceButton = data.evidenceCount
      ? `<p><button type="button" class="gray" data-evidence="${esc(data.id)}">Abrir evidência preservada em modal</button> <small>O acesso será registrado na auditoria.</small></p>`
      : ''
    return `<h4>CONTEÚDO DENUNCIADO</h4><div class="content-meta">${meta.join(' · ')}</div>${link}${note}${original}${current}${evidenceButton}`
  }
  function reporterSectionHtml(data) {
    const reporter = data.reporter || {id: data.reporterId, nick: data.reporterNick}
    if (!reporter || (!reporter.id && !reporter.nick)) return '<h4>Informações do denunciante</h4><p>Denunciante não identificado.</p>'
    const created = reporter.accountCreatedAt ? ` <small>• conta criada em ${esc(date(reporter.accountCreatedAt))}</small>` : ''
    return `<h4>Informações do denunciante</h4><p>${authorHtml(reporter)}${created}</p>`
  }
  function contextSectionHtml(data) {
    const context = data.context || {available: false, items: [], note: 'Contexto não disponível.'}
    if (!context.available || !context.items?.length) {
      return `<h4>Contexto adicional</h4><p class="content-empty">${esc(context.note || 'Contexto não disponível para este tipo de conteúdo.')}</p>`
    }
    const items = context.items.map(item => {
      const who = item.senderNick || item.authorNick
        ? (item.senderNick ? `${esc(item.senderNick)} → ${esc(item.recipientNick || '—')}` : esc(item.authorNick))
        : `#${esc(item.authorId ?? item.senderId ?? '—')}`
      return `<li class="${item.reported ? 'reported-context-item' : ''}">
        <p><b>${who}</b> <small>${esc(item.createdAt ? date(item.createdAt) : '—')}</small>${item.reported ? ' <span class="context-flag">Mensagem denunciada</span>' : ''}</p>
        <pre class="reported-text">${esc(item.body ?? '')}</pre></li>`
    }).join('')
    return `<h4>Contexto adicional</h4><p><small>${esc(context.note || 'Contexto limitado da conversa.')}</small></p><ol class="context-list">${items}</ol>`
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

  async function loadReportAnalysis(id, form) {
    try {
      const data = await api('admin/reports/' + id)
      if (!document.contains(form)) return
      const contentBox = form.querySelector('[data-content-section]')
      const reporterBox = form.querySelector('[data-reporter-section]')
      const contextBox = form.querySelector('[data-context-section]')
      if (contentBox) {
        contentBox.innerHTML = reportedSectionHtml(data)
        if (data.reportedContent) renderBlockCanvases(contentBox, data.reportedContent)
      }
      if (reporterBox) reporterBox.innerHTML = reporterSectionHtml(data)
      if (contextBox) contextBox.innerHTML = contextSectionHtml(data)
    } catch (error) {
      const contentBox = form.querySelector('[data-content-section]')
      if (contentBox && document.contains(contentBox)) {
        contentBox.innerHTML = `<h4>CONTEÚDO DENUNCIADO</h4><p class="form-error">Não foi possível carregar o conteúdo denunciado: ${esc(error.message || 'erro')}</p>`
      }
    }
  }

  async function loadReports() {
    const {rows} = await api('admin/reports?state=' + reportsState + '&page=1')
    const box = $('#adminReports')
    if (!rows.length) { box.innerHTML = '<p>Nenhum caso neste filtro.</p>'; return }
    box.innerHTML = rows.map(row => {
      const type = row.reportType || row.kind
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
      const actionBlock = `<section class="report-actions">
        <h4>Ações administrativas</h4>
        <p><input name="reason" required maxlength="2000" placeholder="Justificativa da ação" aria-label="Justificativa"> <label>Dias (suspensão) <input name="days" type="number" min="1" max="365" value="7"></label></p>
        <div class="admin-actions">${actions.join(' ')}</div>
      </section>`
      if (row.kind === 'report') {
        return `<form class="admin-report" data-case="${row.id}" data-kind="report" data-user="${userTarget || ''}">
          <section class="reported-content" data-content-section>
            <h4>CONTEÚDO DENUNCIADO</h4><p class="content-empty">Carregando conteúdo denunciado…</p>
          </section>
          <section class="report-info">
            <h4>Informações da denúncia</h4>
            <p><b>Caso:</b> #${esc(row.id)} · <b>Tipo:</b> ${esc(type)} · <b>Estado do caso:</b> ${esc(row.state)}
              ${row.publicKey ? ` · <b>Protocolo:</b> ${esc(row.publicKey)}` : ''}</p>
            <p><b>Justificativa do denunciante:</b></p>
            <pre class="report-justification">${esc(row.body)}</pre>
            <p><small>Texto escrito por quem denunciou. Não é o conteúdo original denunciado.</small></p>
          </section>
          <section class="reporter-info" data-reporter-section>
            <h4>Informações do denunciante</h4><p>${authorHtml({id: row.reporterId, nick: row.reporterNick})}</p>
          </section>
          <section class="report-context" data-context-section>
            <h4>Contexto adicional</h4><p class="content-empty">Carregando contexto…</p>
          </section>
          ${actionBlock}
        </form>`
      }
      if (row.kind === 'contact') {
        return `<form class="admin-report" data-case="${row.id}" data-kind="contact" data-user="">
          <section class="reported-content contact-case">
            <h4>MENSAGEM DE CONTATO</h4>
            <h3>#${esc(row.id)} — Contato — ${esc(row.state)}</h3>
            <p class="content-meta"><b>Nome:</b> ${esc(row.contactName || '-')} • <b>E-mail:</b> ${esc(row.contactEmail || '-')}
              ${row.createdAt ? `<br><small>Recebido em ${esc(date(row.createdAt))}${row.publicKey ? ` • Protocolo: ${esc(row.publicKey)}` : ''}</small>` : ''}</p>
            <pre class="report-justification">${esc(row.body)}</pre>
          </section>
          ${actionBlock}
        </form>`
      }
      return `<form class="admin-report" data-case="${row.id}" data-kind="${esc(row.kind || 'case')}" data-user="${userTarget || ''}">
        <section class="reported-content">
          <h4>CONTEÚDO DO CASO</h4>
          <h3>#${esc(row.id)} — ${esc(type)} — ${esc(row.state)}</h3>
          <pre class="report-justification">${esc(row.body)}</pre>
          ${row.postTitle ? `<p><b>Publicação:</b> ${esc(row.postTitle)} (${esc(row.postState || '')}) — autor ${row.postAuthorNick ? `<a href="/perfil/${encodeURIComponent(row.postAuthorNick)}">${esc(row.postAuthorNick)}</a>` : '—'}</p>` : ''}
          ${row.comment ? `<p><b>Comentário:</b> ${esc(row.commentBody || '')} ${row.commentRemovedAt ? '(removido)' : ''} ${row.commentNick ? `— ${esc(row.commentNick)}` : ''}</p>` : ''}
          ${row.targetName ? `<p><b>Usuário alvo:</b> <a href="/perfil/${encodeURIComponent(row.targetName)}">${esc(row.targetName)}</a></p>` : ''}
          ${row.evidenceCount ? `<p><button type="button" class="gray" data-evidence="${row.id}">Ver evidência privada (${row.evidenceCount})</button></p>` : ''}
        </section>
        ${actionBlock}
      </form>`
    }).join('')
    for (const form of box.querySelectorAll('.admin-report[data-kind="report"]')) {
      loadReportAnalysis(Number(form.dataset.case), form)
    }
  }

  async function loadUsers() {
    const {rows} = await api('admin/users?q=' + encodeURIComponent(userQuery))
    const box = $('#adminUsers')
    if (!rows.length) { box.innerHTML = '<p>Nenhum usuário encontrado.</p>'; return }
    box.innerHTML = rows.map(user => `<div class="admin-user" data-user="${user.id}">
      <p><b>${esc(user.nick)}</b> — ${esc(user.name)} — ${esc(user.email)} — ${esc(user.role)} / ${esc(user.status)}
        ${user.role === 'moderator' && user.canRestore ? ' — restauração permitida' : ''}
        ${user.until ? ` (até ${esc(date(user.until))})` : ''} ${user.openCases ? ` — ${user.openCases} caso(s) aberto(s)` : ''}</p>
      <p><input class="admin-reason" maxlength="2000" placeholder="Justificativa" aria-label="Justificativa para ${esc(user.nick)}">
        <label>Dias <input class="admin-days" type="number" min="1" max="365" value="7"></label>
        <button type="button" data-user-action="suspend">Suspender</button>
        <button type="button" data-user-action="reactivate">Reativar</button>
        <button type="button" data-user-action="disable">Desativar</button>
        ${user.role === 'user'
          ? '<button type="button" data-user-action="promote">Tornar moderador</button>'
          : (user.id !== me.id ? '<button type="button" data-user-action="demote">Remover administração</button>' : '')}
        ${me.canRestore && user.role === 'moderator' && user.id !== me.id
          ? `<button type="button" data-user-action="restore-permission" data-restore-allow="${user.canRestore ? '0' : '1'}">${user.canRestore ? 'Revogar restauração' : 'Permitir restauração'}</button>` : ''}
        <button type="button" class="gray" data-user-detail="${user.id}">Ver histórico</button></p>
    </div>`).join('')
  }

  async function loadBackups() {
    const box = $('#adminBackups')
    if (!box) return
    if (!me.canRestore) {
      box.innerHTML = '<p>Acesso restrito a administradores com permissão específica de backup/restauração.</p>'
      return
    }
    const {rows} = await api('admin/backups')
    box.innerHTML = `<form id="backupForm" class="admin-backup-form">
        <label>Justificativa do backup <input name="reason" maxlength="2000" placeholder="Backup manual"></label>
        <button type="submit" class="gray">Criar backup manual</button>
      </form>
      <p><small>Backups incluem o banco SQLite (contas, salas, desenhos, replays, auditoria etc.). A caixa local de recuperação de senha, arquivos .env e backups externos não fazem parte do arquivo. A restauração substitui o banco em uso e requer a confirmação RESTAURAR; um backup de segurança do estado atual é criado antes.</small></p>
      ${rows.length ? rows.map(row => `<div class="backup-row" data-backup="${esc(row.name)}">
        <p><b>${esc(row.name)}</b> · ${esc(date(row.createdAt))} · ${esc(sizeText(row.size))} · schema ${esc(row.schema ?? '?')} · ${esc(row.integrity)}</p>
        <p><a href="/api/v1/admin/backups/${encodeURIComponent(row.name)}" download>Baixar</a>
          <button type="button" data-backup-restore="${esc(row.name)}">Restaurar</button>
          <button type="button" data-backup-delete="${esc(row.name)}">Remover</button></p>
      </div>`).join('') : '<p>Nenhum backup manual ou automático encontrado.</p>'}`
    submit($('#backupForm'), async values => {
      await api('admin/backups', {reason: (values.reason || '').trim() || 'Backup manual'})
      await loadBackups()
      await loadAudit(1)
      await loadOverview()
    })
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
    await Promise.all([loadOverview(), loadReports(), loadUsers(), loadBackups(), loadAudit(auditPage)])
  }

  async function showUserDetail(id) {
    const data = await api('admin/users/' + id)
    const user = data.user
    modal('Histórico administrativo', `<div class="admin-detail">
      <p><b>${esc(user.nick)}</b> — ${esc(user.name)} — ${esc(user.email)}</p>
      <p>${esc(user.role)} / ${esc(user.status)} — desde ${esc(date(user.createdAt))}${user.until ? ' — até ' + esc(date(user.until)) : ''}
        ${user.canRestore ? ' — restauração permitida' : ''}</p>
      <h3>Histórico de moderação</h3>
      ${data.history.length ? data.history.map(row => `<p><span>${esc(date(row.createdAt))}</span> — <b>${esc(row.adminNick)}</b> — ${esc(actionLabels[row.action] || row.action)} — ${esc(row.reason)}</p>`).join('') : '<p>Sem histórico.</p>'}
      <h3>Casos relacionados</h3>
      ${data.cases.length ? data.cases.map(row => `<p>#${row.id} — ${esc(row.reportType || row.kind)} — ${esc(row.state)} — ${esc(row.body)}</p>`).join('') : '<p>Nenhum caso.</p>'}
    </div>`)
  }

  function restoreDialog(name) {
    modal('Restaurar backup', `<form class="fields" id="restoreForm" data-backup="${esc(name)}">
      <p class="form-error">Esta operação substitui todo o banco em uso pelo backup <b>${esc(name)}</b>. Um backup de segurança do estado atual será criado antes.</p>
      <label>Confirmação*<input name="confirm" required autocomplete="off" placeholder="Digite RESTAURAR"></label>
      <label>Justificativa*<textarea name="reason" required maxlength="2000"></textarea></label>
      <button type="submit" class="orange">Restaurar backup</button>
    </form>`)
    submit($('#restoreForm'), async values => {
      if (values.confirm !== 'RESTAURAR') throw new Error('Digite exatamente RESTAURAR para confirmar.')
      const result = await api('admin/restore', {backup: $('#restoreForm').dataset.backup,
        confirm: values.confirm, reason: values.reason})
      message('Backup restaurado', `Backup ${result.backup} restaurado. Backup de segurança do estado anterior: ${result.safety}. Recarregue a página se necessário.`)
    })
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
        const html = data.evidence.map((item, index) => {
          const kind = item.kind || item.subjectType || 'unknown'
          const content = item.content || {}
          const captured = item.capturedAt || item.createdAt
          return `<div class="admin-evidence">
            <h3>${esc(contentTypeLabels[kind] || kind)} #${esc(item.reference ?? item.subjectId ?? '')} — capturado em ${esc(date(captured))}</h3>
            <p><small>Autor original: ${authorHtml(content.author || {id: item.authorId, nick: content.authorNick || content.senderNick})}${item.originalCreatedAt || content.createdAt ? ` · publicado em ${esc(date(item.originalCreatedAt || content.createdAt))}` : ''}</small></p>
            ${blockTextHtml(content, kind, 'modal-' + index)}
          </div>`
        }).join('')
        modal(`Evidência preservada — caso #${id}`, `<div class="admin-evidence-list">${html}</div>`)
        data.evidence.forEach((item, index) => {
          if (!item.content || !Array.isArray(item.content.operations)) return
          const canvas = document.querySelector(`dialog [data-canvas="modal-${index}"]`)
          if (canvas) { try { render(canvas, item.content.operations) } catch (error) { canvas.remove() } }
        })
      })()
      return
    }
    if (button.dataset.userDetail) {
      act(() => showUserDetail(Number(button.dataset.userDetail)))()
      return
    }
    if (button.dataset.backupDelete) {
      if (!confirm('Remover este backup permanentemente?')) return
      act(async () => {
        await api(`admin/backups/${encodeURIComponent(button.dataset.backupDelete)}`, {reason: 'Remoção de backup'}, 'DELETE')
        await loadBackups(); await loadAudit(1)
      })()
      return
    }
    if (button.dataset.backupRestore) {
      act(() => restoreDialog(button.dataset.backupRestore))()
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
        if (action === 'restore-permission') {
          await api(`admin/users/${id}/restore-permission`, {allowed: button.dataset.restoreAllow === '1', reason})
        } else {
          await api(`admin/users/${id}/${action}`, {reason, ...(action === 'suspend' ? {days} : {})})
        }
        await refreshAll()
      })()
    }
  })

  await refreshAll()
}
