resource "google_bigquery_dataset" "demo" {
  project     = var.project_id
  dataset_id  = var.dataset_id
  location    = var.location
  description = "Demo dataset for AI-augmented governance"
}