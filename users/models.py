from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):

    ROLE_CHOICES = [
        (1, 'Administrador'),
        (2, 'Coordinador Académico'),
        (3, 'Consejero'),
        (4, 'Docente'),
    ]

    CI_CHOICES = [
        (1, 'LP'), (2, 'OR'), (3, 'CB'), (4, 'PT'),
        (5, 'TJ'), (6, 'CH'), (7, 'SC'), (8, 'BE'), (9, 'PD'),
    ]

    ci = models.CharField(max_length=20, blank=True)
    ci_issued_by = models.SmallIntegerField(choices=CI_CHOICES, null=True, blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    role = models.SmallIntegerField(choices=ROLE_CHOICES, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"
