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
- Configurable AI model and server URL.
- Configurable request timeout.
- HTTP, connection and timeout error handling.
- JSON response validation.
- Detection of invalid, empty and truncated responses.
- Automated unit testing with 15 passing test cases.
- Static code analysis with Ruff.
- Consistent code formatting with Black.
- Isolated Python development environment.

## Technology Stack

| Technology | Purpose | Status |
|---|---|---|
| Python | Backend development | In use |
| Ollama | Local AI inference | In use |
| Qwen3 | Large Language Model | Experimental |
| Git | Version control | In use |
| GitHub Codespaces | Development environment | In use |
| pytest | Automated testing | In use |
| Ruff | Static code analysis | In use |
| Black | Code formatting | In use |
| FastAPI | Backend REST API | Planned |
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
│       └── ai/
│           ├── __init__.py
│           └── ollama_client.py
├── tests/
│   └── test_ollama_client.py
├── .gitignore
├── README.md
└── requirements-dev.txt
```

## Getting Started

### Requirements

- Python (tested with version 3.14.2)
- Git
- Ollama

### Environment Setup

```bash
python -m venv .venv
source .venv/bin/activate
```

With Ollama installed, start its server in a separate terminal:

```bash
ollama serve
```

Download the experimental AI model:

```bash
ollama pull qwen3:1.7b
```

### Test the AI Client

From the repository root, run:

```bash
python -c "from backend.app.ai.ollama_client import generate_response; print(generate_response('What is a business invoice?'))"
```

## Development and Testing

Install the development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

### Automated Tests

```bash
python -m pytest -v
```

The current test suite contains 15 passing test cases covering
AI response generation, request parameters, connection errors,
timeouts, HTTP errors and response validation.

Tests use mocking to simulate Ollama responses without requiring
a running AI server.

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

## Configuration

The AI client supports the following environment variables:

| Variable | Default |
|---|---|
| OLLAMA_URL | http://127.0.0.1:11434 |
| OLLAMA_MODEL | qwen3:1.7b |
| OLLAMA_TIMEOUT | 120 |

## Language Support

The initial release will target:

- Italian
- English

Future releases may include Spanish, French, German,
Portuguese and additional languages.

## Development Roadmap

- [x] Development environment setup
- [x] Repository initialization
- [x] Initial modular architecture
- [x] Local AI model integration
- [x] Configurable AI client
- [x] Error and timeout handling
- [x] AI response validation
- [x] Automated unit testing
- [x] Static code analysis and formatting
- [ ] Backend REST API with FastAPI
- [ ] Document processing
- [ ] Semantic search and embeddings
- [ ] Retrieval-Augmented Generation (RAG)
- [ ] Document source citations
- [ ] AI response quality evaluation
- [ ] Multilingual web interface
- [ ] Authentication and data security
- [ ] Continuous integration
- [ ] Business process automation
- [ ] Docker deployment
- [ ] Mobile and desktop deployment

## Current Limitations

- The application is currently in pre-alpha development.
- Qwen3 1.7B is an experimental model, not the final model.
- AI responses may contain inaccurate or incomplete information.
- Model loading and inference times depend on available computing resources.
- Response generation is currently limited to 100 tokens.
- Truncated responses are detected and rejected.
- Automated tests validate the AI client, not the accuracy of the AI model.
- Document processing, semantic search and RAG are not yet available.
- The REST API and graphical user interface are not yet implemented.
- Authentication and production security are not yet implemented.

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