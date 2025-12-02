variable "project_id" {
  description = "GCP Project ID (set via TF_VAR_project_id)"
  type        = string
}
variable "region"     { default = "europe-west4" }
variable "location"   { default = "europe-west4" } # BigQuery location
variable "dataset_id" { default = "demo_governance" }
variable "table_id"   { default = "customer_data" }
variable "service_name" { default = "gov-bot" }

variable "governance_admin" {
  description = "Principal that can see the full data in the dataset. e.g. user:admin@example.com"
  type        = string
  default     = null
}
variable "analyst_principal" {
  description = "Principal that can see the masked data in the dataset. e.g. user:analyst@example.com"
  type        = string
  default     = null
}
