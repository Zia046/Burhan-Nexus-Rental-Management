import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rental.services import auth, customers, inventory  # noqa: E402

PW = "Strong#Pass1"


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def db(data_dir):
    d = auth.register(data_dir, "Burhan Nexus Rentals", "Ziaullah", "03475093446", "Jowar Chowk, Buner",
                      "ziaullah.046@gmail.com", None, "admin", PW, PW)
    yield d
    d.close()


def type_id(db, name):
    return db.value("SELECT id FROM rental_rate_types WHERE name=?", (name,))


@pytest.fixture
def setup(db):
    """Two items with prices, one customer."""
    t = {n: type_id(db, n) for n in ("Hourly", "Half Day", "Full Day", "Multiple Days", "Weekly", "Monthly", "Custom")}
    drill = inventory.add_item(db, {"name": "Drill Machine", "brand": "Bosch", "purchase_price": 1500000,
                                    "security_deposit": 200000, "extra_hour_charge": 15000},
                               quantity=3, rates={t["Hourly"]: 20000, t["Half Day"]: 60000, t["Full Day"]: 100000,
                                                  t["Multiple Days"]: 90000, t["Weekly"]: 500000,
                                                  t["Monthly"]: 1800000})
    comp = inventory.add_item(db, {"name": "Air Compressor", "purchase_price": 4000000, "security_deposit": 500000,
                                   "is_sellable": 1, "sale_price": 4500000},
                              quantity=2, rates={t["Full Day"]: 250000, t["Hourly"]: 40000})
    cust = customers.add_customer(db, "Ali Khan", "Gul Khan", "15101-1234567-1", "03001234567", "Daggar, Buner")
    return {"types": t, "drill": drill, "comp": comp, "cust": cust}
