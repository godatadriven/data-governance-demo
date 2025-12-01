import os
import json
from util import (
    fetch_schema_and_samples,
    classify_with_gemini,
    lookup_entry_name_via_search,
    attach_aspects_per_column,
    clear_all_aspects,
    sync_policy_tags_from_classifications
)

# ------------ CONFIG ------------
PROJECT        = os.environ.get("PROJECT_ID")
REGION         = os.environ.get("REGION", "europe-west4")        # Vertex AI + Dataplex catalog region
BQ_LOCATION    = os.environ.get("BQ_LOCATION", "europe-west4")   # BigQuery dataset region
DATASET        = os.environ.get("DATASET_ID", "demo_governance")
TABLE          = os.environ.get("TABLE_ID", "customer_data")

ASPECT_LOCATION = os.environ.get("ASPECT_LOCATION", "europe-west4")
ASPECT_TYPE_ID  = os.environ.get("ASPECT_TYPE_ID", "column-classification")
MODEL_ID        = os.environ.get("MODEL_ID", "gemini-2.5-pro")   # available in europe-west4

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

# ------------ MAIN ------------

if __name__ == "__main__":
    if not PROJECT:
        raise RuntimeError("PROJECT_ID env var must be set")

    # 1) Read schema + samples
    schema, samples = fetch_schema_and_samples(PROJECT, DATASET, TABLE, bq_location=BQ_LOCATION)

    # 2) Classify with Gemini
    classes = classify_with_gemini(
        schema,
        samples,
        project=PROJECT,
        region=REGION,
        model_id=MODEL_ID,
        base_prompt=BASE_PROMPT,
    )
    print("Model classifications:")
    print(json.dumps(classes, indent=2))

    # 3) Resolve Dataplex entry
    entry_name = lookup_entry_name_via_search(PROJECT, DATASET, TABLE)
    print("Dataplex entry:", entry_name)

    # Optional, for reruns in a sandbox:
    clear_all_aspects(entry_name)

    # 4) Attach column-level aspects
    attach_aspects_per_column(entry_name, classes, project=PROJECT, aspect_location=ASPECT_LOCATION, aspect_type_id=ASPECT_TYPE_ID)
    print("✅ Column-level aspects attached via Dataplex Aspect Types.")

    # 5) Sync Gemini sensitivities → BigQuery policy tags (no hardcoded IDs)
    sync_policy_tags_from_classifications(
        project=PROJECT,
        dataset=DATASET,
        table=TABLE,
        classifications=classes,
        entry_name=entry_name,
        taxonomy_display_name="Sensitivity Levels",
    )
