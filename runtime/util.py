import json
import os
import re
import time
from typing import List, Dict

from google.cloud import bigquery
from google.cloud import dataplex_v1
from google.protobuf import struct_pb2
from google.protobuf import field_mask_pb2

from google import genai
from google.genai import types as genai_types


# ------------ BIGQUERY HELPERS ------------

def fetch_schema_and_samples(project: str, dataset: str, table: str, bq_location: str, sample_rows: int = 10):
    bq = bigquery.Client(project=project)
    tbl = bq.get_table(f"{project}.{dataset}.{table}")
    schema = [(f.name, f.field_type) for f in tbl.schema]

    job = bq.query(
        f"SELECT * FROM `{project}.{dataset}.{table}` LIMIT {sample_rows}",
        location=bq_location,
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

def classify_with_gemini(
    schema: List,
    samples: List[Dict],
    *,
    project: str,
    region: str,
    model_id: str,
    base_prompt: str,
) -> List[Dict]:
    """
    Use Gemini via google-genai to classify each column.

    Returns a normalized list:
      [{"column": ..., "sensitivity": ..., "category": ..., "reason": ...}, ...]
    for ALL columns in the schema (missing columns get sensible defaults).
    """
    if not project:
        raise RuntimeError("PROJECT_ID must be set")

    # Init client for Vertex AI
    client = genai.Client(
        vertexai=True,
        project=project,
        location=region,
        http_options=genai_types.HttpOptions(api_version="v1"),
    )

    columns = [n for n, _t in schema]
    schema_text = "\n".join([f"{n}: {_t}" for n, _t in schema])
    samples_text = json.dumps(samples[:3], default=str)

    # ✅ Use the formatted prompt, not the raw template
    prompt = base_prompt.format(
        columns_json=json.dumps(columns),
        n_columns=len(columns),
        schema_text=schema_text,
        samples_text=samples_text,
    )

    config = genai_types.GenerateContentConfig(
        temperature=0.0,
        max_output_tokens=2048,
        response_mime_type="application/json",
    )

    # 1st attempt
    resp = client.models.generate_content(
        model=model_id,
        contents=prompt,   # <-- was base_prompt before; this was a bug
        config=config,
    )
    text = (getattr(resp, "text", None) or "").strip()

    parsed = None

    # Up to 3 attempts to get *parsable* JSON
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
            fix_resp = client.models.generate_content(
                model=model_id,
                contents=fix_prompt,
                config=genai_types.GenerateContentConfig(
                    temperature=0.0,
                    max_output_tokens=2048,
                    response_mime_type="application/json",
                ),
            )
            text = (getattr(fix_resp, "text", None) or "").strip()

    # ---- Normalize structure: map by column name, fill defaults ----
    if isinstance(parsed, dict):
        parsed_list = (
            parsed.get("columns")
            or parsed.get("items")
            or parsed.get("data")
            or []
        )
    else:
        parsed_list = parsed

    if not isinstance(parsed_list, list):
        raise ValueError(f"Model output is not a list: {type(parsed_list)}")

    by_col: Dict[str, Dict] = {}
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

def attach_aspects_per_column(
    entry_name: str,
    classifications: List[Dict],
    *,
    project: str,
    aspect_location: str,
    aspect_type_id: str,):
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
        f"projects/{project}/locations/{aspect_location}/aspectTypes/{aspect_type_id}"
    )
    aspect_type_ref = f"{project}.{aspect_location}.{aspect_type_id}"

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