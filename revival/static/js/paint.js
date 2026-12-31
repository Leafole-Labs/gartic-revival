import {act,api,message,modal,me} from './client.js'
import {$} from './layout.js'

export const colors = ['#111111','#555555','#aaaaaa','#ffffff','#834429','#ed201a','#ff8800','#ffdc00','#388920','#1874dd','#93143c','#ff8373','#f356af','#fbd3a8','#a0db19','#075830','#1be5ec','#82cafa','#11258b','#7826b8']
const widths = [2,4,8,16,32]
const shapes = ['line','rect','rectfill','circle','circlefill','ellipse']
const shapeLabels = {line:'Linha',rect:'Retângulo',rectfill:'Retângulo cheio',circle:'Círculo',circlefill:'Círculo cheio',ellipse:'Elipse'}
const HEX = /^#[0-9a-fA-F]{6}$/

function rgb(hex) {
  const value = parseInt(hex.slice(1), 16)
  return [value >> 16 & 255, value >> 8 & 255, value & 255]
}

export function colorValue(value) {
  if (typeof value === 'number') return colors[value] || colors[0]
  return typeof value === 'string' && HEX.test(value) ? value : colors[0]
}

function floodFill(ctx, canvas, px, py, hex) {
  const width = canvas.width, height = canvas.height
  if (px < 0 || py < 0 || px >= width || py >= height) return
  const image = ctx.getImageData(0, 0, width, height)
  const data = image.data
  const start = (py * width + px) * 4
  const sr = data[start], sg = data[start + 1], sb = data[start + 2], sa = data[start + 3]
  const [fr, fg, fb] = rgb(hex)
  if (Math.abs(sr - fr) <= 24 && Math.abs(sg - fg) <= 24 && Math.abs(sb - fb) <= 24 && sa === 255) return
  const matches = index => Math.abs(data[index] - sr) <= 24 && Math.abs(data[index + 1] - sg) <= 24
    && Math.abs(data[index + 2] - sb) <= 24 && Math.abs(data[index + 3] - sa) <= 24
  const stack = [[px, py]]
  while (stack.length) {
    const [x, y] = stack.pop()
    const row = y * width
    if (!matches((row + x) * 4)) continue
    let left = x, right = x
    while (left > 0 && matches((row + left - 1) * 4)) left--
    while (right < width - 1 && matches((row + right + 1) * 4)) right++
    for (let cx = left; cx <= right; cx++) {
      const i = (row + cx) * 4
      data[i] = fr; data[i + 1] = fg; data[i + 2] = fb; data[i + 3] = 255
    }
    for (const ny of [y - 1, y + 1]) {
      if (ny < 0 || ny >= height) continue
      for (let nx = left; nx <= right;) {
        if (matches((ny * width + nx) * 4)) {
          stack.push([nx, ny])
          while (nx <= right && matches((ny * width + nx) * 4)) nx++
        } else nx++
      }
    }
  }
  ctx.putImageData(image, 0, 0)
}

export function buildDocument(operations) {
  const layers = [{id:'base', name:'Camada 1', visible:true, locked:false, ops:[]}]
  for (const op of operations || []) {
    if (Array.isArray(op)) {
      layers[0].ops.push(op)
      continue
    }
    if (!op || typeof op !== 'object') continue
    if (op.kind === 'layer') {
      if (op.action === 'add') {
        if (!layers.some(layer => layer.id === op.id)) {
          layers.push({id:op.id, name:op.name || op.id, visible:true, locked:false, ops:[]})
        }
      } else if (op.action === 'delete') {
        const index = layers.findIndex(layer => layer.id === op.id && layer.id !== 'base')
        if (index >= 0) layers.splice(index, 1)
      } else if (op.action === 'move') {
        const index = layers.findIndex(layer => layer.id === op.id)
        if (index >= 0) {
          const [layer] = layers.splice(index, 1)
          const to = Math.max(0, Math.min(layers.length, op.to | 0))
          layers.splice(to, 0, layer)
        }
      } else if (op.action === 'rename') {
        const layer = layers.find(layer => layer.id === op.id)
        if (layer) layer.name = op.name
      } else if (op.action === 'visibility') {
        const layer = layers.find(layer => layer.id === op.id)
        if (layer) layer.visible = !!op.visible
      } else if (op.action === 'lock') {
        const layer = layers.find(layer => layer.id === op.id)
        if (layer) layer.locked = !!op.locked
      }
      continue
    }
    const layer = layers.find(item => item.id === (op.layer || 'base'))
    if (layer) layer.ops.push(op)
  }
  return layers
}

function drawStroke(ctx, canvas, color, width, batch) {
  if (width === 0) {
    const [x, y] = batch[0]
    floodFill(ctx, canvas, Math.max(0, Math.min(canvas.width - 1, Math.floor(x))),
      Math.max(0, Math.min(canvas.height - 1, Math.floor(y))), colorValue(color))
    return
  }
  if (!batch.length) return
  ctx.save()
  ctx.lineJoin = ctx.lineCap = 'round'
  ctx.strokeStyle = ctx.fillStyle = colorValue(color)
  ctx.lineWidth = width
  ctx.beginPath()
  ctx.arc(batch[0][0], batch[0][1], width / 2, 0, 2 * Math.PI)
  ctx.fill()
  ctx.beginPath()
  for (const pair of batch) ctx.lineTo(...pair)
  ctx.stroke()
  ctx.restore()
}

function drawShape(ctx, op) {
  const [a, b] = op.points
  const color = colorValue(op.color)
  ctx.save()
  ctx.lineWidth = op.width
  ctx.strokeStyle = ctx.fillStyle = color
  ctx.lineJoin = ctx.lineCap = 'round'
  if (op.shape === 'line') {
    ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke()
  } else if (op.shape === 'rect' || op.shape === 'rectfill') {
    const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1])
    const w = Math.abs(b[0] - a[0]), h = Math.abs(b[1] - a[1])
    if (op.shape === 'rect') ctx.strokeRect(x, y, w, h)
    else ctx.fillRect(x, y, w, h)
  } else if (op.shape === 'circle' || op.shape === 'circlefill') {
    const r = Math.hypot(b[0] - a[0], b[1] - a[1])
    if (r <= 0) { ctx.restore(); return }
    ctx.beginPath(); ctx.arc(a[0], a[1], r, 0, 2 * Math.PI)
    if (op.shape === 'circlefill') ctx.fill(); else ctx.stroke()
  } else if (op.shape === 'ellipse') {
    const cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2
    const rx = Math.abs(b[0] - a[0]) / 2, ry = Math.abs(b[1] - a[1]) / 2
    if (rx <= 0 || ry <= 0) { ctx.restore(); return }
    ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, 0, 2 * Math.PI); ctx.stroke()
  }
  ctx.restore()
}

export function render(canvas, strokes) {
  const ctx = canvas.getContext('2d')
  const operations = Array.isArray(strokes) ? strokes : []
  const layered = operations.some(op => op && typeof op === 'object' && !Array.isArray(op))
  if (!layered) {
    const sx = canvas.width / 640, sy = canvas.height / 480
    ctx.save()
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.restore()
    for (const [color, width, batch] of operations) {
      if (width === 0) {
        const [x, y] = batch[0]
        const px = Math.max(0, Math.min(canvas.width - 1, Math.floor(x * sx)))
        const py = Math.max(0, Math.min(canvas.height - 1, Math.floor(y * sy)))
        floodFill(ctx, canvas, px, py, colors[color])
        continue
      }
      ctx.save()
      ctx.scale(sx, sy)
      ctx.lineJoin = ctx.lineCap = 'round'
      ctx.strokeStyle = ctx.fillStyle = colors[color]
      ctx.lineWidth = width
      ctx.beginPath()
      ctx.arc(batch[0][0], batch[0][1], width / 2, 0, 2 * Math.PI)
      ctx.fill()
      ctx.beginPath()
      for (const pair of batch) ctx.lineTo(...pair)
      ctx.stroke()
      ctx.restore()
    }
    return
  }
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  for (const layer of buildDocument(operations)) {
    if (!layer.visible) continue
    const buffer = document.createElement('canvas')
    buffer.width = 640; buffer.height = 480
    const layerCtx = buffer.getContext('2d')
    for (const op of layer.ops) {
      if (Array.isArray(op)) drawStroke(layerCtx, buffer, op[0], op[1], op[2])
      else if (op.kind === 'shape') drawShape(layerCtx, op)
      else if (op.kind === 'stroke') drawStroke(layerCtx, buffer, op.color, op.width, op.points)
    }
    ctx.drawImage(buffer, 0, 0, canvas.width, canvas.height)
  }
  ctx.restore()
}

export function applyStrokeEvent(state, event) {
  const ops = state.ops, redo = state.redo
  const pushStroke = (color, width, points, layer) => {
    if (typeof color === 'number' && (!layer || layer === 'base'))
      ops.push([color, width, points])
    else
      ops.push({kind:'stroke', color, width, points, layer:layer || 'base'})
  }
  if (event.type === 'begin') {
    redo.length = 0
    pushStroke(event.color, event.width, event.points.map(point => point.slice()), event.layer)
  } else if (event.type === 'points') {
    if (ops.length) {
      const last = ops[ops.length - 1]
      const points = event.points.map(point => point.slice())
      if (Array.isArray(last)) last[2].push(...points)
      else if (last.kind === 'stroke') last.points.push(...points)
    }
  } else if (event.type === 'fill') {
    redo.length = 0
    pushStroke(event.color, 0, event.points.map(point => point.slice()), event.layer)
  } else if (event.type === 'shape') {
    redo.length = 0
    ops.push({kind:'shape', shape:event.shape, color:event.color, width:event.width,
      points:event.points.map(point => point.slice()), layer:event.layer || 'base'})
  } else if (event.type === 'layer') {
    redo.length = 0
    const entry = {kind:'layer', action:event.action}
    for (const key of ['id','name','to','visible','locked']) if (key in event) entry[key] = event[key]
    ops.push(entry)
  } else if (event.type === 'undo') {
    if (ops.length) redo.push(ops.pop())
  } else if (event.type === 'redo') {
    if (event.stroke) {
      if (redo.length) redo.pop()
      ops.push(JSON.parse(JSON.stringify(event.stroke)))
    } else if (redo.length) {
      ops.push(redo.pop())
    }
  } else if (event.type === 'clear') {
    ops.length = 0
    redo.length = 0
  }
  return state
}

export function editor(root, send, full = true) {
  root.innerHTML = `<div id="brush"><select aria-label="Espessura">${widths.map(w=>`<option>${w}</option>`).join('')}</select>
    <button type="button" class="gray" id="pencil" aria-pressed="true">Lápis</button>
    <button type="button" class="gray" id="fill" aria-pressed="false">Balde</button>
    <button type="button" class="gray" id="erase">Borracha</button>
    ${full ? shapes.map(shape => `<button type="button" class="gray shape-tool" id="${shape}" data-shape="${shape}" aria-pressed="false" title="${shapeLabels[shape]}">${shapeLabels[shape]}</button>`).join('') : ''}
    ${full?'<button type="button" class="gray" id="undo">Desfazer</button><button type="button" class="gray" id="redo" disabled>Refazer</button><button type="button" class="gray" id="clear">Limpar</button>':''}
    <div id="palette"></div></div>
    <canvas width="640" height="480" id="paper"></canvas>
    <div id="paletteCustom">
      <input type="color" id="customColor" value="#ed201a" aria-label="Seletor de cor">
      <button type="button" class="gray" id="useCustom">Usar cor</button>
      <button type="button" class="gray" id="addFavorite">Adicionar favorita</button>
    </div>
    <div id="paletteFavorites" aria-label="Cores favoritas"></div>
    ${full ? `<div id="layerPanel"><div class="layer-head"><b>Camadas</b><button type="button" class="gray" id="addLayer">+ Camada</button></div><div id="layers" role="list" aria-label="Camadas do desenho"></div><small id="layerNotice" role="status"></small></div>` : ''}`
  const paper = $('#paper')
  const state = {ops: [], redo: []}
  let color = 0, pointer = null, pending = [], timer, enabled = true, tool = 'pencil'
  let activeLayer = 'base', layerCounter = 1, shapeStart = null, preview = null, favorites = []

  function updateButtons() {
    const undo = $('#undo'), redo = $('#redo')
    if (undo) undo.disabled = !state.ops.length
    if (redo) redo.disabled = !state.redo.length
    for (const id of ['pencil','fill','erase', ...shapes]) {
      const button = document.getElementById(id)
      if (button) button.setAttribute('aria-pressed', String(tool === id || (id === 'pencil' && tool === 'eraser')))
    }
  }
  function drawNow() {
    render(paper, preview ? state.ops.concat([preview]) : state.ops)
    updateButtons()
  }
  function apply(event) {
    if (!send && (event.type === 'begin' || event.type === 'fill' || event.type === 'shape')) {
      const layers = buildDocument(state.ops)
      const active = layers.find(layer => layer.id === activeLayer)
      if (event.type !== 'shape' && active && (active.locked || !active.visible)) return
      const visual = state.ops.filter(op => Array.isArray(op) || op.kind === 'stroke' || op.kind === 'shape').length
      const points = state.ops.reduce((sum, op) => sum + (Array.isArray(op) ? op[2].length
        : op.kind === 'stroke' ? op.points.length : op.kind === 'shape' ? 2 : 0), 0)
      const added = event.type === 'shape' ? 2 : event.points ? event.points.length : 0
      if (visual >= 500 || points + added > 20000) {
        stop()
        message('Limite do quadro', 'Limite de 500 traços/formas ou 20 mil pontos. Exporte ou desfaça.')
        return
      }
    }
    applyStrokeEvent(state, event)
    if (!buildDocument(state.ops).some(layer => layer.id === activeLayer)) activeLayer = 'base'
    drawNow()
    renderLayers()
  }
  const emit = send ? event => send(event) : apply
  function pick(value) {
    color = value
    for (const child of document.querySelectorAll('#palette button')) child.setAttribute('aria-pressed', 'false')
    for (const child of document.querySelectorAll('#paletteFavorites [data-fav]')) child.setAttribute('aria-pressed', 'false')
    if (typeof value === 'number') {
      const chip = document.querySelectorAll('#palette button')[value]
      if (chip) chip.setAttribute('aria-pressed', 'true')
    } else {
      const chip = [...document.querySelectorAll('#paletteFavorites [data-fav]')].find(el => el.dataset.fav === value.toLowerCase())
      if (chip) chip.setAttribute('aria-pressed', 'true')
    }
  }
  function setTool(next) {
    tool = next
    preview = null; shapeStart = null; stop()
    drawNow()
  }
  function activeLayerInfo() {
    return buildDocument(state.ops).find(layer => layer.id === activeLayer)
  }
  function layerUsable() {
    const layer = activeLayerInfo()
    return !!(layer && layer.visible && !layer.locked)
  }
  function renderLayers() {
    const layersBox = $('#layers')
    if (!layersBox) return
    const model = buildDocument(state.ops)
    if (!model.some(layer => layer.id === activeLayer)) activeLayer = 'base'
    const notice = $('#layerNotice')
    const active = model.find(layer => layer.id === activeLayer)
    notice.textContent = !active ? '' : active.locked ? 'Camada ativa bloqueada.' : !active.visible ? 'Camada ativa oculta.' : ''
    layersBox.innerHTML = ''
    for (const layer of [...model].reverse()) {
      const row = document.createElement('div')
      row.className = `layer-row${layer.id === activeLayer ? ' active' : ''}${layer.visible ? '' : ' hidden-layer'}`
      row.setAttribute('role', 'listitem')
      row.dataset.layer = layer.id
      const select = document.createElement('button')
      select.type = 'button'; select.className = 'layer-select'; select.dataset.layerSelect = layer.id
      select.setAttribute('aria-pressed', String(layer.id === activeLayer))
      select.setAttribute('aria-label', 'Selecionar camada ' + layer.name)
      select.textContent = layer.id === activeLayer ? '●' : '○'
      const nameInput = document.createElement('input')
      nameInput.className = 'layer-name'; nameInput.value = layer.name; nameInput.maxLength = 40
      nameInput.dataset.layerName = layer.id; nameInput.setAttribute('aria-label', 'Nome da camada')
      const visibility = document.createElement('button')
      visibility.type = 'button'; visibility.className = 'gray'; visibility.dataset.layerVisibility = layer.id
      visibility.textContent = layer.visible ? 'Ocultar' : 'Mostrar'
      const lock = document.createElement('button')
      lock.type = 'button'; lock.className = 'gray'; lock.dataset.layerLock = layer.id
      lock.textContent = layer.locked ? 'Desbloquear' : 'Bloquear'
      const up = document.createElement('button')
      up.type = 'button'; up.className = 'gray'; up.dataset.layerMove = layer.id; up.dataset.direction = '1'
      up.textContent = '↑'; up.setAttribute('aria-label', 'Subir camada')
      const down = document.createElement('button')
      down.type = 'button'; down.className = 'gray'; down.dataset.layerMove = layer.id; down.dataset.direction = '-1'
      down.textContent = '↓'; down.setAttribute('aria-label', 'Descer camada')
      row.append(select, nameInput, visibility, lock, up, down)
      if (layer.id !== 'base') {
        const remove = document.createElement('button')
        remove.type = 'button'; remove.className = 'gray'; remove.dataset.layerDelete = layer.id
        remove.textContent = 'Excluir'; remove.setAttribute('aria-label', 'Excluir camada ' + layer.name)
        row.append(remove)
      }
      layersBox.append(row)
    }
  }
  function renderFavorites() {
    const box = $('#paletteFavorites')
    if (!box) return
    box.innerHTML = ''
    favorites.forEach((hex, index) => {
      const wrap = document.createElement('span')
      wrap.className = 'fav-wrap'
      const chip = document.createElement('button')
      chip.type = 'button'; chip.className = 'fav-chip'; chip.dataset.fav = hex
      chip.setAttribute('aria-label', 'Cor favorita ' + hex); chip.setAttribute('aria-pressed', String(color === hex))
      const swatch = document.createElement('canvas'); swatch.width = swatch.height = 18
      const ctx = swatch.getContext('2d'); ctx.fillStyle = hex; ctx.fillRect(0, 0, 18, 18)
      chip.append(swatch)
      chip.onclick = () => pick(hex)
      const up = document.createElement('button')
      up.type = 'button'; up.className = 'fav-tool'; up.textContent = '↑'; up.dataset.favMove = String(index)
      up.dataset.favDirection = '-1'; up.setAttribute('aria-label', 'Mover favorita para cima')
      up.disabled = index === 0
      const down = document.createElement('button')
      down.type = 'button'; down.className = 'fav-tool'; down.textContent = '↓'; down.dataset.favMove = String(index)
      down.dataset.favDirection = '1'; down.setAttribute('aria-label', 'Mover favorita para baixo')
      down.disabled = index === favorites.length - 1
      const remove = document.createElement('button')
      remove.type = 'button'; remove.className = 'fav-tool'; remove.textContent = '×'
      remove.dataset.favRemove = String(index); remove.setAttribute('aria-label', 'Remover cor favorita')
      wrap.append(chip, up, down, remove)
      box.append(wrap)
    })
  }
  async function persistFavorites() {
    if (!me.role) return
    try {
      const result = await api('palette', {colors: favorites}, 'PUT')
      if (Array.isArray(result.colors)) favorites = result.colors
      renderFavorites()
    } catch (error) { throw error }
  }
  const saveFavorites = act(() => persistFavorites())

  colors.forEach((hex, i) => {
    const chip = document.createElement('button')
    chip.type = 'button'
    chip.setAttribute('aria-label', 'Cor ' + hex)
    const swatch = document.createElement('canvas')
    swatch.width = swatch.height = 20
    const ctx = swatch.getContext('2d')
    ctx.fillStyle = hex
    ctx.fillRect(0, 0, 20, 20)
    chip.append(swatch)
    chip.onclick = () => pick(i)
    $('#palette').append(chip)
  })
  pick(0)
  renderFavorites()
  if (me.role) {
    api('palette').then(result => {
      favorites = Array.isArray(result.colors) ? result.colors : []
      renderFavorites()
    }).catch(() => {})
  }
  $('#pencil').onclick = () => setTool('pencil')
  $('#fill').onclick = () => setTool('fill')
  $('#erase').onclick = () => { setTool('pencil'); pick(3) }
  for (const shape of shapes) {
    const button = document.getElementById(shape)
    if (button) button.onclick = () => setTool(shape)
  }
  if ($('#useCustom')) {
    $('#useCustom').onclick = () => pick($('#customColor').value.toLowerCase())
    $('#customColor').oninput = () => pick($('#customColor').value.toLowerCase())
    $('#addFavorite').onclick = act(async () => {
      if (!me.role) { message('Paleta', 'Entre em uma conta para salvar cores favoritas.'); return }
      const hex = ($('#customColor').value || color || '').toLowerCase()
      if (!HEX.test(hex)) { message('Paleta', 'Escolha uma cor válida no seletor.'); return }
      pick(hex)
      if (!favorites.includes(hex)) {
        if (favorites.length >= 24) { message('Paleta', 'Limite de 24 cores favoritas.'); return }
        favorites.push(hex)
        await persistFavorites()
      }
    })
  }
  if ($('#paletteFavorites')) {
    $('#paletteFavorites').addEventListener('click', event => {
      const remove = event.target.closest('[data-fav-remove]')
      if (remove) { favorites.splice(Number(remove.dataset.favRemove), 1); saveFavorites(); return }
      const move = event.target.closest('[data-fav-move]')
      if (move) {
        const index = Number(move.dataset.favMove), direction = Number(move.dataset.favDirection)
        const target = index + direction
        if (target >= 0 && target < favorites.length) {
          ;[favorites[index], favorites[target]] = [favorites[target], favorites[index]]
          saveFavorites()
        }
      }
    })
  }
  if (full) {
    $('#undo').onclick = () => emit({type: 'undo'})
    $('#redo').onclick = () => emit({type: 'redo'})
    $('#clear').onclick = () => { if (confirm('Limpar todo o desenho?')) emit({type: 'clear'}) }
    $('#addLayer').onclick = () => {
      const model = buildDocument(state.ops)
      let id
      do { layerCounter += 1; id = 'l' + layerCounter } while (model.some(layer => layer.id === id))
      const name = 'Camada ' + model.length
      activeLayer = id
      emit({type:'layer', action:'add', id, name})
      renderLayers()
    }
    $('#layers').addEventListener('click', event => {
      const select = event.target.closest('[data-layer-select]')
      if (select) { activeLayer = select.dataset.layerSelect; preview = null; stop(); drawNow(); renderLayers(); return }
      const visibility = event.target.closest('[data-layer-visibility]')
      if (visibility) {
        const layer = buildDocument(state.ops).find(item => item.id === visibility.dataset.layerVisibility)
        if (layer) { emit({type:'layer', action:'visibility', id:layer.id, visible:!layer.visible}); renderLayers() }
        return
      }
      const lock = event.target.closest('[data-layer-lock]')
      if (lock) {
        const layer = buildDocument(state.ops).find(item => item.id === lock.dataset.layerLock)
        if (layer) { emit({type:'layer', action:'lock', id:layer.id, locked:!layer.locked}); renderLayers() }
        return
      }
      const move = event.target.closest('[data-layer-move]')
      if (move) {
        const model = buildDocument(state.ops)
        const index = model.findIndex(item => item.id === move.dataset.layerMove)
        const target = index + Number(move.dataset.direction)
        if (index >= 0 && target >= 0 && target < model.length) {
          emit({type:'layer', action:'move', id:move.dataset.layerMove, to:target}); renderLayers()
        }
        return
      }
      const remove = event.target.closest('[data-layer-delete]')
      if (remove) {
        const model = buildDocument(state.ops)
        if (model.length <= 1) { message('Camadas', 'Mantenha ao menos uma camada.'); return }
        if (confirm('Excluir esta camada e seu conteúdo?')) {
          emit({type:'layer', action:'delete', id:remove.dataset.layerDelete})
          renderLayers()
        }
      }
    })
    $('#layers').addEventListener('change', event => {
      const input = event.target.closest('[data-layer-name]')
      if (input) {
        const name = input.value.trim()
        if (name) emit({type:'layer', action:'rename', id:input.dataset.layerName, name})
        renderLayers()
      }
    })
  }
  function coord(e) {
    const rect = paper.getBoundingClientRect()
    return [[e.clientX - rect.x, rect.width, 640], [e.clientY - rect.y, rect.height, 480]]
      .map(([v, size, max]) => Math.max(0, Math.min(max - 1, Math.floor(v * max / size))))
  }
  function flush() {
    if (pending.length) emit({type:'points', points: pending.splice(0, 32)})
  }
  function stop() {
    clearInterval(timer)
    pointer = null
    pending = []
  }
  const isShape = name => shapes.includes(name)
  paper.onpointerdown = e => {
    if (!enabled || e.button !== 0) return
    if (full && !layerUsable()) return
    if (typeof color === 'string') {
      // Cores personalizadas usam operações de traço com hex.
    }
    if (tool === 'fill') {
      e.preventDefault()
      emit({type:'fill', color, points:[coord(e)], ...(activeLayer !== 'base' ? {layer:activeLayer} : {})})
      return
    }
    if (isShape(tool)) {
      if (!full) return
      e.preventDefault()
      pointer = e.pointerId
      paper.setPointerCapture(pointer)
      shapeStart = coord(e)
      preview = {kind:'shape', shape:tool, color, width:Number($('#brush select').value),
        points:[shapeStart, shapeStart], layer:activeLayer}
      drawNow()
      return
    }
    if (pointer !== null) return
    pointer = e.pointerId
    paper.setPointerCapture(pointer)
    emit({type:'begin', color, width:Number($('#brush select').value), points:[coord(e)],
      ...(activeLayer !== 'base' ? {layer:activeLayer} : {})})
    timer = setInterval(flush, 40)
  }
  paper.onpointermove = e => {
    if (e.pointerId !== pointer) return
    if (shapeStart !== null && preview) {
      preview.points = [shapeStart, coord(e)]
      drawNow()
      return
    }
    pending[Math.min(pending.length, 31)] = coord(e)
  }
  function finishShape(e) {
    if (shapeStart === null) return stop()
    const end = e && e.clientX !== undefined ? coord(e) : preview?.points[1] || shapeStart
    const shape = tool
    const payload = {type:'shape', shape, color, width:Number($('#brush select').value),
      points:[shapeStart, end], ...(activeLayer !== 'base' ? {layer:activeLayer} : {})}
    shapeStart = null; preview = null; pointer = null
    emit(payload)
  }
  paper.onpointerup = e => {
    if (e.pointerId !== pointer) return
    if (shapeStart !== null) { finishShape(e); try { paper.releasePointerCapture?.(pointer) } catch {}; stop(); return }
    flush(); emit({type:'end'}); stop()
  }
  paper.onlostpointercapture = e => {
    if (e.pointerId !== pointer) return
    if (shapeStart !== null) { finishShape(e); stop(); return }
    flush(); emit({type:'end'}); stop()
  }
  if (full) renderLayers()
  apply({type: 'clear'})
  return {apply, data: () => state.ops,
    replace(board) {
      stop()
      state.ops = Array.isArray(board) ? board : []
      state.redo = []
      activeLayer = 'base'
      preview = null; shapeStart = null
      drawNow(); renderLayers()
    },
    enable(value) {
      enabled = value; $('#brush').hidden = !value
      const panel = $('#layerPanel'); if (panel) panel.hidden = !value
      if (!value) stop()
    }}
}

export async function practice(id) {
  const board = editor($('#studio'))
  if (id) board.replace((await api('drawings/' + encodeURIComponent(id))).operations)
  $('#studio').insertAdjacentHTML('beforeend', `<p><button class="gray" id="export">Exportar PNG</button>
    <button class="orange" id="save">Salvar desenho</button> <a href="/meus-desenhos/">Meus desenhos</a></p>`)
  $('#export').onclick = () => {
    const link = document.createElement('a')
    link.href = $('#paper').toDataURL()
    link.download = 'desenho.png'
    link.click()
  }
  $('#save').onclick = act(async () => {
    if (!me.role) return message('Salvar', 'Entre em uma conta confirmada para salvar seus desenhos.')
    if (!board.data().length) return message('Salvar', 'Faça um desenho primeiro.')
    await api('drawings', {operations: board.data()})
    modal('Desenho salvo', '<a href="/meus-desenhos/">Ver meus desenhos e publicar</a>')
  })
}
