from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import struct
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lob_sim.models import Side, TimeInForce
from lob_sim.simulator import MarketSimulator

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "frontend"


class WebSocketClient:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    async def send_json(self, payload: dict) -> None:
        await self.send_text(json.dumps(payload, separators=(",", ":")))

    async def send_text(self, message: str) -> None:
        data = message.encode("utf-8")
        self.writer.write(_encode_ws_frame(data))
        await self.writer.drain()

    async def send_pong(self, payload: bytes = b"") -> None:
        self.writer.write(_encode_ws_frame(payload, opcode=0xA))
        await self.writer.drain()

    async def close(self) -> None:
        if self.writer.is_closing():
            return
        self.writer.write(_encode_ws_frame(b"", opcode=0x8))
        await self.writer.drain()
        self.writer.close()
        await self.writer.wait_closed()


class LOBWebServer:
    def __init__(self, host: str, port: int, seed: int = 7) -> None:
        self.host = host
        self.port = port
        self.simulator = MarketSimulator(seed=seed)
        self.clients: set[WebSocketClient] = set()
        self.lock = asyncio.Lock()

    async def serve(self) -> None:
        server = await asyncio.start_server(self._handle_connection, self.host, self.port)
        simulator_task = asyncio.create_task(self._simulation_loop())
        addresses = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
        print(f"LOB Lab listening on {addresses}", flush=True)
        print(f"Open http://{self.host}:{self.port}", flush=True)
        try:
            async with server:
                await server.serve_forever()
        finally:
            simulator_task.cancel()

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request = await _read_http_request(reader)
            if request is None:
                writer.close()
                await writer.wait_closed()
                return

            method, raw_path, headers, body = request
            parsed = urlparse(raw_path)
            if headers.get("upgrade", "").lower() == "websocket" and parsed.path == "/ws/book":
                await self._handle_websocket(reader, writer, headers)
                return

            await self._handle_http(method, parsed.path, parse_qs(parsed.query), headers, body, writer)
        except (ConnectionError, asyncio.IncompleteReadError):
            writer.close()
        except Exception as exc:
            await _send_response(
                writer,
                500,
                {"error": "internal_error", "detail": str(exc)},
                content_type="application/json",
            )

    async def _handle_http(
        self,
        method: str,
        path: str,
        query: dict,
        headers: dict[str, str],
        body: bytes,
        writer: asyncio.StreamWriter,
    ) -> None:
        if method == "GET" and path == "/api/snapshot":
            async with self.lock:
                payload = self.simulator.snapshot()
            await _send_response(writer, 200, payload, content_type="application/json")
            return

        if method == "POST" and path == "/api/order":
            payload = json.loads(body.decode("utf-8") or "{}")
            result = await self._apply_action(payload)
            await _send_response(writer, 200, result, content_type="application/json")
            return

        if method != "GET":
            await _send_response(writer, 405, {"error": "method_not_allowed"}, "application/json")
            return

        file_path = _resolve_static_path(path)
        if file_path is None or not file_path.exists() or not file_path.is_file():
            await _send_response(writer, 404, {"error": "not_found"}, "application/json")
            return

        content = file_path.read_bytes()
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        await _send_bytes(writer, 200, content, content_type)

    async def _handle_websocket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
    ) -> None:
        key = headers.get("sec-websocket-key")
        if not key:
            await _send_response(writer, 400, {"error": "missing_websocket_key"}, "application/json")
            return

        accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        )
        writer.write(response.encode("ascii"))
        await writer.drain()

        client = WebSocketClient(reader, writer)
        self.clients.add(client)
        async with self.lock:
            await client.send_json(self.simulator.snapshot())

        try:
            while True:
                opcode, payload = await _read_ws_frame(reader)
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    await client.send_pong(payload)
                    continue
                if opcode != 0x1:
                    continue

                message = json.loads(payload.decode("utf-8"))
                result = await self._apply_action(message)
                await client.send_json({"type": "ack", "result": result})
        finally:
            self.clients.discard(client)
            await client.close()

    async def _apply_action(self, message: dict) -> dict:
        async with self.lock:
            action = message.get("action")
            if action == "market":
                result = self.simulator.submit_market(
                    Side.parse(message.get("side", "buy")),
                    int(message.get("quantity", 100)),
                    trader_id="dashboard",
                )
                response = result.to_dict()
            elif action == "limit":
                result = self.simulator.submit_limit(
                    Side.parse(message.get("side", "buy")),
                    int(message.get("quantity", 100)),
                    float(message.get("price")),
                    trader_id="dashboard",
                    tif=TimeInForce.parse(message.get("tif", "gtc")),
                )
                response = result.to_dict()
            elif action == "cancel":
                response = {
                    "cancelled": self.simulator.cancel(str(message.get("order_id", ""))),
                    "order_id": message.get("order_id"),
                }
            elif action == "pause":
                self.simulator.running = False
                response = {"running": False}
            elif action == "resume":
                self.simulator.running = True
                response = {"running": True}
            elif action == "reset":
                seed = message.get("seed")
                snapshot = self.simulator.reset(seed=int(seed) if seed is not None else self.simulator.seed)
                response = {"reset": True, "snapshot": snapshot}
            else:
                response = {"error": "unknown_action", "action": action}

            snapshot = self.simulator.snapshot()

        await self._broadcast(snapshot)
        return response

    async def _simulation_loop(self) -> None:
        while True:
            await asyncio.sleep(0.25)
            async with self.lock:
                snapshot = self.simulator.step()
            await self._broadcast(snapshot)

    async def _broadcast(self, payload: dict) -> None:
        disconnected: list[WebSocketClient] = []
        for client in tuple(self.clients):
            try:
                await client.send_json(payload)
            except (ConnectionError, RuntimeError, asyncio.IncompleteReadError):
                disconnected.append(client)
        for client in disconnected:
            self.clients.discard(client)


async def _read_http_request(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str], bytes] | None:
    raw = await reader.readuntil(b"\r\n\r\n")
    head = raw.decode("iso-8859-1")
    lines = head.split("\r\n")
    if not lines or not lines[0]:
        return None

    parts = lines[0].split()
    if len(parts) < 2:
        return None
    method, path = parts[0].upper(), parts[1]
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.lower()] = value.strip()

    length = int(headers.get("content-length", "0") or 0)
    body = await reader.readexactly(length) if length else b""
    return method, path, headers, body


async def _read_ws_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    header = await reader.readexactly(2)
    first, second = header
    opcode = first & 0x0F
    masked = second & 0x80
    length = second & 0x7F
    if length == 126:
        length = struct.unpack(">H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack(">Q", await reader.readexactly(8))[0]

    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length) if length else b""
    if masked:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return opcode, payload


def _encode_ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    first = 0x80 | opcode
    length = len(payload)
    if length < 126:
        header = struct.pack(">BB", first, length)
    elif length < 2**16:
        header = struct.pack(">BBH", first, 126, length)
    else:
        header = struct.pack(">BBQ", first, 127, length)
    return header + payload


def _resolve_static_path(path: str) -> Path | None:
    relative = "index.html" if path in {"/", ""} else path.lstrip("/")
    candidate = (STATIC_DIR / relative).resolve()
    try:
        candidate.relative_to(STATIC_DIR.resolve())
    except ValueError:
        return None
    return candidate


async def _send_response(
    writer: asyncio.StreamWriter,
    status: int,
    payload: dict,
    content_type: str,
) -> None:
    body = json.dumps(payload, indent=2).encode("utf-8")
    await _send_bytes(writer, status, body, content_type)


async def _send_bytes(
    writer: asyncio.StreamWriter,
    status: int,
    body: bytes,
    content_type: str,
) -> None:
    reason = {
        200: "OK",
        400: "Bad Request",
        404: "Not Found",
        405: "Method Not Allowed",
        500: "Internal Server Error",
    }.get(status, "OK")
    header = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    writer.write(header + body)
    await writer.drain()
    writer.close()
    await writer.wait_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the LOB Lab demo server.")
    parser.add_argument("--host", default=os.environ.get("LOB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    asyncio.run(LOBWebServer(host=args.host, port=args.port, seed=args.seed).serve())


if __name__ == "__main__":
    main()
