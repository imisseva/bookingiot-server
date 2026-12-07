from django import forms
from .models import Equipment

class EquipmentForm(forms.ModelForm):
    class Meta:
        model = Equipment
        fields = ['name', 'type', 'status', 'hall']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên thiết bị', 'required': True}),
            'type': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(choices=((True, 'Hoạt động tốt'), (False, 'Hỏng / Không khả dụng')), attrs={'class': 'form-select'}),
            'hall': forms.Select(attrs={'class': 'form-select'}),
        }
