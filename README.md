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

The initial Python integration with a local Large Language Model
(LLM) has been implemented and manually tested.

## Current Features

- Python integration with Ollama.
- Local AI response generation.
- Configurable AI model, server URL and timeout.
- HTTP, connection and timeout error handling.
- JSON response validation.
- Detection of invalid, empty and truncated responses.
- REST API powered by FastAPI.
- Interactive API documentation with Swagger UI.
- Application health check endpoint.
- AI generation endpoint.
- Request and response validation with Pydantic.
- Italian and English AI generation support.
- Automated testing with 23 passing test cases.
- Static code analysis with Ruff.
- Consistent code formatting with Black.
- Isolated Python development environment.

## Technology Stack

| Technology | Purpose | Status |
|---|---|---|
| Python | Backend development | In use |
| Ollama | Local AI inference | In use |
| Qwen3 | Large Language Model | Experimental |
| FastAPI | Backend REST API | In use |
| Uvicorn | ASGI application server | In use |
| Pydantic | Data validation | In use |
| Swagger UI / OpenAPI | Interactive API documentation | In use |
| pytest | Automated testing | In use |
| HTTPX2 | API testing | In use |
| Ruff | Static code analysis | In use |
| Black | Code formatting | In use |
| Git | Version control | In use |
| GitHub Codespaces | Development environment | In use |
| React / Next.js | Web interface | Proposed |
| RAG | Document intelligence | Planned |
| i18n | Internationalization | Planned |
| Docker | Containerization and deployment | Planned |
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
│       └── ai/
│           ├── __init__.py
│           └── ollama_client.py
├── tests/
│   ├── test_api.py
│   └── test_ollama_client.py
├── .gitignore
├── README.md
├── requirements.txt
└── requirements-dev.txt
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

Access the interactive API documentation:

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

When using GitHub Codespaces, forward port 8000 and keep
its visibility private.

### Available Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Check backend availability |
| POST | /generate | Generate an AI response |

### Example AI Request

```json
{
  "prompt": "What is a business invoice?",
  "language": "en"
}
```

Supported language codes:

- `it` — Italian
- `en` — English

### Security Notice

The API is currently intended for local development and testing.
Authentication and production security are not yet implemented.
Do not expose the API publicly or submit sensitive business data.

## Development and Testing

Install the application and development dependencies:

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

### Automated Tests

```bash
python -m pytest -v
```

The current test suite contains 23 passing test cases:

| Component | Passing tests |
|---|---:|
| Ollama client | 15 |
| FastAPI endpoints | 8 |
| Total | 23 |

Test coverage includes:

- AI response generation.
- HTTP request parameters.
- Connection errors and timeouts.
- JSON and response validation.
- Truncated response detection.
- API health check.
- Italian and English generation requests.
- Invalid prompt and language validation.
- AI service error handling.

Tests use mocking and FastAPI TestClient with HTTPX2.
Neither Ollama nor Uvicorn needs to be running.

### Static Code Analysis

```bash
python -m ruff check backend tests
```

### Code Formatting

Check code formatting:

```bash
python -m black --check backend tests
```

Apply automatic formatting:

```bash
python -m black backend tests
```

### Testing Limitations

Automated tests validate software behavior and API contracts.
They do not measure the factual accuracy or linguistic quality
of the AI model.

## Configuration

### AI Engine Configuration

The Ollama client supports the following environment variables:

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

Backend host, port and reload mode are configured through
the Uvicorn startup command.

## Language Support

The initial release will target:

- Italian
- English

Future releases may include Spanish, French, German,
Portuguese and additional languages.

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

- [ ] PDF document upload
- [ ] Text extraction
- [ ] Document metadata management
- [ ] Page reference preservation
- [ ] Text chunking
- [ ] Document processing tests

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
- [ ] Additional languages
- [ ] Advanced AI models and agents
- [ ] Android and iOS applications
- [ ] Desktop application

## Current Limitations

- The application is currently in pre-alpha development.
- Qwen3 1.7B is an experimental model, not the final model.
- AI responses may contain inaccurate or incomplete information.
- Model loading and inference times depend on available computing resources.
- Response generation is currently limited to 100 tokens.
- User prompts are limited to 2000 characters.
- Truncated responses are detected and rejected.
- Italian and English generation is supported through prompt instructions,
  but language compliance is not automatically verified.
- Automated tests validate software behavior, not AI model accuracy.
- Document processing, embeddings and RAG are not yet implemented.
- The graphical user interface is not yet available.
- Authentication and production security are not yet implemented.
- The API is intended for development and testing only.
- Mobile and desktop applications are not yet available.

## Privacy and Security

Development uses local AI inference within the development
environment. Sensitive documents, credentials and API keys
must not be committed to the repository.

## License

No license has been assigned at this stage.

## Author

Sacha Giuseppe Broglia

---

EporedIA is inspired by Eporedia, the ancient name of Ivrea, Italy.