from django import forms


class ImportUploadForm(forms.Form):
    file = forms.FileField(
        label='Archivo Excel/CSV',
        help_text='Formatos soportados: .xlsx .xls .xlsm .csv',
    )
    sheet = forms.CharField(
        label='Hoja (nombre o índice 0-based)',
        initial='0',
        required=False,
        widget=forms.TextInput(attrs={'placeholder': '0'}),
    )
