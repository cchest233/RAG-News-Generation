import os
import json
import pytest

from src.common.congress import _parse_bill_id


def test_parse_bill_id_variants():
    assert _parse_bill_id("H.R.1")[0:2] == ("hr", "1")
    assert _parse_bill_id("S.24")[0:2] == ("s", "24")
    assert _parse_bill_id("H.Res.353")[0:2] == ("hres", "353")
    assert _parse_bill_id("S.Res.412")[0:2] == ("sres", "412")


@pytest.mark.skipif(not os.path.exists("output/articles.json"), reason="no output yet")
def test_articles_schema_and_links():
    data = json.load(open("output/articles.json", "r", encoding="utf-8"))
    assert isinstance(data, list) and len(data) >= 1
    for item in data:
        for k in ("bill_id", "bill_title", "sponsor_bioguide_id", "bill_committee_ids", "article_content"):
            assert k in item
        assert isinstance(item["bill_committee_ids"], list)
        assert item["article_content"].startswith("## ")
        # congress.gov only
        assert all("https://www.congress.gov/" in (item["article_content"] or "") for _ in [0])
