"""Local OpenAI chat completions backed by a persistent Antigravity CLI session."""

import argparse
import asyncio
from contextlib import aclosing, asynccontextmanager, suppress
import hashlib
import json
import logging
from pathlib import Path
import shutil
import time
import uuid

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse


MODELS = (
    "gemini-helium-low",
    "gemini-helium-medium",
    "gemini-4-neon-low",
    "gemini-4-neon-medium",
)
WORK_DIR = Path(__file__).resolve().parents[1] / "cache" / "agy_cwd"
AGY_BIN = shutil.which("agy") or str(Path.home() / ".local" / "bin" / "agy")
WARMUP = "系统预热：只需回复 OK，不要调用任何工具。"
RULES = (
    "这是纯虚拟主播实时对话。绝对禁止调用任何工具、执行命令、搜索网页、"
    "操作文件或调用子代理。只输出角色说的话和设定允许的 [expression] 表情标签。"
    "不要输出角色名前缀、解释、Markdown 列表或代码块。"
)


def content_text(content):
    if isinstance(content, list):
        return "\n".join(part["text"] for part in content if part.get("type") == "text")
    return content or ""


def initial_prompt(system, dialogue):
    history = "\n".join(f"{role}: {text}" for role, text in dialogue[:-1])
    prompt = f"{RULES}\n\n角色设定：\n{system}\n\n"
    if history:
        prompt += f"对话历史：\n{history}\n\n"
    return prompt + f"用户：{dialogue[-1][1]}"


class Worker:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.process = None
        self.model = None
        self.system_hash = None
        self.dialogue_len = 0
        self.warmed_up = False

    @property
    def ready(self):
        return self.process is not None and self.process.returncode is None and self.model is not None

    async def stop(self):
        process = self.process
        self.process = self.model = self.system_hash = None
        self.dialogue_len = 0
        self.warmed_up = False
        if process and process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=3)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()

    async def read_event(self):
        line = await self.process.stdout.readline()
        if not line:
            raise RuntimeError("agy exited before completing the request")
        return json.loads(line)

    async def start(self, model):
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        self.process = await asyncio.create_subprocess_exec(
            AGY_BIN, "--input-format", "stream-json", "--output-format", "stream-json",
            "--disable-slash-commands", "--model", model, "-p", "",
            cwd=WORK_DIR,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=4 * 1024 * 1024,
        )
        if (await self.read_event()).get("event") != "init":
            raise RuntimeError("Expected agy init event")
        self.model = model

    async def send(self, prompt):
        event = {"event": "user", "message": {"role": "user", "content": prompt}}
        self.process.stdin.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
        await self.process.stdin.drain()
        streamed = False
        while True:
            event = await self.read_event()
            if event.get("event") == "step_update":
                step = event["step_update"]
                if step.get("step_type") == "agent_response" and step.get("text_delta"):
                    streamed = True
                    yield step["text_delta"]
            elif event.get("event") == "result":
                result = event["result"]
                if result["status"] != "SUCCESS":
                    raise RuntimeError(result.get("response") or "agy turn failed")
                if not streamed:
                    yield result.get("response", "")
                return

    async def warmup(self, model):
        async with self.lock:
            try:
                await self.start(model)
                async for _ in self.send(WARMUP):
                    pass
                self.warmed_up = True
            except Exception:
                logging.exception("agy warmup failed")
                await self.stop()

    async def chat(self, model, system, dialogue):
        system_hash = hashlib.sha256(system.encode()).digest()
        async with self.lock:
            fresh = (
                not self.ready
                or self.model != model
                or self.system_hash != system_hash
                or len(dialogue) <= self.dialogue_len
            )
            try:
                if fresh:
                    if not self.ready or self.model != model or self.dialogue_len:
                        await self.stop()
                        await self.start(model)
                    prompt = initial_prompt(system, dialogue)
                else:
                    prompt = dialogue[-1][1]

                async for text in self.send(prompt):
                    yield text
                self.system_hash = system_hash
                self.dialogue_len = len(dialogue)
            except (Exception, asyncio.CancelledError, GeneratorExit):
                # An interrupted turn leaves unread events in the worker's stdout.
                await self.stop()
                raise


def create_app(default_model=MODELS[0], warmup=True):
    worker = Worker()

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(worker.warmup(default_model)) if warmup else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await worker.stop()

    app = FastAPI(lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "model": worker.model or default_model,
            "worker_ready": worker.ready,
            "warmed_up": worker.ready and worker.warmed_up,
        }

    @app.get("/v1/models")
    async def models():
        return {
            "object": "list",
            "data": [
                {"id": model, "object": "model", "created": 0, "owned_by": "agy"}
                for model in MODELS
            ],
        }

    @app.post("/v1/chat/completions")
    async def completions(body: dict):
        model = body.get("model") or default_model
        systems, dialogue = [], []
        for message in body.get("messages", []):
            role = message["role"]
            text = content_text(message.get("content"))
            if role == "system":
                systems.append(text)
            elif role in ("user", "assistant"):
                dialogue.append((role, text))
        if not dialogue or dialogue[-1][0] != "user":
            raise HTTPException(400, "Expected a final user message")

        metadata = {
            "id": f"chatcmpl-{uuid.uuid4().hex}",
            "created": int(time.time()),
            "model": model,
        }
        turn = worker.chat(model, "\n\n".join(systems), dialogue)
        if not body.get("stream"):
            try:
                reply = "".join([text async for text in turn])
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(502, str(exc)) from exc
            return {
                **metadata,
                "object": "chat.completion",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": reply},
                    "finish_reason": "stop",
                }],
            }

        def chunk(delta, finish_reason=None):
            event = {
                **metadata,
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
            }
            return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        async def stream():
            yield chunk({"role": "assistant"})
            try:
                async with aclosing(turn):
                    async for text in turn:
                        yield chunk({"content": text})
            except (OSError, RuntimeError, ValueError) as exc:
                yield f'data: {json.dumps({"error": {"message": str(exc)}})}\n\n'
            else:
                yield chunk({}, "stop")
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--model", default=MODELS[0])
    parser.add_argument("--no-warmup", action="store_true")
    args = parser.parse_args()
    uvicorn.run(create_app(args.model, not args.no_warmup), host=args.host, port=args.port)
