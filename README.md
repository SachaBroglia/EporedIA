# EporedIA

A multilingual AI-powered platform for business operations,
document intelligence and process automation.

## Project Overview

EporedIA is an AI-powered application designed to help businesses
access, analyze and manage information through natural language.

The project follows a modular architecture to support future
web, mobile and desktop applications.

## Development Status

Early development — pre-alpha.

Completed development phases:

- Phase 1 — AI Foundation
- Phase 2 — REST API Backend
- Phase 3 — Document Processing

Next development phase:

- Phase 4 — RAG and Document Intelligence

## Current Features

### Artificial Intelligence

- Python integration with Ollama.
- Local AI response generation.
- Configurable AI model, server URL and timeout.
- Italian and English generation requests.
- HTTP, connection and timeout error handling.
- AI response validation and truncation detection.

### Backend API

- REST API powered by FastAPI.
- Interactive documentation with Swagger UI.
- Request and response validation with Pydantic.
- Application health check endpoint.
- AI generation endpoint.
- PDF upload and processing endpoint.
- Modular API routing.

### Document Intelligence Foundation

- PDF document upload.
- PDF text and metadata extraction.
- Original page reference preservation.
- Configurable text chunking and overlap.
- Character offset tracking.
- Structured document processing responses.
- Invalid, encrypted and empty PDF detection.
- Document processing limits.
- Synthetic business document generation.

### Software Quality

- 63 passing automated test cases.
- Static code analysis with Ruff.
- Consistent code formatting with Black.
- Isolated Python development environment.
- Dependency compatibility verification.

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
| pypdf | PDF extraction | In use |
| python-multipart | File uploads | In use |
| ReportLab | Synthetic PDF generation | Development |
| pytest | Automated testing | In use |
| HTTPX2 | API testing | In use |
| Ruff | Static code analysis | In use |
| Black | Code formatting | In use |
| Git | Version control | In use |
| GitHub Codespaces | Development environment | In use |
| Embeddings | Semantic representation | Planned |
| Vector database | Semantic search | Planned |
| RAG | Document intelligence | Planned |
| React / Next.js | Web interface | Proposed |
| i18n | Internationalization | Planned |
| Docker | Deployment | Planned |
| GitHub Actions | Continuous integration | Planned |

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
│       │   └── ollama_client.py
│       └── documents/
│           ├── __init__.py
│           ├── pdf_extractor.py
│           ├── text_chunker.py
│           └── router.py
├── examples/
│   └── documents/
├── scripts/
│   └── generate_sample_pdfs.py
├── tests/
│   ├── test_api.py
│   ├── test_ollama_client.py
│   ├── test_pdf_extractor.py
│   ├── test_text_chunker.py
│   └── test_documents_api.py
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

### Document Processing Pipeline

```text
PDF upload
    ↓
Document validation
    ↓
Text and metadata extraction
    ↓
Page-aware text chunking
    ↓
Structured JSON response
```

### Planned RAG Pipeline

```text
Document processing
    ↓
Embeddings
    ↓
Vector storage
    ↓
Semantic search
    ↓
Relevant context retrieval
    ↓
AI response generation
    ↓
Source citations
```

## Getting Started

### Requirements

- Python (tested with version 3.14.2)
- Git
- Ollama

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

### Start Ollama

Start Ollama in a separate terminal:

```bash
ollama serve
```

Download the experimental AI model from another terminal:

```bash
ollama pull qwen3:1.7b
```

### Start the Backend

From the repository root, with the virtual environment activated:

```bash
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

The reload option is intended for development only.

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
| POST | /documents/upload | Extract and chunk a PDF |

### Health Check

```bash
curl http://127.0.0.1:8000/health
```

The health endpoint verifies backend availability,
not the availability of the Ollama server.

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

Upload a PDF using Swagger UI or curl:

```bash
curl -X POST http://127.0.0.1:8000/documents/upload \
  -F "file=@examples/documents/fattura_001.pdf"
```

The response includes:

- Filename.
- Document title and author.
- Number of pages.
- Extracted text for each page.
- Number of generated chunks.
- Original page references.
- Chunk text and character offsets.

Document upload does not require Ollama to be running.

### HTTP Response Codes

| Code | Meaning |
|---|---|
| 200 | Successful request |
| 413 | PDF exceeds the maximum file size |
| 415 | Unsupported document extension |
| 422 | Invalid request or unprocessable PDF |
| 502 | AI generation failed |

## Synthetic Business Documents

EporedIA includes a generator for fictional business documents
in Italian and English.

| Document | Language | Pages |
|---|---|---:|
| fattura_001.pdf | Italian | 1 |
| contratto_fornitura_001.pdf | Italian | 2 |
| purchase_order_001.pdf | English | 1 |
| business_report_001.pdf | English | 2 |
| procedura_aziendale_001.pdf | Italian | 1 |

All documents contain fictional data and are intended for
development, demonstrations and testing.

Install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Generate the example documents:

```bash
python scripts/generate_sample_pdfs.py
```

The generated files are located in `examples/documents/`.

## Development and Testing

Install application and development dependencies:

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

### Automated Tests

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
| Total | 63 |

Tests cover:

- AI response generation and error handling.
- API request and response validation.
- PDF text and metadata extraction.
- Invalid and encrypted PDF detection.
- Document processing limits.
- Page reference preservation.
- Text chunking and overlap.
- File upload validation.
- HTTP error responses.

Tests use mocked AI responses and synthetic PDF documents
generated in memory.

Neither Ollama nor Uvicorn needs to be running.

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

### Testing Limitations

Automated tests validate software behavior and API contracts.

They do not measure AI factual accuracy, linguistic quality
or comprehensive application security.

## Configuration

### AI Engine Configuration

| Variable | Default | Description |
|---|---|---|
| OLLAMA_URL | http://127.0.0.1:11434 | Ollama server URL |
| OLLAMA_MODEL | qwen3:1.7b | AI model identifier |
| OLLAMA_TIMEOUT | 120 | HTTP timeout in seconds |

### AI Generation Parameters

| Parameter | Current Value |
|---|---|
| Temperature | 0.2 |
| Maximum generated tokens | 100 |
| Thinking mode | Disabled |
| Streaming | Disabled |

Generation parameters are currently defined in the Python client.

### Backend Configuration

| Parameter | Development Value |
|---|---|
| Host | 127.0.0.1 |
| Port | 8000 |
| Auto-reload | Enabled |
| API version | 0.1.0 |
| Maximum prompt length | 2000 characters |
| Supported languages | Italian, English |

### Document Processing Configuration

| Parameter | Current Value |
|---|---:|
| Maximum PDF size | 10 MiB |
| Maximum PDF pages | 200 |
| Maximum extracted characters | 1,000,000 |
| Default chunk size | 800 characters |
| Default chunk overlap | 120 characters |

Document processing limits are currently defined in the
PDF extractor and text chunker modules.

These limits are not a complete security boundary.

## Language Support

Current AI generation request languages:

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
- [x] Initial modular architecture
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

### Phase 3 — Document Processing

- [x] PDF document upload
- [x] Text extraction
- [x] Document metadata extraction
- [x] Page reference preservation
- [x] Configurable text chunking
- [x] Chunk character offset tracking
- [x] Document validation and error handling
- [x] Synthetic business documents
- [x] Document processing tests
- [x] Document API tests

### Phase 4 — RAG and Document Intelligence

- [ ] Embeddings
- [ ] Vector storage
- [ ] Semantic search
- [ ] Retrieval-Augmented Generation (RAG)
- [ ] Document source citations
- [ ] AI response quality evaluation

### Phase 5 — Multilingual Web Application

- [ ] Frontend architecture
- [ ] Responsive user interface
- [ ] Italian and English localization
- [ ] Language selection
- [ ] Document management interface
- [ ] AI conversation interface

### Phase 6 — Quality, Security and Deployment

- [ ] Authentication and data security
- [ ] Continuous integration
- [ ] Performance optimization
- [ ] Docker deployment
- [ ] Production documentation

### Phase 7 — Future Extensions

- [ ] Business process automation
- [ ] Accounting and financial document analysis
- [ ] OCR and scanned document processing
- [ ] Advanced table extraction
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
- Response generation is limited to 100 tokens.
- User prompts are limited to 2000 characters.
- Truncated responses are detected and rejected.
- Language compliance is not automatically verified.
- Only PDFs with extractable text are supported.
- Encrypted PDFs are not supported.
- OCR and advanced table extraction are not available.
- Text chunking is character-based rather than semantic.
- Documents are not permanently stored by the application.
- Embeddings, semantic search and RAG are not yet implemented.
- AI generation is not yet connected to uploaded documents.
- The graphical user interface is not yet available.
- Authentication and production security are not implemented.
- Mobile and desktop applications are not yet available.

## Privacy and Security

Development uses local AI inference within the development
environment.

Synthetic documents are used for testing.

Sensitive documents, credentials and API keys must not be
committed to the repository.

Uploaded documents are processed without permanent application
storage. Temporary upload handling may use disk storage.

The API must not be exposed publicly until appropriate
authentication, resource limits and production security
controls have been implemented.

## License

No license has been assigned at this stage.

## Author

Sacha Giuseppe Broglia

---

EporedIA is inspired by Eporedia, the ancient name of Ivrea, Italy.