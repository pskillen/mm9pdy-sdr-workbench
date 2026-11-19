from fastapi import APIRouter, WebSocket

router = APIRouter()


@router.websocket("/api/ws")
async def websocket(ws: WebSocket) -> None:
    await ws.app.state.wb.hub.serve(ws)
