from django import forms
from alerts.models import InterventionLog

_INPUT_CLASS = 'rounded-lg border border-slate-300 text-sm px-3 py-2 w-full focus:outline-none focus:ring-2 focus:ring-blue-500'


class InterventionLogForm(forms.ModelForm):
    class Meta:
        model = InterventionLog
        fields = ['contact_date', 'outcome', 'notes']
        widgets = {
            'contact_date': forms.DateInput(
                attrs={'type': 'date', 'class': _INPUT_CLASS},
                format='%Y-%m-%d',
            ),
            'outcome': forms.Select(attrs={'class': _INPUT_CLASS}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': _INPUT_CLASS}),
        }
