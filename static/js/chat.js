const messagesEl = document.getElementById('messages');
const inputEl    = document.getElementById('msg-input');
const sendBtn    = document.getElementById('send-btn');
const typingEl   = document.getElementById('typing');

// ── Utilidades ──────────────────────────────────────────────────────────────

function now() {
  return new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
}

function scrollBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function autoResize(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 140) + 'px';
}

// Convierte markdown básico a HTML seguro
function formatText(text) {
  // Sanitizar primero (evitar XSS)
  const div = document.createElement('div');
  div.textContent = text;
  let safe = div.innerHTML;

  // Markdown simple
  safe = safe
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/`(.+?)`/g, '<code>$1</code>')
    .replace(/^#{1,3}\s(.+)/gm, '<strong>$1</strong>')
    .replace(/^[-•]\s(.+)/gm, '<li>$1</li>')
    .replace(/(<li>.*<\/li>)/gs, '<ul>$1</ul>')
    .replace(/\n\n/g, '<br><br>')
    .replace(/\n/g, '<br>');

  return safe;
}

// ── Renderizar mensajes ─────────────────────────────────────────────────────

function appendMessage(role, text) {
  const isBot  = role === 'bot';
  const msg    = document.createElement('div');
  msg.className = `message ${isBot ? 'bot-message' : 'user-message'}`;

  msg.innerHTML = `
    <div class="message-avatar">${isBot ? '🥑' : '👤'}</div>
    <div class="message-content">
      <div class="message-bubble">${isBot ? formatText(text) : escapeHtml(text)}</div>
      <div class="message-time">${now()}</div>
    </div>
  `;

  messagesEl.appendChild(msg);
  scrollBottom();
  return msg;
}

function escapeHtml(str) {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/\n/g, '<br>');
}

// ── Enviar mensaje ──────────────────────────────────────────────────────────

async function sendMessage() {
  const text = inputEl.value.trim();
  if (!text || sendBtn.disabled) return;

  // Mostrar mensaje del usuario
  appendMessage('user', text);
  inputEl.value = '';
  inputEl.style.height = 'auto';

  // Estado de carga
  sendBtn.disabled = true;
  typingEl.style.display = 'flex';
  scrollBottom();

  try {
    const res = await fetch('/chat/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
    });

    const data = await res.json();
    typingEl.style.display = 'none';

    if (data.error) {
      appendMessage('bot', '⚠ ' + data.error);
    } else {
      appendMessage('bot', data.reply || 'Sin respuesta.');
    }

    // Actualizar sidebar stats después de cada mensaje
    loadSummary();

  } catch (err) {
    typingEl.style.display = 'none';
    appendMessage('bot', '⚠ Error de conexión. Verifica que el servidor esté corriendo.');
  } finally {
    sendBtn.disabled = false;
    inputEl.focus();
  }
}

function sendQuick(text) {
  inputEl.value = text;
  sendMessage();
  // Cerrar sidebar en móvil
  document.querySelector('.sidebar')?.classList.remove('open');
}

// ── Teclado ─────────────────────────────────────────────────────────────────

function handleKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
}

// ── Sidebar en móvil ────────────────────────────────────────────────────────

function toggleSidebar() {
  document.querySelector('.sidebar').classList.toggle('open');
}

// ── Stats del sidebar ────────────────────────────────────────────────────────

async function loadSummary() {
  try {
    const res  = await fetch('/chat/summary');
    const data = await res.json();
    if (data.error) return;

    const calPct  = Math.min(data.pct_calories, 100);
    const protPct = Math.min(data.pct_protein, 100);

    document.getElementById('cal-bar').style.width  = calPct + '%';
    document.getElementById('prot-bar').style.width = protPct + '%';
    document.getElementById('cal-text').textContent =
      `${data.calories_consumed} / ${data.calories_goal} kcal`;
    document.getElementById('prot-text').textContent =
      `${data.protein_consumed} / ${data.protein_goal}g`;
    document.getElementById('meals-meta').textContent =
      `${data.meals_today} comidas hoy · ${data.remaining} kcal restantes`;

    // Color dinámico de calorías
    const fill = document.getElementById('cal-bar');
    if (data.pct_calories > 110) {
      fill.style.background = 'linear-gradient(90deg, #f87171, #dc2626)';
    } else if (data.pct_calories > 85) {
      fill.style.background = 'linear-gradient(90deg, #34d399, #059669)';
    }
  } catch (_) {}
}

// ── Limpiar chat ─────────────────────────────────────────────────────────────

async function clearChat() {
  await fetch('/chat/send', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: '/limpiar' }),
  });

  // Limpiar visualmente excepto el primer mensaje
  const msgs = messagesEl.querySelectorAll('.message');
  msgs.forEach((m, i) => { if (i > 0) m.remove(); });

  appendMessage('bot', 'Conversación reiniciada. ¿En qué te puedo ayudar? 😊');
  document.querySelector('.sidebar')?.classList.remove('open');
}

// Focus inicial
inputEl?.focus();
