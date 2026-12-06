# Burhan Nexus Rental Management

Offline Windows desktop software for businesses that rent out equipment, machinery, tools and electronics
(drill machines, compressors, generators, scaffolding ...) and also sell products.

**Developed by Burhan Nexus** · +92 347 5093446 · ziaullah.046@gmail.com

## Download

The newest installer is always on the **Releases** page: `BNRentalManagement-Setup.exe`
(tag `windows-latest`). Every push to `main` runs all tests and builds it again.

## Features

| Area | What it does |
|---|---|
| First start | Mandatory Company Registration (name, owner, mobile, address, email, logo) with a permanent UUID **Company ID**, plus the administrator login |
| Licence | 7-day free trial, then an offline License Key bound to the computer (1 month / 1 year / lifetime) |
| Dashboard | Stock, rented, repair, damaged, active / overdue rentals, today's rentals, returns, income, sales, pending payments, customers, alerts, recent rentals and sales |
| Inventory | Auto item codes, categories, brand/model/serial/barcode, picture, quantities by state (available, rented, damaged, under repair, missing), purchase / sale price, deposit, per-item rental prices for every duration, per-item late-fee rule, stock adjustments, stock / maintenance / rental history |
| Durations | Hourly, Half Day, Full Day, Multiple Days, Weekly, Monthly, Custom - add, edit or remove your own; no prices are predefined |
| Customers | Name, Father Name, CNIC, Mobile, Address (in that order), auto Customer ID, CNIC duplicate protection, search by name / CNIC / mobile, full account: rentals, sales, payments, damage and late history, ledger, statement |
| New Rental | Several items and quantities in one rental, each with its own duration, rate, start and expected return; extra hours; discount, additional charges, security deposit, advance (Cash / Bank / JazzCash / EasyPaisa ...); prevents issuing unavailable stock |
| Printing | A4 Rental Agreement with terms and signature spaces; rental, return, payment and sale receipts on A4 or 80 / 58 mm thermal; customer statement; any Windows printer |
| Active Rentals | Active, Due Today, Overdue, Partially Returned, Completed, Cancelled - search, filter, sort, details |
| Extension | Per item, charges the extra periods, keeps the original return time and the full extension history |
| Returns | Search by Rental ID, name, CNIC, mobile or item code; partial returns; Good / Damaged / Under Repair / Missing; late charges by configurable rules; damage, missing, repair, other charges, discount; deposit applied or refunded; payment; return receipt |
| Payments | Advance, partial, final, additional, refunds, deposit collection / refund / adjustment; permanent ledger (reversals instead of deletion); payment allocation to specific transactions |
| Sales & POS | Barcode / code entry, cash or credit sales, invoice; shares stock with rentals without double counting |
| Accounts | Rental income, recoveries, sales, cost of sales, expenses, profit (not cash!), cash in hand, receivables, deposit liability, daily closing, monthly summary |
| Maintenance | Damage, repair, repair cost (as expense), write-off; missing items resolved as Found or Written Off |
| Reports | 19 reports with date filters, print, PDF and Excel export |
| Settings | Company, durations, late fees, invoice and printer, currency (PKR), backup and restore, users and roles, password, licence |
| Safety | SQLite with transactions, database triggers that forbid deleting payments / charges / rentals / sales, stock-state constraints, numbered migrations with a copy before every update, validated backups (checksum + integrity check), safety copy before restore |

## Technology

Python 3.12 · PySide6 (Qt) · SQLite · ReportLab (PDF) · openpyxl (Excel) · PyInstaller + Inno Setup.
Same platform as Burhan Nexus Business Manager.

```
main.py                    start: licence -> registration -> login -> main window
rental/config.py           version, data folder (D:\BurhanNexusRentalData, else C:\)
rental/money.py            money is stored in whole paisa (integers) - no rounding drift
rental/db/                 SQLite connection, transactions, migrations
rental/services/           all business rules (no UI code) - fully tested
rental/ui/                 PySide6 screens
tests/                     automated tests (financial, inventory, backup, documents, UI)
tools/keygen_gui.py        License Key Generator (owner only)
```

## Build instructions

Automatic: push to `main` (or Actions > *Build Windows installer* > *Run workflow*). GitHub runs every test and
produces `BNRentalManagement-Setup.exe` (Releases page and the run's artifacts) and `BNRentalKeyGenerator.exe`
(run artifacts only).

By hand on Windows:

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                       # all tests
python main.py                         # run without building
pyinstaller --noconfirm --onedir --windowed --name BNRentalManagement --icon assets/app.ico --add-data "assets;assets" main.py
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
```

Set the environment variable `BN_RENTAL_DATA` to a folder to run with separate test data.

## License keys (owner)

The program contains only the **public** key. Keys are made with your private key file `license_private.key`
(never put it in this repository). The same Key Generator and private key as Business Manager work here too:
this product computes its **Machine Code** differently, so a Business Manager key never unlocks this program
and the other way round. Run `BNRentalKeyGenerator.exe` (or `python tools/keygen_gui.py`) next to your
`license_private.key`, paste the customer's Machine Code, choose 1 month / 1 year / lifetime.

## Updates without data loss

The data lives outside the program folder. New versions only add numbered migrations
(`rental/db/migrations.py`); before migrating, the old database is copied to `backups/pre-update-*.db`.
Released migrations are never edited.

See `docs/USER_GUIDE.md` for the user manual.
