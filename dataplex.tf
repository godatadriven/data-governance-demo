resource "google_dataplex_lake" "lake" {
  name         = "governance-lake"
  location     = var.region
  display_name = "Governance Lake"
  depends_on = [google_project_service.apis]
}

resource "google_dataplex_zone" "bq_zone" {
  name         = "bq-zone"
  location     = var.region
  lake         = google_dataplex_lake.lake.name
  type         = "CURATED"

  resource_spec {
    location_type = "SINGLE_REGION"
  }

  discovery_spec {
    enabled = true
  }
}

resource "google_dataplex_asset" "bq_asset" {
  name         = "customer-asset"
  location     = var.region
  lake         = google_dataplex_lake.lake.name
  dataplex_zone = google_dataplex_zone.bq_zone.name

  discovery_spec {
    enabled = true
  }

  resource_spec {
    name = "projects/${var.project_id}/datasets/${var.dataset_id}"
    type = "BIGQUERY_DATASET"
  }

  depends_on = [
    google_project_service.apis,
    google_bigquery_dataset.demo
  ]
}