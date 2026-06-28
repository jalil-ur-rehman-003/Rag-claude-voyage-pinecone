# Deploys this service to GCP Cloud Run.
# Prerequisites:
#   1. Install the gcloud CLI: https://cloud.google.com/sdk/docs/install
#   2. gcloud auth login
#   3. gcloud config set project <YOUR_PROJECT_ID>
#   4. Create secrets once (see commands below), or pass --set-env-vars instead for a quick test.
#
# Run with: .\deploy_cloud_run.ps1

$serviceName = "pinecone-rag-api"
$region = "us-central1"

# One-time setup (uncomment and run once if secrets don't exist yet):
# gcloud secrets create ANTHROPIC_API_KEY --data-file=- <<< "sk-ant-..."
# gcloud secrets create PINECONE_API_KEY --data-file=- <<< "..."
# gcloud secrets create VOYAGE_API_KEY --data-file=- <<< "..."

gcloud run deploy $serviceName `
    --source . `
    --region $region `
    --allow-unauthenticated `
    --set-secrets "ANTHROPIC_API_KEY=ANTHROPIC_API_KEY:latest,PINECONE_API_KEY=PINECONE_API_KEY:latest,VOYAGE_API_KEY=VOYAGE_API_KEY:latest" `
    --memory 512Mi `
    --min-instances 0 `
    --max-instances 3
