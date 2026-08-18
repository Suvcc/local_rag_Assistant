from __future__ import annotations

import time

from fastapi.testclient import TestClient

from backend.app.main import create_app
from tests.conftest import FakeOllama


class ChangedEmbeddingOllama(FakeOllama):
    async def embedding_identity(self):
        identity = await super().embedding_identity()
        return type(identity)(identity.provider, identity.endpoint, identity.model, "changed-embedding-digest", identity.dimension)


def wait_for_ready(client: TestClient, knowledge_base_id: str) -> dict:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        documents = client.get(f"/api/knowledge-bases/{knowledge_base_id}/documents").json()
        if documents and documents[0]["status"] in {"ready", "failed"}:
            return documents[0]
        time.sleep(0.05)
    raise AssertionError("Document ingestion did not finish")


def test_upload_query_citation_and_delete(settings, pdf_bytes) -> None:
    app = create_app(settings, FakeOllama(settings))
    with TestClient(app) as client:
        created = client.post("/api/knowledge-bases", json={"name": "Safety"})
        assert created.status_code == 201
        kb = created.json()

        uploaded = client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[("files", ("safety.pdf", pdf_bytes, "application/pdf"))],
        )
        assert uploaded.status_code == 202
        document = wait_for_ready(client, kb["id"])
        assert document["status"] == "ready", document.get("error_message")

        visualization = client.get(
            f"/api/knowledge-bases/{kb['id']}/embedding-visualization"
        )
        assert visualization.status_code == 200, visualization.text
        visualization_data = visualization.json()
        assert visualization_data["projection"] == "linear"
        assert visualization_data["displayed_points"] == 2
        assert visualization_data["total_points"] == 2
        assert {point["page_number"] for point in visualization_data["points"]} == {1, 2}
        assert {
            point["document_name"] for point in visualization_data["points"]
        } == {"safety.pdf"}

        answer = client.post(
            "/api/chat/query",
            json={"knowledge_base_id": kb["id"], "question": "What is the grounding target?", "history": []},
        )
        assert answer.status_code == 200, answer.text
        citation = answer.json()["grounded_blocks"][0]["citations"][0]
        assert citation == {
            "document_id": document["id"],
            "document_name": "safety.pdf",
            "page_number": 1,
        }
        pdf_response = client.get(f"/api/documents/{document['id']}/file")
        assert pdf_response.status_code == 200
        assert pdf_response.headers["content-type"].startswith("application/pdf")

        assert client.delete(f"/api/documents/{document['id']}").status_code == 204
        assert client.get(f"/api/documents/{document['id']}").status_code == 404


def test_duplicate_is_rejected_with_consistent_error(settings, pdf_bytes) -> None:
    app = create_app(settings, FakeOllama(settings))
    with TestClient(app) as client:
        kb = client.post("/api/knowledge-bases", json={"name": "Duplicates"}).json()
        first = client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[("files", ("one.pdf", pdf_bytes, "application/pdf"))],
        )
        assert first.status_code == 202
        duplicate = client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[("files", ("two.pdf", pdf_bytes, "application/pdf"))],
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "duplicate_document"


def test_validation_and_failed_uploads_use_error_contract_and_leave_no_temp_files(
    settings,
    pdf_bytes,
) -> None:
    app = create_app(settings, FakeOllama(settings))
    with TestClient(app) as client:
        invalid_name = client.post("/api/knowledge-bases", json={"name": "   "})
        assert invalid_name.status_code == 422
        assert invalid_name.json()["code"] == "validation_error"

        kb = client.post("/api/knowledge-bases", json={"name": "Atomic uploads"}).json()
        invalid_pdf = client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[("files", ("invalid.pdf", b"not a pdf", "application/pdf"))],
        )
        assert invalid_pdf.status_code == 400
        assert invalid_pdf.json()["code"] == "invalid_pdf_signature"
        assert not list(settings.temp_path.glob("*"))

        duplicate_batch = client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[
                ("files", ("first.pdf", pdf_bytes, "application/pdf")),
                ("files", ("second.pdf", pdf_bytes, "application/pdf")),
            ],
        )
        assert duplicate_batch.status_code == 409
        assert duplicate_batch.json()["code"] == "duplicate_document"
        assert not list(settings.temp_path.glob("*"))
        assert client.get(f"/api/knowledge-bases/{kb['id']}/documents").json() == []


def test_changed_embedding_fingerprint_blocks_health_and_queries(
    settings,
    pdf_bytes,
) -> None:
    first_app = create_app(settings, FakeOllama(settings))
    with TestClient(first_app) as client:
        kb = client.post("/api/knowledge-bases", json={"name": "Fingerprint"}).json()
        client.post(
            f"/api/knowledge-bases/{kb['id']}/documents",
            files=[("files", ("fingerprint.pdf", pdf_bytes, "application/pdf"))],
        ).raise_for_status()
        assert wait_for_ready(client, kb["id"])["status"] == "ready"

    restarted_app = create_app(settings, ChangedEmbeddingOllama(settings))
    with TestClient(restarted_app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["vector_index"]["status"] == "incompatible"

        query = client.post(
            "/api/chat/query",
            json={
                "knowledge_base_id": kb["id"],
                "question": "What is the grounding target?",
                "history": [],
            },
        )
        assert query.status_code == 409
        assert query.json()["code"] == "index_incompatible"
