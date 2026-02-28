from django.contrib import admin

from .models import ImportBatch, ImportRowError, ImportRowResult, Student


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ('student_id', 'career_code', 'entry_year', 'updated_at')
    search_fields = ('student_id', 'career_code')


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'source_filename',
        'template_version',
        'status',
        'total_rows',
        'valid_rows',
        'processed_rows',
        'failed_rows',
        'created_at',
    )
    search_fields = ('source_filename', 'source_path')
    list_filter = ('status', 'template_version', 'created_at')


@admin.register(ImportRowError)
class ImportRowErrorAdmin(admin.ModelAdmin):
    list_display = ('batch', 'row_number', 'column_name', 'created_at')
    search_fields = ('column_name', 'message', 'raw_value')
    list_filter = ('column_name', 'created_at')


@admin.register(ImportRowResult)
class ImportRowResultAdmin(admin.ModelAdmin):
    list_display = (
        'batch',
        'row_number',
        'student_id_value',
        'enrollment_semester',
        'status',
        'created_at',
    )
    search_fields = ('student_id_value', 'enrollment_semester', 'message')
    list_filter = ('status', 'enrollment_semester', 'created_at')
