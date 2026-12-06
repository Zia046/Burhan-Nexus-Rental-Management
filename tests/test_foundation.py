"""Registration, Company ID, users, settings, migrations, inventory and customers."""
import sqlite3
from datetime import date

import pytest

from rental.db import open_db
from rental.money import fmt, mul, to_paisa
from rental.services import auth, customers, inventory, licensing, settings
from rental.services.common import ServiceError, PermissionDenied

from .conftest import PW


def test_money():
    assert to_paisa("1,250.50") == 125050
    assert to_paisa(10) == 1000
    assert to_paisa("") == 0
    assert mul(100000, 2.5) == 250000
    assert fmt(125050) == "Rs. 1,250.50"


def test_registration_and_company_id_persist(data_dir, db):
    c = auth.company(db)
    uid = c["company_uid"]
    assert len(uid) == 36 and uid.count("-") == 4
    db.close()
    assert auth.is_registered(data_dir)
    # reopening / "updating" keeps the same Company ID
    db2 = open_db(data_dir)
    assert auth.company(db2)["company_uid"] == uid
    with pytest.raises(ServiceError):
        auth.register(data_dir, "X", "Y", "03001112223", "Z", "", None, "admin2", PW, PW)
    auth.update_company(db2, "New Name", "Owner", "03001112223", "Address 2", "")
    assert auth.company(db2)["company_uid"] == uid
    assert auth.company(db2)["name"] == "New Name"
    db2.close()


def test_registration_validation(tmp_path):
    with pytest.raises(ServiceError, match="Company Name"):
        auth.register(tmp_path, "", "O", "03001234567", "A", "", None, "admin", PW, PW)
    with pytest.raises(ServiceError, match="Mobile"):
        auth.register(tmp_path, "C", "O", "12", "A", "", None, "admin", PW, PW)
    with pytest.raises(ServiceError, match="match"):
        auth.register(tmp_path, "C", "O", "03001234567", "A", "", None, "admin", PW, "other")
    assert not auth.is_registered(tmp_path)


def test_login_roles_and_lockout(data_dir, db):
    auth.add_user(db, "op1", "Operator One", "operator", "secret1")
    db.close()
    d = auth.login(data_dir, "op1", "secret1")
    assert d.user["role"] == "operator"
    with pytest.raises(PermissionDenied):
        inventory.add_item(d, {"name": "X"}, 1)
    with pytest.raises(PermissionDenied):
        settings.set_value(d, "currency_symbol", "PKR")
    d.close()
    for _ in range(5):
        with pytest.raises(ServiceError):
            auth.login(data_dir, "op1", "wrong")
    with pytest.raises(ServiceError, match="Too many"):
        auth.login(data_dir, "op1", "secret1")


def test_last_admin_protected(db):
    admin = db.value("SELECT id FROM users WHERE username='admin'")
    with pytest.raises(ServiceError, match="Administrator"):
        auth.update_user(db, admin, "A", "operator", True)


def test_migrations_are_idempotent_and_keep_data(data_dir, db):
    inventory.add_item(db, {"name": "Generator"}, 2)
    v = db.schema_version()
    db.close()
    db2 = open_db(data_dir)
    assert db2.schema_version() == v
    assert db2.value("SELECT COUNT(*) FROM inventory_items") == 1
    db2.close()


def test_inventory_rules(db):
    iid = inventory.add_item(db, {"name": "Generator"}, 2)
    item = inventory.get_item(db, iid)
    assert item["code"] == "ITM-0001" and item["available_qty"] == 2
    with pytest.raises(ServiceError, match="Not enough"):
        inventory.adjust_stock(db, iid, "Remove", 5, "wrong count")
    inventory.adjust_stock(db, iid, "Add", 3, "purchased")
    inventory.adjust_stock(db, iid, "Remove", 1, "sold off")
    assert inventory.get_item(db, iid)["total_qty"] == 4
    # the database itself refuses an impossible state
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE inventory_items SET available_qty=-1 WHERE id=?", (iid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE inventory_items SET available_qty=available_qty+1 WHERE id=?", (iid,))
    assert inventory.stock_check(db) == []
    inventory.delete_item(db, iid)
    assert db.value("SELECT COUNT(*) FROM inventory_items") == 0


def test_rate_types_and_prices(db):
    tid = inventory.save_rate_type(db, "3 Hours", 180)
    iid = inventory.add_item(db, {"name": "Hammer"}, 1, rates={tid: 50000})
    assert [r["name"] for r in inventory.item_rates(db, iid)] == ["3 Hours"]
    inventory.update_item(db, iid, {"name": "Hammer"}, rates={tid: None})
    assert inventory.item_rates(db, iid) == []
    inventory.remove_rate_type(db, tid)
    assert not db.one("SELECT 1 FROM rental_rate_types WHERE id=?", (tid,))


def test_customers(db):
    cid = customers.add_customer(db, "Ali", "", "1510112345671", "03001234567", "Buner")
    c = customers.get(db, cid)
    assert c["cnic"] == "15101-1234567-1" and c["code"] == "CUS-00001"
    with pytest.raises(ServiceError, match="already registered"):
        customers.add_customer(db, "Ali 2", "", "15101-1234567-1", "03001234567", "Buner")
    with pytest.raises(ServiceError, match="13 digits"):
        customers.add_customer(db, "B", "", "123", "03001234567", "Buner")
    for q in ("Ali", "1510112345671", "15101-1234567", "0300123"):
        assert [r["id"] for r in customers.search(db, q)] == [cid]


def test_licence_keys_are_product_specific():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key().public_bytes_raw().hex()
    code = licensing.machine_code("machine-1")
    key = licensing.encode_key(code, date(2030, 1, 1), priv.sign)
    ok, exp, _ = licensing.read_key(key, "machine-1", pub)
    assert ok and exp == date(2030, 1, 1)
    ok, _, msg = licensing.read_key(key, "machine-2", pub)
    assert not ok and "different computer" in msg
    life = licensing.encode_key(code, None, priv.sign)
    assert licensing.read_key(life, "machine-1", pub)[1] is None


def test_trial_then_expiry(tmp_path):
    from datetime import timedelta
    stores = [licensing.FileStore(tmp_path / "a"), licensing.FileStore(tmp_path / "b")]
    d0 = date(2026, 1, 1)
    st = licensing.trial_status(tmp_path, d0, "m1", stores)
    assert st["active"] and st["days_left"] == 7
    assert licensing.trial_status(tmp_path, d0 + timedelta(days=6), "m1", stores)["active"]
    assert not licensing.trial_status(tmp_path, d0 + timedelta(days=7), "m1", stores)["active"]
