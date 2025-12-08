locals {
  apis = [
    "aiplatform.googleapis.com",
    "bigquery.googleapis.com",
    "datacatalog.googleapis.com",
    "dataplex.googleapis.com",
    "dlp.googleapis.com",
    "run.googleapis.com",
    "iam.googleapis.com",
    "serviceusage.googleapis.com",
    "bigquerydatapolicy.googleapis.com"
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  project            = var.project_id
  service            = each.key
  disable_on_destroy = false
}