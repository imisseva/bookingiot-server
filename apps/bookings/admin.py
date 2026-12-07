from django.contrib import admin
from django import forms
from apps.halls.models import Hall
from .services import slot_availability, notify_displaced_bookings, recalculate_all_conflicts
from .models import Booking, MeetingParticipant, AttendanceLog


class MeetingParticipantInline(admin.TabularInline):
    model = MeetingParticipant
    extra = 0


class AttendanceLogInline(admin.TabularInline):
    model = AttendanceLog
    extra = 0


class AdminBookingForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        hall, start, end = (data.get(field) for field in ('hall', 'start_at', 'end_at'))
        if hall and start and end:
            # Django admin wraps the change form in a transaction before validation.
            self.locked_halls = {hall.pk}
            if self.instance.pk:
                self.locked_halls.add(self.instance.hall_id)
            list(Hall.objects.select_for_update().filter(pk__in=self.locked_halls).order_by('pk'))
            self.previous_slot = Booking.objects.filter(pk=self.instance.pk).values_list(
                'status', 'hall_id', 'start_at', 'end_at').first()
            if self.previous_slot and self.previous_slot[1] not in self.locked_halls:
                raise forms.ValidationError('Yêu cầu vừa đổi phòng. Vui lòng tải lại.')
            if data.get('status') == 'Duyệt':
                availability = slot_availability(hall.pk, start, end, self.instance.pk)
                if availability['state'] == 'booked':
                    raise forms.ValidationError(availability['message'])
        return data


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    form = AdminBookingForm

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.status == 'Duyệt' and form.previous_slot != (obj.status, obj.hall_id, obj.start_at, obj.end_at):
            notify_displaced_bookings(obj)
        recalculate_all_conflicts(form.locked_halls)

    list_display = ('id', 'title', 'hall', 'user', 'start_at', 'end_at', 'status', 'conflict')
    list_filter = ('status', 'hall', 'conflict')
    search_fields = ('title', 'company', 'user__fullname')
    inlines = [MeetingParticipantInline, AttendanceLogInline]


@admin.register(MeetingParticipant)
class MeetingParticipantAdmin(admin.ModelAdmin):
    list_display = ('id', 'booking', 'user', 'role', 'invite_status', 'responded_at')
    list_filter = ('role', 'invite_status')


@admin.register(AttendanceLog)
class AttendanceLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'booking', 'user', 'check_in_at', 'check_out_at', 'is_late', 'late_minutes')
    list_filter = ('is_late', 'check_out_source')
