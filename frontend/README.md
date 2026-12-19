# EporedIA — Web Application

Multilingual web interface for the EporedIA AI-powered business platform.

## Technology Stack

- Next.js
- React
- TypeScript
- Tailwind CSS
- ESLint

## Current Features

- Responsive dashboard.
- Italian and English localization.
- AI assistant connected to FastAPI and Ollama.
- Temporary interaction history.
- Request validation and error handling.
- PDF, JPEG and PNG uploads.
- Drag-and-drop file selection.
- Camera acquisition on supported mobile devices.
- RAG-powered question answering with source citations.
- Expandable document excerpts.

## Development Setup

Start Ollama and the Python backend as described in the main project README.

From the frontend directory, install dependencies:

    npm ci

Start the development server:

    npm run dev

The application is available at http://localhost:3000.

## Backend Configuration

The server-side environment variable EPOREDIA_BACKEND_URL
defaults to http://127.0.0.1:8000.

## Quality Checks

    npm run lint
    npm run build

## Current Limitations

This application is a pre-alpha development prototype.
Assistant requests are independent and history is temporary.
Initial model loading may cause request timeouts.

Documents and indexes are temporary.
Camera behavior depends on the device and browser.
Canceling a request may not stop backend inference.
Automated frontend integration tests are pending.
Authentication and production security are not yet implemented.

Do not expose development services publicly.
