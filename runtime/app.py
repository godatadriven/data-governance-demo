import json
import os
import re
import time
from typing import List, Dict

from google.cloud import bigquery
from google.cloud import dataplex_v1
from google.protobuf import struct_pb2
from google.protobuf import field_mask_pb2

from vertexai import init
from vertexai.generative_models import GenerativeModel, GenerationConfig

# ------------ CONFIG ------------
PROJECT        = os.environ.get("PROJECT_ID")
REGION         = os.environ.get("REGION", "europe-west4")        # Vertex AI + Dataplex catalog region
BQ_LOCATION    = os.environ.get("BQ_LOCATION", "europe-west4")   # BigQuery dataset region
DATASET        = os.environ.get("DATASET_ID", "demo_governance")
TABLE          = os.environ.get("TABLE_ID", "customer_data")

ASPECT_LOCATION = os.environ.get("ASPECT_LOCATION", "europe-west4")
ASPECT_TYPE_ID  = os.environ.get("ASPECT_TYPE_ID", "column-classification")
MODEL_ID        = os.environ.get("MODEL_ID", "gemini-2.5-pro")   # available in europe-west4

# ------------ BIGQUERY HELPERS ------------

def fetch_schema_and_samples(project: str, dataset: str, table: str, sample_rows: int = 10):
    bq = bigquery.Client(project=project)
    tbl = bq.get_table(f"{project}.{dataset}.{table}")
    schema = [(f.name, f.field_type) for f in tbl.schema]

    job = bq.query(
        f"SELECT * FROM `{project}.{dataset}.{table}` LIMIT {sample_rows}",
        location=BQ_LOCATION,
        job_config=bigquery.QueryJobConfig(use_query_cache=True),
    )
    rows = list(job.result())
    samples = [{k: row[k] for k in row.keys()} for row in rows]
    return schema, samples

def _bq_linked_resource(project: str, dataset: str, table: str) -> str:
    return f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}/tables/{table}"

# ------------ GEMINI CLASSIFIER ------------

def _try_parse_json(text: str):
    s = (text or "").strip()
    if not s:
        raise ValueError("empty")

    # Strip code fences if the model accidentally emits them
    if s.startswith("```"):
        s = s.lstrip("`")
        if "\n" in s:
            s = s.split("\n", 1)[1]
        if s.endswith("```"):
            s = s[:-3]

    # Very small fix for dangling quotes at end of string
    s = re.sub(r'":\s*"([^"\n]*?)\s*$', r'": "\1"', s)
    return json.loads(s)

def classify_with_gemini(schema: List, samples: List[Dict]) -> List[Dict]:
    """
    Call Gemini to classify each column.
    Be tolerant of imperfect model output:
      - parse JSON (with a couple of retry/fix attempts),
      - map by column name,
      - fill defaults for any missing columns.
    """
    if not PROJECT:
        raise RuntimeError("PROJECT_ID must be set")

    init(project=PROJECT, location=REGION)
    model = GenerativeModel(MODEL_ID)

    columns = [n for n, _t in schema]
    schema_text = "\n".join([f"{n}: {_t}" for n, _t in schema])
    samples_text = json.dumps(samples[:3], default=str)

    base_prompt = f"""
You are a data governance assistant.

Output a JSON array with EXACTLY these {len(columns)} items (one per column, same order):
{json.dumps(columns)}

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

    # Prefer strict JSON schema if available
    try:
        from vertexai.generative_models import ResponseSchema
        response_schema = ResponseSchema(
            type="ARRAY",
            items=ResponseSchema(
                type="OBJECT",
                properties={
                    "column": ResponseSchema(type="STRING"),
                    "sensitivity": ResponseSchema(type="STRING"),
                    "category": ResponseSchema(type="STRING"),
                    "reason": ResponseSchema(type="STRING"),
                },
                required=["column", "sensitivity", "category"],
            ),
        )
        gen_cfg = GenerationConfig(
            temperature=0.0,
            max_output_tokens=2048,
            response_mime_type="application/json",
            response_schema=response_schema,
        )
    except Exception:
        gen_cfg = GenerationConfig(
            temperature=0.0,
            max_output_tokens=2048,
            response_mime_type="application/json",
        )

    resp = model.generate_content(base_prompt, generation_config=gen_cfg)
    text = (getattr(resp, "text", None) or "").strip()

    parsed = None

    # up to 3 attempts to get *parsable* JSON
    for attempt in range(3):
        try:
            parsed = _try_parse_json(text)
            break
        except Exception:
            if attempt == 2:
                print("---- RAW MODEL TEXT (final) ----")
                print(text)
                print("--------------------------------")
                raise
            fix_prompt = f"""
Fix the following so it is STRICT valid JSON array per the spec above.
Return ONLY the corrected JSON array.

Broken content:
{text}
"""
            time.sleep(0.4)
            fix_resp = model.generate_content(
                fix_prompt,
                generation_config=GenerationConfig(
                    temperature=0.0,
                    max_output_tokens=2048,
                    response_mime_type="application/json",
                ),
            )
            text = (getattr(fix_resp, "text", None) or "").strip()

    # ---- Normalize structure: map by column name, fill defaults ----
    if isinstance(parsed, dict):
        # sometimes the model might return an object with a key like "columns"
        parsed_list = parsed.get("columns") or parsed.get("items") or []
    else:
        parsed_list = parsed

    if not isinstance(parsed_list, list):
        raise ValueError(f"Model output is not a list: {type(parsed_list)}")

    by_col = {}
    for item in parsed_list:
        if isinstance(item, dict) and "column" in item:
            col_name = str(item["column"])
            by_col[col_name] = item

    normalized: List[Dict] = []
    for col in columns:
        src = by_col.get(col, {})
        normalized.append(
            {
                "column": col,
                "sensitivity": src.get("sensitivity", "internal"),
                "category": src.get("category", "Other"),
                "reason": src.get("reason", ""),
            }
        )

    return normalized

# ------------ DATAPLEX HELPERS (ASPECTS) ------------

def lookup_entry_name_via_search(project: str, dataset: str, table: str) -> str:
    """
    Resolve the Dataplex Catalog entry name for a BigQuery table via search.

    Uses fully_qualified_name = "bigquery:project.dataset.table".
    Returns the entry resource name string.
    """
    client = dataplex_v1.CatalogServiceClient()
    fqn = f"bigquery:{project}.{dataset}.{table}"

    request = dataplex_v1.SearchEntriesRequest(
        name=f"projects/{project}/locations/global",
        scope=f"projects/{project}",
        query=f'fully_qualified_name="{fqn}"',
        page_size=10,
    )

    results = list(client.search_entries(request=request))
    if not results:
        raise RuntimeError(f"No Dataplex entry found for FQN={fqn}")

    res = results[0]

    # Different client versions: either `dataplex_entry` or `entry`
    entry_obj = getattr(res, "dataplex_entry", None) or getattr(res, "entry", None)
    if entry_obj is None:
        raise RuntimeError(
            "SearchEntriesResult does not expose 'dataplex_entry' or 'entry'. "
            f"Got: {res!r}"
        )

    entry_name = entry_obj if isinstance(entry_obj, str) else entry_obj.name
    print(f"Search found entry: {entry_name}")
    return entry_name

def clear_all_aspects(entry_name: str):
    """
    Remove ALL Dataplex aspects from this entry.

    This is a "hard reset" for a sandbox demo:
      - All custom aspects (like column-classification) are removed.
      - Built-in aspects (schema, storage, etc.) will be repopulated
        by Dataplex discovery over time.

    Use this before re-running the AI classifier if you want a clean slate.
    """
    client = dataplex_v1.CatalogServiceClient()

    # We send an Entry with only name + empty aspects
    entry = dataplex_v1.Entry(
        name=entry_name,
        aspects={},  # nothing retained
    )

    req = dataplex_v1.UpdateEntryRequest(
        entry=entry,
        update_mask=field_mask_pb2.FieldMask(paths=["aspects"]),
        # delete_missing_aspects=True means:
        #   "any aspects not present in entry.aspects should be removed"
        delete_missing_aspects=True,
    )

    client.update_entry(request=req)
    print("✔ All aspects on this entry have been cleared.")

def attach_aspects_per_column(entry_name: str, classifications: List[Dict]):
    """
    Attach ONE Dataplex Aspect per column using column-level paths.

    Uses Dataplex CatalogService.UpdateEntry with:
      - aspects = { <aspect_key>: Aspect(...) }
      - aspect_keys = [<aspect_key>]
      - update_mask = ["aspects"]

    We do this per column, so each request only touches a single aspect and
    cannot introduce duplicates.
    """
    client = dataplex_v1.CatalogServiceClient()

    aspect_type_name = (
        f"projects/{PROJECT}/locations/{ASPECT_LOCATION}/aspectTypes/{ASPECT_TYPE_ID}"
    )
    aspect_type_ref = f"{PROJECT}.{ASPECT_LOCATION}.{ASPECT_TYPE_ID}"

    for c in classifications:
        col = c["column"]
        path = f"Schema.{col}"  # column-scoped path
        aspect_key = f"{aspect_type_ref}@{path}"

        data = struct_pb2.Struct()
        data.update(
            {
                "category":    c.get("category", "Other"),
                "sensitivity": c.get("sensitivity", "internal"),
                "reason":      c.get("reason", ""),
            }
        )

        # Build a partial Entry with ONLY this aspect
        entry_partial = dataplex_v1.Entry(
            name=entry_name,
            aspects={
                aspect_key: dataplex_v1.Aspect(
                    aspect_type=aspect_type_name,
                    data=data,
                )
            },
        )

        update_mask = field_mask_pb2.FieldMask(paths=["aspects"])

        req = dataplex_v1.UpdateEntryRequest(
            entry=entry_partial,
            update_mask=update_mask,
            aspect_keys=[aspect_key],   # we are only touching this one aspect
            # delete_missing_aspects=False (default) so other aspects stay as-is
        )

        resp = client.update_entry(request=req)
        print(f"✔ Updated aspect for column={col} (path={path})")

    print(
        "Updated column-level aspects for:",
        ", ".join(c["column"] for c in classifications),
    )

# ------------ MAIN ------------

if __name__ == "__main__":
    if not PROJECT:
        raise RuntimeError("PROJECT_ID env var must be set")

    # 1) Read schema + samples
    schema, samples = fetch_schema_and_samples(PROJECT, DATASET, TABLE)

    # 2) Classify with Gemini
    classes = classify_with_gemini(schema, samples)
    print("Model classifications:")
    print(json.dumps(classes, indent=2))

    # 3) Resolve Dataplex entry
    entry_name = lookup_entry_name_via_search(PROJECT, DATASET, TABLE)
    print("Dataplex entry:", entry_name)

    # Optional, for reruns in a sandbox:
    clear_all_aspects(entry_name)

    # 4) Attach column-level aspects
    attach_aspects_per_column(entry_name, classes)
    print("✅ Column-level aspects attached via Dataplex Aspect Types.")