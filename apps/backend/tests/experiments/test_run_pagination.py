import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from uuid import uuid4

from modules.experiments.repos.run_repository import ExperimentRunRepository


class RunPaginationTests(unittest.TestCase):
    def test_case_page_does_not_fetch_full_traces(self):
        run_id, project_id, variant_id = uuid4(), uuid4(), uuid4()
        db = Mock()
        db.execute.return_value.fetchone.return_value = {"id": run_id}
        db.execute.return_value.fetchall.side_effect = [[], []]

        @contextmanager
        def connection(*args, **kwargs):
            yield db

        with patch(
            "modules.experiments.repos.run_repository.db_connection", connection
        ):
            result = ExperimentRunRepository("unused").run_detail(
                project_id, run_id, offset=25, limit=25, variant_run_id=variant_id
            )
        self.assertEqual(result["cases"], [])
        query, params = db.execute.call_args.args
        self.assertNotIn("c.*", query)
        self.assertNotIn("retrieved_context", query)
        self.assertEqual(params, (run_id, variant_id, variant_id, 25, 25))

    def test_case_trace_is_scoped_to_authorized_run(self):
        run_id, project_id, case_id = uuid4(), uuid4(), uuid4()
        db = Mock()
        db.execute.return_value.fetchone.side_effect = [{"id": run_id}, {"id": case_id}]
        db.execute.return_value.fetchall.return_value = []

        @contextmanager
        def connection(*args, **kwargs):
            yield db

        with patch(
            "modules.experiments.repos.run_repository.db_connection", connection
        ):
            result = ExperimentRunRepository("unused").run_detail(
                project_id, run_id, case_id=case_id
            )
        self.assertEqual(result["case"]["id"], case_id)
        self.assertEqual(db.execute.call_args.args[1], (run_id, case_id))
