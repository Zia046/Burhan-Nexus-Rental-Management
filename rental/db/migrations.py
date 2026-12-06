"""Numbered database migrations.

Rules (so updates never lose data):
  * Migrations only ever ADD. A released migration is never edited or removed; changes go in a new number.
  * Every migration runs inside one transaction together with its row in schema_migrations.
  * Before migrating an existing database, connection.open_db() makes a copy in backups/ (pre-update).

Money columns hold whole paisa (INTEGER). Date-times are local time text 'YYYY-MM-DD HH:MM:SS'.
"""

M001 = r"""
CREATE TABLE company (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    company_uid     TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    owner_name      TEXT NOT NULL,
    mobile          TEXT NOT NULL,
    address         TEXT NOT NULL,
    email           TEXT NOT NULL DEFAULT '',
    logo_path       TEXT NOT NULL DEFAULT '',
    registered_at   TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE users (
    id              INTEGER PRIMARY KEY,
    username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name       TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('admin','manager','operator')),
    password_hash   TEXT NOT NULL,
    salt            TEXT NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE counters (
    name  TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);

CREATE TABLE categories (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE inventory_items (
    id                INTEGER PRIMARY KEY,
    code              TEXT NOT NULL UNIQUE,
    name              TEXT NOT NULL,
    category_id       INTEGER REFERENCES categories(id),
    brand             TEXT NOT NULL DEFAULT '',
    model             TEXT NOT NULL DEFAULT '',
    serial_no         TEXT NOT NULL DEFAULT '',
    barcode           TEXT NOT NULL DEFAULT '',
    description       TEXT NOT NULL DEFAULT '',
    image_path        TEXT NOT NULL DEFAULT '',
    is_rentable       INTEGER NOT NULL DEFAULT 1,
    is_sellable       INTEGER NOT NULL DEFAULT 0,
    total_qty         INTEGER NOT NULL DEFAULT 0 CHECK (total_qty >= 0),
    available_qty     INTEGER NOT NULL DEFAULT 0 CHECK (available_qty >= 0),
    rented_qty        INTEGER NOT NULL DEFAULT 0 CHECK (rented_qty >= 0),
    damaged_qty       INTEGER NOT NULL DEFAULT 0 CHECK (damaged_qty >= 0),
    repair_qty        INTEGER NOT NULL DEFAULT 0 CHECK (repair_qty >= 0),
    missing_qty       INTEGER NOT NULL DEFAULT 0 CHECK (missing_qty >= 0),
    purchase_price    INTEGER NOT NULL DEFAULT 0 CHECK (purchase_price >= 0),
    sale_price        INTEGER NOT NULL DEFAULT 0 CHECK (sale_price >= 0),
    security_deposit  INTEGER NOT NULL DEFAULT 0 CHECK (security_deposit >= 0),
    extra_hour_charge INTEGER NOT NULL DEFAULT 0 CHECK (extra_hour_charge >= 0),
    late_fee_mode     TEXT NOT NULL DEFAULT 'default',
    late_fee_amount   INTEGER NOT NULL DEFAULT 0 CHECK (late_fee_amount >= 0),
    late_grace_minutes INTEGER NOT NULL DEFAULT -1,
    low_stock_level   INTEGER NOT NULL DEFAULT 0,
    condition         TEXT NOT NULL DEFAULT 'Good',
    status            TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active','Inactive')),
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    CHECK (total_qty = available_qty + rented_qty + damaged_qty + repair_qty + missing_qty)
);
CREATE INDEX ix_items_name ON inventory_items(name);
CREATE INDEX ix_items_barcode ON inventory_items(barcode);

CREATE TABLE rental_rate_types (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    unit_minutes  INTEGER NOT NULL CHECK (unit_minutes >= 0),
    is_custom     INTEGER NOT NULL DEFAULT 0,
    sort_order    INTEGER NOT NULL DEFAULT 0,
    active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE rental_rates (
    id            INTEGER PRIMARY KEY,
    item_id       INTEGER NOT NULL REFERENCES inventory_items(id),
    rate_type_id  INTEGER NOT NULL REFERENCES rental_rate_types(id),
    price         INTEGER NOT NULL CHECK (price >= 0),
    UNIQUE (item_id, rate_type_id)
);

CREATE TABLE customers (
    id            INTEGER PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    father_name   TEXT NOT NULL DEFAULT '',
    cnic          TEXT NOT NULL UNIQUE,
    mobile        TEXT NOT NULL,
    address       TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX ix_customers_name ON customers(name);
CREATE INDEX ix_customers_mobile ON customers(mobile);

CREATE TABLE rentals (
    id              INTEGER PRIMARY KEY,
    rental_no       TEXT NOT NULL UNIQUE,
    customer_id     INTEGER NOT NULL REFERENCES customers(id),
    issued_at       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Completed','Cancelled')),
    notes           TEXT NOT NULL DEFAULT '',
    created_by      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    completed_at    TEXT NOT NULL DEFAULT '',
    cancelled_at    TEXT NOT NULL DEFAULT '',
    cancel_reason   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_rentals_customer ON rentals(customer_id);
CREATE INDEX ix_rentals_issued ON rentals(issued_at);

CREATE TABLE rental_items (
    id                    INTEGER PRIMARY KEY,
    rental_id             INTEGER NOT NULL REFERENCES rentals(id),
    item_id               INTEGER NOT NULL REFERENCES inventory_items(id),
    qty                   INTEGER NOT NULL CHECK (qty > 0),
    rate_type_id          INTEGER REFERENCES rental_rate_types(id),
    rate_type_name        TEXT NOT NULL,
    unit_minutes          INTEGER NOT NULL,
    duration_value        REAL NOT NULL CHECK (duration_value > 0),
    rate                  INTEGER NOT NULL CHECK (rate >= 0),
    extra_hours           REAL NOT NULL DEFAULT 0 CHECK (extra_hours >= 0),
    extra_hour_rate       INTEGER NOT NULL DEFAULT 0 CHECK (extra_hour_rate >= 0),
    line_total            INTEGER NOT NULL CHECK (line_total >= 0),
    start_at              TEXT NOT NULL,
    original_return_at    TEXT NOT NULL,
    expected_return_at    TEXT NOT NULL,
    resolved_qty          INTEGER NOT NULL DEFAULT 0,
    CHECK (resolved_qty >= 0 AND resolved_qty <= qty)
);
CREATE INDEX ix_rental_items_rental ON rental_items(rental_id);
CREATE INDEX ix_rental_items_item ON rental_items(item_id);

-- Every amount a customer owes on a rental is one row here (rental lines, extensions, late, damage ... and
-- discounts as negative rows). The rental total is always SUM(amount); nothing is ever overwritten.
CREATE TABLE rental_charges (
    id          INTEGER PRIMARY KEY,
    rental_id   INTEGER NOT NULL REFERENCES rentals(id),
    kind        TEXT NOT NULL CHECK (kind IN ('rental','extension','additional','late','damage','missing',
                                              'repair','other','discount','cancellation')),
    amount      INTEGER NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    ref_type    TEXT NOT NULL DEFAULT '',
    ref_id      INTEGER,
    charged_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_rental_charges_rental ON rental_charges(rental_id);
CREATE INDEX ix_rental_charges_at ON rental_charges(charged_at);

CREATE TABLE rental_extensions (
    id              INTEGER PRIMARY KEY,
    rental_id       INTEGER NOT NULL REFERENCES rentals(id),
    rental_item_id  INTEGER NOT NULL REFERENCES rental_items(id),
    old_return_at   TEXT NOT NULL,
    new_return_at   TEXT NOT NULL,
    amount          INTEGER NOT NULL CHECK (amount >= 0),
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    created_by      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE rental_returns (
    id            INTEGER PRIMARY KEY,
    return_no     TEXT NOT NULL UNIQUE,
    rental_id     INTEGER NOT NULL REFERENCES rentals(id),
    returned_at   TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_returns_rental ON rental_returns(rental_id);

CREATE TABLE rental_return_items (
    id              INTEGER PRIMARY KEY,
    return_id       INTEGER NOT NULL REFERENCES rental_returns(id),
    rental_item_id  INTEGER NOT NULL REFERENCES rental_items(id),
    item_id         INTEGER NOT NULL REFERENCES inventory_items(id),
    condition       TEXT NOT NULL CHECK (condition IN ('Good','Damaged','Missing','Under Repair')),
    qty             INTEGER NOT NULL CHECK (qty > 0),
    late_minutes    INTEGER NOT NULL DEFAULT 0,
    notes           TEXT NOT NULL DEFAULT ''
);

-- Money received from (positive) or paid back to (negative) a customer. Never deleted or edited:
-- a correction is a new 'Reversal' row pointing at the original.
CREATE TABLE payments (
    id            INTEGER PRIMARY KEY,
    payment_no    TEXT NOT NULL UNIQUE,
    customer_id   INTEGER REFERENCES customers(id),
    rental_id     INTEGER REFERENCES rentals(id),
    sale_id       INTEGER REFERENCES sales(id),
    paid_at       TEXT NOT NULL,
    amount        INTEGER NOT NULL CHECK (amount <> 0),
    method        TEXT NOT NULL,
    payment_type  TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    reversal_of   INTEGER REFERENCES payments(id),
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_payments_customer ON payments(customer_id);
CREATE INDEX ix_payments_at ON payments(paid_at);

-- Which transaction a payment settles. One payment may be split over several transactions.
CREATE TABLE payment_allocations (
    id          INTEGER PRIMARY KEY,
    payment_id  INTEGER NOT NULL REFERENCES payments(id),
    doc_type    TEXT NOT NULL CHECK (doc_type IN ('rental','sale')),
    doc_id      INTEGER NOT NULL,
    amount      INTEGER NOT NULL
);
CREATE INDEX ix_alloc_doc ON payment_allocations(doc_type, doc_id);
CREATE INDEX ix_alloc_payment ON payment_allocations(payment_id);

-- Security deposits are money held for the customer (a liability), never income.
CREATE TABLE deposits (
    id            INTEGER PRIMARY KEY,
    rental_id     INTEGER NOT NULL REFERENCES rentals(id),
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    kind          TEXT NOT NULL CHECK (kind IN ('Collected','Refunded','Applied')),
    amount        INTEGER NOT NULL CHECK (amount > 0),
    method        TEXT NOT NULL DEFAULT '',
    entry_at      TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    payment_id    INTEGER REFERENCES payments(id),
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_deposits_rental ON deposits(rental_id);

CREATE TABLE sales (
    id            INTEGER PRIMARY KEY,
    sale_no       TEXT NOT NULL UNIQUE,
    customer_id   INTEGER REFERENCES customers(id),
    sold_at       TEXT NOT NULL,
    subtotal      INTEGER NOT NULL,
    discount      INTEGER NOT NULL DEFAULT 0 CHECK (discount >= 0),
    total         INTEGER NOT NULL CHECK (total >= 0),
    cost_total    INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'Completed' CHECK (status IN ('Completed','Cancelled')),
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT '',
    cancelled_at  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_sales_at ON sales(sold_at);

CREATE TABLE sale_items (
    id          INTEGER PRIMARY KEY,
    sale_id     INTEGER NOT NULL REFERENCES sales(id),
    item_id     INTEGER NOT NULL REFERENCES inventory_items(id),
    qty         INTEGER NOT NULL CHECK (qty > 0),
    unit_price  INTEGER NOT NULL CHECK (unit_price >= 0),
    discount    INTEGER NOT NULL DEFAULT 0 CHECK (discount >= 0),
    line_total  INTEGER NOT NULL CHECK (line_total >= 0),
    unit_cost   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE expenses (
    id            INTEGER PRIMARY KEY,
    expense_no    TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL,
    category      TEXT NOT NULL,
    amount        INTEGER NOT NULL CHECK (amount > 0),
    spent_at      TEXT NOT NULL,
    method        TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    maintenance_id INTEGER REFERENCES maintenance(id),
    voided        INTEGER NOT NULL DEFAULT 0,
    void_reason   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_expenses_at ON expenses(spent_at);

CREATE TABLE maintenance (
    id                  INTEGER PRIMARY KEY,
    item_id             INTEGER NOT NULL REFERENCES inventory_items(id),
    qty                 INTEGER NOT NULL CHECK (qty > 0),
    stage               TEXT NOT NULL CHECK (stage IN ('Damaged','Under Repair')),
    status              TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Repaired','Written Off')),
    damage_at           TEXT NOT NULL,
    damage_description  TEXT NOT NULL DEFAULT '',
    repair_details      TEXT NOT NULL DEFAULT '',
    repair_cost         INTEGER NOT NULL DEFAULT 0 CHECK (repair_cost >= 0),
    maintenance_at      TEXT NOT NULL DEFAULT '',
    closed_at           TEXT NOT NULL DEFAULT '',
    rental_id           INTEGER REFERENCES rentals(id),
    return_item_id      INTEGER REFERENCES rental_return_items(id),
    created_at          TEXT NOT NULL,
    created_by          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_maint_item ON maintenance(item_id);

-- Unresolved losses (items not returned). Closed by an authorised adjustment: Found or Written Off.
CREATE TABLE losses (
    id              INTEGER PRIMARY KEY,
    item_id         INTEGER NOT NULL REFERENCES inventory_items(id),
    qty             INTEGER NOT NULL CHECK (qty > 0),
    rental_id       INTEGER REFERENCES rentals(id),
    return_item_id  INTEGER REFERENCES rental_return_items(id),
    status          TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Found','Written Off')),
    reported_at     TEXT NOT NULL,
    resolved_at     TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT ''
);

CREATE TABLE inventory_movements (
    id          INTEGER PRIMARY KEY,
    item_id     INTEGER NOT NULL REFERENCES inventory_items(id),
    moved_at    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    qty         INTEGER NOT NULL,
    from_state  TEXT NOT NULL DEFAULT '',
    to_state    TEXT NOT NULL DEFAULT '',
    ref_type    TEXT NOT NULL DEFAULT '',
    ref_id      INTEGER,
    notes       TEXT NOT NULL DEFAULT '',
    created_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_moves_item ON inventory_movements(item_id);

CREATE TABLE day_closings (
    id            INTEGER PRIMARY KEY,
    day           TEXT NOT NULL UNIQUE,
    expected_cash INTEGER NOT NULL,
    counted_cash  INTEGER NOT NULL,
    difference    INTEGER NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    closed_at     TEXT NOT NULL,
    closed_by     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE audit_logs (
    id          INTEGER PRIMARY KEY,
    logged_at   TEXT NOT NULL,
    username    TEXT NOT NULL DEFAULT '',
    action      TEXT NOT NULL,
    entity      TEXT NOT NULL DEFAULT '',
    entity_id   INTEGER,
    details     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_audit_at ON audit_logs(logged_at);

-- Finished financial records are never deleted.
CREATE TRIGGER no_delete_payments BEFORE DELETE ON payments
BEGIN SELECT RAISE(ABORT, 'Payments cannot be deleted. Record a reversal instead.'); END;
CREATE TRIGGER no_update_payments BEFORE UPDATE OF amount, customer_id, rental_id, sale_id, paid_at, method ON payments
BEGIN SELECT RAISE(ABORT, 'Payments cannot be changed. Record a reversal instead.'); END;
CREATE TRIGGER no_delete_charges BEFORE DELETE ON rental_charges
BEGIN SELECT RAISE(ABORT, 'Rental charges cannot be deleted.'); END;
CREATE TRIGGER no_delete_allocations BEFORE DELETE ON payment_allocations
BEGIN SELECT RAISE(ABORT, 'Payment allocations cannot be deleted.'); END;
CREATE TRIGGER no_delete_deposits BEFORE DELETE ON deposits
BEGIN SELECT RAISE(ABORT, 'Deposit records cannot be deleted.'); END;
CREATE TRIGGER no_delete_rentals BEFORE DELETE ON rentals
BEGIN SELECT RAISE(ABORT, 'Rentals cannot be deleted. Cancel the rental instead.'); END;
CREATE TRIGGER no_delete_sales BEFORE DELETE ON sales
BEGIN SELECT RAISE(ABORT, 'Sales cannot be deleted. Cancel the sale instead.'); END;
"""

# Default rental duration types. Prices are NEVER predefined: each item gets its own prices from the admin.
M002 = r"""
INSERT INTO rental_rate_types (name, unit_minutes, is_custom, sort_order) VALUES
    ('Hourly', 60, 0, 1),
    ('Half Day', 720, 0, 2),
    ('Full Day', 1440, 0, 3),
    ('Multiple Days', 1440, 0, 4),
    ('Weekly', 10080, 0, 5),
    ('Monthly', 43200, 0, 6),
    ('Custom', 0, 1, 7);
INSERT INTO categories (name) VALUES ('Power Tools'), ('Machinery'), ('Generators'), ('Electronics'),
    ('Construction Equipment'), ('Accessories');
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial schema", M001),
    (2, "default duration types and categories", M002),
]

LATEST_VERSION = MIGRATIONS[-1][0]
