# Pinecone RAG API

A FastAPI service that implements Retrieval-Augmented Generation (RAG) using
[Pinecone](https://www.pinecone.io) for vector storage, [Voyage AI](https://www.voyageai.com)
for embeddings, and [Claude](https://docs.claude.com) for answering questions. Includes a
minimal web UI for uploading content and asking questions without writing any code.

Content can be ingested from:

- **Markdown files** (`.md`) — optionally with YAML front matter, split into one record per
  file or one record per heading section
- **PDF files** (`.pdf`) — converted to markdown using font-size-based heading detection,
  then processed the same way as markdown uploads
- **JSONL files** (`.jsonl`) — ingested directly, one JSON object per line with at least a
  `text` field

The Pinecone index is created automatically on first run if it doesn't already exist.

## Setup

Create a virtual environment and install dependencies:

```bash
python -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your keys:

```bash
cp .env.example .env
```

You'll need:

- An [Anthropic API key](https://console.anthropic.com/settings/keys)
- A free [Pinecone API key](https://docs.pinecone.io/docs/quickstart)
- A free [Voyage AI API key](https://docs.voyageai.com/install/)

## Running the server

**PowerShell (Windows):**

```powershell
.\start_server.ps1   # starts the server in the background, writes server.pid
.\stop_server.ps1    # stops it
```

**Manually (any OS):**

```bash
uvicorn api:app --reload
```

Once running, open [http://127.0.0.1:8000](http://127.0.0.1:8000) — it redirects to the web
UI at `/ui`. Interactive API docs are available at `/docs`.

## Web UI

The UI at `/ui` provides three upload paths and a question box:

1. **Upload Markdown → Convert & Ingest** — pick one or more `.md` files, optionally split by
   heading section, and ingest in one click.
2. **Upload PDF → Convert & Ingest** — same flow, for `.pdf` files.
3. **Upload JSONL → Ingest** — directly ingest a pre-built `.jsonl` file, skipping conversion.
4. **Ask a Question** — query the ingested content; Claude generates search keywords, retrieves
   matching content from Pinecone, and answers using only that retrieved context.

## API endpoints

| Method | Path           | Description                                                        |
| ------ | -------------- | -------------------------------------------------------------------|
| GET    | `/ui`          | Web UI                                                              |
| GET    | `/health`      | Liveness check                                                      |
| POST   | `/convert`     | Convert uploaded markdown file(s) to a downloadable `.jsonl`        |
| POST   | `/convert-pdf` | Convert uploaded PDF file(s) to a downloadable `.jsonl`             |
| POST   | `/ingest`      | Embed and upsert records from an uploaded `.jsonl` file             |
| POST   | `/query`       | Ask a question; returns an answer plus the search keywords used     |

`/convert` and `/convert-pdf` both accept a `split_sections` query parameter
(`true`/`false`, default `false`) to control whether each file becomes one record or one
record per heading.

### Example: ingest a JSONL file with curl

```bash
curl -X POST http://127.0.0.1:8000/ingest -F "file=@my-data.jsonl"
```

### Example: ask a question with curl

```bash
curl -X POST http://127.0.0.1:8000/query \
  -H "Content-Type: application/json" \
  -d '{"question": "What is this dataset about?"}'
```

## Sample files

A few files are included so you can try the pipeline immediately without sourcing your own
content:

- `amazon-products.jsonl` — ~10k Amazon product descriptions, ready to ingest directly via
  `/ingest` or the "Upload JSONL" section of the UI.
- `earth.pdf` — a sample PDF you can upload via `/convert-pdf` or the "Upload PDF" section.
- `report.md` — a sample markdown document you can upload via `/convert` or the "Upload
  Markdown" section.

## Deploying to GCP Cloud Run

The service is stateless (all data lives in Pinecone) and reads its three secrets from
environment variables, which makes it a good fit for Cloud Run's scale-to-zero model: no
cost while idle, automatic HTTPS, and no servers to manage.

**Prerequisites:**

1. Install the [gcloud CLI](https://cloud.google.com/sdk/docs/install)
2. `gcloud auth login`
3. `gcloud config set project <YOUR_PROJECT_ID>` (the project needs billing enabled — Cloud
   Run, Cloud Build, Secret Manager, and Artifact Registry all require it, even within the
   free tier)
4. Enable the required APIs:
   ```bash
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com
   ```
5. Create the three secrets once. Make sure the value has no surrounding quotes or trailing
   whitespace — copying directly from a quoted `.env` line (`KEY="value"`) will break the key:
   ```bash
   echo -n "sk-ant-..." | gcloud secrets create ANTHROPIC_API_KEY --data-file=-
   echo -n "..." | gcloud secrets create PINECONE_API_KEY --data-file=-
   echo -n "..." | gcloud secrets create VOYAGE_API_KEY --data-file=-
   ```
6. Grant the Cloud Run runtime service account access to each secret (the default compute
   service account does **not** have this by default — deploys will fail with `Permission
   denied on secret` until this is run):
   ```bash
   PROJECT_NUMBER=$(gcloud projects describe $(gcloud config get-value project) --format="value(projectNumber)")
   SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
   for SECRET in ANTHROPIC_API_KEY PINECONE_API_KEY VOYAGE_API_KEY; do
     gcloud secrets add-iam-policy-binding $SECRET \
       --member="serviceAccount:${SA}" \
       --role="roles/secretmanager.secretAccessor"
   done
   ```

**Deploy:**

```powershell
.\deploy_cloud_run.ps1
```

This runs `gcloud run deploy --source .`, which builds the container in the cloud (no local
Docker required) using the `Dockerfile` in this directory, and wires the three secrets in as
environment variables. On success it prints the live HTTPS URL.

To redeploy after making changes, just run the script again — Cloud Run creates a new
revision and shifts traffic over with no downtime.

**Cost note:** with `--min-instances 0`, you pay nothing while the service is idle. The first
request after a period of inactivity will be slower (a few seconds) while a new container
starts and connects to Pinecone — this is normal "cold start" behavior for scale-to-zero
deployments.

## Project structure

```
api.py                 FastAPI application (all endpoints and pipeline logic)
static/
  index.html            Web UI markup
  app.js                Web UI client-side logic
requirements.txt        Minimal dependencies for the container image
Dockerfile              Container build for Cloud Run (or any container host)
.dockerignore           Files excluded from the container build context
.gitignore              Files excluded from version control
deploy_cloud_run.ps1     Deploys to GCP Cloud Run
start_server.ps1        Starts the server locally in the background (PowerShell)
stop_server.ps1         Stops the server started by start_server.ps1
.env.example            Required environment variables
amazon-products.jsonl   Sample dataset for the "Upload JSONL" flow
earth.pdf               Sample PDF for the "Upload PDF" flow
report.md               Sample markdown document for the "Upload Markdown" flow
```
