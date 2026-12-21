"""Private archive configuration uses synthetic ephemeral keys only."""

import base64
import json
from hashlib import sha256
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.app.archive.config import load_archive_store
from backend.app.archive.storage import ArchiveObject, ContentInfo


@pytest.fixture
def configured_archive(tmp_path):
    root = tmp_path / "objects"
    root.mkdir(mode=0o700)
    key_file = tmp_path / "keys.json"
    identifier = str(uuid4())
    data = {
        "active_key": identifier,
        "keys": {
            identifier: base64.b64encode(AESGCM.generate_key(256)).decode("ascii")
        },
    }
    key_file.write_text(json.dumps(data))
    key_file.chmod(0o600)
    env = {
        "EPOREDIA_ARCHIVE_ROOT": str(root),
        "EPOREDIA_ARCHIVE_KEY_FILE": str(key_file),
    }
    return env, root, key_file, data


def test_archive_configuration_disabled_by_default():
    assert load_archive_store({}) is None


def test_archive_configuration_reopens_same_encrypted_object(configured_archive):
    env, _, _, _ = configured_archive
    store = load_archive_store(env)
    ref = ArchiveObject(uuid4(), uuid4())
    content = b"Synthetic content"
    assert store.put(ref, content) == ContentInfo(
        len(content), sha256(content).digest()
    )
    assert (
        load_archive_store(env).read(
            ref, ContentInfo(len(content), sha256(content).digest())
        )
        == content
    )


@pytest.mark.parametrize(
    "case",
    [
        "partial",
        "permissions",
        "symlink",
        "inside",
        "wrong_key",
        "duplicate",
        "absent_active",
        "relative",
    ],
)
def test_archive_configuration_fails_closed(configured_archive, case):
    env, root, key_file, data = configured_archive
    if case == "partial":
        del env["EPOREDIA_ARCHIVE_KEY_FILE"]
    elif case == "permissions":
        key_file.chmod(0o644)
    elif case == "symlink":
        link = root.parent / "link"
        link.symlink_to(key_file)
        env["EPOREDIA_ARCHIVE_KEY_FILE"] = str(link)
    elif case == "inside":
        target = root / "keys.json"
        key_file.rename(target)
        env["EPOREDIA_ARCHIVE_KEY_FILE"] = str(target)
    elif case == "wrong_key":
        data["keys"][data["active_key"]] = "YWJj"
        key_file.write_text(json.dumps(data))
    elif case == "duplicate":
        key_file.write_text('{"active_key":"one","active_key":"two","keys":{}}')
    elif case == "absent_active":
        data["active_key"] = str(uuid4())
        key_file.write_text(json.dumps(data))
    elif case == "relative":
        env["EPOREDIA_ARCHIVE_ROOT"] = "."
    with pytest.raises(RuntimeError, match="^Archive configuration is invalid[.]$"):
        load_archive_store(env)
