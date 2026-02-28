from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('students.urls', namespace='students')),
    path('alerts/', include('alerts.urls', namespace='alerts')),
    path('analytics/', include('ml.urls', namespace='ml')),
]
