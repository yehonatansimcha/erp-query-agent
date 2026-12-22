# Project: ERP questions agent

## Overview
Course project. A sales or operations manager asks a question in Hebrew. One agent with three
tools reads a read-only Northwind SQLite database and returns a summary, a table and the SQL.
Single user, one task. Out of scope: writing to the database, several agents, complex charts.

## Stack
Python 3.11+, Streamlit, the openai SDK against any OpenAI-compatible provider, sqlite3, pytest, ruff.

## Code conventions
- Type hints on every function. One-line docstring on every public function.
- snake_case, verb first. Code, comments and the system prompt in English; UI text in Hebrew.
- A tool returns a JSON-ready dict and never raises. Failure is `{"error": "..."}`.

## Structure
- data/download.py: fetches the pinned database and verifies its SHA-256
- erp_agent/db.py: read-only connection and SQL checks. All safety rules are here
- erp_agent/tools.py: the three tools and their schemas
- erp_agent/llm.py, config.py, config/models.json: provider client and model list
- erp_agent/prompts.py, agent.py, grounding.py: prompt, loop, check that numbers have a source
- erp_agent/ui.py, app.py: Streamlit app
- evaluation/: questions, grading in code, statistics, runner, injection attempt, results
- tests/: one file per area. Tests never call a real model

## Do / Don't
- Do: keep 2-4 tools. Do every calculation in SQL, not in the model.
- Do: change models only in config/models.json.
- Don't: weaken db.py or move a safety rule into the prompt.
- Don't: write a key anywhere except .env or the platform's Secrets.
- Don't: change the prompt, tools or questions between two models of one comparison.
- Don't: edit files in evaluation/results by hand.
- Don't: add dependencies without asking first.
- Don't: commit to main. One branch and one Pull Request per change, reviewed by the other member.

## Testing
Run `ruff check .`, `ruff format --check .` and `pytest` before finishing. All must pass.
