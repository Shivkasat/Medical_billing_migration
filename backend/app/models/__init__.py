# Import all models here so Alembic / Base.metadata.create_all() sees them.
from app.models.platform import (  # noqa: F401
    SuperAdmin, SalesExecutive, SubscriptionPlan,
    Client, Payment, PlatformAuditLog,
    Broadcast, SupportHandoff, ReturnHandoff,
)
from app.models.tenant import (    # noqa: F401
    Role, Permission, RolePermission, TenantUser, AuditLog,
)
from app.models.business import (  # noqa: F401
    ShopSetting, Supplier, Manufacturer, Customer, Doctor, Expense, Product, Purchase,
    Sale, SaleItem, SalePayment, DraftBill,
    ProductBatch, PurchaseReturn, PurchaseBill, PurchasePayment,
)
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage  # noqa: F401
from app.models.storefront import (  # noqa: F401
    StorefrontConfig, StorefrontDomain, StorefrontAsset, StorefrontProduct, StorefrontOffer,
    StorefrontOrder, StorefrontOrderItem, StorefrontOrderEvent,
)
from app.models.category import ProductCategory  # noqa: F401
from app.models.branch import Branch, UserBranch, BranchStock, StockTransfer  # noqa: F401
from app.models.notifications import (  # noqa: F401
    CustomerContact, NotificationLog, ReminderSettings, ReminderRule, ReminderCampaign, ReminderRecipient,
)
from app.models.website import WebsiteVersion, WebsitePackage  # noqa: F401
from app.models.website_publish import WebsiteBuild, WebsiteBuildEnv, WebsiteFile, WebsitePublication, WebsitePublishEvent  # noqa: F401
from app.models.lan import DeviceSession, IdempotencyKey  # noqa: F401
from app.models.gmail import GmailAuthorization, GmailConnection, GmailPolicy, GmailSubmission  # noqa: F401
from app.models.scanner import (  # noqa: F401
    ScannerCounter, ScannerDevice, ScannerPairingSession,
    ScannerBarcodeMapping, ScannerScanEvent, ScannerAuditLog, ScannerConfig,
)
from app.models import sync  # noqa: F401,E402  (S5a: sync_uuid / device_id / row_version columns + ledger and outbox tables; must come after every model)
