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

# gov-bot can read the taxonomy
resource "google_data_catalog_taxonomy_iam_member" "sensitivity_fine_grained_reader_bot" {
  taxonomy = google_data_catalog_taxonomy.sensitivity.id
  role     = "roles/datacatalog.categoryFineGrainedReader"
  member   = "serviceAccount:${google_service_account.gov_bot.email}"
}

# # To simulate the admin role who can see the full data
# resource "google_data_catalog_taxonomy_iam_member" "sensitivity_fine_grained_reader_admin" {
#   taxonomy = google_data_catalog_taxonomy.sensitivity.id
#   role     = "roles/datacatalog.categoryFineGrainedReader"
#   member   = var.governance_admin
# }


# To simulate the analyst role who can query the dataset, but will see MASKED values on tagged columns
resource "google_bigquery_dataset_iam_member" "analyst_dataset_viewer" {
  dataset_id = google_bigquery_dataset.demo.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = var.analyst_principal
}

# Give the analyst masked access on the "restricted" policy
resource "google_bigquery_datapolicy_data_policy_iam_member" "analyst_restricted_masked" {
  project       = var.project_id
  location      = var.location
  data_policy_id = google_bigquery_datapolicy_data_policy.restricted_mask.data_policy_id

  role   = "roles/bigquerydatapolicy.maskedReader"  # check exact name in IAM role list
  member = var.analyst_principal
}

# Same for "internal"
resource "google_bigquery_datapolicy_data_policy_iam_member" "analyst_internal_masked" {
  project       = var.project_id
  location      = var.location
  data_policy_id = google_bigquery_datapolicy_data_policy.internal_mask.data_policy_id

  role   = "roles/bigquerydatapolicy.maskedReader"
  member = var.analyst_principal
}