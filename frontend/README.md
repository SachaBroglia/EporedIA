# EporedIA — Web Application

Multilingual web interface for the EporedIA AI-powered business platform.

## Technology Stack

- Next.js
- React
- TypeScript
- Tailwind CSS
- ESLint
- Vitest
- React Testing Library
- jsdom
- Playwright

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

## Authentication

- Multilingual account interface.
- Server-side authentication proxy.
- Session verification and logout controls.
- [Authentication configuration](../docs/frontend-authentication.md).
- [Keycloak integration lab](../docs/keycloak-lab.md).
- Validated login, session persistence, logout and rejection of unregistered identities.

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

## Automated Testing

The frontend includes 252 automated Vitest tests and 22 browser tests.

| Area | Tests |
|---|---:|
| Document intelligence interface | 38 |
| AI assistant interface | 34 |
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

Tests cover both Italian and English interfaces.

Run all tests:

    npm test

Run tests in watch mode:

    npm run test:watch

The test suite uses mocked API responses and a simulated
browser environment. FastAPI and Ollama are not required.

## Browser End-to-End Tests

Playwright provides 22 automated browser tests covering
navigation, localization, assistant interactions,
document intelligence and mobile behavior.

    npm exec -- playwright install --with-deps --only-shell chromium
    npm run build
    npm run test:e2e

Tests use Chromium and mocked API responses.

Both Vitest and Playwright are included in GitHub Actions.

## Quality Checks

    npm run lint
    npm exec -- tsc --noEmit
    npm test
    npm run build

## Development Dependencies

ESLint 9 is temporarily retained for plugin compatibility.
Migration to a supported ESLint release remains pending.

## Current Limitations

This application is a pre-alpha development prototype.
Assistant requests are independent and history is temporary.
Initial model loading may cause request timeouts.

Documents and indexes are temporary.
Camera behavior depends on the device and browser.
Canceling a request may not stop backend inference.
Full-stack authentication testing has passed with Keycloak and Chromium.
Broader full-stack and cross-browser testing remains pending.
Automated component tests do not validate actual AI accuracy.
The account interface and authentication proxy are implemented.
Persistent provider deployment and production security remain pending.

Do not expose development services publicly.
