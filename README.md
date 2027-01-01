# Book API (TypeScript)

A REST API for books, with audit logs, written in TypeScript.

## Features

- List books: `GET /api/getBooks`
- Create a book: `POST /api/createBook`
- Read audit logs: `GET /api/getAudit`
- Optional error reporting with Airbrake

## Built with

TypeScript, Node.js, Express, MongoDB, Mongoose

## Run locally

1. Copy `.env.example` to `.env` and fill in the values.
2. Install and start:

   ```sh
   npm install
   npm run build
   npm start
   ```
