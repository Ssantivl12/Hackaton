from django.urls import path
from students import views

app_name = 'students'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('students/<str:sid>/', views.student_detail, name='student_detail'),
    path('imports/', views.import_list, name='import_list'),
    path('imports/<int:pk>/', views.import_detail, name='import_detail'),
]
