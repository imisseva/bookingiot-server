from django import forms
from .models import IoTDevice


class IoTDeviceForm(forms.ModelForm):
    gpio_pin = forms.IntegerField(
        required=False,
        label="Chân GPIO / PWM (tuỳ chọn)",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Ví dụ: 18'})
    )

    class Meta:
        model = IoTDevice
        fields = ['hall', 'name', 'code', 'device_type', 'is_online']
        widgets = {
            'hall': forms.Select(attrs={'class': 'form-select', 'required': True}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ví dụ: Đèn chiếu sáng PWM / Quạt DC', 'required': True}),
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ví dụ: light, fan, dht_sensor, fire_sensor', 'required': True}),
            'device_type': forms.Select(attrs={'class': 'form-select', 'required': True}),
            'is_online': forms.Select(
                choices=((True, 'Đang hoạt động tốt'), (False, 'Đang bảo trì / Ngắt kết nối')),
                attrs={'class': 'form-select'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and isinstance(self.instance.pin_config, dict):
            pin = (
                self.instance.pin_config.get('gpio')
                or self.instance.pin_config.get('pwm_pin')
                or self.instance.pin_config.get('data_pin')
                or self.instance.pin_config.get('pin')
            )
            if isinstance(pin, int):
                self.fields['gpio_pin'].initial = pin

    def save(self, commit=True):
        instance = super().save(commit=False)
        pin = self.cleaned_data.get('gpio_pin')
        if pin is not None:
            pin_cfg = dict(instance.pin_config or {})
            pin_cfg['gpio'] = pin
            instance.pin_config = pin_cfg
        if not instance.state:
            if instance.device_type in ('LIGHT_PWM', 'FAN_DC'):
                instance.state = {'level': 0}
                instance.desired_state = {'level': 0}
                instance.reported_state = {'level': 0}
            elif instance.device_type == 'DHT_SENSOR':
                instance.state = {}
                instance.reported_state = {}
            elif instance.device_type == 'FIRE_SENSOR':
                instance.state = {'fire_detected': False}
                instance.reported_state = instance.state
            else:
                instance.state = {}
        if commit:
            from .automation import ensure_hall_iot_setup
            node, _ = ensure_hall_iot_setup(instance.hall)
            instance.node = node
            instance.save()
        return instance
