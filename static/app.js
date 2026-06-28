const markdownFileInput = document.getElementById("markdown-file-input");
const splitSectionsCheckbox = document.getElementById("split-sections-checkbox");
const convertAndIngestButton = document.getElementById("convert-and-ingest-button");
const uploadStatusElement = document.getElementById("upload-status");
const uploadResultElement = document.getElementById("upload-result");

const pdfFileInput = document.getElementById("pdf-file-input");
const pdfSplitSectionsCheckbox = document.getElementById("pdf-split-sections-checkbox");
const convertAndIngestPdfButton = document.getElementById("convert-and-ingest-pdf-button");
const pdfUploadStatusElement = document.getElementById("pdf-upload-status");
const pdfUploadResultElement = document.getElementById("pdf-upload-result");

const jsonlFileInput = document.getElementById("jsonl-file-input");
const ingestJsonlButton = document.getElementById("ingest-jsonl-button");
const jsonlUploadStatusElement = document.getElementById("jsonl-upload-status");
const jsonlUploadResultElement = document.getElementById("jsonl-upload-result");

const questionInput = document.getElementById("question-input");
const askQuestionButton = document.getElementById("ask-question-button");
const queryStatusElement = document.getElementById("query-status");
const queryResultElement = document.getElementById("query-result");

function setStatus(statusElement, message) {
  statusElement.textContent = message;
}

function showResult(resultElement, content) {
  resultElement.textContent = content;
  resultElement.style.display = "block";
}

async function convertFilesToJsonl(conversionEndpointPath, files, splitSections) {
  const formData = new FormData();
  for (const file of files) {
    formData.append("files", file);
  }

  const response = await fetch(`${conversionEndpointPath}?split_sections=${splitSections}`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({}));
    throw new Error(errorBody.detail || `Convert failed (${response.status})`);
  }

  return response.blob();
}

function convertMarkdownFilesToJsonl(files, splitSections) {
  return convertFilesToJsonl("/convert", files, splitSections);
}

function convertPdfFilesToJsonl(files, splitSections) {
  return convertFilesToJsonl("/convert-pdf", files, splitSections);
}

async function ingestJsonlBlob(jsonlBlob, filename = "converted.jsonl") {
  const formData = new FormData();
  formData.append("file", jsonlBlob, jsonlBlob.name || filename);

  const response = await fetch("/ingest", {
    method: "POST",
    body: formData,
  });

  const body = await response.json();
  if (!response.ok) {
    throw new Error(body.detail || `Ingest failed (${response.status})`);
  }

  return body;
}

async function convertAndIngestFiles({
  selectedFiles,
  splitSections,
  convertFiles,
  sourceLabel,
  triggerButton,
  statusElement,
  resultElement,
}) {
  if (!selectedFiles || selectedFiles.length === 0) {
    setStatus(statusElement, `Please choose at least one ${sourceLabel} file.`);
    return;
  }

  triggerButton.disabled = true;
  resultElement.style.display = "none";

  try {
    setStatus(statusElement, `Converting ${sourceLabel} to JSONL...`);
    const jsonlBlob = await convertFiles(selectedFiles, splitSections);

    setStatus(statusElement, "Embedding and ingesting into Pinecone...");
    const ingestSummary = await ingestJsonlBlob(jsonlBlob);

    setStatus(statusElement, "Done.");
    showResult(resultElement, JSON.stringify(ingestSummary, null, 2));
  } catch (error) {
    setStatus(statusElement, "Error.");
    showResult(resultElement, error.message);
  } finally {
    triggerButton.disabled = false;
  }
}

function convertAndIngestMarkdownFiles() {
  return convertAndIngestFiles({
    selectedFiles: markdownFileInput.files,
    splitSections: splitSectionsCheckbox.checked,
    convertFiles: convertMarkdownFilesToJsonl,
    sourceLabel: "markdown",
    triggerButton: convertAndIngestButton,
    statusElement: uploadStatusElement,
    resultElement: uploadResultElement,
  });
}

function convertAndIngestPdfFiles() {
  return convertAndIngestFiles({
    selectedFiles: pdfFileInput.files,
    splitSections: pdfSplitSectionsCheckbox.checked,
    convertFiles: convertPdfFilesToJsonl,
    sourceLabel: "PDF",
    triggerButton: convertAndIngestPdfButton,
    statusElement: pdfUploadStatusElement,
    resultElement: pdfUploadResultElement,
  });
}

async function ingestSelectedJsonlFile() {
  const selectedFiles = jsonlFileInput.files;
  if (!selectedFiles || selectedFiles.length === 0) {
    setStatus(jsonlUploadStatusElement, "Please choose a .jsonl file.");
    return;
  }

  ingestJsonlButton.disabled = true;
  jsonlUploadResultElement.style.display = "none";
  setStatus(jsonlUploadStatusElement, "Embedding and ingesting into Pinecone...");

  try {
    const ingestSummary = await ingestJsonlBlob(selectedFiles[0]);
    setStatus(jsonlUploadStatusElement, "Done.");
    showResult(jsonlUploadResultElement, JSON.stringify(ingestSummary, null, 2));
  } catch (error) {
    setStatus(jsonlUploadStatusElement, "Error.");
    showResult(jsonlUploadResultElement, error.message);
  } finally {
    ingestJsonlButton.disabled = false;
  }
}

async function submitQuestion() {
  const question = questionInput.value.trim();
  if (!question) {
    setStatus(queryStatusElement, "Please enter a question.");
    return;
  }

  askQuestionButton.disabled = true;
  queryResultElement.style.display = "none";
  setStatus(queryStatusElement, "Asking Claude...");

  try {
    const response = await fetch("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });

    const body = await response.json();
    if (!response.ok) {
      throw new Error(body.detail || `Query failed (${response.status})`);
    }

    setStatus(queryStatusElement, `Keywords used: ${body.keywords.join(", ")}`);
    showResult(queryResultElement, body.answer);
  } catch (error) {
    setStatus(queryStatusElement, "Error.");
    showResult(queryResultElement, error.message);
  } finally {
    askQuestionButton.disabled = false;
  }
}

convertAndIngestButton.addEventListener("click", convertAndIngestMarkdownFiles);
convertAndIngestPdfButton.addEventListener("click", convertAndIngestPdfFiles);
ingestJsonlButton.addEventListener("click", ingestSelectedJsonlFile);
askQuestionButton.addEventListener("click", submitQuestion);
questionInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    submitQuestion();
  }
});
