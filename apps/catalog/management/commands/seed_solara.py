from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import Media, Pincode, Product, ProductVariant
from apps.customauth.models import User
from apps.customers.models import StoreSetting
from apps.inventory.models import StockMovement
from shared.security import utc_now


@transaction.atomic
def seed_database() -> None:
    asset_base = settings.ASSET_BASE_URL.rstrip("/")

    # 1. Store settings
    default_settings = [
        ("shipping.flat_fee_paise", {"amount": 4900}, "Flat shipping under free threshold"),
        ("shipping.free_over_paise", {"amount": 49900}, "Free shipping order subtotal"),
        ("stock.low_threshold", {"qty": 10}, "Default low stock indicator"),
        ("stock.reservation_ttl_minutes", {"minutes": 15}, "Checkout reservation TTL"),
        ("seller.state_code", {"code": settings.SELLER_STATE_CODE}, "Seller GST state code"),
        ("seller.gstin", {"gstin": settings.SELLER_GSTIN}, "Seller GSTIN"),
        ("seller.fssai", {"fssai": settings.SELLER_FSSAI}, "Seller FSSAI licence"),
    ]
    for key, val, desc in default_settings:
        StoreSetting.objects.get_or_create(
            key=key, defaults={"value": val, "description": desc}
        )

    # 2. Seed starter admin, ops_staff, and consumer accounts
    seed_users = [
        {
            "email": "admin@solara.example",
            "password": "AdminSolara#2026!",
            "full_name": "SOLARA Operations Admin",
            "phone": "9820011223",
            "role": User.ROLE_ADMIN,
        },
        {
            "email": "ops@solara.example",
            "password": "OpsSolara#2026!",
            "full_name": "SOLARA Dispatch Operator",
            "phone": "9820033445",
            "role": User.ROLE_OPS,
        },
        {
            "email": "consumer@solara.example",
            "password": "ConsumerSolara#2026!",
            "full_name": "Aarav Mehta",
            "phone": "9820044556",
            "role": User.ROLE_CONSUMER,
        },
    ]
    for u in seed_users:
        if not User.objects.filter(email=u["email"]).exists():
            User.objects.create_user(
                email=u["email"],
                password=u["password"],
                full_name=u["full_name"],
                phone=u["phone"],
                role=u["role"],
                is_staff=(u["role"] == User.ROLE_ADMIN),
                email_verified_at=utc_now(),
                is_active=True,
            )

    # 3. Seed Launch Products & Variants
    catalog_seed = [
        {
            "slug": "citrus-spark",
            "name": "Citrus Spark",
            "tagline": "Nagpur Mandarin & Yuzu Fizz",
            "description": (
                "Bright, aromatic Nagpur mandarin layered with crisp yuzu zest and "
                "refreshing micro-fine carbonation."
            ),
            "ingredients": (
                "Carbonated Water, Cane Sugar, Mandarin Juice Concentrate (4.5%), "
                "Natural Citrus & Yuzu Extracts, Citric Acid, Ascorbic Acid."
            ),
            "nutrition": {"energy": "36 kcal", "carbs": "8.8 g", "sugars": "8.5 g", "sodium": "12 mg"},
            "hsn_code": "22021010",
            "gst_rate_bps": 1800,
            "theme_color": "#FF5A1F",
            "sort_order": 1,
            "media": [
                (f"{asset_base}/can-citrus.svg", "Citrus Spark 250 ml Slim Can"),
                (f"{asset_base}/hero-citrus-shoot.jpg", "Citrus Spark Chilled Pour"),
                (f"{asset_base}/vision-lifestyle.jpg", "Citrus Spark Lifestyle Serve"),
            ],
            "variants": [
                {
                    "sku": "SOL-CIT-250-01",
                    "label": "250 ml Slim Can",
                    "size_ml": 250,
                    "pack_qty": 1,
                    "mrp_paise": 6000,
                    "price_paise": 5500,
                    "stock_on_hand": 140,
                    "low_stock_threshold": 10,
                    "weight_g": 275,
                    "sort_order": 1,
                },
                {
                    "sku": "SOL-CIT-250-06",
                    "label": "6 × 250 ml Chill Pack",
                    "size_ml": 250,
                    "pack_qty": 6,
                    "mrp_paise": 36000,
                    "price_paise": 31500,
                    "stock_on_hand": 48,
                    "low_stock_threshold": 10,
                    "weight_g": 1680,
                    "sort_order": 2,
                },
                {
                    "sku": "SOL-CIT-600-01",
                    "label": "600 ml Glass Reserve Bottle",
                    "size_ml": 600,
                    "pack_qty": 1,
                    "mrp_paise": 12000,
                    "price_paise": 11000,
                    "stock_on_hand": 8,
                    "low_stock_threshold": 10,
                    "weight_g": 920,
                    "sort_order": 3,
                },
            ],
        },
        {
            "slug": "botanical-cola",
            "name": "Botanical Cola",
            "tagline": "Spiced Cardamom & Cola Nut",
            "description": (
                "Rich caramel warmth balanced with green cardamom, star anise, "
                "roasted chicory, and tangy Indian tamarind extract."
            ),
            "ingredients": (
                "Carbonated Water, Cane Sugar, Caramel Colour (INS 150d), "
                "Natural Botanical Extracts (Cola Nut, Cardamom, Tamarind), Phosphoric Acid."
            ),
            "nutrition": {"energy": "38 kcal", "carbs": "9.2 g", "sugars": "9.0 g", "sodium": "14 mg"},
            "hsn_code": "22021010",
            "gst_rate_bps": 1800,
            "theme_color": "#C8102E",
            "sort_order": 2,
            "media": [
                (f"{asset_base}/can-cola.svg", "Botanical Cola 250 ml Slim Can"),
                (f"{asset_base}/hero-cola-shoot.jpg", "Botanical Cola Ice & Spices"),
                (f"{asset_base}/vision-lifestyle.jpg", "Botanical Cola Table Serve"),
            ],
            "variants": [
                {
                    "sku": "SOL-COL-250-01",
                    "label": "250 ml Slim Can",
                    "size_ml": 250,
                    "pack_qty": 1,
                    "mrp_paise": 6000,
                    "price_paise": 5500,
                    "stock_on_hand": 95,
                    "low_stock_threshold": 10,
                    "weight_g": 275,
                    "sort_order": 1,
                },
                {
                    "sku": "SOL-COL-250-06",
                    "label": "6 × 250 ml Chill Pack",
                    "size_ml": 250,
                    "pack_qty": 6,
                    "mrp_paise": 36000,
                    "price_paise": 31500,
                    "stock_on_hand": 36,
                    "low_stock_threshold": 10,
                    "weight_g": 1680,
                    "sort_order": 2,
                },
                {
                    "sku": "SOL-COL-250-24",
                    "label": "24 × 250 ml Party Case",
                    "size_ml": 250,
                    "pack_qty": 24,
                    "mrp_paise": 144000,
                    "price_paise": 118000,
                    "stock_on_hand": 24,
                    "low_stock_threshold": 10,
                    "weight_g": 6650,
                    "sort_order": 3,
                },
            ],
        },
    ]

    for p_data in catalog_seed:
        product = Product.objects.filter(slug=p_data["slug"]).first()
        if not product:
            product = Product.objects.create(
                slug=p_data["slug"],
                name=p_data["name"],
                tagline=p_data["tagline"],
                description=p_data["description"],
                ingredients=p_data["ingredients"],
                nutrition=p_data["nutrition"],
                hsn_code=p_data["hsn_code"],
                gst_rate_bps=p_data["gst_rate_bps"],
                status=Product.STATUS_ACTIVE,
                theme_color=p_data["theme_color"],
                sort_order=p_data["sort_order"],
                seo_title=f"{p_data['name']} — {settings.BRAND_NAME}",
                seo_description=p_data["tagline"],
            )
            for idx, (url, alt) in enumerate(p_data["media"]):
                Media.objects.create(
                    product=product,
                    kind=Media.KIND_IMAGE,
                    url=url,
                    alt=alt,
                    sort_order=idx + 1,
                )

        for v_data in p_data["variants"]:
            if not ProductVariant.objects.filter(sku=v_data["sku"]).exists():
                variant = ProductVariant.objects.create(
                    product=product,
                    sku=v_data["sku"],
                    label=v_data["label"],
                    size_ml=v_data["size_ml"],
                    pack_qty=v_data["pack_qty"],
                    mrp_paise=v_data["mrp_paise"],
                    price_paise=v_data["price_paise"],
                    stock_on_hand=v_data["stock_on_hand"],
                    low_stock_threshold=v_data["low_stock_threshold"],
                    weight_g=v_data["weight_g"],
                    is_active=True,
                    sort_order=v_data["sort_order"],
                )
                StockMovement.objects.create(
                    variant=variant,
                    delta=v_data["stock_on_hand"],
                    balance_after=v_data["stock_on_hand"],
                    reason="initial",
                    note="Seed initial stock",
                )

    # 4. Launch Indian Metro Pincodes
    pin_rows = [
        ("400001", "Mumbai", "Mumbai City", "Maharashtra", "27", "18.9388", "72.8355", True, 1, 2, "west-metro"),
        ("400051", "Mumbai MMR", "Mumbai Suburban", "Maharashtra", "27", "19.0607", "72.8362", True, 1, 2, "west-metro"),
        ("411001", "Pune", "Pune", "Maharashtra", "27", "18.5204", "73.8567", True, 1, 2, "west-metro"),
        ("560001", "Bengaluru", "Bengaluru Urban", "Karnataka", "29", "12.9716", "77.5946", True, 2, 3, "south-metro"),
        ("560038", "Bengaluru", "Indiranagar", "Karnataka", "29", "12.9784", "77.6408", True, 2, 3, "south-metro"),
        ("110001", "New Delhi", "Central Delhi", "Delhi", "07", "28.6139", "77.2090", True, 2, 3, "north-metro"),
        ("122002", "Gurugram", "Gurugram", "Haryana", "06", "28.4595", "77.0266", True, 2, 3, "north-metro"),
        ("201301", "Noida", "Gautam Buddha Nagar", "Uttar Pradesh", "09", "28.5355", "77.3910", True, 2, 3, "north-metro"),
        ("500001", "Hyderabad", "Hyderabad", "Telangana", "36", "17.3850", "78.4867", True, 2, 4, "south-metro"),
        ("600001", "Chennai", "Chennai", "Tamil Nadu", "33", "13.0827", "80.2707", True, 3, 4, "south-metro"),
        ("380001", "Ahmedabad", "Ahmedabad", "Gujarat", "24", "23.0225", "72.5714", True, 2, 3, "west-metro"),
        ("700001", "Kolkata", "Kolkata", "West Bengal", "19", "22.5726", "88.3639", True, 3, 5, "east-metro"),
        ("302001", "Jaipur", "Jaipur", "Rajasthan", "08", "26.9124", "75.7873", True, 3, 4, "north-tier1"),
        ("403001", "Panaji", "North Goa", "Goa", "30", "15.4909", "73.8278", True, 2, 4, "west-coast"),
    ]
    for pin, city, district, state, scode, lat, lng, svc, dmin, dmax, zone in pin_rows:
        Pincode.objects.get_or_create(
            pincode=pin,
            defaults={
                "city": city,
                "district": district,
                "state": state,
                "state_code": scode,
                "lat": Decimal(lat),
                "lng": Decimal(lng),
                "is_serviceable": svc,
                "delivery_days_min": dmin,
                "delivery_days_max": dmax,
                "shipping_zone": zone,
            },
        )


class Command(BaseCommand):
    help = "Seed SOLARA catalog, starter accounts, store settings, and launch Indian pincodes."

    def handle(self, *args, **options) -> None:
        seed_database()
        self.stdout.write(self.style.SUCCESS("SOLARA Django seed completed successfully."))
