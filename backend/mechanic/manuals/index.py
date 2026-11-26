"""Поисковый индекс руководств: разобранные страницы → фрагменты → встроенный Qdrant.

Руководства лежат в `data/manuals/` вместе с `manifest.json`: у каждого документа
название, файл и двигатели, к которым он относится. Номер страницы — порядковый
номер страницы PDF, на него агент и ссылается.

Поиск в два шага. Сначала гибридный отбор (`candidates`): плотные эмбеддинги
(смысл) плюс BM25 (точные слова, числа, обозначения деталей), списки сливаются
RRF; несколько запросов уходят в базу одним пакетом. Перед отбором запрос
готовится (`mechanic.manuals.queries`): из него убирается название двигателя и
добавляются термины руководств к словам механика. Слова для BM25 приводятся к
начальной форме (`mechanic.manuals.language`). Затем оценка (`rank`):
модель-реранкер одним вызовом читает запрос вместе с каждым кандидатом и
оценивает, отвечает ли фрагмент на запрос. Слабые фрагменты отбрасываются,
оценка остаётся у фрагмента и уходит агенту меткой релевантности. Все модели
считаются локально (fastembed), внешних сервисов нет.

Индекс помнит, какой моделью эмбеддингов и какой версией чистки текста, нарезки и
BM25 собран: вектора разных версий несовместимы, после их смены индекс нужно
пересобрать. Плотные вектора неизменившихся фрагментов при пересборке берутся из
старого индекса: правка BM25 или чистки не требует получаса на эмбеддинги.

Qdrant работает во встроенном режиме: это папка на диске, которую держит один
процесс. Пересборку индекса запускают при остановленном сервисе.

Текст страниц, распознавание страниц-картинок и подписи рисунков — в
`mechanic.manuals.parsing`. У фрагмента сохраняются рисунки его страницы и
рисунки, на которые он ссылается. Страницы, где текста нет и после распознавания
(чертежи без подписей), в индекс не попадают и перечисляются в отчёте пересборки.

У фрагмента есть раздел — ближайший заголовок руководства, под которым он стоит
(`mechanic.manuals.headings`). Эмбеддинги, поиск по словам и реранкер видят раздел
вместе с текстом: продолжение таблицы неисправностей без названия неисправности
иначе не связывается с вопросом. Агенту раздел уходит отдельным полем.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pypdfium2 as pdfium
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, TypeAdapter
from qdrant_client import QdrantClient, models

from mechanic.domain import FigureRef, ManualContents, ManualFragment
from mechanic.manuals import language
from mechanic.manuals.headings import HEADINGS_VERSION, DocumentSections, document_sections, line_key, read_styles
from mechanic.manuals.highlight import draw_highlights, line_boxes, to_jpeg
from mechanic.manuals.parsing import (
    CLEANUP_VERSION, ManualParser, ParsedDocument, ParsedPage, referenced_figures,
)
from mechanic.manuals.queries import Speller, for_ranking, prepare, thesaurus_words
from mechanic.manuals.search import QUESTION_RETRIEVAL_WEIGHT, fused_order, keep_relevant

COLLECTION = "manuals"
DENSE = "dense"
SPARSE = "bm25"

# Фрагмент — кусок страницы такого размера с перекрытием, чтобы норматив не
# отрывался от фразы, к которой относится.
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 200
# Меняется при изменении нарезки на фрагменты.
CHUNKING_VERSION = 1
# Версия всего, от чего зависят вектора, кроме модели эмбеддингов: при несовпадении индекс пересобирается.
INDEX_VERSION = (
    f"cleanup={CLEANUP_VERSION} chunks={CHUNKING_VERSION} bm25={language.BM25_VERSION} headings={HEADINGS_VERSION}"
)
# В запросе нет ни буквы, ни цифры: искать нечего.
_HAS_WORD = re.compile(r"\w")
# Сколько рисунков прикладывается к одному фрагменту.
FRAGMENT_FIGURES_LIMIT = 5
# Изображение страницы для модели: A4 при 110 dpi — около 910×1290 точек, текст и подписи читаются.
PAGE_IMAGE_DPI = 110
PAGE_IMAGE_QUALITY = 80
# Сколько кандидатов берёт каждый из двух поисков (по смыслу и по словам), сколько после их
# слияния идёт на оценку реранкеру при поиске по одному запросу и сколько фрагментов отдаём агенту.
PREFETCH_LIMIT = 30
RERANK_CANDIDATES = 20
# Реранкер читает кандидатов по одному. В пачке все тексты дополняются до самого длинного, и на
# процессоре это только замедляет (jina: 30 кандидатов по одному — 2,4 с, пачками по 4 — 3,4 с, по 32 — 8,6 с).
# bge-reranker-v2-m3-int8 на этой машине — около 0,2 с на кандидата.
RERANK_BATCH = 1
# Пачка при расчёте эмбеддингов документов: большая модель с большой пачкой не помещается в память.
EMBED_BATCH = 8
RESULT_LIMIT = 6
# Модели семейства e5 обучены с пометками: запрос и текст документа начинаются с разных слов.
E5_QUERY_PREFIX = "query: "
E5_PASSAGE_PREFIX = "passage: "
INDEX_INFO_FILE = "index-info.json"


class IndexOutdatedError(RuntimeError):
    """Индекс пуст или собран другой моделью эмбеддингов: его нужно пересобрать."""


class ManualDocument(BaseModel):
    """Руководство из manifest.json."""

    id: str
    title: str
    file: str
    engines: list[str]


def load_manifest(manuals_dir: Path) -> list[ManualDocument]:
    manifest = manuals_dir / "manifest.json"
    if not manifest.exists():
        return []
    return TypeAdapter(list[ManualDocument]).validate_python(json.loads(manifest.read_text(encoding="utf-8")))


@dataclass
class DocumentReport:
    """Итог индексации одного документа."""

    title: str
    pages: int
    chunks: int
    # Страницы, текст которых получен распознаванием изображения.
    ocr_pages: list[int]
    # Страницы без текста даже после распознавания: в индекс не попали.
    image_pages: list[int]
    figures: int
    # Был ли доступен Tesseract при разборе.
    ocr_available: bool
    # Сколько заголовков найдено и как: по оформлению шрифта или по нумерации разделов.
    headings: int
    headings_styled: bool


def fragment_figures(parsed: ParsedDocument, page: ParsedPage, text: str) -> list[FigureRef]:
    """Рисунки фрагмента: со своей страницы и упомянутые в его тексте («см. рис. 12»)."""
    known = parsed.figures()
    figures = {figure.number: figure for figure in page.figures}
    for number in referenced_figures(text):
        if number in known:
            figures.setdefault(number, known[number])
    return list(figures.values())[:FRAGMENT_FIGURES_LIMIT]


def chunk_ranges(lines: list[str]) -> list[tuple[int, int]]:
    """Разрезать строки страницы на фрагменты с перекрытием: границы [начало, конец) по номерам строк."""
    if len("\n".join(lines)) <= CHUNK_CHARS:
        return [(0, len(lines))]
    ranges: list[tuple[int, int]] = []
    start = 0
    size = 0
    for number, line in enumerate(lines):
        if size + len(line) > CHUNK_CHARS and number > start:
            ranges.append((start, number))
            # Перекрытие: хвост предыдущего фрагмента переносится в следующий.
            tail = number
            tail_size = 0
            while tail > start and tail_size + len(lines[tail - 1]) <= CHUNK_OVERLAP:
                tail -= 1
                tail_size += len(lines[tail])
            start = tail
            size = tail_size
        size += len(line)
    if start < len(lines):
        ranges.append((start, len(lines)))
    return ranges


def contextual(section: str, text: str) -> str:
    """Фрагмент вместе с разделом: так его видят эмбеддинги, поиск по словам и реранкер."""
    return f"{section}\n{text}" if section else text


def read_sections(parser: ManualParser, manuals_dir: Path, document: ManualDocument) -> DocumentSections:
    """Заголовки руководства по разобранному тексту и оформлению PDF. Около секунды на документ."""
    parsed = parser.parse(document.id, document.file)
    return document_sections(parsed.pages, read_styles(manuals_dir / document.file))


class ManualIndex:
    """Гибридный поиск по руководствам на встроенном Qdrant."""

    def __init__(
        self, manuals_dir: Path, qdrant_path: Path, models_dir: Path, embedding_model: str, reranker_model: str,
    ) -> None:
        self._manuals_dir = manuals_dir
        self._documents = {document.title: document for document in load_manifest(manuals_dir)}
        self._parser = ManualParser(manuals_dir)
        self._embedding_model = embedding_model
        self._e5 = "e5" in embedding_model.lower()
        # Модели скачиваются один раз в models_dir и берутся оттуда при следующих запусках.
        cache = str(models_dir)
        self._dense = TextEmbedding(embedding_model, cache_dir=cache)
        # Пустое имя — пересортировка выключена, агенту уходит результат слияния.
        self._reranker = TextCrossEncoder(reranker_model, cache_dir=cache) if reranker_model else None
        qdrant_path.mkdir(parents=True, exist_ok=True)
        self._info_file = qdrant_path / INDEX_INFO_FILE
        self._qdrant = QdrantClient(path=str(qdrant_path))
        # Открытые PDF для отрисовки страниц: файл открывается один раз и остаётся открытым.
        self._pdfs: dict[str, pdfium.PdfDocument] = {}
        # Исправление опечаток по словам руководств: строится при первом запросе.
        self._speller: Speller | None = None
        # Заголовки документов: считаются при первом обращении к документу.
        self._sections: dict[str, DocumentSections] = {}

    def _dense_passages(self, texts: list[str]) -> list[list[float]]:
        prefix = E5_PASSAGE_PREFIX if self._e5 else ""
        return [
            vector.tolist()
            for vector in self._dense.embed([prefix + text for text in texts], batch_size=EMBED_BATCH)
        ]

    def _dense_query(self, query: str) -> list[float]:
        prefix = E5_QUERY_PREFIX if self._e5 else ""
        return next(iter(self._dense.embed([prefix + query]))).tolist()

    def _built_with(self) -> dict[str, str]:
        if not self._info_file.exists():
            return {}
        return dict(json.loads(self._info_file.read_text(encoding="utf-8")))

    def check_model(self) -> None:
        """Убедиться, что индекс собран, текущей моделью эмбеддингов и текущей версией чистки, нарезки и BM25.

        Пустой индекс — ошибка, а не «ничего не нашлось»: иначе агент на каждый вопрос
        отвечал бы механику, что в руководстве этого нет.
        """
        rebuild = "Пересобери индекс: python -m mechanic.cli.index (бэкенд на это время остановить)"
        if self.is_empty():
            raise IndexOutdatedError(f"Индекс руководств пуст. {rebuild}")
        built = self._built_with()
        if built.get("embedding_model") != self._embedding_model:
            raise IndexOutdatedError(
                f"Индекс собран моделью {built.get('embedding_model')}, а в настройках {self._embedding_model}. {rebuild}"
            )
        if built.get("index_version") != INDEX_VERSION:
            raise IndexOutdatedError(
                f"Индекс собран версией {built.get('index_version')}, а код ждёт {INDEX_VERSION}: изменились "
                f"чистка текста, нарезка или поиск по словам. {rebuild}"
            )

    def documents(self) -> list[ManualDocument]:
        return list(self._documents.values())

    def _sections_of(self, document: ManualDocument) -> DocumentSections:
        found = self._sections.get(document.id)
        if found is None:
            found = self._sections[document.id] = read_sections(self._parser, self._manuals_dir, document)
        return found

    def contents(self, engine: str) -> list[ManualContents]:
        """Оглавления руководств на двигатель. Разбор оформления PDF — около секунды на документ при
        первом обращении; pdfium не потокобезопасен, поэтому вызывать там же, где отрисовываются страницы."""
        return [
            ManualContents(document=document.title, entries=self._sections_of(document).entries)
            for document in self._documents.values()
            if engine in document.engines
        ]

    def document_file(self, document_id: str) -> Path | None:
        """Путь к PDF документа по его идентификатору."""
        for document in self._documents.values():
            if document.id == document_id:
                return self._manuals_dir / document.file
        return None

    def is_empty(self) -> bool:
        if not self._qdrant.collection_exists(COLLECTION):
            return True
        return self._qdrant.count(COLLECTION).count == 0

    def rebuild(self) -> list[DocumentReport]:
        """Собрать индекс заново по всем документам manifest.json."""
        known_vectors = self._reusable_dense_vectors()
        if self._qdrant.collection_exists(COLLECTION):
            self._qdrant.delete_collection(COLLECTION)
        dense_size = len(self._dense_query("размер вектора"))
        self._qdrant.create_collection(
            COLLECTION,
            vectors_config={DENSE: models.VectorParams(size=dense_size, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        payloads: list[dict[str, object]] = []
        reports: list[DocumentReport] = []
        for document in self._documents.values():
            document_payloads, report = self._document_chunks(document)
            payloads += document_payloads
            reports.append(report)
        texts = [contextual(str(payload["section"]), str(payload["text"])) for payload in payloads]
        # Средняя длина нужна BM25 до кодирования: длина каждого фрагмента сравнивается с ней.
        average_words = language.average_words(texts)
        new_texts = [text for text in dict.fromkeys(texts) if text not in known_vectors]
        known_vectors.update(zip(new_texts, self._dense_passages(new_texts)))
        points = [
            models.PointStruct(
                id=str(uuid4()),
                vector={DENSE: known_vectors[text], SPARSE: language.passage_vector(text, average_words)},
                payload=payload,
            )
            for payload, text in zip(payloads, texts)
        ]
        for start in range(0, len(points), 256):
            self._qdrant.upsert(COLLECTION, points[start:start + 256])
        self._info_file.write_text(
            json.dumps({"embedding_model": self._embedding_model, "index_version": INDEX_VERSION}), encoding="utf-8",
        )
        self._speller = None
        return reports

    def _scroll(self, with_vectors: bool) -> list[models.Record]:
        records: list[models.Record] = []
        offset = None
        while True:
            points, offset = self._qdrant.scroll(
                COLLECTION, limit=512, offset=offset, with_payload=["text", "section"],
                with_vectors=[DENSE] if with_vectors else False,
            )
            records += points
            if offset is None:
                return records

    def _reusable_dense_vectors(self) -> dict[str, list[float]]:
        """Плотные вектора фрагментов старого индекса, если он собран той же моделью: раздел и текст → вектор."""
        if self.is_empty() or self._built_with().get("embedding_model") != self._embedding_model:
            return {}
        vectors: dict[str, list[float]] = {}
        for point in self._scroll(with_vectors=True):
            vector = point.vector.get(DENSE) if isinstance(point.vector, dict) else None
            if point.payload is not None and isinstance(vector, list):
                # В индексе до разделов поля section нет: вектор считался по одному тексту.
                key = contextual(str(point.payload.get("section") or ""), str(point.payload["text"]))
                vectors[key] = [float(value) for value in vector]
        return vectors

    def _get_speller(self) -> Speller:
        if self._speller is None:
            texts = [str(point.payload["text"]) for point in self._scroll(with_vectors=False) if point.payload]
            self._speller = Speller(texts, thesaurus_words())
        return self._speller

    def _document_chunks(self, document: ManualDocument) -> tuple[list[dict[str, object]], DocumentReport]:
        parsed = self._parser.parse(document.id, document.file)
        sections = self._sections_of(document)
        payloads: list[dict[str, object]] = []
        image_pages: list[int] = []
        for page_index, page in enumerate(parsed.pages):
            if not page.searchable:
                image_pages.append(page.page)
                continue
            lines = page.text.split("\n")
            for start, end in chunk_ranges(lines):
                chunk = "\n".join(lines[start:end])
                payloads.append({
                    "document_id": document.id,
                    "document": document.title,
                    "engines": document.engines,
                    "page": page.page,
                    "section": sections.chunk_section(page_index, start, end),
                    "text": chunk,
                    "ocr": page.ocr,
                    "figures": [figure.model_dump() for figure in fragment_figures(parsed, page, chunk)],
                })
        report = DocumentReport(
            title=document.title,
            pages=len(parsed.pages),
            chunks=len(payloads),
            ocr_pages=[page.page for page in parsed.pages if page.ocr],
            image_pages=image_pages,
            figures=len(parsed.figures()),
            ocr_available=parsed.ocr_available,
            headings=sections.headings,
            headings_styled=sections.styled,
        )
        return payloads, report

    def candidates(self, engine: str, queries: list[str], limit: int) -> list[list[ManualFragment]]:
        """Гибридный отбор по каждому запросу. Запросы уходят в базу одним пакетом.

        Запрос без единой буквы и цифры ничего не находит: иначе плотный поиск вернул бы
        случайные фрагменты, ближе всего к пустоте — мусор распознавания.
        """
        found: list[list[ManualFragment]] = [[] for _query in queries]
        searchable = [number for number, query in enumerate(queries) if _HAS_WORD.search(query)]
        if not searchable or self.is_empty():
            return found
        speller = self._get_speller()
        prepared = [prepare(queries[number], engine, speller) for number in searchable]
        # Только руководства на двигатель машины: норматив от чужого мотора недопустим.
        engine_filter = models.Filter(
            must=[models.FieldCondition(key="engines", match=models.MatchValue(value=engine))],
        )
        prefix = E5_QUERY_PREFIX if self._e5 else ""
        dense_vectors = [vector.tolist() for vector in self._dense.embed([prefix + query for query in prepared])]
        requests: list[models.QueryRequest] = []
        for query, dense in zip(prepared, dense_vectors):
            prefetch = [models.Prefetch(query=dense, using=DENSE, filter=engine_filter, limit=PREFETCH_LIMIT)]
            sparse = language.query_vector(query)
            # Запрос из одних служебных слов («как и где») ищется только по смыслу.
            if sparse.indices:
                prefetch.append(models.Prefetch(query=sparse, using=SPARSE, filter=engine_filter, limit=PREFETCH_LIMIT))
            requests.append(models.QueryRequest(
                prefetch=prefetch, query=models.FusionQuery(fusion=models.Fusion.RRF), limit=limit, with_payload=True,
            ))
        responses = self._qdrant.query_batch_points(COLLECTION, requests=requests)
        for number, response in zip(searchable, responses):
            found[number] = [
                ManualFragment(
                    document=str(point.payload["document"]),
                    page=int(point.payload["page"]),
                    section=str(point.payload.get("section") or ""),
                    text=str(point.payload["text"]),
                    figures=[FigureRef.model_validate(figure) for figure in point.payload.get("figures") or []],
                    ocr=bool(point.payload.get("ocr")),
                )
                for point in response.points
                if point.payload is not None
            ]
        return found

    def rank(
        self, query: str, fragments: list[ManualFragment], limit: int, retrieval_weight: float, drop_weak: bool,
    ) -> list[ManualFragment]:
        """Оценить фрагменты реранкером одним вызовом и оставить лучшие; без реранкера — первые по отбору.
        drop_weak — отбросить фрагменты с низкой оценкой (первые KEEP_AT_LEAST остаются всегда).

        Реранкеру уходит вопрос как есть (название двигателя в нём отличает модель от её
        модификаций) с исправлениями опечаток и терминами руководств: «почему греется мотор»
        он связывает с таблицей неисправностей, только если в запросе есть «причины неисправности».
        """
        if self._reranker is None or not fragments:
            return fragments[:limit]
        texts = [contextual(fragment.section, fragment.text) for fragment in fragments]
        scores = list(self._reranker.rerank(for_ranking(query, self._get_speller()), texts, batch_size=RERANK_BATCH))
        ranked = [
            fragments[index].model_copy(update={"relevance": round(1 / (1 + math.exp(-scores[index])), 3)})
            for index in fused_order(scores, retrieval_weight)
        ]
        return keep_relevant(ranked, limit) if drop_weak else ranked[:limit]

    def search(self, engine: str, query: str) -> list[ManualFragment]:
        """Поиск по одному запросу целиком: отбор и оценка, как у тула агента."""
        return self.rank(
            query, self.candidates(engine, [query], RERANK_CANDIDATES)[0], RESULT_LIMIT, QUESTION_RETRIEVAL_WEIGHT,
            drop_weak=True,
        )

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None:
        """Страница целиком из разобранного руководства. None — документ не относится к этому двигателю."""
        found = self._documents.get(document)
        if found is None or engine not in found.engines:
            return None
        parsed = self._parser.parse(found.id, found.file)
        parsed_page = parsed.page(page)
        if parsed_page is None:
            return None
        text = parsed_page.text
        if not parsed_page.searchable:
            text = "На этой странице нет текста: чертёж или изображение без подписей."
        return ManualFragment(
            document=document, page=page, text=text, figures=fragment_figures(parsed, parsed_page, parsed_page.text),
            ocr=parsed_page.ocr,
        )

    def _pdf_page(self, document: ManualDocument, page: int) -> pdfium.PdfPage | None:
        """Страница открытого PDF. Файл открывается один раз и остаётся открытым."""
        pdf = self._pdfs.get(document.id)
        if pdf is None:
            file = self._manuals_dir / document.file
            if not file.exists():
                return None
            pdf = self._pdfs[document.id] = pdfium.PdfDocument(file)
        return pdf[page - 1] if 1 <= page <= len(pdf) else None

    def page_image(self, engine: str, document: str, page: int) -> bytes | None:
        """Страница как изображение JPEG. None — документ не относится к этому двигателю или страницы нет."""
        found = self._documents.get(document)
        if found is None or engine not in found.engines:
            return None
        pdf_page = self._pdf_page(found, page)
        if pdf_page is None:
            return None
        return to_jpeg(pdf_page.render(scale=PAGE_IMAGE_DPI / 72).to_pil().convert("RGB"), PAGE_IMAGE_QUALITY)

    def highlighted_page(self, document_id: str, page: int, lines: list[int]) -> bytes | None:
        """Страница как изображение JPEG с выделенными строками очищенного текста (номера с нуля).

        Для интерфейса: сноска показывает место, на которое ссылается агент. У страницы,
        распознанной с изображения, выделения нет. None — документа или страницы нет.
        pdfium не потокобезопасен: вызывать там же, где отрисовываются остальные страницы.
        """
        found = next((document for document in self._documents.values() if document.id == document_id), None)
        if found is None:
            return None
        pdf_page = self._pdf_page(found, page)
        if pdf_page is None:
            return None
        scale = PAGE_IMAGE_DPI / 72
        image = pdf_page.render(scale=scale).to_pil().convert("RGB")
        parsed_page = self._parser.parse(found.id, found.file).page(page)
        if lines and parsed_page is not None and not parsed_page.ocr:
            text_lines = parsed_page.text.split("\n")
            boxes = line_boxes(pdf_page, scale)
            keys = [line_key(text_lines[number]) for number in lines if 0 <= number < len(text_lines)]
            image = draw_highlights(image, [boxes[key] for key in keys if key in boxes])
        return to_jpeg(image, PAGE_IMAGE_QUALITY)

    def close(self) -> None:
        for pdf in self._pdfs.values():
            pdf.close()
        self._pdfs.clear()
        self._qdrant.close()
