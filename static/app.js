const boardEl = document.getElementById("board");
const messageEl = document.getElementById("message");
const statusEl = document.getElementById("status-text");
const engineEl = document.getElementById("engine");
const undoBtn = document.getElementById("undo");
const resignBtn = document.getElementById("resign");

let sessionId = null;
let board = [];
let gameOver = false;

function createBoard() {
  boardEl.innerHTML = "";
  for (let row = 0; row < 15; row++) {
    for (let col = 0; col < 15; col++) {
      const cell = document.createElement("button");
      cell.className = "cell";
      cell.type = "button";
      cell.dataset.row = String(row);
      cell.dataset.col = String(col);
      cell.addEventListener("click", () => play(row, col));
      boardEl.appendChild(cell);
    }
  }
}

function syncBoard() {
  [...boardEl.children].forEach((cell) => {
    const row = Number(cell.dataset.row);
    const col = Number(cell.dataset.col);
    cell.classList.remove("black", "white");
    if (board[row]?.[col] === 1) cell.classList.add("black");
    if (board[row]?.[col] === 2) cell.classList.add("white");
    cell.disabled = !sessionId || gameOver || board[row]?.[col] !== 0;
  });
}

function applyState(state) {
  sessionId = state.session_id;
  board = state.board;
  gameOver = state.game_over;
  messageEl.textContent = state.message || "进行中";
  engineEl.textContent = state.use_rapfi ? "Rapfi" : "Rapfi 不可用";
  undoBtn.disabled = !sessionId || gameOver;
  resignBtn.disabled = !sessionId || gameOver;
  syncBoard();
}

async function postJSON(url, payload) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "request failed");
  return data;
}

async function newGame(playerFirst) {
  try {
    const state = await postJSON("/api/new_game", { player_first: playerFirst });
    applyState(state);
  } catch (error) {
    messageEl.textContent = error.message;
  }
}

async function play(row, col) {
  if (!sessionId || gameOver) return;
  try {
    const state = await postJSON("/api/move", { session_id: sessionId, row, col });
    applyState(state);
  } catch (error) {
    messageEl.textContent = error.message;
  }
}

async function undo() {
  if (!sessionId || gameOver) return;
  try {
    const state = await postJSON("/api/undo", { session_id: sessionId });
    applyState(state);
  } catch (error) {
    messageEl.textContent = error.message;
  }
}

async function resign() {
  if (!sessionId || gameOver) return;
  try {
    const state = await postJSON("/api/resign", { session_id: sessionId });
    applyState(state);
  } catch (error) {
    messageEl.textContent = error.message;
  }
}

async function loadStatus() {
  try {
    const response = await fetch("/api/status");
    const data = await response.json();
    const activeMinutes = Math.floor(data.active_session_window_seconds / 60);
    statusEl.textContent = `服务在线，最近 ${activeMinutes} 分钟内活动且未结束的对局 ${data.active_sessions} 个`;
    engineEl.textContent = data.use_rapfi
      ? `Rapfi (${data.rapfi_time_limit_ms}ms, 重试 ${data.rapfi_retry_count} 次)`
      : "Rapfi 不可用";
  } catch {
    statusEl.textContent = "服务状态获取失败";
  }
}

document.getElementById("new-player-first").addEventListener("click", () => newGame(true));
document.getElementById("new-ai-first").addEventListener("click", () => newGame(false));
undoBtn.addEventListener("click", undo);
resignBtn.addEventListener("click", resign);

createBoard();
loadStatus();
setInterval(loadStatus, 30000);
