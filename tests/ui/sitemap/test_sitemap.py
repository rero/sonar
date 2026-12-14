# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test sitemap."""

import os
import shutil
import xml.etree.ElementTree as ET
from datetime import date

import pytest

from sonar.modules.documents.api import DocumentRecord
from sonar.modules.sitemap.sitemap import sitemap_generate


def test_sitemap(app, db, organisation, document, search_clear):
    """Test sitemap generator."""
    # Set current directory on static_folder config
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "sitemap")
    app.config["SONAR_APP_SITEMAP_FOLDER_PATH"] = path
    # namespace of sitemap
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

    sitemap_generate("org.domain.com", 10)

    sitemap_file = os.path.join(path, "sitemap.xml")
    assert os.path.isfile(sitemap_file)

    # Control data into the xml file
    tree = ET.parse(sitemap_file)
    url = tree.findall(f"{namespace}url")[0]
    assert url.find(f"{namespace}loc").text == "https://sonar.rero.ch/global/documents/1"
    assert date.today().strftime("%Y-%m-%d") == url.find(f"{namespace}lastmod").text

    # ------- test for a dedicated organisation
    organisation["isDedicated"] = True
    organisation["serverName"] = "org.domain.com"
    organisation.commit()
    organisation.reindex()
    db.session.commit()

    sitemap_generate("org.domain.com", 10)

    sitemap_file = os.path.join(path, organisation["pid"], "sitemap.xml")
    assert os.path.isfile(sitemap_file)

    # Control data into the xml file
    tree = ET.parse(sitemap_file)
    url = tree.findall(f"{namespace}url")[0]
    assert url.find(f"{namespace}loc").text == "https://org.domain.com/org/documents/1"
    assert date.today().strftime("%Y-%m-%d") == url.find(f"{namespace}lastmod").text

    # ------- Generate multiple files with index sitemap
    document.pop("pid", None)
    document.pop("_oai", None)
    document["identifiedBy"] = [{"value": "R003415714", "type": "bf:Local", "source": "RERO"}]
    doc = DocumentRecord.create(document)
    doc.reindex()
    db.session.commit()

    sitemap_generate("org.domain.com", 1)

    sitemap_index = os.path.join(path, organisation["pid"], "sitemap.xml")
    assert os.path.isfile(sitemap_index)

    tree = ET.parse(sitemap_index)
    sitemaps = tree.findall(f"{namespace}sitemap")
    for n, sitemap in enumerate(sitemaps, start=1):
        assert f"https://org.domain.com/org/sitemap_{n}.xml" == sitemap.find(f"{namespace}loc").text

    for i in range(1, 3):
        sitemap_file = os.path.join(path, organisation["pid"], f"sitemap_{i}.xml")
        assert os.path.isfile(sitemap_file)
        tree = ET.parse(sitemap_file)
        url = tree.findall(f"{namespace}url")[0]
        assert f"https://org.domain.com/org/documents/{i}" == url.find(f"{namespace}loc").text
        assert date.today().strftime("%Y-%m-%d") == url.find(f"{namespace}lastmod").text

    # Remove folder after test
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


@pytest.mark.parametrize(
    ("masked", "exposed"),
    [("not_masked", True), ("masked_for_all", False), ("masked_for_external_ips", False)],
)
def test_sitemap_masked_document(app, db, monkeypatch, tmp_path, document, masked, exposed, search_clear):
    """Test that the sitemap lists no masked document."""
    monkeypatch.setitem(app.config, "SONAR_APP_SITEMAP_FOLDER_PATH", str(tmp_path))
    document["masked"] = masked
    document.commit()
    db.session.commit()
    document.reindex()

    sitemap_generate("org.domain.com", 10)

    # No sitemap is generated when there is no document to list.
    assert (tmp_path / "sitemap.xml").is_file() is exposed
