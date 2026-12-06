# Burhan Nexus Rental Management - User Guide

## 1. Installing and first start
1. Run `BNRentalManagement-Setup.exe` and follow the wizard.
2. On the first start the **7-day free trial** begins by itself.
3. **Company Registration** opens. Fill Company Name, Owner Name, Mobile Number, Address (Email and Logo are
   optional) and choose the administrator username and password. A permanent **Company ID** is created and
   shown - it appears in Settings and on printed documents and never changes.
4. Log in with the administrator username and password.

Your data is saved in `D:\BurhanNexusRentalData` (or `C:\BurhanNexusRentalData` when there is no D: drive).

## 2. Activating (after the trial)
Settings > License & About shows the **Machine Code**. Send it to Burhan Nexus (+92 347 5093446). You receive a
**License Key** (1 month, 1 year or lifetime). Click *Enter License Key...*, paste it and press *Activate*.
When the trial has ended, the activation window opens by itself at start-up.

## 3. Setting up
* **Settings > Rental Durations** - the duration types (Hourly, Half Day, Full Day, Multiple Days, Weekly,
  Monthly, Custom). Add your own (e.g. "3 Hours"), rename or remove them.
* **Inventory > + Add Item** - name, category, brand, model, serial, barcode, quantity, purchase price, security
  deposit per unit. Under **Rental Pricing** tick each duration you offer for this item and type its price.
  *Additional hourly charge* is used for extra hours added to a rental. An item can have its own late-fee rule.
  Tick *Available for sale* for products sold in the POS.
* **Settings > Late Fees** - the general late-return rule and grace period.
* **Settings > Invoice & Printing** - A4 or thermal (80 / 58 mm), printer, terms and conditions, footer.
* **Settings > Users** - add Managers and Operators. Operators can only do rentals, returns, sales, customers
  and payments; they cannot change dates and times.

## 4. Renting out (New Rental - F2)
1. *Select Customer...* (search by name, CNIC or mobile) or *+ New Customer*. The previous balance is shown.
2. *+ Add Item* (or scan / type the item code). For each line choose the quantity, duration and number of
   periods. The rate comes from the item's prices (it can be changed), the expected return is calculated.
   For *Custom* type the return time and the price for the whole period.
3. Enter discount, additional charges, security deposit (suggested from the items) and the advance received.
4. *Save Rental*. Stock moves from Available to Rented. Print the **Rental Agreement** (A4, with signature
   spaces) and/or the receipt.

## 5. Extending
Active Rentals > select > *Extend* (or open the rental > *Extend*). Choose the item and the new return time; the
extra periods are charged automatically (you can change the amount). The original return time is kept.

## 6. Returns (F4)
Search by Rental ID, customer, CNIC, mobile or item code > *Process Return*.
* For each item enter how many came back **Good**, **Damaged**, **Under Repair** or are **Missing**.
  A partial return keeps the rental open.
* Late charges are suggested by the rules (type a different amount to override).
* Add damage, missing accessories, repair or other charges, or a discount.
* Receive payment, use the deposit to pay charges, and refund the rest of the deposit
  (*Settle automatically* does this for you).
* Good units go back to Available. Damaged / repair units go to Maintenance. Missing units stay recorded as a
  loss until you mark them Found or Written Off (Maintenance > Missing Items).

## 7. Payments and customers
* Customers > open an account: rental, sales and payment history, damage / late returns, ledger, balances.
  *Receive Payment* against a chosen rental / sale or oldest dues first. *Refund Credit* pays back over-payments.
  *Print Statement* prints the account.
* Payments page: the complete ledger. A wrong payment is corrected with *Reverse Payment* (the original stays).

## 8. Sales (F8)
Add products (scan barcode or *+ Add Product*), discount, amount paid. A credit sale needs a customer.
Sold units leave the stock; rented units can never be sold.

## 9. Expenses, maintenance, accounts
* Expenses: add with category and method. A wrong expense is *voided* (kept in history).
* Maintenance: report damage, send to repair, mark repaired (the cost becomes an expense), or write off.
* Accounts: cash in hand, receivables, deposits held (money owed back to customers), customer credit; daily
  closing with counted cash; monthly financial summary. Profit is income minus costs - not the cash received.

## 10. Reports (F10)
19 reports: daily / weekly / monthly rentals, active, overdue, returns, item-wise, customer-wise, most rented,
inventory, damaged items, maintenance, sales, payments, outstanding balances, expenses, profit and loss, cash
flow, security deposits. *Print*, *Export PDF*, *Export Excel*.

## 11. Backup and restore
Settings > Backup & Restore. *Backup Now* makes a checked backup file (`.bnrbak`). Automatic backup runs once a
day. Choose a USB drive as the backup location. *Restore* checks the file, makes a safety copy of the current
data, replaces the data and closes the program.

## Keyboard shortcuts
F1 Dashboard · F2 New Rental · F3 Active Rentals · F4 Returns · F5 Customers · F6 Inventory · F7 Maintenance ·
F8 Sales · F9 Payments · F10 Reports · Enter opens the selected row.

---

## Mukhtasar rehnumai (Roman Urdu)
* Pehli dafa: company register karein, admin password banayein. 7 din trial khud shuru hota hai.
* Inventory mein har machine ka apna kiraya (ghanta / din / hafta / mahina) khud likhein.
* New Rental (F2): customer chunein, item add karein, advance aur deposit likhein, Save, phir Agreement print.
* Wapsi (F4): rental dhoondein, kitne theek / kharab / gum hue likhein, late fee khud lagti hai, deposit
  wapas ya charges mein adjust karein.
* Har roz Backup Now karein, behtar hai USB mein.
* License Key ke liye Machine Code Burhan Nexus ko bhejein: 0347 5093446.
