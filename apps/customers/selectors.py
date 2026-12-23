from apps.customers.models import Address


def serialize_address(addr: Address) -> dict:
    return {
        "id": str(addr.id),
        "label": addr.label,
        "full_name": addr.full_name,
        "phone": addr.phone,
        "line1": addr.line1,
        "line2": addr.line2,
        "landmark": addr.landmark,
        "city": addr.city,
        "state": addr.state,
        "state_code": addr.state_code,
        "pincode": addr.pincode,
        "is_default": addr.is_default,
    }


def list_addresses(user) -> list[dict]:
    return [serialize_address(a) for a in Address.objects.filter(user=user)]
