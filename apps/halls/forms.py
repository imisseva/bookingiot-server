from django import forms
from .models import Hall

class HallForm(forms.ModelForm):
    class Meta:
        model = Hall
        fields = ['name', 'capacity', 'location', 'description', 'status', 'image']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên hội trường', 'required': True}),
            'capacity': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Sức chứa (người)', 'min': 1, 'required': True}),
            'location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Vị trí (ví dụ: Tầng 3, Tòa A)'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Mô tả tiện ích, đặc điểm...'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'image': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
        }
