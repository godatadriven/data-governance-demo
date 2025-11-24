variable "project_id" {
  description = "GCP Project ID (set via TF_VAR_project_id)"
  type        = string
}
variable "region"     { default = "europe-west4" }
variable "location"   { default = "europe-west4" } # Data Catalog/BigQuery location
variable "dataset_id" { default = "demo_governance" }
variable "table_id"   { default = "customer_data" }
variable "service_name" { default = "gov-bot" }