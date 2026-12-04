import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from integrations.ingestion_store import ChunkRepository
from modules.ingestion.services.ingestion_service import IngestSource


class BatchedIndexingTests(unittest.TestCase):
    def test_provider_and_writer_receive_bounded_batches(self):
        chunks = Mock()
        rows = [{"id": uuid4(), "content": str(i)} for i in range(205)]
        chunks.chunk_batches.return_value = (
            rows[i : i + 100] for i in range(0, 205, 100)
        )
        batch_sizes = []

        def persist(source_id, batches):
            count = 0
            for batch in batches:
                batch_sizes.append(len(batch))
                count += len(batch)
            return count

        chunks.replace_embedding_batches.side_effect = persist
        embedder = Mock()
        embedder.embed.side_effect = lambda texts: [[0.1, 0.2] for _ in texts]
        service = IngestSource(None, None, chunks, None, embedder)
        self.assertEqual(service.execute_indexing(uuid4()), 205)
        self.assertEqual(batch_sizes, [100, 100, 5])

    def test_failed_provider_staging_does_not_touch_database(self):
        repository = ChunkRepository("unused", "gemini", "model", uuid4())

        def batches():
            yield [(uuid4(), [0.1, 0.2])]
            raise RuntimeError("provider failed")

        with patch("integrations.ingestion_store.db_connection") as connect:
            with self.assertRaisesRegex(RuntimeError, "provider failed"):
                repository.replace_embedding_batches(uuid4(), batches())
            connect.assert_not_called()

    def test_inconsistent_dimensions_do_not_delete_existing_embeddings(self):
        repository = ChunkRepository("unused", "gemini", "model", uuid4())
        with patch("integrations.ingestion_store.db_connection") as connect:
            with self.assertRaises(ValueError):
                repository.replace_embedding_batches(
                    uuid4(),
                    [
                        [(uuid4(), [0.1, 0.2])],
                        [(uuid4(), [0.1])],
                    ],
                )
            connect.assert_not_called()
