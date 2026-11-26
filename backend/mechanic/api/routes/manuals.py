"""Руководства: список документов, PDF и изображение страницы с выделенным местом для сносок."""

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response

from mechanic.api.schemas import ManualInfo
from mechanic.api.services import index

router = APIRouter()


@router.get("/manuals", summary="Руководства, доступные для просмотра")
def list_manuals() -> list[ManualInfo]:
    if index is None:
        return []
    return [
        ManualInfo(id=document.id, title=document.title, engines=document.engines)
        for document in index.documents()
    ]


@router.get("/manuals/{document_id}/file", summary="PDF руководства: интерфейс открывает его на нужной странице")
def get_manual_file(document_id: str) -> FileResponse:
    file = index.document_file(document_id) if index is not None else None
    if file is None or not file.exists():
        raise HTTPException(status_code=404, detail=f"Руководство {document_id} не найдено")
    return FileResponse(file, media_type="application/pdf")


@router.get(
    "/manuals/{document_id}/pages/{page}/image",
    summary="Страница руководства изображением, с выделенными строками: сноска показывает место, на которое ссылается агент",
)
async def get_highlighted_page(
    document_id: str,
    page: int,
    lines: str = Query("", description="Номера строк текста страницы с нуля через запятую. Пусто — без выделения"),
) -> Response:
    # async: страница отрисовывается в потоке цикла событий, как и остальные страницы (pdfium не потокобезопасен).
    numbers = [int(number) for number in lines.split(",") if number.strip().isdigit()]
    image = index.highlighted_page(document_id, page, numbers) if index is not None else None
    if image is None:
        raise HTTPException(status_code=404, detail=f"Страница {page} руководства {document_id} не найдена")
    return Response(content=image, media_type="image/jpeg")
