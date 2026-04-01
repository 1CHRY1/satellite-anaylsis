import asyncio
import json
import traceback
import websockets

# from agent.nocloud_executor import NoCloudExecutor  # 原版，测试完恢复
from agent.nocloud_executor_benchmark import NoCloudBenchmarkExecutor as NoCloudExecutor


class AgentWebSocketClient:
    def __init__(self, config):
        self.config = config
        self.ws = None
        self.nocloud_executor = NoCloudExecutor(config, self._send)

    async def _send(self, msg: dict):
        if self.ws is not None:
            await self.ws.send(json.dumps(msg))

    async def _handle_message(self, raw: str):
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            print(f"[WS] Invalid JSON: {raw[:200]}")
            return

        msg_type = msg.get("type")

        if msg_type == "registered":
            print(f"[WS] Authenticated successfully")
        elif msg_type == "heartbeat_ack":
            pass
        elif msg_type == "auth_failed":
            print(f"[WS] Auth failed: {msg.get('message')}")
        elif msg_type == "nocloud_execute":
            asyncio.get_event_loop().run_in_executor(
                None, self.nocloud_executor.execute, msg
            )
        elif msg_type == "nocloud_cancel":
            self.nocloud_executor.cancel(msg.get("taskId"))
        elif msg_type == "replaced":
            print(f"[WS] Replaced by another agent: {msg.get('message')}")
        elif msg_type == "error":
            print(f"[WS] Server error: {msg.get('message')}")
        else:
            print(f"[WS] Unknown message type: {msg_type}")

    async def _heartbeat(self):
        while True:
            await asyncio.sleep(30)
            try:
                await self._send({"type": "heartbeat"})
            except Exception:
                break

    async def _connect(self):
        url = self.config.ws_url
        print(f"[WS] Connecting to {url} ...")

        async with websockets.connect(url, ping_interval=None) as ws:
            self.ws = ws
            print(f"[WS] Connected. Authenticating...")

            # Send auth
            await self._send({
                "type": "auth",
                "token": self.config.token,
            })

            # Start heartbeat
            heartbeat_task = asyncio.create_task(self._heartbeat())

            try:
                async for raw_msg in ws:
                    await self._handle_message(raw_msg)
            finally:
                heartbeat_task.cancel()
                self.ws = None

    async def run(self):
        backoff = 5
        max_backoff = 60

        while True:
            try:
                await self._connect()
            except (websockets.ConnectionClosed, ConnectionRefusedError, OSError) as e:
                print(f"[WS] Disconnected: {e}. Reconnecting in {backoff}s...")
            except Exception as e:
                print(f"[WS] Error: {e}")
                traceback.print_exc()
                print(f"[WS] Reconnecting in {backoff}s...")

            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)
