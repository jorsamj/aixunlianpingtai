"""CLOSE-04: the storage scan trusts the bytes it read, not the provider claim."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from platform_core.storage.import_tasks import StorageImportHandler


def _png_bytes(size=(8, 8)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', size, (12, 34, 56)).save(buffer, format='PNG')
    return buffer.getvalue()


@dataclass
class _Item:
    key: str
    size_bytes: int
    sha256: str = ''
    etag: str = ''


@dataclass
class _Source:
    id: str = 'local'
    type: str = 'local'


class _Provider:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.reads = 0

    def open_reader(self, _key):
        self.reads += 1
        return io.BytesIO(self.payload)


def _inspect(payload: bytes, *, declared_sha: str = '', declared_size: int | None = None):
    provider = _Provider(payload)
    item = _Item(key='uploads/a.png', size_bytes=len(payload) if declared_size is None else declared_size,
                 sha256=declared_sha)
    row = StorageImportHandler._inspect(provider, _Source(), item)
    return row, provider


def test_matching_provider_digest_imports_with_the_same_digest_and_one_read():
    payload = _png_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    row, provider = _inspect(payload, declared_sha=digest)
    assert row['status'] == 'IMPORTABLE', row
    assert row['content_sha256'] == digest
    assert (row['width'], row['height']) == (8, 8)
    assert provider.reads == 1


def test_a_provider_digest_that_disagrees_with_the_bytes_is_refused():
    payload = _png_bytes()
    row, _provider = _inspect(payload, declared_sha='a' * 64)
    assert row['status'] == 'FAILED', row
    assert row['error'].startswith('SHA256_MISMATCH')
    assert row['content_sha256'] == ''


def test_a_listing_size_that_disagrees_with_the_read_bytes_is_refused():
    payload = _png_bytes()
    row, _provider = _inspect(payload, declared_size=len(payload) + 10)
    assert row['status'] == 'INVALID', row
    assert 'size changed' in row['error']


def test_an_empty_declared_size_is_still_refused():
    payload = _png_bytes()
    row, _provider = _inspect(payload, declared_size=0)
    assert row['status'] == 'INVALID', row
    assert 'empty' in row['error']


def test_a_corrupt_image_reports_invalid_without_a_digest():
    row, _provider = _inspect(b'not an image', declared_size=12)
    assert row['status'] == 'INVALID', row
    assert row['content_sha256'] == ''



def test_a_non_image_object_is_skipped_without_reading():
    class _NeverProvider:
        def open_reader(self, _key):
            raise AssertionError('non-image objects must not be opened')

    item = _Item(key='uploads/notes.txt', size_bytes=10)
    row = StorageImportHandler._inspect(_NeverProvider(), _Source(), item)
    assert row['status'] == 'SKIPPED'
    assert row['content_sha256'] == ''


def test_cancellation_is_checked_between_read_chunks():
    payload = _png_bytes((64, 64))

    class _NeverProvider:
        def open_reader(self, _key):
            return io.BytesIO(payload)

    checks = {'count': 0}

    def cancelled():
        checks['count'] += 1
        return checks['count'] > 1

    item = _Item(key='uploads/a.png', size_bytes=len(payload))
    try:
        StorageImportHandler._inspect(_NeverProvider(), _Source(), item, cancelled=cancelled)
    except InterruptedError:
        pass
    else:
        raise AssertionError('cancellation must interrupt the chunked read')
    assert checks['count'] >= 2

