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