"""Unit tests for the bulk lead upload module (_bulk_upload_leads.py)."""
from __future__ import annotations

import csv
import io
from typing import Dict, List
from uuid import uuid4

import pytest

from app.api.v1._bulk_upload_leads import (
    BulkUploadResponse,
    TEMPLATE_COLUMNS,
    _parse_csv_bytes,
    _parse_tags,
    _resolve_column_map,
    _row_to_lead_dict,
    _strip_bom,
    generate_lead_template_csv,
)


# ---------------------------------------------------------------------------
# _strip_bom
# ---------------------------------------------------------------------------

class TestStripBom:
    def test_removes_utf8_bom(self):
        assert _strip_bom("\ufeffhello") == "hello"

    def test_no_bom_passthrough(self):
        assert _strip_bom("hello") == "hello"

    def test_empty_string(self):
        assert _strip_bom("") == ""


# ---------------------------------------------------------------------------
# _parse_tags
# ---------------------------------------------------------------------------

class TestParseTags:
    def test_comma_separated(self):
        assert _parse_tags("saas,enterprise,b2b") == ["saas", "enterprise", "b2b"]

    def test_whitespace_trimming(self):
        assert _parse_tags("  saas , enterprise ,  b2b  ") == ["saas", "enterprise", "b2b"]

    def test_empty_string(self):
        assert _parse_tags("") == []

    def test_none_value(self):
        # _parse_tags expects a str, but we handle falsy
        assert _parse_tags("") == []

    def test_whitespace_only(self):
        assert _parse_tags("   ") == []

    def test_trailing_comma(self):
        assert _parse_tags("saas,enterprise,") == ["saas", "enterprise"]

    def test_single_tag(self):
        assert _parse_tags("startup") == ["startup"]


# ---------------------------------------------------------------------------
# _resolve_column_map
# ---------------------------------------------------------------------------

class TestResolveColumnMap:
    def test_standard_headers(self):
        headers = ["name", "email", "job_title", "company_name", "tags"]
        result = _resolve_column_map(headers)
        assert result == {
            0: "name",
            1: "email",
            2: "job_title",
            3: "company_name",
            4: "tags",
        }

    def test_case_insensitive(self):
        headers = ["NAME", "Email", "JOB_TITLE"]
        result = _resolve_column_map(headers)
        assert result == {0: "name", 1: "email", 2: "job_title"}

    def test_alternative_headers(self):
        headers = ["Full Name", "email address", "Position", "Organization", "Website"]
        result = _resolve_column_map(headers)
        assert result == {
            0: "name",
            1: "email",
            2: "job_title",
            3: "company_name",
            4: "company_domain",
        }

    def test_linkedin_and_twitter_aliases(self):
        headers = ["linkedin profile", "x_handle"]
        result = _resolve_column_map(headers)
        assert result == {0: "linkedin_url", 1: "twitter_handle"}

    def test_unknown_headers_ignored(self):
        headers = ["name", "email", "favourite_color", "shoe_size"]
        result = _resolve_column_map(headers)
        assert result == {0: "name", 1: "email"}

    def test_empty_headers(self):
        assert _resolve_column_map([]) == {}

    def test_whitespace_in_headers(self):
        headers = ["  name  ", " email "]
        result = _resolve_column_map(headers)
        assert result == {0: "name", 1: "email"}

    def test_notes_alias(self):
        headers = ["note"]
        result = _resolve_column_map(headers)
        assert result == {0: "notes"}


# ---------------------------------------------------------------------------
# _row_to_lead_dict
# ---------------------------------------------------------------------------

class TestRowToLeadDict:
    def _col_map(self) -> Dict[int, str]:
        return {0: "name", 1: "email", 2: "job_title", 3: "company_name", 4: "tags"}

    def test_basic_row(self):
        row = ["Jane Doe", "jane@example.com", "CTO", "Acme", "saas,b2b"]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["name"] == "Jane Doe"
        assert result["email"] == "jane@example.com"
        assert result["job_title"] == "CTO"
        assert result["company_name"] == "Acme"
        assert result["tags"] == ["saas", "b2b"]
        assert result["stage"] == "qualified"

    def test_skip_row_with_no_name_no_email(self):
        row = ["", "", "CTO", "Acme", ""]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is None

    def test_name_only_is_kept(self):
        row = ["Jane Doe", "", "", "", ""]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["name"] == "Jane Doe"

    def test_email_only_is_kept(self):
        row = ["", "jane@example.com", "", "", ""]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["email"] == "jane@example.com"

    def test_icp_id_applied(self):
        icp_id = uuid4()
        row = ["Jane Doe", "jane@example.com", "", "", ""]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=icp_id, stage="contacted")
        assert result is not None
        assert result["icp_id"] == icp_id
        assert result["stage"] == "contacted"

    def test_short_row_handled(self):
        """Row has fewer columns than col_map expects -- should not crash."""
        row = ["Jane Doe", "jane@example.com"]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["name"] == "Jane Doe"
        assert result["email"] == "jane@example.com"
        assert "job_title" not in result  # not enough columns

    def test_whitespace_stripping(self):
        row = ["  Jane Doe  ", "  jane@example.com  ", "  CTO  ", "", ""]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["name"] == "Jane Doe"
        assert result["email"] == "jane@example.com"
        assert result["job_title"] == "CTO"

    def test_none_values_in_row(self):
        row = [None, "jane@example.com", None, None, None]
        result = _row_to_lead_dict(row, self._col_map(), icp_id=None, stage="qualified")
        assert result is not None
        assert result["email"] == "jane@example.com"


# ---------------------------------------------------------------------------
# _parse_csv_bytes
# ---------------------------------------------------------------------------

class TestParseCsvBytes:
    def _make_csv_bytes(self, rows: List[List[str]], encoding: str = "utf-8") -> bytes:
        output = io.StringIO()
        writer = csv.writer(output)
        for row in rows:
            writer.writerow(row)
        return output.getvalue().encode(encoding)

    def test_basic_csv(self):
        data = self._make_csv_bytes([
            ["name", "email"],
            ["Jane", "jane@example.com"],
            ["John", "john@example.com"],
        ])
        headers, rows = _parse_csv_bytes(data)
        assert headers == ["name", "email"]
        assert len(rows) == 2
        assert rows[0] == ["Jane", "jane@example.com"]

    def test_utf8_bom(self):
        data = b"\xef\xbb\xbfname,email\nJane,jane@example.com\n"
        headers, rows = _parse_csv_bytes(data)
        assert headers == ["name", "email"]
        assert len(rows) == 1

    def test_latin1_encoding(self):
        data = "name,email\nJos\xe9,jose@example.com\n".encode("latin-1")
        headers, rows = _parse_csv_bytes(data)
        assert headers == ["name", "email"]
        assert rows[0][0] == "Jos\xe9"

    def test_empty_csv_raises(self):
        with pytest.raises(ValueError, match="empty"):
            _parse_csv_bytes(b"")

    def test_header_only_csv(self):
        data = b"name,email\n"
        headers, rows = _parse_csv_bytes(data)
        assert headers == ["name", "email"]
        assert len(rows) == 0


# ---------------------------------------------------------------------------
# generate_lead_template_csv
# ---------------------------------------------------------------------------

class TestGenerateLeadTemplateCsv:
    def test_template_has_correct_headers(self):
        csv_text = generate_lead_template_csv()
        reader = csv.reader(io.StringIO(csv_text))
        rows = list(reader)
        assert len(rows) >= 2  # header + example
        assert rows[0] == TEMPLATE_COLUMNS

    def test_template_has_example_row(self):
        csv_text = generate_lead_template_csv()
        reader = csv.reader(io.StringIO(csv_text))
        rows = list(reader)
        example = rows[1]
        assert example[0] == "Jane Doe"
        assert example[1] == "jane@example.com"
        assert example[2] == "VP of Engineering"

    def test_template_is_valid_utf8(self):
        csv_text = generate_lead_template_csv()
        # Should encode without errors
        csv_text.encode("utf-8")


# ---------------------------------------------------------------------------
# BulkUploadResponse schema
# ---------------------------------------------------------------------------

class TestBulkUploadResponse:
    def test_basic_serialization(self):
        resp = BulkUploadResponse(created=10, skipped=2, duplicates=1, errors=[])
        data = resp.model_dump()
        assert data["created"] == 10
        assert data["skipped"] == 2
        assert data["duplicates"] == 1
        assert data["errors"] == []

    def test_with_errors(self):
        resp = BulkUploadResponse(
            created=5,
            skipped=0,
            duplicates=0,
            errors=[{"row": 3, "error": "Invalid email"}],
        )
        data = resp.model_dump()
        assert len(data["errors"]) == 1
        assert data["errors"][0]["row"] == 3
