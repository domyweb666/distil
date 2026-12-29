"""支援對話的本機端點。只轉送 app/services/support_chat.py 那幾支，不是通用代理。"""
import logging
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute

from app.services import support_chat
from app.services.support_chat import SupportChatError

logger = logging.getLogger(__name__)

_LOCAL_ORIGIN_RE = re.compile(r"http://(localhost|127\.0\.0\.1)(:\d+)?")
_LOCAL_HOST_RE = re.compile(r"(localhost|127\.0\.0\.1)(:\d+)?")


async def _only_from_sunji(request: Request) -> None:
    """只收筍記自己畫面打來的請求。

    main.py 的 _block_cross_site_writes 只看寫入、也放行任何 Chrome 外掛。這幾支會用使用者的
    名義對外送訊息，GET 也有副作用（拉訊息＝已讀），所以另外擋三層：
    - 自訂標頭：別的網站的 <img>、表單帶不了；用 fetch 帶會觸發 preflight，CORS 不放行。
    - Origin：有帶就一定要是本機頁面，外掛也不行。
    - Host：擋 DNS rebinding（把自己的網域解析到 127.0.0.1，假裝同源）。
    """
    origin = request.headers.get("origin")
    if (
        request.headers.get("x-sunji-support") != "1"
        or not _LOCAL_HOST_RE.fullmatch(request.headers.get("host", ""))
        or (origin is not None and not _LOCAL_ORIGIN_RE.fullmatch(origin))
    ):
        raise HTTPException(status_code=403, detail="這個請求不是從筍記的畫面來的")


class _SupportRoute(APIRoute):
    """SupportChatError 一律回跟官網同樣形狀的 JSON：{ok, code, message}。"""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request: Request) -> Response:
            try:
                return await handler(request)
            except SupportChatError as exc:
                return JSONResponse(
                    status_code=exc.status,
                    content={"ok": False, "code": exc.code, "message": exc.message},
                )

        return wrapped


router = APIRouter(route_class=_SupportRoute, dependencies=[Depends(_only_from_sunji)])


@router.get("/state")
async def state():
    return {"ok": True, **support_chat.local_state()}


@router.post("/consent")
async def consent():
    support_chat.give_consent()
    return {"ok": True}


@router.get("/unread")
async def unread():
    return await support_chat.unread()


@router.get("/conversations")
async def conversations():
    return await support_chat.conversations()


@router.get("/messages")
async def messages(conversation_id: str = "", after: str = ""):
    return await support_chat.messages(conversation_id, after)


@router.post("/messages")
async def send(
    body: str = Form(""),
    client_id: str = Form(""),
    conversation_id: str = Form(""),
    attachment: UploadFile | None = File(None),
):
    image = None
    if attachment is not None:
        image = await attachment.read(support_chat.SOURCE_IMAGE_MAX_BYTES + 1)
        if len(image) > support_chat.SOURCE_IMAGE_MAX_BYTES:
            raise SupportChatError(413, "attachment_too_large", "這張圖太大了，裁小一點再附上。")
    return await support_chat.send(body, client_id, conversation_id, image)


@router.get("/attachment/{conversation_id}/{filename}")
async def attachment(conversation_id: str, filename: str):
    content, mime = await support_chat.attachment(conversation_id, filename)
    return Response(
        content,
        media_type=mime,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
