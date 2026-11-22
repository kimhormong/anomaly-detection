import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws/anomalies")
async def anomalies(websocket: WebSocket):
    c = websocket.app.state.container
    origin = websocket.headers.get("origin")
    if origin and origin not in c.settings.cors_origins:
        await websocket.close(code=1008)
        return
    queue = await c.hub.connect(websocket)

    async def send():
        while True:
            await asyncio.wait_for(websocket.send_json(await queue.get()), timeout=10)

    async def receive():
        while True:
            await websocket.receive_text()

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, RuntimeError, TimeoutError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        c.hub.disconnect(websocket)
