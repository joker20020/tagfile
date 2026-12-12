"""Bounded control framing and opaque stream forwarding for the WAN relay."""

import asyncio
import json

from .identity import canonical


PROTOCOL = "tagfile-relay/1"
LIMIT = 16_384
HANDSHAKE_TIMEOUT = 8
RENDEZVOUS_TIMEOUT = 10
HEARTBEAT = 15
MAX_IDLE = 120
CHUNK = 64 * 1024


async def receive(reader, timeout=HANDSHAKE_TIMEOUT):
    line = await asyncio.wait_for(reader.readline(), timeout)
    if not line:
        raise EOFError
    if len(line) > LIMIT or not line.endswith(b"\n"):
        raise ValueError("中继控制消息无效")
    value = json.loads(line)
    if not isinstance(value, dict):
        raise ValueError("中继控制消息无效")
    return value


async def send(writer, value):
    frame = canonical(value) + b"\n"
    if len(frame) > LIMIT:
        raise ValueError("中继控制消息超出长度限制")
    writer.write(frame)
    await asyncio.wait_for(writer.drain(), HANDSHAKE_TIMEOUT)


async def close_writer(writer):
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), 2)
    except (OSError, TimeoutError, RuntimeError):
        pass


async def tunnel(left_reader, left_writer, right_reader, right_writer):
    async def forward(source, target):
        while data := await asyncio.wait_for(source.read(CHUNK), MAX_IDLE):
            target.write(data)
            await asyncio.wait_for(target.drain(), MAX_IDLE)

    tasks = [asyncio.create_task(forward(left_reader, right_writer)),
             asyncio.create_task(forward(right_reader, left_writer))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
