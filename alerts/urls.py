from django.urls import path
from alerts import views

app_name = 'alerts'

urlpatterns = [
    path('', views.alert_list, name='alert_list'),
    path('<int:pk>/', views.alert_detail, name='alert_detail'),
    path('<int:pk>/action/', views.alert_action, name='alert_action'),
    path('<int:pk>/intervene/', views.intervene, name='intervene'),
]
