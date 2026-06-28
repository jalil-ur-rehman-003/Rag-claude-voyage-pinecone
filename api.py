"""FastAPI service for a Retrieval-Augmented Generation pipeline backed by Pinecone.

Ingests content from markdown, PDF, or JSONL uploads, embeds it with Voyage AI,
stores it in a Pinecone index, and answers questions over that content with Claude.
The Pinecone index is created automatically on first run if it doesn't already exist.

Run with: uv run uvicorn api:app --reload
Requires ANTHROPIC_API_KEY, PINECONE_API_KEY, and VOYAGE_API_KEY set (see .env.example).
See README.md for setup, usage, and the start_server.ps1 / stop_server.ps1 helper scripts.
"""

import io
import json
import os
import re
import statistics
import time
from pathlib import Path

import anthropic
import dotenv
import fitz
import voyageai
import yaml
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pinecone import Pinecone, ServerlessSpec
from pydantic import BaseModel

STATIC_DIR = Path(__file__).parent / "static"

dotenv.load_dotenv()

VOYAGE_API_KEY = os.environ["VOYAGE_API_KEY"]
PINECONE_API_KEY = os.environ["PINECONE_API_KEY"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

INDEX_NAME = "amazon-products"
EMBED_DIMENSION = 1024  # dimensionality of voyage-2 embeddings
EMBED_BATCH_SIZE = 100

pc = Pinecone(api_key=PINECONE_API_KEY)
vo = voyageai.Client(api_key=VOYAGE_API_KEY)
client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def get_or_create_index():
    existing_indexes = [index_info["name"] for index_info in pc.list_indexes()]
    if INDEX_NAME not in existing_indexes:
        pc.create_index(
            INDEX_NAME,
            dimension=EMBED_DIMENSION,
            metric="dotproduct",
            spec=ServerlessSpec(cloud="aws", region="us-east-1"),
        )
        while not pc.describe_index(INDEX_NAME).status["ready"]:
            time.sleep(1)
    return pc.Index(INDEX_NAME)


index = get_or_create_index()

app = FastAPI(title="Pinecone RAG API")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def redirect_root_to_ui() -> RedirectResponse:
    return RedirectResponse(url="/ui")


@app.get("/ui", include_in_schema=False)
def serve_ui_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


class QueryRequest(BaseModel):
    question: str


class QueryResponse(BaseModel):
    answer: str
    keywords: list[str]


class IngestResponse(BaseModel):
    ingested: int
    skipped: int
    total_vector_count: int


def get_completion(prompt: str) -> str:
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


def extract_json(text: str) -> str:
    # Strip markdown code fences Claude sometimes wraps JSON in
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        text = text.removeprefix("json").strip()
    return text


def create_keyword_prompt(question: str) -> str:
    return f"""Given a question, generate a list of 5 very diverse search keywords that can be used to search a knowledge base for relevant content.

The question is: {question}

Output your keywords as a JSON object that has one property "keywords" that is a list of strings. Only output valid JSON, with no other text."""


def format_results(extracted: list[str]) -> str:
    result = "\n".join(
        f'<item index="{i + 1}">\n<page_content>\n{r}\n</page_content>\n</item>'
        for i, r in enumerate(extracted)
    )
    return f"\n<search_results>\n{result}\n</search_results>"


def create_answer_prompt(results_list: list[str], question: str) -> str:
    return f"""{format_results(results_list)} Using the search results provided within the <search_results></search_results> tags, please answer the following question <question>{question}</question>. Do not reference the search results in your answer."""


def clean_surrogates(value):
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    return value


FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?\n)---\s*\n?", re.DOTALL)
SECTION_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$", re.MULTILINE)


def parse_front_matter(content: str) -> tuple[dict, str]:
    match = FRONT_MATTER_RE.match(content)
    if not match:
        return {}, content
    try:
        front_matter = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        front_matter = {}
    if not isinstance(front_matter, dict):
        front_matter = {}
    body = content[match.end() :]
    return front_matter, body


def front_matter_summary(front_matter: dict) -> str:
    lines = [f"{key.replace('_', ' ').title()}: {value}" for key, value in front_matter.items()]
    return "\n".join(lines)


def split_into_sections(body: str) -> list[tuple[str, str]]:
    headings = list(SECTION_HEADING_RE.finditer(body))
    if not headings:
        return [("", body.strip())]

    sections = []
    if headings[0].start() > 0:
        preamble = body[: headings[0].start()].strip()
        if preamble:
            sections.append(("", preamble))

    for i, heading_match in enumerate(headings):
        start = heading_match.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        title = heading_match.group(1).strip()
        section_text = body[start:end].strip()
        sections.append((title, section_text))

    return [(title, text) for title, text in sections if text]


def markdown_file_to_records(filename: str, content: str, split_sections: bool) -> list[dict]:
    front_matter, body = parse_front_matter(content)
    summary = front_matter_summary(front_matter)

    if not split_sections:
        text = f"{summary}\n\n{body.strip()}" if summary else body.strip()
        record = {**front_matter, "text": text, "source_file": filename}
        return [{k: clean_surrogates(v) for k, v in record.items()}]

    records = []
    for title, section_text in split_into_sections(body):
        text_parts = [summary] if summary else []
        if title:
            text_parts.append(f"# {title}")
        text_parts.append(section_text)
        text = "\n\n".join(text_parts)
        record = {
            **front_matter,
            "text": text,
            "section": title or None,
            "source_file": filename,
        }
        records.append({k: clean_surrogates(v) for k, v in record.items()})
    return records


def extract_text_lines_with_font_size(pdf_bytes: bytes) -> list[tuple[str, float]]:
    lines_with_font_size = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf_document:
        for page in pdf_document:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    line_text = "".join(span["text"] for span in line["spans"]).strip()
                    if not line_text:
                        continue
                    largest_span_size = max(span["size"] for span in line["spans"])
                    lines_with_font_size.append((line_text, largest_span_size))
    return lines_with_font_size


def compute_body_font_size(lines_with_font_size: list[tuple[str, float]]) -> float:
    if not lines_with_font_size:
        return 0.0
    font_sizes = [font_size for _, font_size in lines_with_font_size]
    return statistics.mode(font_sizes)


def detect_heading_level(font_size: float, body_font_size: float) -> int:
    if body_font_size <= 0:
        return 0
    size_ratio = font_size / body_font_size
    if size_ratio >= 1.6:
        return 1
    if size_ratio >= 1.3:
        return 2
    if size_ratio >= 1.15:
        return 3
    return 0


def convert_text_lines_to_markdown(lines_with_font_size: list[tuple[str, float]]) -> str:
    body_font_size = compute_body_font_size(lines_with_font_size)

    markdown_lines = []
    for line_text, font_size in lines_with_font_size:
        heading_level = detect_heading_level(font_size, body_font_size)
        if heading_level:
            markdown_lines.append(f"{'#' * heading_level} {line_text}")
        else:
            markdown_lines.append(line_text)
    return "\n\n".join(markdown_lines)


def convert_pdf_bytes_to_markdown(pdf_bytes: bytes) -> str:
    lines_with_font_size = extract_text_lines_with_font_size(pdf_bytes)
    return convert_text_lines_to_markdown(lines_with_font_size)


def jsonl_lines_to_bytes(records: list[dict]) -> bytes:
    buffer = io.StringIO()
    for record in records:
        buffer.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return buffer.getvalue().encode("utf-8")


def parse_jsonl_records(raw_jsonl_text: str) -> tuple[list[dict], int]:
    parsed_records = []
    skipped_line_count = 0
    for line in raw_jsonl_text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            skipped_line_count += 1
            continue
        if "text" not in record:
            skipped_line_count += 1
            continue
        parsed_records.append({k: clean_surrogates(v) for k, v in record.items()})
    return parsed_records, skipped_line_count


def embed_descriptions_batch(descriptions_batch: list[str]) -> list[list[float]]:
    while True:
        try:
            embedding_response = vo.embed(
                descriptions_batch, model="voyage-2", input_type="document"
            )
            return embedding_response.embeddings
        except Exception:
            time.sleep(5)


def upsert_description_batch(
    descriptions_batch: list[str], embeddings_batch: list[list[float]], start_id: int
) -> None:
    vector_ids = [f"description_{start_id + j}" for j in range(len(descriptions_batch))]
    metadata_entries = [{"description": description} for description in descriptions_batch]
    vectors_to_upsert = list(zip(vector_ids, embeddings_batch, metadata_entries, strict=False))
    index.upsert(vectors=vectors_to_upsert)


def embed_and_upsert_descriptions(descriptions: list[str]) -> None:
    next_vector_id = index.describe_index_stats().total_vector_count

    for batch_start in range(0, len(descriptions), EMBED_BATCH_SIZE):
        descriptions_batch = descriptions[batch_start : batch_start + EMBED_BATCH_SIZE]
        embeddings_batch = embed_descriptions_batch(descriptions_batch)
        upsert_description_batch(descriptions_batch, embeddings_batch, next_vector_id + batch_start)


def generate_search_keywords(question: str) -> list[str]:
    keyword_json = extract_json(get_completion(create_keyword_prompt(question)))
    return json.loads(keyword_json)["keywords"]


def retrieve_descriptions_for_keywords(
    keywords: list[str], top_k_per_keyword: int = 3
) -> list[str]:
    matched_descriptions = []
    for keyword in keywords:
        keyword_embedding = vo.embed([keyword], model="voyage-2", input_type="query")
        search_results = index.query(
            vector=keyword_embedding.embeddings, top_k=top_k_per_keyword, include_metadata=True
        )
        for search_result in search_results.matches:
            matched_descriptions.append(search_result["metadata"]["description"])
    return matched_descriptions


def jsonl_streaming_response(records: list[dict], download_filename: str) -> StreamingResponse:
    if not records:
        raise HTTPException(status_code=400, detail="No content extracted from uploaded files")

    jsonl_bytes = jsonl_lines_to_bytes(records)
    return StreamingResponse(
        iter([jsonl_bytes]),
        media_type="application/jsonl",
        headers={"Content-Disposition": f'attachment; filename="{download_filename}"'},
    )


@app.post("/convert")
async def convert_markdown_files_to_jsonl(
    files: list[UploadFile], split_sections: bool = False
) -> StreamingResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")

    all_records = []
    for uploaded_file in files:
        if not uploaded_file.filename or not uploaded_file.filename.endswith((".md", ".markdown")):
            raise HTTPException(
                status_code=400,
                detail=f"{uploaded_file.filename or '<unnamed>'} is not a markdown file",
            )
        raw_bytes = await uploaded_file.read()
        markdown_content = raw_bytes.decode("utf-8")
        all_records.extend(
            markdown_file_to_records(uploaded_file.filename, markdown_content, split_sections)
        )

    return jsonl_streaming_response(all_records, "converted.jsonl")


@app.post("/convert-pdf")
async def convert_pdf_files_to_jsonl(
    files: list[UploadFile], split_sections: bool = False
) -> StreamingResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")

    all_records = []
    for uploaded_file in files:
        if not uploaded_file.filename or not uploaded_file.filename.endswith(".pdf"):
            raise HTTPException(
                status_code=400,
                detail=f"{uploaded_file.filename or '<unnamed>'} is not a PDF file",
            )
        pdf_bytes = await uploaded_file.read()
        markdown_content = convert_pdf_bytes_to_markdown(pdf_bytes)
        all_records.extend(
            markdown_file_to_records(uploaded_file.filename, markdown_content, split_sections)
        )

    return jsonl_streaming_response(all_records, "converted.jsonl")


@app.post("/ingest", response_model=IngestResponse)
async def ingest_jsonl_file(file: UploadFile) -> IngestResponse:
    if not file.filename or not file.filename.endswith(".jsonl"):
        raise HTTPException(status_code=400, detail="File must be a .jsonl file")

    raw_bytes = await file.read()
    records, skipped_line_count = parse_jsonl_records(raw_bytes.decode("utf-8"))

    if not records:
        raise HTTPException(status_code=400, detail="No valid records found in file")

    descriptions = [record["text"] for record in records]
    embed_and_upsert_descriptions(descriptions)

    return IngestResponse(
        ingested=len(records),
        skipped=skipped_line_count,
        total_vector_count=index.describe_index_stats().total_vector_count,
    )


@app.post("/query", response_model=QueryResponse)
def answer_question(request: QueryRequest) -> QueryResponse:
    search_keywords = generate_search_keywords(request.question)
    matched_descriptions = retrieve_descriptions_for_keywords(search_keywords)
    answer = get_completion(create_answer_prompt(matched_descriptions, request.question))
    return QueryResponse(answer=answer, keywords=search_keywords)


@app.get("/health")
def check_health() -> dict[str, str]:
    return {"status": "ok"}
