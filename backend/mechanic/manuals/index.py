"""Поисковый индекс руководств: разобранные страницы → записи индекса → встроенный Qdrant.

Руководства лежат в `data/manuals/` вместе с `manifest.json`: у каждого документа
название, файл и двигатели, к которым он относится. Номер страницы — порядковый
номер страницы PDF, на него агент и ссылается.

Записи индекса — фрагменты страниц, строки нормативов и рисунки (`mechanic.manuals.records`):
над текстом каждой стоят раздел и подпись таблицы. Текст страниц, распознавание
страниц-картинок, повёрнутые таблицы и колонтитулы — в `mechanic.manuals.parsing`, разделы —
в `mechanic.manuals.headings`.

Отбор (`pool`): по каждой формулировке гибридный поиск — плотные эмбеддинги (смысл) плюс BM25
(точные слова, числа, обозначения деталей), списки сливаются RRF; формулировки уходят в базу
одним пакетом. Перед отбором формулировка готовится (`mechanic.manuals.queries`): из неё
убирается название двигателя и добавляются термины руководств к словам механика. Найденные
записи сводятся к кандидатам: строка норматива — к своему фрагменту, рисунок — к своей
записи. Выдачи формулировок сливаются RRF: кандидат, которого нашли несколько формулировок,
поднимается выше. Сортировка реранкером (`rerank`) — когда кандидатов больше, чем читает
судья. Все модели поиска считаются локально (fastembed), внешних сервисов нет.

Индекс помнит, какой моделью эмбеддингов и какой версией чистки текста, записей,
заголовков и BM25 собран: вектора разных версий несовместимы, после их смены индекс нужно
пересобрать. Плотные вектора записей, текст которых не изменился, при пересборке берутся из
старого индекса: правка BM25 не требует четверти часа на эмбеддинги.

Qdrant работает во встроенном режиме: это папка на диске, которую держит один
процесс. Пересборку индекса запускают при остановленном сервисе.
"""

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pypdfium2 as pdfium
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from qdrant_client import QdrantClient, models

from mechanic.domain import FigureRef, ManualContents, ManualFragment
from mechanic.manuals import language
from mechanic.manuals.figures import load_descriptions
from mechanic.manuals.headings import HEADINGS_VERSION, DocumentSections, document_sections, line_key, read_styles
from mechanic.manuals.highlight import draw_highlights, line_boxes, to_jpeg
from mechanic.manuals.parsing import CLEANUP_VERSION, ManualDocument, ManualParser, load_manifest
from mechanic.manuals.queries import Speller, for_ranking, prepare, thesaurus_words
from mechanic.manuals.records import CHUNKING_VERSION, IndexRecord, RecordKind, contextual, document_records, fragment_figures
from mechanic.manuals.search import RETRIEVAL_WEIGHT, Candidate, CandidateKind, fused_order

COLLECTION = "manuals"
DENSE = "dense"
SPARSE = "bm25"

# Версия всего, от чего зависят вектора, кроме модели эмбеддингов: при несовпадении индекс пересобирается.
INDEX_VERSION = (
    f"cleanup={CLEANUP_VERSION} chunks={CHUNKING_VERSION} bm25={language.BM25_VERSION} headings={HEADINGS_VERSION}"
)
# В запросе нет ни буквы, ни цифры: искать нечего.
_HAS_WORD = re.compile(r"\w")
# Изображение страницы для модели: A4 при 110 dpi — около 910×1290 точек, текст и подписи читаются.
PAGE_IMAGE_DPI = 110
PAGE_IMAGE_QUALITY = 80
# Сколько записей берёт каждый из двух поисков (по смыслу и по словам) на одну формулировку и сколько
# записей остаётся после их слияния: строк нормативов одного фрагмента бывает много, поэтому записей
# берётся больше, чем нужно кандидатов.
PREFETCH_LIMIT = 60
QUERY_HITS = 60
# Константа RRF при слиянии выдач разных формулировок.
QUERIES_FUSION_K = 60
# Реранкер читает кандидатов по одному. В пачке все тексты дополняются до самого длинного, и на
# процессоре это только замедляет (jina: 30 кандидатов по одному — 2,4 с, пачками по 4 — 3,4 с, по 32 — 8,6 с).
# bge-reranker-v2-m3-int8 на этой машине — около 0,2 с на кандидата.
RERANK_BATCH = 1
# Пачка при расчёте эмбеддингов: большая модель с большой пачкой не помещается в память.
EMBED_BATCH = 8
UPSERT_BATCH = 256
# Модели семейства e5 обучены с пометками: запрос и текст документа начинаются с разных слов.
E5_QUERY_PREFIX = "query: "
E5_PASSAGE_PREFIX = "passage: "
INDEX_INFO_FILE = "index-info.json"
# Все виды записей: так ищет агент. Замер поиска сравнивает и выдачу без строк нормативов или рисунков.
ALL_KINDS = frozenset(RecordKind)


class IndexOutdatedError(RuntimeError):
    """Индекс пуст или собран другой моделью эмбеддингов: его нужно пересобрать."""


@dataclass
class DocumentReport:
    """Итог индексации одного документа."""

    title: str
    pages: int
    chunks: int
    rows: int
    figures: int
    # Сколько рисунков получили описание изображения.
    described_figures: int
    # Страницы, текст которых получен распознаванием изображения.
    ocr_pages: list[int]
    # Страницы без текста даже после распознавания: фрагментов нет.
    image_pages: list[int]
    # Был ли доступен Tesseract при разборе.
    ocr_available: bool
    headings: int
    headings_found_by: str


def read_sections(parser: ManualParser, manuals_dir: Path, document: ManualDocument) -> DocumentSections:
    """Заголовки руководства по разобранному тексту и оформлению PDF. Около секунды на документ."""
    return document_sections(parser.parse(document).pages, read_styles(manuals_dir / document.file))


def _payload(document: ManualDocument, record: IndexRecord) -> dict[str, object]:
    return {
        "document_id": document.id,
        "document": document.title,
        "engines": document.engines,
        "kind": record.kind.value,
        "parent": record.parent(document.id),
        "page": record.page,
        "start": record.start,
        "end": record.end,
        "section": record.section,
        "table": record.table,
        "text": record.text,
        "indexed": record.indexed,
        "row": record.row,
        "ocr": record.ocr,
        "figures": [figure.model_dump() for figure in record.figures],
    }


def _candidate(payload: models.Payload) -> Candidate:
    """Кандидат из записи индекса: строка норматива — это её фрагмент."""
    kind = CandidateKind.FIGURE if payload["kind"] == RecordKind.FIGURE else CandidateKind.TEXT
    return Candidate(
        document_id=payload["document_id"],
        kind=kind,
        fragment=ManualFragment(
            document=payload["document"], page=payload["page"], section=payload["section"], text=payload["text"],
            figures=[FigureRef.model_validate(figure) for figure in payload["figures"]], ocr=payload["ocr"],
        ),
        table=payload["table"],
        start=payload["start"],
        end=payload["end"],
        rows=[],
        score=0.0,
    )


class ManualIndex:
    """Гибридный поиск по руководствам на встроенном Qdrant."""

    def __init__(
        self, manuals_dir: Path, qdrant_path: Path, models_dir: Path, embedding_model: str, reranker_model: str,
    ) -> None:
        self._manuals_dir = manuals_dir
        manifest = load_manifest(manuals_dir)
        self._documents = {document.title: document for document in manifest}
        self._by_id = {document.id: document for document in manifest}
        self._parser = ManualParser(manuals_dir)
        self._embedding_model = embedding_model
        self._e5 = "e5" in embedding_model.lower()
        # Модели скачиваются один раз в models_dir и берутся оттуда при следующих запусках.
        cache = str(models_dir)
        self._dense = TextEmbedding(embedding_model, cache_dir=cache)
        # Пустое имя — без реранкера: лишние кандидаты отсекаются по порядку отбора.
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

    def _built_with(self) -> dict[str, str]:
        if not self._info_file.exists():
            return {}
        return dict(json.loads(self._info_file.read_text(encoding="utf-8")))

    def check_model(self) -> None:
        """Убедиться, что индекс собран, текущей моделью эмбеддингов и текущей версией чистки, записей и BM25.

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
                f"чистка текста, записи индекса, заголовки или поиск по словам. {rebuild}"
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
        document = self._by_id.get(document_id)
        return self._manuals_dir / document.file if document is not None else None

    def is_empty(self) -> bool:
        if not self._qdrant.collection_exists(COLLECTION):
            return True
        return self._qdrant.count(COLLECTION).count == 0

    def rebuild(self) -> list[DocumentReport]:
        """Собрать индекс заново по всем документам manifest.json."""
        known_vectors = self._reusable_dense_vectors()
        if self._qdrant.collection_exists(COLLECTION):
            self._qdrant.delete_collection(COLLECTION)
        dense_size = len(self._dense_passages(["размер вектора"])[0])
        self._qdrant.create_collection(
            COLLECTION,
            vectors_config={DENSE: models.VectorParams(size=dense_size, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        descriptions = load_descriptions(self._manuals_dir)
        payloads: list[dict[str, object]] = []
        reports: list[DocumentReport] = []
        for document in self._documents.values():
            records, report = self._document_records(document, descriptions.get(document.id, {}))
            payloads += [_payload(document, record) for record in records]
            reports.append(report)
        texts = [str(payload["indexed"]) for payload in payloads]
        # Средняя длина нужна BM25 до кодирования: длина каждой записи сравнивается со средней по записям
        # того же вида. Строка норматива короче фрагмента в десятки раз, общая средняя исказила бы обе.
        average_words = {
            kind: language.average_words([text for text, payload in zip(texts, payloads) if payload["kind"] == kind])
            for kind in {str(payload["kind"]) for payload in payloads}
        }
        # Пачка эмбеддингов дополняется до самой длинной записи: короткие строки нормативов вперемешку с
        # фрагментами считались бы как фрагменты. Поэтому записи идут по длине.
        new_texts = sorted((text for text in dict.fromkeys(texts) if text not in known_vectors), key=len)
        known_vectors.update(zip(new_texts, self._dense_passages(new_texts)))
        points = [
            models.PointStruct(
                id=str(uuid4()),
                vector={
                    DENSE: known_vectors[text],
                    SPARSE: language.passage_vector(text, average_words[str(payload["kind"])]),
                },
                payload=payload,
            )
            for payload, text in zip(payloads, texts)
        ]
        for start in range(0, len(points), UPSERT_BATCH):
            self._qdrant.upsert(COLLECTION, points[start:start + UPSERT_BATCH])
        self._info_file.write_text(
            json.dumps({"embedding_model": self._embedding_model, "index_version": INDEX_VERSION}), encoding="utf-8",
        )
        self._speller = None
        return reports

    def _scroll(self, fields: list[str], with_vectors: bool, kind: RecordKind | None) -> list[models.Record]:
        records: list[models.Record] = []
        offset = None
        scroll_filter = None
        if kind is not None:
            scroll_filter = models.Filter(must=[models.FieldCondition(key="kind", match=models.MatchValue(value=kind))])
        while True:
            points, offset = self._qdrant.scroll(
                COLLECTION, scroll_filter=scroll_filter, limit=512, offset=offset, with_payload=fields,
                with_vectors=[DENSE] if with_vectors else False,
            )
            records += points
            if offset is None:
                return records

    def _reusable_dense_vectors(self) -> dict[str, list[float]]:
        """Плотные вектора записей старого индекса, если он собран той же моделью и с теми же записями: текст → вектор."""
        built = self._built_with()
        if self.is_empty() or built.get("embedding_model") != self._embedding_model:
            return {}
        vectors: dict[str, list[float]] = {}
        for point in self._scroll(["indexed"], with_vectors=True, kind=None):
            vector = point.vector.get(DENSE) if isinstance(point.vector, dict) else None
            # Индекс до записей с привязками текста для поиска не хранит: его вектора не подходят.
            if point.payload is not None and "indexed" in point.payload and isinstance(vector, list):
                vectors[str(point.payload["indexed"])] = [float(value) for value in vector]
        return vectors

    def _get_speller(self) -> Speller:
        if self._speller is None:
            texts = [
                str(point.payload["text"])
                for point in self._scroll(["text"], with_vectors=False, kind=RecordKind.TEXT) if point.payload
            ]
            self._speller = Speller(texts, thesaurus_words())
        return self._speller

    def _document_records(
        self, document: ManualDocument, descriptions: dict[tuple[int, str], str],
    ) -> tuple[list[IndexRecord], DocumentReport]:
        parsed = self._parser.parse(document)
        sections = self._sections_of(document)
        records = document_records(parsed, sections, descriptions)
        figures = parsed.figures()
        report = DocumentReport(
            title=document.title,
            pages=len(parsed.pages),
            chunks=sum(record.kind == RecordKind.TEXT for record in records),
            rows=sum(record.kind == RecordKind.ROW for record in records),
            figures=len(figures),
            described_figures=sum((figure.page, figure.number) in descriptions for figure in figures),
            ocr_pages=[page.page for page in parsed.pages if page.ocr],
            image_pages=[page.page for page in parsed.pages if not page.searchable],
            ocr_available=parsed.ocr_available,
            headings=sections.headings,
            headings_found_by=sections.found_by.value,
        )
        return records, report

    def pool(self, engine: str, queries: list[str], per_query: int, kinds: frozenset[RecordKind]) -> list[Candidate]:
        """Кандидаты по всем формулировкам, лучшие первыми.

        По каждой формулировке гибридный поиск по записям видов kinds в руководствах на двигатель;
        записи сводятся к кандидатам (строка норматива — к своему фрагменту), от каждой формулировки
        берутся per_query первых кандидатов. Кандидат получает 1 / (QUERIES_FUSION_K + место) от
        каждой формулировки, которая его нашла. Строки нормативов, совпавшие с формулировками,
        остаются у кандидата.

        Формулировка без единой буквы и цифры ничего не находит: иначе плотный поиск вернул бы
        случайные фрагменты, ближе всего к пустоте — мусор распознавания.
        """
        searchable = [query for query in queries if _HAS_WORD.search(query)]
        if not searchable or self.is_empty():
            return []
        speller = self._get_speller()
        prepared = [prepare(query, engine, speller) for query in searchable]
        # Только руководства на двигатель машины: норматив от чужого мотора недопустим.
        query_filter = models.Filter(must=[
            models.FieldCondition(key="engines", match=models.MatchValue(value=engine)),
            models.FieldCondition(key="kind", match=models.MatchAny(any=sorted(kinds))),
        ])
        prefix = E5_QUERY_PREFIX if self._e5 else ""
        dense_vectors = [vector.tolist() for vector in self._dense.embed([prefix + query for query in prepared])]
        requests: list[models.QueryRequest] = []
        for query, dense in zip(prepared, dense_vectors):
            prefetch = [models.Prefetch(query=dense, using=DENSE, filter=query_filter, limit=PREFETCH_LIMIT)]
            sparse = language.query_vector(query)
            # Формулировка из одних служебных слов («как и где») ищется только по смыслу.
            if sparse.indices:
                prefetch.append(models.Prefetch(query=sparse, using=SPARSE, filter=query_filter, limit=PREFETCH_LIMIT))
            requests.append(models.QueryRequest(
                prefetch=prefetch, query=models.FusionQuery(fusion=models.Fusion.RRF), limit=QUERY_HITS,
                with_payload=True,
            ))
        found: dict[str, Candidate] = {}
        rows: dict[str, list[str]] = defaultdict(list)
        scores: dict[str, float] = defaultdict(float)
        for response in self._qdrant.query_batch_points(COLLECTION, requests=requests):
            places: list[str] = []
            for point in response.points:
                payload = point.payload
                if payload is None:
                    continue
                key = str(payload["parent"])
                found.setdefault(key, _candidate(payload))
                if payload["kind"] == RecordKind.ROW and payload["row"] not in rows[key]:
                    rows[key].append(str(payload["row"]))
                if key not in places:
                    places.append(key)
            for place, key in enumerate(places[:per_query], start=1):
                scores[key] += 1 / (QUERIES_FUSION_K + place)
        ranked = sorted(scores, key=lambda key: -scores[key])
        return [found[key].model_copy(update={"rows": rows[key], "score": round(scores[key], 6)}) for key in ranked]

    def rerank(self, question: str, engine: str, candidates: list[Candidate], limit: int) -> list[Candidate]:
        """Оставить limit лучших кандидатов: по оценке реранкера с поправкой на порядок отбора.

        Нужна, только когда кандидатов больше limit. Реранкеру уходит вопрос с двигателем машины
        (название отличает модель от её модификаций), исправлениями опечаток и терминами
        руководств. Оценка остаётся у фрагмента (`relevance`, сигмоида выхода реранкера). Без
        реранкера лишние отсекаются по порядку отбора. Вызов долгий (около 0,2 с на кандидата) и
        не трогает базу: его можно выполнять в отдельном потоке.
        """
        if len(candidates) <= limit:
            return candidates
        if self._reranker is None:
            return candidates[:limit]
        texts = [contextual([item.fragment.section, item.table], item.fragment.text) for item in candidates]
        query = for_ranking(question, engine, self._get_speller())
        scores = list(self._reranker.rerank(query, texts, batch_size=RERANK_BATCH))
        return [
            candidates[index].model_copy(update={
                "fragment": candidates[index].fragment.model_copy(
                    update={"relevance": round(1 / (1 + math.exp(-scores[index])), 3)},
                ),
            })
            for index in fused_order(scores, RETRIEVAL_WEIGHT)[:limit]
        ]

    def neighbors(self, candidate: Candidate, chars: int) -> tuple[str, str]:
        """Текст до и после кандидата, не больше chars знаков с каждой стороны: у края страницы — с соседней."""
        parsed = self._parser.parse(self._by_id[candidate.document_id])
        page = parsed.page(candidate.fragment.page)
        if page is None:
            return "", ""
        lines = page.text.split("\n")
        before = lines[:candidate.start]
        previous = parsed.page(page.page - 1)
        if not before and previous is not None:
            before = previous.text.split("\n")
        after = lines[candidate.end:]
        following = parsed.page(page.page + 1)
        if not after and following is not None:
            after = following.text.split("\n")
        return "\n".join(before)[-chars:], "\n".join(after)[:chars]

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None:
        """Страница целиком из разобранного руководства. None — документ не относится к этому двигателю."""
        found = self._documents.get(document)
        if found is None or engine not in found.engines:
            return None
        parsed = self._parser.parse(found)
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
        found = self._by_id.get(document_id)
        if found is None:
            return None
        pdf_page = self._pdf_page(found, page)
        if pdf_page is None:
            return None
        scale = PAGE_IMAGE_DPI / 72
        image = pdf_page.render(scale=scale).to_pil().convert("RGB")
        parsed_page = self._parser.parse(found).page(page)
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
