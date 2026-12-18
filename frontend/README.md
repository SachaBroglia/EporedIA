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

Document uploads and camera acquisition are planned.
Authentication and production security are not yet implemented.

Do not expose development services publicly.
