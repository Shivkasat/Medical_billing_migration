"""
BUSINESS models — Products, Suppliers, Manufacturers, Purchases, Sales, SaleItems,
SalePayments, DraftBills — tenant-aware via TenantMixin.
These are the PostgreSQL ORM equivalents of the original SQLite tables.
"""
from datetime import datetime, timezone, date

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


class ShopSetting(Base, TenantMixin):
    """Per-tenant key/value settings."""
    __tablename__ = "shop_settings"

    id    = Column(Integer, primary_key=True)
    key   = Column(String(100), nullable=False)
    value = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("client_id", "key", name="uq_setting_per_client"),)


class Supplier(Base, TenantMixin):
    __tablename__ = "suppliers"

    id             = Column(Integer, primary_key=True)
    agency_name    = Column(String(200), nullable=False)
    contact_person = Column(String(120))
    mobile         = Column(String(20))
    address        = Column(Text)
    gst_number     = Column(String(30))
    notes          = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=_now)


class Manufacturer(Base, TenantMixin):
    """Lookup list of manufacturers (code like "ALM" = Alkem). Config section; migration 0003.

    NOT linked by a foreign key: products.mfg_code / purchases.mfg_code stay plain strings (Config plan F2), so
    purchases/bulk, backup export and old data are untouched. `code` is stored UPPER-case, unique per shop.
    """
    __tablename__ = "manufacturers"

    id             = Column(Integer, primary_key=True)
    code           = Column(String(40), nullable=False)
    name           = Column(String(200), nullable=False)
    contact_person = Column(String(120))
    mobile         = Column(String(20))
    address        = Column(Text)
    gst_number     = Column(String(30))
    notes          = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "code", name="uq_manufacturer_code_per_client"),)


class Customer(Base, TenantMixin):
    """Customers saved from Config (migration 0004). Customers made by bills (sales.customer_name / customer_phone) stay as
    they are - they are derived, not stored here. NOT linked by a foreign key: sales / drafts keep plain name + phone strings.
    `mobile` is required, stored as typed (trimmed only - ledger matches the exact string) and unique per shop.
    """
    __tablename__ = "customers"

    id         = Column(Integer, primary_key=True)
    name       = Column(String(120), nullable=False)
    mobile     = Column(String(20), nullable=False)
    address    = Column(Text)
    notes      = Column(Text)
    created_at = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "mobile", name="uq_customer_mobile_per_client"),)


class Expense(Base, TenantMixin):
    """Money the shop spends that is NOT stock (rent, salary, electricity, transport...). Module 5, migration 0023.
    Stock purchases live in `purchases` (their cost already reaches profit through cost of goods sold), so they must not be entered
    here or they would be counted twice in Net Profit. `expense_date` is a plain calendar day typed by the user (no time zone);
    `branch_id` = the branch the entry was made in (NULL = legacy / default branch, like every other branch-aware table).
    Net Profit = gross profit (core/profit_report) - the sum of these rows for the same days.
    """
    __tablename__ = "expenses"

    id           = Column(Integer, primary_key=True)
    branch_id    = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    expense_date = Column(Date, nullable=False)
    category     = Column(String(60), nullable=False)
    amount       = Column(Float, nullable=False)
    payment_mode = Column(String(20), default="Cash")
    note         = Column(Text)
    created_by   = Column(String(120))
    created_at   = Column(DateTime(timezone=True), default=_now)
    updated_at   = Column(DateTime(timezone=True))

    __table_args__ = (Index("ix_expenses_client_date", "client_id", "expense_date"),)


class CashClosing(Base, TenantMixin):
    __tablename__ = "cash_closings"

    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    day = Column(Date, nullable=False)
    snapshot = Column(JSON, nullable=False)
    closed_by = Column(Integer, nullable=False)
    closed_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (UniqueConstraint("client_id", "branch_id", "day", name="uq_cash_closing_branch_day"),)


class Doctor(Base, TenantMixin):
    """Doctors list (Config, migration 0004). sales.doctor_name / doctor_reg_no are plain strings (no foreign key).
    `registration_no` is optional, stored UPPER-case; a blank one is NULL, so the unique constraint only bites when it is filled.
    """
    __tablename__ = "doctors"

    id              = Column(Integer, primary_key=True)
    name            = Column(String(200), nullable=False)
    registration_no = Column(String(40))
    mobile          = Column(String(20))
    address         = Column(Text)
    notes           = Column(Text)
    created_at      = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "registration_no", name="uq_doctor_regno_per_client"),)


class Product(Base, TenantMixin):
    __tablename__ = "products"

    id                  = Column(Integer, primary_key=True)
    name                = Column(String(200), nullable=False)
    brand               = Column(String(120))
    category            = Column(String(120))
    imei                = Column(String(50))
    barcode             = Column(String(50), index=True)
    warranty_months     = Column(Integer, default=0)
    purchase_price      = Column(Float, default=0)
    selling_price       = Column(Float, default=0)
    stock_qty           = Column(Integer, default=0)
    gst_percent         = Column(Float, default=0)
    low_stock_threshold = Column(Integer, default=5)
    supplier_id         = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)
    created_at          = Column(DateTime(timezone=True), default=_now)

    # Medical / pharma retail fields (optional — harmless blank for other shop types)
    hsn_code            = Column(String(20))      # GST HSN/SAC code
    pack_size           = Column(String(40))      # e.g. "10ML", "15GM", "1x10"
    mfg_code            = Column(String(40))      # manufacturer short code on bill (e.g. "ALPH")
    shelf_location      = Column(String(80))
    tablets_per_strip   = Column(Integer)
    latest_batch_no     = Column(String(60))       # most recently purchased batch
    latest_expiry_date  = Column(Date)             # most recently purchased expiry (for quick reference)

    supplier = relationship("Supplier")

    # NOTE: barcode lookups must filter by client_id too — two shops can
    # legitimately reuse the same barcode value.


class SupplierOrder(Base, TenantMixin):
    __tablename__ = "supplier_orders"

    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"))
    supplier_name = Column(String(200), nullable=False)
    lines = Column(JSON, nullable=False)
    ordered_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class Purchase(Base, TenantMixin):
    __tablename__ = "purchases"

    id            = Column(Integer, primary_key=True)
    product_id    = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    product_name  = Column(String(200))
    quantity      = Column(Integer, default=0)
    purchase_cost = Column(Float, default=0)
    supplier_id   = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)
    date          = Column(Date, default=date.today)
    notes         = Column(Text)
    created_at    = Column(DateTime(timezone=True), default=_now)

    # Medical / pharma wholesale-invoice fields (optional — blank for other shop types)
    batch_no          = Column(String(60))
    expiry_date       = Column(Date)
    hsn_code          = Column(String(20))
    pack_size         = Column(String(40))
    mfg_code          = Column(String(40))
    free_qty          = Column(Integer, default=0)
    discount_percent  = Column(Float, default=0)
    gst_percent       = Column(Float, default=0)
    mrp               = Column(Float)   # printed MRP on the wholesaler's invoice
    supplier_invoice_no = Column(String(60))   # wholesaler's own bill number (e.g. "H2893"); same value on every line of one bill

    # The bill header (money side) this line belongs to. NULL = a line saved before payment tracking existed, or by the
    # single-item form: it has no header, so it is outside the stockist ledger (treated as paid).
    bill_id           = Column(Integer, ForeignKey("purchase_bills.id", ondelete="SET NULL"), nullable=True, index=True)

    # Links this purchase line to the batch-tracking row it fed stock into
    # (nullable so old rows created before batch tracking existed stay valid).
    batch_id          = Column(Integer, ForeignKey("product_batches.id", ondelete="SET NULL"), nullable=True)
    branch_id         = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0015


class PurchaseBill(Base, TenantMixin):
    """
    Money side of ONE wholesaler (stockist) bill - the purchase twin of `sales` (migration 0012).

    The stock side stays in `purchases` (one row per line; `purchases.bill_id` points here). A bill is created by Bill Entry
    when it is saved with a payment mode (Cash / UPI / Card / Bank Transfer / Split / Due). `total` is the bill's Net Payable
    (rupees, rounded); `amount_paid` = sum of `purchase_payments`; status paid | partial | due - same words as sales.
    The Ledger -> Stockist tab adds these up per supplier.
    """
    __tablename__ = "purchase_bills"

    id           = Column(Integer, primary_key=True)
    supplier_id  = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True, index=True)
    invoice_no   = Column(String(60))      # wholesaler's own bill number (same value as purchases.supplier_invoice_no)
    bill_date    = Column(Date, default=date.today)
    total        = Column(Float, default=0)
    payment_mode = Column(String(20), default="Cash")   # what was chosen at Bill Entry: Cash | UPI | Card | Bank Transfer | Split | Due
    amount_paid  = Column(Float, default=0)
    status       = Column(String(20), default="paid")   # paid | partial | due
    notes        = Column(Text)
    created_at   = Column(DateTime(timezone=True), default=_now)
    branch_id    = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0015

    payments = relationship("PurchasePayment", back_populates="bill", cascade="all, delete-orphan")


class PurchasePayment(Base, TenantMixin):
    """One payment made to the stockist against a purchase bill (at Bill Entry, or later from the Ledger / History)."""
    __tablename__ = "purchase_payments"

    id      = Column(Integer, primary_key=True)
    bill_id = Column(Integer, ForeignKey("purchase_bills.id", ondelete="CASCADE"), nullable=False, index=True)
    amount  = Column(Float, nullable=False)
    mode    = Column(String(20), default="Cash")
    note    = Column(Text)
    paid_at = Column(DateTime(timezone=True), default=_now)

    bill = relationship("PurchaseBill", back_populates="payments")


class ProductBatch(Base, TenantMixin):
    """
    Batch/lot-level stock tracking — the piece that makes expiry tracking real
    instead of cosmetic. A Product can have many open batches at once (e.g.
    100 units expiring in March, 50 more expiring in July, both in stock
    simultaneously). Every purchase line creates or tops up exactly one batch
    row; every sale line draws down batches oldest-expiry-first (FEFO).

    batch_no is never empty in practice — purchases without a real batch
    number (e.g. a non-pharma mobile-shop purchase) get an auto-generated
    placeholder so stock deduction can still be tracked uniformly and
    per-batch cost history stays accurate for every shop type, not just
    medical ones.
    """
    __tablename__ = "product_batches"

    id             = Column(Integer, primary_key=True)
    product_id     = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    supplier_id    = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)

    batch_no       = Column(String(60), nullable=False)
    expiry_date    = Column(Date, nullable=True, index=True)
    mrp            = Column(Float)
    purchase_price = Column(Float, default=0)   # cost/unit for THIS batch specifically
    gst_percent    = Column(Float, default=0)
    hsn_code       = Column(String(20))

    qty_received   = Column(Integer, default=0)   # lifetime total ever received into this batch
    qty_remaining  = Column(Integer, default=0)   # currently in stock from this batch

    received_date  = Column(Date, default=date.today)
    created_at     = Column(DateTime(timezone=True), default=_now)
    branch_id      = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0015

    product  = relationship("Product")
    supplier = relationship("Supplier")

    __table_args__ = (
        UniqueConstraint("client_id", "product_id", "branch_id", "batch_no", name="uq_batch_per_product_branch"),
    )


class PurchaseReturn(Base, TenantMixin):
    """
    Stock physically sent back to a supplier/distributor — most commonly for
    near-expiry medicine, but also damaged or wrong-item returns. Deducts
    from the originating batch (and the product's total stock) immediately;
    the credit note fields track whether the supplier has actually reimbursed
    it yet, which is the part shop owners actually chase.
    """
    __tablename__ = "purchase_returns"

    REASONS = ("Near Expiry", "Expired", "Damaged", "Wrong Item", "Other")

    id             = Column(Integer, primary_key=True)
    batch_id       = Column(Integer, ForeignKey("product_batches.id", ondelete="SET NULL"), nullable=True)
    product_id     = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    product_name   = Column(String(200))
    batch_no       = Column(String(60))
    expiry_date    = Column(Date)
    supplier_id    = Column(Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True)

    quantity       = Column(Integer, default=0)
    unit_cost      = Column(Float, default=0)
    total_value    = Column(Float, default=0)

    reason         = Column(String(30), default="Near Expiry")
    credit_note_no = Column(String(60))
    status         = Column(String(20), default="pending")   # pending | credited

    return_date    = Column(Date, default=date.today)
    notes          = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=_now)
    branch_id      = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0015

    batch    = relationship("ProductBatch")
    product  = relationship("Product")
    supplier = relationship("Supplier")


class Sale(Base, TenantMixin):
    __tablename__ = "sales"

    id             = Column(Integer, primary_key=True)
    invoice_no     = Column(String(50), nullable=False)   # unique PER CLIENT
    sale_date      = Column(DateTime(timezone=True), default=_now)
    customer_name  = Column(String(120))
    customer_phone = Column(String(20))
    doctor_name    = Column(String(120))   # migration 0005, plain strings (no FK), NULL = no doctor
    doctor_reg_no  = Column(String(40))
    branch_id      = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0014; the branch that made the bill
    subtotal       = Column(Float, default=0)
    discount       = Column(Float, default=0)
    discount_type  = Column(String(10), default="amount")
    discount_value = Column(Float, default=0)
    gst_percent    = Column(Float, default=0)
    gst_amount     = Column(Float, default=0)
    gst_by_item    = Column(Boolean, nullable=False, default=False)
    grand_total    = Column(Float, default=0)
    payment_mode   = Column(String(20), default="Cash")
    payment_splits = Column(Text, default="[]")   # JSON
    profit         = Column(Float, default=0)
    status         = Column(String(20), default="paid")   # paid | partial | due
    amount_paid    = Column(Float, default=0)
    notes          = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=_now)

    items    = relationship("SaleItem",    back_populates="sale", cascade="all, delete-orphan")
    payments = relationship("SalePayment", back_populates="sale", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("client_id", "invoice_no", name="uq_invoice_per_client"),
        Index("ix_sales_client_id_sale_date", "client_id", "sale_date"),   # migration 0013: date-range reports
    )


class SaleItem(Base, TenantMixin):
    __tablename__ = "sale_items"

    id               = Column(Integer, primary_key=True)
    sale_id          = Column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id       = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    product_name     = Column(String(200), nullable=False)
    imei             = Column(String(50))
    barcode          = Column(String(50))
    item_gst_percent = Column(Float, default=0)
    taxable_amount   = Column(Float)
    tax_amount       = Column(Float)
    hsn_code         = Column(String(20))
    refund_of_item_uuid = Column(Uuid, index=True)
    tablets_per_strip = Column(Integer)
    quantity         = Column(Integer, nullable=False)
    unit_price       = Column(Float, nullable=False)
    purchase_price   = Column(Float, default=0)
    total_price      = Column(Float, nullable=False)

    # Best-effort trace of which batch (FEFO) this line was fulfilled from —
    # the earliest-expiry batch touched, for medical compliance/lookups.
    # Left blank when the product has no batch-tracked stock at all.
    batch_no         = Column(String(60))
    expiry_date      = Column(Date)

    sale = relationship("Sale", back_populates="items")


class SalePayment(Base, TenantMixin):
    __tablename__ = "sale_payments"

    id      = Column(Integer, primary_key=True)
    sale_id = Column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False)
    amount  = Column(Float, nullable=False)
    mode    = Column(String(20), default="Cash")
    note    = Column(Text)
    paid_at = Column(DateTime(timezone=True), default=_now)

    sale = relationship("Sale", back_populates="payments")


class DraftBill(Base, TenantMixin):
    __tablename__ = "draft_bills"

    id             = Column(Integer, primary_key=True)
    label          = Column(String(120), default="Draft")
    customer_name  = Column(String(120))
    customer_phone = Column(String(20))
    items_json     = Column(Text, default="[]")
    notes          = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=_now)
    branch_id      = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0016
