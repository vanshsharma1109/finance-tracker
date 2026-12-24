# Finance tracker

A personal finance tracker built with Flask, SQLite, HTML and CSS.

## Features
- Add, edit and delete income and expenses
- Monthly budgets per category, with overspending shown
- Category breakdown, savings rate and six-month trend
- CSV export

## Run it
```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000. The database is created on first use.

Set `CURRENCY` to change the symbol (default ₹). Set `SECRET_KEY` to keep sessions across restarts.

## Design choices
- Money is stored as integers to avoid rounding errors.
- There is no login, so run it on your own computer only. Don't put it online as it is.
