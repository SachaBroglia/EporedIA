# EporedIA

[![Continuous Integration](https://github.com/SachaBroglia/EporedIA/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/SachaBroglia/EporedIA/actions/workflows/ci.yml)

A multilingual AI-powered platform for business operations,
document intelligence and process automation.

## Project Overview

[ERP roadmap and acceptance scenarios](docs/erp-roadmap.md) · CRM, goods receipt, invoice matching, spare parts compatibility and delegated AI actions.

EporedIA is an AI-powered application designed to help businesses
access, analyze and manage information through natural language.

The project follows a modular architecture to support future
web, mobile and desktop applications.

## Development Status

Functional prototype — pre-alpha.

Completed development phases:

- Phase 1 — AI Foundation
- Phase 2 — REST API Backend
- Phase 3 — Document Processing and OCR
- Phase 4 — RAG and Document Intelligence

- Phase 5 — Multilingual Web Application

Next development phase:

- Phase 6 — Quality, Security and Deployment

## Current Features

### Web Application

- Responsive multilingual dashboard.
- Italian and English interface localization.
- AI assistant connected to the Python backend.
- Server-side API integration through Next.js.
- Temporary interaction history and error handling.
- Successful production build and TypeScript validation.
- Multiformat document uploads, including drag and drop.
- Camera-based document acquisition on supported mobile browsers.
- Document question answering with RAG and source citations.
- Expandable document excerpts and localized error messages.

### Artificial Intelligence

- Python integration with Ollama.
- Local AI response generation.
- Configurable AI model, server URL and timeout.
- Italian and English generation requests.
- HTTP, connection and timeout error handling.
- AI response validation and truncation detection.
- Configurable generation token limits.
- System prompts and structured JSON generation.

### Backend API

- REST API powered by FastAPI.
- Interactive documentation with Swagger UI.
- Request and response validation with Pydantic.
- Application health check endpoint.
- AI generation endpoint.
- Unified multiformat document upload API.
- Modular API routing.
- Multidocument RAG question-answering endpoint.

### Document Intelligence Foundation

- Digital PDF processing.
- Scanned PDF processing.
- Mixed PDF processing.
- JPEG and PNG image processing.
- Optical Character Recognition (OCR).
- Italian and English text recognition.
- Automatic page-level extraction strategy.
- EXIF-based image orientation correction.
- Grayscale conversion and automatic contrast enhancement.
- Image transparency handling.
- Document metadata extraction.
- Original page reference preservation.
- Extraction method identification.
- Configurable text chunking and overlap.
- Character offset tracking.
- Document format validation.
- Document size and processing limits.
- Synthetic business document generation.

### Retrieval-Augmented Generation (RAG)

- Multilingual Qwen3 embeddings.
- Batch embedding generation.
- In-memory vector indexing and cosine similarity search.
- SHA-256 document identification and duplicate detection.
- Exact identifier matching combined with semantic retrieval.
- Page-level filtering for documents with multiple identifiers.
- Document-grounded AI answers in Italian and English.
- Structured responses with validated source identifiers.
- Document, page and chunk citations.
- Explicit insufficient-information responses.
- Request-scoped document indexes without permanent storage.

### Software Quality

- Unified automated test reporting through GitHub Actions.
- Browser end-to-end tests using Playwright.
- Automated desktop and mobile browser validation.
- Automated quality checks through GitHub Actions.
- Backend tests using pytest.
- [PostgreSQL integration tests](docs/database.md) for companies, sites, users, memberships and scoped role permissions.
- Frontend tests using Vitest and React Testing Library.
- Automated component testing in Italian and English.
- Mocked AI responses and network failure simulations.
- Upload validation and boundary value testing.
- Static code analysis with Ruff.
- Consistent code formatting with Black.
- Isolated Python development environment.
- Dependency compatibility verification.

## Supported Document Formats

| Format | Status | Extraction method |
|---|---|---|
| Digital PDF | Supported | Text extraction |
| Scanned PDF | Supported | OCR |
| Mixed PDF | Supported | Text extraction and OCR |
| JPG / JPEG | Supported | OCR |
| PNG | Supported | OCR |
| HEIC | Planned | To be evaluated |
| Word | Planned | To be evaluated |
| Excel / CSV | Planned | Structured data processing |

## Technology Stack

| Technology | Purpose | Status |
|---|---|---|
| Python | Backend development | In use |
| Ollama | Local AI inference | In use |
| Qwen3 | Large Language Model | Experimental |
| FastAPI | REST API | In use |
| Uvicorn | ASGI application server | In use |
| Pydantic | Data validation | In use |
| Swagger UI / OpenAPI | API documentation | In use |
| pypdf | PDF text extraction | In use |
| pypdfium2 | PDF page rendering | In use |
| Tesseract OCR | Text recognition | In use |
| pytesseract | Python OCR integration | In use |
| Pillow | Image processing | In use |
| python-multipart | File uploads | In use |
| ReportLab | Synthetic document generation | Development |
| pytest | Automated testing | In use |
| HTTPX2 | API testing | In use |
| Ruff | Static code analysis | In use |
| Black | Code formatting | In use |
| Git | Version control | In use |
| GitHub Codespaces | Development environment | In use |
| Qwen3 Embedding 0.6B | Semantic representation | In use |
| In-memory vector store | Semantic search | In use |
| RAG | Document intelligence | Experimental |
| React / Next.js | Web interface | In use |
| TypeScript | Type-safe frontend development | In use |
| Tailwind CSS | Responsive styling | In use |
| ESLint | Frontend code analysis | In use |
| Vitest | Frontend automated testing | In use |
| React Testing Library | Component interaction testing | In use |
| jsdom | Simulated browser environment | In use |
| Playwright | Browser end-to-end testing | In use |
| i18n | Internationalization | In use |
| Docker | Deployment | Planned |
| GitHub Actions | Continuous integration | In use |

## Project Structure

```text
EporedIA/
├── backend/
│   ├── __init__.py
│   └── app/
│       ├── __init__.py
│       ├── main.py
│       ├── schemas.py
│       ├── ai/
│       │   ├── __init__.py
│       │   ├── ollama_client.py
│       │   └── embedding_client.py
│       ├── documents/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── pdf_extractor.py
│       │   ├── pdf_ocr.py
│       │   ├── ocr_extractor.py
│       │   ├── text_chunker.py
│       │   └── router.py
│       └── rag/
│           ├── __init__.py
│           ├── vector_store.py
│           ├── document_indexer.py
│           ├── retriever.py
│           ├── answer_generator.py
│           └── router.py
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   ├── [locale]/
│   │   │   │   ├── assistant/
│   │   │   │   └── documents/
│   │   │   └── api/
│   │   ├── components/
│   │   ├── i18n/
│   │   └── lib/
│   ├── package.json
│   ├── package-lock.json
│   └── README.md
├── examples/
│   └── documents/
├── scripts/
│   ├── generate_sample_pdfs.py
│   ├── generate_sample_images.py
│   └── generate_sample_scanned_pdfs.py
├── tests/
│   ├── test_api.py
│   ├── test_ollama_client.py
│   ├── test_pdf_extractor.py
│   ├── test_text_chunker.py
│   ├── test_documents_api.py
│   ├── test_ocr_extractor.py
│   ├── test_pdf_ocr.py
│   ├── test_multiformat_api.py
│   ├── test_embedding_client.py
│   ├── test_vector_store.py
│   ├── test_document_indexer.py
│   ├── test_retriever.py
│   ├── test_answer_generator.py
│   └── test_rag_api.py
├── .gitignore
├── README.md
├── requirements.txt
└── requirements-dev.txt
```

## System Architecture

### AI Generation Pipeline

```text
User request
    ↓
FastAPI
    ↓
Pydantic validation
    ↓
Ollama client
    ↓
Local language model
    ↓
Validated AI response
```

### Multiformat Document Processing Pipeline

```text
Document upload
    ↓
Format and size validation
    ↓
 ┌─────────────────┬──────────────────┐
 │ PDF             │ JPEG / PNG       │
 │                 │                  │
 │ Page analysis   │ Image validation │
 │    ↓            │       ↓          │
 │ Text extraction │ Image processing │
 │ or page OCR     │       ↓          │
 │                 │      OCR         │
 └─────────────────┴──────────────────┘
                  ↓
       Common document model
                  ↓
       Page-aware text chunking
                  ↓
       Structured JSON response
```

### Hybrid PDF Extraction

Each PDF page is processed independently.

| Extraction method | Description |
|---|---|
| text | Native digital text extraction |
| ocr | OCR of a page containing images without extractable text |
| empty | Page without extractable text or detected images |

PDFium rendering calls are protected by a threading lock.

The original page number and extraction method are preserved.

### RAG Pipeline

```text
Uploaded documents                    User question
        ↓                                   │
PDF extraction or OCR                       │
        ↓                                   │
SHA-256 identification and chunking         │
        ↓                                   │
Batch embeddings                            │
        ↓                                   ↓
In-memory vector index ───→ Identifier matching
                                     ↓
                       Query embedding and semantic search
                                     ↓
                            Page-level filtering
                                     ↓
                          Relevant document context
                                     ↓
                          Structured AI response
                                     ↓
                        Validated source citations
```

If an explicit document identifier cannot be found, the
application can return an insufficient-information response
without calling the generation model.

Citation validation confirms that the referenced source exists
in the retrieved context. It does not independently establish
the factual accuracy of every generated statement.

## Getting Started

### Requirements

- Python (tested with version 3.14.2)
- Git
- Ollama
- Tesseract OCR with Italian and English language data

The development environment uses GitHub Codespaces and Ubuntu.

### Environment Setup

Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

Install the application dependencies:

```bash
python -m pip install -r requirements.txt
```

### Install Tesseract OCR

For Ubuntu and Debian-based environments:

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-ita tesseract-ocr-eng
```

Verify the installation:

```bash
tesseract --version
tesseract --list-langs
```

Tesseract 5.3.4 has been tested in the development environment.

The Tesseract executable and its language data must be installed
separately from the Python dependencies.

### Start Ollama

Start Ollama in a separate terminal:

```bash
ollama serve
```

In another terminal, download the generation and embedding models:

```bash
ollama pull qwen3:1.7b
ollama pull qwen3-embedding:0.6b
```

Ollama is required for AI generation and RAG, but not for
standalone document processing or OCR.

For memory-constrained development environments, stop any
running Ollama server and optionally start it with:

```bash
OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 ollama serve
```

This configuration was used successfully in the development
Codespace after a model-loading timeout. It limits concurrent
model loading at the cost of additional model-switching latency.

### Start the Backend

From the repository root, with the virtual environment activated:

```bash
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

The reload option is intended for development only.

### Start the Frontend

With Ollama and FastAPI running, open a separate terminal:

    cd frontend
    npm ci
    npm run dev -- --hostname 0.0.0.0 --port 3000

Open http://localhost:3000 in your browser.
Keep forwarded Codespaces ports private.

On slower CPU-only environments, RAG testing may benefit from
starting FastAPI with OLLAMA_TIMEOUT=210. The RAG frontend proxy
has a 300-second timeout. Cold starts may still exceed these limits.

### API Documentation

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

When using GitHub Codespaces, forward port 8000 and keep
its visibility private.

## API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Check backend availability |
| POST | /generate | Generate an AI response |
| POST | /documents/upload | Extract and chunk a document |
| POST | /rag/ask | Answer questions using uploaded documents |

### Health Check

```bash
curl http://127.0.0.1:8000/health
```

The health endpoint verifies backend availability,
not the availability of Ollama or Tesseract.

### AI Generation

Example request:

```json
{
  "prompt": "What is a business invoice?",
  "language": "en"
}
```

Supported language codes:

- `it` — Italian
- `en` — English

### Document Upload

Upload a digital PDF:

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "file=@examples/documents/fattura_001.pdf"
```

Upload a scanned PDF:

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "file=@examples/documents/scanned_invoices.pdf"
```

Upload a JPEG image:

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "file=@examples/documents/fattura_ocr_001.jpg"
```

Upload a PNG image:

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "file=@examples/documents/invoice_ocr_001.png"
```

The response includes:

- Filename.
- Original document format.
- Title and author, when available.
- Number of pages.
- Extracted text for each page.
- Extraction method for each page.
- Number of generated chunks.
- Original page references.
- Chunk text and character offsets.

Uploaded images are represented as single-page documents.

### Document Question Answering (RAG)

**Endpoint:** `POST /rag/ask`

**Content type:** `multipart/form-data`

| Field | Type | Description |
|---|---|---|
| files | File array | One or more PDF, JPEG or PNG documents |
| question | String | Question about the uploaded documents |
| language | String | `it` or `en` (default: `it`) |

Example using synthetic documents:

```bash
curl -X POST http://127.0.0.1:8000/rag/ask \
  -F "files=@examples/documents/contratto_fornitura_001.pdf" \
  -F "files=@examples/documents/invoice_ocr_001.png" \
  -F "question=Quali sono le condizioni di pagamento del contratto CF-2026-001?" \
  -F "language=it"
```

The response contains:

- `answer`: generated answer in the selected language.
- `citations`: associated document and chunk references.
- `insufficient_information`: whether the available information is insufficient.
- `language`: selected response language.

Each citation includes a source identifier, SHA-256 document
identifier, filename, page number, chunk index, similarity
score and extracted source text.

Similarity scores represent vector similarity, not calibrated
confidence in the correctness of an answer.

The index is rebuilt for each request and is not shared
with other requests.

### HTTP Response Codes

| Code | Meaning |
|---|---|
| 200 | Successful request |
| 413 | File size, aggregate upload size or document count limit exceeded |
| 415 | Unsupported document extension |
| 422 | Invalid request or unprocessable document |
| 502 | AI generation or document intelligence processing failed |
| 503 | OCR service failed or is unavailable |

## Synthetic Business Documents

EporedIA includes fictional business documents in Italian
and English.

| Document | Language | Pages |
|---|---|---:|
| fattura_001.pdf | Italian | 1 |
| contratto_fornitura_001.pdf | Italian | 2 |
| purchase_order_001.pdf | English | 1 |
| business_report_001.pdf | English | 2 |
| procedura_aziendale_001.pdf | Italian | 1 |
| fattura_ocr_001.jpg | Italian | 1 |
| invoice_ocr_001.png | English | 1 |
| scanned_invoices.pdf | Italian and English | 2 |
| mixed_document.pdf | Italian and English | 3 |

All nine documents contain fictional data and are intended
for development, demonstrations and testing.

Install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Generate the example documents in the following order:

```bash
python scripts/generate_sample_pdfs.py
python scripts/generate_sample_images.py
python scripts/generate_sample_scanned_pdfs.py
```

The generated files are located in `examples/documents/`.

## Development and Testing

Install application and development dependencies:

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

### Backend Automated Tests

```bash
python -m pytest -v
```

| Component | Passing tests |
|---|---:|
| Ollama client | 15 |
| Core REST API | 8 |
| PDF extractor | 12 |
| Text chunker | 17 |
| Document API | 11 |
| Image OCR | 15 |
| Scanned and mixed PDF processing | 14 |
| Multiformat document API | 15 |
| Embedding client | 31 |
| Vector store | 35 |
| Document indexer | 11 |
| Document retriever | 13 |
| RAG answer generator | 17 |
| RAG API | 14 |
| OIDC identity verification | 61 |
| Authentication session management | 14 |
| OIDC provider integration | 70 |
| Authentication HTTP and cookie security | 64 |
| Authentication admission control | 14 |
| Authentication maintenance | 6 |
| Encrypted archive storage | 44 |
| Archive configuration | 10 |
| Encrypted backup and recovery | 24 |
| Persistent backup management | 29 |
| Automated backup scheduling and retention | 26 |
| Encrypted backup export | 23 |
| Synthetic AI evaluation | 53 |
| Local AI benchmark harness | 32 |
| RAG source guard | 60 |
| Deterministic delivery quantity comparison | 64 |
| Bilingual holdout evaluation harness | 51 |
| Document field evidence and delivery comparison regressions | 56 |
| Archive index performance benchmark | 13 |
| Archive index cache | 44 |
| Archive cache benchmark | 28 |
| Private demo configuration | 18 |
| Total | 1032 |

Tests cover:

- AI response generation and error handling.
- API request and response validation.
- PDF text and metadata extraction.
- Invalid and encrypted PDF detection.
- Document processing limits.
- Page reference preservation.
- Text chunking and overlap.
- Image processing and format validation.
- EXIF orientation and transparency handling.
- OCR engine errors and timeouts.
- PDF rendering.
- Hybrid PDF extraction.
- File upload validation.
- HTTP error responses.
- Embedding request and vector validation.
- Batch indexing and duplicate document detection.
- Cosine similarity and identifier-based retrieval.
- Page-level retrieval filtering.
- Structured RAG answer validation.
- Document citation validation.
- Insufficient-information handling.
- Multidocument RAG API validation.

Automated tests use mocked AI and OCR responses,
synthetic documents and actual PDF rendering.

Neither Ollama nor Uvicorn needs to be running.

### Frontend Automated Tests

The frontend test suite uses Vitest, React Testing Library
and jsdom to validate user interface behavior.

| Test Area | Tests |
|---|---:|
| Document workspace | 6 |
| Document validation | 8 |
| Document upload limits | 10 |
| Document interactions | 8 |
| Document responses | 6 |
| AI assistant validation | 10 |
| AI assistant responses | 12 |
| AI assistant resilience | 12 |
| Account panel | 10 |
| Authentication proxy | 25 |
| Business proxy | 14 |
| Company workspace | 34 |
| Archive upload proxy | 11 |
| Archive upload interface | 7 |
| Archive catalog proxy | 10 |
| Archive catalog and downloads | 16 |
| Archive download proxy | 9 |
| Archive AI proxy | 10 |
| Archive AI interface | 8 |
| Activity log proxy | 10 |
| Activity log interface | 16 |
| Total | 252 |

Run the frontend tests from the repository root.

    cd frontend
    npm ci
    npm test

Run tests in watch mode during development.

    npm run test:watch

Additional frontend quality checks.

    npm run lint
    npm exec -- tsc --noEmit
    npm run build

Frontend tests cover file selection, upload limits,
duplicate detection, drag-and-drop interactions,
question submission, response rendering, citations,
temporary conversation history and error handling.

AI responses and network failures are simulated.
These tests can run without FastAPI or Ollama.

### Browser End-to-End Tests

Playwright runs browser tests against the production
Next.js application using headless Chromium.

| Test Area | Tests |
|---|---:|
| Multilingual navigation | 6 |
| AI assistant | 6 |
| Document intelligence | 6 |
| Mobile interface | 4 |
| Total | 22 |

From the frontend directory, install Chromium and run:

    npm exec -- playwright install --with-deps --only-shell chromium
    npm run build
    npm run test:e2e

Playwright automatically starts and stops the application.
API responses are mocked, so FastAPI and Ollama are not required.
Mobile tests use browser emulation.

Browser tests are included in GitHub Actions.

### Automated Testing Summary

See the latest [Continuous Integration report](https://github.com/SachaBroglia/EporedIA/actions/workflows/ci.yml) for the current test counts and results.

### Manual OCR Validation

The OCR pipeline has been manually verified using:

- An Italian JPEG invoice.
- An English PNG invoice.
- A two-page scanned PDF.
- A mixed PDF with digital, scanned and blank pages.
- A document upload through Swagger UI.

These checks confirmed the recognition of expected invoice
identifiers, amounts and payment information in the synthetic
documents.

Systematic OCR accuracy evaluation on real-world photographs
and low-quality scans remains planned.

### Manual RAG Validation

Initial integration tests used synthetic business documents in
a CPU-only GitHub Codespace.

| Scenario | Observed result |
|---|---|
| Italian supply contract | Payment within 60 days of invoice issuance |
| English invoice image | Total amount of EUR 1,800.00 |
| Unknown invoice identifier | Insufficient information, without citations |
| Mixed PDF and image upload | Correct contract and page citation |
| Image upload through Swagger UI | Successful OCR-based answer |

A nine-document indexing test produced 13 chunks with
1024-dimensional embeddings.

A subsequent five-chunk RAG test recorded approximately
13.48 seconds for indexing, 32.62 seconds for the Italian
answer and 37.51 seconds for the English answer.

These observations are limited development measurements,
not production performance benchmarks or comprehensive
AI accuracy evaluations.

### Static Code Analysis

```bash
python -m ruff check backend tests scripts
```

### Code Formatting

```bash
python -m black --check backend tests scripts
```

Apply automatic formatting:

```bash
python -m black backend tests scripts
```

### Dependency Validation

```bash
python -m pip check
```

### Manual Web Application Validation

- Italian and English navigation and AI generation.
- PDF and PNG document question answering with citations.
- Multiple-document RAG requests and insufficient-information handling.
- Responsive layout and camera acquisition tested on a physical smartphone.
- ESLint, TypeScript and production build checks completed.

### Testing Limitations

Automated tests validate software behavior and API contracts.

They do not measure comprehensive AI factual accuracy,
linguistic quality, OCR accuracy or application security.

## Configuration

### AI Engine Configuration

| Variable | Default | Description |
|---|---|---|
| OLLAMA_URL | http://127.0.0.1:11434 | Ollama server URL |
| OLLAMA_MODEL | qwen3:1.7b | AI model identifier |
| OLLAMA_TIMEOUT | 120 | Generation HTTP timeout in seconds |
| OLLAMA_EMBEDDING_MODEL | qwen3-embedding:0.6b | Embedding model identifier |
| OLLAMA_EMBEDDING_TIMEOUT | 120 | Embedding HTTP timeout in seconds |

### AI Generation Parameters

| Parameter | Current Value |
|---|---|
| Temperature | 0.2 |
| Default maximum generated tokens | 256 |
| RAG maximum generated tokens | 256 |
| Maximum configurable generation token limit | 512 |
| Thinking mode | Disabled |
| Streaming | Disabled |

### RAG Configuration

| Parameter | Current Value |
|---|---|
| Default embedding dimensions observed | 1024 |
| Embedding batch size limit | 8 |
| Maximum embedding input length | 4000 characters |
| Similarity metric | Cosine similarity |
| Maximum indexed documents | 10 |
| Maximum indexed chunks | 64 |
| Maximum retrieved chunks per RAG answer | 3 |
| Maximum aggregate RAG upload size | 25 MiB |
| Maximum question length | 2000 characters |
| Vector storage | Request-scoped, in memory |
| Document identification | SHA-256 |

### Backend Configuration

| Parameter | Development Value |
|---|---|
| Host | 127.0.0.1 |
| Port | 8000 |
| Auto-reload | Enabled |
| API version | 0.1.0 |
| Maximum prompt length | 2000 characters |
| Supported generation languages | Italian, English |

### Document Processing Configuration

| Parameter | Current Value |
|---|---:|
| Maximum PDF size | 10 MiB |
| Maximum PDF pages | 200 |
| Maximum PDF pages processed with OCR | 10 |
| Maximum image size | 10 MiB |
| Maximum image pixel count | 20,000,000 |
| Maximum extracted characters | 1,000,000 |
| Default chunk size | 800 characters |
| Default chunk overlap | 120 characters |

### OCR Configuration

| Parameter | Current Value |
|---|---|
| OCR engine | Tesseract |
| Recognition languages | ita + eng |
| PDF rendering resolution | 200 DPI |
| OCR timeout per recognition | 30 seconds |
| Page segmentation mode | 3 |
| EXIF orientation correction | Enabled |
| Grayscale preprocessing | Enabled |
| Automatic contrast enhancement | Enabled |

Document processing and OCR parameters are currently defined
in the corresponding Python modules.

These limits are not a complete security boundary.

## Language Support

Current AI and RAG generation request languages:

- Italian
- English

Current OCR recognition languages:

- Italian
- English

Future web interface localization:

- Italian
- English

Additional planned languages include Spanish, French,
German and Portuguese.

## Development Roadmap

### Phase 1 — AI Foundation

- [x] Development environment setup
- [x] Repository initialization
- [x] Modular architecture
- [x] Local AI model integration
- [x] Configurable AI client
- [x] Error and timeout handling
- [x] AI response validation
- [x] Automated unit testing
- [x] Static code analysis and formatting

### Phase 2 — REST API Backend

- [x] FastAPI backend
- [x] Uvicorn application server
- [x] Interactive API documentation
- [x] Health check endpoint
- [x] AI generation endpoint
- [x] Pydantic data validation
- [x] Italian and English generation requests
- [x] Automated API testing

### Phase 3 — Document Processing and OCR

- [x] Digital PDF processing
- [x] Document metadata extraction
- [x] Page reference preservation
- [x] Configurable text chunking
- [x] Character offset tracking
- [x] JPEG and PNG processing
- [x] Optical Character Recognition
- [x] Italian and English OCR
- [x] Image preprocessing
- [x] Scanned PDF processing
- [x] Hybrid PDF extraction
- [x] Common document models
- [x] Unified multiformat upload API
- [x] Document validation and error handling
- [x] Synthetic business documents
- [x] Automated document processing tests
- [x] Automated document API tests

### Phase 4 — RAG and Document Intelligence

- [x] Multilingual embeddings
- [x] In-memory vector storage
- [x] Semantic search
- [x] Batch document indexing
- [x] Identifier-aware retrieval
- [x] Page-level document filtering
- [x] Retrieval-Augmented Generation (RAG)
- [x] Structured AI responses
- [x] Document source citations
- [x] Insufficient-information handling
- [x] Multidocument RAG API
- [x] Initial evaluation using synthetic documents
- [x] Automated indexing, retrieval and RAG tests

### Phase 5 — Multilingual Web Application

- [x] Frontend architecture
- [x] Responsive user interface
- [x] Italian and English localization
- [x] Language selection
- [x] Document management interface (temporary file selection and analysis)
- [x] AI conversation interface (independent requests and temporary history)
- [x] Camera-based document acquisition
- [x] Image and document upload interface

### Phase 6 — Quality, Security and Deployment

- [ ] Authentication and data security
- [x] Company-scoped roles and permissions (database foundation)
- [x] PostgreSQL row-level security for tenant metadata
- [x] OpenID Connect identity verification and secure user mapping
- [x] Persistent single-use login attempts and revocable server-side sessions
- [x] OIDC authorization code flow and secure provider integration
- [x] Isolated authentication endpoints, secure cookies and CSRF protection
- [x] Bounded authentication rate limiting and automatic expired-session cleanup
- [x] Multilingual account interface and frontend authentication proxy
- [x] Shared company selector and permission-aware dashboard and navigation
- [x] Persistent document catalog, version history and tenant-scoped archive permissions
- [x] Encrypted local document storage with integrity verification and key rotation
- [x] Transactional archive upload workflow with authorization, verification and idempotent recovery
- [x] Protected archive upload API with bounded file validation and secure key configuration
- [x] Multilingual archive upload interface and authenticated browser proxy
- [x] Read-only archive catalog with scoped access, search, filters and pagination
- [x] Encrypted database and archive backup with isolated recovery validation
- [x] Persistent encrypted development backups with independent restore verification
- [x] [Encrypted development backup export and isolated restore verification](docs/backup-recovery.md)
- [x] [Activity log for company selections, ready versions and audit reviews](docs/activity-log.md)
- [x] [Audited archive searches, downloads, AI comparisons and access denials](docs/activity-log.md#protected-archive-operations)
- [x] [Private authentication activity log](docs/activity-log.md#authentication-events)
- [x] [Audited protected business operations and scoped permission refusals](docs/activity-log.md#protected-business-operations)
- [x] [Multilingual company activity log with restricted review and local filters](docs/activity-log.md#company-activity-view)
- [x] [Versioned synthetic AI evaluation corpus and deterministic screening](docs/ai-evaluation.md)
- [x] [Local AI benchmark harness with model identity and reproducible reports](docs/ai-evaluation.md#local-model-benchmark-644b)
- [x] [RAG source instruction screening and guarded literal invoice extraction](docs/rag-source-guard.md)
- [x] [Deterministic delivery quantity comparison with dual source citations](docs/rag-quantity-comparison.md)
- [x] [Separate bilingual holdout corpus and evaluation harness](docs/ai-holdout.md)
- [x] [Explicit field evidence and excess receipt comparisons](docs/rag-field-evidence.md)
- [x] [Archive index performance baseline](docs/archive-index-performance.md)
- [x] [Bounded and permission-aware archive index reuse](docs/archive-index-cache.md)
- [x] Daily backup scheduling, duplicate prevention and safe retention preview
- [x] Disposable Keycloak integration environment
- [x] Full-stack authentication validation with HTTPS, PostgreSQL and Chromium
- [x] Session-bound company selection and protected business API listener
- [x] Frontend company selection and protected business API integration
- [x] Full-stack protected company workflow validation with Keycloak and Chromium
- [x] Restricted database runtime role and transaction-scoped tenant context
- [x] Continuous integration
- [x] Frontend automated testing infrastructure
- [x] Frontend component and interaction testing
- [x] Mocked API response and error handling tests
- [x] Multilingual component validation
- [ ] Full-stack integration testing
- [x] Browser end-to-end testing with mocked API responses
- [ ] Performance optimization
- [ ] Real-world OCR accuracy evaluation
- [ ] Comprehensive RAG retrieval and factual accuracy evaluation
- [ ] Persistent document indexing and storage
- [ ] Retrieval threshold calibration
- [ ] Docker deployment
- [ ] Production documentation

### Phase 7 — Future Extensions

- [ ] Business process automation
- [ ] Structured invoice data extraction
- [ ] Accounting and financial document analysis
- [ ] Advanced table extraction
- [ ] Advanced image correction
- [ ] Additional document formats
- [ ] Additional languages
- [ ] Advanced AI models and agents
- [ ] Android and iOS applications
- [ ] Desktop application

## Current Limitations

- The application is currently in pre-alpha development.
- Qwen3 1.7B is an experimental model, not the final model.
- AI responses may contain inaccurate information.
- Model performance depends on available computing resources.
- Standard generation uses a default limit of 256 tokens.
- RAG generation uses a limit of 256 tokens.
- User prompts are limited to 2000 characters.
- Truncated responses are detected and rejected.
- Language compliance is not automatically verified.
- Document support is limited to PDF, JPEG and PNG.
- Encrypted PDFs are not supported.
- Animated images are not supported.
- OCR supports Italian and English.
- OCR accuracy depends on image and scan quality.
- OCR is applied to PDF pages without extractable text
  when embedded images are detected.
- Images within PDF pages containing digital text may not be recognized.
- Automatic perspective correction is not implemented.
- Rotation correction is currently based on EXIF metadata.
- Advanced table extraction is not implemented.
- Structured invoice field extraction and validation are not implemented.
- Text chunking is character-based rather than semantic.
- Documents are not permanently stored by the application.
- RAG indexes are rebuilt for each request.
- Persistent vector storage and caching are not implemented.
- Retrieval uses exact matching for structured document identifiers.
- OCR errors may prevent exact identifier matching.
- Page filtering may exclude relevant pages without matching
  identifiers in documents containing multiple identifiers.
- Multiple document identifiers on the same page are not
  independently segmented.
- Exact file duplicates are rejected, but different files may
  contain duplicate information, such as copies of invoice scans.
- Similarity thresholds have not been comprehensively calibrated.
- Validated citations do not guarantee factual accuracy.
- CPU-only inference and model switching may cause high latency.
- RAG quality has only been initially evaluated on synthetic documents.
- The web interface currently includes the AI assistant and document analysis.
- Frontend automated tests use simulated API responses.
- Full-stack authentication testing has passed with Keycloak and Chromium.
- Broader full-stack and cross-browser testing remains pending.
- Camera acquisition depends on browser and device capabilities.
- Persistent identity provider deployment and production security remain pending.
- Native mobile and desktop applications are not yet available.

## Privacy and Security

Development uses local AI inference and OCR within the
development environment.

Synthetic documents are used for testing.

Sensitive documents, credentials and API keys must not be
committed to the repository.

Uploaded documents are processed without permanent application
storage. Temporary upload handling may use disk storage.

Application-level file size limits do not provide comprehensive
protection against resource exhaustion or malicious files.

OCR-generated and AI-generated information, particularly
financial data, must be verified before being used in
business processes.

RAG document contents are treated as untrusted data.
System instructions and structured response validation
reduce some risks, but do not provide comprehensive
protection against prompt injection or malicious documents.

A protected business API listener is implemented. The protected browser flow has been validated. Persistent document access controls remain pending.

The API must not be exposed publicly until appropriate
authentication, resource limits and production security
controls have been implemented.

## License

No license has been assigned at this stage.

## Author

Sacha Giuseppe Broglia

---
