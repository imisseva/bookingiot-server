"""Authorization boundary for room-scoped Agent requests."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from apps.bookings.models import Booking
from apps.halls.models import Hall


def can_use_agent_in_hall(user, hall_id: int) -> bool:
    if not Hall.objects.filter(pk=hall_id).exists():
        return False
    now = timezone.now()
    return Booking.objects.filter(
        Q(user=user) | Q(participants__user=user, participants__invite_status='ACCEPTED'),
        hall_id=hall_id,
        status='Duyệt',
        start_at__lte=now + timedelta(minutes=15),
        end_at__gte=now,
    ).exists()
