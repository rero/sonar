# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test documents API."""

from copy import deepcopy

import pytest
from flask import url_for
from invenio_search import current_search
from invenio_stats.tasks import aggregate_events, process_events
from jsonschema.exceptions import ValidationError

from sonar.modules.deposits.api import DepositSearch
from sonar.modules.documents.api import DocumentRecord, DocumentSearch


def test_get_record_by_identifier(app, db, document):
    """Test getting record by its identifier."""
    # Record found
    record = DocumentRecord.get_record_by_identifier([{"value": "R003415713", "type": "bf:Local", "source": "RERO"}])
    assert record["pid"] == document["pid"]

    # Not matching complete identifier
    record = DocumentRecord.get_record_by_identifier(
        [{"value": "R003415713", "type": "bf:Local", "source": "Unmatching"}]
    )
    assert not record

    # Record not found, cause juste `bf:Doi` and `bf:Local` are analyzed.
    record = DocumentRecord.get_record_by_identifier([{"value": "oai:unknown", "type": "bf:Identifier"}])
    assert not record


def test_get_next_file_order(db, document_with_file, document):
    """Test getting next file position."""
    # One file with order 1
    assert document_with_file.get_next_file_order() == 2

    # Adding a new file
    document_with_file.add_file(b"File content", "file2.pdf")
    assert document_with_file.get_next_file_order() == 3

    # No order properties
    for file in document_with_file.files:
        document_with_file.files[file.key].data.pop("order", None)
    assert document_with_file.get_next_file_order() == 2

    # No files
    assert document.get_next_file_order() == 1


def test_file_type_required(db, document_with_file):
    """Test that a document file without type is rejected."""
    document_with_file["_files"][0].pop("type")
    with pytest.raises(ValidationError):
        document_with_file.commit()


def test_index_large_file(db, document_with_file):
    """Index a document with a file of more than 2 GiB."""
    size = 3 * 1024**3
    document_with_file["_files"][0]["size"] = size
    document_with_file.commit()
    db.session.commit()
    document_with_file.reindex()

    assert DocumentSearch().filter("term", _files__size=size).count() == 1


def test_get_files_list(db, document, pdf_file):
    """Test getting the list of files, filtered and orderd."""
    document.add_file(b"file 1", "test1.pdf", order=2)
    document.add_file(b"file 2", "test2.pdf", order=1)
    document.add_file(b"file 3", "test3.pdf", order=3)
    document.add_file(b"file 4", "test4.pdf", order=4, type="not-file")
    files = document.get_files_list()
    assert len(files) == 3
    assert files[0]["order"] == 1


def test_get_documents_by_project(db, project, document):
    """Test getting documents by a project."""
    document["projects"] = [{"$ref": f"https://sonar.ch/api/projects/{project.id}"}]
    document.commit()
    document.reindex()
    db.session.commit()

    documents = DocumentRecord.get_documents_by_project(project.id)
    assert documents[0]["pid"] == document["pid"]
    assert documents[0]["permalink"] == "https://n2t.net/ark:/99999/ffk32"


def test_get_permanent_link(db, organisation, document):
    """Test the permanent link points to the view of the document's organisation."""
    pid = document["pid"]

    def update_organisation(data):
        organisation.update(data)
        organisation.commit()
        db.session.commit()
        return DocumentRecord.get_permanent_link("https://sonar.rero.ch/", pid, ignore_ark=True)

    assert update_organisation({"isShared": True}) == f"https://sonar.rero.ch/org/documents/{pid}"
    assert update_organisation({"isShared": False}) == f"https://sonar.rero.ch/global/documents/{pid}"
    assert (
        update_organisation({"isDedicated": True, "serverName": "org.domain.com"})
        == f"https://org.domain.com/org/documents/{pid}"
    )


def test_is_open_access(db, document, embargo_date):
    """Test if document is open access."""
    assert not document.is_open_access()

    # No restriction --> open access
    document.add_file(b"Test", "test1.pdf")
    assert document.is_open_access()

    # Restricted --> not open access
    document.files["test1.pdf"]["access"] = "coar:c_16ec"
    assert not document.is_open_access()

    # Open access --> open access
    document.files["test1.pdf"]["access"] = "coar:c_abf2"
    assert document.is_open_access()

    # Embargo access with no date --> not open access
    document.files["test1.pdf"]["access"] = "coar:c_f1cf"
    assert not document.is_open_access()

    # Embargo access with future date --> not open access
    document.files["test1.pdf"]["access"] = "coar:c_f1cf"
    document.files["test1.pdf"]["embargo_date"] = embargo_date.isoformat()
    assert not document.is_open_access()

    # Embargo access with past date --> open access
    document.files["test1.pdf"]["access"] = "coar:c_f1cf"
    document.files["test1.pdf"]["embargo_date"] = "2021-01-01"
    assert document.is_open_access()

    # Embargo access with wrong date --> not open access
    document.files["test1.pdf"]["access"] = "coar:c_f1cf"
    document.files["test1.pdf"]["embargo_date"] = "WRONG"
    assert not document.is_open_access()


def test_stats(app, db, client, document_with_file, es, event_queues):
    """Test get existing stats for file downloads."""
    app.config.update(SONAR_APP_DISABLE_PERMISSION_CHECKS=True)

    # read the record detailed view
    assert (
        client.get(
            url_for(
                "invenio_records_ui.doc",
                view="global",
                pid_value=document_with_file["pid"],
            )
        ).status_code
        == 200
    )

    # download the file
    assert (
        client.get(
            url_for(
                "invenio_records_ui.doc_files",
                pid_value=document_with_file["pid"],
                filename="test1.pdf",
            )
        ).status_code
        == 200
    )

    # download the thumbnail
    assert (
        client.get(
            url_for(
                "invenio_records_ui.doc_files",
                pid_value=document_with_file["pid"],
                filename="test1-pdf.jpg",
            )
        ).status_code
        == 200
    )

    # process the task
    process_events(["file-download", "record-view"])
    es.indices.refresh(index="events-stats-file-download")
    es.indices.refresh(index="events-stats-record-view")

    aggregate_events(["file-download-agg", "record-view-agg"])
    es.indices.refresh(index="stats-file-download")
    es.indices.refresh(index="stats-record-view")

    document_with_file.files["test1.pdf"]["label"] = "test1"
    document_with_file.commit()

    assert document_with_file.statistics["record-view"] == 1
    assert document_with_file.statistics["file-download"]["test1.pdf"]["count"] == 1
    assert document_with_file.statistics["file-download"]["test1.pdf"]["label"] == "test1"
    # the thumbnail should not be in the statistics
    assert "test1-pdf.jpg" not in document_with_file.statistics["file-download"]


def test_affiliations(db, document):
    """Test controlled affiliation."""
    data = deepcopy(dict(document))
    data["contribution"][0]["affiliation"] = "foo"
    document.update(data)
    assert "controlledAffiliation" not in document["contribution"][0]

    data["contribution"][0]["affiliation"] = "Uni of Geneva and HUG, Uni of Lausanne and CHUV"
    document.update(data)
    assert len(document["contribution"][0]["controlledAffiliation"]) == 2

    data["contribution"][0].pop("affiliation", None)
    document.update(data)
    assert "controlledAffiliation" not in document["contribution"][0]


def test_delete_document_deposit(app, db, deposit, submitter):
    """Test deposit deletion by document deletion."""
    document = deposit.create_document()
    deposit.update(deposit)
    deposit.dbcommit()
    deposit.reindex()
    db.session.commit()
    current_search.flush_and_refresh("deposits")

    doc_pid = document["pid"]
    query = DepositSearch().filter("term", document__pid=doc_pid)
    assert query.count() == 1
    document.delete(dbcommit=True, delindex=True)
    current_search.flush_and_refresh("deposits")
    assert query.count() == 0
