const show = (id, text) => { document.getElementById(id).textContent = text }

async function read(path) {
  const response = await fetch(path)
  if (!response.ok) throw new Error()
  return response.json()
}

async function check() {
  let stage = "http"
  try {
    const health = await read("/health")
    show("http", "Disponível")
    show("version", health.version)
    stage = "db"
    const db = await read("/api/v1/diagnostics")
    show("db", db.journal === "wal" && db.foreignKeys ? "WAL · schema " + db.schema : "Configuração inválida")
    stage = "ws"
    const session = await read("/api/v1/session")
    const url = new URL("/ws/v1", location.href)
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:"
    const socket = new WebSocket(url)
    socket.onopen = () => socket.send(JSON.stringify({v: 1, type: "sync", csrf: session.csrf}))
    socket.onmessage = event => {
      const data = JSON.parse(event.data)
      if (data.type === "ready") socket.send(JSON.stringify({v: 1, type: "ping"}))
      if (data.type === "pong") show("ws", "Conectado")
    }
    socket.onclose = () => show("ws", "Desconectado")
    window.addEventListener("pagehide", () => socket.close())
  } catch {
    show(stage, "Falha na verificação")
  }
}

check()
