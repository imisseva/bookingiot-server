"""Hall discovery and information tools."""
import unicodedata
from apps.accounts.models import Account
from apps.equipments.models import Equipment
from apps.halls.models import Hall
from apps.iot.views import _get_user_hall_control_context


def _fold(s: str) -> str:
    normalized = unicodedata.normalize('NFD', (s or '').lower())
    return ''.join(c for c in normalized if unicodedata.category(c) != 'Mn').replace('đ', 'd')


def resolve_hall(hall_id: int | None = None, hall_name: str | None = None) -> Hall | None:
    """Resolve a Hall by explicit ID or fuzzy name match."""
    if hall_id is not None:
        return Hall.objects.select_related('node').filter(id=hall_id).first()
    if hall_name:
        target = _fold(hall_name.strip())
        if not target:
            return None
        for hall in Hall.objects.select_related('node').all().order_by('id'):
            folded_name = _fold(hall.name)
            if target == folded_name or target in folded_name or folded_name in target:
                return hall
    return None


def list_halls(user_id: int, hall_id: int | None = None) -> dict:
    """Return all meeting halls and whether the user can currently control IoT in each."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'error': 'user_not_found', 'halls': []}

    halls = Hall.objects.select_related('node').all().order_by('name')
    if hall_id is not None:
        halls = halls.filter(pk=hall_id)
    items = []
    for hall in halls:
        ctx = _get_user_hall_control_context(user, hall)
        node_online = bool(getattr(getattr(hall, 'node', None), 'is_online', False))
        items.append({
            'id': hall.id,
            'name': hall.name,
            'capacity': hall.capacity,
            'location': hall.location or 'Tòa nhà chính',
            'status': hall.status,
            'occupancy': hall.occupancy,
            'node_online': node_online,
            'can_control_now': ctx['can_control'],
        })
    return {'ok': True, 'count': len(items), 'halls': items}


def get_hall_detail(user_id: int, hall_id: int | None = None, hall_name: str | None = None) -> dict:
    """Return hall details, available equipments, and IoT status if accessible."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'error': 'user_not_found'}

    hall = resolve_hall(hall_id=hall_id, hall_name=hall_name)
    if not hall:
        return {'ok': False, 'error': 'hall_not_found', 'message': 'Không tìm thấy phòng họp phù hợp.'}

    ctx = _get_user_hall_control_context(user, hall)
    equipments = [
        {'name': eq.name, 'type': eq.type, 'working': bool(eq.status)}
        for eq in Equipment.objects.filter(hall=hall).order_by('type', 'name')
    ]
    return {
        'ok': True,
        'hall': {
            'id': hall.id,
            'name': hall.name,
            'capacity': hall.capacity,
            'location': hall.location or 'Tòa nhà chính',
            'status': hall.status,
            'description': hall.description or '',
            'occupancy': hall.occupancy,
            'auto_mode': hall.auto_mode,
            'can_control_now': ctx['can_control'],
        },
        'equipments': equipments,
    }
