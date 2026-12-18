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
- Phase 3 — Document Processing and OCR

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
- Unified multiformat document upload API.
- Modular API routing.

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

### Software Quality

- 107 passing automated test cases.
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
| Embeddings | Semantic representation | Planned |
| Vector storage | Semantic search | Planned |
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
│           ├── models.py
│           ├── pdf_extractor.py
│           ├── pdf_ocr.py
│           ├── ocr_extractor.py
│           ├── text_chunker.py
│           └── router.py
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
│   └── test_multiformat_api.py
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

Download the experimental AI model:

```bash
ollama pull qwen3:1.7b
```

Ollama is required for AI generation, but not for document
processing or OCR.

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
| POST | /documents/upload | Extract and chunk a document |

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

### HTTP Response Codes

| Code | Meaning |
|---|---|
| 200 | Successful request |
| 413 | Document exceeds the maximum file size |
| 415 | Unsupported document extension |
| 422 | Invalid request or unprocessable document |
| 502 | AI generation failed |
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
| Image OCR | 15 |
| Scanned and mixed PDF processing | 14 |
| Multiformat document API | 15 |
| Total | 107 |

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

Automated tests use mocked AI and OCR responses,
synthetic documents and actual PDF rendering.

Neither Ollama nor Uvicorn needs to be running.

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

They do not measure comprehensive AI factual accuracy,
linguistic quality, OCR accuracy or application security.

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

Current AI generation request languages:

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
- [ ] Camera-based document acquisition
- [ ] Image and document upload interface

### Phase 6 — Quality, Security and Deployment

- [ ] Authentication and data security
- [ ] Continuous integration
- [ ] Performance optimization
- [ ] Real-world OCR accuracy evaluation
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
- Response generation is limited to 100 tokens.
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
- Embeddings, semantic search and RAG are not yet implemented.
- AI generation is not yet connected to uploaded documents.
- The graphical user interface is not yet available.
- Camera-based acquisition is not yet implemented.
- Authentication and production security are not implemented.
- Mobile and desktop applications are not yet available.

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

OCR-generated information, particularly financial data,
must be verified before being used in business processes.

The API must not be exposed publicly until appropriate
authentication, resource limits and production security
controls have been implemented.

## License

No license has been assigned at this stage.

## Author

Sacha Giuseppe Broglia

---

EporedIA is inspired by Eporedia, the ancient name of Ivrea, Italy.