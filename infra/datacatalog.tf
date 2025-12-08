# Sensitivity taxonomy (policy tags)
resource "google_data_catalog_taxonomy" "sensitivity" {
  project      = var.project_id
  region       = var.region
  display_name = "Sensitivity Levels"
  description  = "Governance taxonomy for sensitivity"
}

resource "google_data_catalog_policy_tag" "restricted" {
  taxonomy     = google_data_catalog_taxonomy.sensitivity.id
  display_name = "restricted"
  description  = "Restricted (PII/confidential)"
}

resource "google_data_catalog_policy_tag" "internal" {
  taxonomy     = google_data_catalog_taxonomy.sensitivity.id
  display_name = "internal"
  description  = "Internal only"
}

resource "google_data_catalog_policy_tag" "public" {
  taxonomy     = google_data_catalog_taxonomy.sensitivity.id
  display_name = "public"
  description  = "Safe for broad sharing"
}

# -------------------------------
# Data masking policies bound to policy tags
# -------------------------------
# These make the tags DO something in BigQuery: they control how data is
# masked for users who do not have access to the policy tag.

# Mask all "restricted" data with a type-appropriate default value
# (**** for strings, 0 for numbers, etc).
resource "google_bigquery_datapolicy_data_policy" "restricted_mask" {
  project        = var.project_id
  location       = var.location          # BigQuery region, e.g. "europe-west4"
  data_policy_id = "restricted_mask_policy"

  data_policy_type = "DATA_MASKING_POLICY"
  policy_tag       = google_data_catalog_policy_tag.restricted.name

  data_masking_policy {
    predefined_expression = "DEFAULT_MASKING_VALUE"
  }
}

# Example: for "internal" you might just hash the value instead of fully hiding it.
# Comment this out if you want internal fields to be fully visible.
resource "google_bigquery_datapolicy_data_policy" "internal_mask" {
  project        = var.project_id
  location       = var.location
  data_policy_id = "internal_mask_policy"

  data_policy_type = "DATA_MASKING_POLICY"
  policy_tag       = google_data_catalog_policy_tag.internal.name

  data_masking_policy {
    # Other options: ALWAYS_NULL, SHA256, EMAIL_MASK, LAST_FOUR_CHARACTERS, ...
    predefined_expression = "DEFAULT_MASKING_VALUE"
  }
}

# Descriptive/business tag template (for AI suggestions)
resource "google_dataplex_aspect_type" "column_classification" {
  aspect_type_id = "column-classification"
  location       = var.region
  display_name   = "Column Classification (AI)"
  description    = "AI-driven column classification"

  metadata_template = <<EOF
{
  "name": "ColumnClassification",
  "type": "record",
  "recordFields": [
    {
      "index": 1,
      "name": "category",
      "type": "string",
      "annotations": {
        "displayName": "Category",
        "description": "PII, Financial, Demographic, Transactional, Other"
      }
    },
    {
      "index": 2,
      "name": "sensitivity",
      "type": "string",
      "annotations": {
        "displayName": "Sensitivity",
        "description": "public, internal, restricted"
      }
    },
    {
      "index": 3,
      "name": "reason",
      "type": "string",
      "annotations": {
        "displayName": "Reason",
        "description": "Short rationale"
      }
    }
  ]
}
EOF
  depends_on = [google_project_service.apis]
}