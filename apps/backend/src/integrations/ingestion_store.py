import base64
import json
from io import BytesIO
from tempfile import TemporaryFile

import psycopg
from integrations.database import db_connection
from integrations.storage import upload_file
from modules.ingestion.models.document_element_model import DocumentElement
from psycopg.rows import dict_row


class ElementRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def replace_for_source(self, source_version_id, elements) -> None:
        with db_connection(self.database_url) as db:
            db.execute(
                "delete from ragapp.source_elements where source_version_id=%s",
                (source_version_id,),
            )
            with db.cursor() as cursor:
                cursor.executemany(
                    "insert into ragapp.source_elements(source_version_id,element_id,"
                    "parent_element_id,category,content,page_number,coordinates,table_html,"
                    "visual_storage_key,metadata,sequence_number) "
                    "values(%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb,%s) "
                    "on conflict (source_version_id,element_id) do update set "
                    "parent_element_id=excluded.parent_element_id,category=excluded.category,"
                    "content=excluded.content,page_number=excluded.page_number,"
                    "coordinates=excluded.coordinates,table_html=excluded.table_html,"
                    "visual_storage_key=excluded.visual_storage_key,metadata=excluded.metadata,"
                    "sequence_number=excluded.sequence_number",
                    [
                        (
                            source_version_id,
                            element.element_id,
                            element.parent_id,
                            element.category,
                            element.text,
                            element.page_number,
                            psycopg.types.json.Json(element.coordinates)
                            if element.coordinates
                            else None,
                            element.table_html,
                            element.metadata.get("image_storage_key"),
                            psycopg.types.json.Json(element.metadata),
                            sequence,
                        )
                        for sequence, element in enumerate(elements)
                    ],
                )

    def get_for_source(self, source_version_id) -> list[DocumentElement]:
        with db_connection(self.database_url, row_factory=dict_row) as db:
            rows = db.execute(
                "select element_id,parent_element_id,category,content,page_number,"
                "coordinates,table_html,visual_storage_key,metadata "
                "from ragapp.source_elements where source_version_id=%s "
                "order by sequence_number",
                (source_version_id,),
            ).fetchall()

        elements = []
        for row in rows:
            metadata = dict(row["metadata"] or {})
            if row["visual_storage_key"]:
                metadata["image_storage_key"] = row["visual_storage_key"]
            elements.append(
                DocumentElement(
                    element_id=row["element_id"],
                    text=row["content"],
                    category=row["category"],
                    page_number=row["page_number"],
                    parent_id=row["parent_element_id"],
                    coordinates=row["coordinates"],
                    table_html=row["table_html"],
                    metadata=metadata,
                )
            )
        return elements


class ElementAssetStore:
    def __init__(self, storage_dir: str) -> None:
        self.storage_dir = storage_dir

    def save_base64(self, source_id, element_id, payload, content_type) -> str:
        extension = content_type.split("/")[-1].replace("jpeg", "jpg")
        key = f"elements/{source_id}/{element_id}.{extension}"
        return upload_file(
            key, BytesIO(base64.b64decode(payload)), content_type, self.storage_dir
        )


class ChunkRepository:
    def __init__(
        self, database_url: str, provider: str, model_name: str, specification_id=None
    ) -> None:
        self.database_url = database_url
        self.provider = provider
        self.model_name = model_name
        self.specification_id = specification_id

    def replace_chunks(self, project_id, source_version_id, chunks) -> None:
        if self.specification_id is None:
            raise ValueError("A specification is required to persist index chunks")
        with db_connection(self.database_url, row_factory=dict_row) as db:
            db.execute(
                "delete from ragapp.chunks where source_version_id=%s and specification_id=%s",
                (source_version_id, self.specification_id),
            )
            for chunk in chunks:
                row = db.execute(
                    "insert into ragapp.chunks(id,project_id,knowledge_base_id,source_id,"
                    "source_version_id,specification_id,position,content,page_from,page_to,metadata) "
                    "values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                    (
                        chunk.id,
                        project_id,
                        chunk.knowledge_base_id,
                        chunk.source_id,
                        source_version_id,
                        self.specification_id,
                        chunk.position,
                        chunk.text,
                        chunk.page_number,
                        chunk.page_number,
                        psycopg.types.json.Json(chunk.metadata),
                    ),
                ).fetchone()
                db.execute(
                    "insert into ragapp.chunk_elements(chunk_id,source_element_id,element_order) "
                    "select %s,id,0 from ragapp.source_elements "
                    "where source_version_id=%s and element_id=%s",
                    (row["id"], source_version_id, chunk.element_ids[0]),
                )

    def chunk_batches(self, source_version_id, batch_size=100):
        if self.specification_id is None:
            raise ValueError("A specification is required to read index chunks")
        position = -1
        while True:
            with db_connection(self.database_url, row_factory=dict_row) as db:
                rows = db.execute(
                    "select id,position,content from ragapp.chunks "
                    "where source_version_id=%s and specification_id=%s and position>%s "
                    "order by position limit %s",
                    (source_version_id, self.specification_id, position, batch_size),
                ).fetchall()
            if not rows:
                break
            yield rows
            position = rows[-1]["position"]

    def replace_embedding_batches(self, source_version_id, batches):
        """Stage bounded batches on disk; publish all vectors in one transaction.

        No DB connection is held during provider calls. Failed staging leaves the
        previous embeddings intact and the temporary file is always removed.
        """
        if self.specification_id is None:
            raise ValueError("A specification is required to persist embeddings")
        dimensions = None
        count = 0
        with TemporaryFile(mode="w+t") as staged:
            for batch in batches:
                for chunk_id, vector in batch:
                    if dimensions is None:
                        dimensions = len(vector)
                    if not dimensions or len(vector) != dimensions:
                        raise ValueError(
                            "Embedding provider returned inconsistent vector dimensions"
                        )
                    staged.write(json.dumps([str(chunk_id), vector]) + "\n")
                    count += 1
            if dimensions is None:
                return 0
            # Resolve the shared model before the long vector-write transaction.
            with db_connection(self.database_url) as db:
                db.execute(
                    "insert into ragapp.embedding_models(provider,model_name,dimensions) "
                    "values(%s,%s,%s) on conflict(provider,model_name,dimensions) do nothing",
                    (self.provider, self.model_name, dimensions),
                )
                model_id = db.execute(
                    "select id from ragapp.embedding_models "
                    "where provider=%s and model_name=%s and dimensions=%s",
                    (self.provider, self.model_name, dimensions),
                ).fetchone()[0]
                db.execute(
                    "update ragapp.embedding_models set is_active=true "
                    "where id=%s and not is_active",
                    (model_id,),
                )
            staged.seek(0)
            with db_connection(self.database_url) as db:
                db.execute(
                    "delete from ragapp.chunk_embeddings where specification_id=%s "
                    "and embedding_model_id=%s and chunk_id in "
                    "(select id from ragapp.chunks where source_version_id=%s and specification_id=%s)",
                    (
                        self.specification_id,
                        model_id,
                        source_version_id,
                        self.specification_id,
                    ),
                )
                with db.cursor().copy(
                    "COPY ragapp.chunk_embeddings "
                    "(chunk_id,embedding_model_id,specification_id,embedding) FROM STDIN"
                ) as copy:
                    for line in staged:
                        chunk_id, vector = json.loads(line)
                        copy.write_row(
                            (
                                chunk_id,
                                model_id,
                                self.specification_id,
                                "[" + ",".join(str(float(v)) for v in vector) + "]",
                            )
                        )
            return count

    def texts_for_source(self, source_version_id) -> list[str]:
        if self.specification_id is None:
            raise ValueError("A specification is required to read index chunks")
        with db_connection(self.database_url) as db:
            return [
                row[0]
                for row in db.execute(
                    "select content from ragapp.chunks where source_version_id=%s "
                    "and specification_id=%s order by position",
                    (source_version_id, self.specification_id),
                ).fetchall()
            ]

    def replace_embeddings(self, source_version_id, embeddings) -> None:
        def batches():
            offset = 0
            for rows in self.chunk_batches(source_version_id):
                vectors = embeddings[offset : offset + len(rows)]
                if len(vectors) != len(rows):
                    raise ValueError("Embedding count does not match the chunk dataset")
                offset += len(rows)
                yield [
                    (row["id"], vector)
                    for row, vector in zip(rows, vectors, strict=True)
                ]
            if offset != len(embeddings):
                raise ValueError("Embedding count does not match the chunk dataset")

        self.replace_embedding_batches(source_version_id, batches())
