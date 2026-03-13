# Gomoku Web

`gomoku.micuks.click` 的五子棋服务，给用户和 OpenClaw 都能直接读懂的说明。

## 目标

- 对外提供一个可直接游玩的五子棋网页
- 后端提供稳定的 JSON API
- AI 默认走本机 Rapfi，不再为每个会话起 Docker 容器

## 当前结构

请求链路：

`Cloudflare -> Caddy -> 127.0.0.1:5000 -> Flask app -> Rapfi/local AI`

关键文件：

- `app.py`: Flask 服务、会话管理、API 路由
- `game.py`: 棋盘规则和内置 fallback AI
- `rapfi_engine.py`: Rapfi 包装层，默认走本机二进制
- `local-rapfi/`: 从 `rapfi-engine` Docker 镜像提取出的本机可执行文件和模型
- `templates/index.html`: 页面模板
- `static/app.js`: 前端交互逻辑
- `static/style.css`: 页面和棋盘样式
- `deploy/gomoku-web.service`: 受版本控制的 systemd 用户服务单元

## Rapfi 运行方式

默认模式：

- 使用 `local-rapfi/run-rapfi.sh`
- 通过 `LD_LIBRARY_PATH` 指向仓库内自带运行库
- 避免 `docker run --rm -i rapfi-engine` 造成的容器泄露和日志膨胀

如需强制回退到 Docker：

```bash
RAPFI_USE_DOCKER=1 python3 app.py
```

## API

### `GET /api/status`

返回：

```json
{
  "use_rapfi": true,
  "active_sessions": 0,
  "total_sessions": 0,
  "active_session_window_seconds": 300,
  "rapfi_time_limit_ms": 5000,
  "rapfi_retry_count": 1
}
```

其中 `active_sessions` 表示“最近 5 分钟内有操作且未结束的对局”。

### `POST /api/new_game`

请求：

```json
{
  "player_first": true
}
```

### `POST /api/move`

请求：

```json
{
  "session_id": "uuid",
  "row": 7,
  "col": 7
}
```

### `POST /api/undo`

请求：

```json
{
  "session_id": "uuid"
}
```

### `POST /api/resign`

请求：

```json
{
  "session_id": "uuid"
}
```

通用响应字段：

- `session_id`
- `board`
- `board_size`
- `player_stone`
- `ai_stone`
- `current_turn`
- `game_over`
- `winner`
- `message`
- `ai_move`
- `use_rapfi`

## 部署与运行

仓库内保存的 systemd 单元在：

- `deploy/gomoku-web.service`

机器上实际启用的用户服务路径：

- `/root/.config/systemd/user/gomoku-web.service`

空闲窗口自动上线脚本：

- `deploy/restart_when_idle.py`

常用命令：

```bash
systemctl --user daemon-reload
systemctl --user enable --now gomoku-web.service
systemctl --user status gomoku-web.service --no-pager
curl http://127.0.0.1:5000/api/status
curl -I https://gomoku.micuks.click
```

## 已知故障模型

### 1. 域名 `502`

通常表示：

- Caddy 还在，但 `127.0.0.1:5000` 上游没起来

先查：

```bash
systemctl --user status gomoku-web.service --no-pager
curl http://127.0.0.1:5000/api/status
```

### 2. 页面能打开，但 `static/app.js` / `static/style.css` 返回 `404`

通常表示：

- 项目目录不完整
- 服务跑着，但静态文件缺失

### 3. Docker 日志暴涨

旧方案的问题：

- 残留测试进程或旧服务不断执行 `docker run --rm -i rapfi-engine`
- 会留下大量容器 JSON 日志

当前默认方案已经绕开这个路径；如果日志又暴涨，先查是否有人显式设置了 `RAPFI_USE_DOCKER=1`。

### 4. 日志里很多 `400/404`

不一定是应用故障。

公网探测器常见请求包括：

- TLS 握手垃圾字节直接打到 HTTP 端口
- `SSH-2.0-Go`
- `/HNAP1`
- `/sdk`
- `/nmaplowercheck...`

这类日志是扫描噪音，不等于五子棋逻辑出错。

## 冒烟测试

本机直接测：

```bash
python - <<'PY'
import requests
base = 'http://127.0.0.1:5000'
state = requests.post(base + '/api/new_game', json={'player_first': True}, timeout=10).json()
move = requests.post(
    base + '/api/move',
    json={'session_id': state['session_id'], 'row': 7, 'col': 7},
    timeout=10,
).json()
print(state['session_id'])
print(move['message'], move['ai_move'])
PY
```

## 给 OpenClaw 的约定

- 修改服务行为时，优先改 `gomoku-web/` 仓库文件，不要只改机器本地临时命令
- 如果改了 systemd 单元，记得同时更新 `deploy/gomoku-web.service`
- 如果 Rapfi 路径变了，优先保证本机直跑，其次才是 Docker fallback
- 排查错误时，先区分“上游挂了”“静态文件缺失”“公网扫描噪音”，不要混在一起判断
