# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test OAIPMH URLS."""

import pytest

from sonar.modules.documents.dumpers import IndexerDumper
from sonar.modules.documents.oaipmh_utils import getrecord_fetcher
from sonar.suggestions.dumpers import FIELD as SUGGESTIONS_FIELD


def test_oaipmh_get(client, org_oaiset, document, search_clear):
    """Test OAIPMH API."""
    res = client.get("/oai2d?verb=ListSets")
    assert res.status_code == 200
    assert "<setSpec>org</setSpec>" in res.text

    res = client.get("/oai2d?verb=ListRecords&metadataPrefix=oai_dc&set=org")
    assert res.status_code == 200
    assert "<setSpec>org</setSpec>" in res.text

    res = client.get("/oai2d?verb=GetRecord&metadataPrefix=oai_dc&identifier=oai:sonar.ch:1")
    assert res.status_code == 200
    assert "<setSpec>org</setSpec>" in res.text


@pytest.mark.parametrize(
    ("masked", "exposed"),
    [("not_masked", True), ("masked_for_all", False), ("masked_for_external_ips", False)],
)
def test_oaipmh_masked_document(client, db, organisation, document, masked, exposed, search_clear):
    """Test that OAIPMH exposes no masked document, even to the IPs of its organisation."""
    organisation["allowedIps"] = "127.0.0.1/32"
    organisation.commit()
    document["masked"] = masked
    document.commit()
    db.session.commit()
    document.reindex()

    for query in [
        "verb=ListIdentifiers&metadataPrefix=oai_dc",
        "verb=ListRecords&metadataPrefix=oai_dc",
        f"verb=GetRecord&metadataPrefix=oai_dc&identifier=oai:sonar.ch:{document['pid']}",
    ]:
        res = client.get(f"/oai2d?{query}")
        assert (res.status_code == 200) is exposed
        assert ("<header>" in res.text) is exposed


def test_oaipmh_getrecord_fetcher(app, document):
    """Test that the fetched record drops the values denormalized for the index."""
    assert SUGGESTIONS_FIELD in document.dumps(IndexerDumper())
    assert SUGGESTIONS_FIELD not in getrecord_fetcher(document.id)


def test_oaipmh_get_deleted_document(client, document):
    """Test OAIPMH GetRecord on a deleted document."""
    identifier = f"oai:sonar.ch:{document['pid']}"
    document.delete(dbcommit=True, delindex=True)

    res = client.get(f"/oai2d?verb=GetRecord&metadataPrefix=oai_dc&identifier={identifier}")
    assert res.status_code == 422
    assert '<error code="idDoesNotExist">' in res.text
