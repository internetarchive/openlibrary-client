"""Regression tests for Content-Type on mutating writes.

olclient sends PUT/POST writes with a pre-serialized JSON string body. ``requests``
only auto-sets ``Content-Type`` for ``json=``, dict ``data=`` or ``files=`` bodies, so
a raw-string body otherwise goes out with a body and a non-zero Content-Length but no
Content-Type. The Open Library WAF (CRS rule 920340) 403s such requests before the edit
is ever seen. These tests capture the real outgoing ``PreparedRequest`` and assert that
every mutating write carries ``Content-Type: application/json`` -- while the multipart
cover upload must still go out as ``multipart/form-data`` (NOT application/json).
"""

import json
from unittest.mock import patch

import pytest
import requests

from olclient.openlibrary import OpenLibrary


class CaptureAdapter(requests.adapters.HTTPAdapter):
    """Transport adapter that records every outgoing request and never hits the
    network. GETs return ``get_body``; mutating verbs return ``write_body``."""

    def __init__(self, get_body=b'{}', write_body=b'["/tags/OL1T"]'):
        super().__init__()
        self.requests = []
        self._get_body = get_body
        self._write_body = write_body

    def send(self, request, **kwargs):
        self.requests.append(request)
        resp = requests.models.Response()
        resp.status_code = 200
        resp.url = request.url
        resp.request = request
        resp._content = self._get_body if request.method == 'GET' else self._write_body
        return resp

    @property
    def last(self):
        return self.requests[-1]


@pytest.fixture
def ol():
    with patch('olclient.openlibrary.OpenLibrary.login'):
        client = OpenLibrary()
    adapter = CaptureAdapter()
    client.session.mount('https://', adapter)
    client.session.mount('http://', adapter)
    client._capture = adapter
    return client


def content_type(request):
    return request.headers.get('Content-Type')


# --- mutating writes must carry application/json -------------------------------------

def test_delete_sets_json_content_type(ol):
    ol.delete('OL1M', comment='x')
    assert content_type(ol._capture.last) == 'application/json'


def test_edition_save_sets_json_content_type(ol):
    edition = ol.Edition(edition_olid='OL1M', work_olid='OL1W', title='T')
    edition.save(comment='x')
    assert content_type(ol._capture.last) == 'application/json'


def test_author_save_sets_json_content_type(ol):
    author = ol.Author(olid='OL1A', name='A')
    author.save(comment='x')
    assert content_type(ol._capture.last) == 'application/json'


def test_save_many_merges_json_content_type_with_custom_headers(ol):
    edition = ol.Edition(edition_olid='OL1M', work_olid='OL1W', title='T')
    ol.save_many([edition], comment='x')
    req = ol._capture.last
    assert content_type(req) == 'application/json'
    # The RFC 2774 Opt/42-comment headers must survive the merge.
    assert req.headers.get('Opt')
    assert req.headers.get('42-comment') == 'x'


def test_tag_create_merges_json_content_type_with_custom_headers(ol):
    ol.Tag.create(name='cooking', tag_type='subject')
    req = ol._capture.last
    assert content_type(req) == 'application/json'
    assert req.headers.get('Opt')


def test_tag_save_sets_json_content_type(ol):
    tag = ol.Tag('OL1T', name='cooking', tag_type='subject')
    tag.save(comment='x')
    assert content_type(ol._capture.last) == 'application/json'


def test_work_add_subjects_sets_json_content_type(ol):
    work = ol.Work(olid='OL1W', title='T')
    work.add_subjects(['fiction'], comment='x')
    req = ol._capture.last
    assert req.method == 'PUT'
    assert content_type(req) == 'application/json'


# --- negative guard: multipart cover upload must NOT become application/json ----------

def test_edition_add_bookcover_stays_multipart(ol):
    edition = ol.Edition(edition_olid='OL1M', work_olid='OL1W', title='T')
    edition.add_bookcover('https://example.com/cover.jpg')
    req = ol._capture.last
    ct = content_type(req)
    assert ct is not None and ct.startswith('multipart/form-data')
    assert ct != 'application/json'
