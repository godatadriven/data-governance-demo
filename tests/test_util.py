import json
from types import SimpleNamespace

import pytest

import runtime.util as util
from runtime.util import (
    classify_with_gemini,
    lookup_entry_name_via_search,
    clear_all_aspects,
    attach_aspects_per_column,
    fetch_schema_and_samples,
)

BASE_PROMPT = """
You are a data governance assistant.

Output a JSON array with EXACTLY these {n_columns} items (one per column, same order):
{columns_json}

Each item must be an object with keys:
- column (must match one of the names above),
- sensitivity: one of ["public","internal","restricted"],
- category: one of ["PII","Financial","Demographic","Transactional","Other"],
- reason: short string.

Return ONLY the JSON array. No prose. No code fences.

Schema:
{schema_text}

Sample rows (first 3):
{samples_text}
"""


# -------------------------------------------------------------------
# Helpers / Fixtures
# -------------------------------------------------------------------

@pytest.fixture
def simple_schema_and_samples():
    schema = [("user_id", "INT64"), ("email", "STRING")]
    samples = [
        {"user_id": 1, "email": "a@example.com"},
        {"user_id": 2, "email": "b@example.com"},
    ]
    return schema, samples


class FakeGenAIModels:
    def __init__(self, responses):
        """
        responses: list of text payloads returned on each generate_content call
        """
        self._responses = list(responses)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(
            {
                "model": model,
                "contents": contents,
                "config": config,
            }
        )
        if len(self._responses) == 1:
            text = self._responses[0]
        else:
            text = self._responses.pop(0)
        return SimpleNamespace(text=text)


class FakeGenAIClient:
    def __init__(self, responses):
        self.models = FakeGenAIModels(responses)


class FakeSearchEntriesResult:
    def __init__(self, entry_name):
        # mimics Dataplex SearchEntriesResult with dataplex_entry.name
        self.dataplex_entry = SimpleNamespace(name=entry_name)


class FakeDataplexClient:
    def __init__(self, search_results=None):
        self._search_results = search_results or []
        self.search_calls = []
        self.update_calls = []

    # For lookup_entry_name_via_search
    def search_entries(self, request):
        self.search_calls.append(request)
        return list(self._search_results)

    # For clear_all_aspects & attach_aspects_per_column
    def update_entry(self, request):
        self.update_calls.append(request)
        return SimpleNamespace()  # fake response


class FakeBQRow(dict):
    def keys(self):
        return super().keys()


class FakeBQJob:
    def __init__(self, rows):
        self._rows = rows

    def result(self):
        return self._rows


class FakeBQClient:
    def __init__(self, schema_fields, rows):
        """
        schema_fields: list of (name, type)
        rows: list of dicts
        """
        self._schema_fields = schema_fields
        self._rows = [FakeBQRow(r) for r in rows]
        self.get_table_calls = []
        self.query_calls = []

    def get_table(self, table_id):
        self.get_table_calls.append(table_id)
        schema_objs = [SimpleNamespace(name=n, field_type=t) for n, t in self._schema_fields]
        return SimpleNamespace(schema=schema_objs)

    def query(self, sql, location=None, job_config=None):
        self.query_calls.append(
            {
                "sql": sql,
                "location": location,
                "job_config": job_config,
            }
        )
        return FakeBQJob(self._rows)


# -------------------------------------------------------------------
# classify_with_gemini
# -------------------------------------------------------------------

def test_classify_with_gemini_happy_path(simple_schema_and_samples, monkeypatch):
    schema, samples = simple_schema_and_samples

    response_json = json.dumps(
        [
            {
                "column": "user_id",
                "sensitivity": "restricted",
                "category": "PII",
                "reason": "Identifier",
            },
            {
                "column": "email",
                "sensitivity": "restricted",
                "category": "PII",
                "reason": "Email",
            },
        ]
    )
    fake_client = FakeGenAIClient([response_json])

    # monkeypatch google.genai.Client used inside util.classify_with_gemini
    def fake_genai_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util, "genai", SimpleNamespace(
        Client=fake_genai_client_ctor,
        types=util.genai_types,  # reuse real types for GenerateContentConfig
    ))

    classes = classify_with_gemini(
        schema,
        samples,
        project="my-proj",
        region="europe-west4",
        model_id="gemini-2.5-pro",
        base_prompt=BASE_PROMPT,
    )

    assert len(classes) == 2
    by_col = {c["column"]: c for c in classes}
    assert by_col["user_id"]["category"] == "PII"
    assert by_col["email"]["sensitivity"] == "restricted"
    assert by_col["email"]["reason"] == "Email"


def test_classify_with_gemini_missing_column_gets_defaults(simple_schema_and_samples, monkeypatch):
    schema, samples = simple_schema_and_samples

    # Model only returns user_id; email should be filled with defaults
    response_json = json.dumps(
        [
            {
                "column": "user_id",
                "sensitivity": "restricted",
                "category": "PII",
                "reason": "Identifier",
            }
        ]
    )
    fake_client = FakeGenAIClient([response_json])

    def fake_genai_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util, "genai", SimpleNamespace(
        Client=fake_genai_client_ctor,
        types=util.genai_types,
    ))

    classes = classify_with_gemini(
        schema,
        samples,
        project="my-proj",
        region="europe-west4",
        model_id="gemini-2.5-pro",
        base_prompt=BASE_PROMPT,
    )

    assert len(classes) == 2
    by_col = {c["column"]: c for c in classes}

    assert by_col["user_id"]["category"] == "PII"
    # defaults for email
    assert by_col["email"]["sensitivity"] == "internal"
    assert by_col["email"]["category"] == "Other"
    assert by_col["email"]["reason"] == ""


def test_classify_with_gemini_requires_project(simple_schema_and_samples, monkeypatch):
    schema, samples = simple_schema_and_samples

    fake_client = FakeGenAIClient(["[]"])

    def fake_genai_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util, "genai", SimpleNamespace(
        Client=fake_genai_client_ctor,
        types=util.genai_types,
    ))

    with pytest.raises(RuntimeError):
        classify_with_gemini(
            schema,
            samples,
            project="",  # missing
            region="europe-west4",
            model_id="gemini-2.5-pro",
            base_prompt=BASE_PROMPT,
        )


# -------------------------------------------------------------------
# lookup_entry_name_via_search
# -------------------------------------------------------------------

def test_lookup_entry_name_via_search_success(monkeypatch):
    fake_name = (
        "projects/123/locations/europe-west4/entryGroups/@bigquery/"
        "entries/bigquery.googleapis.com/projects/p/datasets/ds/tables/t"
    )
    fake_client = FakeDataplexClient(
        search_results=[FakeSearchEntriesResult(fake_name)]
    )

    def fake_catalog_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util.dataplex_v1, "CatalogServiceClient", fake_catalog_client_ctor)

    entry_name = lookup_entry_name_via_search("p", "ds", "t")

    assert entry_name == fake_name
    assert len(fake_client.search_calls) == 1

    req = fake_client.search_calls[0]
    assert req.name == "projects/p/locations/global"
    assert req.scope == "projects/p"
    assert 'fully_qualified_name="bigquery:p.ds.t"' in req.query


def test_lookup_entry_name_via_search_no_results_raises(monkeypatch):
    fake_client = FakeDataplexClient(search_results=[])

    def fake_catalog_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util.dataplex_v1, "CatalogServiceClient", fake_catalog_client_ctor)

    with pytest.raises(RuntimeError):
        lookup_entry_name_via_search("p", "ds", "t")


# -------------------------------------------------------------------
# clear_all_aspects
# -------------------------------------------------------------------

def test_clear_all_aspects_clears_everything(monkeypatch):
    fake_client = FakeDataplexClient()
    entry_name = (
        "projects/123/locations/europe-west4/entryGroups/@bigquery/"
        "entries/bigquery.googleapis.com/projects/p/datasets/ds/tables/t"
    )

    def fake_catalog_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util.dataplex_v1, "CatalogServiceClient", fake_catalog_client_ctor)

    clear_all_aspects(entry_name)

    assert len(fake_client.update_calls) == 1
    req = fake_client.update_calls[0]

    assert req.entry.name == entry_name
    assert req.entry.aspects == {}
    assert req.delete_missing_aspects is True
    assert "aspects" in req.update_mask.paths


# -------------------------------------------------------------------
# attach_aspects_per_column
# -------------------------------------------------------------------

def test_attach_aspects_per_column_updates_each_column(monkeypatch):
    fake_client = FakeDataplexClient()

    def fake_catalog_client_ctor(*args, **kwargs):
        return fake_client

    monkeypatch.setattr(util.dataplex_v1, "CatalogServiceClient", fake_catalog_client_ctor)

    entry_name = (
        "projects/123/locations/europe-west4/entryGroups/@bigquery/"
        "entries/bigquery.googleapis.com/projects/p/datasets/ds/tables/t"
    )
    classifications = [
        {"column": "user_id", "category": "PII", "sensitivity": "restricted", "reason": "ID"},
        {"column": "email", "category": "PII", "sensitivity": "restricted", "reason": "Email"},
    ]

    attach_aspects_per_column(
        entry_name,
        classifications,
        project="p",
        aspect_location="europe-west4",
        aspect_type_id="column-classification",
    )

    assert len(fake_client.update_calls) == 2

    aspect_keys = []
    for req in fake_client.update_calls:
        assert req.entry.name == entry_name
        assert len(req.entry.aspects) == 1

        key = next(iter(req.entry.aspects.keys()))
        aspect_keys.append(key)

        assert req.aspect_keys == [key]
        assert "aspects" in req.update_mask.paths

    assert any(key.endswith("@Schema.user_id") for key in aspect_keys)
    assert any(key.endswith("@Schema.email") for key in aspect_keys)


# -------------------------------------------------------------------
# fetch_schema_and_samples
# -------------------------------------------------------------------

def test_fetch_schema_and_samples_uses_fake_bigquery(monkeypatch):
    schema_fields = [("user_id", "INT64"), ("email", "STRING")]
    rows = [
        {"user_id": 1, "email": "a@example.com"},
        {"user_id": 2, "email": "b@example.com"},
    ]

    fake_bq = FakeBQClient(schema_fields, rows)

    def fake_bq_client_ctor(project=None):
        return fake_bq

    monkeypatch.setattr(util.bigquery, "Client", fake_bq_client_ctor)

    schema, samples = fetch_schema_and_samples(
        project="my-proj",
        dataset="ds",
        table="tbl",
        bq_location="europe-west4",
        sample_rows=2,
    )

    assert schema == [("user_id", "INT64"), ("email", "STRING")]
    assert samples == rows

    assert fake_bq.get_table_calls == ["my-proj.ds.tbl"]
    assert len(fake_bq.query_calls) == 1
    call = fake_bq.query_calls[0]
    assert "FROM `my-proj.ds.tbl`" in call["sql"]
    assert call["location"] == "europe-west4"