# Google Cloud Data Governance Demo — Dataplex Aspect Types + Gemini

This repository contains a demo showing:

- How to provision a set of minimal Google Cloud data governance resources using Terraform
- How to read a table schema and ask Gemini for auto-classification
- How to attach the Gemini-classified column-level metadata to BigQuery tables using Dataplex Aspect Types
- How to attached BigQuery policy tags with data masking rules


## Repository Structure

- `infra/`: Terraform for APIs, BigQuery dataset, Dataplex lake/zone/asset, Data Catalog taxonomy & aspect types, service account + IAM
- `runtime/`:
  - `app.py` — main workflow: classify → lookup entry → clear existing aspects → attach new aspects
  - `util.py` — shared BigQuery, Gemini, and Dataplex helpers
  - `pyproject.toml` and `uv.lock` — Python environment management
  
## Prerequisites

- Python 3.11+
- Terraform 1.5+
- Google Cloud project with:
  - Vertex AI API enabled
  - Dataplex API enabled
  - BigQuery API enabled

Required IAM roles:

- roles/dataplex.admin
- roles/aiplatform.user
- roles/bigquery.dataViewer

## 1. Deploy Dataplex Infrastructure
First authentic with
```
gcloud auth application-default login
```
Run from the `infra` directory:
```bash
export TF_VAR_project_id="<your-project-id>"
# If you have only one account,
# set only the variable governance_admin or analyst principal,
# and comment out the irrelevant permissions in iam.tf
export TF_VAR_governance_admin="user:admin@example.com"
export TF_VAR_analyst_principal="user:anaylst@example.com"
terraform init
terraform plan
terraform apply
```
Terraform provisions:

- Dataplex lake + zone
- BigQuery asset registration
- Aspect Type: column-classification

Note that it might take a few minutes for the resources to be fully provisioned.

Go to the BigQuery console in Google Cloud and create this synthetic demo table in the query editor
```sql
CREATE OR REPLACE TABLE `<your-project-id>.demo_governance.customer_data` AS
SELECT
  GENERATE_UUID() AS user_id,
  INITCAP(FORMAT('%s', ['alex','sam','taylor','morgan','jamie'][OFFSET(CAST(FLOOR(RAND()*5) AS INT64))])) AS first_name,
  INITCAP(FORMAT('%s', ['lee','kim','patel','garcia','smith'][OFFSET(CAST(FLOOR(RAND()*5) AS INT64))])) AS last_name,
  CONCAT('user', CAST(100000+CAST(1000000*RAND() AS INT64) AS STRING), '@example.com') AS email,
  ['male','female','other'][OFFSET(CAST(FLOOR(RAND()*3) AS INT64))] AS gender,
  ['NL','DE','FR','ES','BE'][OFFSET(CAST(FLOOR(RAND()*5) AS INT64))] AS country,
  CAST(FLOOR(RAND()*20) AS INT64) AS total_orders,
  ROUND(RAND()*5000,2) AS total_spent
FROM UNNEST(GENERATE_ARRAY(1,1000));
```

## 2. Set Environment Variables

```shell
export PROJECT_ID="<your-project-id>"
export REGION="europe-west4"    # the region you set in infra/variables.tf
export BQ_LOCATION="europe-west4"   # the location you set in infra/variables.tf
export DATASET_ID="demo_governance"
export TABLE_ID="customer_data"
export TAG_TEMPLATE_ID="column-classification"
export MODEL_ID="gemini-2.5-pro"      # or another Gemini model available in europe-west4
```

## 3. Run Python Script

`uv` is used to manage the Python environment and dependencies. Pleaser refer to the [uv documentation](https://docs.astral.sh/uv/getting-started/installation/) for installation instructions.

Once `uv` is installed, go to the `runtime` directory and run the script:

```shell
uv run app.py
```
The first time you run the command, `uv` will install the dependencies and create a virtual environment.

The script performs:

1. Fetch schema + samples from BigQuery
2. Classify each column with Gemini
3. Find the Dataplex Catalog Entry via Search
4. Remove all existing aspects
5. Attach new column-level aspects using the Aspect Type
6. Update BigQuery policy tags based on the Gemini-classified sensitivity labels.


To view the attached aspect types in the console, go to Dataplex Universal Catalog and search for the table asset (`customer_data`). The aspects type should be visible in the "Tags & Aspects" section under the "Schema" tab.
![alt text](images/aspects.png)

The policy tags can be viewed in the "Schema" tab of the BigQuery table (`customer_data`). The screenshot shows the view for the `analyst_principal`, who can see restricted and internal columns as masked data.
![alt text](images/policy_tags.png)

You can also query the `customer_data` table. If you are in the `governance_admin` role, you can see the real values of all columns. For `analyst_admin` role, you can see the real value of untagged column (e.g. `country`), null values for restricted columns, and masked (with default policy) columns for the internal columns.


