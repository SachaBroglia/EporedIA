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
- Basic HTTP and connection error handling.
- Isolated Python development environment.

## Technology Stack

| Technology | Purpose | Status |
|---|---|---|
| Python | Backend development | In use |
| Ollama | Local AI inference | In use |
| Qwen3 | Large Language Model | Experimental |
| Git | Version control | In use |
| GitHub Codespaces | Development environment | In use |
| FastAPI | Backend REST API | Planned |
| React / Next.js | Web interface | Proposed |
| pytest | Automated testing | Planned |
| RAG | Document intelligence | Planned |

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
├── .gitignore
└── README.md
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
- [x] Local AI model integration
- [x] Basic error handling
- [ ] Automated testing
- [ ] Backend REST API
- [ ] Document processing
- [ ] Semantic search and embeddings
- [ ] Retrieval-Augmented Generation (RAG)
- [ ] Document source citations
- [ ] Multilingual web interface
- [ ] Business process automation
- [ ] Mobile and desktop deployment

## Current Limitations

- AI responses may contain inaccurate or incomplete information.
- Model loading times depend on available computing resources.
- Response generation is currently limited to 100 tokens.
- Automated tests have not yet been implemented.
- Document processing and RAG are not yet available.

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