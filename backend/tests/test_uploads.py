"""
Comprehensive Test Suite for FIXORA ZIP Uploads and Secure Extraction.
Tests:
1. Successful ZIP upload.
2. Invalid file extension rejection (e.g. .txt, .tar, .exe).
3. Corrupted ZIP rejection.
4. Empty ZIP rejection.
5. Oversized upload protection.
6. ZIP Slip / path traversal protection.
7. ZIP bomb protection (file count limit & decompression size limit).
8. Project ownership validation (cross-user upload/view isolation).
9. Successful file extraction and project type detection.
10. File listing (relative paths and sizes, no absolute paths).
11. Upload history tracking.
12. Partial extraction directory cleanup on failed operations.
"""
import io
import os
from pathlib import Path
import stat
import tempfile
import zipfile
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database.models import Project, Upload
from tests.conftest import TestingSessionLocal


@pytest.fixture(autouse=True)
def isolated_storage_dir(tmp_path: Path):
    """Ensure all test uploads use a temporary storage directory."""
    original_storage = settings.STORAGE_DIR
    temp_storage = tmp_path / "test_storage"
    temp_storage.mkdir(parents=True, exist_ok=True)
    settings.STORAGE_DIR = str(temp_storage)
    yield temp_storage
    settings.STORAGE_DIR = original_storage


def create_authenticated_user(client: TestClient, email: str = "uploader@example.com") -> dict:
    """Helper to create and authenticate a user."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "Upload User",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_user_project(client: TestClient, headers: dict, name: str = "Test Project") -> int:
    """Helper to create a project and return its ID."""
    res = client.post("/projects/", json={"name": name}, headers=headers)
    return res.json()["id"]


def build_zip_buffer(file_map: dict) -> io.BytesIO:
    """Helper to build an in-memory ZIP archive from a dictionary of filename -> content."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, content in file_map.items():
            if isinstance(content, str):
                content = content.encode("utf-8")
            zf.writestr(filename, content)
    buf.seek(0)
    return buf


# -------------------------------------------------------------------------
# Test Cases
# -------------------------------------------------------------------------

def test_successful_zip_upload_and_extraction(client: TestClient):
    """1 & 9. Verify valid ZIP upload extracts files and detects Python project."""
    headers = create_authenticated_user(client, "user1@example.com")
    project_id = create_user_project(client, headers, "Python Web App")

    zip_bytes = build_zip_buffer({
        "main.py": "print('hello fixora')",
        "requirements.txt": "fastapi>=0.115.0\nuvicorn\n",
        "utils/helper.py": "def add(a, b): return a + b\n",
    })

    files = {"file": ("project.zip", zip_bytes, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 201
    data = response.json()
    assert data["message"] == "ZIP archive uploaded and securely extracted successfully"
    assert data["detected_language"] == "Python"
    assert data["extracted_files_count"] == 3
    assert data["upload"]["upload_status"] == "extracted"
    assert data["upload"]["original_filename"] == "project.zip"
    assert data["upload"]["file_size"] > 0


def test_invalid_file_extension_rejected(client: TestClient):
    """2. Verify non-ZIP files (.txt, .tar, .exe) are rejected with 400 Bad Request."""
    headers = create_authenticated_user(client, "ext_user@example.com")
    project_id = create_user_project(client, headers, "Invalid Ext Project")

    # Attempt to upload .txt file
    files = {"file": ("notes.txt", io.BytesIO(b"simple text content"), "text/plain")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "only zip archives" in response.json()["detail"].lower()


def test_corrupted_zip_rejected(client: TestClient):
    """3. Verify corrupted ZIP archive is rejected safely."""
    headers = create_authenticated_user(client, "corrupt_user@example.com")
    project_id = create_user_project(client, headers, "Corrupt Project")

    corrupted_data = io.BytesIO(b"PK\x03\x04corrupted-fake-header-data")
    files = {"file": ("corrupt.zip", corrupted_data, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "extraction rejected" in response.json()["detail"].lower()


def test_empty_zip_rejected(client: TestClient):
    """4. Verify empty ZIP archive is rejected."""
    headers = create_authenticated_user(client, "empty_user@example.com")
    project_id = create_user_project(client, headers, "Empty Project")

    # Build empty zip
    empty_buf = io.BytesIO()
    with zipfile.ZipFile(empty_buf, "w") as _:
        pass
    empty_buf.seek(0)

    files = {"file": ("empty.zip", empty_buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_oversized_upload_rejected(client: TestClient, monkeypatch):
    """5. Verify files exceeding max upload limit are rejected during streaming."""
    headers = create_authenticated_user(client, "oversize_user@example.com")
    project_id = create_user_project(client, headers, "Oversized Project")

    # Set temporary limit to 50 bytes for testing
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_BYTES", 50)

    large_zip = build_zip_buffer({
        "large_file.txt": "A" * 50000,
    })

    files = {"file": ("large.zip", large_zip, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "exceeds maximum limit" in response.json()["detail"].lower()


def test_zip_slip_attack_rejected(client: TestClient):
    """6. Verify ZIP Slip path traversal attempts are rejected and do not escape destination."""
    headers = create_authenticated_user(client, "slip_user@example.com")
    project_id = create_user_project(client, headers, "Zip Slip Project")

    # Construct malicious archive containing path traversal entry
    malicious_buf = io.BytesIO()
    with zipfile.ZipFile(malicious_buf, "w") as zf:
        # Add normal file
        zf.writestr("safe.txt", "safe file")
        # Add traversal entries
        zf.writestr("../../evil.txt", "malicious payload attempting escape")
    malicious_buf.seek(0)

    files = {"file": ("slip.zip", malicious_buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "traversal" in response.json()["detail"].lower() or "zip slip" in response.json()["detail"].lower()


def test_absolute_path_in_zip_rejected(client: TestClient):
    """6b. Verify archive entry with absolute path is rejected."""
    headers = create_authenticated_user(client, "abs_user@example.com")
    project_id = create_user_project(client, headers, "Abs Path Project")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("/etc/passwd", "root:x:0:0")
    buf.seek(0)

    files = {"file": ("abs.zip", buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "absolute" in response.json()["detail"].lower()


def test_zip_bomb_file_count_protection(client: TestClient, monkeypatch):
    """7. Verify archive with excessive file count is rejected before extraction."""
    headers = create_authenticated_user(client, "bomb_count_user@example.com")
    project_id = create_user_project(client, headers, "File Count Bomb")

    # Limit max file count to 10 for test
    monkeypatch.setattr(settings, "MAX_EXTRACTED_FILE_COUNT", 10)

    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w") as zf:
        for i in range(15):
            zf.writestr(f"file_{i}.txt", f"content {i}")
    bomb_buf.seek(0)

    files = {"file": ("bomb_count.zip", bomb_buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "file count" in response.json()["detail"].lower()


def test_zip_bomb_uncompressed_size_protection(client: TestClient, monkeypatch):
    """7b. Verify archive with excessive decompressed size is aborted."""
    headers = create_authenticated_user(client, "bomb_size_user@example.com")
    project_id = create_user_project(client, headers, "Size Bomb Project")

    # Set max extraction size to 1000 bytes
    monkeypatch.setattr(settings, "MAX_EXTRACTED_SIZE_BYTES", 1000)

    # 5,000 bytes uncompressed compresses to ~30 bytes
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeroes.bin", b"0" * 5000)
    bomb_buf.seek(0)

    files = {"file": ("bomb_size.zip", bomb_buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    assert response.status_code == 400
    assert "uncompressed size" in response.json()["detail"].lower() or "maximum limit" in response.json()["detail"].lower()


def test_project_ownership_validation_on_upload_and_files(client: TestClient):
    """8. Verify user cannot upload to or view files of another user's project."""
    user1_headers = create_authenticated_user(client, "victim@example.com")
    user2_headers = create_authenticated_user(client, "attacker@example.com")

    project_id = create_user_project(client, user1_headers, "Victim Project")

    zip_bytes = build_zip_buffer({"secret.txt": "confidential data"})

    # Attacker tries to upload to Victim's project -> 404 Not Found
    files = {"file": ("attack.zip", zip_bytes, "application/zip")}
    upload_res = client.post(f"/projects/{project_id}/upload", files=files, headers=user2_headers)
    assert upload_res.status_code == 404

    # Legitimate upload by Victim
    zip_bytes.seek(0)
    legit_res = client.post(f"/projects/{project_id}/upload", files=files, headers=user1_headers)
    assert legit_res.status_code == 201

    # Attacker tries to list Victim's files -> 404 Not Found
    files_res = client.get(f"/projects/{project_id}/files", headers=user2_headers)
    assert files_res.status_code == 404

    # Attacker tries to view Victim's upload history -> 404 Not Found
    history_res = client.get(f"/projects/{project_id}/uploads", headers=user2_headers)
    assert history_res.status_code == 404


def test_file_listing_endpoint(client: TestClient):
    """10. Verify GET /projects/{project_id}/files returns relative paths and sizes."""
    headers = create_authenticated_user(client, "lister@example.com")
    project_id = create_user_project(client, headers, "Listing Project")

    # Empty project files before any upload
    empty_res = client.get(f"/projects/{project_id}/files", headers=headers)
    assert empty_res.status_code == 200
    assert empty_res.json() == []

    # Upload zip with nested folders
    zip_bytes = build_zip_buffer({
        "src/components/App.js": "export default function App() {}",
        "package.json": '{"name": "my-react-app", "dependencies": {}}',
        "public/index.html": "<!DOCTYPE html><html></html>",
    })
    files = {"file": ("webapp.zip", zip_bytes, "application/zip")}
    upload_res = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)
    assert upload_res.status_code == 201
    assert upload_res.json()["detected_language"] == "JavaScript"

    # List files
    list_res = client.get(f"/projects/{project_id}/files", headers=headers)
    assert list_res.status_code == 200
    file_items = list_res.json()
    assert len(file_items) == 3

    # Ensure relative paths with forward slashes and no absolute paths
    paths = [f["path"] for f in file_items]
    assert "package.json" in paths
    assert "public/index.html" in paths
    assert "src/components/App.js" in paths

    for f in file_items:
        assert not f["path"].startswith("/")
        assert not f["path"].startswith("C:")
        assert f["size"] > 0


def test_upload_history_endpoint(client: TestClient):
    """11. Verify GET /projects/{project_id}/uploads returns historical upload records."""
    headers = create_authenticated_user(client, "history@example.com")
    project_id = create_user_project(client, headers, "History Project")

    # Upload 1
    zip1 = build_zip_buffer({"v1.py": "version = 1"})
    client.post(f"/projects/{project_id}/upload", files={"file": ("v1.zip", zip1, "application/zip")}, headers=headers)

    # Upload 2
    zip2 = build_zip_buffer({"v2.py": "version = 2"})
    client.post(f"/projects/{project_id}/upload", files={"file": ("v2.zip", zip2, "application/zip")}, headers=headers)

    history_res = client.get(f"/projects/{project_id}/uploads", headers=headers)
    assert history_res.status_code == 200
    history = history_res.json()
    assert len(history) == 2
    filenames = [u["original_filename"] for u in history]
    assert "v2.zip" in filenames
    assert "v1.zip" in filenames
    assert all(u["upload_status"] == "extracted" for u in history)


def test_cleanup_after_failed_extraction(client: TestClient, isolated_storage_dir: Path):
    """12. Verify partial extraction directory is completely cleaned up when extraction fails."""
    headers = create_authenticated_user(client, "cleanup_user@example.com")
    project_id = create_user_project(client, headers, "Cleanup Project")

    # Build zip that starts extraction but fails on bad member (ZIP slip)
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("first_file.txt", "valid file written first")
        zf.writestr("../escaped.txt", "path traversal entry")
    bad_buf.seek(0)

    files = {"file": ("partial_fail.zip", bad_buf, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)
    assert response.status_code == 400

    # Verify no leaked partial extraction directories remain under extracted/
    extracted_base = isolated_storage_dir / "extracted"
    if extracted_base.exists():
        extracted_dirs = list(extracted_base.iterdir())
        assert len(extracted_dirs) == 0, f"Expected 0 extracted dirs, found: {extracted_dirs}"

    # Verify database record reflects 'failed' status
    db = TestingSessionLocal()
    upload_rec = db.query(Upload).filter(Upload.project_id == project_id).first()
    assert upload_rec is not None
    assert upload_rec.upload_status == "failed"
    db.close()


def test_project_type_detection_java(client: TestClient):
    """Verify Java project detection based on pom.xml manifest."""
    headers = create_authenticated_user(client, "java_user@example.com")
    project_id = create_user_project(client, headers, "Java Spring Service")

    java_zip = build_zip_buffer({
        "pom.xml": "<project></project>",
        "src/main/java/App.java": "public class App {}",
    })

    files = {"file": ("spring.zip", java_zip, "application/zip")}
    response = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)
    assert response.status_code == 201
    assert response.json()["detected_language"] == "Java"
