from django import forms
from .models import Account


class LoginForm(forms.Form):
    username = forms.CharField(
        max_length=50,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên đăng nhập', 'required': True})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Mật khẩu', 'required': True})
    )


class RegisterForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Mật khẩu', 'required': True})
    )
    password_confirmation = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Xác nhận mật khẩu', 'required': True})
    )

    class Meta:
        model = Account
        fields = ['username', 'fullname', 'phone', 'email']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Tên đăng nhập', 'required': True}),
            'fullname': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Họ và tên', 'required': True}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Số điện thoại'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email nhận thông báo lịch họp', 'required': True}),
        }

    def clean_username(self):
        username = self.cleaned_data.get('username')
        if Account.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Tên đăng nhập đã được sử dụng.")
        return username

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        password_confirmation = cleaned_data.get('password_confirmation')
        if password and password_confirmation and password != password_confirmation:
            self.add_error('password_confirmation', "Mật khẩu xác nhận không khớp.")
        return cleaned_data
