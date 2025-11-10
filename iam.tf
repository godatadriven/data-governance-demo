resource "google_service_account" "gov_bot" {
  account_id   = var.service_name
  display_name = "Governance Bot"
}

# BigQuery read schema/sample
resource "google_project_iam_member" "bq_viewer" {
  project = var.project_id
  role    = "roles/bigquery.dataViewer"
  member  = "serviceAccount:${google_service_account.gov_bot.email}"
}

resource "google_project_iam_member" "bq_meta" {
  project = var.project_id
  role    = "roles/bigquery.metadataViewer"
  member  = "serviceAccount:${google_service_account.gov_bot.email}"
}

# Vertex AI invocation
resource "google_project_iam_member" "aiplatform_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.gov_bot.email}"
}

# Dataplex / Catalog read
resource "google_project_iam_member" "dataplex_viewer" {
  project = var.project_id
  role    = "roles/dataplex.viewer"
  member  = "serviceAccount:${google_service_account.gov_bot.email}"
}

# (Optional) if you also want to set policy tags programmatically at runtime:
resource "google_project_iam_member" "catalog_editor" {
  project = var.project_id
  role    = "roles/datacatalog.admin"
  member  = "serviceAccount:${google_service_account.gov_bot.email}"
}